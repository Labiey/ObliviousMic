import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { EasterEggClicks, ThemeEasterEgg } from "../src/theme-easter-egg";
import { translate } from "../src/translations";

test("the theme egg requires five consecutive clicks and starts a new sequence afterwards", () => {
  const clicks = new EasterEggClicks();
  assert.deepEqual(
    [0, 100, 200, 300, 400].map((t) => clicks.click(t)),
    [false, false, false, false, true],
  );
  assert.equal(clicks.click(500), false);
});

test("a pause or unrelated click resets the discovery sequence", () => {
  const clicks = new EasterEggClicks();
  for (let i = 0; i < 4; i++) assert.equal(clicks.click(i * 100), false);
  assert.equal(clicks.click(2000), false);
  for (let i = 1; i < 4; i++) assert.equal(clicks.click(2000 + i * 100), false);
  clicks.reset();
  assert.equal(clicks.click(2400), false);
});

test("the logo is keyboard accessible without revealing the egg in its label", () => {
  const html = renderToStaticMarkup(
    createElement(ThemeEasterEgg, { unlocked: () => {}, failed: () => {} }),
  );
  assert.match(html, /role="button"/);
  assert.match(html, /tabindex="0"/);
  assert.match(html, /aria-label="ObliviousMic"/);
  assert.doesNotMatch(html, /aria-hidden="true"/);
  for (const language of ["zh-CN", "en", "ja"]) {
    assert.notEqual(
      translate(language, "masqueradeUnlocked"),
      "masqueradeUnlocked",
    );
  }
});
