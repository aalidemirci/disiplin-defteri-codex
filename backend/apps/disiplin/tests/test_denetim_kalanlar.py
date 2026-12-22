"""22.12.2026 denetiminin kalan kusurları: geçmiş yılın sınıfı, yinelenen karar no, panel
hatırlatmaları ve ikinci sayfaya taşan iki belge."""

from __future__ import annotations

from datetime import date
from io import BytesIO
from typing import Any

import pytest
from pypdf import PdfReader

from apps.disiplin import documents, selectors, services
from apps.disiplin.deadlines import Severity, collect_deadline_items
from apps.disiplin.models import (
    CaseStage,
    CouncilMeeting,
    DisciplineCase,
    DisciplineDecision,
    DocumentType,
    PenaltyType,
    PrincipalDecision,
)
from apps.disiplin.serializers import DecisionSerializer
from apps.disiplin.tests.factories import (
    SchoolYearFactory,
    StudentFactory,
    approve,
    committee_for,
    decide,
    ensure_terms,
)
from apps.okul.models import SchoolYear, StudentClassRecord
from apps.okul.services import school_year as year_service
from apps.okul.services import setup as okul_setup
from apps.okul.services import year_rollover

pytestmark = pytest.mark.django_db

PETITION = date(2026, 5, 18)
DECIDED = date(2026, 5, 22)


def _case(student: Any = None, *, referred: bool = True) -> DisciplineCase:
    committee_for(SchoolYearFactory())
    case = services.create_case(
        petition_date=PETITION,
        petitioner_name="İdare",
        petitioner_role="IDARE",
        summary="x",
        student_ids=[(student or StudentFactory()).pk],
    )
    if referred:
        services.add_event(
            case,
            CaseStage.DECIDED,
            date(2026, 5, 19),
            override=True,
            override_reason="Rehberlik atlandı.",
            principal_decisions=[PrincipalDecision.DISCIPLINE_COMMITTEE],
        )
        case.refresh_from_db()
    return case


def _decide(case: DisciplineCase, **kwargs: Any) -> DisciplineDecision:
    sid = case.case_students.get().student_id
    return decide(
        case,
        student_id=sid,
        penalty_type=PenaltyType.REPRIMAND,
        decision_date=DECIDED,
        **kwargs,
    )


def _pages(pdf: bytes) -> list[str]:
    return [" ".join((p.extract_text() or "").split()) for p in PdfReader(BytesIO(pdf)).pages]


def _new_year() -> SchoolYear:
    return year_rollover.create_next_school_year(
        name="2026-2027", start_date=date(2026, 9, 7), end_date=date(2027, 6, 25)
    ).school_year


def _ek1(case: DisciplineCase) -> str:
    pdf, _record = documents.generate_document(
        case,
        document_type=DocumentType.COMMITTEE_DECISION,
        generated_on=DECIDED,
        student_id=case.case_students.get().student_id,
    )
    return " ".join(_pages(pdf))


# --- 4. Geçmiş yılın belgesinde o yılki sınıf ------------------------------------------
def test_yukseltmeden_sonra_eski_kararin_belgesi_o_yilki_sinifi_basar() -> None:
    student = StudentFactory(class_level=10, class_section="A")
    case = _case(student)
    _decide(case)
    _new_year()
    year_rollover.promote_students(apply=True, today=date(2026, 9, 10))
    student.refresh_from_db()
    assert student.class_label == "11/A"

    text = _ek1(case)
    assert "10/A" in text
    assert "11/A" not in text


def test_ayni_yil_icinde_duzeltilen_sinif_belgeye_yansir() -> None:
    student = StudentFactory(class_level=10, class_section="A")
    case = _case(student)
    _decide(case)
    student.class_section = "B"
    student.save()
    assert "10/B" in _ek1(case)


def test_eski_yila_donup_ileri_gecmek_saklanan_sinifi_ezmez() -> None:
    old = SchoolYearFactory()
    student = StudentFactory(class_level=10, class_section="A")
    new = _new_year()
    year_rollover.promote_students(apply=True, today=date(2026, 9, 10))
    year_service.activate_school_year(old)
    year_service.activate_school_year(new)
    records = StudentClassRecord.objects.filter(student=student)
    assert [(r.school_year_id, r.class_label) for r in records] == [(old.pk, "10/A")]


# --- 5. Yinelenen karar numarası --------------------------------------------------------
def test_baska_dosyada_ayni_karar_no_uyarilir_engellenmez() -> None:
    first = _decide(_case(), decision_no="7")
    second = _decide(_case(), decision_no=" 7 ")
    assert selectors.same_numbered_decisions(second) == [first]
    (warning,) = DecisionSerializer(second).data["same_number_warnings"]
    assert first.case.case_no in warning

    other = _decide(_case(), decision_no="8")
    assert DecisionSerializer(other).data["same_number_warnings"] == []


