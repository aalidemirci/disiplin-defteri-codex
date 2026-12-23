"""Öğrenci kartı ucu — `student_card.build_student_card`."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from rest_framework.test import APIClient

from apps.disiplin import services
from apps.disiplin.models import (
    CaseStage,
    DisciplineCase,
    HonorCertificate,
    PrincipalDecision,
)
from apps.disiplin.tests.factories import SchoolYearFactory, StudentFactory, approve, decide

pytestmark = pytest.mark.django_db


def _dosya(student_id: int, karar: PrincipalDecision) -> DisciplineCase:
    case = services.create_case(
        petition_date=date(2026, 5, 18),
        petitioner_name="A",
        petitioner_role="IDARE",
        summary="x",
        student_ids=[student_id],
    )
    services.add_event(
        case,
        CaseStage.DECIDED,
        date(2026, 5, 19),
        override=True,
        override_reason="atla",
        principal_decisions=[karar],
    )
    return case


def _kart(student_id: int) -> dict[str, Any]:
    response = APIClient().get(f"/api/v1/discipline/students/{student_id}/card/")
    assert response.status_code == 200
    govde: dict[str, Any] = response.json()
    return govde


def test_gecmissiz_ogrenci() -> None:
    SchoolYearFactory()
    kart = _kart(StudentFactory().pk)
    assert kart["behavior_point"] == 100
    assert kart["honor_eligible"] is True
    assert kart["warning_count"] == kart["penalty_count"] == 0
    assert kart["cases"] == kart["decisions"] == kart["warnings"] == kart["honors"] == []


def test_onayli_ceza_yururlukte_sayilir_onaysiz_sayilmaz() -> None:
    SchoolYearFactory()
    s = StudentFactory()
    case = _dosya(s.pk, PrincipalDecision.DISCIPLINE_COMMITTEE)
    karar = decide(case, student_id=s.pk, penalty_type="REPRIMAND", decision_date=date(2026, 5, 22))
    kart = _kart(s.pk)
    assert kart["decisions"][0]["in_force"] is False
    assert kart["behavior_point"] == 100

    approve(karar)
    kart = _kart(s.pk)
    assert kart["decisions"][0]["in_force"] is True
    assert kart["decisions"][0]["case_no"] == case.case_no
    assert kart["behavior_point"] == 90
    assert kart["penalty_count"] == 1
    assert kart["honor_eligible"] is False


def test_kayitsiz_yazili_uyari_da_listelenir() -> None:
    """Sayım ile liste aynı küme: Dal A dosyası uyarı kaydı açılmadan da uyarıdır (157/7-e)."""
    SchoolYearFactory()
    s = StudentFactory()
    case = _dosya(s.pk, PrincipalDecision.WRITTEN_WARNING)
    kart = _kart(s.pk)
    assert kart["warning_count"] == len(kart["warnings"]) == 1
    assert kart["warnings"][0] == {
        "case_id": case.pk,
        "case_no": case.case_no,
        "warning_date": "2026-05-19",
    }


def test_tanik_oldugu_dosya_rolüyle_gorunur_gecmise_sayilmaz() -> None:
    SchoolYearFactory()
    s, tanik = StudentFactory(), StudentFactory()
    case = _dosya(s.pk, PrincipalDecision.DISCIPLINE_COMMITTEE)
    services.add_participant(case, role="WITNESS", person_type="STUDENT", person_id=tanik.pk)
    kart = _kart(tanik.pk)
    (satir,) = kart["cases"]
    assert satir["is_accused"] is False and satir["role_display"] == "Tanık"
    assert kart["warning_count"] == 0


def test_onur_belgesi_gorunur() -> None:
    year = SchoolYearFactory()
    s = StudentFactory()
    HonorCertificate.objects.create(student=s, school_year=year)
    (belge,) = _kart(s.pk)["honors"]
    assert belge["school_year_name"] == year.name
    assert belge["status_display"] == "Teklif edildi"


def test_kimlik_ve_veli_bilgisi_yanitta_yok() -> None:
    SchoolYearFactory()
    s = StudentFactory(tckn="10000000146", guardian_name="Örnek Veli")
    govde = str(_kart(s.pk))
    assert "10000000146" not in govde
    assert "Örnek Veli" not in govde


def test_olmayan_ogrenci_404() -> None:
    assert APIClient().get("/api/v1/discipline/students/9999/card/").status_code == 404
