import type { SVGProps } from "react";

export function BrandMark(props: SVGProps<SVGSVGElement>) {
  return (
    <svg viewBox="0 0 128 128" width={28} height={28} {...props}>
      <use href="/favicon.svg#obmic-mark" />
    </svg>
  );
}
