"""Native profile storage and per-module private artifact contracts."""

import json
import os
import re
import shutil
import uuid
from pathlib import Path
from threading import RLock

import numpy as np

from .storage import atomic_json, contained, default_data_root, digest_file, identifier, utc_now


def profile_id(value):
    parsed = uuid.UUID(value)
    if str(parsed) != value or parsed.version != 4:
        raise ValueError("profile id must be a canonical UUIDv4")
    return value


def display_name(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 128
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("invalid name")
    return value.strip()


def validate_embedding(path):
    vector = np.load(path, allow_pickle=False)
    if vector.dtype != np.float32 or vector.ndim != 1 or not 1 <= len(vector) <= 8192:
        raise ValueError("embedding dtype/shape invalid")
    if not np.isfinite(vector).all() or not np.isclose(
        np.linalg.norm(vector), 1, rtol=1e-4, atol=1e-4
    ):
        raise ValueError("embedding must be finite and L2-normalized")
    return vector


def validate_private_core(path):
    import onnx

    model = onnx.load(path, load_external_data=False)
    onnx.checker.check_model(model)
    if any(t.data_location == onnx.TensorProto.EXTERNAL for t in model.graph.initializer):
        raise ValueError("external-data models must be explicitly imported as one verified package")
    names = {v.name for v in model.graph.input}
    tensors = {t.name: t for t in model.graph.initializer}
    if (
        "enroll_mag" in names
        or "enroll_mag" not in tensors
        or list(tensors["enroll_mag"].dims) != [1, 257, 376]
    ):
        raise ValueError("private core enrollment contract mismatch")
    if not {"mix_real", "mix_imag"} <= names or not {"est_real", "est_imag"} <= {
        v.name for v in model.graph.output
    }:
        raise ValueError("private core mixture/output ABI mismatch")
    if len(model.graph.input) != 14 or len(model.graph.output) != 14:
        raise ValueError("private core must carry twelve explicit recurrent states")
    for value in list(model.graph.input)[:2] + list(model.graph.output)[:2]:
        tensor = value.type.tensor_type
        dims = list(tensor.shape.dim)
        if tensor.elem_type != onnx.TensorProto.FLOAT or len(dims) != 2 or dims[0].dim_value != 257:
            raise ValueError("private core spectrum must be float32 [257, frames]")
    for value in list(model.graph.input)[2:]:
        tensor = value.type.tensor_type
        if tensor.elem_type != onnx.TensorProto.FLOAT or [
            d.dim_value for d in tensor.shape.dim
        ] != [1, 32, 256]:
            raise ValueError("private core recurrent state shape/type mismatch")
    for value in list(model.graph.output)[2:]:
        tensor = value.type.tensor_type
        dims = list(tensor.shape.dim)
        # Frozen LSTM export has a symbolic middle output dimension. Inputs remain
        # fixed [1,32,256]; runtime checks the actual carried arrays before reuse.
        if (
            tensor.elem_type != onnx.TensorProto.FLOAT
            or len(dims) != 3
            or dims[0].dim_value != 1
            or dims[2].dim_value != 256
            or not (dims[1].dim_value == 32 or dims[1].dim_param)
        ):
            raise ValueError("private core recurrent output shape/type mismatch")


def validate_reference_audio(path):
    import soundfile as sf

    with sf.SoundFile(path) as audio:
        if (
            audio.format not in {"WAV", "WAVEX", "FLAC"}
            or not 8000 <= audio.samplerate <= 192000
            or not 1 <= audio.channels <= 2
            or not 0 < audio.frames <= audio.samplerate * 120
        ):
            raise ValueError(
                "reference audio must be WAV/FLAC, mono/stereo and at most 120 seconds"
            )
        for samples in audio.blocks(blocksize=65536, dtype="float32", always_2d=True):
            if not np.isfinite(samples).all() or np.max(np.abs(samples), initial=0) > 1.0001:
                raise ValueError("reference audio PCM must be finite and normalized")


class ProfileStore:
    def __init__(self, root=None):
        self.root = Path(root or default_data_root()).resolve()
        self.directory = contained(self.root, "profiles")
        self.lock = RLock()

    def directory_for(self, pid):
        return contained(self.directory, profile_id(pid))

    def get(self, pid):
        record = json.loads(contained(self.directory_for(pid), "profile.json").read_text("utf-8"))
        if record["profile_id"] != pid or record["profile_schema"] != 1:
            raise ValueError("invalid managed profile record")
        return record

    def list(self):
        if not self.directory.exists():
            return []
        result = []
        for folder in self.directory.iterdir():
            if folder.name.startswith(".") or not (folder / "profile.json").is_file():
                continue
            try:
                record = self.get(folder.name)
                result.append(
                    {
                        "profile_id": record["profile_id"],
                        "name": record["name"],
                        "modules": list(record["modules"]),
                        "artifacts": {m: list(a) for m, a in record["modules"].items()},
                        "updated_at": record["updated_at"],
                    }
                )
            except (ValueError, KeyError, OSError):
                result.append({"profile_id": folder.name, "status": "invalid"})
        return result

    def create(self, name, *, module_id=None):
        name = display_name(name)
        pid = str(uuid.uuid4())
        record = {
            "profile_schema": 1,
            "profile_id": pid,
            "name": name,
            "created_at": utc_now(),
            "updated_at": utc_now(),
            "modules": {},
        }
        if module_id:
            record["archive_module_id"] = identifier(module_id)
        atomic_json(contained(self.directory_for(pid), "profile.json"), record)
        return record

    def rename(self, pid, name):
        with self.lock:
            record = self.get(pid)
            record.update(name=display_name(name), updated_at=utc_now())
            atomic_json(contained(self.directory_for(pid), "profile.json"), record)
            return record

    def rename_archive(self, pid, module_id, name):
        with self.lock:
            record = self.get(pid)
            record.setdefault("archive_names", {})[identifier(module_id)] = display_name(name)
            record["updated_at"] = utc_now()
            atomic_json(contained(self.directory_for(pid), "profile.json"), record)
            return record

    def delete_archive(self, pid, module_id):
        """Remove only this module's archive and unshared private artifacts.

        Callers must first reject parameter/graph/runtime references. Keep the
        small owner record so auxiliary artifacts cannot become newly advertised
        as independent archives after deleting their primary archive.
        """
        module_id = identifier(module_id)
        with self.lock:
            record = self.get(pid)
            candidates = {
                self.artifact_path(artifact)
                for artifact in record["modules"].get(module_id, {}).values()
            }
            # A content-addressed file can be shared by several owner records.
            shared = set()
            for summary in self.list():
                other = self.get(summary["profile_id"])
                for mid, artifacts in other["modules"].items():
                    if summary["profile_id"] == pid and mid == module_id:
                        continue
                    for artifact in artifacts.values():
                        shared.add(self.artifact_path(artifact))
            record["modules"].pop(module_id, None)
            record.get("archive_names", {}).pop(module_id, None)
            deleted = record.setdefault("deleted_archive_modules", [])
            if module_id not in deleted:
                deleted.append(module_id)
            record["updated_at"] = utc_now()
            atomic_json(contained(self.directory_for(pid), "profile.json"), record)
            for path in candidates - shared:
                path.unlink(missing_ok=True)
                path.with_suffix(path.suffix + ".manifest.json").unlink(missing_ok=True)

    def delete(self, pid):
        with self.lock:
            self.get(pid)
            folder = self.directory_for(pid)
            contained(folder, "profile.json").unlink()
            if not any(folder.iterdir()):
                folder.rmdir()

    def _copy_artifact(
        self,
        pid,
        module,
        kind,
        source,
        compatibility,
        source_model_id,
        preprocess_version="unspecified-v1",
        module_version="1.0.0",
    ):
        if kind == "embedding":
            validate_embedding(source)
        elif kind == "baked_core":
            validate_private_core(source)
        elif kind == "reference_audio":
            validate_reference_audio(source)
        else:
            raise ValueError("unsupported private artifact kind")
        digest = digest_file(source)
        path = contained(
            self.root,
            "modules",
            identifier(module),
            "resources",
            "private",
            digest,
            Path(source).name,
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            temporary = path.with_suffix(path.suffix + ".partial")
            try:
                shutil.copyfile(source, temporary)
                if digest_file(temporary) != digest:
                    raise ValueError("source artifact changed during copy")
                os.replace(temporary, path)
            finally:
                temporary.unlink(missing_ok=True)
        manifest = {
            "artifact_kind": kind,
            "module_id": module,
            "module_version": module_version,
            "format_version": 1,
            "source_model_id": source_model_id,
            "sha256": digest,
            "created_at": utc_now(),
            "profile_id": pid,
            "compatibility": compatibility,
            "preprocessing_version": preprocess_version,
            "private": True,
            "storage_path": str(path.relative_to(self.root)),
        }
        atomic_json(path.with_suffix(path.suffix + ".manifest.json"), manifest)
        return manifest

    def add_artifact(
        self,
        pid,
        module,
        kind,
        source,
        compatibility,
        source_model_id,
        preprocess_version="v1",
        *,
        module_version="1.0.0",
        producer_module_id=None,
    ):
        with self.lock:
            record = self.get(pid)
            artifact = self._copy_artifact(
                pid,
                module,
                kind,
                source,
                compatibility,
                source_model_id,
                preprocess_version,
                module_version,
            )
            if producer_module_id:
                artifact["producer_module_id"] = identifier(producer_module_id)
                path = self.artifact_path(artifact)
                atomic_json(path.with_suffix(path.suffix + ".manifest.json"), artifact)
            record["modules"].setdefault(module, {})[kind] = artifact
            if module in record.get("deleted_archive_modules", []):
                record["deleted_archive_modules"].remove(module)
            record["updated_at"] = utc_now()
            atomic_json(contained(self.directory_for(pid), "profile.json"), record)
            return artifact

    def artifact(self, pid, kind, module_id=None, *, metadata=False):
        record = self.get(pid)
        if module_id is None:
            module_id = {
                "embedding": "org.obliviousmic.campplus",
                "baked_core": "org.obliviousmic.bsrnn",
            }.get(kind)
        if module_id is None:
            owners = [key for key, artifacts in record["modules"].items() if kind in artifacts]
            if len(owners) != 1:
                raise ValueError("private artifact owner is missing or ambiguous")
            module_id = owners[0]
        manifest = record["modules"][identifier(module_id)][kind]
        path = self.artifact_path(manifest)
        if digest_file(path) != manifest["sha256"] or manifest["profile_id"] != pid:
            raise ValueError("private artifact hash/owner mismatch")
        if metadata:
            return manifest
        return validate_embedding(path) if kind == "embedding" else path

    def artifact_path(self, manifest):
        try:
            path = contained(self.root, manifest["storage_path"])
        except KeyError:
            raise ValueError("missing private artifact storage path") from None
        parts = path.relative_to(self.root).parts
        if (
            len(parts) != 6
            or parts[0] != "modules"
            or parts[2:4] != ("resources", "private")
            or parts[4] != manifest["sha256"]
        ):
            raise ValueError("invalid private artifact storage path")
        return path


class AssetStore:
    def __init__(self, root=None):
        self.root = Path(root or default_data_root()).resolve()
        self.directory = contained(self.root, "assets", "sha256")

    def metadata_paths(self):
        return [
            *self.root.glob("modules/*/resources/public/*/manifest.json"),
            *self.directory.glob("*/manifest.json"),
        ]

    def metadata_path(self, asset_id):
        matches = list(self.root.glob(f"modules/*/resources/public/{asset_id}/manifest.json"))
        return matches[0] if matches else contained(self.directory, asset_id, "manifest.json")

    def import_public(
        self,
        path,
        *,
        expected_sha256,
        module_id,
        source_model_id,
        license,
        source_url,
        asset_format="onnx",
    ):
        if (
            not re.fullmatch(r"[a-f0-9]{64}", expected_sha256)
            or digest_file(path) != expected_sha256
        ):
            raise ValueError("public model hash mismatch")
        if not license or not source_url:
            raise ValueError("public asset requires source and license")
        filenames = {
            "onnx": "model.onnx",
            "binary": "asset.bin",
            "json": "asset.json",
            "text": "asset.txt",
        }
        if asset_format not in filenames:
            raise ValueError("unsupported public asset format")
        compatibility = {}
        if asset_format == "onnx":
            import onnx

            model = onnx.load(path, load_external_data=False)
            onnx.checker.check_model(model)
            if any(
                t.data_location == onnx.TensorProto.EXTERNAL or "enroll" in t.name.lower()
                for t in model.graph.initializer
            ):
                raise ValueError("public asset contains private enrollment/external data")
            compatibility = {
                "inputs": [v.name for v in model.graph.input],
                "outputs": [v.name for v in model.graph.output],
            }
        elif asset_format in {"json", "text"}:
            if Path(path).stat().st_size > 16 * 1024 * 1024:
                raise ValueError("text model resource exceeds 16 MiB")
            text = Path(path).read_text("utf-8")
            if "\x00" in text:
                raise ValueError("text model resource contains NUL")
            if asset_format == "json":
                json.loads(text)
        folder = contained(
            self.root, "modules", identifier(module_id), "resources", "public", expected_sha256
        )
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / filenames[asset_format]
        if destination.exists() and digest_file(destination) != expected_sha256:
            raise ValueError("cached public asset is corrupt")
        if not destination.exists():
            temporary = folder / (uuid.uuid4().hex + ".partial")
            try:
                shutil.copyfile(path, temporary)
                if digest_file(temporary) != expected_sha256:
                    raise ValueError("public source changed during import")
                os.replace(temporary, destination)
            finally:
                temporary.unlink(missing_ok=True)
        metadata = {
            "artifact_kind": "public_model" if asset_format == "onnx" else "public_data",
            "asset_format": asset_format,
            "storage_file": destination.name,
            "module_id": identifier(module_id),
            "module_version": "1.0.0",
            "format_version": 1,
            "source_model_id": source_model_id,
            "sha256": expected_sha256,
            "created_at": utc_now(),
            "license": license,
            "source_url": source_url,
            "private": False,
            "compatibility": compatibility,
        }
        atomic_json(folder / "manifest.json", metadata)
        return metadata

    def resolve(self, asset_id, pid=""):
        if not re.fullmatch(r"[a-f0-9]{64}", asset_id):
            raise ValueError("asset id must be SHA256")
        if pid:
            store = ProfileStore(self.root)
            record = store.get(pid)
            for module in record["modules"].values():
                for manifest in module.values():
                    if manifest["sha256"] == asset_id:
                        path = store.artifact_path(manifest)
                        if digest_file(path) != asset_id:
                            raise ValueError("private artifact is corrupt")
                        return path
            raise ValueError("asset does not belong to selected profile")
        metadata_path = self.metadata_path(asset_id)
        folder = metadata_path.parent
        metadata = json.loads(metadata_path.read_text("utf-8"))
        filename = metadata.get("storage_file")
        if filename not in {"model.onnx", "asset.bin", "asset.json", "asset.txt"}:
            raise ValueError("invalid public asset storage file")
        path = contained(folder, filename)
        if digest_file(path) != asset_id:
            raise ValueError("public asset is corrupt")
        return path
