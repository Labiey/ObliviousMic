"""Resolve wheel-only additions and publish them inside the active virtualenv."""

import importlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager
from email.parser import BytesParser
from errno import EACCES, EAGAIN, EDEADLK
from importlib import metadata
from importlib.machinery import PathFinder
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit, urlunsplit

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import sys_tags
from packaging.utils import canonicalize_name, parse_wheel_filename

from .jobs import JobFailed
from .module_environment import installed_versions, unmet
from .package_declaration import MAX_DECLARATION_BYTES
from .package_resources import MAX_BUNDLE_BYTES
from .sdk.errors import PublicModuleError
from .storage import contained

WHEELHOUSE = "wheelhouse"
_INDEX_URL = "https://pypi.org/simple/"
_LOCK = Lock()
_PTH_PREFIX = "obliviousmic-module-dependencies-"
_LAYER_DIRECTORY = ".obliviousmic-module-dependencies"
_PIP = """
import json, runpy, sys
with open(sys.argv[1], encoding="utf-8") as command:
    arguments, offline = json.load(command)
if offline:
    def block_network(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            raise OSError("offline module dependency resolution")
    sys.addaudithook(block_network)
sys.argv[:] = ["pip", *arguments]
runpy.run_module("pip", run_name="__main__")
"""


def _load_wheelhouse(directory):
    if not directory.exists():
        return {}, {}
    if not directory.is_dir():
        raise PublicModuleError("module_wheelhouse_invalid")
    ranks = {tag: rank for rank, tag in enumerate(sys_tags())}
    wheel_sizes, preferred = {}, {}
    for path in sorted(directory.iterdir()):
        try:
            name, version, build, tags = parse_wheel_filename(path.name)
            with zipfile.ZipFile(path) as wheel:
                declarations = [
                    member
                    for member in wheel.infolist()
                    if member.filename.count("/") == 1
                    and member.filename.endswith(".dist-info/METADATA")
                ]
                if len(declarations) != 1 or declarations[0].file_size > MAX_DECLARATION_BYTES:
                    raise ValueError("invalid wheel metadata")
                declaration = BytesParser().parsebytes(wheel.read(declarations[0]))
                if any(Requirement(raw).url for raw in declaration.get_all("Requires-Dist", ())):
                    raise ValueError("wheel dependency URLs are unsupported")
                wheel_sizes[path.as_uri()] = sum(member.file_size for member in wheel.infolist())
            rank = min((ranks[tag] for tag in tags if tag in ranks), default=None)
            python = ".".join(map(str, sys.version_info[:3]))
            if rank is not None and SpecifierSet(declaration.get("Requires-Python", "")).contains(
                python, prereleases=True
            ):
                candidate = (version, build, -rank, path.as_uri())
                if name not in preferred or candidate > preferred[name]:
                    preferred[name] = candidate
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            raise PublicModuleError("module_wheelhouse_invalid") from error
    return wheel_sizes, {name: wheel[-1] for name, wheel in preferred.items()}


def _pip(stage, args, *, offline, job):
    command = stage / "command.json"
    command.write_text(
        json.dumps(
            [
                [
                    "--disable-pip-version-check",
                    "--no-input",
                    "--no-cache-dir",
                    "install",
                    "--only-binary=:all:",
                    *args,
                ],
                offline,
            ]
        ),
        encoding="utf-8",
    )
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PIP_")}
    env["PIP_CONFIG_FILE"] = os.devnull
    deadline = time.monotonic() + 300
    if job is not None:
        job.checkpoint()
    with tempfile.TemporaryFile() as output:
        try:
            with subprocess.Popen(
                [sys.executable, "-I", "-c", _PIP, str(command)],
                cwd=stage,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            ) as child:
                try:
                    while True:
                        if job is not None:
                            job.checkpoint()
                        try:
                            code = child.wait(timeout=0.2)
                            break
                        except subprocess.TimeoutExpired:
                            if time.monotonic() >= deadline:
                                raise PublicModuleError(
                                    "module_dependency_install_failed"
                                ) from None
                finally:
                    if child.poll() is None:
                        child.kill()
        except OSError as error:
            raise PublicModuleError("module_dependency_install_failed") from error
        output.seek(max(0, output.tell() - 16_384))
        return code, output.read().decode("utf-8", errors="replace")


