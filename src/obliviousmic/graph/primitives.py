"""Merge and Delay primitives with bounded media-aligned buffers."""

from collections import deque
from dataclasses import dataclass, field
from fractions import Fraction

import numpy as np

from obliviousmic.diagnostics import RuntimeFault, record
from obliviousmic.plugins.declaration import audio, manifest, parameter, settings
from obliviousmic.sdk import (
    FlushResult,
    Latency,
    Manifest,
    ModuleRegistration,
    PortBundle,
    PrepareContext,
)

MAX_OVERLAY_QUEUE_FRAMES = 8_388_608


class Primitive:
    def describe(self):
        return self.MANIFEST

    def prepare(self, context, config):
        self.context = context
        self.config = dict(config)
        self.reset("prepare")

    def start(self, stream):
        self.reset("start")

    def update_parameters(self, change):
        self.config.update(change)

    def report_latency(self):
        return Latency()

    def flush(self):
        return FlushResult()

    def reset(self, reason):
        pass

    def stop(self):
        pass

    def dispose(self):
        self.reset("dispose")


@dataclass(frozen=True)
class MergePrepareContext(PrepareContext):
    """Extra timing information for the built-in Merge without changing Module API v1."""

    on_demand_audio_inputs: frozenset[str] = frozenset()
    timing: "MergeTiming | None" = None


@dataclass
class MergeTiming:
    """The DAG supplies the session deadline and consumes transitions after each call."""

    due: Fraction | None = None
    next_due: Fraction | None = None
    ended_inputs: frozenset[str] = frozenset()
    transitions: list[dict] = field(default_factory=list)


