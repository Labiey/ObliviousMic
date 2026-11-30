"""Worker-owned clock matching at device boundaries.

Independent devices advertise nominal rates, not identical physical clocks.
Small, smoothly slewed resampling keeps playback headroom near a target without
inserting silence or routinely throwing away speech. This does not change graph
PTS/EOS or hide overload: device shortages, trims and ratio limits stay visible.
"""

import soxr


class DeviceClockAdapter:
    def __init__(self, rate, channels, *, target_seconds=0.10, limit_ppm=2000):
        if rate <= 0 or channels <= 0 or target_seconds <= 0 or not 0 < limit_ppm <= 5000:
            raise ValueError("invalid device clock limits")
        self.rate = rate
        self.target = rate * target_seconds
        self.limit = limit_ppm / 1e6
        # Variable-rate SoXR requires its maximum I/O ratio at construction.
        self.stream = soxr.ResampleStream(rate * (1 + self.limit), rate, channels, vr=True)
        self.input_frames = self.output_frames = self.updates = self.resets = 0
        self.max_abs_ppm = self.delay_frames = 0.0
        self._reset_controller()

    def _reset_controller(self):
        self.ratio = 1.0
        self.filtered_queue = self.target
        self.previous_time = None
        self.stream.set_io_ratio(self.rate, self.rate)

    def reset(self):
        """Worker-only epoch change: never release prior-epoch filter history."""
        self.stream.clear()
        self.resets += 1
        self.delay_frames = 0.0
        self._reset_controller()

    def process(self, samples, *, queued_frames, now, active=True):
        if active:
            if self.previous_time is None:
                self.previous_time = now
            elapsed = now - self.previous_time
            if elapsed >= 0.5:
                # Smooth the model's 40 ms bursts; control response is slower
                # than burst jitter. Proportional feedback leaves only a small
                # headroom offset at a constant clock error, without windup.
                self.filtered_queue += (
                    elapsed / (2 + elapsed) * (queued_frames - self.filtered_queue)
                )
                error_seconds = (self.filtered_queue - self.target) / self.rate
                correction = max(-self.limit, min(self.limit, error_seconds * 0.04))
                self.ratio = 1 + correction
                self.max_abs_ppm = max(self.max_abs_ppm, abs(correction) * 1e6)
                self.stream.set_io_ratio(self.rate * self.ratio, self.rate, slew_len=self.rate)
                self.updates += 1
                self.previous_time = now
        answer = self.stream.resample_chunk(samples)
        self.input_frames += len(samples)
        self.output_frames += len(answer)
        # Reporting never calls a native resampler concurrently with process().
        self.delay_frames = self.stream.delay()
        return answer

    def report(self):
        return {
            "algorithm": "soxr_variable_rate",
            "queue_target_frames": self.target,
            "filtered_queue_frames": self.filtered_queue,
            "correction_ppm": (self.ratio - 1) * 1e6,
            "limit_ppm": self.limit * 1e6,
            "max_abs_correction_ppm": self.max_abs_ppm,
            "updates": self.updates,
            "resets": self.resets,
            "input_frames": self.input_frames,
            "output_frames": self.output_frames,
            "reported_filter_delay_frames": self.delay_frames,
        }


class CaptureClockAdapter:
    """Follow the session's monotonic timebase while keeping source PTS contiguous."""

    def __init__(self, rate, channels):
        self.converter = DeviceClockAdapter(rate, channels)
        self.reference = None
        self.phase_frames = 0.0

    @property
    def output_frames(self):
        return self.converter.output_frames

    def process(self, samples, *, position, observation):
        captured_frames, captured_at = observation
        clock = self.converter
        if self.reference is None:
            self.reference = (captured_frames, captured_at)
        ref_frames, ref_time = self.reference
        # Compare frame counts at a capture timestamp. A delay in draining the
        # callback queue does not advance the capture clock or change its rate.
        reference_end = ref_frames + (captured_at - ref_time) * clock.rate
        backlog = captured_frames - (position + len(samples))
        expected_end = reference_end - backlog
        converted_end = clock.output_frames + clock.delay_frames + len(samples) / clock.ratio
        self.phase_frames = converted_end - expected_end
        return clock.process(
            samples, queued_frames=clock.target + self.phase_frames, now=captured_at
        )

    def report(self):
        return {
            **self.converter.report(),
            "phase_error_ms": round(1000 * self.phase_frames / self.converter.rate, 3),
        }
