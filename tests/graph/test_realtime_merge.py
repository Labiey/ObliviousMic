from fractions import Fraction
from threading import Event

import numpy as np
import pytest

from obliviousmic.audio_clock import CaptureClockAdapter
from obliviousmic.graph import dag_runtime
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle
from tests.graph.test_endpoints import audio, graph, registry
from tests.helpers import Identity, declaration, registration


def mix_plan():
    document = graph(
        [(key, "core.source") for key in ("a", "b", "c")]
        + [("merge", "core.merge"), ("out", "core.sink")],
        [(f"{key}.audio", f"merge.in{i}") for i, key in enumerate("abc", 1)]
        + [("merge.audio", "out.audio")],
    )
    return DAGCompiler(registry()).compile(document, AudioFormat(48000))


def output(result):
    return result.get("out", PortBundle()).ports.get("audio", ())


def test_live_mix_keeps_all_sources_audible_with_opposing_clock_drift():
    rate = 48000
    rates = {"a": -100, "b": 100, "c": 0}
    clocks = {key: CaptureClockAdapter(rate, 1) for key in rates}
    positions = dict.fromkeys(rates, 0)
    waveforms = {
        key: np.full((rate // 4 + 8, 1), value, np.float32)
        for key, value in zip(rates, (0.1, 0.2, 0.6), strict=True)
    }
    mixed_duration = Fraction(0)
    with DAGRuntime(mix_plan(), mode="realtime") as runtime:
        for tick in range(1, 3600 * 4 + 1):
            now = Fraction(tick, 4)
            inputs = {}
            for key, ppm in rates.items():
                end = tick * (rate // 4) * (1_000_000 + ppm) // 1_000_000
                clock = clocks[key]
                start = clock.output_frames
                samples = clock.process(
                    waveforms[key][: end - positions[key]],
                    position=positions[key],
                    observation=(end, float(now)),
                )
                positions[key] = end
                if len(samples):
                    inputs[key] = PortBundle.audio(
                        AudioPacket(samples, AudioFormat(rate), Fraction(start, rate))
                    )
            packets = output(runtime.process_endpoints(inputs, playout_time=now))
            if packets:
                assert packets[0].media_start == mixed_duration
                mixed_duration = packets[-1].media_end
            if tick > 3600 * 4 - 4:
                for packet in packets:
                    np.testing.assert_allclose(packet.samples, 0.3, atol=2e-5)
        assert mixed_duration > Fraction(359999, 100)
        assert not runtime.report()["merge_warnings"]
        for key, ppm in rates.items():
            assert clocks[key].report()["correction_ppm"] == pytest.approx(ppm, abs=12)


@pytest.mark.parametrize(("late", "port"), [("a", "in1"), ("c", "in3")])
def test_late_live_input_recovers_after_a_1400_ms_stall(late, port, monkeypatch):
    events = []
    monkeypatch.setattr(
        dag_runtime, "record", lambda kind, **details: events.append((kind, details))
    )
    rate, block = 48000, 480
    with DAGRuntime(mix_plan(), mode="realtime") as runtime:

        def send(keys, start, now):
            return output(
                runtime.process_endpoints(
                    {
                        key: audio(rate, block, start=start, value=0.6 if key == late else 0.15)
                        for key in keys
                    },
                    playout_time=now,
                )
            )

        first = send("abc", 0, Fraction(1, 100))
        assert sum(p.frames for p in first) == block
        other_inputs = set("abc") - {late}
        cursor = first[-1].media_end
        nblocks = 141
        for i in range(1, nblocks):
            for packet in send(other_inputs, i * block, Fraction(i + 1, 100)):
                assert packet.media_start == cursor
                np.testing.assert_allclose(packet.samples, 0.1)
                cursor = packet.media_end
        assert cursor > Fraction(12, 10)
        [warning] = runtime.report()["merge_warnings"]
        assert warning["port"] == port and warning["node_id"] == "merge"

        resumed = []
        for i in range(1, nblocks):
            resumed.extend(send(late, i * block, Fraction(nblocks, 100)))
        assert resumed[0].media_start == cursor
        assert resumed[-1].media_end == Fraction(nblocks, 100)
        for packet in resumed:
            np.testing.assert_allclose(packet.samples, 0.3, atol=1e-7)
        assert runtime.state == "running"
        [completed] = runtime.report()["merge_warnings"]
        assert completed["id"] == warning["id"] and completed["outcome"] == "recovered"
        assert [kind for kind, _ in events] == ["merge_input_late", "merge_input_recovered"]
        recovery = events[1][1]
        assert recovery["id"] == warning["id"] and recovery["started_at"] == warning["at"]
        assert recovery["discarded_frames"] == round(cursor * rate) - block
        assert recovery["silence_ms"] > 1200
        assert completed["silence_ms"] == recovery["silence_ms"]


def test_clock_tick_releases_queued_audio_and_finished_inputs_do_not_warn():
    rate, block = 48000, 480
    with DAGRuntime(mix_plan(), mode="realtime") as runtime:
        runtime.process_endpoints({"a": audio(rate, block)}, playout_time=0)
        assert not output(runtime.end_sources(["c"]))
        deadline = runtime.merge_waits["merge"]
        assert not output(runtime.process_endpoints({}, playout_time=deadline))
        [packet] = output(runtime.process_endpoints({}, playout_time=deadline + Fraction(1, 200)))
        assert packet.frames == block // 2
        assert [event["port"] for event in runtime.report()["merge_warnings"]] == ["in2"]
        # The recovered packet straddles the current output cursor. Only its new half is mixed.
        [tail] = output(runtime.process_endpoints({"b": audio(rate, block)}, playout_time=deadline))
        assert tail.media_start == packet.media_end
        assert tail.frames == block // 2
        np.testing.assert_allclose(tail.samples, 0.4 / 3)
        assert runtime.flush_endpoints() == {}


def test_merge_diagnostic_separates_pending_audio_from_an_in_flight_call(monkeypatch):
    entered, release = Event(), Event()
    spec = declaration("test.slow_dsp", rates=(48000,), async_process=True)

    class SlowDSP(Identity):
        def process(self, bundle):
            entered.set()
            assert release.wait(3)
            return bundle

    modules = registry()
    modules.register(registration(spec, lambda: SlowDSP(spec)))
    document = graph(
        [
            ("mic", "core.source"),
            ("app", "core.source"),
            ("dsp", "test.slow_dsp"),
            ("mix", "core.merge"),
            ("out", "core.sink"),
        ],
        [
            ("mic.audio", "dsp.audio"),
            ("dsp.audio", "mix.in1"),
            ("app.audio", "mix.in2"),
            ("mix.audio", "out.audio"),
        ],
    )
    logged = []
    monkeypatch.setattr(dag_runtime, "record", lambda kind, **data: logged.append((kind, data)))
    plan = DAGCompiler(modules).compile(document, AudioFormat(48000))
    with DAGRuntime(plan, mode="realtime") as runtime:
        try:
            runtime.process_endpoints({"mic": audio(48000, 480)}, playout_time=Fraction(1, 100))
            assert entered.wait(1)
            runtime.process_endpoints(
                {"mic": audio(48000, 480, start=480), "app": audio(48000, 480)},
                playout_time=Fraction(1, 50),
            )
            result = runtime.process_endpoints(
                {}, playout_time=runtime.merge_waits["mix"] + Fraction(1, 100)
            )
            assert sum(p.frames for p in output(result)) == 480
            [(kind, report)] = logged
            assert kind == "merge_input_late" and report["port"] == "in1"
            assert report["inputs"] == {
                "in1": {"latest_media_ms": None, "queued_ms": 0},
                "in2": {"latest_media_ms": 10, "queued_ms": 10},
            }
            assert report["upstream"]["mic"] == {"submitted_media_ms": 20.0}
            dsp = report["upstream"]["dsp"]
            assert dsp["pending_frames"] == 480 and dsp["oldest_pending_ms"] >= 0
            assert dsp["current_call"]["state"] == "running"
            assert dsp["current_call"]["execution_ms"] > 0
            assert dsp["output_media_ms"] == {}
        finally:
            release.set()
