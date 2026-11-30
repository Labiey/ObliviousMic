from threading import Event, Thread
from time import sleep

import numpy as np
import pytest

from obliviousmic.audio_buffers import CaptureQueue, OutputRing, PlaybackGovernor


def test_capture_batches_preserve_partial_blocks_wrap_and_stop_at_the_bound():
    queue = CaptureQueue(6, 4, 1)
    for start in range(0, 16, 4):
        assert queue.push(np.arange(start, start + 4, dtype=np.float32)[:, None], start)
    position, samples = queue.take(3)
    assert position == 0 and queue.count == 1
    np.testing.assert_array_equal(samples[:, 0], np.arange(12))
    for start, end in ((16, 18), (18, 22), (22, 25)):
        assert queue.push(np.arange(start, end, dtype=np.float32)[:, None], start)
    position, samples = queue.take(2)
    assert position == 12 and queue.count == 2
    np.testing.assert_array_equal(samples[:, 0], np.arange(12, 18))
    position, samples = queue.take(4)
    assert position == 18 and queue.count == 0
    np.testing.assert_array_equal(samples[:, 0], np.arange(18, 25))
    assert queue.take(4) is None
    samples.fill(-1)  # Returned samples own their storage.
    assert queue.push(np.ones((4, 1), np.float32), 25)
    np.testing.assert_array_equal(queue.take()[1], 1)


def test_capture_batch_never_hides_a_timeline_gap_or_changes_overflow_policy():
    queue = CaptureQueue(2, 4, 1)
    assert queue.push(np.ones((4, 1), np.float32), 0)
    assert queue.push(np.ones((4, 1), np.float32), 5)
    assert not queue.push(np.ones((4, 1), np.float32), 9)
    with pytest.raises(BufferError, match="capture_timeline_gap"):
        queue.take(2)


def test_one_hour_three_input_queues_with_periodic_worker_pauses_keep_every_frame():
    queues = [CaptureQueue(256, 160, 1) for _ in range(3)]
    samples = [np.full((160, 1), value, np.float32) for value in (0.1, 0.2, 0.3)]
    expected = [0, 0, 0]
    for tick in range(360000):  # An hour at 10 ms/callback, without wall-clock sleeps.
        for queue, source in zip(queues, samples, strict=True):
            assert queue.push(source, tick * 160)
        if tick >= 60000 and tick % 60000 < 120:
            continue  # Accumulate 1.2 s of samples, then catch up in bounded batches.
        for i, queue in enumerate(queues):
            position, output = queue.take(16)
            assert position == expected[i]
            assert output[0, 0] == output[-1, 0] == samples[i][0, 0]
            expected[i] += len(output)
    for i, queue in enumerate(queues):
        assert expected[i] == 360000 * 160
        assert queue.queued_frames == queue.count == 0
        assert 120 <= queue.peak_blocks <= 256


def test_output_epoch_discard_is_consumed_without_resetting_new_epoch_audio():
    ring = OutputRing(16, 2)
    old = np.full((5, 2), 1, np.float32)
    new = np.full((3, 2), 2, np.float32)
    assert ring.push(old)
    ring.discard_pending()
    assert ring.push(new)
    out = np.empty((6, 2), np.float32)
    assert ring.pull_into(out) == 3
    np.testing.assert_array_equal(out[:3], new)
    np.testing.assert_array_equal(out[3:], 0)
    assert ring.reset_discarded_frames == 5 and ring.count == 0
    ring.discard_pending()
    assert ring.push(new)
    assert ring.pull_into(out) == 3
    assert ring.reset_discarded_frames == 5


def test_playback_can_consume_existing_audio_while_producer_is_copying():
    copying, resume = Event(), Event()

    class SlowWrite(np.ndarray):
        def __setitem__(self, item, value):
            copying.set()
            assert resume.wait(2)
            return super().__setitem__(item, value)

    ring = OutputRing(16, 1)
    assert ring.push(np.full((4, 1), 1, np.float32))
    ring.samples = ring.samples.view(SlowWrite)
    producer = Thread(target=lambda: ring.push(np.full((4, 1), 2, np.float32)), daemon=True)
    producer.start()
    try:
        assert copying.wait(2)
        out = np.empty((4, 1), np.float32)
        assert ring.pull_into(out) == 4
        np.testing.assert_array_equal(out, 1)
        # The new block is not visible until its complete copy is published.
        assert ring.count == 0
    finally:
        resume.set()
        producer.join(2)
    assert not producer.is_alive()
    assert ring.pull_into(out) == 4
    np.testing.assert_array_equal(out, 2)


