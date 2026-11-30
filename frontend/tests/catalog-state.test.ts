import test from "node:test";
import assert from "node:assert/strict";
import { catalogInstallState } from "../src/catalog-state.ts";
import { translate } from "../src/translations.ts";

const entry = {
  module_id: "org.obliviousmic.campplus",
  version: "1.2.0",
  sha256: "release-digest",
};
const installed = (version: string, sha256 = "old-digest", active = true) => ({
  module_id: entry.module_id,
  version,
  bundle_sha256: sha256,
  active,
});

test("old CAM++ and BSRNN installations are updates rather than absent modules", () => {
  for (const name of ["campplus", "bsrnn"]) {
    const module_id = `org.obliviousmic.${name}`;
    assert.deepEqual(
      catalogInstallState({ ...entry, module_id }, [
        { ...installed("1.1.2"), module_id },
      ]),
      { status: "update", installedVersion: "1.1.2" },
    );
  }
  assert.equal(catalogInstallState(entry, []).status, "available");
  assert.equal(
    catalogInstallState(entry, [
      { ...installed("1.2.0"), module_id: "other.module" },
    ]).status,
    "available",
  );
});

test("matching installed releases are recognized and content conflicts remain blocked", () => {
  assert.deepEqual(
    catalogInstallState(entry, [installed("1.2.0", entry.sha256)]),
    { status: "installed", installedVersion: "1.2.0" },
  );
  for (const hash of [undefined, "different-digest"]) {
    assert.equal(
      catalogInstallState(entry, [
        { ...installed("1.2.0"), bundle_sha256: hash },
      ]).status,
      "conflict",
    );
  }
});

test("multiple installed versions use numeric ordering and never recommend downgrades", () => {
  const packages = [
    installed("1.2.0", entry.sha256, false),
    installed("1.1.2"),
  ];
  assert.equal(catalogInstallState(entry, packages).status, "installed");
  assert.equal(packages[0].version, "1.2.0");
  assert.deepEqual(catalogInstallState(entry, [installed("1.10.0")]), {
    status: "installed",
    installedVersion: "1.10.0",
  });
  assert.deepEqual(
    catalogInstallState({ ...entry, version: "1.10.0" }, [installed("1.2.0")]),
    { status: "update", installedVersion: "1.2.0" },
  );
  assert.equal(
    catalogInstallState(entry, [installed("1.2.0"), installed("2.0.0")]).status,
    "conflict",
  );
});

test("installation and update messages include versions in every supported language", () => {
  for (const language of ["zh-CN", "en", "ja"]) {
    assert.ok(
      translate(language, "installedModuleVersion", {
        version: "1.1.2",
      }).includes("1.1.2"),
    );
    assert.ok(
      translate(language, "updateModuleVersion", { version: "1.2.0" }).includes(
        "1.2.0",
      ),
    );
  }
});
