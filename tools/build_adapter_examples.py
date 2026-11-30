"""Build code-only example bundles from source and a locally compiled native library."""

import argparse
import json
import zipfile
from pathlib import Path


def build_examples(destination, library):
    examples = Path(__file__).resolve().parents[1] / "examples" / "modules"
    destination.mkdir(parents=True, exist_ok=True)
    result = []
    for kind in ("native", "process"):
        folder = examples / ("gain-" + kind)
        files = {
            name: (folder / name).read_bytes()
            for name in (
                "obliviousmic.module.json",
                "settings.schema.json",
                "actions.schema.json",
                "LICENSE",
            )
        }
        if kind == "native":
            manifest = json.loads(files["obliviousmic.module.json"])
            manifest["runtime"]["entrypoint"] = library.name
            files["obliviousmic.module.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
            files[library.name] = library.read_bytes()
        else:
            files["runtime.py"] = (folder / "runtime.py").read_bytes()
        output = destination / ("gain-" + kind + "-1.0.0.zip")
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
            for name in sorted(files):
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, files[name])
        result.append(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    for output in build_examples(args.output, args.library):
        print(output)
