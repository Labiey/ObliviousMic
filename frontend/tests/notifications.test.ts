import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { NotificationStack } from "../src/notifications";

test("a merge warning exposes the affected port and localizes the backend occurrence time", () => {
  const at = "2026-11-29T02:07:11.136+08:00";
  const html = renderToStaticMarkup(
    createElement(NotificationStack, {
      notifications: [
        {
          id: 1,
          kind: "warning",
          message: "mergeInputLate",
          detail: "merge_1.in3",
          at,
          persistent: false,
        },
      ],
      explain: (message) => message,
      dismiss: () => {},
    }),
  );
  assert.match(html, /notification-bubble warning/);
  assert.match(html, /role="status">mergeInputLate merge_1\.in3/);
  assert.ok(html.includes(`<time dateTime="${at}">`));
  assert.match(html, /11\.136<\/time>/);
});
