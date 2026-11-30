import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ModuleSettings } from "../src/module-settings";
import { ActionForm, Fields } from "../src/forms";
import { moduleErrorKey } from "../src/module-errors";
import { seed, type Module } from "../src/graph";

const module = {
  manifest: { module_id: "example.configurable", module_version: "1.0.0" },
  settings_schema: {
    properties: {
      provider: { type: "string", default: "local", enum: ["local", "cloud"] },
      local_path: {
        type: "string",
        title: "Private path",
        default: "",
        advanced: true,
        visible_when: { provider: ["local"] },
      },
      api_key: {
        type: "string",
        title: "Cloud key",
        default: "",
        secret: true,
        visible_when: { provider: ["cloud"] },
      },
    },
  },
  setup: {
    initialize_action: "reference",
    initialize_when: { provider: ["local"] },
    initialization_fields: ["transcript"],
  },
  actions: [
    {
      id: "reference",
      settings_schema: {
        properties: {
          transcript: {
            type: "string",
            title: "Reference transcript",
            default: "",
          },
        },
      },
    },
  ],
} as Module;
function render(provider: string) {
  const noop = () => {};
  return renderToStaticMarkup(
    createElement(ModuleSettings, {
      module,
      assets: [],
      binding: {
        id: "table",
        record: {
          preset_id: "table",
          module_id: "example.configurable",
          module_version: "1.0.0",
          name: "Table",
          revision: 1,
          compatible: true,
          settings: { provider },
        },
        link: noop,
        remember: noop,
      },
      edit: noop,
      save: async () => {},
      run: async () => {},
      hot: async () => {},
    }),
  );
}
test("module-declared initialization is shown only for the selected provider", () => {
  const local = render("local");
  assert.ok(
    local.includes("Reference transcript") &&
      local.includes("module-initialization"),
  );
  assert.ok(local.includes("Private path") && !local.includes("Cloud key"));
  const cloud = render("cloud");
  assert.ok(cloud.includes("Cloud key") && cloud.includes('type="password"'));
  assert.ok(
    !cloud.includes("Reference transcript") &&
      !cloud.includes("module-initialization"),
  );
  assert.ok(
    !cloud.includes("Private path") && !cloud.includes("advanced-settings"),
  );
});

test("archive validation binds the current archive without an empty identity selector", () => {
  const action = {
    id: "validate_artifact",
    label: "Validate",
    permissions: [],
    settings_schema: {
      properties: { profile_id: { type: "string", format: "profile_id" } },
      required: ["profile_id"],
    },
  };
  const html = renderToStaticMarkup(
    createElement(ActionForm, {
      module,
      action,
      profiles: [],
      assets: [],
      profileId: "selected-archive",
      boundProfile: true,
      run: async () => {},
    }),
  );
  assert.ok(html.includes("validateArchiveHint"));
  assert.ok(!html.includes("<select") && !html.includes("selectVoice"));
  assert.ok(!html.includes("<button disabled"));
  const empty = renderToStaticMarkup(
    createElement(ActionForm, {
      module,
      action,
      profiles: [],
      assets: [],
      profileId: "",
      boundProfile: true,
      run: async () => {},
    }),
  );
  assert.ok(empty.includes("<button disabled"));
});

test("Azure prosody uses the normal numeric fields and reports invalid ranges", () => {
  const schema = {
    properties: {
      azure_rate: {
        type: "number",
        default: 1,
        minimum: 0.5,
        maximum: 2,
        ui_control: "slider" as const,
        ui_step: 0.01,
        visible_when: { provider: ["azure"] },
      },
      azure_pitch: {
        type: "number",
        default: 1,
        minimum: 0.5,
        maximum: 2,
        ui_control: "slider" as const,
        ui_step: 0.01,
        visible_when: { provider: ["azure"] },
      },
    },
  };
  const render = (provider: string, pitch = 1.55) =>
    renderToStaticMarkup(
      createElement(Fields, {
        schema,
        values: { provider, azure_rate: 1.15, azure_pitch: pitch },
        set: () => {},
        profiles: [],
        assets: [],
      }),
    );
  const html = render("azure");
  assert.equal((html.match(/type="range"/g) || []).length, 0);
  assert.equal((html.match(/type="number"/g) || []).length, 2);
  assert.ok(html.includes('step="0.01"') && html.includes('value="1.15"'));
  assert.ok(html.includes('value="1.55"') && html.includes('max="2"'));
  assert.ok(!html.includes('role="alert"'));
  assert.ok(render("azure", 2.01).includes('role="alert"'));
  assert.ok(render("azure", 2.01).includes("parameterNumericRange"));
  assert.ok(!render("qwen").includes('type="number"'));
  assert.equal(
    moduleErrorKey("audio_burst_memory_budget_exceeded"),
    "audioBurstMemoryBudgetExceeded",
  );
  assert.equal(
    moduleErrorKey("tts_azure_prosody_invalid"),
    "ttsAzureProsodyInvalid",
  );
});

test("out-of-range module settings explain the problem and disable saving", () => {
  const render = (pitch: number) =>
    renderToStaticMarkup(
      createElement(ModuleSettings, {
        module: {
          ...module,
          settings_schema: {
            properties: {
              azure_pitch: {
                type: "number",
                default: 1,
                minimum: 0.5,
                maximum: 2,
                apply_policy: "reprepare",
              },
            },
          },
        },
        assets: [],
        binding: {
          record: {
            preset_id: "p",
            module_id: "example.configurable",
            module_version: "1.1.1",
            name: "Voice",
            revision: 1,
            compatible: true,
            settings: { azure_pitch: pitch },
          },
          link: () => {},
          remember: () => {},
        },
        edit: () => {},
        save: async () => {},
        run: async () => {},
      }),
    );
  assert.ok(render(2.01).includes('<button disabled="">saveSettings</button>'));
  assert.ok(render(2.01).includes('aria-invalid="true"'));
  assert.ok(
    !render(1.55).includes('<button disabled="">saveSettings</button>'),
  );
  assert.ok(!render(2).includes('role="alert"'));
});
