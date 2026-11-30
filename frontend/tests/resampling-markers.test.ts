import test from "node:test";
import assert from "node:assert/strict";
import { resamplingMarkers } from "../src/resampling-markers.ts";

test("upsampling has sparse source arrows and dense target arrows near the ports", () => {
  const markers = resamplingMarkers(400, 16000, 48000);
  assert.deepEqual(markers, [22, 40, 58, 362, 370, 378]);
});

test("downsampling reverses density without reversing flow direction", () => {
  const markers = resamplingMarkers(400, 48000, 16000);
  assert.deepEqual(markers, [22, 30, 38, 342, 360, 378]);
  assert.ok(
    markers.every((distance, i) => i === 0 || distance > markers[i - 1]),
  );
});

test("short curves keep groups separated and ordinary connections have no decoration", () => {
  for (const length of [64, 80, 119, 120, 140, 400]) {
    const markers = resamplingMarkers(length, 44100, 48000);
    assert.ok(
      markers.every((distance) => distance >= 16 && distance <= length - 16),
    );
    const middle = markers.length / 2;
    assert.ok(markers[middle] - markers[middle - 1] >= 24);
  }
  assert.deepEqual(resamplingMarkers(63, 48000, 16000), []);
  assert.deepEqual(resamplingMarkers(400, 48000, 48000), []);
});
