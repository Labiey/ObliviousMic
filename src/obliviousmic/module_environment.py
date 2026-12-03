"""Python requirements and interpreter checks for installed module packages."""

import json
import os
import platform
import re
import subprocess
from importlib import metadata

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

from .jobs import JobFailed
from .package_declaration import MAX_DECLARATION_BYTES, compatibility
from .sdk.errors import PublicModuleError
from .storage import contained

_PROBE = """
import json, platform, sysconfig
from importlib import metadata
from packaging.markers import default_environment

machine = {
    "win32": "x86", "win-amd64": "x86_64", "win-arm64": "arm64"
}.get(sysconfig.get_platform(), platform.machine())
print(json.dumps({
    "environment": default_environment(),
    "machine": machine,
    "versions": {d.metadata["Name"]: d.version for d in metadata.distributions()
                 if d.metadata["Name"]},
}))
"""


def requirements(document, folder=None):
    lines = list(document.get("dependencies", []))
    if "requirements" in document and folder is not None:
        path = contained(folder, document["requirements"])
        if not path.is_file() or path.stat().st_size > MAX_DECLARATION_BYTES:
            raise PublicModuleError("module_requirements_invalid")
        try:
            for line in path.read_text("utf-8-sig").splitlines():
                line = re.split(r"\s+#", line.strip(), maxsplit=1)[0]
                if line and not line.startswith("#"):
                    lines.append(line)
        except UnicodeError as error:
            raise PublicModuleError("module_requirements_invalid") from error
    try:
        parsed = [Requirement(line) for line in lines]
    except ValueError as error:
        raise PublicModuleError("module_requirements_invalid") from error
    if any(req.url for req in parsed):
        raise PublicModuleError("module_requirements_invalid")
    return list(dict.fromkeys(parsed))


def installed_versions(names=None):
    versions = {}
    if names is not None:
        for name in {canonicalize_name(name) for name in names}:
            try:
                versions[name] = metadata.version(name)
            except metadata.PackageNotFoundError:
                pass
        return versions
    for dist in metadata.distributions():
        if dist.metadata["Name"]:
            versions.setdefault(canonicalize_name(dist.metadata["Name"]), dist.version)
    return versions


def unmet(requirements, versions, environment=None):
    return [
        req
        for req in requirements
        if (req.marker is None or req.marker.evaluate(environment))
        and (
            (version := versions.get(canonicalize_name(req.name))) is None
            or version not in req.specifier
        )
    ]


def require_python(document, version=None):
    version = version or platform.python_version()
    specifier = document["runtime"].get("python", {}).get("requires_python")
    if specifier and not SpecifierSet(specifier).contains(version, prereleases=True):
        raise JobFailed(
            "module_python_incompatible",
            {"python_version": version, "requires_python": specifier},
        )


def missing_dependencies(document, missing, version=None):
    return JobFailed(
        "module_dependencies_missing",
        {
            "missing_dependencies": list(map(str, missing)),
            "python_version": version or platform.python_version(),
            "repository_url": document.get("repository"),
        },
    )


def worker_entry(directory, entrypoint):
    module, separator, factory = entrypoint.partition(":")
    if (
        not separator
        or not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", module)
        or not re.fullmatch(r"[A-Za-z_]\w*", factory)
    ):
        raise ValueError("worker entrypoint must be a local Python module:class")
    return contained(directory, *module.split(".")[:-1])


def bundled_interpreter(folder, document):
    runtime = document["runtime"]
    entry = worker_entry(folder, runtime["entrypoint"])
    executable = contained(entry, runtime["python"]["executable"])
    if not executable.is_file():
        raise PublicModuleError("module_python_bundle_invalid")
    return executable


def check_bundled_environment(folder, document, dependencies):
    executable = bundled_interpreter(folder, document)
    try:
        result = subprocess.run(
            [str(executable), "-I", "-B", "-c", _PROBE],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        info = json.loads(result.stdout)
        environment = info["environment"]
        version = environment["python_full_version"]
        versions = {canonicalize_name(name): value for name, value in info["versions"].items()}
        if not compatibility(
            document,
            system=environment["platform_system"],
            machine=info["machine"],
            check_framework=False,
        ):
            raise ValueError("unexpected bundled Python platform")
        require_python(document, version)
        missing = unmet(dependencies, versions, environment)
    except JobFailed:
        raise
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise PublicModuleError("module_python_bundle_invalid") from error
    if missing:
        raise JobFailed(
            "module_python_bundle_incomplete",
            {"missing_dependencies": list(map(str, missing)), "python_version": version},
        )
