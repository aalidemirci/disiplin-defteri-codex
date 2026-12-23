"""Dosya ekranı "Sıradaki" kartının somut işleri — `case_tasks.case_next_tasks`."""

from __future__ import annotations

from datetime import date

import pytest
from rest_framework.test import APIClient

from apps.disiplin import services
from apps.disiplin.case_tasks import case_next_tasks
from apps.disiplin.models import CaseStage, DisciplineCase, PrincipalDecision
from apps.disiplin.tests.factories import (
    SchoolYearFactory,
    StudentFactory,
    approve,
    decide,
    ensure_meeting,
)

pytestmark = pytest.mark.django_db

SEVK = date(2026, 5, 19)
KARAR = date(2026, 5, 22)


def _dosya(
    adlar: list[str], karar: PrincipalDecision = PrincipalDecision.DISCIPLINE_COMMITTEE
) -> tuple[DisciplineCase, list[int]]:
    SchoolYearFactory()
    ogrenciler = [StudentFactory(first_name=ad, last_name="ÖRNEK").pk for ad in adlar]
    case = services.create_case(
        petition_date=date(2026, 5, 18),
        petitioner_name="A",
        petitioner_role="IDARE",
        summary="x",
        student_ids=ogrenciler,
    )
    services.add_event(
        case,
        CaseStage.DECIDED,
        SEVK,
        override=True,
        override_reason="atla",
        principal_decisions=[karar],
    )
    return case, ogrenciler


def _basliklar(case: DisciplineCase, today: date) -> list[str]:
    return [t.title for t in case_next_tasks(case, today)]


def test_kararsiz_dosyada_toplanti_ve_ogrenci_basina_karar_istenir() -> None:
    case, _ = _dosya(["ALİ", "VELİ"])
    tasks = case_next_tasks(case, date(2026, 5, 20))
    assert [t.title for t in tasks] == [
        "Kurul toplantısı yapılacak ve kaydedilecek",
        "ALİ ÖRNEK: kurul kararı girilecek",
        "VELİ ÖRNEK: kurul kararı girilecek",
    ]
    assert {t.due_date for t in tasks} == {date(2026, 6, 2)}  # sevk + 10 iş günü
    assert not any(t.overdue for t in tasks)
    assert all(t.overdue for t in case_next_tasks(case, date(2026, 6, 3)))

    ensure_meeting(case, KARAR)
    assert _basliklar(case, KARAR)[0] == "ALİ ÖRNEK: kurul kararı girilecek"


def test_cok_ogrencili_dosyada_her_ogrencinin_kendi_isi_yazar() -> None:
    case, (ali, veli) = _dosya(["ALİ", "VELİ"])
    d_ali = decide(case, student_id=ali, penalty_type="REPRIMAND", decision_date=KARAR)
    decide(case, student_id=veli, penalty_type="REPRIMAND", decision_date=KARAR)
    approve(d_ali)
    assert _basliklar(case, KARAR) == [
        "ALİ ÖRNEK: karar tebliğ edilecek",
        "VELİ ÖRNEK: karar onay bekliyor (Okul müdürü)",
    ]


def test_teblig_sonrasi_bekleme_sonra_e_okul_sonra_kapanis() -> None:
    case, (ali,) = _dosya(["ALİ"])
    karar = approve(decide(case, student_id=ali, penalty_type="REPRIMAND", decision_date=KARAR))
    services.notify_decision(karar, notified_on=KARAR, notification_method="elden")
    karar.refresh_from_db()
    assert karar.appeal_deadline is not None

    bekleyen = case_next_tasks(case, KARAR)
    assert [t.waiting for t in bekleyen] == [True, True]
    assert bekleyen[0].title == "ALİ ÖRNEK: itiraz süresi işliyor"
    assert bekleyen[0].due_date == karar.appeal_deadline
    assert bekleyen[1].title == "Dosyanın kapatılabileceği gün"

    sonra = date(2026, 6, 24)
    assert _basliklar(case, sonra) == ["ALİ ÖRNEK: kesinleşen ceza e-Okul'a işlenecek"]
    karar.e_school_processed_on = sonra
    karar.save(update_fields=["e_school_processed_on"])
    assert _basliklar(case, sonra) == ["Bütün işlemler tamam; dosya kapatılabilir"]


def test_itiraz_once_sevk_sonra_sonuc_bekler() -> None:
    case, (ali,) = _dosya(["ALİ"])
    karar = approve(decide(case, student_id=ali, penalty_type="REPRIMAND", decision_date=KARAR))
    services.notify_decision(karar, notified_on=KARAR, notification_method="elden")
    itiraz = services.file_appeal(
        karar, filed_on=date(2026, 5, 25), filed_by_role="PARENT", filed_by_name="Veli"
    )
    (sevk,) = case_next_tasks(case, date(2026, 5, 25))
    assert sevk.title == "ALİ ÖRNEK: itiraz üst kurula sevk edilecek"
    assert sevk.due_date == itiraz.forward_deadline
    services.forward_appeal(itiraz, forwarded_on=date(2026, 5, 26))
    (sonuc,) = case_next_tasks(case, date(2026, 5, 26))
    assert sonuc.waiting and "sonucu bekleniyor" in sonuc.title


@pytest.mark.parametrize(
    "karar", [PrincipalDecision.HONOR_COMMITTEE, PrincipalDecision.WRITTEN_WARNING]
)
def test_kurula_sevksiz_dosyada_kurul_isi_uretilmez(karar: PrincipalDecision) -> None:
    case, _ = _dosya(["ALİ"], karar)
    case.refresh_from_db()
    assert case_next_tasks(case, date(2026, 6, 20)) == []


def test_tedbir_bitince_sonlandirma_istenir() -> None:
    case, (ali,) = _dosya(["ALİ"])
    services.create_precaution(
        case, student_id=ali, start_date=date(2026, 5, 20), requested_days=2, reason="x"
    )
    suren = [t for t in case_next_tasks(case, date(2026, 5, 20)) if t.statute_ref == "md. 175"]
    assert suren[0].waiting and not suren[0].overdue
    biten = [t for t in case_next_tasks(case, date(2026, 6, 1)) if t.statute_ref == "md. 175"]
    assert biten[0].overdue and "sonlandırın" in biten[0].title


def test_detay_ucu_isleri_doner() -> None:
    case, _ = _dosya(["ALİ"])
    govde = APIClient().get(f"/api/v1/discipline/cases/{case.pk}/").json()
    assert govde["next_tasks"][0]["title"] == "Kurul toplantısı yapılacak ve kaydedilecek"
    assert govde["next_tasks"][0]["due_date"] == "2026-06-02"
