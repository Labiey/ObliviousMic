import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Jobs } from "../src/jobs";
import { effectiveJobState, formatJobTimestamp } from "../src/jobs";
import type { Job } from "../src/types";

test("job timestamps display seconds in the requested locale and preserve ISO values", () => {
  assert.match(
    formatJobTimestamp("2026-10-23T08:09:10Z", "en-US", "UTC"),
    /08:09:10/,
  );
  assert.equal(formatJobTimestamp("invalid", "zh-CN"), "—");
  const job: Job = {
    job_id: "timed",
    kind: "graph_transaction",
    state: "completed",
    phase: "completed",
    progress: 1,
    committed: true,
    result: { state: "COMMITTED" },
    created_at: "2026-10-23T08:09:10Z",
    finished_at: "2026-10-23T08:09:12Z",
  };
  const html = renderToStaticMarkup(
    createElement(Jobs, { jobs: [job], cancel: () => {} }),
  );
  assert.match(html, /dateTime="2026-10-23T08:09:10Z"/);
  assert.match(html, /jobCreatedAt/);
  assert.match(html, /jobFinishedAt/);
  const legacy = renderToStaticMarkup(
    createElement(Jobs, {
      jobs: [
        {
          ...job,
          created_at: undefined,
          finished_at: undefined,
          recorded_at: "2026-10-23T08:09:10Z",
        },
      ],
      cancel: () => {},
    }),
  );
  assert.match(legacy, /jobLegacyRecordedAt/);
  assert.doesNotMatch(legacy, /jobCreatedAt/);
});

test("rejected historical graph results cannot display completed, and pending activation stays running", () => {
  const job: Job = {
    job_id: "old",
    kind: "graph_transaction",
    state: "completed",
    phase: "completed",
    progress: 1,
    committed: false,
    result: { state: "REJECTED", error: "ValueError" },
  };
  assert.equal(effectiveJobState(job), "failed");
  const html = renderToStaticMarkup(
    createElement(Jobs, { jobs: [job], cancel: () => {} }),
  );
  assert.match(html, /job-state failed/);
  assert.match(html, /graphRejected/);
  assert.doesNotMatch(html, /jobCompleted/);
  assert.equal(
    effectiveJobState({ ...job, result: { state: "VERIFYING" } }),
    "running",
  );
});

test("endpoint jobs succeed only when the session reaches the requested state", () => {
  const job: Job = {
    job_id: "session",
    kind: "endpoint_device_stop",
    state: "completed",
    phase: "completed",
    progress: 1,
    committed: true,
    result: { state: "error", error: "audio_worker_still_stopping" },
  };
  assert.equal(effectiveJobState(job), "failed");
  assert.equal(
    effectiveJobState({
      ...job,
      result: { state: "stopped", error: "device_stop_failed" },
    }),
    "failed",
  );
  assert.equal(
    effectiveJobState({
      ...job,
      result: {
        state: "stopped",
        error: "file_cleanup_failed",
        cleanup_pending: true,
      },
    }),
    "failed",
  );
  assert.equal(
    effectiveJobState({
      ...job,
      result: {
        state: "stopped",
        error: "file_cleanup_failed",
        cleanup_pending: false,
      },
    }),
    "completed",
  );
  const start = { ...job, kind: "endpoint_device_start" };
  assert.equal(effectiveJobState(start), "failed");
  assert.equal(
    effectiveJobState({ ...start, result: { state: "running" } }),
    "completed",
  );
  assert.equal(effectiveJobState({ ...job, state: "cancelled" }), "cancelled");
});

test("graph preset failures display a translated repair instruction", () => {
  const html = renderToStaticMarkup(
    createElement(Jobs, {
      jobs: [
        {
          job_id: "incompatible",
          kind: "graph_transaction",
          state: "failed",
          phase: "failed",
          progress: 0.1,
          committed: false,
          error: "PublicModuleError",
          error_code: "preset_link_incompatible",
        },
      ],
      cancel: () => {},
    }),
  );
  assert.match(html, /presetLinkIncompatible/);
  assert.match(html, /\[preset_link_incompatible\]/);
});

test("history displays ten finished jobs and keeps all active controls, even with an older server", () => {
  const jobs: Job[] = Array.from({ length: 21 }, (_, i) => ({
    job_id: `finished-${i}`,
    kind: `finished-${i}`,
    state: ["completed", "cancelled", "failed"][i % 3],
    phase: "done",
    progress: 1,
    committed: false,
  }));
  jobs.push(
    ...["queued", "running"].map((state) => ({
      job_id: state,
      kind: state,
      state,
      phase: state,
      progress: 0,
      committed: false,
    })),
  );
  const html = renderToStaticMarkup(
    createElement(Jobs, { jobs, cancel: () => {} }),
  );
  assert.equal(html.match(/class="job"/g)?.length, 12);
  assert.match(html, /class="pill">12</);
  assert.match(html, /finished-9</);
  assert.doesNotMatch(html, /finished-10</);
  assert.equal(html.match(/>cancel<\/button>/g)?.length, 2);
});

test("public module errors explain cloud failures while retaining the diagnostic code", () => {
  const html = renderToStaticMarkup(
    createElement(Jobs, {
      jobs: [
        {
          job_id: "cloud",
          kind: "offline_endpoints",
          state: "failed",
          phase: "failed",
          progress: 0,
          committed: false,
          error: "GraphRuntimeError",
          error_code: "tts_provider_http_401",
        },
      ],
      cancel: () => {},
    }),
  );
  assert.match(html, /ttsCredentialsRejected/);
  assert.match(html, /tts_provider_http_401/);
  assert.doesNotMatch(html, /GraphRuntimeError/);
});

test("device reports and named offline artifacts render together without confusing output shapes", () => {
  const common = {
    state: "completed",
    phase: "completed",
    progress: 1,
    committed: true,
  };
  const jobs = [
    {
      ...common,
      job_id: "device",
      kind: "endpoint_device_start",
      result: { outputs: { speaker: { queued_frames: 0 } } },
    },
    {
      ...common,
      job_id: "offline",
      kind: "offline_endpoints",
      result: {
        outputs: [
          { endpoint: "voice", output_id: "audio-id", container: "wav" },
          { endpoint: "captions", output_id: "text-id", container: "jsonl" },
        ],
        report_id: "report-id",
      },
    },
  ] as Job[];
  const html = renderToStaticMarkup(
    createElement(Jobs, { jobs, cancel: () => {} }),
  );
  assert.match(html, /voice\.wav/);
  assert.match(html, /captions\.jsonl/);
  assert.match(html, /downloads\/report-id/);
  assert.doesNotMatch(html, /downloads\/undefined/);
});
