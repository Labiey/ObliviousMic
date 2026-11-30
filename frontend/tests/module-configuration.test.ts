import test from "node:test";
import assert from "node:assert/strict";
import { visibleSchema } from "../src/module-configuration";

test("provider changes reveal only relevant fields while retaining inactive credentials", () => {
  const schema = {
    properties: {
      provider: { default: "local" },
      language: { default: "auto" },
      reference: { visible_when: { provider: ["local"] } },
      key: { secret: true, visible_when: { provider: ["cloud"] } },
      endpoint: {
        advanced: true,
        visible_when: { provider: ["cloud"], custom: [true] },
      },
      custom: { default: false },
    },
  };
  const values = { key: "saved-key", reference: "private-profile" };
  const before = structuredClone(values);
  assert.deepEqual(Object.keys(visibleSchema(schema, values).properties), [
    "provider",
    "language",
    "reference",
    "custom",
  ]);
  assert.deepEqual(
    Object.keys(
      visibleSchema(schema, { ...values, provider: "cloud" }).properties,
    ),
    ["provider", "language", "key", "custom"],
  );
  assert.ok(
    visibleSchema(schema, { ...values, provider: "cloud", custom: true })
      .properties.endpoint,
  );
  assert.deepEqual(values, before);
  assert.equal(
    visibleSchema(schema, { ...values, provider: "local" }).properties
      .reference,
    schema.properties.reference,
  );
});
