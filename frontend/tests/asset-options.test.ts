import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Fields } from "../src/forms";
import type { Schema } from "../src/graph";
import type { AssetOptions } from "../src/asset-options";

const privateModel = {
  sha256: "private-core",
  module_id: "example.separator",
  source_model_id: "private-core-source",
  artifact_kind: "baked_core",
  profile_id: "voice-one",
  profile_name: "Voice One",
};
const globalAssets = [
  { sha256: "whisper", module_id: "example.asr", source_model_id: "Whisper" },
  { sha256: "speaker", module_id: "example.speaker", source_model_id: "CAM++" },
  {
    sha256: "template",
    module_id: "example.separator",
    source_model_id: "Raw Template",
  },
];
const schema: Schema = {
  properties: { model_asset: { type: "string", format: "asset_id" } },
};
function render(options: AssetOptions, values = {}, fields = schema) {
  return renderToStaticMarkup(
    createElement(Fields, {
      schema: fields,
      values,
      set: () => {},
      profiles: [],
      assets: globalAssets,
      assetOptions: options,
    }),
  );
}

test("runtime selector displays only verified choices, never the global asset cache", () => {
  const html = render(
    { fields: { model_asset: [privateModel] } },
    { model_asset: "private-core" },
  );
  assert.match(html, /value="private-core" selected=""/);
  assert.doesNotMatch(html, /Whisper|CAM\+\+|Raw Template|value="template"/);
  assert.doesNotMatch(html, /unavailableAsset|noUsableAssets/);
});

test("each initialization field receives only its own role's resources", () => {
  const html = render(
    {
      fields: {
        speaker_asset: [globalAssets[1]],
        template_asset: [globalAssets[2]],
      },
    },
    {},
    {
      properties: {
        speaker_asset: { type: "string", format: "asset_id" },
        template_asset: { type: "string", format: "asset_id" },
      },
    },
  );
  const selects = [...html.matchAll(/<select[^>]*>(.*?)<\/select>/g)].map(
    (m) => m[1],
  );
  assert.equal(selects.length, 2);
  assert.match(selects[0], /CAM\+\+/);
  assert.doesNotMatch(selects[0], /Raw Template|Whisper/);
  assert.match(selects[1], /Raw Template/);
  assert.doesNotMatch(selects[1], /CAM\+\+|Whisper/);
});

test("unavailable saved choices are hidden with an explicit clear action without mutating settings", () => {
  const values = { model_asset: "template" };
  const html = render({ fields: { model_asset: [privateModel] } }, values);
  assert.match(html, /unavailableAsset/);
  assert.match(html, /<button type="button"[^>]*>clearAsset<\/button>/);
  assert.doesNotMatch(html, /value="template"/);
  assert.deepEqual(values, { model_asset: "template" });
});

test("empty, loading and failed results cannot fall back to unrelated models", () => {
  const empty = render({ fields: {} });
  assert.match(empty, /automaticAsset/);
  assert.match(empty, /noUsableAssets/);
  for (const options of [
    { fields: {}, loading: true },
    { fields: {}, failed: true },
  ]) {
    const html = render(options);
    assert.match(html, /<select disabled=""/);
    assert.doesNotMatch(html, /Whisper|CAM\+\+|Raw Template|noUsableAssets/);
  }
});
