"""22.12.2026 denetimi: kararı eksik dosya kapanamaz; ileri tarihli işlem kaydedilmez."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.disiplin import deadlines, selectors, services
from apps.disiplin.models import (
    CaseStage,
    DisciplineCase,
    DisciplineCommittee,
    DisciplineDecision,
    PenaltyType,
    PrincipalDecision,
)
from apps.disiplin.tests.factories import (
    PersonnelFactory,
    SchoolYearFactory,
    StudentFactory,
    approve,
    decide,
)

pytestmark = pytest.mark.django_db

PETITION = date(2026, 5, 18)
REFERRED = date(2026, 5, 19)
DECIDED = date(2026, 5, 22)


def _case(decision: str = PrincipalDecision.DISCIPLINE_COMMITTEE) -> tuple[DisciplineCase, int]:
    year = SchoolYearFactory()
    if not DisciplineCommittee.objects.filter(school_year=year).exists():
        services.create_committee(school_year_id=year.pk, chair_id=PersonnelFactory().pk)
    sid = StudentFactory().pk
    case = services.create_case(
        petition_date=PETITION,
        petitioner_name="İdare",
        petitioner_role="IDARE",
        summary="x",
        student_ids=[sid],
    )
    services.add_event(
        case,
        CaseStage.DECIDED,
        REFERRED,
        override=True,
        override_reason="Rehberlik atlandı.",
        principal_decisions=[decision],
    )
    case.refresh_from_db()
    return case, sid


def _decision(case: DisciplineCase, sid: int) -> DisciplineDecision:
    return decide(case, student_id=sid, penalty_type=PenaltyType.REPRIMAND, decision_date=DECIDED)


def _panel(case: DisciplineCase) -> list[str]:
    return [
        i.title
        for i in deadlines.collect_deadline_items(timezone.localdate())
        if i.case_no == case.case_no
    ]


# --- 1. Kararı eksik dosya (md. 191/1) -------------------------------------------------
def test_karari_silinen_dosya_kapanamaz_ve_sure_uyarisi_geri_gelir() -> None:
    case, sid = _case()
    decision = _decision(case, sid)
    services.delete_decision(decision)
    case.refresh_from_db()
    assert case.current_stage == CaseStage.COMMITTEE_DONE  # aşama geri alınmaz

    eligible, _on, reason = selectors.close_eligibility_details(case)
    assert not eligible
    assert "her öğrenci için karar" in reason
    assert decision.student.full_name in reason
    with pytest.raises(ValueError, match="her öğrenci için karar"):
        services.close_case(case)
    assert any("Kurul karar süresi" in t for t in _panel(case))


def test_karardan_sonra_eklenen_ogrencinin_karari_beklenir() -> None:
    case, sid = _case()
    decision = approve(_decision(case, sid))
    services.notify_decision(decision, notified_on=date(2026, 5, 25))
    services.confirm_e_school_entry(decision, processed_on=date(2026, 6, 15))
    assert selectors.close_eligible(case)[0]

    services.add_participant(
        case, role="ACCUSED", person_type="STUDENT", person_id=StudentFactory().pk
    )
    assert not selectors.close_eligible(case)[0]
    titles = _panel(case)
    assert any("Kurul karar süresi" in t for t in titles)
    assert not any("kapatılabilir" in t for t in titles)


def test_eksik_kararli_dosya_gerekceyle_kapanabilir() -> None:
    case, _sid = _case()
    services.close_case(case, override=True, override_reason="Öğrenci nakil gitti.")
    assert case.current_stage == CaseStage.CLOSED


def test_kurula_sevksiz_kararsiz_dosya_kapanabilir() -> None:
    case, _sid = _case(PrincipalDecision.HONOR_COMMITTEE)
    assert selectors.close_eligibility_details(case) == (True, None, "")


# --- 2. İleri tarih ---------------------------------------------------------------------
def test_karar_islemlerinde_ileri_tarih_reddedilir() -> None:
    future = timezone.localdate() + timedelta(days=1)
    case, sid = _case()
    decision = _decision(case, sid)

    def rejects(call: Callable[[], object], label: str) -> None:
        with pytest.raises(ValueError, match=f"{label}.*bugünden ileri olamaz"):
            call()

    rejects(
        lambda: services.record_principal_review(
            decision, action="RETURN", reason="x", decided_on=future
        ),
        "İade / sevk tarihi",
    )
    rejects(
        lambda: services.set_decision_approval(
            decision, approval_status="APPROVED", approved_on=future
        ),
        "Onay tarihi",
    )
    approve(decision)
    rejects(lambda: services.notify_decision(decision, notified_on=future), "Tebliğ tarihi")
    services.notify_decision(decision, notified_on=date(2026, 5, 25))
    rejects(
        lambda: services.file_appeal(decision, filed_on=future, filed_by_role="PARENT"),
        "İtiraz tarihi",
    )
    appeal = services.file_appeal(decision, filed_on=date(2026, 5, 26), filed_by_role="PARENT")
    rejects(lambda: services.forward_appeal(appeal, forwarded_on=future), "Sevk tarihi")
    rejects(
        lambda: services.resolve_appeal(appeal, result="UPHELD", resulted_on=future),
        "İtiraz sonuç tarihi",
    )
    # Bugün kabul edilir (sınır).
    services.resolve_appeal(appeal, result="UPHELD", resulted_on=timezone.localdate())


def test_tedbir_baslangici_ileri_ya_da_dilekceden_once_olamaz() -> None:
    today = timezone.localdate()
    case, sid = _case()
    for start, message in (
        (today + timedelta(days=1), "bugünden ileri olamaz"),
        (PETITION - timedelta(days=1), "dilekçe tarihinden"),
    ):
        with pytest.raises(ValueError, match=message):
            services.create_precaution(case, student_id=sid, start_date=start, requested_days=5)
    precaution = services.create_precaution(
        case, student_id=sid, start_date=PETITION, requested_days=5
    )
    with pytest.raises(ValueError, match="Sonlanma tarihi"):
        services.lift_precaution(precaution, lifted_on=today + timedelta(days=1))


@pytest.mark.parametrize(
    ("days", "decided_on", "approved_on", "message"),
    [
        (400, date(2026, 5, 25), None, "30 iş gününden uzun"),
        (5, PETITION, None, "kurula sevk tarihinden"),
        (5, date(2026, 5, 25), date(2026, 5, 24), "ara karar tarihinden önce"),
    ],
)
def test_sure_uzatmasi_yazim_hatasi_reddedilir(
    days: int, decided_on: date, approved_on: date | None, message: str
) -> None:
    case, _sid = _case()
    with pytest.raises(ValueError, match=message):
        services.create_extension(
            case,
            requested_days=days,
            reason="x",
            decided_on=decided_on,
            approved_by_principal=approved_on is not None,
            approved_on=approved_on,
        )
