import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { GraphManagement } from "../src/graph-management";

test("graph header separates saving a draft from validating and applying it", () => {
  const html = renderToStaticMarkup(
    createElement(GraphManagement, {
      graphs: [
        { profile_id: null, name: "Main" },
        { profile_id: "second", name: "Calls" },
      ],
      active: "second",
      busy: false,
      select: () => {},
      create: async () => {},
      rename: async () => {},
      remove: async () => {},
      duplicate: async () => {},
      apply: () => {},
      save: () => {},
    }),
  );
  assert.match(html, /value="second" selected="">Calls/);
  assert.equal((html.match(/>saveCurrentConfiguration</g) || []).length, 1);
  assert.equal((html.match(/>validateAndApply</g) || []).length, 1);
  assert.doesNotMatch(html, />validate<|>saveAndApply</);
  assert.doesNotMatch(html, /saveDraft|applyGraph|profileId|workspaceName/);
  const runActions = html.split('class="graph-run-actions"')[1];
  assert.match(runActions, />saveCurrentConfiguration</);
  assert.match(runActions, />validateAndApply</);
  // Naming and deletion are deliberate actions, not persistent inputs or a delete-on-select menu.
  assert.doesNotMatch(
    html,
    /<input|<dialog|<details|aria-label="deleteProcessingGraph"/,
  );
  assert.match(html, /aria-label="newProcessingGraph"/);
  assert.match(html, /aria-label="renameProcessingGraph"/);
  assert.match(html, />manageGraphs</);
});

test("a layout edit offers saving layout without asking to restart processing", () => {
  const html = renderToStaticMarkup(
    createElement(GraphManagement, {
      graphs: [{ profile_id: null, name: "Main" }],
      active: null,
      busy: false,
      select: () => {},
      create: async () => {},
      rename: async () => {},
      remove: async () => {},
      duplicate: async () => {},
      apply: () => {},
      save: () => {},
      layoutOnly: true,
    }),
  );
  assert.match(html, />saveLayout</);
  assert.match(html, /saveLayoutHint/);
  assert.doesNotMatch(html, />saveCurrentConfiguration</);
});
