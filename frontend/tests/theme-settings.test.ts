import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  ThemeSettingField,
  themeLabel,
  type ThemeField,
} from "../src/theme-settings";

test("theme labels follow the framework language and fall back to English", () => {
  const label = { en: "Panel opacity", "zh-CN": "卡片不透明度" };
  assert.equal(themeLabel(label, "zh-CN"), "卡片不透明度");
  assert.equal(themeLabel(label, "ja"), "Panel opacity");
  assert.equal(themeLabel("Studio", "ja"), "Studio");
});

test("theme controls preserve inherit, numeric ranges, typed choices and packaged image paths", () => {
  const render = (field: ThemeField, value: unknown) =>
    renderToStaticMarkup(
      createElement(ThemeSettingField, {
        field,
        value,
        images: ["assets/paper.png"],
        change: () => {},
      }),
    );
  const common = { id: "setting", label: "Setting", default: null };
  const inherited = render(
    {
      ...common,
      type: "number",
      minimum: 12,
      maximum: 20,
      step: 1,
      unit: "px",
    },
    null,
  );
  assert.match(inherited, /min="12" max="20" step="1"/);
  assert.match(inherited, /value=""/);
  assert.doesNotMatch(inherited, /<button/);
  const color = render({ ...common, type: "color" }, "#aabbcc");
  assert.match(color, /type="color"/);
  assert.match(color, /Setting HEX/);
  const image = render({ ...common, type: "image" }, "assets/paper.png");
  assert.match(image, /value="assets\/paper.png" selected/);
  assert.doesNotMatch(image, /https?:/);
  assert.match(
    render({ ...common, type: "toggle" }, true),
    /type="checkbox" checked/,
  );
  const text = render(
    { ...common, type: "text" },
    '<script>alert("x")</script>',
  );
  assert.doesNotMatch(text, /<script>/);
  assert.match(text, /&lt;script&gt;/);
});
