import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { createElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { moduleName } from "../src/api";
import { catalogName, type CatalogEntry } from "../src/catalog-presentation";
import { I18nProvider } from "../src/i18n";
import { ModuleLibrary } from "../src/module-library";
import { GraphEditor } from "../src/graph-editor";
import type { Graph, Module } from "../src/graph";

const entries: CatalogEntry[] = JSON.parse(
  readFileSync(
    new URL("../../src/obliviousmic/official-catalog.json", import.meta.url),
    "utf8",
  ),
).modules;
const modules: Module[] = entries.map((entry) => ({
  manifest: {
    module_id: entry.module_id,
    module_version: "1.0.0",
    ports: { inputs: [], outputs: [] },
    processing: {},
  },
  settings_schema: {},
  actions: [],
  missing_dependencies: [],
}));
const graph: Graph = {
  graph_schema: 1,
  graph_id: "names",
  nodes: [],
  edges: [],
};

function render(language: string, children: ReactNode) {
  const previous = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: { getItem: () => language },
  });
  try {
    return renderToStaticMarkup(createElement(I18nProvider, null, children));
  } finally {
    if (previous) Object.defineProperty(globalThis, "localStorage", previous);
    else Reflect.deleteProperty(globalThis, "localStorage");
  }
}

test("installed and catalog module names agree in every framework language and English fallback", () => {
  for (const language of ["zh-CN", "en", "ja", "de"])
    for (const entry of entries)
      assert.equal(
        moduleName(entry.module_id, language),
        catalogName(entry, language),
      );
  assert.equal(moduleName("community.campplus", "zh-CN"), "community.campplus");
  assert.equal(moduleName("core.volume", "de"), "Volume Control");
});

test("installed cards and the graph palette render the same localized names for older installed packages", () => {
  for (const language of ["zh-CN", "en", "ja"]) {
    const installed = render(
      language,
      createElement(ModuleLibrary, {
        view: "installed",
        catalog: {
          entries,
          loading: false,
          catalogError: false,
          reload: async () => {},
        },
        modules,
        packages: [],
        profiles: [],
        assets: [],
        graph,
        add: () => {},
        openSettings: () => {},
        reset: async () => {},
        remove: async () => {},
        run: async () => {},
        refresh: async () => {},
        safe: async (f) => f(),
      }),
    );
    const editor = render(
      language,
      createElement(GraphEditor, {
        graph,
        modules,
        latestVersions: new Map(),
        selected: null,
        select: () => {},
        change: () => {},
        commitDrag: () => {},
        add: () => {},
        addEndpoint: () => {},
      }),
    );
    for (const entry of entries) {
      const name = catalogName(entry, language);
      assert.ok(installed.includes(`<h3>${name}</h3>`), name);
      assert.ok(editor.includes(`${name}<small>v1.0.0</small>`), name);
    }
    assert.ok(!installed.includes("<h3>campplus</h3>"));
    assert.ok(!editor.includes(">bsrnn<small>"));
  }
});
