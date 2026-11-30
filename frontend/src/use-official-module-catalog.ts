import { useCallback, useEffect, useRef, useState } from "react";
import bundled from "../../src/obliviousmic/official-catalog.json";
import { api } from "./api";
import type { CatalogEntry } from "./catalog-presentation";

export function useOfficialModuleCatalog(enabled: boolean) {
  const [entries, setEntries] = useState<CatalogEntry[]>(() =>
    bundled.modules.map((item) => ({ ...item, compatible: true })),
  );
  const [loading, setLoading] = useState(false);
  const [catalogError, setCatalogError] = useState(false);
  const pending = useRef<Promise<void> | null>(null);
  const reload = useCallback(() => {
    if (pending.current) return pending.current;
    setLoading(true);
    setCatalogError(false);
    pending.current = api("module-catalog")
      .then((catalog) => setEntries(catalog.modules))
      .catch(() => setCatalogError(true))
      .finally(() => {
        pending.current = null;
        setLoading(false);
      });
    return pending.current;
  }, []);
  useEffect(() => {
    if (enabled) void reload();
  }, [enabled, reload]);
  return { entries, loading, catalogError, reload };
}
