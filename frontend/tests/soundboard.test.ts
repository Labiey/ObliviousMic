import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { SoundboardSettings } from "../src/soundboard";
import { HotkeyRecorder } from "../src/hotkey-recorder";
import { endpointRole, ports } from "../src/graph";
import { reconcileEndpointBindings } from "../src/endpoint-bindings";
import { moduleErrorKey } from "../src/module-errors";

test("soundboard management has the requested three columns and shared management controls", () => {
  const html = renderToStaticMarkup(createElement(SoundboardSettings));
  for (const label of [
    "soundboardName",
    "soundboardHotkey",
    "soundboardPath",
    "soundboardNew",
    "soundboardRename",
    "soundboardDelete",
    "soundboardOverlap",
    "soundboardOverlapHint",
    "soundboardFade",
    "soundboardFadeHint",
    "soundboardEscapeHint",
  ])
    assert.ok(html.includes(label));
  const recorder = renderToStaticMarkup(
    createElement(HotkeyRecorder, {
      value: "F8",
      change: () => {},
      label: "Clip shortcut",
      hint: "Library settings",
    }),
  );
  assert.ok(recorder.includes('aria-label="Clip shortcut"'));
  assert.ok(!recorder.includes("recordOverlayHotkey"));
});

test("soundboard is an audio source with no device binding and clear failure messages", () => {
  assert.equal(endpointRole("core.soundboard")?.direction, "outputs");
  assert.deepEqual(
    ports({ id: "clips", type: "core.soundboard" }, [], "outputs"),
    [{ id: "audio", kind: "audio" }],
  );
  assert.deepEqual(
    reconcileEndpointBindings(
      { inputs: { clips: { kind: "audio" } }, outputs: {} },
      { clips: "core.soundboard" },
      { inputs: {}, outputs: {} },
    ),
    { inputs: {}, outputs: {} },
  );
  assert.equal(
    moduleErrorKey("soundboard_shortcut_conflict"),
    "soundboardShortcutConflict",
  );
  assert.equal(
    moduleErrorKey("soundboard_stop_before_edit"),
    "soundboardStopBeforeEdit",
  );
});