def _resolve(stage, directory, dependencies, constraints, *, offline, job):
    report = stage / "plan.json"
    report.unlink(missing_ok=True)
    options = ["--no-index"] if offline else ["--index-url", _INDEX_URL]
    if directory.is_dir():
        options.extend(["--find-links", str(directory)])
    if constraints:
        path = stage / "constraints.txt"
        path.write_text("\n".join(constraints) + "\n", encoding="utf-8")
        options.extend(["--constraint", str(path)])
    code, output = _pip(
        stage,
        ["--dry-run", "--report", str(report), *options, *map(str, dependencies)],
        offline=offline,
        job=job,
    )
    if not code:
        return json.loads(report.read_text("utf-8"))["install"]
    if "ResolutionImpossible" in output or "No matching distribution found" in output:
        return None
    raise PublicModuleError("module_dependency_install_failed")


def _conflicts(dependencies, versions):
    return [
        {
            "name": req.name,
            "installed": versions[canonicalize_name(req.name)],
            "required": str(req.specifier),
        }
        for req in unmet(dependencies, versions)
        if canonicalize_name(req.name) in versions
    ]


def _plan(stage, directory, dependencies, versions, preferred, job):
    if conflicts := _conflicts(dependencies, versions):
        raise JobFailed("module_dependency_conflict", {"conflicts": conflicts})
    pinned = [f"{name}=={version}" for name, version in sorted(versions.items())]
    plan = _resolve(stage, directory, dependencies, pinned, offline=True, job=job)
    if plan is not None:
        return plan
    local = [f"{name} @ {url}" for name, url in preferred.items() if name not in versions]
    if local:
        plan = _resolve(stage, directory, dependencies, pinned + local, offline=False, job=job)
        if plan is not None:
            return plan
    plan = _resolve(stage, directory, dependencies, pinned, offline=False, job=job)
    if plan is not None:
        return plan
    # An unconstrained dry run can identify an installed version responsible
    # for a transitive conflict. It is diagnostic only.
    alternative = _resolve(stage, directory, dependencies, [], offline=False, job=job)
    conflicts = []
    for item in alternative or []:
        name = canonicalize_name(item["metadata"]["name"])
        if name in versions:
            conflicts.append(
                {
                    "name": name,
                    "installed": versions[name],
                    "required": "==" + item["metadata"]["version"],
                }
            )
    if conflicts:
        raise JobFailed("module_dependency_conflict", {"conflicts": conflicts})
    raise PublicModuleError("module_dependency_resolution_failed")


def _stage_wheels(stage, plan, sizes, versions, job):
    links, planned = [], {}
    local_size = 0
    for item in plan:
        name = canonicalize_name(item["metadata"]["name"])
        if name in versions:
            raise PublicModuleError("module_dependency_install_failed")
        planned[name] = item["metadata"]["version"]
        link = item["download_info"]
        url = urlsplit(link["url"])
        address = urlunsplit(url._replace(fragment=""))
        if address in sizes:
            local_size += sizes[address]
        elif url.scheme != urlsplit(_INDEX_URL).scheme or not url.path.endswith(".whl"):
            raise PublicModuleError("module_dependency_install_failed")
        sha256 = link.get("archive_info", {}).get("hashes", {}).get("sha256")
        links.append(address + (f"#sha256={sha256}" if sha256 else ""))
    if local_size > MAX_BUNDLE_BYTES:
        raise PublicModuleError("module_wheelhouse_invalid")
    target = stage / "site"
    code, _ = _pip(
        stage,
        ["--no-index", "--no-deps", "--no-compile", "--target", str(target), *links],
        offline=all(link.startswith("file:") for link in links),
        job=job,
    )
    actual = {
        canonicalize_name(dist.metadata["Name"]): dist.version
        for dist in metadata.distributions(path=[str(target)])
    }
    if code or actual != planned:
        raise PublicModuleError("module_dependency_install_failed")
    for name in {file.name.split(".", 1)[0] for file in target.iterdir()}:
        if not name.isidentifier():
            continue
        candidate = PathFinder.find_spec(name, [str(target)])
        current = PathFinder.find_spec(name)
        if candidate and (
            name in sys.stdlib_module_names
            or (current and (candidate.origin is not None or current.origin is not None))
        ):
            raise JobFailed(
                "module_dependency_conflict",
                {
                    "conflicts": [{"name": name, "installed": "", "required": ""}],
                },
            )
    return target


