import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  catalogName,
  catalogDescription,
  catalogMatches,
  type CatalogEntry,
} from "../src/catalog-presentation";

const entries: CatalogEntry[] = JSON.parse(
  readFileSync(
    new URL("../../src/obliviousmic/official-catalog.json", import.meta.url),
    "utf8",
  ),
).modules.map((e: CatalogEntry) => ({ ...e, compatible: true }));
const entry = (name: string) => entries.find((e) => e.name === name)!;

test("all eight official module names follow the requested Chinese, English and Japanese copy", () => {
  const expected = {
    campplus: [
      "声纹识别 · CAM++",
      "Voiceprint Recognition · CAM++",
      "声紋認識 · CAM++",
    ],
    bsrnn: [
      "目标说话人分离 · BSRNN",
      "Target Speaker Separation · BSRNN",
      "目標話者分離 · BSRNN",
    ],
    asr: [
      "语音识别 · Whisper",
      "Speech Recognition · Whisper",
      "音声認識 · Whisper",
    ],
    denoise: [
      "通用语音降噪 · DPDFNet",
      "General Speech Denoising · DPDFNet",
      "汎用音声ノイズ除去 · DPDFNet",
    ],
    tts: ["在线语音合成", "Cloud Text-to-Speech", "音声合成"],
    subtitles: ["悬浮字幕", "Floating Subtitles", "フローティング字幕"],
    translate: ["文本翻译", "Text Translation", "テキスト翻訳"],
    asr_api: ["在线语音识别", "Cloud Speech Recognition", "クラウド音声認識"],
  };
  for (const [name, titles] of Object.entries(expected))
    ["zh-CN", "en", "ja"].forEach((language, i) =>
      assert.equal(catalogName(entry(name), language), titles[i]),
    );
});

test("missing module translations fall back to English rather than another framework language", () => {
  for (const item of entries) {
    assert.equal(catalogName(item, "de"), catalogName(item, "en"));
    assert.equal(
      catalogDescription(item, "de"),
      catalogDescription(item, "en"),
    );
  }
  const community = {
    ...entry("tts"),
    module_id: "community.example",
    name: "Example module",
    display_names: { en: "Example English name", "zh-CN": "模块中文名" },
    descriptions: { en: "English description", "zh-CN": "中文说明" },
  };
  assert.equal(catalogName(community, "zh-CN"), "模块中文名");
  assert.equal(catalogName(community, "ja"), "Example English name");
  assert.equal(catalogDescription(community, "ja"), "English description");
  assert.equal(
    catalogName(
      { ...community, display_names: { "zh-CN": "只有中文", en: " " } },
      "ja",
    ),
    "Example module",
  );
});

test("search matches only displayed names, including an English name when translation is missing", () => {
  for (const [name, query] of [
    ["campplus", "声纹识别"],
    ["asr", "Whisper"],
    ["tts", "在线语音合成"],
    ["denoise", "DPDFNet"],
    ["asr_api", "在线语音识别"],
  ])
    assert.ok(catalogMatches(entry(name), "zh-CN", query));
  assert.ok(!catalogMatches(entry("tts"), "zh-CN", "missing-module"));
  for (const [name, query] of [
    ["campplus", "campplus"],
    ["tts", "TTS"],
    ["asr_api", "ASR API"],
    ["asr_api", "org.obliviousmic.asr_api"],
    ["tts", "Cloud Text-to-Speech"],
  ])
    assert.ok(!catalogMatches(entry(name), "zh-CN", query));
  assert.ok(catalogMatches(entry("tts"), "en", "  CLOUD TEXT-TO-SPEECH  "));
  assert.ok(catalogMatches(entry("tts"), "de", "Cloud Text-to-Speech"));
  assert.ok(catalogMatches(entry("tts"), "zh-CN", ""));
});
