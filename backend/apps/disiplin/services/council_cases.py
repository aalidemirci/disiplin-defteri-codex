"""Kurul oturumunda disiplin dosyaları — kurul işleyişi Aşama 2 (kullanıcı kararı, 23.12.2026).

Ödül ve Disiplin Kurulu bir oturumda birden çok dosyayı görüşebilir (md. 189/h, 191/1).
Toplantı BİR KEZ kaydedilir: oturum `CouncilMeeting` (karar defteri, T001…), oturumda
görüşülen her dosya o oturuma bağlı bir `DisciplineMeeting` satırıdır. Karar, yeter sayı,
vekâlet ve EK-1 heyeti eskisi gibi dosya toplantısı kaydına dayanır (S7, S8, K1-K11);
burada yalnız o kaydın NASIL doğduğu değişir.

KATILIM TÜRETİLİR, elle ikinci kez girilmez: oturuma katılan kurul üyeleri EKSİ o dosyada
şikâyetçi / zarar gören / hakkında işlem yapılanlar (md. 191/2) ARTI o dosya için çağrılan
yedek üyeler (md. 188/1, 191/2). Oturumun katılımcı listesi düzeltilince bağlı dosyalara
yalnız FARK uygulanır (`sync_session`); üyeler satır numarasıyla değil kişi kimliğiyle eşleşir. Başkan oturuma katılmış ama bir dosyada
şikâyetçi / zarar gören ise yalnız O dosyaya vekâletle bakılır.

ESKİ KAYITLAR dönüştürülmez: oturuma bağlı olmayan dosya toplantıları ve dosya görüşme
tutanakları (CASE_REVIEW) olduğu gibi geçerlidir.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from django.db import transaction

from apps.disiplin.models import (
    CouncilAttendeeRole,
    CouncilDecisionBasis,
    CouncilMeeting,
    CouncilMinutesType,
    CouncilType,
    DisciplineCase,
    DisciplineCommittee,
    DisciplineCommitteeMember,
    DisciplineDecision,
    DisciplineMeeting,
)
from apps.disiplin.services import committee as committee_service
from apps.disiplin.services import council as council_service
from apps.okul.models import SchoolYear


# ---------------------------------------------------------------------------
# Türetme
# ---------------------------------------------------------------------------
def _session_committee(session: CouncilMeeting) -> DisciplineCommittee:
    """Dosya görüşebilen oturumun kurulu — oturum dosya görüşemiyorsa ValueError."""
    if (
        session.council_type != CouncilType.DISCIPLINE
        or session.minutes_type != CouncilMinutesType.GENERAL
    ):
        raise ValueError(
            "Disiplin dosyası yalnız Ödül ve Disiplin Kurulu toplantısının gündemine alınır "
            "(md. 189/h); eski dosya görüşme tutanağına ve Onur Kuruluna dosya eklenemez."
        )
    committee = council_service.meeting_committee(session)
    if committee is None:
        raise ValueError(
            "Bu ders yılı için Ödül ve Disiplin Kurulu tanımlı değil; önce kurulu (başkan ve "
            "üyeler) tanımlayın."
        )
    return committee


def session_members(session: CouncilMeeting) -> list[DisciplineCommitteeMember]:
    """Oturuma oy hakkıyla katılan KURUL ÜYELERİ (başkan bu kayıtta üye satırı değildir).

    Eşleştirme yeter sayı sayımıyla aynıdır (`council._roster_index`: kayıt bağı, yoksa ad).
    Toplantıdan sonra kuruldan çıkarılmış üye de bulunur; canlı satır önce gelir.
    """
    committee = council_service.meeting_committee(session)
    if committee is None:
        return []
    live = list(DisciplineCommitteeMember.objects.filter(committee=committee))
    removed = list(
        DisciplineCommitteeMember.all_objects.filter(
            committee=committee, deleted_at__isnull=False
        ).order_by("-deleted_at", "id")
    )
    pool = live + removed
    roster = [
        (m.member_user_id, m.member_student_id, council_service._name_key(m.member_name))
        for m in pool
    ]
    found: list[DisciplineCommitteeMember] = []
    for row in session.attendees.filter(attendee_role=CouncilAttendeeRole.VOTING_MEMBER):
        if row.is_chair and not session.chair_absent:
            continue  # kurul başkanı: dosya toplantısında "katıldı" varsayılır, satırı yoktur
        index = council_service._roster_index(
            roster,
            user_id=row.member_user_id,
            student_id=row.member_student_id,
            name=row.person_name,
        )
        if index is not None and pool[index] not in found:
            found.append(pool[index])
    return found


def _session_acting_member(
    session: CouncilMeeting, members: list[DisciplineCommitteeMember]
) -> DisciplineCommitteeMember | None:
    """Başkanın katılmadığı oturumda kurula başkanlık eden üye."""
    if not session.chair_absent:
        return None
    chair_row = session.attendees.filter(is_chair=True).first()
    if chair_row is None:
        return None
    index = council_service._roster_index(
        [
            (m.member_user_id, m.member_student_id, council_service._name_key(m.member_name))
            for m in members
        ],
        user_id=chair_row.member_user_id,
        student_id=chair_row.member_student_id,
        name=chair_row.person_name,
    )
    return members[index] if index is not None else None


def _is_conflicted(member: DisciplineCommitteeMember, users: set[int], students: set[int]) -> bool:
    return (member.member_user_id is not None and member.member_user_id in users) or (
        member.member_student_id is not None and member.member_student_id in students
    )


def _member_row(member: DisciplineCommitteeMember) -> dict[str, Any]:
    return {
        "member_id": member.pk,
        "member_name": member.member_name,
        "title": member.title or member.get_member_type_display(),
        "is_substitute": member.is_substitute,
    }


def _same_person(a: DisciplineCommitteeMember, b: DisciplineCommitteeMember) -> bool:
    """Aynı KİŞİ mi? Üyelik satırı değişmiş olabilir (yedekken asıl üye yapılan, yeniden eklenen)."""
    if a.pk == b.pk:
        return True
    ids_a = (a.member_user_id, a.member_student_id)
    ids_b = (b.member_user_id, b.member_student_id)
    if any(ids_a) or any(ids_b):
        return ids_a == ids_b
    name = council_service._name_key
    return name(a.member_name) == name(b.member_name)


def _find(
    person: DisciplineCommitteeMember | None, rows: list[DisciplineCommitteeMember]
) -> DisciplineCommitteeMember | None:
    if person is None:
        return None
    return next((row for row in rows if _same_person(person, row)), None)


def case_only_substitutes(
    attending: list[DisciplineCommitteeMember], members: list[DisciplineCommitteeMember]
) -> list[DisciplineCommitteeMember]:
    """Oturuma katılanlar arasında olmayıp yalnız bu dosya için çağrılmış yedek üyeler."""
    return [m for m in attending if m.is_substitute and _find(m, members) is None]


def absent_members(
    attending: list[DisciplineCommitteeMember], members: list[DisciplineCommitteeMember]
) -> list[DisciplineCommitteeMember]:
    """Oturuma katılıp bu dosyada kurula katılmayan üyeler (md. 191/2)."""
    return [m for m in members if _find(m, attending) is None]


def case_attendance_preview(session: CouncilMeeting, case: DisciplineCase) -> dict[str, Any]:
    """Dosya bu oturumda görüşülürse kimler katılmış sayılır — kayıttan ÖNCE gösterilir.

    Dosya zaten gündemdeyse türetilmez, KAYITLI katılım ve vekâlet gösterilir.
    """
    committee = _session_committee(session)
    members = session_members(session)
    users, students = committee_service.conflicted_ids(case)
    conflicted_chair = committee_service.chair_conflicted(case, committee)
    saved = DisciplineMeeting.objects.filter(council_meeting=session, case=case).first()
    called: list[DisciplineCommitteeMember] = []
    if saved is None:
        attending = [m for m in members if not _is_conflicted(m, users, students)]
        acting = _find(_session_acting_member(session, members), attending)
        chair_absent = session.chair_absent or conflicted_chair
        needed = chair_absent and acting is None
    else:
        present = committee_service.meeting_attendees(saved)
        called = case_only_substitutes(present, members)
        attending = [m for m in present if m not in called]
        acting = next((m for m in present if m.pk == saved.acting_chair_id), None)
        chair_absent = saved.chair_absent
        needed = chair_absent or conflicted_chair
    options = [
        row
        for m in committee_service.acting_chair_candidates(committee, case)
        if (row := _find(m, attending)) is not None
    ]
    if saved is not None and acting is not None and acting not in options:
        options.append(acting)  # kayıtlı başkanlık eden sonradan kuruldan çıkarılmış olabilir
    substitutes = [
        m
        for m in DisciplineCommitteeMember.objects.filter(committee=committee, is_substitute=True)
        if _find(m, members + called) is None and not _is_conflicted(m, users, students)
    ]
    return {
        "attending": [_member_row(m) for m in attending],
        "excluded": [_member_row(m) for m in absent_members(attending, members)],
        "chair_name": (saved.absent_chair_name if saved else "") or committee.chair.full_name,
        "chair_absent": chair_absent,
        "chair_conflicted": conflicted_chair,
        # Başkanlık eden oturumdan geliyorsa sorulmaz; gelmiyorsa seçilmelidir (md. 188).
        "acting_chair": acting.pk if acting is not None else None,
        "acting_chair_needed": needed,
        "acting_chair_options": [_member_row(m) for m in options],
        "substitutes": [_member_row(m) for m in called + substitutes],
    }


def _resolve_attendance(
    session: CouncilMeeting,
    case: DisciplineCase,
    *,
    extra_ids: list[int],
    acting_chair_member_id: int | None,
) -> tuple[list[int], bool, int | None]:
    """Gündeme YENİ alınan dosyanın katılanları, başkan katılmadı mı, başkanlık eden üye."""
    preview = case_attendance_preview(session, case)
    attending: list[int] = [row["member_id"] for row in preview["attending"]]
    attending += [member_id for member_id in extra_ids if member_id not in attending]
    if not preview["chair_absent"]:
        return attending, False, None
    acting: int | None = preview["acting_chair"]
    return attending, True, acting if acting is not None else acting_chair_member_id


def _assert_within_full(meeting: DisciplineMeeting) -> None:
    """Yedek, katılamayan üyenin YERİNE çağrılır (md. 188/1, 191/2): tam sayı aşılamaz."""
    quorum = committee_service.case_meeting_quorum(meeting)
    if quorum["present"] > quorum["full"]:
        raise ValueError(
            f"{meeting.case.case_no} sayılı dosyaya katılan sayısı ({quorum['present']}) kurulun "
            f"üye tam sayısını ({quorum['full']}) aşıyor. Yedek üye yalnız katılamayan üyenin "
            "yerine çağrılır (md. 188/1, 191/2)."
        )


def _checked_substitutes(session: CouncilMeeting, ids: list[int]) -> list[int]:
    """Yalnız bu dosya için çağrılan kişiler kurulun YEDEK üyesi olmalıdır (md. 186, 191/2)."""
    wanted = list(dict.fromkeys(ids))
    known = set(
        DisciplineCommitteeMember.all_objects.filter(
            committee=_session_committee(session), is_substitute=True, pk__in=wanted
        ).values_list("id", flat=True)
    )
    if set(wanted) - known:
        raise ValueError(
            "Yalnız bir dosya için çağrılan kişi kurulun yedek üyesi olmalıdır (md. 191/2). "
            "Toplantıya katılan asıl üyeyi kurul toplantısının katılımcılarına ekleyin."
        )
    return wanted


# ---------------------------------------------------------------------------
# Dosyayı gündeme alma / çıkarma / katılım düzeltme
# ---------------------------------------------------------------------------
@transaction.atomic
def add_case_to_session(
    session: CouncilMeeting,
    case: DisciplineCase,
    *,
    substitute_member_ids: list[int] | None = None,
    acting_chair_member_id: int | None = None,
    notes: str = "",
) -> DisciplineMeeting:
    """Dosyayı kurul oturumunun gündemine alır; katılım oturumdan türetilir.

    Dosyanın kurula sevkli ve açık olması, tarih, md. 191/2, vekâlet ve yeter sayı
    `record_meeting` ile AYNI denetimlerden geçer.
    """
    _session_committee(session)
    if DisciplineMeeting.objects.filter(council_meeting=session, case=case).exists():
        raise ValueError(
            f"{case.case_no} sayılı dosya bu toplantının ({session.meeting_no_display}) "
            "gündeminde zaten var."
        )
    attending, absent, acting = _resolve_attendance(
        session,
        case,
        extra_ids=_checked_substitutes(session, substitute_member_ids or []),
        acting_chair_member_id=acting_chair_member_id,
    )
    meeting: DisciplineMeeting = committee_service.record_meeting(
        case,
        meeting_date=session.meeting_date,
        attendee_member_ids=attending,
        notes=notes,
        chair_absent=absent,
        acting_chair_member_id=acting,
        council_meeting=session,
    )
    if meeting.decision_basis != session.decision_basis:
        meeting.decision_basis = session.decision_basis
        meeting.save(update_fields=["decision_basis", "updated_at"])
    _assert_within_full(meeting)
    return meeting


@transaction.atomic
def add_cases_to_session(session: CouncilMeeting, case_ids: list[int]) -> list[DisciplineMeeting]:
    """Toplantı açılırken seçilen dosyaları gündeme alır; hata dosya numarasıyla söylenir."""
    created: list[DisciplineMeeting] = []
    for case_id in dict.fromkeys(case_ids):
        case = DisciplineCase.objects.filter(pk=case_id).first()
        if case is None:
            raise ValueError("Disiplin dosyası bulunamadı.")
        try:
            created.append(add_case_to_session(session, case))
        except ValueError as exc:
            raise ValueError(
                f"{case.case_no} sayılı dosya gündeme alınamadı: {exc} Gerekirse bu dosyayı "
                "seçimden çıkarıp toplantıyı açın, sonra dosyayı toplantı ekranından ekleyin."
            ) from exc
    return created


def _linked_session(meeting: DisciplineMeeting) -> CouncilMeeting:
    session = meeting.council_meeting
    if session is None:
        raise ValueError(
            "Bu toplantı kaydı karar defterindeki bir kurul toplantısına bağlı değil; katılımı "
            "buradan düzeltilemez."
        )
    return session


def _assert_open(meeting: DisciplineMeeting) -> None:
    if meeting.case.closed_at is not None:
        raise ValueError(
            f"{meeting.case.case_no} sayılı dosya kapalı: toplantı kaydı değiştirilemez. "
            "Gerekiyorsa önce dosyayı yeniden açın (aşama geri alma)."
        )


@transaction.atomic
def update_case_attendance(
    meeting: DisciplineMeeting,
    *,
    substitute_member_ids: list[int] | None = None,
    acting_chair_member_id: int | None = None,
    decision_basis: str | None = None,
    dissent_note: str | None = None,
) -> DisciplineMeeting:
    """Oturumdaki dosyanın yedeklerini, başkanlık edenini, karar esasını, karşı görüşünü düzeltir.

    Karar bağlı olsa da düzeltilebilir (§7.6: o toplantı silinemez); yeter sayı bozulamaz.
    Kapalı dosyada reddedilir — kapanış dayanağı ve EK-1 heyeti kilitlidir.
    """
    session = _linked_session(meeting)
    _assert_open(meeting)
    if decision_basis is not None and decision_basis not in CouncilDecisionBasis.values:
        raise ValueError("Geçersiz karar esası.")
    attending = committee_service.meeting_attendees(meeting)
    if substitute_member_ids is not None:
        known = {m.pk for m in attending}
        dropped = [
            m
            for m in case_only_substitutes(attending, session_members(session))
            if m.pk not in substitute_member_ids
        ]
        added = DisciplineCommitteeMember.all_objects.filter(
            pk__in=_checked_substitutes(
                session, [i for i in substitute_member_ids if i not in known]
            )
        )
        attending = [m for m in attending if m not in dropped]
        attending += [m for m in added if _find(m, attending) is None]
    absent, acting = meeting.chair_absent, meeting.acting_chair_id
    if acting_chair_member_id is not None and acting_chair_member_id != acting:
        if not absent and not committee_service.chair_conflicted(
            meeting.case, _session_committee(session)
        ):
            raise ValueError(
                "Başkan bu dosyaya katılmış görünüyor; başkanlık eden üye seçilemez. Başkan "
                "toplantıya katılmadıysa kurul toplantısının katılımcılarında "
                "“Başkan toplantıya katılmadı” kutusunu işaretleyin."
            )
        absent, acting = True, acting_chair_member_id
    _write_attendance(meeting, session, attending=attending, absent=absent, acting_id=acting)
    if decision_basis is not None:
        meeting.decision_basis = decision_basis
    if dissent_note is not None:
        meeting.dissent_note = dissent_note.strip()
    meeting.save(update_fields=["decision_basis", "dissent_note", "updated_at"])
    return meeting


def _write_attendance(
    meeting: DisciplineMeeting,
    session: CouncilMeeting,
    *,
    attending: list[DisciplineCommitteeMember],
    absent: bool,
    acting_id: int | None,
) -> None:
    """Dosyanın katılımını denetleyip yazar; değişiklik yoksa HİÇBİR denetim yapmaz (§7.6)."""
    current = {m.pk for m in committee_service.meeting_attendees(meeting)}
    ids = [m.pk for m in attending]
    if (
        set(ids) == current
        and absent == meeting.chair_absent
        and acting_id == meeting.acting_chair_id
    ):
        return
    _assert_open(meeting)
    committee = _session_committee(session)
    label = f"{meeting.case.case_no} sayılı dosya"
    # Yalnız YENİ katılan denetlenir: karardan sonra tarafı değişen üye kaydı kilitlemez.
    committee_service._check_conflicts(meeting.case, [m for m in attending if m.pk not in current])
    if absent:
        candidates = committee_service.acting_chair_candidates(committee, meeting.case)
        acting = next((m for m in attending if m.pk == acting_id), None)
        if acting is None and acting_id is not None:
            raise ValueError(
                f"{label}: kurula başkanlık eden üye bu dosyaya katılanlar arasında olmalıdır. "
                "Önce toplantı ekranında bu dosyanın başkanlık edenini değiştirin."
            )
        # Kayıtlı başkanlık eden sonradan kuruldan çıkarılmış olabilir: aynı kaldıkça korunur.
        kept = acting_id is not None and acting_id == meeting.acting_chair_id
        if acting is None or (_find(acting, candidates) is None and not kept):
            message = committee_service.acting_chair_rule_message(has_candidate=bool(candidates))
            raise ValueError(f"{label}: {message}")
    full = meeting.quorum_full or committee_service.committee_quorum(committee, 0)["full"]
    present = len(ids) + (0 if absent else 1)
    required = full // 2 + 1
    if not ids or present < required:
        raise ValueError(
            f"{label} için yeter sayı bozulur: kurul {full} kişi, en az {required} kişi "
            f"katılmalı; bu durumda {present} (md. 191/1). O dosya için yedek üye ekleyin."
        )
    if absent != meeting.chair_absent:
        # K5: ad yalnız vekâlet durumu değişirken yazılır / silinir.
        meeting.absent_chair_name = committee.chair.full_name if absent else ""
    meeting.chair_absent = absent
    meeting.acting_chair_id = acting_id
    meeting.save(update_fields=["chair_absent", "acting_chair", "absent_chair_name", "updated_at"])
    # `attendees.set()` silinmiş üyeyi göremez (varsayılan yönetici süzer) ve ikinci kez eklemeye
    # kalkar; ara tablo doğrudan eşitlenir.
    through = DisciplineMeeting.attendees.through
    rows = through.objects.filter(disciplinemeeting_id=meeting.pk)
    rows.exclude(disciplinecommitteemember_id__in=ids).delete()
    through.objects.bulk_create(
        [
            through(disciplinemeeting_id=meeting.pk, disciplinecommitteemember_id=member_id)
            for member_id in ids
            if member_id not in current
        ]
    )
    if set(ids) - current:
        _assert_within_full(meeting)


# ---------------------------------------------------------------------------
# Oturum değişince bağlı dosyalar
# ---------------------------------------------------------------------------
def linked_case_meetings(session: CouncilMeeting) -> list[DisciplineMeeting]:
    """Oturumda görüşülen dosyalar — gündeme alınış sırasıyla (tazeden sorgulanır, §7.5)."""
    return list(
        DisciplineMeeting.objects.filter(council_meeting=session)
        .select_related("case", "acting_chair", "council_meeting")
        .order_by("id")
    )


def cases_with_decisions(session: CouncilMeeting) -> list[str]:
    """Bu oturumda karara bağlanmış dosyaların numaraları (md. 197 ilk görüşmesi dahil)."""
    ids = [m.pk for m in linked_case_meetings(session)]
    bound = DisciplineDecision.objects.filter(meeting_id__in=ids).select_related("case")
    first = DisciplineDecision.objects.filter(first_meeting_id__in=ids).select_related("case")
    return sorted({d.case.case_no for d in [*bound, *first]})


def assert_session_date_change(session: CouncilMeeting, new_date: date) -> None:
    """Oturum tarihi değişebilir mi: karar tarihi = toplantı tarihidir (S8)."""
    from apps.disiplin.selectors import committee_referred_on

    decided = cases_with_decisions(session)
    if decided:
        raise ValueError(
            f"Bu toplantıda karara bağlanmış dosya var ({', '.join(decided)}); karar tarihi "
            "toplantı tarihi olduğu için toplantının tarihi değiştirilemez."
        )
    for meeting in linked_case_meetings(session):
        _assert_open(meeting)
        referred_on = committee_referred_on(meeting.case)
        if referred_on is not None and new_date < referred_on:
            raise ValueError(
                f"{meeting.case.case_no} sayılı dosya kurula {referred_on:%d.%m.%Y} tarihinde "
                "sevk edilmiş; toplantı tarihi bundan önce olamaz."
            )


@dataclass(frozen=True)
class SessionState:
    """Oturumun düzeltmeden ÖNCEKİ katılımı — bağlı dosyalara yalnız FARK uygulanır."""

    members: list[DisciplineCommitteeMember]
    chair_absent: bool
    acting: DisciplineCommitteeMember | None


def session_state(session: CouncilMeeting) -> SessionState:
    members = session_members(session)
    return SessionState(members, session.chair_absent, _session_acting_member(session, members))


def sync_session(session: CouncilMeeting, *, before: SessionState) -> None:
    """Oturumdaki değişikliği bağlı dosya kayıtlarına uygular.

    Katılım baştan TÜRETİLMEZ, yalnız fark uygulanır (denetim, 23.12.2026): kurulun bugünkü hâli
    (başkan değişimi, üyelik değişimi, sonradan eklenen zarar gören) ilgisiz bir düzeltmede
    verilmiş kararın heyetini ve vekâlet kaydını değiştirmesin.
    """
    now = session_state(session)
    removed = [m for m in before.members if _find(m, now.members) is None]
    added = [m for m in now.members if _find(m, before.members) is None]
    acting_changed = now.chair_absent and (
        not before.chair_absent
        or before.acting is None
        or now.acting is None
        or not _same_person(before.acting, now.acting)
    )
    for meeting in linked_case_meetings(session):
        if meeting.meeting_date != session.meeting_date:
            meeting.meeting_date = session.meeting_date
            meeting.save(update_fields=["meeting_date", "updated_at"])
        users, students = committee_service.conflicted_ids(meeting.case)
        saved = committee_service.meeting_attendees(meeting)
        # Oturumdan çıkarılan yedek, bu dosyada katılamayan bir üyenin yerine çağrılmışsa
        # (md. 191/2) dosyada kalır; katılmadıysa dosyanın "Düzenle" ekranından çıkarılır.
        excluded = any(_is_conflicted(m, users, students) for m in now.members)
        attending = [
            m for m in saved if _find(m, removed) is None or (m.is_substitute and excluded)
        ]
        attending += [
            m
            for m in added
            if not _is_conflicted(m, users, students) and _find(m, attending) is None
        ]
        absent, acting_id = meeting.chair_absent, meeting.acting_chair_id
        own = next((m for m in saved if m.pk == acting_id), None)
        follows = not absent or (
            before.chair_absent
            and own is not None
            and before.acting is not None
            and _same_person(own, before.acting)
        )
        if acting_changed and follows:
            row = _find(now.acting, attending)
            if row is not None:
                absent, acting_id = True, row.pk
            elif not absent:
                raise ValueError(
                    f"{meeting.case.case_no} sayılı dosyada başkanlık eden üye kurula katılamıyor "
                    "(md. 191/2). Önce toplantıyı, bu dosyaya da katılan bir öğretmen üyeyi "
                    "başkanlık eden seçerek kaydedin; sonra başkanlık edeni değiştirin — bu "
                    "dosyada ilk seçtiğiniz üye başkanlık eden kalır."
                )
        elif (
            before.chair_absent
            and not now.chair_absent
            and not committee_service.chair_conflicted(meeting.case, _session_committee(session))
        ):
            absent, acting_id = False, None
        _write_attendance(meeting, session, attending=attending, absent=absent, acting_id=acting_id)


@transaction.atomic
def remove_case_from_session(meeting: DisciplineMeeting, *, drop_empty: bool = False) -> None:
    """Dosyayı oturumdan çıkarır (karar bağlıysa / dosya kapalıysa reddedilir).

    `drop_empty`: dosya ekranından silmede, geriye başka hiçbir içeriği kalmayan oturum da
    silinir — karar defterinde boş toplantı kalmasın. Numara yeniden verilmez (md. 184).
    """
    session = meeting.council_meeting
    if session is not None and DisciplineDecision.objects.filter(first_meeting=meeting).exists():
        raise ValueError(
            "Bu toplantı, md. 197 ile kurula iade edilen kararın ilk görüşmesidir; ilk kararın "
            "tutanağı bu kayıttan alınır. Kayıt silinemez, dosya gündemden çıkarılamaz."
        )
    committee_service.delete_meeting(meeting)
    if (
        drop_empty
        and session is not None
        and not linked_case_meetings(session)
        and not session.agenda_items.exists()
        and not (session.agenda + session.decision_text + session.notes).strip()
    ):
        council_service.delete_council_meeting(session)


# ---------------------------------------------------------------------------
# Dosya ekranındaki kapı — "Toplantı kaydet"
# ---------------------------------------------------------------------------
def sessions_on(day: date) -> list[CouncilMeeting]:
    """O günün, dosya görüşebilen Ödül ve Disiplin Kurulu toplantıları."""
    return list(
        CouncilMeeting.objects.filter(
            council_type=CouncilType.DISCIPLINE,
            minutes_type=CouncilMinutesType.GENERAL,
            meeting_date=day,
        ).order_by("meeting_no")
    )


def _in_year(year: SchoolYear, day: date) -> bool:
    """Gün, ders yılına SAYILAN pencerede mi (`council._validate_meeting_date` ile aynı)."""
    if day < year.start_date:
        return False
    following = (
        SchoolYear.objects.filter(start_date__gt=year.start_date).order_by("start_date").first()
    )
    return following is None or day < following.start_date


@transaction.atomic
def record_case_session(
    case: DisciplineCase,
    *,
    meeting_date: date,
    attendee_member_ids: list[int],
    notes: str = "",
    chair_absent: bool = False,
    acting_chair_member_id: int | None = None,
) -> DisciplineMeeting:
    """Dosyadan yeni kurul toplantısı açar: oturum + dosyanın gündem kaydı birlikte doğar.

    O gün zaten bir kurul toplantısı varsa ikinci kayıt açılmaz; dosya onun gündemine
    alınmalıdır (`add_case_to_session`) — aynı toplantı iki kez kaydedilmesin.

    Tarih aktif ders yılına düşmüyorsa (geçen yılın dosyasına geriye dönük kayıt) karar
    defteri oturumu açılamaz; dosya toplantısı eskisi gibi oturumsuz kaydedilir.
    """
    from apps.disiplin.selectors import get_active_committee

    committee = get_active_committee()
    in_book = committee is not None and _in_year(committee.school_year, meeting_date)
    existing = sessions_on(meeting_date) if in_book else []
    if existing:
        numbers = ", ".join(s.meeting_no_display for s in existing)
        raise ValueError(
            f"{meeting_date:%d.%m.%Y} tarihinde kayıtlı kurul toplantısı var ({numbers}). "
            "Dosyayı o toplantının gündemine ekleyin; aynı toplantı ikinci kez kaydedilmez."
        )
    # Önce dosyanın kendi denetimleri: sevk, tarih, md. 191/2, vekâlet, yeter sayı.
    meeting: DisciplineMeeting = committee_service.record_meeting(
        case,
        meeting_date=meeting_date,
        attendee_member_ids=attendee_member_ids,
        notes=notes,
        chair_absent=chair_absent,
        acting_chair_member_id=acting_chair_member_id,
    )
    if committee is None or not in_book:
        return meeting
    session = council_service.create_council_meeting(
        school_year_id=committee.school_year_id,
        council_type=CouncilType.DISCIPLINE,
        meeting_date=meeting_date,
        attendees=_session_rows(committee, meeting),
        chair_absent=chair_absent,
    )
    meeting.council_meeting = session
    meeting.save(update_fields=["council_meeting", "updated_at"])
    return meeting


def _session_rows(
    committee: DisciplineCommittee, meeting: DisciplineMeeting
) -> list[dict[str, Any]]:
    """Dosya toplantısına katılanlardan karar defteri katılımcı satırları."""
    rows: list[dict[str, Any]] = []
    if not meeting.chair_absent:
        rows.append(
            {
                "person_name": committee.chair.full_name,
                "title": council_service.CHAIR_TITLE,
                "attendee_role": CouncilAttendeeRole.VOTING_MEMBER,
                "is_chair": True,
                "member_user_id": committee.chair_id,
            }
        )
    for member in committee_service.meeting_attendees(meeting):
        rows.append(
            {
                "person_name": member.member_name,
                "title": member.title or member.get_member_type_display(),
                "attendee_role": CouncilAttendeeRole.VOTING_MEMBER,
                "is_chair": meeting.chair_absent and member.pk == meeting.acting_chair_id,
                "member_user_id": member.member_user_id,
                "member_student_id": member.member_student_id,
            }
        )
    return rows
