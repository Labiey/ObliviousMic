import { useEffect, useRef } from "react";
import { api } from "./api";
import { BrandMark } from "./brand-mark";
import { useTheme } from "./themes";

export class EasterEggClicks {
  private count = 0;
  private last = -Infinity;
  reset() {
    this.count = 0;
    this.last = -Infinity;
  }
  click(now: number) {
    this.count = now - this.last <= 1200 ? this.count + 1 : 1;
    this.last = now;
    if (this.count < 5) return false;
    this.reset();
    return true;
  }
}

export function ThemeEasterEgg({
  unlocked,
  failed,
}: {
  unlocked: () => void;
  failed: (error: unknown) => void;
}) {
  const { apply } = useTheme();
  const clicks = useRef(new EasterEggClicks());
  const icon = useRef<SVGSVGElement>(null);
  const pending = useRef(false);
  useEffect(() => {
    const resetOutside = (event: Event) => {
      if (!icon.current?.contains(event.target as Node)) clicks.current.reset();
    };
    const reset = () => clicks.current.reset();
    document.addEventListener("click", resetOutside, true);
    window.addEventListener("blur", reset);
    return () => {
      document.removeEventListener("click", resetOutside, true);
      window.removeEventListener("blur", reset);
    };
  }, []);
  async function activate() {
    if (pending.current || !clicks.current.click(performance.now())) return;
    pending.current = true;
    try {
      const catalog = await api("themes/unlock-masquerade", "POST");
      const selected = catalog.themes.find(
        (theme: { id: string; version: string }) =>
          theme.id === catalog.selected.id &&
          theme.version === catalog.selected.version,
      );
      if (!selected) throw new Error("themeLoadFailed");
      await apply(selected);
      window.dispatchEvent(new Event("obmic-themes-changed"));
      unlocked();
    } catch (error) {
      failed(error);
    } finally {
      pending.current = false;
    }
  }
  return (
    <BrandMark
      ref={icon}
      width={30}
      height={30}
      className="brand-icon"
      role="button"
      tabIndex={0}
      aria-label="ObliviousMic"
      onClick={() => void activate()}
      onKeyDown={(event) => {
        if ((event.key === "Enter" || event.key === " ") && !event.repeat) {
          event.preventDefault();
          void activate();
        }
      }}
    />
  );
}
