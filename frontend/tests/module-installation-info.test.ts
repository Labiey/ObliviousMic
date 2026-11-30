import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  ModuleInstallationInfo,
  installationMessages,
  githubRepository,
  type InstallationHint,
} from "../src/module-installation-info";
import { PackageCard } from "../src/package-catalog";
import { InstalledModuleCard } from "../src/installed-module-card";
import type { PackageEntry } from "../src/package-search";
import type { Module } from "../src/graph";

const hint: InstallationHint = {
  direct: true,
  framework_supported: true,
  framework: { min: "0.3.0rc1", max_exclusive: "1.0.0" },
  repository_url: "https://github.com/Labiey/ObliviousMic-Modules",
};
const noop = () => {};
function badge(value?: InstallationHint) {
  return renderToStaticMarkup(
    createElement(ModuleInstallationInfo, { hint: value }),
  );
}

test("only an explicit direct declaration within the framework range shows a circle check", () => {
  assert.match(badge(hint), /lucide-circle-check/);
  for (const value of [
    undefined,
    { ...hint, direct: null },
    { ...hint, direct: false },
    { ...hint, framework_supported: false },
  ]) {
    const html = badge(value);
    assert.match(html, /lucide-triangle-alert/);
    assert.doesNotMatch(html, /lucide-circle-check/);
  }
  assert.deepEqual(
    installationMessages({
      ...hint,
      direct: false,
      framework_supported: false,
    }),
    [
      "moduleAuthorPreparation",
      "moduleFrameworkWarning",
      "moduleDeclarationOnly",
      "modulePreparationInstructions",
    ],
  );
});

test("repository icon links are explicit HTTPS GitHub repositories and open without an opener", () => {
  assert.match(
    badge(hint),
    /href="https:\/\/github.com\/Labiey\/ObliviousMic-Modules"/,
  );
  assert.match(badge(hint), /noopener noreferrer/);
  assert.match(badge(hint), /lucide-github/);
  for (const value of [
    undefined,
    "javascript:alert(1)",
    "https://github.com.evil/A/B",
    "https://github.com/A/B?x=1",
    "https://github.com/A/B/tree/main",
  ]) {
    assert.equal(githubRepository(value), null);
    assert.doesNotMatch(
      badge({ ...hint, repository_url: value || null }),
      /<a /,
    );
  }
});

test("installed badges use local preparation rather than the author's preparation declaration", () => {
  const ready = { ready: true, reasons: [], missing_dependencies: [] };
  assert.match(
    badge({ ...hint, direct: false, local: ready }),
    /lucide-circle-check/,
  );
  const local = {
    ready: false,
    reasons: ["dependencies"],
    missing_dependencies: ["library>=2"],
  };
  assert.match(badge({ ...hint, local }), /lucide-triangle-alert/);
  assert.deepEqual(installationMessages({ ...hint, local }), [
    "moduleEnvironmentPending",
    "moduleEnvironmentDependencies",
    "moduleEnvironmentScope",
  ]);
  assert.match(
    badge({ ...hint, local: ready, framework_supported: false }),
    /lucide-triangle-alert/,
  );
});

const item: PackageEntry = {
  selection_id: "fixture",
  package_type: "module",
  package_id: "example.gain",
  version: "1.0.0",
  name: "Gain",
  display_names: {},
  description: "Gain",
  descriptions: {},
  publisher: "Alice",
  repository: "Alice/gain",
  repository_id: 7,
  license: "MIT",
  sha256: "a".repeat(64),
  bytes: 100,
  compatible: true,
  conflict: false,
  official: false,
  check_state: "available",
  installation_hint: { ...hint, framework_supported: false },
};

test("catalog uses readiness only for the exact installed version and package digest", () => {
  const current = { ...item, installation_hint: { ...hint, direct: false } };
  const installed = {
    module_id: current.package_id,
    version: current.version,
    bundle_sha256: current.sha256,
    environment_readiness: {
      ready: true,
      reasons: [],
      missing_dependencies: [],
    },
  };
  const render = (packages: Record<string, any>[], entry = current) =>
    renderToStaticMarkup(
      createElement(PackageCard, {
        item: entry,
        packages,
        busy: false,
        install: noop,
      }),
    );
  assert.match(render([installed]), /lucide-circle-check/);
  assert.match(render([]), /lucide-triangle-alert/);
  assert.match(
    render([installed], { ...current, version: "2.0.0" }),
    /lucide-triangle-alert/,
  );
  assert.match(
    render([{ ...installed, bundle_sha256: "b".repeat(64) }]),
    /lucide-triangle-alert/,
  );
});

test("catalog framework warning leaves installation enabled; existing protocol gate remains", () => {
  const props = { item, packages: [], busy: false, install: noop };
  const html = renderToStaticMarkup(createElement(PackageCard, props));
  assert.match(html, /lucide-triangle-alert/);
  assert.doesNotMatch(html, /disabled=/);
  assert.match(
    renderToStaticMarkup(
      createElement(PackageCard, {
        ...props,
        item: { ...item, compatible: false },
      }),
    ),
    /disabled=/,
  );
  const theme = renderToStaticMarkup(
    createElement(PackageCard, {
      ...props,
      item: { ...item, package_type: "theme" },
    }),
  );
  assert.doesNotMatch(theme, /module-installation-info/);
});

test("installed card uses the same author badge without inferring from local dependencies", () => {
  const module: Module = {
    manifest: {
      module_id: "example.gain",
      module_version: "1.0.0",
      name: "Gain",
      ports: { inputs: [], outputs: [] },
      processing: {},
    },
    settings_schema: {},
    actions: [],
    missing_dependencies: ["absent-library"],
    installation_hint: hint,
  };
  const html = renderToStaticMarkup(
    createElement(InstalledModuleCard, {
      module,
      entry: {
        module_id: "example.gain",
        name: "Gain",
        version: "1.0.0",
        license: "Apache-2.0",
        license_url: "https://github.com/Alice/gain/blob/main/LICENSE",
        description: "Gain",
        sha256: "a".repeat(64),
        bytes: 100,
        compatible: true,
        weight_status: "none",
      },
      packages: [],
      graph: {
        graph_schema: 1,
        graph_id: "main",
        revision: 0,
        nodes: [],
        edges: [],
      },
      busy: false,
      add: noop,
      openSettings: noop,
      reset: noop,
      remove: noop,
      activate: noop,
      uninstall: noop,
    }),
  );
  assert.match(html, /lucide-circle-check/);
  assert.match(html, /lucide-github/);
  assert.match(html, /absent-library/);
  assert.match(html, /<span class="pill catalog-license">Apache-2.0<\/span>/);
  assert.doesNotMatch(
    html,
    /href="https:\/\/github.com\/Alice\/gain\/blob\/main\/LICENSE"/,
  );
});
