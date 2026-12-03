"""Single package entry declarations; metadata never grants publisher trust."""

import copy
import json
import platform
from importlib.resources import files
from pathlib import Path

from jsonschema import Draft202012Validator
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from . import __version__

DECLARATIONS = {"module": "obliviousmic.module.json", "theme": "obliviousmic.theme.json"}
MAX_DECLARATION_BYTES = 1024 * 1024


def bundled_python(document):
    return document["runtime"].get("python", {}).get("environment") == "bundled"


def _validate_python_runtime(document):
    runtime = document["runtime"]
    if "python" not in runtime and "requirements" not in document:
        return
    if runtime["kind"] != "python" and (
        runtime["kind"] != "process" or runtime.get("worker", "python") != "python"
    ):
        raise ValueError("Python environment declarations require a Python module or worker")
    python = runtime.get("python", {})
    if "requires_python" in python:
        try:
            SpecifierSet(python["requires_python"])
        except InvalidSpecifier:
            raise ValueError("invalid Python version range") from None
    if bundled_python(document):
        if (
            runtime["kind"] != "process"
            or not {"executable", "requires_python"} <= python.keys()
            or any(
                len(document[key]) != 1 or document[key] == ["any"]
                for key in ("platforms", "architectures")
            )
        ):
            raise ValueError(
                "bundled Python requires a process worker, platform, architecture and executable"
            )
    elif "executable" in python:
        raise ValueError("only bundled workers declare a Python executable")


def package_metadata(kind, *, name=None, license="Apache-2.0", repository=None):
    """Construct a new SDK declaration, not a legacy declaration converter."""
    return {
        "schema_version": 1,
        "package_type": kind,
        "name": name,
        "author": None,
        "license": license,
        "repository": repository,
        "framework": {"min": "0.3.0rc1", "max_exclusive": "1.0.0"},
        "platforms": ["any"],
        "architectures": ["any"],
    }


def declaration_schema(kind):
    if kind not in DECLARATIONS:
        raise ValueError("invalid package type")
    return json.loads(
        files("obliviousmic").joinpath("schemas", f"obliviousmic-{kind}-v1.json").read_text("utf-8")
    )


def package_kind(names):
    """Exact, root-level entry names; no extension, folder or content guessing."""
    names = list(names)
    found = [kind for kind, name in DECLARATIONS.items() if name in names]
    if len(found) != 1 or names.count(DECLARATIONS[found[0]]) != 1:
        raise ValueError("package requires exactly one ObliviousMic declaration")
    if "manifest.json" in names or "theme.json" in names:
        raise ValueError("legacy package entry declarations are not supported")
    return found[0]


def validate_declaration(document, kind, *, external=False):
    errors = list(Draft202012Validator(declaration_schema(kind)).iter_errors(document))
    if errors:
        path = ".".join(map(str, errors[0].absolute_path)) or "<root>"
        # Do not reflect arbitrary external strings into logs or the WebUI.
        raise ValueError(f"invalid {kind} declaration: {path}")
    if not external and "distribution" in document:
        raise ValueError("in-package declaration cannot contain its ZIP distribution digest")
    if kind == "module":
        _validate_python_runtime(document)
    try:
        bounds = document["framework"]
        if Version(bounds["min"]) >= Version(bounds["max_exclusive"]):
            raise ValueError("invalid framework version range")
    except InvalidVersion:
        raise ValueError("invalid framework version range") from None
    return copy.deepcopy(document)


def read_declaration(folder, kind=None):
    folder = Path(folder)
    selected = package_kind(p.name for p in folder.iterdir() if p.is_file())
    if kind is not None and selected != kind:
        raise ValueError("package declaration type does not match installer")
    path = folder / DECLARATIONS[selected]
    if path.stat().st_size > MAX_DECLARATION_BYTES:
        raise ValueError("package declaration exceeds size limit")
    return validate_declaration(json.loads(path.read_text("utf-8")), selected)


def compatibility(
    document, *, version=__version__, system=None, machine=None, check_framework=True
):
    if document["package_type"] == "module":
        api = document["api"]
        if not Version(api["min"]) <= Version("1.0") < Version(api["max_exclusive"]):
            return False
    distribution = document.get("distribution")
    if distribution and distribution["bytes"] > (
        1024 * 1024 * 1024 if document["package_type"] == "module" else 8 * 1024 * 1024
    ):
        return False
    bounds = document["framework"]
    if check_framework and not (
        Version(bounds["min"]) <= Version(version) < Version(bounds["max_exclusive"])
    ):
        return False
    system = (system or platform.system()).lower()
    system = {"darwin": "macos"}.get(system, system)
    machine = (machine or platform.machine()).lower()
    machine = {"amd64": "x86_64", "aarch64": "arm64", "i386": "x86", "i686": "x86"}.get(
        machine, machine
    )
    return all(
        "any" in document[key] or value in document[key]
        for key, value in [("platforms", system), ("architectures", machine)]
    )


def verify_external_declaration(external, internal, kind):
    validate_declaration(external, kind, external=True)
    validate_declaration(internal, kind)
    if "distribution" not in external:
        raise ValueError("package distribution metadata is required")
    expected = {k: v for k, v in external.items() if k != "distribution"}
    if expected != internal:
        raise ValueError("external and packaged declarations do not match")
