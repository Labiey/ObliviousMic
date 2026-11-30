import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ApplicationAudioSettings } from "../src/application-audio";
import { endpointRole, ports } from "../src/graph";
import { reconcileEndpointBindings } from "../src/endpoint-bindings";
import { moduleErrorKey } from "../src/module-errors";

test("application audio exposes an audio source and never a microphone device binding", () => {
  assert.equal(endpointRole("core.app_capture")?.direction, "outputs");
  assert.equal(endpointRole("core.sink")?.direction, "inputs");
  assert.deepEqual(
    ports({ id: "music", type: "core.app_capture" }, [], "outputs"),
    [{ id: "audio", kind: "audio" }],
  );
  assert.deepEqual(
    reconcileEndpointBindings(
      {
        inputs: { music: { kind: "audio" }, mic: { kind: "audio" } },
        outputs: {},
      },
      { music: "core.app_capture", mic: "core.capture" },
      { inputs: { music: 7 }, outputs: {} },
    ),
    { inputs: { mic: null }, outputs: {} },
  );
});

test("application settings retain a saved target when not listed and expose clear failures", () => {
  const html = renderToStaticMarkup(
    createElement(ApplicationAudioSettings, {
      values: { application: "music.exe", process_id: 0 },
      set: () => {},
    }),
  );
  assert.ok(html.includes("music.exe"));
  assert.ok(!html.includes("applicationAudioHint"));
  assert.ok(html.includes('value="music.exe:0"'));
  assert.equal(
    moduleErrorKey("app_audio_application_missing"),
    "applicationAudioMissing",
  );
  assert.equal(
    moduleErrorKey("app_audio_feedback_target"),
    "applicationAudioFeedback",
  );
});

test("running application inputs expose a live target switch and waiting status", () => {
  const html = renderToStaticMarkup(
    createElement(ApplicationAudioSettings, {
      values: { application: "music.exe", process_id: 0 },
      set: () => {},
      live: {
        endpoint: "music",
        graphId: "main",
        status: {
          settings: { application: "music.exe", process_id: 0 },
          state: "waiting",
          error: "app_audio_application_missing",
        },
      },
    }),
  );
  assert.ok(html.includes("applicationAudioSwitch"));
  assert.ok(html.includes("applicationAudioWaiting"));
  assert.ok(html.includes("applicationAudioMissing"));
  assert.ok(html.includes("applicationAudioLiveHint"));
  assert.equal(
    moduleErrorKey("app_audio_not_running"),
    "applicationAudioNotRunning",
  );
});
