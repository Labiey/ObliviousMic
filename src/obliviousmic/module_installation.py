"""Author installation guidance, independent of machine readiness or code trust."""

import json
import re
from functools import lru_cache
from pathlib import Path

from packaging.version import Version

from . import __version__
from .package_declaration import bundled_python

OFFICIAL_MODULE_REPOSITORY = "https://github.com/Labiey/ObliviousMic-Modules"


@lru_cache(maxsize=1)
def _shipped_guidance():
    catalog = json.loads(Path(__file__).with_name("official-catalog.json").read_text("utf-8"))
    return {
        (p["module_id"], p["version"], p["sha256"]): p.get("installation")
        for p in catalog["modules"]
    }


def official_installation(item):
    # Released ZIP declarations are immutable. Author guidance may also be
    # published in the official catalog, bound to that exact version and digest.
    return item.get("declaration", {}).get("installation", item.get("installation")) or (
        _shipped_guidance().get((item["module_id"], item["version"], item["sha256"]))
    )


def installation_hint(document, *, official=False, installation=None, version=__version__):
    declaration = installation if installation is not None else document.get("installation", {})
    direct = declaration.get("direct") if isinstance(declaration, dict) else None
    bounds = document["framework"]
    repository = document.get("repository")
    if official:
        repository = OFFICIAL_MODULE_REPOSITORY
    elif not isinstance(repository, str) or not re.fullmatch(
        r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+/?", repository
    ):
        repository = None
    return {
        "direct": direct if type(direct) is bool else None,
        "framework_supported": Version(bounds["min"])
        <= Version(version)
        < Version(bounds["max_exclusive"]),
        "framework": bounds,
        "repository_url": repository,
        "automatic_dependencies": "requirements" in document and not bundled_python(document),
    }
