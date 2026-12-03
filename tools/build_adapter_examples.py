"""Build example bundles from source and locally prepared runtimes."""

import argparse
import json
import shutil
import zipfile
from pathlib import Path


def build_examples(destination, library, *, external_worker=None, python_runtime=None):
    examples = Path(__file__).resolve().parents[1] / "examples" / "modules"
    destination.mkdir(parents=True, exist_ok=True)
    result = []
    kinds = ["native", "process"] if library is not None else ["process"]
    if external_worker is not None:
        kinds.append("external")
    if python_runtime is not None:
        kinds.append("bundled-python")
    for kind in kinds:
        folder = examples / ("gain-native" if kind == "native" else "gain-process")
        files = {
            name: (folder / name).read_bytes()
            for name in (
                "obliviousmic.module.json",
                "settings.schema.json",
                "actions.schema.json",
                "LICENSE",
            )
        }
        manifest = json.loads(files["obliviousmic.module.json"])
        binary = {}
        if kind == "native":
            manifest["runtime"]["entrypoint"] = library.name
            binary[library.name] = library
        elif kind == "external":
            manifest.update(
                module_id="example.gain_external", platforms=["windows"], architectures=["x86_64"]
            )
            manifest["runtime"].update(worker="external", entrypoint=external_worker.name)
            binary[external_worker.name] = external_worker
        else:
            files["runtime.py"] = (folder / "runtime.py").read_bytes()
        if kind == "bundled-python":
            if not (python_runtime / "python.exe").is_file():
                raise ValueError("the Windows x64 example requires a portable python.exe")
            manifest.update(
                module_id="example.gain_bundled",
                platforms=["windows"],
                architectures=["x86_64"],
                requirements="requirements.txt",
            )
            manifest["runtime"]["python"] = {
                "environment": "bundled",
                "executable": ".venv/python.exe",
                "requires_python": ">=3.12,<3.13",
            }
            files["requirements.txt"] = b"numpy>=2,<3\njsonschema>=4.23,<5\npackaging>=24\n"
            for file in python_runtime.rglob("*"):
                if file.is_symlink():
                    raise ValueError("portable Python files must be regular files")
                relative = file.relative_to(python_runtime)
                if file.is_file() and "__pycache__" not in relative.parts:
                    binary[".venv/" + relative.as_posix()] = file
        files["obliviousmic.module.json"] = (json.dumps(manifest, indent=2) + "\n").encode()
        extension = ".obmic.zip" if kind in {"external", "bundled-python"} else ".zip"
        output = destination / ("gain-" + kind + "-1.0.0" + extension)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
            for name in sorted(files.keys() | binary.keys()):
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                if name in binary:
                    with binary[name].open("rb") as source, archive.open(info, "w") as target:
                        shutil.copyfileobj(source, target, 1024 * 1024)
                else:
                    archive.writestr(info, files[name])
        result.append(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--library", type=Path)
    parser.add_argument("--external-worker", type=Path)
    parser.add_argument("--python-runtime", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    for output in build_examples(
        args.output,
        args.library,
        external_worker=args.external_worker,
        python_runtime=args.python_runtime,
    ):
        print(output)
