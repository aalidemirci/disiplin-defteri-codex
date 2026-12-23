import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../../lib/api";
import type { StudentCard } from "../disiplin/api";

const dapi = vi.hoisted(() => ({ studentCard: vi.fn() }));
vi.mock("../disiplin/api", () => ({ disiplinApi: dapi }));

import OgrenciKartiPage from "./OgrenciKartiPage";

const KART: StudentCard = {
  student: {
    id: 7,
    full_name: "Örnek Öğrenci",
    student_number: "101",
    class_label: "10/A",
    status_display: "Aktif",
  },
  school_year_name: "2026-2027",
  behavior_point: 90,
  honor_eligible: false,
  warning_count: 1,
  penalty_count: 1,
  cases: [
    {
      id: 5,
      case_no: "2026-2027-0005",
      petition_date: "2026-11-02",
      stage_display: "Kurul kararı",
      closed_at: null,
      role_display: "Hakkında işlem yapılan",
      is_accused: true,
    },
  ],
  decisions: [
    {
      id: 3,
      case_id: 5,
      case_no: "2026-2027-0005",
      decision_date: "2026-11-10",
      penalty_type_display: "Kınama",
      suspension_days: null,
      approval_status_display: "Onaylandı",
      in_force: true,
      removed_on: null,
      behavior_point_deduction: 10,
    },
  ],
  warnings: [{ case_id: 2, case_no: "2025-2026-0002", warning_date: "2026-02-03" }],
  precautions: [],
  honors: [],
};

function ciz() {
  render(
    <MemoryRouter initialEntries={["/kisiler/ogrenci/7"]}>
      <Routes>
        <Route path="/kisiler/ogrenci/:id" element={<OgrenciKartiPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("OgrenciKartiPage", () => {
  it("geçmişi tek ekranda gösterir ve ilgili sekmeye bağlar", async () => {
    dapi.studentCard.mockResolvedValue(KART);
    ciz();
    expect(await screen.findByRole("heading", { name: "Örnek Öğrenci" })).toBeInTheDocument();
    expect(dapi.studentCard).toHaveBeenCalledWith(7);
    expect(screen.getByText("90")).toBeInTheDocument();
    expect(screen.getByText("Evet · −10 puan")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "2026-2027-0005" })[1]).toHaveAttribute(
      "href",
      "/disiplin/5?sekme=kurul",
    );
    expect(screen.getByRole("link", { name: "2025-2026-0002" })).toHaveAttribute(
      "href",
      "/disiplin/2?sekme=taraflar",
    );
    expect(screen.getByText("Onur belgesi teklifi yok.")).toBeInTheDocument();
    expect(screen.queryByText("Tedbirler")).not.toBeInTheDocument();
  });

  it("bulunamayan öğrencide iletiyi gösterir", async () => {
    dapi.studentCard.mockRejectedValue(new ApiError(404, "not_found", "Öğrenci bulunamadı."));
    ciz();
    expect(await screen.findByRole("alert")).toHaveTextContent("Öğrenci bulunamadı.");
  });
});