class Merge(Primitive):
    """Align continuous inputs and mix generated audio into the next output block."""

    INPUTS = [audio(f"in{i}") for i in range(1, 9)]
    for _port in INPUTS[2:]:
        _port["optional"] = True
    MANIFEST = manifest("core.merge", INPUTS, [audio()])
    MANIFEST["module_version"] = "1.1.0"
    MANIFEST["runtime"]["entrypoint"] = "obliviousmic.graph.primitives:Merge"
    SCHEMA = settings(
        {
            **{
                f"in{i}_gain": parameter("number", 1.0, "hot", minimum=-2, maximum=2)
                for i in range(1, 9)
            },
            "normalize": parameter("boolean", True, "hot"),
            "gain": parameter(
                "number",
                1.0,
                "hot",
                minimum=-2,
                maximum=2,
                workbench_control="fader",
            ),
            "max_hold_frames": parameter(
                "integer", 65536, minimum=1, maximum=MAX_OVERLAY_QUEUE_FRAMES
            ),
        }
    )

    def reset(self, reason):
        context = getattr(self, "context", None)
        self.queues = {key: deque() for key in getattr(context, "inputs", ())}
        on_demand = getattr(context, "on_demand_audio_inputs", ())
        self.continuous = {key: queue for key, queue in self.queues.items() if key not in on_demand}
        self.overlays = {key: queue for key, queue in self.queues.items() if key in on_demand}
        self.pending_frames = dict.fromkeys(self.overlays, 0)
        self.generated_pts = Fraction(0)
        self.generated_sequence = 0
        self.next_media = None
        self.silenced = {}
        self.latest_input = {}
        self.timing = getattr(context, "timing", None)
        if self.timing is not None:
            self.timing.due = self.timing.next_due = None
            self.timing.ended_inputs = frozenset()
            self.timing.transitions.clear()

    @staticmethod
    def cut(packet, count):
        return packet.with_samples(
            packet.samples[count:],
            media_start=packet.media_start + Fraction(count, packet.format.sample_rate),
        )

    def _output_gain(self):
        divisor = max(1, len(self.queues)) if self.config["normalize"] else 1
        return self.config["gain"] / divisor

    def _discard_late(self):
        for port, queue in self.continuous.items():
            while queue and self.next_media is not None and queue[0].media_start < self.next_media:
                packet = queue.popleft()
                late = (self.next_media - packet.media_start) * packet.format.sample_rate
                if late.denominator != 1:
                    raise RuntimeFault("merge_alignment_mismatch", port=port)
                count = min(packet.frames, int(late))
                if port in self.silenced:
                    self.silenced[port]["discarded_frames"] += count
                if count < packet.frames:
                    queue.appendleft(self.cut(packet, count))

    def _record_silence(self, missing, start, count):
        rate = self.context.outputs["audio"].sample_rate
        for port, incident in list(self.silenced.items()):
            if port in missing:
                incident["on_time_frames"] = 0
                continue
            ended = port in self.timing.ended_inputs
            incident["on_time_frames"] += count
            # Brief on-time fragments belong to the same interruption.
            if ended or incident["on_time_frames"] >= rate // 10:
                self.timing.transitions.append(
                    {
                        "phase": "ended" if ended else "recovered",
                        "port": port,
                        **self.silenced.pop(port),
                    }
                )
        starting = [port for port in missing if port not in self.silenced]
        if starting:
            inputs = {
                port: {
                    "latest_media_ms": round(float(latest * 1000), 3)
                    if (latest := self.latest_input.get(port)) is not None
                    else None,
                    "queued_ms": round(1000 * sum(p.frames for p in queue) / rate, 3),
                }
                for port, queue in self.continuous.items()
            }
            for port in starting:
                self.silenced[port] = {
                    "silence_frames": 0,
                    "discarded_frames": 0,
                    "on_time_frames": 0,
                }
                self.timing.transitions.append(
                    {"phase": "late", "port": port, "media": start, "inputs": inputs}
                )
        for port in missing:
            self.silenced[port]["silence_frames"] += count

    def _aligned(self, gain):
        queues = self.continuous
        live = self.timing is not None and self.timing.due is not None
        if live:
            self.timing.next_due = None
            self._discard_late()
            rate = self.context.outputs["audio"].sample_rate
            hold = Fraction(self.config["max_hold_frames"], rate)
            # Under memory pressure, advance only far enough to retain the configured bound.
            due = max([self.timing.due, *(q[-1].media_end - hold for q in queues.values() if q)])
        while heads := {key: queue[0] for key, queue in queues.items() if queue}:
            missing = queues.keys() - heads.keys()
            if missing and not live:
                break
            first = next(iter(heads.values()))
            if any(
                (p.media_start, p.format, p.stream_id, p.epoch_id)
                != (first.media_start, first.format, first.stream_id, first.epoch_id)
                for p in heads.values()
            ) or (live and self.next_media is not None and first.media_start != self.next_media):
                raise RuntimeFault("merge_alignment_mismatch")
            count = min(p.frames for p in heads.values())
            if live:
                missing -= self.timing.ended_inputs
                if missing:
                    count = min(count, int((due - first.media_start) * rate))
                    if count <= 0:
                        self.timing.next_due = first.media_start + Fraction(1, rate)
                        break
                self._record_silence(sorted(missing), first.media_start, count)
            samples = np.zeros((count, first.format.channels), np.float32)
            for key, packet in heads.items():
                queue = queues[key]
                samples += packet.samples[:count] * (gain * self.config[f"{key}_gain"])
                queue.popleft()
                if packet.frames > count:
                    queue.appendleft(self.cut(packet, count))
            mixed = first.with_samples(samples)
            self.next_media = mixed.media_end
            yield mixed

    def process(self, bundle):
        limit = self.config["max_hold_frames"]
        for key, packets in bundle.ports.items():
            if key in self.continuous:
                self.continuous[key].extend(packets)
                if packets and self.timing is not None:
                    self.latest_input[key] = packets[-1].media_end
                continue
            if not packets:
                continue
            queue = self.overlays[key]
            frames = sum(packet.frames for packet in packets)
            if self.pending_frames[key] + frames > limit or len(queue) + len(packets) > 4096:
                dropped = {
                    "port": key,
                    "queued_frames": self.pending_frames[key],
                    "queued_packets": len(queue),
                    "dropped_frames": frames,
                    "limit_frames": limit,
                }
                if self.timing is not None:
                    self.timing.transitions.append({"phase": "overlay_full", **dropped})
                else:
                    record(
                        "merge_overlay_queue_full",
                        node_id=self.context.node_instance_id,
                        **dropped,
                    )
                continue
            queue.extend(packets)
            self.pending_frames[key] += frames
        gain = self._output_gain()
        if self.overlays:
            base = self._aligned(1.0) if self.continuous else self._generated_blocks()
            output = tuple(self._mix_overlays(packet, gain) for packet in base)
        else:
            output = tuple(self._aligned(gain))
        # A matching packet in this bundle may consume audio already waiting in the queue.
        for key, queue in self.continuous.items():
            queued = sum(packet.frames for packet in queue)
            if queued > limit:
                raise RuntimeFault(
                    "merge_alignment_overflow", port=key, queued_frames=queued, limit_frames=limit
                )
        return PortBundle({"audio": output})

    def _generated_blocks(self):
        # With only generated inputs, advance a local media timeline as ready
        # audio is handed downstream. Earlier blocks may already be playing.
        while (frames := max(self.pending_frames.values(), default=0)) > 0:
            template = next(queue[0] for queue in self.overlays.values() if queue)
            count = min(frames, self.MANIFEST["processing"]["maximum_block_frames"])
            packet = template.with_samples(
                np.zeros((count, template.format.channels), np.float32),
                media_start=self.generated_pts,
                sequence=self.generated_sequence,
                flags=frozenset({"generated"}),
            )
            self.generated_pts = packet.media_end
            self.generated_sequence += 1
            yield packet

    def _mix_overlays(self, base, output_gain):
        samples = base.samples
        for key, queue in self.overlays.items():
            offset = 0
            gain = self.config[f"{key}_gain"]
            while queue and offset < base.frames:
                packet = queue.popleft()
                count = min(packet.frames, base.frames - offset)
                samples[offset : offset + count] += packet.samples[:count] * gain
                offset += count
                self.pending_frames[key] -= count
                if count < packet.frames:
                    queue.appendleft(self.cut(packet, count))
        samples *= output_gain
        return base

    def flush(self):
        if any(self.continuous.values()):
            raise RuntimeFault("merge_unmatched_eos")
        self.reset("end of clock input")
        return FlushResult()


