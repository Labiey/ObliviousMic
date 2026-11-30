import definitions from "../../src/obliviousmic/schemas/text-endpoint-settings-v1.json";
import type { Schema } from "./graph";

export function textEndpointSchema(type: string): Schema | null {
  if (type === "core.text_source") return definitions.input as Schema;
  if (type === "core.text_sink") return definitions.output as Schema;
  return null;
}
