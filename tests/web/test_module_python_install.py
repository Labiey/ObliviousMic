import csv
import io
import json
import sys
import sysconfig
import zipfile
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from importlib import metadata
from threading import Thread

import pytest

from obliviousmic import module_dependencies as installation
from obliviousmic.jobs import JobFailed
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import ModuleRegistry
from obliviousmic.sdk.errors import PublicModuleError
from obliviousmic.web.service import WebService
from tests.web.test_api import bundle, client, login, wait


def make_wheel(folder, project, version="1.0", *, needs=(), tag="py3-none-any"):
    name = project.replace("-", "_")
    dist = f"{name}-{version}.dist-info"
    path = folder / f"{name}-{version}-{tag}.whl"
    folder.mkdir(exist_ok=True, parents=True)
    files = {
        f"{name}.py": f"VERSION = {version!r}\n",
        f"{dist}/METADATA": (
            f"Metadata-Version: 2.1\nName: {project}\nVersion: {version}\n"
            + "".join(f"Requires-Dist: {req}\n" for req in needs)
            + "\n"
        ),
        f"{dist}/WHEEL": f"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: {tag}\n",
    }
    record = io.StringIO()
    csv.writer(record, lineterminator="\n").writerows(
        (filename, "", "") for filename in [*files, f"{dist}/RECORD"]
    )
    with zipfile.ZipFile(path, "w") as wheel:
        for filename, content in files.items():
            wheel.writestr(filename, content)
        wheel.writestr(f"{dist}/RECORD", record.getvalue())
    return path


def with_requirements(path, requirement, wheels=(), *, requires_python=">=3.11", source=""):
    bundle(path)
    with zipfile.ZipFile(path) as source_zip:
        files = {name: source_zip.read(name) for name in source_zip.namelist()}
    doc = json.loads(files["obliviousmic.module.json"])
    doc["requirements"] = "requirements.txt"
    doc["runtime"]["python"] = {"requires_python": requires_python}
    files["obliviousmic.module.json"] = json.dumps(doc)
    files["requirements.txt"] = requirement
    files["runtime.py"] = source.encode() + files["runtime.py"]
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        for wheel in wheels:
            archive.write(wheel, "wheelhouse/" + wheel.name)
    return path


@pytest.fixture
def scratch_site(tmp_path, monkeypatch):
    # Use real pip to resolve and unpack. Publish only inside this fake venv.
    venv = tmp_path / "venv"
    site = venv / "site-packages"
    site.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(venv))
    monkeypatch.setattr(sys, "path", sys.path.copy())
    real_get_path = sysconfig.get_path
    monkeypatch.setattr(
        sysconfig, "get_path", lambda name: str(site) if name == "purelib" else real_get_path(name)
    )
    return site


def test_local_module_upload_installs_complete_wheelhouse_without_a_network_index(
    tmp_path, scratch_site, monkeypatch
):
    wheels = tmp_path / "wheels"
    parent = make_wheel(wheels, "obmic-test-offline-main", needs=("obmic-test-offline-child",))
    child = make_wheel(wheels, "obmic-test-offline-child")
    package = with_requirements(
        tmp_path / "offline.obmic.zip",
        "obmic-test-offline-main==1.0\n",
        [parent, child],
        source="import obmic_test_offline_child\n",
    )
    real_pip = installation._pip

    def offline(*args, **kwargs):
        assert kwargs["offline"]
        return real_pip(*args, **kwargs)

    monkeypatch.setattr(installation, "_pip", offline)
    service = WebService(tmp_path / "data")
    try:
        with client(service) as c:
            login(c)
            uploaded = c.post(
                "/api/v1/uploads",
                data={"kind": "bundle"},
                files={"file": (package.name, package.read_bytes(), "application/zip")},
            ).json()
            job = c.post(
                "/api/v1/packages/install",
                json={"file_id": uploaded["file_id"], "trusted": True},
            ).json()
            assert wait(service, job)["state"] == "completed"
        assert metadata.version("obmic-test-offline-child") == "1.0"
        assert len(list(scratch_site.glob("*.pth"))) == 1
        assert PluginManager(service.root, ModuleRegistry()).restore() == []
    finally:
        service.close()
        sys.modules.pop("obmic_test_offline_child", None)


def test_network_fallback_reuses_compatible_local_wheel(tmp_path, scratch_site, monkeypatch):
    local = make_wheel(tmp_path / "local", "obmic-test-mixed-local")
    wrong = make_wheel(tmp_path / "local", "obmic-test-mixed-remote", tag="cp27-cp27-win32")
    remote = tmp_path / "index"
    for project, version in [("obmic-test-mixed-local", "2.0"), ("obmic-test-mixed-remote", "1.0")]:
        endpoint = remote / "simple" / project
        wheel = make_wheel(endpoint, project, version)
        (endpoint / "index.html").write_text(f'<a href="{wheel.name}">{wheel.name}</a>', "utf-8")
    package = with_requirements(
        tmp_path / "mixed.obmic.zip",
        "obmic-test-mixed-local\nobmic-test-mixed-remote\n",
        [local, wrong],
    )
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), partial(SimpleHTTPRequestHandler, directory=remote)
    ) as index:
        thread = Thread(target=index.serve_forever, daemon=True)
        thread.start()
        try:
            monkeypatch.setattr(
                installation, "_INDEX_URL", f"http://127.0.0.1:{index.server_port}/simple/"
            )
            PluginManager(tmp_path / "data", ModuleRegistry()).install(package, trusted=True)
        finally:
            index.shutdown()
            thread.join()
    assert metadata.version("obmic-test-mixed-local") == "1.0"
    assert metadata.version("obmic-test-mixed-remote") == "1.0"


def test_shared_version_conflict_never_publishes_environment_or_module(tmp_path, scratch_site):
    package = with_requirements(tmp_path / "conflict.obmic.zip", "numpy==0.1\n")
    manager = PluginManager(tmp_path / "data", ModuleRegistry())
    with pytest.raises(JobFailed) as failure:
        manager.install(package, trusted=True)
    assert failure.value.code == "module_dependency_conflict"
    assert failure.value.result == {
        "conflicts": [
            {"name": "numpy", "installed": metadata.version("numpy"), "required": "==0.1"}
        ]
    }
    assert not list(scratch_site.glob("*.pth"))
    assert not manager.discover()


def test_requirements_cannot_configure_pip_sources(tmp_path):
    package = with_requirements(tmp_path / "invalid.obmic.zip", "--index-url https://example.org")
    manager = PluginManager(tmp_path / "data", ModuleRegistry())
    with pytest.raises(PublicModuleError, match="module_requirements_invalid"):
        manager.install(package, trusted=True)


def test_module_python_requirement_is_checked_before_install(tmp_path):
    package = with_requirements(tmp_path / "python.obmic.zip", "", requires_python=">=9")
    manager = PluginManager(tmp_path / "data", ModuleRegistry())
    with pytest.raises(JobFailed, match="module_python_incompatible"):
        manager.install(package, trusted=True)
