import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Fields } from "../src/forms";
import { textEndpointSchema } from "../src/text-endpoint-settings";
import { moduleErrorKey } from "../src/module-errors";

test("text endpoint windows are opt-in and keep their own graph settings", () => {
  for (const type of ["core.text_source", "core.text_sink"]) {
    const schema = textEndpointSchema(type)!;
    assert.equal(schema.properties?.overlay_enabled.default, false);
    const render = (enabled: boolean) =>
      renderToStaticMarkup(
        createElement(Fields, {
          schema,
          values: { overlay_enabled: enabled },
          set: () => {},
          profiles: [],
          assets: [],
        }),
      );
    assert.ok(render(false).includes("overlayEnabled"));
    assert.ok(!render(false).includes("overlayOpacity"));
    assert.ok(render(true).includes("overlayOpacity"));
    assert.ok(render(true).includes("overlayWidth"));
    assert.ok(render(true).includes("overlayX"));
    assert.ok(render(true).includes("overlayLanguage"));
    if (type === "core.text_source") {
      assert.ok(render(true).includes("Ctrl+Alt+T"));
      assert.ok(render(true).includes("overlayHideAfterSend"));
      assert.ok(!render(true).includes("overlayMaxSentences"));
    } else {
      assert.ok(render(true).includes("overlayMaxSentences"));
      assert.ok(render(true).includes("overlayClickThrough"));
      assert.ok(render(true).includes("overlayHotkey"));
    }
  }
  assert.equal(textEndpointSchema("core.capture"), null);
});

test("overlay startup failures provide specific translated recovery messages", () => {
  assert.equal(
    moduleErrorKey("text_overlay_hotkey_duplicate"),
    "textOverlayHotkeyDuplicate",
  );
  assert.equal(
    moduleErrorKey("text_overlay_requires_windows"),
    "textOverlayUnavailable",
  );
  assert.equal(
    moduleErrorKey("text_overlay_not_running"),
    "textOverlayNotRunning",
  );
});
