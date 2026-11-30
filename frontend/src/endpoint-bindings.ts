import type { DeviceSelection } from "./types";

type Bindings = Record<string, Record<string, DeviceSelection>>;
type Endpoint = { kind: string };

export function reconcileEndpointBindings(
  endpoints: {
    inputs: Record<string, Endpoint>;
    outputs: Record<string, Endpoint>;
  },
  types: Record<string, string>,
  saved: Bindings,
): Bindings {
  return Object.fromEntries(
    (["inputs", "outputs"] as const).map((direction) => [
      direction,
      Object.fromEntries(
        Object.entries(endpoints[direction])
          .filter(
            ([key, endpoint]) =>
              endpoint.kind === "audio" &&
              ![
                "core.file_source",
                "core.app_capture",
                "core.soundboard",
              ].includes(types[key]),
          )
          .map(([key]) => [key, saved[direction]?.[key] ?? null]),
      ),
    ]),
  );
}