def test_capture_slots_preserve_packet_positions_wrap_and_full_rejection():
    queue = CaptureQueue(2, 4, 2)
    block = np.arange(8, dtype=np.float32).reshape(4, 2)
    assert queue.push(block, 0) and queue.push(block + 10, 4)
    assert not queue.push(block, 8)
    start, samples = queue.take()
    assert start == 0
    np.testing.assert_array_equal(samples, block)
    assert queue.push(block[:2] + 20, 12)
    assert queue.take()[0] == 4
    start, samples = queue.take()
    assert start == 12
    np.testing.assert_array_equal(samples, block[:2] + 20)
    assert queue.take() is None
    assert not queue.push(np.zeros((5, 2), np.float32), 14)


def test_two_spsc_handoffs_preserve_all_frames_under_wraparound_and_contention():
    source = np.arange(40000, dtype=np.float32).reshape(-1, 2)
    capture, output = CaptureQueue(3, 31, 2), OutputRing(127, 2)
    done_capture, done_worker = Event(), Event()
    received, errors = [], []

    def produce():
        try:
            cursor = 0
            while cursor < len(source):
                samples = source[cursor : cursor + 31]
                if capture.push(samples, cursor):
                    cursor += len(samples)
                else:
                    sleep(0)
        except Exception as error:
            errors.append(error)
        finally:
            done_capture.set()

    def process():
        try:
            expected = 0
            while not done_capture.is_set() or capture.count:
                item = capture.take()
                if item is None:
                    sleep(0)
                    continue
                start, samples = item
                assert start == expected
                expected += len(samples)
                while not output.push(samples):
                    sleep(0)
        except Exception as error:
            errors.append(error)
        finally:
            done_worker.set()

    def consume():
        try:
            out = np.empty((29, 2), np.float32)
            while not done_worker.is_set() or output.count:
                copied = output.pull_into(out)
                if copied:
                    received.append(out[:copied].copy())
                else:
                    sleep(0)
        except Exception as error:
            errors.append(error)

    threads = [Thread(target=target, daemon=True) for target in (produce, process, consume)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(4)
    assert not any(thread.is_alive() for thread in threads)
    assert not errors
    np.testing.assert_array_equal(np.concatenate(received), source)


def test_latency_governor_budgets_small_trims_and_counts_persistent_backlog_recovery():
    ring = OutputRing(1000, 1)
    governor = PlaybackGovernor(1000, target_ms=100)
    assert ring.push(np.ones((150, 1), np.float32))
    for _ in range(20):
        assert governor.apply(ring, 0)
    assert governor.trimmed_frames == 10  # 10 ms initial credit, not 20 * 2 ms.
    assert ring.count == 140
    assert governor.apply(ring, 0.5)
    assert governor.trimmed_frames == 12
    assert governor.apply(ring, 0.5)
    assert governor.trimmed_frames == 14
    assert governor.apply(ring, 0.5)
    assert governor.trimmed_frames == 15
    assert ring.push(np.ones((400, 1), np.float32))
    before = ring.count
    assert governor.apply(ring, 1)
    assert ring.count == before - 2 and governor.recovery_events == 0
    assert governor.apply(ring, 1.26)
    assert ring.count == governor.target
    assert governor.recovery_events == 1
    assert governor.report()["recovery_trimmed_frames"] > 400


@pytest.mark.parametrize("rate", [48000, 192000])
def test_one_callback_at_the_latency_threshold_does_not_stop_or_resync(rate):
    ring, governor = OutputRing(rate * 2, 1), PlaybackGovernor(rate)
    frames = round(rate * 0.5018333333)
    assert ring.push(np.full((frames, 1), 0.25, np.float32))
    out = np.empty((rate // 100, 1), np.float32)
    assert governor.pull_into(ring, out, 0) == len(out)
    np.testing.assert_array_equal(out, 0.25)
    assert ring.count < governor.hard
    assert governor.recovery_events == 0


def test_transient_burst_recovers_without_large_trim_and_persistent_backlog_crossfades():
    rate, block = 48000, 480
    ring, governor = OutputRing(rate * 2, 2), PlaybackGovernor(rate)
    out = np.empty((block, 2), np.float32)
    assert ring.push(np.full((round(rate * 0.65), 2), 0.25, np.float32))
    for tick in range(20):
        governor.pull_into(ring, out, tick / 100)
    assert governor.recovery_events == 0  # Its own playback absorbed the short burst.
    ring.clear()
    assert ring.push(np.full((round(rate * 0.7), 2), -0.25, np.float32))
    for tick in range(26):
        assert ring.push(np.full((block, 2), -0.25, np.float32))
        before = out[-1].copy()
        governor.pull_into(ring, out, 1 + tick / 100)
        if governor.recovery_events:
            np.testing.assert_array_equal(out[0], before)
            break
    assert governor.recovery_events == 1
    assert ring.count <= governor.target
    assert np.isfinite(out).all()
    np.testing.assert_array_equal(out[-1], -0.25)


def test_recovery_transition_is_continuous_and_epoch_changes_never_replay_old_samples():
    rate = 48000
    ring = OutputRing(rate * 2, 2)
    governor = PlaybackGovernor(rate, recovery_grace_ms=0)
    out = np.empty((96, 2), np.float32)
    assert ring.push(np.full((1000, 2), 0.25, np.float32))
    governor.pull_into(ring, out, 0)
    assert ring.push(np.full((30000, 2), -0.25, np.float32))
    governor.pull_into(ring, out, 1)
    assert governor.recovery_events == 1
    np.testing.assert_array_equal(out[0], 0.25)
    assert np.max(np.abs(np.diff(out[:, 0]))) < 0.003
    # Publish an epoch boundary after the governor's initial check, while its
    # 5 ms transition is still pending. The ring pull sees the new epoch first.
    pull = ring.pull_into

    def new_epoch(target):
        ring.discard_pending()
        assert ring.push(np.zeros((len(target), 2), np.float32))
        return pull(target)

    ring.pull_into = new_epoch
    governor.pull_into(ring, out, 1.002)
    np.testing.assert_array_equal(out, 0)


def test_empty_epoch_boundary_does_not_crossfade_previous_graph_audio():
    ring, governor = OutputRing(96000, 1), PlaybackGovernor(48000, recovery_grace_ms=0)
    out = np.empty((480, 1), np.float32)
    assert ring.push(np.full((480, 1), 0.25, np.float32))
    governor.pull_into(ring, out, 0)
    assert not ring.count
    ring.discard_pending()  # No discarded frames, but still a new graph boundary.
    assert ring.push(np.full((30000, 1), -0.25, np.float32))
    governor.pull_into(ring, out, 1)
    assert ring.reset_discarded_frames == 0
    assert governor.recovery_events == 1
    assert out[0, 0] == 0
    assert np.all(out <= 0)


def test_only_exact_silence_has_unbudgeted_trims_and_epoch_reset_precedes_latency_check():
    ring = OutputRing(1000, 2)
    governor = PlaybackGovernor(1000, target_ms=100, trim_ms_per_second=0)
    assert ring.push(np.full((150, 2), 1e-30, np.float32))
    assert governor.apply(ring, 0) and governor.trimmed_frames == 0
    ring.discard_pending()
    assert ring.push(np.zeros((150, 2), np.float32))
    assert governor.apply(ring, 0)
    assert governor.silent_trimmed_frames == governor.trimmed_frames == 2
    assert ring.reset_discarded_frames == 150
    ring.clear()
    assert ring.push(np.ones((600, 2), np.float32))
    ring.discard_pending()
    assert ring.push(np.ones((3, 2), np.float32))
    assert governor.apply(ring, 1) and ring.count == 3


@pytest.mark.parametrize("ppm", [500, -500])
def test_simulated_ten_minute_device_clock_offset_is_bounded_and_frame_losses_are_explicit(ppm):
    rate, block = 48000, 480
    ring, governor = OutputRing(rate * 2, 1), PlaybackGovernor(rate)
    initial = 4 * block  # 40 ms headroom even with 40 ms output bursts.
    assert ring.push(np.ones((initial, 1), np.float32))
    produced, played, missing = initial, 0, 0
    source_position, published = 0.0, 0
    block_samples = np.ones((2000, 1), np.float32)
    out = np.empty((block, 1), np.float32)
    for tick in range(60000):
        source_position += block * (1 + ppm / 1e6)
        if tick % 4 == 3:
            available = int(source_position) - published
            assert ring.push(block_samples[:available])
            published += available
            produced += available
        assert governor.apply(ring, tick / 100)
        copied = ring.pull_into(out)
        played += copied
        missing += block - copied
    assert produced == played + governor.trimmed_frames + ring.count
    if ppm > 0:
        assert missing == 0 and governor.trimmed_frames > 0
        assert governor.observed_max_frames <= governor.target + block * 4
    else:
        # This governor does not invent audio or claim to do adaptive resampling.
        assert missing > 0 and governor.trimmed_frames == 0
        assert np.isfinite(out).all()
