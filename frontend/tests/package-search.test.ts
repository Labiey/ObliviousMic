import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { I18nProvider } from "../src/i18n";
import { PackageCard } from "../src/package-catalog";
import {
  SearchFeed,
  mergePackages,
  packageText,
  packageInstalling,
  type PackageEntry,
  type SearchPage,
} from "../src/package-search";
import type { Job } from "../src/types";

function item(
  id = "voice",
  repository_id = 1,
  version = "1.0.0",
): PackageEntry {
  return {
    selection_id: id,
    package_type: "module",
    package_id: id,
    version,
    name: null,
    display_names: { en: "Voice" },
    description: null,
    descriptions: {},
    publisher: "ActualOwner",
    repository: "ActualOwner/voice",
    repository_id,
    license: "MIT",
    sha256: "a".repeat(64),
    bytes: 42,
    compatible: true,
    conflict: false,
    official: false,
    check_state: "available",
  };
}
function page(
  entries: PackageEntry[],
  cursor: string | null = null,
): SearchPage {
  return {
    entries,
    next_cursor: cursor,
    has_more: !!cursor,
    cache: {
      state: "cached",
      updated_at: "2026-10-29T19:17:00Z",
      commit: "a".repeat(40),
    },
    errors: [],
    page_size: 20,
    query: "",
    kind: "module",
  };
}
test("debounced invalidation ignores stale responses even when cancellation is ignored", async () => {
  const pending: {
    resolve: (value: SearchPage) => void;
    signal: AbortSignal;
  }[] = [];
  const feed = new SearchFeed(
    (_body, signal) =>
      new Promise((resolve) => pending.push({ resolve, signal })),
  );
  const old = feed.reset("old", "module");
  feed.invalidate();
  assert.equal(pending[0].signal.aborted, true);
  const fresh = feed.reset("fresh", "theme");
  pending[1].resolve(page([item("fresh")]));
  await fresh;
  pending[0].resolve(page([item("old")]));
  await old;
  assert.deepEqual(
    feed.state.entries.map((e) => e.package_id),
    ["fresh"],
  );
});
test("load-more prevents double requests, retains rows on error, retries same cursor and deduplicates", async () => {
  const bodies: any[] = [];
  let finish!: (value: SearchPage) => void;
  const feed = new SearchFeed(async (body) => {
    bodies.push(body);
    if (bodies.length === 1) return page([item("first")], "cursor-1");
    if (bodies.length === 2) throw new Error("github_rate_limited");
    return new Promise((resolve) => {
      finish = resolve;
    });
  });
  await feed.reset("voice", "module");
  await feed.more();
  assert.equal(feed.state.entries.length, 1);
  assert.equal(feed.state.cursor, "cursor-1");
  const loading = feed.more();
  await feed.more();
  assert.equal(bodies.length, 3);
  assert.deepEqual(bodies[1], bodies[2]);
  finish(page([item("first"), item("second")]));
  await loading;
  assert.deepEqual(
    feed.state.entries.map((e) => e.package_id),
    ["first", "second"],
  );
});
test("local cards render during online lookup and survive a failed continuation", async () => {
  const bodies: object[] = [];
  let startOnline!: () => void;
  let failOnline!: (error: Error) => void;
  const requested = new Promise<void>((resolve) => (startOnline = resolve));
  const deferred = new Promise<SearchPage>((_, reject) => (failOnline = reject));
  const feed = new SearchFeed(async (body) => {
    bodies.push(body);
    if (bodies.length === 1) {
      return { ...page([item("local")], "online"), online_pending: true };
    }
    if (bodies.length === 2) {
      startOnline();
      return deferred;
    }
    return page([item("local", 1, "2.0.0"), item("remote")], "more");
  });

  const loading = feed.reset("voice", "module");
  await requested;
  assert.deepEqual(bodies, [
    { query: "voice", kind: "module", refresh: false, local_first: true },
    { cursor: "online" },
  ]);
  assert.equal(feed.state.loading, true);
  assert.deepEqual(feed.state.entries.map((entry) => entry.package_id), ["local"]);
  failOnline(new Error("github_unavailable"));
  await loading;
  assert.equal(feed.state.loading, false);
  assert.equal(feed.state.entries.length, 1);
  assert.equal(feed.state.cursor, "online");

  await feed.more();
  assert.deepEqual(bodies[1], bodies[2]);
  assert.deepEqual(
    feed.state.entries.map((entry) => [entry.package_id, entry.version]),
    [["local", "2.0.0"], ["remote", "1.0.0"]],
  );
  assert.equal(feed.state.cursor, "more");
});

