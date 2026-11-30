import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  availableModuleUpdates,
  olderModulePackages,
  protectedModuleVersions,
} from "../src/module-maintenance";
import { InstalledModuleCard } from "../src/installed-module-card";
import {
  ModuleMaintenancePanel,
  ModuleMaintenanceResult,
} from "../src/module-maintenance-panel";
import type { CatalogEntry } from "../src/catalog-presentation";
import type { Graph, Module } from "../src/graph";
import type { Job } from "../src/types";
import { translate } from "../src/translations";

const id = "org.obliviousmic.tts";
const entry: CatalogEntry = {
  module_id: id,
  name: "tts",
  version: "1.2.0",
  license: "Apache-2.0",
  license_url: "https://example.com/LICENSE",
  description: "TTS",
  sha256: "latest",
  bytes: 1,
  compatible: true,
  weight_status: "No weights",
};
const module: Module = {
  manifest: {
    module_id: id,
    module_version: "1.1.0",
    ports: { inputs: [], outputs: [] },
    processing: {},
  },
  settings_schema: {},
  actions: [],
  missing_dependencies: [],
};
const packages = [
  { module_id: id, version: "1.0.0", active: false },
  { module_id: id, version: "1.1.0", active: true },
];
const graph: Graph = {
  graph_schema: 1,
  graph_id: "test",
  nodes: [],
  edges: [],
};

test("maintenance counts only installed eligible updates, including reactivating an installed newest version", () => {
  assert.equal(availableModuleUpdates([entry], packages).length, 1);
  assert.equal(availableModuleUpdates([entry], []).length, 0);
  assert.equal(
    availableModuleUpdates([{ ...entry, compatible: false }], packages).length,
    0,
  );
  const latest = {
    module_id: id,
    version: "1.2.0",
    active: false,
    bundle_sha256: "latest",
  };
  assert.equal(
    availableModuleUpdates([entry], [...packages, latest]).length,
    1,
  );
  assert.equal(
    availableModuleUpdates([entry], [{ ...latest, active: true }]).length,
    0,
  );
  assert.equal(
    availableModuleUpdates([entry], [{ ...latest, version: "1.10.0" }]).length,
    0,
  );
  assert.equal(
    availableModuleUpdates([entry], [{ ...latest, bundle_sha256: "conflict" }])
      .length,
    0,
  );
  assert.deepEqual(
    olderModulePackages([...packages, latest]).map((p) => p.version),
    ["1.0.0", "1.1.0"],
  );
});

test("unsaved canvas references protect explicit and current module versions, deduplicated", () => {
  const selected: Graph = {
    ...graph,
    nodes: [
      { id: "a", type: id, module_version: "1.0.0" },
      { id: "b", type: id },
      { id: "c", type: id, module_version: "1.0.0" },
      { id: "mic", type: "core.capture" },
    ],
  };
  assert.deepEqual(protectedModuleVersions(selected, [module]), [
    { module_id: id, version: "1.0.0" },
    { module_id: id, version: "1.1.0" },
  ]);
});

test("installed cards group version management under a collapsed details section", () => {
  const html = renderToStaticMarkup(
    createElement(InstalledModuleCard, {
      module,
      entry,
      packages,
      graph,
      busy: false,
      add: () => {},
      openSettings: () => {},
      reset: () => {},
      remove: () => {},
      activate: () => {},
      uninstall: () => {},
    }),
  );
  assert.ok(
    html.includes("catalog-card-heading") && html.includes("catalog-license"),
  );
  assert.ok(html.includes("catalogLatestVersion") && html.includes("v1.2.0"));
  assert.ok(html.includes('class="installed-module-management"'));
  assert.ok(!html.includes('<details open=""'));
  assert.ok(
    html.includes("openModuleSettings") && html.includes("resetModule"),
  );
  assert.equal((html.match(/class="package-row"/g) || []).length, 2);
});

test("batch controls have counts, disable overlapping work and explain skipped or failed modules", () => {
  const props = {
    entries: [entry],
    packages,
    modules: [module],
    graph,
    jobs: [] as Job[],
    run: async () => ({}),
    refresh: async () => {},
    safe: async (f: () => Promise<any>) => f(),
    reload: async () => {},
    loading: false,
  };
  const html = renderToStaticMarkup(
    createElement(ModuleMaintenancePanel, props),
  );
  assert.ok(
    html.includes("moduleUpdateAll") && html.includes("moduleCleanupOld"),
  );
  assert.ok(!html.includes("disabled"));
  const busy = renderToStaticMarkup(
    createElement(ModuleMaintenancePanel, {
      ...props,
      jobs: [
        {
          job_id: "one",
          kind: "module_update_all",
          state: "running",
          phase: "running",
          progress: 0,
          committed: false,
        },
      ],
    }),
  );
  assert.equal((busy.match(/disabled=""/g) || []).length, 2);
  const result = renderToStaticMarkup(
    createElement(ModuleMaintenanceResult, {
      result: {
        removed: [],
        skipped: [{ module_id: id, version: "1.0.0", reason: "referenced" }],
        failed: [],
      },
    }),
  );
  assert.ok(
    result.includes("moduleCleanupReferenced") && result.includes("v1.0.0"),
  );
  for (const language of ["zh-CN", "en", "ja"])
    for (const key of [
      "moduleCleanupOld",
      "moduleUpdateAll",
      "moduleCleanupReferenced",
    ])
      assert.notEqual(translate(language, key), key);
});
