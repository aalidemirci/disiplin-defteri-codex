// Kurul toplantısında görüşülen disiplin dosyaları (Aşama 2, 23.12.2026): birden çok dosya,
// dosya başına tutanak, md. 191/2 dışlaması ve dosyaya özgü yedek üye.

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { SnackbarProvider } from "../../ui/SnackbarProvider";
import type { CouncilMeeting, SessionCase } from "./api";

const kapi = vi.hoisted(() => ({
  getMeeting: vi.fn(),
  awaitingCases: vi.fn(),
  casePreview: vi.fn(),
  addCase: vi.fn(),
  updateCase: vi.fn(),
  removeCase: vi.fn(),
  caseMinutes: vi.fn(),
}));
const indir = vi.hoisted(() => vi.fn());

vi.mock("./api", async (importActual) => {
  const actual = await importActual<typeof import("./api")>();
  return { ...actual, kurulApi: kapi };
});
vi.mock("../../lib/download", () => ({ saveBlob: indir }));

import ToplantiDetay from "./ToplantiDetay";

function dosya(overrides: Partial<SessionCase> = {}): SessionCase {
  return {
    id: 31,
    event: null,
    meeting_date: "2026-05-22",
    notes: "",
    attendees: [2, 3],
    attendee_names: ["Ilgaz Şahin", "Işık Yedek"],
    chair_absent: false,
    acting_chair: null,
    acting_chair_name: "",
    decisions: [{ id: 1, student: 4, student_name: "Ali Örnek", decision_no: "2026/1" }],
    case: 5,
    case_no: "2025-2026-0001",
    case_closed: false,
    students: [{ id: 4, name: "Ali Örnek", decision: "HERE" }],
    substitute_ids: [3],
    excluded_names: ["İpek Öğretmen"],
    decision_basis: "UNANIMITY",
    dissent_note: "",
    has_minutes: true,
    ...overrides,
  };
}

const IKINCI = dosya({
  id: 32,
  case: 6,
  case_no: "2025-2026-0002",
  students: [{ id: 8, name: "Ece Deneme", decision: "NONE" }],
  substitute_ids: [],
  excluded_names: [],
  decisions: [],
  has_minutes: false,
});

function toplanti(items: SessionCase[]): CouncilMeeting {
  return {
    id: 7,
    school_year: 1,
    council_type: "DISCIPLINE",
    council_type_display: "",
    meeting_no: 7,
    meeting_no_display: "T007",
    meeting_date: "2026-05-22",
    agenda: "",
    decision_text: "",
    decision_basis: "UNANIMITY",
    notes: "",
    minutes_type: "GENERAL",
    discipline_case: null,
    discipline_case_no: null,
    chair_absent: false,
    attendees: [],
    agenda_items: [],
    case_items: items,
    quorum: null,
  };
}

const ONIZLEME = {
  attending: [{ member_id: 2, member_name: "Ilgaz Şahin", title: "", is_substitute: false }],
  excluded: [{ member_id: 1, member_name: "İpek Öğretmen", title: "", is_substitute: false }],
  chair_name: "Ayşe Başkan",
  chair_absent: true,
  chair_conflicted: true,
  acting_chair: null,
  acting_chair_needed: true,
  acting_chair_options: [
    { member_id: 2, member_name: "Ilgaz Şahin", title: "", is_substitute: false },
  ],
  substitutes: [{ member_id: 3, member_name: "Işık Yedek", title: "", is_substitute: true }],
};

function ekran() {
  return render(
    <SnackbarProvider>
      <MemoryRouter>
        <ToplantiDetay meetingId={7} onBack={vi.fn()} />
      </MemoryRouter>
    </SnackbarProvider>,
  );
}

afterEach(() => vi.clearAllMocks());

