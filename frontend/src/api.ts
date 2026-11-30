let workspaceScope: string | undefined;
export function setWorkspaceScope(value: string | null) {
  workspaceScope = value || "";
}
export async function api(
  path: string,
  method = "GET",
  payload?: unknown,
  signal?: AbortSignal,
) {
  const res = await fetch("/api/v1/" + path, {
    method,
    credentials: "same-origin",
    signal,
    headers: {
      ...(payload instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...(workspaceScope === undefined
        ? {}
        : { "X-Workspace-Id": workspaceScope }),
    },
    body:
      payload === undefined
        ? undefined
        : payload instanceof FormData
          ? payload
          : JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok)
    throw new Error(data.error || data.detail || `HTTP ${res.status}`);
  return data;
}
export async function upload(file: File, kind = "audio") {
  const form = new FormData();
  form.append("file", file);
  form.append("kind", kind);
  return api("uploads", "POST", form);
}
export { moduleName } from "./catalog-presentation";
