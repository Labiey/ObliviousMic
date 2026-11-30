"""Inspect a built wheel for private assets and stale hashed UI bundles."""

import argparse
import re
import zipfile
from pathlib import PurePosixPath


def audit(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if any(PurePosixPath(name).name == "spring-score-gold.png" for name in names):
            raise ValueError("wheel contains the retired score image")
        if any(
            n.endswith(("/theme.json", "/module-manifest-v1.json"))
            or n == "obliviousmic/plugins/loudness/manifest.json"
            for n in names
        ):
            raise ValueError("wheel contains a legacy package entry declaration")
        for kind in ("module", "theme"):
            if f"obliviousmic/schemas/obliviousmic-{kind}-v1.json" not in names:
                raise ValueError("wheel missing package declaration schema")
        if any(
            name.startswith(
                tuple(
                    "obliviousmic/plugins/" + part + "/" for part in ("models", "campplus", "bsrnn")
                )
            )
            for name in names
        ):
            raise ValueError("framework wheel contains obsolete optional model implementations")
        prohibited = {
            ".onnx",
            ".npy",
            ".npz",
            ".wav",
            ".flac",
            ".pcm",
            ".log",
            ".pyc",
            ".key",
            ".pem",
            ".zip",
        }
        if any(PurePosixPath(n).suffix in prohibited for n in names):
            raise ValueError("wheel contains a prohibited asset")
        root = "obliviousmic/web/static/"
        html = archive.read(root + "index.html").decode("utf-8")
        references = re.findall(r'"(/assets/[^" ]+)"', html)
        assets = {n for n in names if n.startswith(root + "assets/")}
        expected = {root + ref.removeprefix("/") for ref in references}
        if assets != expected or len(expected) != 2:
            raise ValueError("wheel contains missing/stale hashed UI resources")
        if root + "favicon.svg" not in names:
            raise ValueError("wheel missing UI icon")
        version_file = archive.read("obliviousmic/__init__.py").decode("utf-8")
        version = re.search(r'__version__ = "(\d+)\.(\d+)', version_file)
        if version and tuple(map(int, version.groups())) >= (0, 3):
            for name in (
                "obliviousmic/sdk/native_v1.h",
                *(
                    "obliviousmic/web/themes/" + theme + "/" + file
                    for theme in ("obmic-day", "obmic-night")
                    for file in ("obliviousmic.theme.json", "style.css", "LICENSE")
                ),
            ):
                if name not in names:
                    raise ValueError("wheel missing foreign SDK/theme package source")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("wheel")
    args = parser.parse_args()
    audit(args.wheel)
    print("PASS: wheel contains one current UI bundle and no prohibited assets")
