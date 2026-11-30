import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Jobs } from "../src/jobs";
import { moduleErrorKey } from "../src/module-errors";
import { translate } from "../src/translations";
import type { Job } from "../src/types";

test("download failures distinguish certificate, TLS, DNS, timeout, connection and server errors", () => {
  const codes: Record<string, string> = {
    download_certificate_failed: "downloadCertificateFailed",
    download_tls_failed: "downloadTlsFailed",
    download_timeout: "downloadTimeout",
    download_dns_failed: "downloadDnsFailed",
    download_connection_failed: "downloadConnectionFailed",
    download_http_error: "downloadHttpError",
  };
  for (const [code, key] of Object.entries(codes)) {
    assert.equal(moduleErrorKey(code), key);
    for (const language of ["zh-CN", "en", "ja"])
      assert.notEqual(translate(language, key), key);
  }
  const html = renderToStaticMarkup(
    createElement(Jobs, {
      jobs: [
        {
          job_id: "download",
          kind: "module_install",
          state: "failed",
          phase: "failed",
          progress: 0.1,
          committed: false,
          error: "PublicModuleError",
          error_code: "download_certificate_failed",
        } as Job,
      ],
      cancel: () => {},
    }),
  );
  assert.ok(html.includes("download_certificate_failed"));
  assert.ok(!html.includes("PublicModuleError"));
});
