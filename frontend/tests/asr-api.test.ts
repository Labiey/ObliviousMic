import test from "node:test";
import assert from "node:assert/strict";
import { moduleName } from "../src/api";
import { seed } from "../src/graph";
import { freshNodeId } from "../src/ports";
import { moduleErrorKey } from "../src/module-errors";
import { translate } from "../src/translations";

test("ASR display names distinguish local Whisper from remote API without changing node identities", () => {
  assert.equal(
    moduleName("org.obliviousmic.asr", "zh-CN"),
    "语音识别 · Whisper",
  );
  assert.equal(moduleName("org.obliviousmic.asr_api", "zh-CN"), "在线语音识别");
  assert.equal(freshNodeId("org.obliviousmic.asr", seed), "asr_1");
  assert.equal(freshNodeId("org.obliviousmic.asr_api", seed), "asr_api_1");
  assert.equal(moduleName("core.gate", "zh-CN"), "音频门控");
});

test("remote ASR errors distinguish configuration, authentication, rate limits and provider failures in all languages", () => {
  const errors: Record<string, string> = {
    asr_api_key_required: "asrApiKeyRequired",
    asr_api_model_required: "asrApiModelRequired",
    asr_api_http_401: "asrApiCredentialsRejected",
    asr_api_http_403: "asrApiCredentialsRejected",
    asr_api_http_429: "asrApiRateLimited",
    asr_api_http_503: "asrApiUnavailable",
    asr_api_service_unavailable: "asrApiUnavailable",
    asr_api_request_timeout: "asrApiUnavailable",
    asr_api_response_invalid: "asrApiResponseInvalid",
    asr_api_redirect_rejected: "asrApiRedirectRejected",
    asr_api_bailian_region_invalid: "asrApiBailianRegionInvalid",
    asr_api_bailian_endpoint_invalid: "asrApiBailianEndpointInvalid",
  };
  for (const [code, expected] of Object.entries(errors)) {
    assert.equal(moduleErrorKey(code), expected);
    for (const language of ["zh-CN", "en", "ja"])
      assert.notEqual(translate(language, expected), expected);
  }
});
