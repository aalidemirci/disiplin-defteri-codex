// Dosya listesi araması (denetim 23.12.2026): kapalı dosyalar sessizce gizleniyordu.

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";

import type { DisciplineCase } from "./api";

const dapi = vi.hoisted(() => ({ listCases: vi.fn() }));
vi.mock("./api", async (importActual) => ({
  ...(await importActual<typeof import("./api")>()),
  disiplinApi: dapi,
}));

import DisiplinPage from "./DisiplinPage";

const dosya = (id: number, ad: string, closed: string | null) =>
  ({
    id,
    case_no: `2026-2027-000${id}`,
    petition_date: "2026-10-01",
    current_stage: closed ? "CLOSED" : "PETITION",
    closed_at: closed,
    students: [{ id, full_name: ad, class_label: "10/A", student_number: "1" }],
  }) as DisciplineCase;

beforeEach(() => {
  dapi.listCases.mockResolvedValue([
    dosya(1, "Deniz Örnek", null),
    dosya(2, "Ece Deneme", "2026-11-01T10:00:00Z"),
  ]);
});

const ekran = (yol: string) =>
  render(
    <MemoryRouter initialEntries={[yol]}>
      <DisiplinPage />
    </MemoryRouter>,
  );

it("üst aramadan gelince kapalı dosya da bulunur", async () => {
  ekran("/disiplin?ara=ece");
  expect(await screen.findByText("Ece Deneme")).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: /Yalnızca açık/ })).not.toBeChecked();
});

it("sayfadaki aramada gizli kapalı eşleşme söylenir ve tek tıkla açılır", async () => {
  const user = userEvent.setup();
  ekran("/disiplin");
  await screen.findByText("Deniz Örnek");
  expect(screen.queryByText("Ece Deneme")).toBeNull();
  await user.type(screen.getByLabelText("Dosyalarda ara"), "ece");
  expect(screen.getByText(/1 kapalı dosya eşleşiyor/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /Kapalı dosyaları da göster/ }));
  expect(screen.getByText("Ece Deneme")).toBeInTheDocument();
});
