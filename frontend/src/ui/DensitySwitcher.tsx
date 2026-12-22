import { useDensity } from "../hooks/useDensity";
import Icon from "./Icon";

interface DensitySwitcherProps {
  collapsed?: boolean;
  className?: string;
  /** Koyu kenar çubuğunda: yazı rengi kenar çubuğu token'ından gelir. */
  onSidebar?: boolean;
}

export default function DensitySwitcher({
  collapsed = false,
  className = "",
  onSidebar = false,
}: DensitySwitcherProps) {
  const { isComfortable, toggle } = useDensity();
  const label = isComfortable ? "Kompakt görünüme geç" : "Rahat görünüme geç";

  // İki metin rengi sınıfı birlikte verilirse CSS sırası kazanır (yazı açık temada
  // okunmuyordu, denetim 22.12.2026) — bu yüzden yalnız biri basılır.
  const tone = onSidebar
    ? "text-on-sidebar-muted hover:bg-white/8 hover:text-on-sidebar"
    : "text-on-surface-variant hover:bg-on-surface/8 hover:text-on-surface";
  return (
    <button
      type="button"
      onClick={toggle}
      aria-label={label}
      title={label}
      aria-pressed={isComfortable}
      className={`group relative flex min-h-[var(--dd-control-height)] items-center overflow-hidden rounded-shape-md text-label-large transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${
        collapsed ? "w-full justify-center px-2" : "w-full gap-3 px-3"
      } ${tone} ${className}`}
    >
      <Icon name={isComfortable ? "density_small" : "density_medium"} size="lg" />
      {!collapsed && <span>{isComfortable ? "Rahat görünüm" : "Kompakt görünüm"}</span>}
    </button>
  );
}
