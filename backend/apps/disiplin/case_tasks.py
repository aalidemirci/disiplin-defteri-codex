"""Dosya ekranındaki "Sıradaki" kartının SOMUT işleri (denetim 23.12.2026, ikinci paket).

Kart aşamaya göre genel bir açıklama basıyordu ("kurul kararı müdür onayına sunuldu…");
çok öğrencili dosyada hangi öğrencinin hangi işinin beklediği ancak karar kartları tek tek
okununca anlaşılıyordu. Bu modül dosyanın kayıtlarından öğrenci başına işi türetir.

Yeni kural KOYMAZ: ölçütler panel (`deadlines`) ve kapanış uygunluğu
(`selectors.close_eligibility_details`) ile aynıdır; yalnız gösterimdir, hiçbir şeyi engellemez.
Kurula sevksiz dosyada (dilekçe/rehberlik, yazılı uyarı, onur kurulu) tedbir dışında iş
üretilmez — o aşamaların tek işi kart başlığında zaten yazar.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from typing import Any

from apps.disiplin import selectors
from apps.disiplin.models import (
    AppealResult,
    DecisionApprovalStatus,
    DisciplineCase,
    DisciplineDecision,
    PenaltyType,
    PrecautionStatus,
)


@dataclass
class CaseTask:
    """Karttaki tek satır. `waiting`: kullanıcının yapacağı iş değil, beklenen gün ya da sonuç."""

    title: str
    due_date: date | None = None
    overdue: bool = False
    waiting: bool = False
    statute_ref: str = ""

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["due_date"] = self.due_date.isoformat() if self.due_date else None
        return data


def _decision_task(decision: DisciplineDecision, who: str, today: date) -> CaseTask | None:
    """Kararın sıradaki TEK işi — onay → tebliğ → itiraz → kesinleşme → e-Okul sırasıyla."""
    status = decision.approval_status
    if status == DecisionApprovalStatus.RETURNED_TO_COMMITTEE:
        return CaseTask(
            f"{who}: karar kurula iade edildi, kurul yeniden görüşecek", statute_ref="md. 197"
        )
    if status == DecisionApprovalStatus.REFERRED_TO_DISTRICT:
        return CaseTask(
            f"{who}: karar ilçe kurulunda, sonucu bekleniyor", waiting=True, statute_ref="md. 197"
        )
    if status == DecisionApprovalStatus.REJECTED:
        return None  # itirazla bozuldu — yapılacak iş yok
    if status != DecisionApprovalStatus.APPROVED:
        return CaseTask(
            f"{who}: karar onay bekliyor ({decision.get_approval_authority_display()})",
            statute_ref="md. 163/2",
        )

    appeals = list(decision.appeals.all())
    pending = next((a for a in appeals if a.result == AppealResult.PENDING), None)
    if pending is not None:
        if pending.forwarded_on is not None:
            return CaseTask(
                f"{who}: itiraz incelemede, sonucu bekleniyor",
                waiting=True,
                statute_ref="md. 169/4",
            )
        due = pending.forward_deadline
        return CaseTask(
            f"{who}: itiraz üst kurula sevk edilecek",
            due_date=due,
            overdue=due is not None and due < today,
            statute_ref="md. 169/3",
        )
    if decision.notified_at is None:
        return CaseTask(f"{who}: karar tebliğ edilecek", statute_ref="md. 169/5")
    if decision.penalty_type == PenaltyType.NO_PENALTY:
        return None
    final, _reason = selectors.decision_is_final(decision, today=today)
    if not final:
        return CaseTask(
            f"{who}: itiraz süresi işliyor",
            due_date=decision.appeal_deadline,
            waiting=True,
            statute_ref="md. 169/3",
        )
    if decision.e_school_processed_on is None:
        return CaseTask(f"{who}: kesinleşen ceza e-Okul'a işlenecek", statute_ref="md. 171")
    return None


def case_next_tasks(case: DisciplineCase, today: date) -> list[CaseTask]:
    """Açık dosyanın öğrenci başına bekleyen işleri; yapılacaklar önce, beklenenler sonra."""
    if case.closed_at is not None:
        return []
    tasks: list[CaseTask] = []

    decisions = {
        d.student_id: d
        for d in case.decisions.select_related("student").prefetch_related("appeals")
    }
    if decisions or selectors.committee_referred_on(case) is not None:
        deadline = selectors.committee_decision_deadline(case)
        overdue = deadline is not None and deadline < today
        accused = [link.student for link in case.case_students.select_related("student")]
        if any(s.pk not in decisions for s in accused) and not case.meetings.exists():
            tasks.append(
                CaseTask(
                    "Kurul toplantısı yapılacak ve kaydedilecek",
                    due_date=deadline,
                    overdue=overdue,
                    statute_ref="md. 192/3",
                )
            )
        for student in accused:
            who = student.full_name or f"#{student.pk}"
            decision = decisions.get(student.pk)
            if decision is None:
                tasks.append(
                    CaseTask(
                        f"{who}: kurul kararı girilecek",
                        due_date=deadline,
                        overdue=overdue,
                        statute_ref="md. 192/3",
                    )
                )
                continue
            task = _decision_task(decision, who, today)
            if task is not None:
                tasks.append(task)
        if not any(not t.waiting for t in tasks):
            eligible, eligible_on, _reason = selectors.close_eligibility_details(case, today=today)
            if eligible:
                tasks.append(CaseTask("Bütün işlemler tamam; dosya kapatılabilir"))
            elif eligible_on is not None:
                tasks.append(
                    CaseTask("Dosyanın kapatılabileceği gün", due_date=eligible_on, waiting=True)
                )

    for precaution in selectors.precautions_for_case(case).filter(status=PrecautionStatus.ACTIVE):
        who = precaution.student.full_name or f"#{precaution.student_id}"
        ended = precaution.end_date < today
        tasks.append(
            CaseTask(
                f"{who}: tedbir süresi doldu, sonlandırın" if ended else f"{who}: tedbir sürüyor",
                due_date=precaution.end_date,
                overdue=ended,
                waiting=not ended,
                statute_ref="md. 175",
            )
        )

    tasks.sort(key=lambda t: t.waiting)  # kararlı sıralama: öğrenci sırası korunur
    return tasks
