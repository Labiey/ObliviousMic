import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  LiveControlCard,
  mergeLiveControlsResponse,
  resolveLocalizedText,
  type LiveControlPanel,
  type LiveControlsResponse,
} from "../src/live-controls";

const samplePanel: LiveControlPanel = {
  node_id: "fx_1",
  module_id: "example.fx",
  module_version: "1.0.0",
  parameter_revision: 2,
  pending: false,
  schema_version: 1,
  title: { "zh-CN": "示例实时模块", en: "Sample Live Module" },
  status: [
    {
      id: "engine",
      label: { "zh-CN": "推理引擎", en: "Engine" },
      state: "ready",
      text: { "zh-CN": "就绪 · 12ms", en: "Ready · 12ms" },
    },
  ],
  controls: [
    {
      id: "mode",
      kind: "segmented",
      label: { "zh-CN": "模式", en: "Mode" },
      group: { "zh-CN": "模式与角色", en: "Mode & Voices" },
      value: "fx",
      options: [
        { value: "bypass", label: { "zh-CN": "直通", en: "Bypass" } },
        { value: "fx", label: { "zh-CN": "实时效果", en: "Live FX" } },
      ],
    },
    {
      id: "voice",
      kind: "select",
      label: { "zh-CN": "角色", en: "Voice" },
      group: { "zh-CN": "模式与角色", en: "Mode & Voices" },
      value: "alpha",
      options: [
        { value: "alpha", label: { "zh-CN": "角色甲", en: "Alpha" } },
        { value: "beta", label: { "zh-CN": "角色乙", en: "Beta" } },
      ],
    },
    {
      id: "pitch",
      kind: "range",
      label: { "zh-CN": "音调", en: "Pitch" },
      group: { "zh-CN": "实时调节", en: "Tuning" },
      value: 2,
      min: -12,
      max: 12,
      step: 1,
      unit: "st",
    },
    {
      id: "mute",
      kind: "toggle",
      label: { "zh-CN": "静音", en: "Mute" },
      group: { "zh-CN": "实时调节", en: "Tuning" },
      tone: "danger",
      value: true,
    },
  ],
};

test("localized text helper resolves exact language, prefix, and English fallback", () => {
  assert.equal(resolveLocalizedText("Plain", "zh-CN"), "Plain");
  assert.equal(
    resolveLocalizedText({ "zh-CN": "中文", en: "English" }, "zh-CN"),
    "中文",
  );
  assert.equal(
    resolveLocalizedText({ "zh-CN": "中文", en: "English" }, "en-US"),
    "English",
  );
  assert.equal(
    resolveLocalizedText({ "zh-CN": "中文", en: "English" }, "ja"),
    "English",
  );
});

test("live control card renders segmented, select, range, toggle, and status badges", () => {
  const html = renderToStaticMarkup(
    createElement(LiveControlCard, {
      panel: samplePanel,
      interactive: true,
      onChange: () => {},
    }),
  );
  assert.ok(html.includes("示例实时模块"));
  assert.ok(html.includes("推理引擎"));
  assert.ok(html.includes("就绪 · 12ms"));
  assert.ok(html.includes("实时效果"));
  assert.ok(html.includes("角色甲"));
  assert.ok(html.includes("角色乙"));
  assert.ok(html.includes("+2 st"));
  assert.ok(html.includes('aria-pressed="true"'));
  assert.ok(!html.includes("liveControlsStartHint"));
});

test("inactive live control card shows start hint and disables controls", () => {
  const html = renderToStaticMarkup(
    createElement(LiveControlCard, {
      panel: samplePanel,
      interactive: false,
      onChange: () => {},
    }),
  );
  assert.ok(html.includes("liveControlsStartHint"));
  assert.ok(html.includes("disabled"));
});

test("transient busy snapshot never clears already rendered live control panels", () => {
  const existing: LiveControlsResponse = {
    workspace_profile_id: "ws-1",
    graph_id: "main",
    graph_revision: 3,
    runtime_state: "running",
    session_running: true,
    panels: [samplePanel],
  };
  const busyEmpty: LiveControlsResponse = {
    workspace_profile_id: "ws-1",
    graph_id: "main",
    graph_revision: 3,
    runtime_state: "busy",
    session_running: true,
    panels: [],
  };
  const merged = mergeLiveControlsResponse(existing, busyEmpty);
  assert.equal(merged.panels.length, 1);
  assert.equal(merged.panels[0].node_id, "fx_1");

  const stoppedEmpty: LiveControlsResponse = {
    ...busyEmpty,
    runtime_state: "idle",
    session_running: false,
  };
  assert.equal(mergeLiveControlsResponse(existing, stoppedEmpty).panels.length, 0);
});