class Delay(Primitive):
    MANIFEST = manifest("core.delay", [audio()], [audio()], max_tail_frames=192000)
    MANIFEST["runtime"]["entrypoint"] = "obliviousmic.graph.primitives:Delay"
    SCHEMA = settings({"delay_ms": parameter("number", 0, minimum=0, maximum=1000, unit="ms")})

    def prepare(self, context, config):
        rate = context.inputs["audio"].sample_rate
        self.delay_frames = round(Fraction(str(config["delay_ms"])) * rate / 1000)
        super().prepare(context, config)

    def prepare_frames(self, context, frames):
        """Exact, internal Merge alignment; never round-trip through UI milliseconds."""
        self.delay_frames = frames
        super().prepare(context, {"delay_ms": 1000 * frames / context.inputs["audio"].sample_rate})

    def reset(self, reason):
        channels = (
            next(iter(self.context.inputs.values())).channels if hasattr(self, "context") else 1
        )
        self.buffer = (
            np.zeros((self.delay_frames, channels), np.float32)
            if (hasattr(self, "config"))
            else np.empty((0, channels), np.float32)
        )
        self.last = None

    def process(self, bundle):
        result = []
        for p in bundle.ports.get("audio", ()):
            all_samples = np.concatenate((self.buffer, p.samples))
            result.append(p.with_samples(all_samples[: p.frames]))
            self.buffer = all_samples[p.frames :].copy()
            self.last = p
        return PortBundle({"audio": tuple(result)})

    def report_latency(self):
        delay = Fraction(self.delay_frames, self.context.inputs["audio"].sample_rate)
        return Latency(delay, content_delay_seconds=delay)

    def flush(self):
        if self.last is None or not len(self.buffer):
            return FlushResult()
        tail = self.last.with_samples(self.buffer, media_start=self.last.media_end)
        self.buffer = self.buffer[:0]
        return FlushResult(PortBundle.audio(tail))


def register_primitives(registry):
    for cls in (Merge, Delay):
        registry.register(ModuleRegistration(Manifest(cls.MANIFEST), cls.SCHEMA, cls))
