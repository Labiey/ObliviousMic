"""Verify current-format wheels in clean virtual environments and temporary data.

No microphone, cloud credentials, user data or historical migrations are used.
Without --previous the same wheel exercises the update/recovery sequence explicitly.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

from audit_wheel import audit


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_hashes(root):
    return {p.relative_to(root).as_posix(): file_hash(p) for p in root.rglob("*") if p.is_file()}


def checked(command, *, cwd, timeout):
    result = subprocess.run(
        command,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(
            f"release command failed (exit {result.returncode}): "
            + (result.stderr or result.stdout)[-4000:]
        )
    return result.stdout


def install(wheel, environment, timeout):
    venv.EnvBuilder(with_pip=True, system_site_packages=False).create(environment)
    python = environment / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    checked(
        [
            str(python),
            "-I",
            "-m",
            "pip",
            "install",
            "--no-compile",
            "--disable-pip-version-check",
            f"{wheel}[web,devices,loudness]",
        ],
        cwd=environment,
        timeout=timeout,
    )
    checked([str(python), "-I", "-m", "pip", "check"], cwd=environment, timeout=60)
    return python


def verify(previous, candidate, report, *, install_timeout=600):
    candidate = candidate.resolve(strict=True)
    previous = previous.resolve(strict=True) if previous else candidate
    result = {
        "ok": False,
        "scope": "current_format_install_update_complete_data_restore",
        "distinct_wheels": file_hash(previous) != file_hash(candidate),
        "wheels": {
            key: {"filename": path.name, "sha256": file_hash(path)}
            for key, path in (("previous", previous), ("candidate", candidate))
        },
        "phases": {},
    }
    try:
        for wheel in (previous, candidate):
            audit(wheel)
        with tempfile.TemporaryDirectory(prefix="obmic-release-check-") as temporary:
            base = Path(temporary).resolve()
            helper = Path(__file__).with_name("release_smoke.py").resolve()
            interpreters = {}
            for key, wheel in (("previous", previous), ("candidate", candidate)):
                print(f"Installing {key} in a clean virtual environment...", flush=True)
                interpreters[key] = install(wheel, base / key, install_timeout)

            def run(key, phase, data):
                print(f"Checking {phase}...", flush=True)
                output = checked(
                    [str(interpreters[key]), "-I", "-B", str(helper), str(data), phase],
                    cwd=base,
                    timeout=120,
                )
                record = json.loads(output.strip().splitlines()[-1])
                if (
                    record.get("phase") != phase
                    or not record.get("ok")
                    or record.get("graph_state") != "applied"
                ):
                    raise RuntimeError("invalid smoke phase report")
                result["phases"][phase] = record
                return record

            original = base / "original-data"
            initial = run("previous", "initial", original)
            backup = base / "complete-recovery-copy"
            shutil.copytree(original, backup)
            saved_hashes = tree_hashes(backup)
            updated = base / "updated-data"
            shutil.copytree(backup, updated)
            upgraded = run("candidate", "upgrade", updated)
            restarted = run("candidate", "restart", updated)
            if initial["resource_hashes"] != upgraded["resource_hashes"] or (
                initial["resource_hashes"] != restarted["resource_hashes"]
            ):
                raise RuntimeError("public/private resources changed during upgrade")
            # Restore a COMPLETE matching data set into a new temporary directory.
            # Never overlay selected old files on newer indexes/tables/model archives.
            restored = base / "restored-data"
            shutil.copytree(backup, restored)
            if saved_hashes != tree_hashes(restored) or saved_hashes != tree_hashes(backup):
                raise RuntimeError("complete recovery copy hash mismatch")
            rolled_back = run("previous", "restore", restored)
            again = run("candidate", "reupgrade", restored)
            for record in (rolled_back, again):
                if record["resource_hashes"] != initial["resource_hashes"]:
                    raise RuntimeError("public/private resources changed during recovery")
            result.update(
                ok=True,
                complete_recovery_copy_verified=True,
                resources_unchanged=True,
                isolated_virtual_environments=True,
                user_data_accessed=False,
            )
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(result, indent=2) + "\n", "utf-8")
    print("PASS: clean install, HTTP/WS, preview/main, update and complete-data recovery")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, help="Optional current-format baseline wheel")
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--install-timeout", type=int, default=600)
    args = parser.parse_args()
    verify(args.previous, args.candidate, args.output, install_timeout=args.install_timeout)