test("online continuation from a previous query cannot replace the new results", async () => {
  let finishOld!: (result: SearchPage) => void;
  let notifyOld!: (signal: AbortSignal) => void;
  const started = new Promise<AbortSignal>((resolve) => (notifyOld = resolve));
  const feed = new SearchFeed((body, signal) => {
    if ("cursor" in body) {
      notifyOld(signal);
      return new Promise((resolve) => (finishOld = resolve));
    }
    if ("query" in body && body.query === "old") {
      return Promise.resolve({
        ...page([item("local")], "online"),
        online_pending: true,
      });
    }
    return Promise.resolve(page([item("new")]));
  });
  const old = feed.reset("old", "module");
  const retired = await started;
  await feed.reset("new", "module");
  assert.equal(retired.aborted, true);
  finishOld(page([item("stale")]));
  await old;
  assert.deepEqual(feed.state.entries.map((entry) => entry.package_id), ["new"]);
});

test("same ID from another repository marks earlier rows conflicted; same-source versions coalesce", () => {
  const merged = mergePackages(
    [item()],
    [item("voice", 1, "1.2.0"), item("voice", 2)],
  );
  assert.equal(merged.length, 2);
  assert.equal(merged[0].version, "1.2.0");
  assert.ok(merged.every((e) => e.conflict));
});
test("cards show verified publisher and language fallback without official badges or claimed authors", () => {
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: { getItem: () => "ja" },
  });
  let html: string;
  try {
    html = renderToStaticMarkup(
      createElement(I18nProvider, {
        children: createElement(PackageCard, {
          item: item(),
          packages: [],
          busy: false,
          install() {},
        }),
      }),
    );
  } finally {
    Reflect.deleteProperty(globalThis, "localStorage");
  }
  assert.match(html, /Voice/);
  assert.match(html, /ActualOwner/);
  assert.match(html, /unknow/);
  assert.doesNotMatch(html, /官方支持|Official support/);
  assert.equal(packageText({}, null, "ja"), "unknow");
});

test("installing one package leaves other module and theme cards available", (t) => {
  Object.defineProperty(globalThis, "localStorage", {
    configurable: true,
    value: { getItem: () => "zh-CN" },
  });
  t.after(() => {
    Reflect.deleteProperty(globalThis, "localStorage");
  });
  const first = item("voice");
  const second = item("translate");
  const theme = { ...item("voice"), package_type: "theme" as const };
  const job: Job = {
    job_id: "slow",
    kind: "package_install",
    state: "running",
    phase: "downloading_model",
    progress: 0.2,
    committed: false,
    target: { package_type: "module", package_id: "voice", version: "1.0.0" },
  };
  assert.equal(packageInstalling(first, [job]), true);
  assert.equal(packageInstalling({ ...first, version: "2.0.0" }, [job]), true);
  assert.equal(packageInstalling(second, [job]), false);
  assert.equal(packageInstalling(theme, [job]), false);
  for (const entry of [first, second, theme]) {
    const busy = packageInstalling(entry, [job]);
    const html = renderToStaticMarkup(
      createElement(
        I18nProvider,
        null,
        createElement(PackageCard, {
          item: entry,
          packages: [],
          busy,
          install() {},
        }),
      ),
    );
    assert.equal(/<button[^>]*disabled/.test(html), entry === first);
    if (busy) assert.match(html, /正在安装/);
  }
  assert.equal(
    packageInstalling(first, [{ ...job, state: "completed" }]),
    false,
  );
  assert.equal(
    packageInstalling(first, [{ ...job, state: "cancelled" }]),
    false,
  );
  assert.equal(packageInstalling(first, [{ ...job, state: "failed" }]), false);
});
