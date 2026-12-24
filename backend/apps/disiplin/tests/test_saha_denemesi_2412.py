"""24.12.2026 saha denemesi — kurulu programda bulunan evrak kusurları."""

from __future__ import annotations

import re
from datetime import date

import pytest

from apps.disiplin import documents as doc_engine
from apps.disiplin.models import DocumentType, PenaltyType
from apps.disiplin.tests.factories import StudentFactory, approve, decide
from apps.disiplin.tests.test_saha_evrak_sablon import _appealed, _case, _pdf, _pdf_text

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("recipient", ["student", "parent"])
def test_onaysiz_kararda_ceza_tebligi_uretilmez(recipient: str) -> None:
    student = StudentFactory()
    case = _case(student)
    decision = decide(
        case,
        student_id=student.pk,
        penalty_type=PenaltyType.REPRIMAND,
        decision_date=date(2026, 5, 22),
    )
    with pytest.raises(ValueError, match="henüz onaylanmamış"):
        _pdf(case, DocumentType.PENALTY_NOTICE, student_id=student.pk, recipient=recipient)
    approve(decision)
    assert _pdf(case, DocumentType.PENALTY_NOTICE, student_id=student.pk, recipient=recipient)


def test_form18_tam_cumle_gerekce_ayri_paragrafa_basilir() -> None:
    detail = "Savunması alınmış, eylemi sabit görülmüştür."
    case, student, _decision = _appealed(penalty_detail=detail)
    text = _pdf_text(_pdf(case, DocumentType.APPEAL_LETTER, student_id=student.pk))
    assert "görülmüştür. nedeniyle" not in text
    assert "hakkında, aşağıda gerekçesi yazılı davranışı nedeniyle İlgi (a) karar ile" in text
    assert re.search(rf"Gerekçe:\s*{re.escape(detail)}", text)


def test_onaya_sevk_yazisinda_tam_cumle_gerekce_ayri_paragrafa_basilir() -> None:
    student = StudentFactory()
    case = _case(student)
    decide(
        case,
        student_id=student.pk,
        penalty_type=PenaltyType.SCHOOL_CHANGE,
        decision_date=date(2026, 5, 22),
        penalty_detail="Eylemi sabit görülmüştür.",
    )
    text = _pdf_text(_pdf(case, DocumentType.APPROVAL_REQUEST_LETTER, student_id=student.pk))
    assert "aşağıda gerekçesi yazılı davranışı nedeniyle Okul Öğrenci Ödül" in text
    assert re.search(r"Gerekçe:\s*Eylemi sabit görülmüştür\.", text)


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        ("Derste kopya çekmek", False),
        ("md. 164/1-c kapsamında kopya çekmek", False),
        ("", False),
        ("Kopya çekti. Savunması alındı", True),
        ("Eylemi sabit görülmüştür.", True),
        ("Kopya çekmek\nSınavı bozmak", True),
    ],
)
def test_gerekce_cumle_mi(detail: str, expected: bool) -> None:
    assert doc_engine._is_sentence(detail) is expected


@pytest.mark.parametrize(
    ("document_type", "recipient", "variant", "expected"),
    [
        ("PENALTY_NOTICE", "parent", "", "disiplin-cezasi-tebligi-veli-form-15"),
        ("DEADLINE_EXTENSION", "student", "petition", "sure-uzatma-istegi-dilekcesi-form-13"),
    ],
)
def test_indirme_adi_turkce_belge_adini_tasir(
    document_type: str, recipient: str, variant: str, expected: str
) -> None:
    name = doc_engine._stored_filename("2026-2027-0001", document_type, recipient, variant)
    assert name == f"2026-2027-0001-{expected}.pdf"


def test_indirme_adlari_turler_arasinda_cakismaz() -> None:
    names = {doc_engine._stored_filename("X", t, "student", "") for t in doc_engine.DOC_TEMPLATES}
    assert len(names) == len(doc_engine.DOC_TEMPLATES)
    assert all(n.isascii() for n in names)