def _mount(path):
    if str(path) not in sys.path:
        sys.path.append(str(path))
        importlib.invalidate_caches()


def _publish(site, staged):
    key = uuid.uuid4().hex
    relative = f"{_LAYER_DIRECTORY}/{key}"
    destination = contained(site, relative)
    destination.parent.mkdir(exist_ok=True)
    pth = contained(site, f"{_PTH_PREFIX}{key}.pth")
    temporary = pth.with_suffix(".tmp")
    try:
        staged.rename(destination)
        with temporary.open("x", encoding="ascii") as stream:
            stream.write(relative + "\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, pth)
    except OSError as error:
        temporary.unlink(missing_ok=True)
        if destination.is_dir():
            shutil.rmtree(destination)
        raise PublicModuleError("module_dependency_install_failed") from error
    _mount(destination)


@contextmanager
def _environment_lock(site, job):
    # Data directories have separate server leases but may share one Python.
    with _LOCK, contained(site, ".obliviousmic-install.lock").open("a+b") as lock:
        while True:
            if job is not None:
                job.checkpoint()
            lock.seek(0)
            try:
                if os.name == "nt":
                    from msvcrt import LK_NBLCK, locking

                    locking(lock.fileno(), LK_NBLCK, 1)
                else:
                    from fcntl import LOCK_EX, LOCK_NB, flock

                    flock(lock.fileno(), LOCK_EX | LOCK_NB)
                break
            except OSError as error:
                if error.errno not in {EACCES, EAGAIN, EDEADLK}:
                    raise
                time.sleep(0.1)
        for pth in sorted(site.glob(f"{_PTH_PREFIX}*.pth")):
            key = pth.stem.removeprefix(_PTH_PREFIX)
            if len(key) == 32 and all(c in "0123456789abcdef" for c in key):
                layer = contained(site, _LAYER_DIRECTORY, key)
                if layer.is_dir():
                    _mount(layer)
        yield


@contextmanager
def prepare_dependencies(directory, dependencies, job):
    """Hold publication serialization through module validation and registration."""
    sizes, preferred = _load_wheelhouse(directory)
    if not dependencies:
        yield lambda: None
        return
    if job is not None:
        job.progress(0.65, "preparing_python_dependencies")
    if sys.prefix == sys.base_prefix:
        if unmet(dependencies, installed_versions()):
            raise PublicModuleError("module_dependency_venv_required")
        yield lambda: None
        return
    site = Path(sysconfig.get_path("purelib")).resolve()
    if Path(sys.prefix).resolve() not in site.parents:
        raise PublicModuleError("module_dependency_venv_required")
    with (
        _environment_lock(site, job),
        tempfile.TemporaryDirectory(prefix=".obmic-stage-", dir=site) as raw,
    ):
        stage = Path(raw)
        versions = installed_versions()
        plan = _plan(stage, directory, dependencies, versions, preferred, job)
        if not plan:
            yield lambda: None
            return
        target = _stage_wheels(stage, plan, sizes, versions, job)
        yield lambda: _publish(site, target)
