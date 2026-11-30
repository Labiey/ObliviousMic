from types import SimpleNamespace

import pytest

from obliviousmic import audio_scheduling


def test_audio_worker_reverts_its_full_width_mmcss_handle_even_on_exception(monkeypatch):
    handle, reverted = 0x12345678ABCDEF00, []
    api = SimpleNamespace(
        AvSetMmThreadCharacteristicsW=lambda task, index: handle if task == "Pro Audio" else None,
        AvRevertMmThreadCharacteristics=lambda value: reverted.append(value) or True,
    )
    monkeypatch.setattr(audio_scheduling.sys, "platform", "win32")
    monkeypatch.setattr(audio_scheduling, "_load_avrt", lambda: api)
    policy = audio_scheduling.AudioScheduling()
    with pytest.raises(ValueError):
        with policy:
            assert policy.report()["state"] == "active"
            raise ValueError("audio failure")
    assert reverted == [handle]
    assert policy.report()["state"] == "reverted"


def test_missing_mmcss_is_a_reported_fallback_without_blocking_audio(monkeypatch):
    monkeypatch.setattr(audio_scheduling.sys, "platform", "win32")

    def unavailable():
        raise OSError("no multimedia scheduling service")

    monkeypatch.setattr(audio_scheduling, "_load_avrt", unavailable)
    with audio_scheduling.AudioScheduling() as policy:
        assert policy.report()["state"] == "unavailable"
    assert not policy.report()["registration_succeeded"]


def test_other_platform_keeps_normal_scheduling_without_loading_windows_api(monkeypatch):
    monkeypatch.setattr(audio_scheduling.sys, "platform", "linux")
    with audio_scheduling.AudioScheduling() as policy:
        assert policy.report()["state"] == "unsupported"