def test_onceki_ders_yilinin_ayni_numarasi_cakisma_degildir() -> None:
    old = _decide(_case(), decision_no="7")
    new = _decide(_case(), decision_no="7")
    SchoolYear.objects.create(
        name="2024-2025", start_date=date(2024, 9, 9), end_date=date(2025, 6, 20)
    )
    DisciplineDecision.objects.filter(pk=old.pk).update(decision_date=date(2025, 5, 22))
    assert selectors.same_numbered_decisions(new) == []


# --- Panel ------------------------------------------------------------------------------
def test_uzun_sure_bekleyen_ilk_asama_dosyasi_hatirlatilir() -> None:
    case = _case(referred=False)

    def rows(today: date) -> list[Any]:
        return [i for i in collect_deadline_items(today) if i.link == f"/disiplin/{case.pk}"]

    assert rows(date(2026, 5, 25)) == []
    (row,) = rows(date(2026, 6, 15))
    assert row.severity == Severity.INFO
    assert row.title == "Dilekçe işlem bekliyor — 18.05.2026 tarihinden beri"

    # Yeni işlem sayacı yeniden başlatır.
    services.add_event(case, CaseStage.GUIDANCE_REFERRED, date(2026, 6, 12))
    assert rows(date(2026, 6, 15)) == []
    (row,) = rows(date(2026, 7, 10))
    assert row.title.startswith("Rehberlikten dönüş bekleniyor")


def test_gecmis_surede_doluyor_yazilmaz() -> None:
    _case()
    titles = [i.title for i in collect_deadline_items(date(2026, 6, 3))]
    assert any("Kurul karar süresi geçti" in t for t in titles)
    assert not any("doluyor" in t for t in titles)


# --- İkinci sayfaya taşan belgeler ------------------------------------------------------
def test_form15_veli_tebligi_tek_sayfaya_sigar(monkeypatch: pytest.MonkeyPatch) -> None:
    okul_setup.update_school_config(
        fields={
            "school_name": "Örnek Cumhuriyet Mesleki ve Teknik Anadolu Lisesi",
            "district": "Örnekköy",
            "principal_name": "Uydurma Müdür",
        }
    )
    student = StudentFactory(guardian_name="Uydurma Veli", guardian_kinship="ANNE")
    case = _case(student)
    approve(_decide(case, statute_ref="md. 164/1-h"))
    seen: list[int] = []
    original = documents.render_pdf_paged

    def spy(template: str, context: dict[str, Any]) -> tuple[bytes, int]:
        result = original(template, context)
        seen.append(result[1])
        return result

    monkeypatch.setattr(documents, "render_pdf_paged", spy)
    pdf, record = documents.generate_document(
        case,
        document_type=DocumentType.PENALTY_NOTICE,
        generated_on=DECIDED,
        recipient=documents.RECIPIENT_PARENT,
        student_id=student.pk,
    )
    assert seen == [2, 1]  # olağan düzen taşıyor, sıkı düzen sığıyor
    assert record is not None
    assert record.page_count == 1
    (page,) = _pages(pdf)
    assert "Örnek şerh" in page


def _minutes(text: str) -> CouncilMeeting:
    year = SchoolYearFactory()
    ensure_terms(year)
    meeting: CouncilMeeting = services.create_council_meeting(
        school_year_id=year.pk,
        council_type="HONOR",
        meeting_date=DECIDED,
        agenda="Onur belgesi teklifleri",
        decision_text=text,
        attendees=[
            {
                "person_name": f"Üye Kişi{n}",
                "title": "Öğretmen",
                "attendee_role": "VOTING_MEMBER",
                "is_chair": n == 0,
            }
            for n in range(5)
        ],
    )
    return meeting


@pytest.mark.parametrize("sentences", [1, 10, 15, 20, 25, 30, 40, 50, 60])
def test_kurul_tutanaginda_imzalar_tek_basina_sayfaya_dusmez(sentences: int) -> None:
    meeting = _minutes("Kurul teklifi inceleyip değerlendirmiş ve uygun bulmuştur. " * sentences)
    last = _pages(documents.render_council_meeting_minutes(meeting))[-1]
    assert "Üye Kişi4" in last
    assert "İşbu karar" in last  # imza ızgarası karar cümlesinden kopmaz


def test_sigan_tutanakta_olagan_duzen_aynen_basilir() -> None:
    context = documents._council_minutes_context(_minutes("Uygun bulundu."))
    seen: list[dict[str, Any]] = []
    template = documents.COUNCIL_MEETING_MINUTES_TEMPLATE

    def spy(_template: str, ctx: dict[str, Any]) -> tuple[bytes, int]:
        seen.append(ctx)
        return b"", 1

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(documents, "render_pdf_paged", spy)
        documents.render_signed_paged(template, context)
    assert seen == [context]
