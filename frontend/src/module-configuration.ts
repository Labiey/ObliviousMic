import { defaults, type Property, type Schema, type Conditions } from "./graph";

export function matchesConditions(
  conditions: Conditions,
  values: Record<string, unknown>,
) {
  return Object.entries(conditions).every(([key, allowed]) =>
    allowed.some((value) => Object.is(value, values[key])),
  );
}

export function fieldVisible(
  property: Property,
  values: Record<string, unknown>,
) {
  return matchesConditions(property.visible_when || {}, values);
}

export function visibleSchema(schema: Schema, values: Record<string, unknown>) {
  const effective = { ...defaults(schema), ...values };
  return {
    ...schema,
    properties: Object.fromEntries(
      Object.entries(schema.properties || {}).filter(([, p]) =>
        fieldVisible(p, effective),
      ),
    ),
  };
}

export function numericFieldInvalid(property: Property, value: unknown) {
  if (
    !["number", "integer"].includes(property.type || "") ||
    value === undefined
  )
    return false;
  return (
    typeof value !== "number" ||
    !Number.isFinite(value) ||
    (property.type === "integer" && !Number.isInteger(value)) ||
    (property.minimum !== undefined && value < property.minimum) ||
    (property.maximum !== undefined && value > property.maximum)
  );
}
