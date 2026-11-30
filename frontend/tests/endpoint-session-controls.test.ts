import test from "node:test";
import assert from "node:assert/strict";
import { endpointSessionControls } from "../src/endpoint-devices";
import { deviceErrorKey } from "../src/device-errors";
import { translate } from "../src/translations";
import type { Job } from "../src/types";

test("a failed session requires Stop before restart; start and stop are never both enabled", () => {
  for (const state of ["stopped", "running", "starting", "stopping", "error"]) {
    for (const cleanup_pending of [false, true]) {
      const controls = endpointSessionControls({ state, cleanup_pending });
      assert.ok(controls.locked || controls.stopDisabled);
    }
  }
  assert.deepEqual(endpointSessionControls({ state: "error" }), {
    running: false,
    locked: true,
    stopDisabled: false,
  });
  assert.deepEqual(endpointSessionControls({ state: "stopped" }), {
    running: false,
    locked: false,
    stopDisabled: true,
  });
  assert.equal(
    endpointSessionControls({ state: "stopping" }).stopDisabled,
    true,
  );
});

test("queued device operations and uploads disable both session actions", () => {
  for (const kind of ["endpoint_device_start", "endpoint_device_stop"]) {
    for (const state of ["queued", "running"]) {
      const controls = endpointSessionControls({ state: "error" }, [
        { kind, state } as Job,
      ]);
      assert.ok(controls.locked && controls.stopDisabled);
    }
  }
  const uploading = endpointSessionControls({ state: "stopped" }, [], true);
  assert.ok(uploading.locked && uploading.stopDisabled);
  assert.equal(
    endpointSessionControls({ state: "error" }, [
      { kind: "endpoint_device_stop", state: "completed" } as Job,
    ]).stopDisabled,
    false,
  );
});

test("graph failure has a recovery message in all interface languages", () => {
  const key = deviceErrorKey("graph_changed_or_failed");
  assert.equal(key, "endpointGraphFailed");
  for (const language of ["zh-CN", "en", "ja"])
    assert.notEqual(translate(language, key!), key);
});
