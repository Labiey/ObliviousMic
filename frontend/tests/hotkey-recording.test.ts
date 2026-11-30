import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  NativeHotkeySession,
  type NativeRecording,
} from "../src/native-hotkey-session";
import { Fields } from "../src/forms";
import { textEndpointSchema } from "../src/text-endpoint-settings";

test("overlay shortcut field is a recorder button, not a manually typed input", () => {
  const html = renderToStaticMarkup(
    createElement(Fields, {
      schema: textEndpointSchema("core.text_source")!,
      values: { overlay_enabled: true },
      set: () => {},
      profiles: [],
      assets: [],
    }),
  );
  assert.ok(html.includes('aria-haspopup="dialog"'));
  assert.ok(html.includes('aria-label="recordOverlayHotkey"'));
  assert.ok(html.includes("Ctrl+Alt+T"));
  assert.ok(!html.includes('value="Ctrl+Alt+T"'));
});

test("caption shortcut reuses the recorder and starts unbound", () => {
  const schema = textEndpointSchema("core.text_sink")!;
  assert.equal(schema.properties?.overlay_hotkey.default, "");
  const html = renderToStaticMarkup(
    createElement(Fields, {
      schema,
      values: { overlay_enabled: true },
      set: () => {},
      profiles: [],
      assets: [],
    }),
  );
  assert.ok(html.includes('aria-haspopup="dialog"'));
  assert.ok(html.includes('aria-label="recordOverlayHotkey"'));
  assert.ok(!html.includes("Ctrl+Alt+T"));
});

const result: NativeRecording = {
  recording_id: "example",
  state: "recording",
  shortcut: "",
  sequence: 0,
  error: null,
  expires_in_seconds: 30,
};

test("closing while native startup is pending cancels the eventual capture", async () => {
  let release!: (value: NativeRecording) => void;
  const calls: string[] = [];
  const session = new NativeHotkeySession(
    () => assert.fail("late update"),
    assert.fail,
    async (path) => {
      calls.push(path);
      if (path === "hotkey-recordings")
        return new Promise((resolve) => {
          release = resolve;
        });
      return { ...result, state: "cancelled" };
    },
  );
  const pending = session.start();
  session.stop();
  release(result);
  await pending;
  assert.deepEqual(calls, [
    "hotkey-recordings",
    "hotkey-recordings/example/cancel",
  ]);
});

test("reset updates the native sequence and stopping releases the lease", async () => {
  const updates: NativeRecording[] = [];
  const calls: string[] = [];
  const session = new NativeHotkeySession(
    (value) => updates.push(value),
    assert.fail,
    async (path) => {
      calls.push(path);
      return path.endsWith("/reset")
        ? { ...result, sequence: 2 }
        : { ...result, shortcut: "Ctrl+W", sequence: 1 };
    },
    60000,
  );
  await session.start();
  await session.reset();
  session.stop();
  assert.equal(updates[0].shortcut, "Ctrl+W");
  assert.equal(updates[1].shortcut, "");
  assert.ok(calls.includes("hotkey-recordings/example/cancel"));
});
