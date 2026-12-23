// Yazı kontrastı (denetim 23.12.2026): WCAG AA olağan yazı için en az 4,5 ister. Ana renk
// 3,97, seçili menü öğesi 2,98 veriyordu; renk belirteci değişirse bu test yakalar.

import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

const css = readFileSync("src/index.css", "utf8");
const koyuBas = css.indexOf('[data-theme="dark"] {');

function renk(ad: string, koyu: boolean): number[] {
  const kaynak = koyu ? css.slice(koyuBas) : css.slice(0, koyuBas);
  const m = new RegExp(`--${ad}: (\\d+) (\\d+) (\\d+);`).exec(kaynak);
  if (!m) throw new Error(`Belirteç yok: ${ad}`);
  return m.slice(1).map(Number);
}

function parlaklik(kanallar: number[]): number {
  const [r, g, b] = kanallar.map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function kontrast(a: number[], b: number[]): number {
  const [acik, koyu] = [parlaklik(a), parlaklik(b)].sort((x, y) => y - x);
  return (acik + 0.05) / (koyu + 0.05);
}

const YAZILAR = ["md-primary", "md-tertiary", "md-error", "dd-success", "md-on-surface-variant"];
const ZEMINLER = [
  "md-surface",
  "md-surface-container-lowest",
  "md-surface-container-low",
  "md-surface-container",
  "md-surface-container-high",
];

describe.each([
  ["açık", false],
  ["koyu", true],
])("%s tema", (_ad, koyu) => {
  it.each(YAZILAR)("%s bütün zeminlerde en az 4,5", (yazi) => {
    for (const zemin of ZEMINLER) {
      expect(kontrast(renk(yazi, koyu), renk(zemin, koyu)), zemin).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("dolu düğme ve seçili menü yazısı en az 4,5", () => {
    expect(kontrast(renk("md-on-primary", koyu), renk("md-primary", koyu))).toBeGreaterThanOrEqual(
      4.5,
    );
    expect(kontrast([255, 255, 255], renk("dd-sidebar-active", koyu))).toBeGreaterThanOrEqual(4.5);
  });
});
