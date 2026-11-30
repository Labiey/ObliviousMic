import test from "node:test";
import assert from "node:assert/strict";
import { languageCatalogs, translate } from "../src/translations.ts";
test("language catalogs have matching keys and support interpolation and future locale fallback", () => {
  assert.deepEqual(
    Object.keys(languageCatalogs.en.messages).sort(),
    Object.keys(languageCatalogs["zh-CN"].messages).sort(),
  );
  assert.deepEqual(
    Object.keys(languageCatalogs.ja.messages).sort(),
    Object.keys(languageCatalogs.en.messages).sort(),
  );
  assert.equal(
    translate("ja", "graphCounts", { nodes: 3, edges: 2 }),
    "3 ノード · 2 接続",
  );
  assert.equal(
    translate("en", "graphCounts", { nodes: 3, edges: 2 }),
    "3 nodes · 2 connections",
  );
  assert.equal(translate("future", "home"), translate("zh-CN", "home"));
  assert.equal(translate("en", "futureKey"), "futureKey");
});