describe("ToplantiDosyalari", () => {
  it("dosyaları karar durumuyla listeler; tutanak dosya başına indirilir", async () => {
    const user = userEvent.setup();
    kapi.getMeeting.mockResolvedValue(toplanti([dosya(), IKINCI]));
    kapi.caseMinutes.mockResolvedValue(new Blob());
    ekran();

    expect(await screen.findByText(/Görüşülen disiplin dosyaları \(2\)/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "2025-2026-0001" })).toHaveAttribute(
      "href",
      "/disiplin/5?sekme=kurul",
    );
    expect(screen.getByText(/Ali Örnek — karar girildi/)).toBeInTheDocument();
    expect(screen.getByText(/Ece Deneme — karar girilmedi/)).toBeInTheDocument();
    expect(screen.getByText(/katılamayan \(md\. 191\/2\): İpek Öğretmen/)).toBeInTheDocument();
    // Yalnız dosya görüşülen toplantıda genel sayfa sunulmaz; kararlı dosya çıkarılamaz;
    // karar tarihi = toplantı tarihi olduğundan tarih düzeltilemez.
    expect(screen.queryByRole("button", { name: /Karar defteri sayfası/ })).toBeNull();
    expect(screen.getAllByRole("button", { name: /Gündemden çıkar/ })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: /Tarihi düzelt/ })).toBeNull();

    await user.click(screen.getByRole("button", { name: /Dosya tutanağı/ }));
    await waitFor(() => expect(kapi.caseMinutes).toHaveBeenCalledWith(7, 31));
    expect(indir).toHaveBeenCalledWith(
      expect.any(Blob),
      "kurul-toplanti-tutanagi-T007-2025-2026-0001.pdf",
    );
  });

  it("gündeme dosya eklerken katılamayanlar gösterilir, yedek ve başkanlık eden seçilir", async () => {
    const user = userEvent.setup();
    kapi.getMeeting.mockResolvedValue(toplanti([IKINCI]));
    kapi.awaitingCases.mockResolvedValue([
      { id: 5, case_no: "2025-2026-0001", students: ["Ali Örnek"], referred_on: "2026-05-19" },
      { id: 6, case_no: "2025-2026-0002", students: ["Ece Deneme"], referred_on: "2026-05-19" },
    ]);
    kapi.casePreview.mockResolvedValue(ONIZLEME);
    kapi.addCase.mockResolvedValue(toplanti([IKINCI, dosya()]));
    ekran();

    await user.click(await screen.findByRole("button", { name: /Gündeme dosya ekle/ }));
    const secim = await screen.findByLabelText("Gündeme alınacak dosya");
    // Zaten gündemde olan dosya seçenek değildir.
    expect(secim).not.toHaveTextContent("2025-2026-0002");
    await user.selectOptions(secim, "5");
    expect(await screen.findByText(/Ayşe Başkan \(Başkan\), İpek Öğretmen/)).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/başkanlık eden öğretmen üye/), "2");
    await user.click(screen.getByRole("checkbox", { name: /Işık Yedek/ }));
    await user.click(screen.getByRole("button", { name: /Dosyayı gündeme al/ }));

    expect(kapi.addCase).toHaveBeenCalledWith(7, {
      case: 5,
      substitute_member_ids: [3],
      acting_chair_member_id: 2,
    });
    expect(await screen.findByText(/Görüşülen disiplin dosyaları \(2\)/)).toBeInTheDocument();
  });

  it("karar esası ve karşı görüş dosya başına kaydedilir", async () => {
    const user = userEvent.setup();
    kapi.getMeeting.mockResolvedValue(toplanti([dosya()]));
    kapi.casePreview.mockResolvedValue({
      ...ONIZLEME,
      chair_absent: false,
      chair_conflicted: false,
      acting_chair_needed: false,
    });
    kapi.updateCase.mockResolvedValue(
      toplanti([dosya({ decision_basis: "MAJORITY", dissent_note: "Ceza ağır." })]),
    );
    ekran();

    await user.click(await screen.findByRole("button", { name: "Düzenle" }));
    expect(await screen.findByRole("checkbox", { name: /Işık Yedek/ })).toBeChecked();
    await user.selectOptions(screen.getByLabelText("Karar esası"), "MAJORITY");
    await user.type(screen.getByLabelText(/Karşı görüş/), "Ceza ağır.");
    await user.click(screen.getByRole("button", { name: "Kaydet" }));

    expect(kapi.updateCase).toHaveBeenCalledWith(7, 31, {
      substitute_member_ids: [3],
      acting_chair_member_id: null,
      decision_basis: "MAJORITY",
      dissent_note: "Ceza ağır.",
    });
    expect(await screen.findByText(/Oy çoğunluğu · Karşı görüş: Ceza ağır\./)).toBeInTheDocument();
  });
});
