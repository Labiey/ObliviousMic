import test from "node:test";
import assert from "node:assert/strict";
import {
  presetValues,
  editedPreset,
  presetErrorKey,
  type ParameterPreset,
} from "../src/parameter-presets";

const preset: ParameterPreset = {
  preset_id: "one",
  module_id: "example.voice",
  module_version: "1.0.0",
  name: "Meeting",
  revision: 1,
  compatible: true,
  settings: {
    profile_id: "alice",
    threshold: 0.8,
    options: { values: [1, 2] },
  },
  secret_fields: ["api_key"],
};

test("edits carry the visible editor version before an older table finishes loading", () => {
  const draft = editedPreset(
    preset,
    { ...preset.settings, open_hold_ms: 0 },
    "1.3.0",
  );
  assert.equal(draft.module_version, "1.3.0");
  assert.equal(draft.settings?.open_hold_ms, 0);
  assert.equal(draft.revision, preset.revision);
  assert.equal(draft.preset_id, preset.preset_id);
  assert.equal(preset.module_version, "1.0.0");
});

test("loading presets copies node parameters and identity without sharing mutable state", () => {
  const first = presetValues(preset);
  const second = presetValues(preset);
  assert.equal(first.profile_id, "alice");
  assert.equal(second.api_key, undefined);
  (first.options as { values: number[] }).values.push(3);
  first.threshold = 0.4;
  assert.deepEqual(second.options, { values: [1, 2] });
  assert.equal(preset.settings?.threshold, 0.8);
});

test("incompatible snapshots cannot load and common conflicts get readable errors", () => {
  assert.throws(
    () => presetValues({ ...preset, compatible: false }),
    /incompatible/,
  );
  assert.equal(
    presetErrorKey(new Error("409 preset_revision_conflict")),
    "presetConflict",
  );
  assert.equal(
    presetErrorKey(new Error("preset_name_exists")),
    "presetNameExists",
  );
  assert.equal(
    presetErrorKey(new Error("preset_voice_unavailable")),
    "presetVoiceUnavailable",
  );
});
