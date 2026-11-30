import { useState } from "react";
import { FileAudio, Play } from "lucide-react";
import { endpointRole, type Graph } from "./graph";
import { api, upload } from "./api";
import { useLocale } from "./i18n";

export function EndpointOffline({
  graph,
  submit,
  execute,
}: {
  graph: Graph;
  submit: (path: string, payload: unknown) => Promise<unknown>;
  execute: (operation: () => Promise<unknown>) => Promise<unknown>;
}) {
  const { t } = useLocale();
  const [files, setFiles] = useState<Record<string, File | null>>({});
  const [texts, setTexts] = useState<Record<string, string>>({});
  const [languages, setLanguages] = useState<Record<string, string>>({});
  const [format, setFormat] = useState("wav");
  const [submitting, setSubmitting] = useState(false);
  const inputs = graph.nodes.filter(
    (node) => endpointRole(node.type)?.direction === "outputs",
  );
  const outputs = graph.nodes.filter(
    (node) => endpointRole(node.type)?.direction === "inputs",
  );
  const ready =
    inputs.length > 0 &&
    outputs.length > 0 &&
    inputs.every((node) => {
      const role = endpointRole(node.type)!;
      return role.kind === "audio"
        ? files[node.id]
        : role.port === "text" && texts[node.id]?.trim();
    });
  return (
    <section className="panel offline-panel">
      <FileAudio size={36} />
      <h2>{t("namedOffline")}</h2>
      <p>{t("namedOfflineHint")}</p>
      <form
        className="endpoint-bindings"
        onSubmit={(event) => {
          event.preventDefault();
          if (!ready || submitting) return;
          void execute(async () => {
            setSubmitting(true);
            const uploaded: string[] = [];
            let accepted = false;
            try {
              const bindings: Record<string, unknown> = {};
              for (const node of inputs) {
                if (endpointRole(node.type)!.kind === "audio") {
                  const { file_id } = await upload(files[node.id]!);
                  uploaded.push(file_id);
                  bindings[node.id] = { file_id };
                } else {
                  bindings[node.id] = {
                    text: texts[node.id],
                    language: languages[node.id] || "auto",
                  };
                }
              }
              const result =
                graph.execution === "dag"
                  ? await submit("offline-endpoint-jobs", {
                      graph,
                      inputs: bindings,
                      format,
                    })
                  : await submit("offline-jobs", {
                      graph,
                      file_id: uploaded[0],
                      format,
                    });
              accepted = true;
              return result;
            } finally {
              if (!accepted)
                await Promise.allSettled(
                  uploaded.map((id) => api(`uploads/${id}`, "DELETE")),
                );
              setSubmitting(false);
            }
          });
        }}
      >
        {inputs.map((node) => {
          const role = endpointRole(node.type)!;
          return (
            <div key={node.id} className="endpoint-binding">
              <span>
                {node.id} · {t(role.label)}
              </span>
              {role.kind === "audio" ? (
                <input
                  type="file"
                  accept=".wav,.flac"
                  required
                  disabled={submitting}
                  aria-label={node.id + " " + t("audioFile")}
                  onChange={(event) =>
                    setFiles({
                      ...files,
                      [node.id]: event.target.files?.[0] || null,
                    })
                  }
                />
              ) : role.port === "text" ? (
                <>
                  <textarea
                    value={texts[node.id] || ""}
                    required
                    maxLength={16384}
                    disabled={submitting}
                    aria-label={node.id + " " + t("textInputEndpoint")}
                    onChange={(event) =>
                      setTexts({ ...texts, [node.id]: event.target.value })
                    }
                  />
                  <select
                    value={languages[node.id] || "auto"}
                    aria-label={node.id + " " + t("language")}
                    onChange={(event) =>
                      setLanguages({
                        ...languages,
                        [node.id]: event.target.value,
                      })
                    }
                  >
                    <option value="auto">{t("automatic")}</option>
                    <option value="zh">中文</option>
                    <option value="en">English</option>
                    <option value="ja">日本語</option>
                  </select>
                </>
              ) : (
                <small>{t("unsupportedMetadataSource")}</small>
              )}
            </div>
          );
        })}
        <div className="offline-options">
          <span>preview · {t("previewOffline")}</span>
          <select
            aria-label={t("outputFormat")}
            value={format}
            onChange={(event) => setFormat(event.target.value)}
          >
            <option value="wav">WAV · float32</option>
            <option value="flac">FLAC · PCM24</option>
          </select>
        </div>
        <p>
          {t("namedOutputs")}:{" "}
          {outputs
            .map(
              (node) =>
                node.id +
                (endpointRole(node.type)!.kind === "audio"
                  ? `.${format}`
                  : ".jsonl"),
            )
            .join(" · ")}
        </p>
        <button disabled={!ready || submitting}>
          <Play size={15} />
          {t("runOffline")}
        </button>
      </form>
    </section>
  );
}
