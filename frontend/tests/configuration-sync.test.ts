import test from "node:test";
import assert from "node:assert/strict";
import { reconcileConfiguration } from "../src/configuration-sync";
import { seed } from "../src/graph";
import type { Configuration } from "../src/types";

const configuration: Configuration = {
  workspace_schema: 1,
  profile_id: "current",
  revision: 2,
  graph: structuredClone(seed),
  updated_at: "before",
  routes: {
    input_device: 2,
    output_device: 3,
    sample_rate: 48000,
    output_sample_rate: 48000,
    channels: 1,
    output_channels: 1,
  },
};

test("start-time device refresh rebases the saved token and routes without overwriting local choices", () => {
  const before = structuredClone(configuration);
  const remote = structuredClone(before);
  remote.revision++;
  remote.routes.input_device = 4;
  remote.routes.output_device = 5;
  const local = { ...before.routes, channels: 2 };
  assert.deepEqual(reconcileConfiguration(before, remote, local), {
    ...local,
    input_device: 4,
    output_device: 5,
  });
  assert.equal(before.routes.input_device, 2);
  assert.equal(local.input_device, 2);
});

test("identical simultaneous route choices merge, but conflicting ones require review", () => {
  const remote = structuredClone(configuration);
  remote.revision++;
  remote.routes.output_device = 5;
  assert.equal(
    reconcileConfiguration(configuration, remote, {
      ...configuration.routes,
      output_device: 5,
    }).output_device,
    5,
  );
  assert.throws(
    () =>
      reconcileConfiguration(configuration, remote, {
        ...configuration.routes,
        output_device: 6,
      }),
    /configuration_revision_conflict/,
  );
});

test("a different saved graph, workspace or older token cannot be silently overwritten", () => {
  const remote = structuredClone(configuration);
  remote.revision++;
  remote.graph.edges = [];
  assert.throws(
    () => reconcileConfiguration(configuration, remote, configuration.routes),
    /configuration_revision_conflict/,
  );
  assert.throws(
    () =>
      reconcileConfiguration(
        configuration,
        {
          ...configuration,
          profile_id: "another",
        },
        configuration.routes,
      ),
    /configuration_revision_conflict/,
  );
  assert.throws(
    () =>
      reconcileConfiguration(
        configuration,
        {
          ...configuration,
          revision: 1,
        },
        configuration.routes,
      ),
    /configuration_revision_conflict/,
  );
});
