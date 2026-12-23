"""Öğrenci kartı — öğrencinin disiplin ve ödül geçmişi tek yanıtta (denetim 23.12.2026).

Yalnız OKUR. Sayımlar ve yürürlük ölçütü mevcut seçicilerdendir (`penalties_in_force`,
`student_discipline_history`, `behavior_point_for_student`) — kart ile triaj, puan ve EK-1
aynı kümeyi görür. T.C. kimlik numarası ve veli bilgisi yanıta GİRMEZ (kart geçmişi gösterir,
sicil düzenleme formu ayrıdır). İmha edilen (md. 157/7) kayıt burada da görünmez.
"""

from __future__ import annotations

from typing import Any

from apps.disiplin import selectors
from apps.disiplin.models import DisciplineCase, DisciplineDecision, DisciplineParticipant
from apps.disiplin.selectors.purge import warning_decision_date
from apps.okul import selectors as okul_selectors
from apps.okul.models import Student


def _case_rows(student_id: int) -> list[dict[str, Any]]:
    accused = {c.pk: c for c in selectors.cases_for_student(student_id)}
    roles: dict[int, tuple[DisciplineCase, str]] = {
        pk: (case, "Hakkında işlem yapılan") for pk, case in accused.items()
    }
    # Zarar gören / tanık olduğu dosyalar da görünür; geçmişine sayılmaz.
    others = DisciplineParticipant.objects.filter(
        student_id=student_id, case__deleted_at__isnull=True
    ).select_related("case")
    for participant in others:
        roles.setdefault(participant.case_id, (participant.case, participant.get_role_display()))
    rows = [
        {
            "id": case.pk,
            "case_no": case.case_no,
            "petition_date": case.petition_date.isoformat(),
            "stage_display": case.get_current_stage_display(),
            "closed_at": case.closed_at.isoformat() if case.closed_at else None,
            "role_display": role,
            "is_accused": case.pk in accused,
        }
        for case, role in roles.values()
    ]
    rows.sort(key=lambda r: (r["petition_date"], r["case_no"]), reverse=True)
    return rows


def _decision_rows(student_id: int) -> list[dict[str, Any]]:
    qs = DisciplineDecision.objects.filter(student_id=student_id, case__deleted_at__isnull=True)
    in_force = set(selectors.penalties_in_force(qs).values_list("pk", flat=True))
    return [
        {
            "id": d.pk,
            "case_id": d.case_id,
            "case_no": d.case.case_no,
            "decision_date": d.decision_date.isoformat(),
            "penalty_type_display": d.get_penalty_type_display(),
            "suspension_days": d.suspension_days,
            "approval_status_display": d.get_approval_status_display(),
            "in_force": d.pk in in_force,
            "removed_on": d.penalty_removed_on.isoformat() if d.penalty_removed_on else None,
            "behavior_point_deduction": d.behavior_point_deduction,
        }
        for d in qs.select_related("case").order_by("-decision_date", "-pk")
    ]


def _warning_rows(student_id: int) -> list[dict[str, Any]]:
    """Müdür uyarıları: uyarı kaydı olanlar + kayıtsız Dal A dosyaları (md. 157/7-e ile aynı küme)."""
    rows: list[dict[str, Any]] = []
    recorded: set[int] = set()
    for warning in selectors.warnings_for_student(student_id):
        recorded.add(warning.case_id)
        rows.append(
            {
                "case_id": warning.case_id,
                "case_no": warning.case.case_no,
                "warning_date": warning.warning_date.isoformat(),
            }
        )
    missing = selectors.warned_case_ids(student_id) - recorded
    for case in DisciplineCase.objects.filter(pk__in=missing):
        rows.append(
            {
                "case_id": case.pk,
                "case_no": case.case_no,
                "warning_date": warning_decision_date(case).isoformat(),
            }
        )
    rows.sort(key=lambda r: str(r["warning_date"]), reverse=True)
    return rows


def build_student_card(student: Student) -> dict[str, Any]:
    """Öğrenci kartının tamamı (JSON'a hazır)."""
    year = okul_selectors.active_school_year()
    history = selectors.student_discipline_history(student.pk)
    point = selectors.behavior_point_for_student(student.pk)
    return {
        "student": {
            "id": student.pk,
            "full_name": student.full_name,
            "student_number": student.student_number,
            "class_label": student.class_label,
            "status_display": student.get_status_display(),
        },
        "school_year_name": year.name if year else "",
        "behavior_point": point,
        "honor_eligible": selectors.is_eligible_for_honor(student.pk),
        "warning_count": history.warning_count,
        "penalty_count": history.penalty_count,
        "cases": _case_rows(student.pk),
        "decisions": _decision_rows(student.pk),
        "warnings": _warning_rows(student.pk),
        "precautions": [
            {
                "id": p.pk,
                "case_id": p.case_id,
                "case_no": p.case.case_no,
                "start_date": p.start_date.isoformat(),
                "end_date": p.end_date.isoformat(),
                "lifted_on": p.lifted_on.isoformat() if p.lifted_on else None,
                "status_display": p.get_status_display(),
            }
            for p in selectors.precautions_for_student(student.pk).select_related("case")
        ],
        "honors": [
            {
                "id": h.pk,
                "school_year_name": h.school_year.name,
                "term_display": h.school_term.name if h.school_term else "",
                "status_display": h.get_status_display(),
            }
            for h in selectors.honor_certificates(student_id=student.pk)
        ],
    }
