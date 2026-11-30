import test from "node:test";
import assert from "node:assert/strict";
import { moduleErrorKey } from "../src/module-errors";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Fields } from "../src/forms";
import { translate } from "../src/translations";

test("same-language bypass is a normal optional parameter with labels in all three languages", () => {
  const html = renderToStaticMarkup(
    createElement(Fields, {
      schema: {
        properties: {
          skip_same_language: {
            type: "boolean",
            default: true,
            apply_policy: "reprepare",
          },
        },
      },
      values: {},
      set: () => {},
      profiles: [],
      assets: [],
    }),
  );
  assert.ok(html.includes('type="checkbox" checked=""'));
  assert.ok(html.includes("translationSkipSameLanguageHint"));
  for (const language of ["zh-CN", "en", "ja"]) {
    for (const key of [
      "translationSkipSameLanguage",
      "translationSkipSameLanguageHint",
    ]) {
      assert.notEqual(translate(language, key), key);
    }
  }
});

test("translation errors distinguish keys, service failures and invalid text", () => {
  for (const status of [401, 403])
    assert.equal(
      moduleErrorKey(`translate_provider_http_${status}`),
      "translationCredentialsRejected",
    );
  assert.equal(
    moduleErrorKey("translate_provider_http_429"),
    "translationRateLimited",
  );
  assert.equal(
    moduleErrorKey("translate_provider_http_503"),
    "translationUnavailable",
  );
  assert.equal(
    moduleErrorKey("translate_service_unavailable"),
    "translationUnavailable",
  );
  assert.equal(
    moduleErrorKey("translate_endpoint_invalid"),
    "translationEndpointInvalid",
  );
  assert.equal(
    moduleErrorKey("translate_model_required"),
    "translationModelRequired",
  );
  assert.equal(
    moduleErrorKey("translate_response_incomplete"),
    "translationResponseInvalid",
  );
  assert.equal(moduleErrorKey("translate_text_limit"), "translationTextLimit");
  assert.equal(
    moduleErrorKey("translate_provider_http_400"),
    "translationRequestRejected",
  );
  assert.equal(
    moduleErrorKey("translate_engine_response_invalid"),
    "translationEngineResponseInvalid",
  );
  assert.equal(
    moduleErrorKey("translate_language_unsupported"),
    "translationLanguageUnsupported",
  );
});

test("module-defined enum labels preserve stable values and localize without host-specific engines", () => {
  const html = renderToStaticMarkup(
    createElement(Fields, {
      schema: {
        properties: {
          provider: {
            type: "string",
            enum: ["microsoft", "custom_engine", "unlabeled"],
            enum_labels: {
              microsoft: {
                "zh-CN": "Microsoft（免密钥）",
                en: "Microsoft (web)",
              },
              custom_engine: "Custom label",
            },
          },
        },
      },
      values: { provider: "microsoft" },
      set: () => {},
      profiles: [],
      assets: [],
    }),
  );
  assert.ok(html.includes('value="microsoft" selected="">Microsoft（免密钥）'));
  assert.ok(html.includes('value="custom_engine">Custom label'));
  assert.ok(html.includes('value="unlabeled">unlabeled'));
});
