import { hasUnsavedGraphChanges } from "./graph-status";
import type { Configuration, Routes } from "./types";

// Rebase only route changes made by idle device re-enumeration. A different
// saved graph or conflicting route edit still requires explicit user review.
export function reconcileConfiguration(
  before: Configuration,
  remote: Configuration,
  routes: Routes,
): Routes {
  if (
    remote.profile_id !== before.profile_id ||
    remote.revision < before.revision
  )
    throw new Error("configuration_revision_conflict");
  if (remote.revision === before.revision) return routes;
  if (
    hasUnsavedGraphChanges(
      remote.graph,
      before.graph,
      before.routes,
      before.routes,
      false,
    )
  )
    throw new Error("configuration_revision_conflict");
  const next = { ...routes };
  for (const key of Object.keys(routes) as (keyof Routes)[]) {
    const local = routes[key],
      saved = before.routes[key],
      updated = remote.routes[key];
    if (local !== saved && updated !== saved && local !== updated)
      throw new Error("configuration_revision_conflict");
    if (local === saved) Object.assign(next, { [key]: updated });
  }
  return next;
}
