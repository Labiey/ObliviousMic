import { createContext } from "react";
import type { Endpoint } from "./ports";
export const PortContext = createContext<{
  pending: Endpoint | null;
  hover: Endpoint | null;
  available: (e: Endpoint) => boolean;
  pick: (e: Endpoint) => void;
}>({ pending: null, hover: null, available: () => true, pick: () => {} });
