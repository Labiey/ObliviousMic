"""Versioned ZIP themes: CSS and passive local assets, atomically installed."""

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from importlib.resources import files
from pathlib import Path, PurePosixPath
from threading import RLock
from time import sleep

import tinycss2

from obliviousmic.package_declaration import compatibility, declaration_schema, read_declaration
from obliviousmic.plugin_manager import extract_bundle
from obliviousmic.storage import atomic_json, contained, digest_file

from .passive_svg import validate_svg
from .theme_settings import common_groups, settings_css, validate_groups, value_css

THEME_SCHEMA = declaration_schema("theme")

RASTER_IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
IMAGE_ASSETS = RASTER_IMAGES | {".svg"}
ASSETS = IMAGE_ASSETS | {".woff", ".woff2"}
NIGHT_THEME = "obmic-night"
LEGACY_INK_VIOLET = "obmic-ink-violet"
BUILTINS = {NIGHT_THEME, "obmic-day", "obmic-masquerade"}


def compile_css(source, base, folder):
    """Parse escaped CSS as tokens; every URL must name a packaged asset."""
    rules = tinycss2.parse_stylesheet(source, skip_comments=True, skip_whitespace=True)

    def url(value):
        path = PurePosixPath(value)
        if (
            not re.fullmatch(r"assets/[a-zA-Z0-9_./-]+", value)
            or any(p in {".", ".."} for p in path.parts)
            or path.suffix.lower() not in ASSETS
            or not contained(folder, value).is_file()
        ):
            raise ValueError("theme URL must reference a packaged passive asset")
        return f'url("{base}/{value}")'

    def walk(tokens):
        for token in tokens:
            if token.type == "error":
                raise ValueError("invalid theme CSS")
            if token.type == "at-rule" and token.lower_at_keyword == "import":
                raise ValueError("theme CSS imports are forbidden")
            if token.type == "at-keyword" and token.lower_value == "import":
                raise ValueError("theme CSS imports are forbidden")
            if token.type == "url":
                token.representation = url(token.value)
            if token.type == "function":
                if token.lower_name in {"image-set", "-webkit-image-set", "expression"}:
                    raise ValueError("unsupported theme CSS function")
                if token.lower_name == "url":
                    args = [t for t in token.arguments if t.type not in {"whitespace", "comment"}]
                    if len(args) != 1 or args[0].type != "string":
                        raise ValueError("invalid theme URL")
                    token.arguments = tinycss2.parse_component_value_list(url(args[0].value)[4:-1])
            for attr in ("prelude", "content", "arguments"):
                children = getattr(token, attr, None)
                if children is not None:
                    walk(children)

    walk(rules)
    return tinycss2.serialize(rules)


def publish_theme(stage, destination):
    """Keep a prepared package intact during a short Windows sharing conflict."""
    for attempt in range(40):
        try:
            os.rename(stage, destination)
            return
        except PermissionError:
            if attempt == 39:
                raise
            sleep(0.05)


