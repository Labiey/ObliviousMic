"""Continuous media time for software sources, with bounded consumer backpressure."""

from time import monotonic


class SourceClock:
    """Catch up after a pause without rebasing against other sources.

    A consumer can refuse a block until its bounded queue has room. Delayed
    wakeups are diagnostics, not device disconnects or a new stream epoch.
    """

    def __init__(self, rate):
        self.rate, self.position, self.started = rate, 0, monotonic()
        self.delays, self.max_delay, self.backpressure = 0, 0.0, 0
        self.recovering = False

    def wait(self, stop):
        due = self.started + self.position / self.rate
        if stop.wait(max(0, due - monotonic())):
            return False
        delay = max(0, monotonic() - due)
        self.max_delay = max(self.max_delay, delay)
        if delay > 0.05 and not self.recovering:
            self.delays += 1
        self.recovering = delay > 0.02
        return True

    def advance(self, frames):
        self.position += frames

    def retry(self, stop):
        self.backpressure += 1
        stop.wait(0.002)

    def report(self):
        return {
            "schedule_delays": self.delays,
            "max_schedule_delay_ms": round(self.max_delay * 1000, 2),
            "backpressure_events": self.backpressure,
        }
