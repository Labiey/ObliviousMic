import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { deviceErrorKey } from "../src/device-errors";
import { I18nProvider } from "../src/i18n";
import { RuntimeFailure } from "../src/runtime-failure";
import { translate } from "../src/translations";

test("device session failures display provider diagnostics rather than only graph failure", () => {
  for (const [code, key] of [
    ["tts_provider_http_400", "ttsRequestRejected"],
    ["tts_provider_http_401", "ttsCredentialsRejected"],
    ["tts_provider_http_429", "ttsRateLimited"],
    ["translate_provider_http_400", "translationRequestRejected"],
    ["graph_changed_or_failed", "endpointGraphFailed"],
    ["tts_qwen_parameters_invalid", "ttsRequestRejected"],
    ["tts_qwen_stream_invalid", "ttsAudioInvalid"],
    ["tts_qwen_workspace_invalid", "ttsQwenWorkspaceInvalid"],
    ["tts_response_exceeds_limit", "ttsAudioLimit"],
  ]) {
    assert.equal(deviceErrorKey(code), key);
    for (const language of ["zh-CN", "en", "ja"])
      assert.notEqual(translate(language, key), key);
  }
});

test("runtime diagnostics display the specific reason, node, and millisecond time", () => {
  const storage = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: { getItem: () => "en" },
  });
  try {
    const output = renderToStaticMarkup(
      createElement(I18nProvider, {
        children: createElement(RuntimeFailure, {
          error: "graph_changed_or_failed",
          failure: {
            reason: "module_deadline_exceeded",
            node_id: "denoise_1",
            at: "2026-11-14T21:02:03.456+08:00",
          },
        }),
      }),
    );
    assert.match(output, /Node processing timed out/);
    assert.match(output, /denoise_1/);
    assert.match(output, /456/);
    assert.doesNotMatch(output, /The processing graph failed or changed/);
  } finally {
    if (storage) Object.defineProperty(globalThis, "localStorage", storage);
    else Reflect.deleteProperty(globalThis, "localStorage");
  }
});
