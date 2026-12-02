"""Generic media-timed boolean audio Gate with fades and an optional watchdog."""

from collections import deque
from dataclasses import replace
from fractions import Fraction
from math import ceil
from time import monotonic

import numpy as np

from obliviousmic.diagnostics import RuntimeFault
from obliviousmic.graph.primitives import Primitive
from obliviousmic.plugins.declaration import audio, data_port, manifest, parameter, settings
from obliviousmic.sdk import FlushResult, Latency, Manifest, ModuleRegistration, PortBundle

from .envelope import _GainEnvelope

BLOCK_FRAMES = 160


class Gate(Primitive):
    MANIFEST = manifest(
        "core.gate",
        [audio(), data_port("control", "control")],
        [audio()],
        preferred_block_frames=BLOCK_FRAMES,
        exact_block_frames=BLOCK_FRAMES,
        allow_partial_eos=True,
        max_tail_frames=262144,
    )
    MANIFEST["runtime"]["entrypoint"] = "obliviousmic.plugins.gate.runtime:Gate"
    SCHEMA = settings(
        {
            "attack_ms": parameter("number", 0, minimum=0, maximum=1000, unit="ms"),
            "release_ms": parameter("number", 0, minimum=0, maximum=1000, unit="ms"),
            "onset_protection_ms": parameter(
                "integer", 200, minimum=0, maximum=1000, multipleOf=10, unit="ms"
            ),
            "control_timeout_ms": parameter(
                "number",
                0,
                "hot",
                minimum=0,
                maximum=60000,
                unit="ms",
                workbench_control="knob",
            ),
            "max_wait_ms": parameter(
                "number",
                700,
                minimum=0,
                maximum=3000,
                unit="ms",
                advanced=True,
                visible_when={"onset_protection_ms": [0]},
            ),
            "max_hold_frames": parameter(
                "integer", 65536, minimum=160, maximum=262144, advanced=True
            ),
            "max_events": parameter("integer", 4096, minimum=1, maximum=4096, advanced=True),
        }
    )

    def prepare(self, context, config):
        self.format = context.inputs["audio"]
        if context.outputs["audio"] != self.format:
            raise ValueError("Gate must preserve its input audio format")
        rate = self.format.sample_rate
        hold_ms = config["onset_protection_ms"] or config["max_wait_ms"]
        required = ceil(Fraction(str(hold_ms)) * rate / 1000) + BLOCK_FRAMES
        if config["max_hold_frames"] < required:
            raise ValueError("Gate audio budget is too small at the negotiated sample rate")
        self.protection_frames = round(Fraction(config["onset_protection_ms"] * rate, 1000))
        self.protection = Fraction(self.protection_frames, rate)
        self.envelope = _GainEnvelope(
            hop_samples=BLOCK_FRAMES,
            sample_rate=rate,
            attack_ms=config["attack_ms"],
            release_ms=config["release_ms"],
        )
        super().prepare(context, config)

    def reset(self, reason):
        self.audio, self.controls = deque(), []
        self.order = 0
        self.watermark, self.emitted = Fraction(0), None
        self.latest_input_start = Fraction(0)
        self.output_cursor = None
        self.audio_frames = 0
        self.priming_left = getattr(self, "protection_frames", 0)
        self.flushed = False
        self.muted_frames = 0
        self.monitor = {"opened": False, "reason": "waiting"}
        if hasattr(self, "envelope"):
            self._close_envelope()

    def _close_envelope(self):
        self.envelope.reset()
        self.envelope._gain = self.envelope._ramp_from = self.envelope._ramp_to = 0.0
        self.envelope._last_open = False

    def stop(self):
        self.reset("stop")

    def process(self, bundle):
        received = monotonic()
        for control in bundle.ports.get("control", ()):
            if control.target_port not in {
                "audio",
                "gate.audio",
                self.context.node_instance_id + ".audio",
            }:
                raise ValueError("control targets a different port")
            if type(control.value) is not bool:
                raise ValueError("Gate control value must be boolean")
            original_time = control.effective_from
            if self.emitted is not None and control.effective_from < self.emitted:
                if control.late_policy == "stop_route":
                    raise RuntimeFault("gate_late_control")
                if control.late_policy == "mute":
                    control = replace(control, effective_from=self.emitted, value=False)
                elif control.late_policy == "apply_next":
                    control = replace(control, effective_from=self.emitted)
                else:
                    continue
            self.order += 1
            # Receipt stays local: control packets need no expiry fields.
            self.controls.append((control, received, self.order, original_time))
        if len(self.controls) > self.config["max_events"]:
            raise RuntimeFault("gate_event_overflow", limit_events=self.config["max_events"])
        outputs = []
        for p in bundle.ports.get("audio", ()):
            if self.output_cursor is None:
                self.output_cursor = p.media_start
            # Own raw PCM until it is gated; source/device buffers may be reused.
            self.audio.append(p.with_samples(p.samples.copy()))
            self.audio_frames += p.frames
            if self.audio_frames > self.config["max_hold_frames"]:
                raise RuntimeFault(
                    "gate_audio_overflow",
                    queued_frames=self.audio_frames,
                    limit_frames=self.config["max_hold_frames"],
                )
            self.watermark = max(self.watermark, p.media_end)
            self.latest_input_start = p.media_start
            if self.priming_left:
                frames = min(self.priming_left, p.frames)
                outputs.append(self._silence(p, frames))
                self.priming_left -= frames
                self.monitor = {"opened": False, "reason": "onset_buffering"}
            outputs.extend(self._emit_ready(False))
        if not bundle.ports.get("audio"):
            outputs.extend(self._emit_ready(False))
        return PortBundle({"audio": tuple(outputs)})

    def _silence(self, packet, frames):
        result = packet.with_samples(
            np.zeros((frames, self.format.channels), np.float32), media_start=self.output_cursor
        )
        self.output_cursor = result.media_end
        return result

    @staticmethod
    def _key(item):
        control, _received, order, _original = item
        return control.effective_from, control.priority, order

    def _decision(self, packet):
        # Normal closes keep their media time. Opens may reach back only into
        # the protected, not-yet-emitted raw audio. Repeated false heartbeats
        # must not shadow a later true within this look-ahead window.
        horizon = min(self.latest_input_start, packet.media_start + self.protection)
        winners = {}
        for item in self.controls:
            time = item[0].effective_from
            if time <= horizon and (
                time not in winners or self._key(item) > self._key(winners[time])
            ):
                winners[time] = item
        applicable = [v for time, v in winners.items() if time <= packet.media_start]
        selected = max(applicable, key=self._key) if applicable else None
        ahead = [v for time, v in winners.items() if time > packet.media_start and v[0].value]
        if ahead:
            selected = max(ahead, key=self._key)
        heartbeat = max(winners.values(), key=self._key) if winners else None
        expired = False
        if heartbeat is not None and self.config["control_timeout_ms"]:
            _control, received, _order, original = heartbeat
            age = (
                monotonic() - received
                if self.context.mode == "realtime"
                else float(horizon - original)
            )
            expired = age >= self.config["control_timeout_ms"] / 1000
        return selected, expired

    def _emit_ready(self, eos):
        outputs = []
        while self.audio:
            p = self.audio[0]
            if not eos and self.audio_frames - p.frames < self.protection_frames:
                break
            latest, expired = self._decision(p)
            waited = (
                self.watermark - p.media_end >= Fraction(str(self.config["max_wait_ms"])) / 1000
            )
            if latest is None and not self.protection_frames and not waited and not eos:
                break
            self.audio.popleft()
            self.audio_frames -= p.frames
            if expired:
                opened, reason = False, "control_timeout"
            elif latest is None:
                opened, reason = False, "decision_timeout"
            else:
                opened = latest[0].value
                reason = "manual_open" if opened else "manual_closed"
            if reason in {"control_timeout", "decision_timeout"}:
                self._close_envelope()
            self.monitor = {"opened": opened, "reason": reason}
            kind, gains = self.envelope.plan(opened, frames=p.frames)
            samples = (
                p.samples
                if kind == "pass"
                else np.multiply(p.samples, gains[:, None])
                if kind == "ramp"
                else np.zeros_like(p.samples)
            )
            output = p.with_samples(samples, media_start=self.output_cursor)
            outputs.append(output)
            self.output_cursor = output.media_end
            self.emitted = p.media_end
            if not opened:
                self.muted_frames += p.frames
            old = [item for item in self.controls if item[0].effective_from <= self.emitted]
            self.controls = ([max(old, key=self._key)] if old else []) + [
                item for item in self.controls if item[0].effective_from > self.emitted
            ]
        return outputs

    def report_monitor(self):
        return {
            **self.monitor,
            "muted_frames": self.muted_frames,
            "waiting_frames": self.audio_frames,
            "control_timeout_ms": self.config["control_timeout_ms"],
            "onset_protection_ms": self.config["onset_protection_ms"],
        }

    def report_latency(self):
        return Latency(
            self.protection or Fraction(str(self.config["max_wait_ms"])) / 1000,
            content_delay_seconds=self.protection,
        )

    def flush(self):
        if self.flushed or not self.audio:
            return FlushResult()
        outputs = []
        while self.priming_left:
            frames = min(BLOCK_FRAMES, self.priming_left)
            outputs.append(self._silence(self.audio[0], frames))
            self.priming_left -= frames
        outputs.extend(self._emit_ready(True))
        self.flushed = True
        return FlushResult(PortBundle({"audio": tuple(outputs)}))


def registration():
    return ModuleRegistration(Manifest(Gate.MANIFEST), Gate.SCHEMA, Gate)
