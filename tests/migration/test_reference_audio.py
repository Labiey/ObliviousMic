import numpy as np
import pytest
import soundfile as sf

from obliviousmic.profiles import ProfileStore
from obliviousmic.storage import digest_file


def test_private_tts_reference_and_metadata_are_scoped_and_verified(tmp_path):
    store = ProfileStore(tmp_path / "data")
    profile = store.create("Synthetic")
    source = tmp_path / "reference.wav"
    sf.write(source, np.full(48000, 0.1, np.float32), 16000)
    before = digest_file(source)
    info = store.add_artifact(
        profile["profile_id"],
        "example.tts",
        "reference_audio",
        source,
        {"prompt_text": "Synthetic prompt", "prompt_language": "en"},
        "user-audio",
    )
    assert info["private"] and digest_file(source) == before
    assert (
        store.artifact(profile["profile_id"], "reference_audio").read_bytes() == source.read_bytes()
    )
    metadata = store.artifact(
        profile["profile_id"], "reference_audio", "example.tts", metadata=True
    )
    assert metadata["compatibility"]["prompt_text"] == "Synthetic prompt"
    other = store.create("Other")["profile_id"]
    with pytest.raises((KeyError, ValueError)):
        store.artifact(other, "reference_audio", "example.tts")
    path = store.artifact(profile["profile_id"], "reference_audio", "example.tts")
    path.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="hash"):
        store.artifact(profile["profile_id"], "reference_audio", "example.tts", metadata=True)


def test_reference_audio_rejects_nonfinite_samples_and_ambiguous_owner(tmp_path):
    store = ProfileStore(tmp_path / "data")
    profile = store.create("Synthetic")["profile_id"]
    source = tmp_path / "bad.wav"
    sf.write(source, np.full(100, np.nan, np.float32), 16000, subtype="FLOAT")
    with pytest.raises(ValueError, match="finite"):
        store.add_artifact(profile, "example.tts", "reference_audio", source, {}, "synthetic")
    assert not store.get(profile)["modules"]
    sf.write(source, np.zeros(100, np.float32), 16000)
    for owner in ("example.a", "example.b"):
        store.add_artifact(profile, owner, "reference_audio", source, {}, "synthetic")
    with pytest.raises(ValueError, match="ambiguous"):
        store.artifact(profile, "reference_audio")
    assert store.artifact(profile, "reference_audio", "example.a").exists()