class ThemeManager:
    def __init__(self, root):
        self.root = contained(root, "themes-data")
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = RLock()
        self.index = self.root / "installed.json"
        self.pointer = self.root / "selected.json"
        self.unlocks = self.root / "unlocked.json"
        self.replacement = self.root / "pending-replacement.json"
        self._recover_replacement()
        for name in sorted(BUILTINS):
            package = files("obliviousmic.web").joinpath("themes", name)
            manifest = json.loads(package.joinpath("obliviousmic.theme.json").read_text("utf-8"))
            if name == NIGHT_THEME:
                self.default_theme = {"id": name, "version": manifest["version"]}
            if not contained(self.root, name, manifest["version"]).exists():
                archive = io.BytesIO()
                with zipfile.ZipFile(archive, "w") as bundle:

                    def add_files(folder, prefix=""):
                        for child in folder.iterdir():
                            relative = f"{prefix}{child.name}"
                            if child.is_dir():
                                add_files(child, relative + "/")
                            elif child.is_file():
                                bundle.writestr(relative, child.read_bytes())

                    add_files(package)
                archive.seek(0)
                self.install(archive, builtin=True)
        # Preserve the selected theme across upgrades while making packaged style
        # changes available to installations that already have an older version.
        selected = self.selected()
        theme_id = NIGHT_THEME if selected["id"] == LEGACY_INK_VIOLET else selected["id"]
        if theme_id in BUILTINS:
            newer = [
                r
                for r in self.records()
                if r["builtin"]
                and r["id"] == theme_id
                and (
                    theme_id != selected["id"]
                    or self._version_key(r["version"]) > self._version_key(selected["version"])
                )
            ]
            if newer:
                latest = max(newer, key=lambda r: self._version_key(r["version"]))
                try:
                    self.select(latest["id"], latest["version"])
                except (ValueError, KeyError, OSError):
                    # Keep the previously selected, verified version if the
                    # newer package is damaged or the pointer cannot be saved.
                    pass

    def _recover_replacement(self):
        if not self.replacement.exists():
            return
        pending = json.loads(self.replacement.read_text("utf-8"))
        atomic_json(self.index, pending["records"])
        if pending["had_pointer"]:
            atomic_json(self.pointer, pending["selected"])
        else:
            self.pointer.unlink(missing_ok=True)
        if pending["added"]:
            added = pending["added"]
            folder = contained(self.root, added["id"], added["version"])
            if folder.exists():
                shutil.rmtree(folder)
        self.replacement.unlink()

    @staticmethod
    def _origin(record):
        return record.get("source", {}).get("repository_id")

    def _replace_versions(self, before, record, *, added=False):
        """Commit one theme and its selection together; keep old files until commit."""
        selected = self.selected()
        pending = {
            "records": before,
            "selected": selected,
            "had_pointer": self.pointer.exists(),
            "added": {"id": record["id"], "version": record["version"]} if added else None,
        }
        atomic_json(self.replacement, pending)
        remaining = [r for r in before if r["id"] != record["id"]] + [record]
        try:
            atomic_json(self.index, remaining)
            # Validate saved settings against the new schema before changing selection.
            self.stylesheet(record["id"], record["version"])
            if selected["id"] == record["id"]:
                atomic_json(self.pointer, {"id": record["id"], "version": record["version"]})
            self.replacement.unlink()  # Commit point; interrupted work rolls back on startup.
        except Exception:
            self._recover_replacement()
            raise
        for old in before:
            if old["id"] == record["id"] and old["version"] != record["version"]:
                # A Windows browser/antivirus may briefly hold an old image open.
                # Committed metadata must not roll back because file cleanup is delayed.
                shutil.rmtree(contained(self.root, old["id"], old["version"]), ignore_errors=True)

    def records(self):
        return json.loads(self.index.read_text("utf-8")) if self.index.exists() else []

    def install(self, archive, *, builtin=False, source=None):
        with self.lock:
            self._recover_replacement()
            bundle_digest = (
                hashlib.sha256(archive.getvalue()).hexdigest()
                if isinstance(archive, io.BytesIO)
                else digest_file(archive)
            )
            stage = Path(tempfile.mkdtemp(prefix=".theme-", dir=self.root))
            try:
                extract_bundle(archive, stage, max_bytes=8 * 1024 * 1024)
                manifest = read_declaration(stage, "theme")
                if not compatibility(manifest):
                    raise ValueError(
                        "theme is incompatible with this framework, system or architecture"
                    )
                if manifest["id"].startswith("obmic-") and not builtin:
                    raise ValueError("packaged theme namespace is reserved")
                for path in stage.rglob("*"):
                    if path.is_file() and not (
                        path.relative_to(stage).as_posix()
                        in {
                            "obliviousmic.theme.json",
                            "style.css",
                            "settings.json",
                            "LICENSE",
                            "NOTICE",
                            "README.md",
                        }
                        or path.relative_to(stage).parts[0] == "assets"
                        and path.suffix.lower() in ASSETS
                    ):
                        raise ValueError("theme contains unsupported executable/content files")
                    if path.is_file() and path.suffix.lower() == ".svg":
                        validate_svg(path)
                if not (stage / "LICENSE").is_file():
                    raise ValueError("theme package requires its LICENSE")
                style = stage / "style.css"
                if style.stat().st_size > 256 * 1024:
                    raise ValueError("theme CSS exceeds size limit")
                base = f"/api/v1/themes/{manifest['id']}/{manifest['version']}"
                compiled = compile_css(style.read_text("utf-8"), base, stage)
                image_assets = {
                    p.relative_to(stage).as_posix(): p.suffix.lower()
                    for p in stage.rglob("*")
                    if p.is_file()
                    and p.suffix.lower() in IMAGE_ASSETS
                    and p.relative_to(stage).parts[0] == "assets"
                }
                if manifest.get("preview") and manifest["preview"] not in image_assets:
                    raise ValueError("theme preview must be a packaged image")
                images = [name for name, suffix in image_assets.items() if suffix in RASTER_IMAGES]
                groups = common_groups()
                if manifest.get("settings"):
                    settings_file = stage / "settings.json"
                    if settings_file.stat().st_size > 64 * 1024:
                        raise ValueError("theme settings exceed size limit")
                    custom = json.loads(settings_file.read_text("utf-8"))
                    if not isinstance(custom, dict):
                        raise ValueError("invalid theme settings declaration")
                    validate_groups(custom.get("groups", []), images, base)
                    if set(custom) != {"groups"}:
                        raise ValueError("invalid theme settings declaration")
                    groups += custom["groups"]
                validate_groups(groups, images, base)
                before = self.records()
                matching = [r for r in before if r["id"] == manifest["id"]]
                if matching and not builtin:
                    origin = source.get("repository_id") if source is not None else None
                    if any(r["builtin"] or self._origin(r) != origin for r in matching):
                        raise ValueError("package_source_conflict")
                    latest = max(matching, key=lambda r: self._version_key(r["version"]))
                    if self._version_key(manifest["version"]) < self._version_key(
                        latest["version"]
                    ):
                        raise ValueError("a newer theme version is already installed")
                destination = contained(self.root, manifest["id"], manifest["version"])
                if destination.exists():
                    existing = next(
                        (r for r in matching if r["version"] == manifest["version"]), None
                    )
                    if not builtin and existing and existing["bundle_sha256"] == bundle_digest:
                        if len(matching) > 1:
                            self._replace_versions(before, existing)
                        return self.public(existing)
                    raise FileExistsError("theme version already installed")
                record = {
                    **manifest,
                    "builtin": builtin,
                    "bundle_sha256": bundle_digest,
                    "hashes": {
                        p.relative_to(stage).as_posix(): digest_file(p)
                        for p in stage.rglob("*")
                        if p.is_file()
                    },
                }
                if source is not None:
                    record["source"] = dict(source)
                (stage / "served.css").write_text(compiled, "utf-8")
                record["hashes"]["served.css"] = digest_file(stage / "served.css")
                destination.parent.mkdir(parents=True, exist_ok=True)
                publish_theme(stage, destination)
                try:
                    if matching and not builtin:
                        self._replace_versions(before, record, added=True)
                    else:
                        atomic_json(self.index, [*before, record])
                except Exception:
                    if not self.replacement.exists():
                        shutil.rmtree(destination, ignore_errors=True)
                    raise
                return self.public(record)
            except (
                zipfile.BadZipFile,
                UnicodeError,
                json.JSONDecodeError,
                FileNotFoundError,
            ) as exc:
                raise ValueError("invalid theme package") from exc
            finally:
                if stage.exists():
                    shutil.rmtree(stage)

    def public(self, record):
        result = {k: v for k, v in record.items() if k != "hashes"}
        result["publisher"] = (
            "ObliviousMic" if record["builtin"] else record.get("source", {}).get("owner", "unknow")
        )
        result["settings_revision"] = self._saved_settings(record["id"])["revision"]
        return result

    def _saved_settings(self, theme_id):
        path = contained(self.root, "settings", theme_id + ".json")
        if theme_id == NIGHT_THEME and not path.exists():
            path = contained(self.root, "settings", LEGACY_INK_VIOLET + ".json")
        if not path.exists():
            return {"revision": 0, "values": {}}
        raw = json.loads(path.read_text("utf-8"))
        if (
            not isinstance(raw, dict)
            or set(raw) != {"revision", "values"}
            or type(raw["revision"]) is not int
            or raw["revision"] < 0
            or not isinstance(raw["values"], dict)
        ):
            raise ValueError("theme_setting_invalid")
        return raw

    def configuration(self, theme_id, version):
        with self.lock:
            self.path(theme_id, version, "served.css")
            record = self._record(theme_id, version)
            groups = common_groups()
            if record.get("settings"):
                folder = contained(self.root, theme_id, version)
                path = folder / "settings.json"
                if digest_file(path) != record["hashes"].get("settings.json"):
                    raise ValueError("theme asset integrity check failed")
                groups += json.loads(path.read_text("utf-8"))["groups"]
            images = sorted(
                p
                for p in record["hashes"]
                if p.startswith("assets/")
                and PurePosixPath(p).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
            )
            base = f"/api/v1/themes/{theme_id}/{version}"
            saved = self._saved_settings(theme_id)
            values = {}
            for group in groups:
                for f in group["fields"]:
                    value = saved["values"].get(f["id"], f["default"])
                    if (
                        theme_id == NIGHT_THEME
                        and f["id"] == "background_image"
                        and value == "assets/preview.jpg"
                        and value not in images
                    ):
                        # The former Night preview was also offered as a background.
                        value = f["default"]
                    value_css(f, value, images, base)
                    values[f["id"]] = value
            return {
                "groups": groups,
                "values": values,
                "images": images,
                "revision": saved["revision"],
            }

    def preview_css(self, theme_id, version, values):
        if not isinstance(values, dict):
            raise ValueError("theme_setting_invalid")
        config = self.configuration(theme_id, version)
        base = f"/api/v1/themes/{theme_id}/{version}"
        for image in config["images"]:
            if image in values.values():
                self.path(theme_id, version, image)
        return settings_css(config["groups"], values, config["images"], base)

    def save_settings(self, theme_id, version, values, expected_revision):
        with self.lock:
            config = self.configuration(theme_id, version)
            if type(expected_revision) is not int or expected_revision != config["revision"]:
                raise ValueError("theme_settings_conflict")
            self.preview_css(theme_id, version, values)
            atomic_json(
                contained(self.root, "settings", theme_id + ".json"),
                {
                    "revision": config["revision"] + 1,
                    "values": values,
                },
            )
            return self.configuration(theme_id, version)

    def stylesheet(self, theme_id, version):
        with self.lock:
            source = self.path(theme_id, version, "served.css").read_text("utf-8")
            config = self.configuration(theme_id, version)
            return source + "\n" + self.preview_css(theme_id, version, config["values"])

    @staticmethod
    def _version_key(version):
        return tuple(map(int, version.split(".")))

    def _record(self, theme_id, version):
        return next(r for r in self.records() if r["id"] == theme_id and r["version"] == version)

    def path(self, theme_id, version, asset):
        with self.lock:
            try:
                record = self._record(theme_id, version)
            except StopIteration as exc:
                raise KeyError("theme") from exc
            if asset != "served.css" and not (
                asset.startswith("assets/") and PurePosixPath(asset).suffix.lower() in ASSETS
            ):
                raise KeyError("theme asset")
            expected = record["hashes"].get(asset)
            path = contained(self.root, theme_id, version, asset)
            if not expected or not path.is_file() or digest_file(path) != expected:
                raise ValueError("theme asset integrity check failed")
            return path

    def selected(self):
        with self.lock:
            selected = self.default_theme.copy()
            if self.pointer.exists():
                try:
                    candidate = json.loads(self.pointer.read_text("utf-8"))
                    self.path(candidate["id"], candidate["version"], "served.css")
                    selected = candidate
                except (ValueError, KeyError, OSError, TypeError):
                    atomic_json(self.pointer, selected)
            return selected

    def select(self, theme_id, version):
        with self.lock:
            self.path(theme_id, version, "served.css")
            if theme_id == LEGACY_INK_VIOLET or (
                theme_id == NIGHT_THEME
                and self._version_key(version) < self._version_key(self.default_theme["version"])
            ):
                theme_id = self.default_theme["id"]
                version = self.default_theme["version"]
                self.path(theme_id, version, "served.css")
            # An existing selection is an explicit discovery too: keep it visible
            # after switching away, including installations from before the egg.
            if theme_id == "obmic-masquerade" or self.selected()["id"] == "obmic-masquerade":
                atomic_json(self.unlocks, {"masquerade": True})
            atomic_json(self.pointer, {"id": theme_id, "version": version})
            return self.list()

    def _masquerade_unlocked(self):
        if not self.unlocks.exists():
            return False
        try:
            state = json.loads(self.unlocks.read_text("utf-8"))
            return isinstance(state, dict) and state.get("masquerade") is True
        except (OSError, ValueError):
            return False

    def unlock_masquerade(self):
        with self.lock:
            theme = max(
                (r for r in self.records() if r["builtin"] and r["id"] == "obmic-masquerade"),
                key=lambda r: self._version_key(r["version"]),
            )
            # Check the complete resolved style before persisting the discovery.
            self.stylesheet(theme["id"], theme["version"])
            return self.select(theme["id"], theme["version"])

    def list(self):
        with self.lock:
            records = self.records()
            selected = self.selected()
            masquerade_visible = self._masquerade_unlocked() or selected["id"] == "obmic-masquerade"
            # Keep old files available for existing browser sessions, but avoid
            # presenting multiple versions of the same packaged theme.
            latest = {}
            for r in records:
                if r["builtin"] and (
                    r["id"] not in latest
                    or self._version_key(r["version"]) > self._version_key(latest[r["id"]])
                ):
                    latest[r["id"]] = r["version"]
            return {
                "themes": [
                    self.public(r)
                    for r in records
                    if (not r["builtin"] or r["id"] in BUILTINS or r["id"] == selected["id"])
                    and (r["id"] != "obmic-masquerade" or masquerade_visible)
                    and (
                        not r["builtin"]
                        or r["version"] == latest[r["id"]]
                        or (r["id"] == selected["id"] and r["version"] == selected["version"])
                    )
                ],
                "selected": selected,
            }

    def uninstall(self, theme_id, version):
        with self.lock:
            try:
                record = self._record(theme_id, version)
            except StopIteration as exc:
                raise KeyError("theme") from exc
            if record["builtin"]:
                raise ValueError("packaged themes cannot be deleted")
            if self.selected() == {"id": theme_id, "version": version}:
                raise ValueError("select another theme before deleting this theme")
            source = contained(self.root, theme_id, version)
            backup = Path(tempfile.mkdtemp(prefix=".removed-", dir=self.root)) / "package"
            os.rename(source, backup)
            try:
                atomic_json(self.index, [r for r in self.records() if r != record])
            except Exception:
                os.rename(backup, source)
                raise
            finally:
                # Keep the package recoverable if restoration itself fails.
                if not backup.exists() or record not in self.records():
                    shutil.rmtree(backup.parent)
            return self.list()
