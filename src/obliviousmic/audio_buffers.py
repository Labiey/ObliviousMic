"""Bounded single-producer/single-consumer handoffs for the GIL-enabled audio host.

Only the producer publishes writes; only the consumer advances reads. NumPy may
release the GIL while copying, so cursors must be published *after* each copy.
Neither callback waits on a worker mutex. Lifecycle clear requires stopped I/O.
"""

import numpy as np


class OutputRing:
    def __init__(self, capacity, channels):
        if capacity <= 0 or channels <= 0:
            raise ValueError("positive audio buffer dimensions required")
        self.samples = np.zeros((capacity, channels), np.float32)
        self.capacity = capacity
        self.clear()

    @property
    def count(self):
        return max(0, self._written - self._read)

    def clear(self):
        """Reset only while both endpoints are stopped."""
        self._read = self._written = self._discard_before = 0
        self.reset_discarded_frames = 0

    def discard_pending(self):
        """Producer requests an epoch boundary; it never changes the read cursor."""
        self._discard_before = self._written

    def _apply_discard(self):
        # Consumer only. New-epoch audio published after the boundary survives.
        read = max(self._read, self._discard_before)
        self.reset_discarded_frames += read - self._read
        self._read = read

    def prefix_is_silent(self, frames):
        """Consumer-only check of exact zeros, including across the wrap point."""
        frames = min(frames, self.count)
        offset = self._read % self.capacity
        first = min(frames, self.capacity - offset)
        return not (
            np.any(self.samples[offset : offset + first]) or np.any(self.samples[: frames - first])
        )

    def discard_oldest(self, frames):
        """Consumer-only latency trim; never moves the producer's cursor."""
        frames = min(frames, self.count)
        self._read += frames
        return frames

    def push(self, samples):
        written = self._written
        if len(samples) > self.capacity - (written - self._read):
            return False
        offset = written % self.capacity
        first = min(len(samples), self.capacity - offset)
        self.samples[offset : offset + first] = samples[:first]
        self.samples[: len(samples) - first] = samples[first:]
        self._written = written + len(samples)
        return True

    def pull_into(self, out):
        out.fill(0)
        self._apply_discard()
        read = self._read
        count = min(len(out), self._written - read)
        offset = read % self.capacity
        first = min(count, self.capacity - offset)
        out[:first] = self.samples[offset : offset + first]
        out[first:count] = self.samples[: count - first]
        self._read = read + count
        return count


class CaptureQueue:
    """Preallocated packet slots; one callback publishes, one worker copies out."""

    def __init__(self, blocks, block_frames, channels):
        self.samples = np.zeros((blocks, block_frames, channels), np.float32)
        self.positions = np.zeros(blocks, np.int64)
        self.lengths = np.zeros(blocks, np.int64)
        self.capacity, self.block_frames = blocks, block_frames
        self._read = self._written = 0
        self._read_frames = self._written_frames = self.peak_blocks = 0

    @property
    def count(self):
        return max(0, self._written - self._read)

    @property
    def queued_frames(self):
        return max(0, self._written_frames - self._read_frames)

    def push(self, samples, position):
        written = self._written
        if len(samples) > self.block_frames or written - self._read == self.capacity:
            return False
        slot = written % self.capacity
        np.copyto(self.samples[slot, : len(samples)], samples)
        self.positions[slot], self.lengths[slot] = position, len(samples)
        self._written_frames += len(samples)
        self._written = written + 1
        self.peak_blocks = max(self.peak_blocks, self.count)
        return True

    def take(self, max_blocks=1):
        if type(max_blocks) is not int or max_blocks < 1:
            raise ValueError("positive capture batch bound required")
        read = self._read
        written = min(self._written, read + max_blocks)
        if read == written:
            return None
        chunks, position, expected, frames = [], None, None, 0
        for cursor in range(read, written):
            slot = cursor % self.capacity
            start, length = int(self.positions[slot]), int(self.lengths[slot])
            if expected is not None and start != expected:
                raise BufferError("capture_timeline_gap")
            if position is None:
                position = start
            chunks.append((cursor, slot, length))
            frames += length
            expected = start + length
        output = np.empty((frames, self.samples.shape[2]), np.float32)
        offset = 0
        for cursor, slot, length in chunks:
            np.copyto(output[offset : offset + length], self.samples[slot, :length])
            offset += length
            # Release only copied slots; the producer can immediately reuse them.
            self._read_frames += length
            self._read = cursor + 1
        return position, output


