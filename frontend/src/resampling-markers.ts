// Distances along the curve, measured from the source output port.
// Both groups point downstream; density describes the relative sample rate.
export function resamplingMarkers(
  length: number,
  inputRate: number,
  outputRate: number,
): number[] {
  if (inputRate === outputRate || length < 64) return [];
  const count = length >= 120 ? 3 : 2;
  const inset = Math.min(22, (length - 32) / 2);
  const span = (length - inset * 2 - 24) / 2;
  const spacing = (rate: number) =>
    Math.min(
      rate === Math.max(inputRate, outputRate) ? 8 : 18,
      span / (count - 1),
    );
  return [
    ...Array.from({ length: count }, (_, i) => inset + i * spacing(inputRate)),
    ...Array.from(
      { length: count },
      (_, i) => length - inset - (count - 1 - i) * spacing(outputRate),
    ),
  ];
}
