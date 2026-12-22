// M3 tema değiştirici — Top App Bar'a yerleştirilir. Açık/karanlık ikon arasında
// geçiş yapar; tercih localStorage'a yazılır (CLAUDE.md §7.5).
//
// Erişilebilirlik: yoğunluğa duyarlı hedef, aria-label, görünür focus halkası.

import { useTheme } from "../hooks/useTheme";
import Icon from "./Icon";

interface Props {
  className?: string;
  /** Koyu kenar çubuğunda: yazı rengi kenar çubuğu token'ından gelir. */
  onSidebar?: boolean;
}

export default function ThemeSwitcher({ className = "", onSidebar = false }: Props) {
  const { isDark, toggle } = useTheme();
  const label = isDark ? "Açık temaya geç" : "Karanlık temaya geç";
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
      aria-pressed={isDark}
      className={`group relative inline-flex h-[var(--dd-control-height)] w-[var(--dd-control-height)] items-center justify-center overflow-hidden rounded-shape-sm transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary ${tone} ${className}`}
    >
      {/* M3 state layer — parent overflow-hidden + rounded-full örtüyü kırpar. */}
      <span aria-hidden="true" className="state-layer" />
      <Icon name={isDark ? "light_mode" : "dark_mode"} />
    </button>
  );
}