class PlaybackGovernor:
    """Keep live playback near real time without terminating on a backlog spike.

    Ordinary trims have a 10 ms/s budget and 2 ms steps. A persistent excessive
    backlog resynchronizes to the newest target-sized tail, with an explicit
    frame counter and a 5 ms transition. Generated/buffered audio bypasses this
    policy so complete utterances are never mistaken for stale live audio.
    All read-side operations stay in the playback callback.
    """

    def __init__(
        self,
        rate,
        *,
        target_ms=200,
        hard_ms=500,
        trim_ms_per_second=10,
        step_ms=2,
        recovery_grace_ms=250,
    ):
        if (
            not 0 < target_ms < hard_ms
            or trim_ms_per_second < 0
            or step_ms <= 0
            or recovery_grace_ms < 0
        ):
            raise ValueError("invalid playback latency limits")
        self.rate = rate
        self.target = round(rate * target_ms / 1000)
        self.hard = round(rate * hard_ms / 1000)
        self.budget = rate * trim_ms_per_second / 1000
        self.step = max(1, round(rate * step_ms / 1000))
        self.credit = self.budget
        self.previous_time = None
        self.trimmed_frames = self.silent_trimmed_frames = self.observed_max_frames = 0
        self.recovery_grace = recovery_grace_ms / 1000
        self.over_limit_since = None
        self.recovery_events = self.recovery_trimmed_frames = 0
        self._epoch_boundary = 0
        self._fade = np.linspace(0, 1, max(2, round(rate * 0.005)), dtype=np.float32)
        self._fade_remaining = 0
        self._last_output = self._fade_from = None

    def _observe_epoch(self, ring):
        if ring._discard_before != self._epoch_boundary:
            self._epoch_boundary = ring._discard_before
            self._fade_remaining = 0
            self.over_limit_since = None
            if self._last_output is not None:
                self._last_output.fill(0)

    def apply(self, ring, now, *, callback_frames=0):
        ring._apply_discard()
        self._observe_epoch(ring)
        fill = ring.count
        self.observed_max_frames = max(self.observed_max_frames, fill)
        if self.previous_time is not None:
            self.credit = min(
                self.budget, self.credit + max(0, now - self.previous_time) * self.budget
            )
        self.previous_time = now
        excess = fill - self.target
        if excess > 0:
            frames = min(excess, self.step)
            silent = ring.prefix_is_silent(frames)
            if not silent:
                frames = min(frames, int(self.credit))
            dropped = ring.discard_oldest(frames)
            self.trimmed_frames += dropped
            if silent:
                self.silent_trimmed_frames += dropped
            else:
                self.credit -= dropped
        # The callback is about to consume these frames. Counting them as future
        # backlog used to stop a session at 501 ms before even playing its block.
        if ring.count - callback_frames <= self.hard:
            self.over_limit_since = None
        elif self.over_limit_since is None:
            self.over_limit_since = now
        if self.over_limit_since is not None and now - self.over_limit_since >= self.recovery_grace:
            frames = ring.count - self.target
            silent = ring.prefix_is_silent(frames)
            dropped = ring.discard_oldest(frames)
            self.trimmed_frames += dropped
            self.silent_trimmed_frames += dropped if silent else 0
            self.recovery_trimmed_frames += dropped
            self.recovery_events += 1
            self.over_limit_since = None
            self._fade_remaining = len(self._fade)
            if self._last_output is not None:
                np.copyto(self._fade_from, self._last_output)
        return True

    def pull_into(self, ring, out, now):
        """Consumer-only pull with a continuous transition after a live resync."""
        if self._last_output is None:
            self._last_output = np.zeros(out.shape[1], np.float32)
            self._fade_from = np.zeros_like(self._last_output)
        self.apply(ring, now, callback_frames=len(out))
        count = ring.pull_into(out)
        # The producer may publish an epoch boundary between apply() and pull.
        # Never crossfade a prior epoch's last sample into the new graph.
        self._observe_epoch(ring)
        if self._fade_remaining:
            frames = min(count, self._fade_remaining)
            offset = len(self._fade) - self._fade_remaining
            weights = self._fade[offset : offset + frames, None]
            out[:frames] *= weights
            out[:frames] += self._fade_from * (1 - weights)
            self._fade_remaining -= frames
        if len(out):
            np.copyto(self._last_output, out[-1])
        return count

    def report(self):
        return {
            "target_frames": self.target,
            "hard_limit_frames": self.hard,
            "peak_frames": self.observed_max_frames,
            "peak_ms": self.observed_max_frames * 1000 / self.rate,
            "trimmed_frames": self.trimmed_frames,
            "silent_trimmed_frames": self.silent_trimmed_frames,
            "non_silent_trimmed_frames": self.trimmed_frames - self.silent_trimmed_frames,
            "trim_budget_frames_per_second": self.budget,
            "recovery_events": self.recovery_events,
            "recovery_trimmed_frames": self.recovery_trimmed_frames,
            "recovery_trimmed_ms": self.recovery_trimmed_frames * 1000 / self.rate,
            "recovery_grace_ms": self.recovery_grace * 1000,
            "policy": "recover_live_backlog",
        }
