import assert from "node:assert/strict";
import test from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import {
  graphReadyForStart,
  GraphReadyLight,
  ServiceConnection,
} from "../src/connection-status";
import type { GraphStatus, Metrics, Workspace } from "../src/types";

const ready = {
  connected: true,
  status: {
    state: "applied",
    workspace_profile_id: "selected",
    configuration_revision: 5,
  } as GraphStatus,
  metrics: {
    active_revision: 7,
    workspace_profile_id: "selected",
    runtime: { state: "idle" },
    devices: { state: "stopped" },
    transactions: [],
  } as unknown as Metrics,
  workspace: {
    active_profile_id: "selected",
    configuration: { revision: 5 },
  } as Workspace,
  applying: false,
};

test("current graph is green when the selected saved configuration has been applied, including normal stop", () => {
  assert.equal(graphReadyForStart(ready), true);
  for (const state of ["running", "ready", "idle"]) {
    assert.equal(
      graphReadyForStart({
        ...ready,
        metrics: { ...ready.metrics, runtime: { state } },
      }),
      true,
    );
  }
  assert.equal(
    graphReadyForStart({
      ...ready,
      metrics: { ...ready.metrics, devices: { state: "running" } },
    }),
    true,
  );
});

test("disconnection, unknown state and stale graph snapshots never stay green", () => {
  for (const change of [
    { connected: false },
    { status: null },
    { metrics: null },
    { workspace: null },
    { applying: true },
  ])
    assert.equal(graphReadyForStart({ ...ready, ...change }), false);
  for (const state of ["not_applied", "applying"] as const)
    assert.equal(
      graphReadyForStart({ ...ready, status: { ...ready.status, state } }),
      false,
    );
  for (const change of [
    { workspace_profile_id: "old" },
    { configuration_revision: 4 },
  ])
    assert.equal(
      graphReadyForStart({ ...ready, status: { ...ready.status, ...change } }),
      false,
    );
  assert.equal(
    graphReadyForStart({
      ...ready,
      metrics: { ...ready.metrics, workspace_profile_id: "old" },
    }),
    false,
  );
  assert.equal(
    graphReadyForStart({
      ...ready,
      metrics: { ...ready.metrics, active_revision: 0 },
    }),
    false,
  );
});

test("an unapplied preview or failed draft application does not disable a ready main", () => {
  assert.equal(
    graphReadyForStart({
      ...ready,
      status: { ...ready.status, state: "saved_not_applied" },
    }),
    true,
  );
});

test("runtime failure, switching and device cleanup require a red graph light", () => {
  for (const state of ["safe", "failed", "disposed", "unknown"])
    assert.equal(
      graphReadyForStart({
        ...ready,
        metrics: { ...ready.metrics, runtime: { state } },
      }),
      false,
    );
  for (const state of ["COMMIT_REQUESTED", "SWITCHING", "VERIFYING"])
    assert.equal(
      graphReadyForStart({
        ...ready,
        metrics: { ...ready.metrics, transactions: [{ state }] },
      }),
      false,
    );
  for (const host of [
    { state: "error" },
    { state: "starting" },
    { state: "stopping" },
    { state: "stopped", cleanup_pending: true },
  ]) {
    assert.equal(
      graphReadyForStart({
        ...ready,
        metrics: { ...ready.metrics, devices: host },
      }),
      false,
    );
    assert.equal(
      graphReadyForStart({
        ...ready,
        metrics: {
          ...ready.metrics,
          requires_named_device_controls: true,
          endpoint_devices: host,
        },
      }),
      false,
    );
  }
});

test("connection text and both accessible lights reflect their actual state", () => {
  const render = (connected: boolean) =>
    renderToStaticMarkup(createElement(ServiceConnection, { connected }));
  assert.match(render(false), /dot red/);
  assert.match(render(false), /localConnectionDisconnected/);
  assert.doesNotMatch(render(false), />connected</);
  assert.match(render(true), />connected</);
  assert.doesNotMatch(render(true), /dot red/);
  assert.match(
    renderToStaticMarkup(createElement(GraphReadyLight, { ready: false })),
    /dot red.*currentGraphNotReady/,
  );
  assert.match(
    renderToStaticMarkup(createElement(GraphReadyLight, { ready: true })),
    /currentGraphReady/,
  );
});
