"""Kurul toplantı tutanağı / karar defteri yönetimi — md. 184, 196.

OYS `services/council_meeting.py`'den temizlenerek taşındı: audit + kullanıcı
parametreleri + `member_parent_id` silindi (veli katılımcı yalnız ad snapshot).
Defter numarası + katılımcı doğrulama kuralları AYNEN.

Gündem maddeleri (04.10.2026, kurul işleyişi Aşama 1): kurul toplanır → teklif
gündeme alınır → madde toplantıda karara bağlanır → karar defteri maddelerden
derlenir. Onur belgesi teklifine ilişkin kurul kararı başka yoldan verilemez.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from django.db import transaction
from django.utils import timezone

from apps.disiplin.models import (
    AgendaItemOutcome,
    AgendaItemType,
    CouncilAgendaItem,
    CouncilAttendeeRole,
    CouncilDecisionBasis,
    CouncilMeeting,
    CouncilMeetingAttendee,
    CouncilMinutesType,
    CouncilType,
    DisciplineCase,
    DisciplineCommittee,
    DisciplineCommitteeMember,
    DisciplineDecision,
    DisciplineMeeting,
    HonorBoard,
    HonorCertificate,
    HonorCertificateStatus,
    HonorMeetingKind,
)
from apps.disiplin.services.common import assert_not_future
from apps.okul import selectors as okul_selectors
from apps.okul.models import SchoolYear
from apps.okul.normalize import _ascii_upper


def _resolve_case_for_minutes(discipline_case_id: int) -> DisciplineCase:
    """CASE_REVIEW tutanağı için dosyayı doğrular: var + kurula sevkli + kararlı.

    Kararlar tutanağa render anında DisciplineDecision'dan derlenir; bu yüzden
    dosyada en az bir canlı resmî karar bulunmalıdır.
    """
    from apps.disiplin import selectors

    case = selectors.get_case(discipline_case_id)
    if case is None:
        raise ValueError("Disiplin dosyası bulunamadı.")
    if selectors.committee_referred_on(case) is None:
        raise ValueError("Dosya disiplin kuruluna sevk edilmemiş.")
    if not case.decisions.exists():
        raise ValueError("Dosyada kayıtlı resmî karar yok; önce kurul kararlarını girin.")
    if not selectors.case_needs_legacy_minutes(case):
        # Aşama 2 (23.12.2026): kararların toplantısı zaten karar defterinde; ikinci tutanak
        # açılmaz (iki kaydın uyuşmaması buradan doğuyordu).
        raise ValueError(
            "Bu dosyanın kararları karar defterinde kayıtlı bir kurul toplantısına bağlı; ayrı "
            "tutanak açılmaz. Dosyanın tutanağını o toplantının ekranından alın."
        )
    return case


def _name_key(name: object) -> str:
    """Ad eşleştirme anahtarı: boşluk + Türkçe harf farkına duyarsız (§7.2 — yalnız eşleştirme)."""
    return _ascii_upper(" ".join(str(name or "").split()))


# Başkan atfı kurula göre: ÖDK başkanı md. 188, Onur Kurulu başkanı md. 182.
_CHAIR_ARTICLE: dict[str, str] = {CouncilType.DISCIPLINE: "md. 188", CouncilType.HONOR: "md. 182"}

#: Karar defterinde kurul başkanının görev satırı (ön-doldurma ve dosyadan açılan oturum).
CHAIR_TITLE = "Kurul Başkanı (Müdür Yardımcısı)"

_Roster = list[tuple[int | None, int | None, str]]


def _committee_roster(committee: DisciplineCommittee, *, as_of: date | None = None) -> _Roster:
    """Kurulun oy hakkı olabilecek kişileri: başkan + asıl + yedek üyeler.

    Her satır (personel id, öğrenci id, ad anahtarı). Yedek üye arayüzde elle
    (FK'sız) yazıldığı için eşleştirme ada da bakar.

    `as_of` (toplantı tarihi) verilirse kuruldan SONRADAN çıkarılmış (soft-delete)
    üyeler de listeye girer: toplantı günü üye olan kişi sonradan çıkarılsa bile o
    toplantıda oy hakkı vardı (md. 191/1) — yoksa üyelik değişince geçmiş toplantı
    yeter sayısız görünürdü. Toplantı tarihinden ÖNCE çıkarılmış üye sayılmaz.
    `as_of=None`: yalnız canlı üyeler (yeni toplantı kaydı).
    """
    roster: _Roster = [(committee.chair_id, None, _name_key(committee.chair.full_name))]
    # Doğrudan sorgu: `committee.members.all()` prefetch önbelleğinden bayat liste verebilir
    # (§7.5 — üye çıkarıldıktan sonra aynı nesneyle sorulduğunda).
    members = list(DisciplineCommitteeMember.objects.filter(committee=committee))
    if as_of is not None:
        # Canlı üyeler önce: aynı kişi çıkarılıp yeniden eklendiyse canlı satırla eşleşir.
        members += [
            removed
            for removed in DisciplineCommitteeMember.all_objects.filter(
                committee=committee, deleted_at__isnull=False
            ).order_by("deleted_at", "id")
            if timezone.localtime(removed.deleted_at).date() >= as_of
        ]
    for member in members:
        roster.append(
            (member.member_user_id, member.member_student_id, _name_key(member.member_name))
        )
    return roster


def _roster_index(
    roster: _Roster, *, user_id: int | None, student_id: int | None, name: object
) -> int | None:
    """Katılımcının kurul listesindeki sırası — kurul üyesi değilse None."""
    for index, (r_user, r_student, _r_name) in enumerate(roster):
        if user_id is not None and r_user == user_id:
            return index
        if student_id is not None and r_student == student_id:
            return index
    key = _name_key(name)
    for index, (_r_user, _r_student, r_name) in enumerate(roster):
        if key and r_name == key:
            return index
    return None


def _validate_attendees(
    attendees: list[dict[str, Any]],
    *,
    council_type: str = CouncilType.DISCIPLINE,
    committee: DisciplineCommittee | None = None,
    as_of: date | None = None,
    legacy_names: frozenset[str] = frozenset(),
) -> None:
    """Katılımcı listesini doğrular: ≥1 oy hakkı olan üye + tam 1 başkan + tekillik.

    `as_of` / `legacy_names` yalnız mevcut toplantının DÜZELTİLMESİNDE verilir: üyelik
    toplantı tarihindeki listeye göre aranır (`_committee_roster`), ve denetim gelmeden
    önce kaydedilmiş, kurul listesiyle adı eşleşmeyen oy hakkı satırı (ör. unvanlı
    yazım) aynen korunuyorsa düzeltmeyi ENGELLEMEZ — o satır yeter sayıya zaten girmez
    (`meeting_quorum`). Yeni yazılan kurul dışı ad her durumda reddedilir.

    Ödül ve Disiplin Kurulunda (kurul tanımlıysa) oy hakkı olan her katılımcı kurulun
    başkanı, asıl ya da yedek üyesi olmalıdır: md. 191/1 "üyelerin dışında toplantıya
    çağrılanlar oy kullanamazlar". Oy hakkı olan katılımcı sayısı kurul tam sayısını
    aşamaz (yedek yalnız katılamayan asıl üyenin yerine çağrılır — md. 186, 191/2).
    """
    if not attendees:
        raise ValueError("En az bir katılımcı eklenmelidir.")
    voting = [a for a in attendees if a.get("attendee_role") == CouncilAttendeeRole.VOTING_MEMBER]
    if not voting:
        raise ValueError("En az bir oy hakkı olan üye eklenmelidir (md. 191).")
    chairs = [a for a in attendees if a.get("is_chair")]
    if len(chairs) != 1:
        article = _CHAIR_ARTICLE.get(council_type, "md. 188")
        raise ValueError(f"Tam olarak bir başkan işaretlenmelidir ({article}).")
    if chairs[0].get("attendee_role") != CouncilAttendeeRole.VOTING_MEMBER:
        raise ValueError("Başkan oy hakkı olan üye olmalıdır.")
    for a in attendees:
        if not str(a.get("person_name", "")).strip():
            raise ValueError("Her katılımcının ad-soyadı zorunludur (tutanak bütünlüğü).")

    # Aynı kişi iki satır olamaz (yinelenen satır eksik yeter sayıyı gizler).
    # Kayıt bağı (FK) olan iki ayrı kişi adaş olabilir; ad çakışması yalnız en az biri
    # elle yazılmışsa yineleme sayılır.
    seen_ids: set[tuple[str, object]] = set()
    seen_names: dict[str, bool] = {}
    for a in attendees:
        name = str(a["person_name"]).strip()
        ids: list[tuple[str, object]] = []
        if a.get("member_user_id") is not None:
            ids.append(("personel", a["member_user_id"]))
        if a.get("member_student_id") is not None:
            ids.append(("ogrenci", a["member_student_id"]))
        key = _name_key(name)
        same_name = key in seen_names and not (ids and seen_names[key])
        if same_name or any(i in seen_ids for i in ids):
            raise ValueError(
                f"{name} katılımcı listesinde birden çok kez yazılmış; her kişi bir kez yazılır."
            )
        seen_ids.update(ids)
        seen_names[key] = bool(ids) and seen_names.get(key, True)

    if council_type != CouncilType.DISCIPLINE or committee is None:
        return
    roster = _committee_roster(committee, as_of=as_of)
    matched: set[int] = set()
    for a in voting:
        name = str(a["person_name"]).strip()
        index = _roster_index(
            roster,
            user_id=a.get("member_user_id"),
            student_id=a.get("member_student_id"),
            name=name,
        )
        if index is None and _name_key(name) in legacy_names:
            continue  # eski kayıttan korunan satır: reddedilmez, yeter sayıya da girmez
        if index is None:
            raise ValueError(
                f"{name} kurul üyesi değil; oy hakkı olan üye olarak yazılamaz (md. 191/1). "
                "Görüşüne başvurulan kişiyse rolünü 'davetli' seçin; yedek üyeyse önce "
                "Ödül ve Disiplin Kuruluna yedek üye olarak kaydedin."
            )
        if index in matched:
            raise ValueError(
                f"{name} katılımcı listesinde birden çok kez yazılmış; her kişi bir kez yazılır."
            )
        matched.add(index)
    full = 1 + committee.members.filter(is_substitute=False).count()
    if len(matched) > full:
        raise ValueError(
            f"Oy hakkı olan katılımcı sayısı ({len(matched)}) kurulun üye tam sayısını "
            f"({full}) aşamaz; yedek üye yalnız katılamayan asıl üyenin yerine çağrılır "
            "(md. 186, 191/2)."
        )


def _is_person(attendee: dict[str, Any], *, user_id: int | None, name: object) -> bool:
    """Katılımcı satırı verilen kişi mi? Kayıt bağı (personel) varsa ona, yoksa ada bakılır."""
    row_user = attendee.get("member_user_id")
    if row_user is not None and user_id is not None:
        return bool(row_user == user_id)
    return _name_key(attendee.get("person_name")) == _name_key(name)


def _validate_chair_record(
    attendees: list[dict[str, Any]],
    *,
    council_type: str,
    committee: DisciplineCommittee | None,
    chair_absent: bool,
    case: DisciplineCase | None = None,
    legacy_chair: str | None = None,
    recorded_names: frozenset[str] = frozenset(),
) -> None:
    """VEKÂLET KAYDI denetimi (kullanıcı kararı, 14.11.2026 — S7) — md. 188, 191/2.

    Yalnız Ödül ve Disiplin Kurulu toplantısında (Onur Kurulu başkanı md. 182 — kapsam dışı):

    - Başkan katıldıysa (`chair_absent=False`) başkan işaretli satır kurulun başkanıdır
      (md. 188: başkan müdürün görevlendirdiği müdür yardımcısı). Dosya görüşme tutanağında
      başkan o dosyada şikâyetçi / zarar gören ise toplantı böyle kaydedilemez (md. 191/2).
    - Başkan katılmadıysa kurul başkanı katılımcı listesinde yer almaz ve başkan işaretli
      satır kurulun asıl öğretmen üyelerinden biridir (md. 188).

    `legacy_chair` / `recorded_names` yalnız mevcut toplantının DÜZELTİLMESİNDE ve vekâlet
    durumu DEĞİŞMİYORKEN verilir (kayıtlı başkan satırının ve kayıtlı tüm katılımcıların ad
    anahtarları). Kurul bugünkü hâliyle denetlenir, oysa başkan değişikliğinin geçmişi
    tutulmaz ve üyeler kuruldan çıkarılabilir; bu yüzden başkan satırı aynen korunuyorsa
    kişi denetimi yapılmaz — yoksa geçmiş toplantıda hiçbir katılımcı düzeltilemezdi (§7.6):
    başkanı sonradan değişmiş kurulun eski tutanağı, başkanlık edeni sonradan kuruldan
    çıkarılmış vekâletli tutanak, S7 öncesi kayıt. Başkan satırı DEĞİŞTİRİLİRSE kural uygulanır.
    """
    from apps.disiplin.services.committee import (
        acting_chair_candidates,
        acting_chair_rule_message,
        chair_conflict_message,
        chair_conflicted,
        conflicted_ids,
    )

    if council_type != CouncilType.DISCIPLINE:
        if chair_absent:
            raise ValueError(
                "'Başkan toplantıya katılmadı' kaydı yalnız Ödül ve Disiplin Kurulu toplantısında "
                "tutulur (md. 188); Onur Kurulu toplantısında kullanılamaz."
            )
        return
    if committee is None:
        if chair_absent:
            raise ValueError(
                "Bu ders yılı için Ödül ve Disiplin Kurulu tanımlı değil; 'Başkan toplantıya "
                "katılmadı' kaydı tutulamaz. Önce kurulu (başkan ve üyeler) tanımlayın."
            )
        return
    chair_row = next(a for a in attendees if a.get("is_chair"))  # `_validate_attendees` güvencesi
    chair_row_name = str(chair_row.get("person_name", "")).strip()
    chair_name = committee.chair.full_name
    candidates = acting_chair_candidates(committee, case)
    chair_row_kept = legacy_chair is not None and _name_key(chair_row_name) == legacy_chair

    if not chair_absent:
        if chair_row_kept:
            return
        if case is not None and chair_conflicted(case, committee):
            raise ValueError(
                chair_conflict_message(committee, case, has_candidate=bool(candidates))
            )
        if not _is_person(chair_row, user_id=committee.chair_id, name=chair_name):
            raise ValueError(
                f"Başkan olarak işaretlenen {chair_row_name} kurul başkanı değil (md. 188). Kurul "
                f"başkanı {chair_name} toplantıya katılmadıysa 'Başkan toplantıya katılmadı' "
                "seçeneğini işaretleyip kurula başkanlık eden öğretmen üyeyi seçin."
            )
        return

    # Kayıtlı satır muaf: bugünkü başkan o toplantıya (başkan olmadan önce) üye olarak katılmış
    # olabilir; yeni eklenen satır için kural geçerlidir.
    if any(
        _is_person(a, user_id=committee.chair_id, name=chair_name)
        and _name_key(a.get("person_name")) not in recorded_names
        for a in attendees
    ):
        raise ValueError(
            f"Kurul başkanı {chair_name} katılımcı listesinde; 'Başkan toplantıya katılmadı' "
            "işaretliyken başkan katılımcı yazılamaz. Başkanı listeden çıkarın ya da işareti "
            "kaldırın."
        )
    if chair_row_kept:
        return
    if not any(
        _is_person(chair_row, user_id=m.member_user_id, name=m.member_name) for m in candidates
    ):
        conflicted = case is not None and (
            chair_row.get("member_user_id") in conflicted_ids(case)[0]
        )
        raise ValueError(
            acting_chair_rule_message(has_candidate=bool(candidates), conflicted=conflicted)
        )


def _validate_meeting_date(
    *, council_type: str, minutes_type: str, year: Any, meeting_date: date
) -> None:
    """Ödül ve Disiplin Kurulu toplantı tarihi toplantının ders yılına SAYILAN pencerededir.

    Pencere `selectors.decisions_in_school_year` ile aynıdır: yıl başlangıcı ≤ tarih <
    bir sonraki ders yılının başlangıcı (sonraki yıl yoksa üst sınır yok). Ders yılı
    BİTİŞİ üst sınır DEĞİLDİR: haziran sonu / yaz / eylül başında toplanan kurulun
    kararı biten yıla sayılır (md. 166, 170) ve karar defterine yazılabilmelidir.

    (Onur Kurulu toplantısı zaten dönem tarihine bağlanır.) Dosya görüşme tutanağı
    alınmış kararları yazar; ileri tarihli olamaz. Genel toplantı ileri tarihe
    planlanabilir — kararı toplantı günü gelmeden verilemez (`decide_agenda_item`).
    """
    if council_type != CouncilType.DISCIPLINE:
        return
    if meeting_date < year.start_date:
        raise ValueError(
            f"Toplantı tarihi {year.name} ders yılının başlangıcından "
            f"({year.start_date:%d.%m.%Y}) önce olamaz; tarihi ya da ders yılını düzeltin."
        )
    following = (
        SchoolYear.objects.filter(start_date__gt=year.start_date).order_by("start_date").first()
    )
    if following is not None and meeting_date >= following.start_date:
        raise ValueError(
            f"Toplantı tarihi {following.name} ders yılına düşüyor "
            f"({following.start_date:%d.%m.%Y} ve sonrası); {year.name} ders yılı toplantısı "
            "olarak kaydedilemez — tarihi ya da ders yılını düzeltin."
        )
    if minutes_type == CouncilMinutesType.CASE_REVIEW:
        assert_not_future(
            meeting_date,
            "Toplantı tarihi",
            message=(
                "Dosya görüşme tutanağı ileri bir tarihle düzenlenemez; toplantının yapıldığı "
                "tarihi girin."
            ),
        )


def _create_attendees(meeting: CouncilMeeting, attendees: list[dict[str, Any]]) -> None:
    """Katılımcı snapshot satırlarını oluşturur (meeting'e bağlı)."""
    for idx, a in enumerate(attendees):
        CouncilMeetingAttendee.objects.create(
            meeting=meeting,
            attendee_role=a.get("attendee_role", CouncilAttendeeRole.VOTING_MEMBER),
            person_name=str(a["person_name"]).strip(),
            title=a.get("title", ""),
            is_chair=bool(a.get("is_chair", False)),
            dissent_note=a.get("dissent_note", ""),
            order=a.get("order", idx),
            member_user_id=a.get("member_user_id"),
            member_student_id=a.get("member_student_id"),
        )


def _resolve_source(council_type: str, honor_meeting_kind: str) -> tuple[Any, Any]:
    """Aktif kurula otomatik izlenebilirlik bağı (DISCIPLINE→kurul, HONOR→onur kurulu)."""
    from apps.disiplin.selectors import get_active_committee, get_active_honor_board

    if council_type == CouncilType.DISCIPLINE:
        return get_active_committee(), None
    if honor_meeting_kind == HonorMeetingKind.GENERAL_ASSEMBLY:
        return None, None
    return None, get_active_honor_board()


def _absent_chair_name(committee: DisciplineCommittee | None) -> str:
    """Vekâlet kaydedilirken kurulun O GÜNKÜ başkanının adı (K5) — kurul yoksa boş."""
    return committee.chair.full_name if committee is not None else ""


@transaction.atomic
def create_council_meeting(
    *,
    school_year_id: int,
    council_type: str,
    meeting_date: date,
    attendees: list[dict[str, Any]],
    agenda: str = "",
    decision_text: str = "",
    decision_basis: str = CouncilDecisionBasis.UNANIMITY,
    notes: str = "",
    minutes_type: str = CouncilMinutesType.GENERAL,
    discipline_case_id: int | None = None,
    honor_meeting_kind: str = HonorMeetingKind.BOARD,
    honor_certificate_ids: list[int] | None = None,
    chair_absent: bool = False,
    case_ids: list[int] | None = None,
) -> CouncilMeeting:
    """Bir kurulun genel toplantı kararını karar defterine yazar (md. 184, 196).

    `chair_absent` (S7, 14.11.2026 — yalnız Ödül ve Disiplin Kurulu): başkan katılmadı;
    başkan işaretli katılımcı kurula başkanlık eden asıl öğretmen üyedir (md. 188).

    `meeting_no` ders yılı + kurul türü başına artar (silinmiş kayıtlar dahil —
    defter numarası tekrarlanmaz). CASE_REVIEW: kurula sevkli + kararlı bir
    disiplin dosyası bağlanır; kararlar render anında dosyadan derlenir.
    `honor_certificate_ids` verilirse teklifler gündem maddesi olarak eklenir.
    `case_ids` (Aşama 2, 23.12.2026): kurula sevkli dosyalar oturumun gündemine alınır.
    """
    if council_type not in CouncilType.values:
        raise ValueError("Geçersiz kurul türü.")
    if decision_basis not in CouncilDecisionBasis.values:
        raise ValueError("Geçersiz karar esası.")
    if minutes_type not in CouncilMinutesType.values:
        raise ValueError("Geçersiz tutanak türü.")
    if honor_meeting_kind not in HonorMeetingKind.values:
        raise ValueError("Geçersiz Onur toplantısı türü.")
    if council_type == CouncilType.DISCIPLINE and honor_meeting_kind != HonorMeetingKind.BOARD:
        raise ValueError("Onur toplantısı türü disiplin kurulu tutanağında kullanılamaz.")
    discipline_case: DisciplineCase | None = None
    if minutes_type == CouncilMinutesType.CASE_REVIEW:
        if council_type != CouncilType.DISCIPLINE:
            raise ValueError("Dosya görüşme tutanağı yalnız disiplin kurulunda tutulabilir.")
        if discipline_case_id is None:
            raise ValueError("Dosya görüşme tutanağı için bir disiplin dosyası seçilmelidir.")
        discipline_case = _resolve_case_for_minutes(discipline_case_id)
        if not agenda.strip():
            agenda = f"{discipline_case.case_no} sayılı disiplin dosyasının görüşülmesi"
    elif discipline_case_id is not None:
        raise ValueError("Disiplin dosyası yalnız dosya görüşme tutanağına bağlanabilir.")
    year = okul_selectors.get_school_year(school_year_id)
    if year is None:
        raise ValueError("Ders yılı bulunamadı.")
    school_term = None
    if council_type == CouncilType.HONOR:
        from apps.okul.services.terms import require_term_for_date

        school_term = require_term_for_date(year, meeting_date)
    _validate_meeting_date(
        council_type=council_type, minutes_type=minutes_type, year=year, meeting_date=meeting_date
    )
    discipline_committee, honor_board = _resolve_source(council_type, honor_meeting_kind)
    _validate_attendees(attendees, council_type=council_type, committee=discipline_committee)
    _validate_chair_record(
        attendees,
        council_type=council_type,
        committee=discipline_committee,
        chair_absent=chair_absent,
        case=discipline_case,
    )

    # Defter sırası: (yıl, tür) için en büyük no + 1 (silinmiş dahil; tekrar etmesin).
    last = (
        CouncilMeeting.all_objects.select_for_update()
        .filter(school_year=year, council_type=council_type)
        .order_by("-meeting_no")
        .first()
    )
    next_no = (last.meeting_no + 1) if last else 1

    meeting: CouncilMeeting = CouncilMeeting.objects.create(
        school_year=year,
        school_term=school_term,
        council_type=council_type,
        honor_meeting_kind=honor_meeting_kind,
        meeting_no=next_no,
        meeting_date=meeting_date,
        agenda=agenda,
        decision_text=decision_text,
        decision_basis=decision_basis,
        notes=notes,
        minutes_type=minutes_type,
        discipline_case=discipline_case,
        discipline_committee=discipline_committee,
        honor_board=honor_board,
        chair_absent=chair_absent,
        # K5 (15.11.2026): vekâlet kaydedilirken o günkü başkanın adı kayda yazılır.
        absent_chair_name=_absent_chair_name(discipline_committee) if chair_absent else "",
    )
    _create_attendees(meeting, attendees)
    if honor_certificate_ids:
        add_agenda_items(meeting, honor_certificate_ids=honor_certificate_ids)
    if case_ids:
        from apps.disiplin.services.council_cases import add_cases_to_session

        add_cases_to_session(meeting, case_ids)
    return meeting


@transaction.atomic
def update_council_meeting(
    meeting: CouncilMeeting,
    *,
    meeting_date: date | None = None,
    agenda: str | None = None,
    decision_text: str | None = None,
    decision_basis: str | None = None,
    notes: str | None = None,
    attendees: list[dict[str, Any]] | None = None,
    chair_absent: bool | None = None,
) -> CouncilMeeting:
    """Tutanak içeriğini düzeltir (meeting_no/kurul türü/tutanak türü/dosya SABİT).

    `chair_absent` (S7): verilmezse kayıtlı vekâlet durumu korunur; verilirse katılımcı
    listesi (yeni ya da kayıtlı) yeni duruma göre yeniden denetlenir (md. 188).

    Yanlış dosya seçildiyse tutanak silinip yeniden oluşturulur (meeting_no
    atlar — defter mantığıyla tutarlı). `attendees` verilirse mevcut katılımcılar
    soft-delete edilip yeniden oluşturulur.

    Karara bağlanmış gündem maddesi varsa tarih değişmez (karar tarihleri toplantı
    tarihidir) ve Ödül ve Disiplin Kurulunda katılımcı değişikliği yeter sayıyı
    (md. 191/1) bozamaz.
    """
    from apps.disiplin.services import council_cases

    decided = _decided_items(meeting).exists()
    # Aşama 2: bağlı dosyaların katılımı bu kayıttan türer; değişiklikten ÖNCEKİ durum.
    before = council_cases.session_state(meeting)
    if meeting_date is not None and meeting_date != meeting.meeting_date:
        council_cases.assert_session_date_change(meeting, meeting_date)
    fields: list[str] = []
    if meeting_date is not None and meeting_date != meeting.meeting_date and decided:
        raise ValueError(
            "Karara bağlanmış gündem maddesi olan toplantının tarihi değiştirilemez; önce "
            "kararları geri alın."
        )
    if meeting_date is not None and meeting_date != meeting.meeting_date:
        _validate_meeting_date(
            council_type=meeting.council_type,
            minutes_type=meeting.minutes_type,
            year=meeting.school_year,
            meeting_date=meeting_date,
        )
    if meeting_date is not None:
        if meeting.council_type == CouncilType.HONOR:
            from apps.okul.services.terms import require_term_for_date

            meeting.school_term = require_term_for_date(meeting.school_year, meeting_date)
            fields.append("school_term")
        meeting.meeting_date = meeting_date
        fields.append("meeting_date")
    if agenda is not None:
        meeting.agenda = agenda
        fields.append("agenda")
    if decision_text is not None:
        meeting.decision_text = decision_text
        fields.append("decision_text")
    if decision_basis is not None:
        if decision_basis not in CouncilDecisionBasis.values:
            raise ValueError("Geçersiz karar esası.")
        meeting.decision_basis = decision_basis
        fields.append("decision_basis")
    if notes is not None:
        meeting.notes = notes
        fields.append("notes")
    was_absent = meeting.chair_absent
    now_absent = was_absent if chair_absent is None else bool(chair_absent)
    if attendees is not None or now_absent != was_absent:
        current = list(meeting.attendees.all())
        rows = (
            attendees
            if attendees is not None
            else [
                {
                    "person_name": a.person_name,
                    "attendee_role": a.attendee_role,
                    "is_chair": a.is_chair,
                    "member_user_id": a.member_user_id,
                    "member_student_id": a.member_student_id,
                }
                for a in current
            ]
        )
        # `_validate_chair_record` tek başkan satırı varsayar. Yeni liste bunu sağlamıyorsa
        # tam katılımcı denetimi (aşağıda, `_validate_attendees`) kendi iletisiyle reddeder.
        if len([a for a in rows if a.get("is_chair")]) != 1:
            _validate_attendees(rows, council_type=meeting.council_type)
        # Arayüz `chair_absent`'i her kayıtta gönderir: muafiyet alanın gönderilmesine değil,
        # vekâlet durumunun gerçekten DEĞİŞMEMESİNE bağlıdır.
        unchanged = now_absent == was_absent
        legacy = next((_name_key(a.person_name) for a in current if a.is_chair), None)
        _validate_chair_record(
            rows,
            council_type=meeting.council_type,
            committee=meeting_committee(meeting),
            chair_absent=now_absent,
            case=(
                meeting.discipline_case
                if meeting.minutes_type == CouncilMinutesType.CASE_REVIEW
                else None
            ),
            legacy_chair=legacy if unchanged else None,
            recorded_names=(
                frozenset(_name_key(a.person_name) for a in current) if unchanged else frozenset()
            ),
        )
    if now_absent != was_absent:
        meeting.chair_absent = now_absent
        fields.append("chair_absent")
        # K5 (15.11.2026): ad yalnız vekâlet KAYDEDİLİRKEN yazılır (vekâlet kaldırılınca
        # silinir). Vekâlet durumu değişmeyen düzenlemede ad kendiliğinden DEĞİŞMEZ — kurul
        # başkanı sonradan değişmiş olsa da, alan boş (K5 öncesi kayıt) olsa da.
        meeting.absent_chair_name = (
            _absent_chair_name(meeting_committee(meeting)) if now_absent else ""
        )
        fields.append("absent_chair_name")
    if fields:
        fields.append("updated_at")
        meeting.save(update_fields=fields)

    if attendees is not None:
        _validate_attendees(
            attendees,
            council_type=meeting.council_type,
            committee=meeting_committee(meeting),
            as_of=meeting.meeting_date,
            legacy_names=frozenset(
                _name_key(name)
                for name in meeting.attendees.filter(
                    attendee_role=CouncilAttendeeRole.VOTING_MEMBER
                ).values_list("person_name", flat=True)
            ),
        )
        for old in meeting.attendees.all():
            old.delete()
        _create_attendees(meeting, attendees)
    if (
        decided
        and meeting.council_type == CouncilType.DISCIPLINE
        and (attendees is not None or now_absent != was_absent)
    ):
        _require_quorum(meeting, tolerate_chair_skip=True)
    if meeting_date is not None or attendees is not None or now_absent != was_absent:
        council_cases.sync_session(meeting, before=before)
    return meeting


@transaction.atomic
def delete_council_meeting(meeting: CouncilMeeting) -> None:
    """Tutanağı, katılımcılarını ve bekleyen gündem maddelerini soft-delete eder.

    Karara bağlanmış maddesi olan toplantı silinemez: o kararlar bu toplantıya
    dayanır (önce teklifin son adımı geri alınır).
    """
    if _decided_items(meeting).exists():
        raise ValueError(
            "Karara bağlanmış gündem maddesi olan toplantı silinemez; önce kararları geri alın."
        )
    from apps.disiplin.services import council_cases
    from apps.disiplin.services.committee import delete_meeting

    decided_cases = council_cases.cases_with_decisions(meeting)
    if decided_cases:
        raise ValueError(
            f"Bu toplantıda karara bağlanmış dosya var ({', '.join(decided_cases)}); toplantı "
            "silinemez. Önce o dosyalardaki kararları silin ya da başka toplantıya bağlayın."
        )
    for case_meeting in council_cases.linked_case_meetings(meeting):
        delete_meeting(case_meeting)
    for item in meeting.agenda_items.all():
        item.delete()
    for att in meeting.attendees.all():
        att.delete()
    meeting.delete()


# ---------------------------------------------------------------------------
# Gündem maddeleri — kurul kararı toplantıda alınır (04.10.2026)
# ---------------------------------------------------------------------------
_STAGE_BOARD = "BOARD"
_STAGE_COMMITTEE = "COMMITTEE"


def _decided_items(meeting: CouncilMeeting) -> Any:
    return meeting.agenda_items.exclude(outcome=AgendaItemOutcome.PENDING)


def _agenda_stage(meeting: CouncilMeeting) -> str:
    """Toplantının onur belgesi teklifinde hangi kurul kararını verdiği."""
    if meeting.council_type == CouncilType.HONOR:
        if meeting.honor_meeting_kind != HonorMeetingKind.BOARD:
            raise ValueError(
                "Onur Genel Kurulu onur belgesi teklifi görüşmez; teklifler Onur Kurulunda "
                "görüşülür (md. 183/b)."
            )
        return _STAGE_BOARD
    if meeting.minutes_type != CouncilMinutesType.GENERAL:
        raise ValueError(
            "Dosya görüşme tutanağına onur belgesi teklifi eklenemez; ayrı bir kurul "
            "toplantısı açın."
        )
    return _STAGE_COMMITTEE


def meeting_committee(meeting: CouncilMeeting) -> DisciplineCommittee | None:
    """Toplantının bağlı olduğu Ödül ve Disiplin Kurulu (yoksa toplantı yılının kurulu)."""
    if meeting.council_type != CouncilType.DISCIPLINE:
        return None
    if meeting.discipline_committee_id is not None:
        return meeting.discipline_committee
    committee: DisciplineCommittee | None = DisciplineCommittee.objects.filter(
        school_year_id=meeting.school_year_id
    ).first()
    return committee


def meeting_quorum(meeting: CouncilMeeting) -> dict[str, Any] | None:
    """Ödül ve Disiplin Kurulu toplantısının yeter sayı durumu (md. 191/1).

    Oy hakkı olan katılımcılardan yalnız KURUL ÜYESİ olanlar (başkan, asıl ve yerine
    çağrılan yedekler) ve her kişi bir kez sayılır: md. 191/1 "üyelerin salt çoğunluğu";
    üye dışı çağrılanlar oy kullanamaz. md. 185/6 davetlileri hariç. Onur Kurulu için
    yönetmelikte yeter sayı yoktur → None.

    Üyelik TOPLANTI TARİHİNDEKİ listeye göre aranır: toplantıdan sonra kuruldan çıkarılan
    üye o toplantıda sayılmaya devam eder (üyelik değişince geçmiş toplantının yeter
    sayısı değişmez). Bilinen sınır: BAŞKAN değişikliğinin geçmişi tutulmaz (şema);
    eski başkan kurul üyesi olarak kalmadıysa geçmiş toplantıda sayılmaz.
    """
    detail = meeting_quorum_detail(meeting)
    if detail is None:
        return None
    return {
        key: value for key, value in detail.items() if key not in ("unmatched", "chair_skipped")
    }


def meeting_quorum_detail(meeting: CouncilMeeting) -> dict[str, Any] | None:
    """`meeting_quorum` + yeter sayıya GİRMEYEN oy hakkı satırlarının adları (`unmatched`).

    Kullanıcı kararı, 14.11.2026 — S13: "oy hakkı olan üye" rolüyle yazılmış ama kurul
    listesiyle (başkan, asıl, yedek) eşleşmediği için sayılmayan satırlar ekranda adlarıyla
    gösterilir (md. 191/1: "üyelerin dışında toplantıya çağrılanlar da oy kullanamazlar").
    Sayım kuralı DEĞİŞMEZ; md. 185/6 davetlileri listeye girmez. Sıra katılımcı sırasıdır.

    `chair_skipped` (S7, 14.11.2026): "başkan katılmadı" kayıtlı toplantıda kurulun BUGÜNKÜ
    başkanıyla eşleşen ve o gün üye olduğu da gösterilemeyen satırların adları. Başkan
    değişikliğinin geçmişi tutulmadığı için toplantı tarihindeki başkan güvenilir biçimde
    belirlenemez; bu yüzden (a) satır toplantı tarihindeki ÜYE listesiyle (asıl / yedek /
    o günden sonra çıkarılmış) eşleşiyorsa üye olarak SAYILIR — vekâletli toplantıya üye
    olarak katılıp sonradan başkan yapılan öğretmen yeter sayıdan düşmez; (b) eşleşmiyorsa
    sayılmaz ama SESSİZCE de düşmez: adı bu listede, nedeniyle ekranda gösterilir.
    """
    from apps.disiplin.services.committee import committee_quorum

    committee = meeting_committee(meeting)
    if committee is None:
        return None
    # `.filter()` önbelleği (prefetch) atlar — katılımcı değişikliğinden hemen sonra da doğru.
    roster = _committee_roster(committee, as_of=meeting.meeting_date)
    matched: set[int] = set()
    unmatched: list[str] = []
    chair_skipped: list[str] = []
    for attendee in meeting.attendees.filter(attendee_role=CouncilAttendeeRole.VOTING_MEMBER):
        index = _roster_index(
            roster,
            user_id=attendee.member_user_id,
            student_id=attendee.member_student_id,
            name=attendee.person_name,
        )
        if index == 0 and meeting.chair_absent:
            # S7: katılmadığı kayıtlı başkan yeter sayıya girmez (md. 191/1). Kayıt denetimi
            # başkanı listeye yazdırmaz; buraya düşen satır bugünkü başkanla eşleşen bir
            # kayıttır (sonradan başkan yapılmış üye ya da eski/bozulmuş veri) — üye
            # listesinde aranır, bulunamazsa nedeniyle `chair_skipped`'e yazılır.
            as_member = _roster_index(
                roster[1:],
                user_id=attendee.member_user_id,
                student_id=attendee.member_student_id,
                name=attendee.person_name,
            )
            if as_member is None:
                chair_skipped.append(attendee.person_name)
                continue
            index = as_member + 1
        if index is not None:
            matched.add(index)
        else:
            unmatched.append(attendee.person_name)
    return {
        **committee_quorum(committee, len(matched)),
        "unmatched": unmatched,
        "chair_skipped": chair_skipped,
    }


def meeting_composition_warnings(meeting: CouncilMeeting) -> list[str]:
    """Toplantının kurulunun md. 185/1 bileşim uyarıları (kullanıcı kararı, 14.11.2026 — S5).

    Yalnız Ödül ve Disiplin Kurulu toplantısında; kurulun GÜNCEL bileşimine bakar (üyelik
    geçmişi tutulmaz). Uyarıdır: toplantı kaydını ve kararı engellemez.
    """
    from apps.disiplin.selectors.committee import committee_composition_warnings

    committee = meeting_committee(meeting)
    if committee is None:
        return []
    return committee_composition_warnings(committee)


def council_chair_warnings(meeting: CouncilMeeting) -> list[str]:
    """VEKÂLET KAYDI uyarıları (S7) — UYARIDIR, kaydı ve kararı engellemez (S5/S6 çizgisi).

    Yalnız Ödül ve Disiplin Kurulu toplantısında:

    - Başkan katılmadıysa ve oy hakkı olan katılımcılar arasında kurulun YEDEK üyesi yoksa:
      md. 188 "Üyenin başkanlık yaptığı durumlarda yedek üye toplantıya katılır", md. 191/2
      "Kurula katılmayan üyenin yerine yedek üye toplantıya çağrılır". Engel değildir: yedek
      de mazeretli olabilir; yeter sayı (md. 191/1) ayrıca denetlenir.
    - Dosya görüşme tutanağı, dosyanın SON kurul toplantısı kaydıyla (dosya detayı →
      Toplantılar) başkanlık bakımından çelişiyorsa: EK-1, Form-11 ve md. 195 ızgarası dosya
      toplantısı kaydına, karar defteri bu tutanağa göre basılır — iki resmî belgede farklı
      başkan çıkmasın. Dosya toplantısı kaydı yoksa karşılaştırma yapılmaz.
    - Dosya görüşme tutanağının tarihi ya da oy hakkı olan katılımcıları, dosyadaki kararların
      BAĞLI olduğu dosya toplantısıyla uyuşmuyorsa (K9, 15.11.2026 — `_bound_meeting_warnings`).
    """
    from apps.disiplin.services.committee import NO_SUBSTITUTE_WARNING, chair_conflicted

    committee = meeting_committee(meeting)
    if committee is None:
        return []
    warnings: list[str] = []
    if (
        meeting.minutes_type == CouncilMinutesType.CASE_REVIEW
        and meeting.discipline_case is not None
        and not meeting.chair_absent
        and chair_conflicted(meeting.discipline_case, committee)
    ):
        # K4 (14.11.2026): S7 öncesi kaydedilmiş tutanak. Yeni kayıt bu durumda reddedilir
        # (`_validate_chair_record`); eski kayıt kendiliğinden DEĞİŞTİRİLMEZ ve karar defteri
        # onu olduğu gibi basar — dosyanın EK-1'i ise başkan hanesini boş basar. Sessiz kalmaz.
        warnings.append(
            "Kurul başkanı bu tutanağın dosyasında şikâyetçi/zarar gören (md. 191/2) ama tutanak "
            "başkan katılmış olarak kayıtlı. Karar defteri bu kaydı olduğu gibi basar; dosyanın "
            "EK-1, Form-11 ve diğer kurul evrakında ise başkan hanesi boş basılır. Tutanağı "
            "'Başkan toplantıya katılmadı' kaydıyla düzeltip kurula başkanlık eden öğretmen "
            "üyeyi seçin (md. 188)."
        )
    voting = list(meeting.attendees.filter(attendee_role=CouncilAttendeeRole.VOTING_MEMBER))
    if meeting.chair_absent:
        # Silinmiş yedekler dahil: toplantıdan sonra kuruldan çıkarılan yedek o gün katılmıştı.
        substitutes = list(
            DisciplineCommitteeMember.all_objects.filter(committee=committee, is_substitute=True)
        )
        called = any(
            _roster_index(
                [(s.member_user_id, s.member_student_id, _name_key(s.member_name))],
                user_id=a.member_user_id,
                student_id=a.member_student_id,
                name=a.person_name,
            )
            is not None
            for a in voting
            for s in substitutes
        )
        if not called:
            warnings.append(NO_SUBSTITUTE_WARNING)
    if meeting.minutes_type != CouncilMinutesType.CASE_REVIEW or meeting.discipline_case is None:
        return warnings
    warnings.extend(_bound_meeting_warnings(meeting, committee, voting))
    # Başkanlık karşılaştırması tutanağın TARİHİNDEKİ dosya toplantısıyla yapılır (16.11.2026):
    # çok toplantılı dosyada (md. 197 ikinci görüşmesi, dönen başkan) ilk görüşmenin tutanağı
    # son toplantıyla karşılaştırılınca yanlış uyarı alıyor, aynı günün gerçek farkı kaçıyordu.
    # O tarihte toplantı kaydı yoksa eski davranış: dosyanın son toplantısı.
    case_meetings = meeting.discipline_case.meetings.all()
    case_meeting = case_meetings.filter(meeting_date=meeting.meeting_date).first()
    which = "kurul toplantısı"
    if case_meeting is None:
        case_meeting = case_meetings.first()
        which = "son kurul toplantısı"
    if case_meeting is None:
        return warnings
    on = f"{case_meeting.meeting_date:%d.%m.%Y}"
    fix = (
        "EK-1 imza heyeti dosya toplantısı kaydına, karar defteri bu tutanağa göre basılır; iki "
        "kaydı aynı duruma getirin (md. 188)."
    )
    if meeting.chair_absent != case_meeting.chair_absent:
        here, there = (
            ("başkan katılmadı", "başkan katılmış")
            if meeting.chair_absent
            else ("başkan katıldı", "başkan katılmamış")
        )
        warnings.append(
            f"Bu tutanakta {here} kayıtlı; dosyanın {which} kaydında ({on}) ise "
            f"{there} görünüyor. {fix}"
        )
    elif meeting.chair_absent and case_meeting.acting_chair is not None:
        acting = case_meeting.acting_chair
        chair_row = next((a for a in voting if a.is_chair), None)
        same = chair_row is not None and (
            chair_row.member_user_id == acting.member_user_id
            if chair_row.member_user_id is not None and acting.member_user_id is not None
            else _name_key(chair_row.person_name) == _name_key(acting.member_name)
        )
        if chair_row is not None and not same:
            warnings.append(
                f"Kurula başkanlık eden üye bu tutanakta {chair_row.person_name}; dosyanın "
                f"{which} kaydında ({on}) ise {acting.member_name}. {fix}"
            )
    return warnings


def _bound_meeting_warnings(
    meeting: CouncilMeeting, committee: DisciplineCommittee, voting: list[Any]
) -> list[str]:
    """Dosya görüşme tutanağı ↔ kararların BAĞLI olduğu dosya toplantısı (K9, 15.11.2026).

    Karar tarihi ve EK-1 imza heyeti dosya toplantısı kaydından (`DisciplineDecision.meeting`,
    S8), karar defteri bu tutanaktan basılır. Tutanağın TARİHİ ya da OY HAKKI OLAN
    katılımcıları bağlı toplantıyla uyuşmuyorsa UYARILIR — kayıt engellenmez. Kararı bağsız
    (S8 öncesi) dosyada karşılaştırılacak toplantı yoktur: uyarı da yoktur.

    Dosyanın kararları birden çok toplantıya bağlıysa (çok öğrencili dosya, md. 197 ikinci
    görüşmesi) tutanak, kendi tarihindeki bağlı toplantıyla karşılaştırılır; o tarihte bağlı
    toplantı yoksa tarih uyarısı verilir (katılımcı karşılaştırması yapılmaz). md. 197 ikinci
    görüşmesinde karar TAŞINDIYSA (K10) ilk görüşmenin tutanağı da doğru kayıttır: tutanak,
    kendi tarihindeki İLK toplantıyla (`first_meeting`, canlıysa) karşılaştırılır; ilk toplantı
    kaydı yoksa / silinmişse tutanak tarihi `first_decision_date`'e eşitken tarih uyarısı
    verilmez. Kişi eşleşmesi
    yeter sayı sayımıyla aynıdır (`_roster_index`: personel / öğrenci kimliği, yoksa ad);
    md. 185/6 davetlileri karşılaştırmaya girmez. Dosya toplantısında başkan katılımcı satırı
    değildir ve vekâletsiz kayıtta o günkü başkanın adı saklanmaz: başkan satırı kişi olarak
    KARŞILAŞTIRILMAZ (kurul başkanı yıl içinde değişirse eski tutanaklar yanlış uyarı alırdı);
    "başkan katıldı / katılmadı" durumu ve başkanlık eden kişi `council_chair_warnings` içinde
    aynı günün toplantısıyla ayrıca karşılaştırılır. Tutanak vekâletliyse başkan satırı kurul
    başkanı değil başkanlık eden ÜYEDİR: kişi olarak karşılaştırılır.
    """
    from apps.disiplin.services.committee import meeting_attendees

    case = meeting.discipline_case
    if case is None:
        return []
    rows = list(
        DisciplineDecision.objects.filter(case=case, meeting__isnull=False).values_list(
            "meeting_id", "first_meeting_id", "first_decision_date"
        )
    )
    bound_ids = {row[0] for row in rows}
    bound = list(DisciplineMeeting.objects.filter(pk__in=bound_ids).order_by("meeting_date", "id"))
    if not bound:
        return []
    # K10: kararın iade edilmeden önce görüşüldüğü toplantı(lar) ve ilk karar tarihleri.
    first_ids = {row[1] for row in rows if row[1] is not None} - bound_ids
    first = list(DisciplineMeeting.objects.filter(pk__in=first_ids).order_by("meeting_date", "id"))
    first_dates = {row[2] for row in rows if row[2] is not None}
    fix = (
        "Karar tarihi ve EK-1 imza heyeti dosya toplantısı kaydına, karar defteri bu tutanağa "
        "göre basılır; iki kaydı aynı duruma getirin."
    )
    same_day = [m for m in bound if m.meeting_date == meeting.meeting_date]
    label = "dosyadaki kararların bağlı olduğu"
    if not same_day:
        same_day = [m for m in first if m.meeting_date == meeting.meeting_date]
        label = "dosyadaki kararın ilk görüşüldüğü"
    if not same_day:
        if meeting.meeting_date in first_dates:
            return []
        dates = ", ".join(sorted({f"{m.meeting_date:%d.%m.%Y}" for m in bound}))
        return [
            f"Bu tutanağın tarihi ({meeting.meeting_date:%d.%m.%Y}), dosyadaki kararların bağlı "
            f"olduğu kurul toplantısının tarihiyle ({dates}) uyuşmuyor. {fix}"
        ]
    case_meeting = same_day[-1]
    expected: list[tuple[int | None, int | None, str, str]] = [
        (m.member_user_id, m.member_student_id, _name_key(m.member_name), m.member_name)
        for m in meeting_attendees(case_meeting)
    ]
    # Başkan toplantıya katıldıysa tutanaktaki başkan satırı kişi olarak karşılaştırılmaz.
    chair_is_member = case_meeting.chair_absent or meeting.chair_absent
    compared = voting if chair_is_member else [a for a in voting if not a.is_chair]
    only_here = [
        a.person_name
        for a in compared
        if _roster_index(
            [row[:3] for row in expected],
            user_id=a.member_user_id,
            student_id=a.member_student_id,
            name=a.person_name,
        )
        is None
    ]
    only_there = [
        row[3]
        for row in expected
        if not any(
            _roster_index(
                [row[:3]],
                user_id=a.member_user_id,
                student_id=a.member_student_id,
                name=a.person_name,
            )
            is not None
            for a in voting
        )
    ]
    if not only_here and not only_there:
        return []
    parts = []
    if only_here:
        parts.append(f"tutanakta olup toplantı kaydında olmayan: {', '.join(only_here)}")
    if only_there:
        parts.append(f"toplantı kaydında olup tutanakta olmayan: {', '.join(only_there)}")
    return [
        f"Bu tutanağın oy hakkı olan katılımcıları, {label} kurul "
        f"toplantısı kaydıyla ({case_meeting.meeting_date:%d.%m.%Y}) uyuşmuyor — "
        f"{'; '.join(parts)}. {fix}"
    ]


def _require_quorum(meeting: CouncilMeeting, *, tolerate_chair_skip: bool = False) -> None:
    """md. 191/1 yeter sayısı yoksa ValueError.

    `tolerate_chair_skip` yalnız karara bağlı MEVCUT toplantının düzeltilmesinde verilir (S7):
    yeter sayı eksiği yalnız `chair_skipped` satırlarından (bugünkü başkanla eşleştiği için
    sayılamayan, başkan geçmişi tutulmadığından o günkü durumu belirlenemeyen kayıt)
    kaynaklanıyorsa düzeltme reddedilmez — yoksa o toplantıda hiçbir katılımcı düzeltilemezdi
    (§7.6). Yeni karar (`decide_agenda_item`) için hoşgörü yoktur.
    """
    quorum = meeting_quorum_detail(meeting)
    if quorum is None:
        raise ValueError(
            "Bu ders yılı için Ödül ve Disiplin Kurulu tanımlı değil; toplantı yeter sayısı "
            "denetlenemez (md. 191/1)."
        )
    if (
        tolerate_chair_skip
        and quorum["present"] + len(quorum["chair_skipped"]) >= quorum["required"]
    ):
        return
    if not quorum["ok"]:
        raise ValueError(
            f"Toplantı yeter sayısı yok: kurul {quorum['full']} kişi, en az "
            f"{quorum['required']} oy hakkı olan kurul üyesi katılmalı; bu toplantıda "
            f"{quorum['present']} (md. 191/1)."
        )


def _require_honor_board(meeting: CouncilMeeting) -> None:
    """Onur Kurulu kararı için o ders yılının Onur Kurulu tanımlı olmalıdır (md. 180, 183/b)."""
    if meeting.honor_board_id is not None:
        return
    if not HonorBoard.objects.filter(school_year_id=meeting.school_year_id).exists():
        raise ValueError(
            "Bu ders yılı için Onur Kurulu tanımlı değil; uygun görüş kararı verilemez. Önce "
            "Onur Kurulu sayfasından kurulu (başkan ve üyeler) oluşturun (md. 180, 182)."
        )


_EXPECTED_STATUS = {
    _STAGE_BOARD: (
        HonorCertificateStatus.PROPOSED,
        "Yalnız teklif aşamasındaki belge Onur Kurulu gündemine alınabilir.",
    ),
    _STAGE_COMMITTEE: (
        HonorCertificateStatus.HONOR_BOARD_RECOMMENDED,
        "Yalnız Onur Kurulunun uygun gördüğü teklif Ödül ve Disiplin Kurulu gündemine "
        "alınabilir (md. 183/b).",
    ),
}


@transaction.atomic
def add_agenda_items(
    meeting: CouncilMeeting, *, honor_certificate_ids: list[int]
) -> list[CouncilAgendaItem]:
    """Onur belgesi tekliflerini toplantının gündemine ekler.

    Onur Kurulu toplantısı teklif aşamasındakileri, Ödül ve Disiplin Kurulu
    toplantısı Onur Kurulunca uygun görülenleri alır. Teklif aynı anda yalnız bir
    toplantıda karar bekleyebilir; ders yılı toplantıyla aynı olmalıdır.
    """
    stage = _agenda_stage(meeting)
    ids = list(dict.fromkeys(int(i) for i in honor_certificate_ids))
    if not ids:
        raise ValueError("Gündeme alınacak en az bir teklif seçilmelidir.")
    expected_status, status_message = _EXPECTED_STATUS[stage]
    last = meeting.agenda_items.order_by("-order").first()
    order = (last.order if last else 0) + 1
    created: list[CouncilAgendaItem] = []
    for certificate_id in ids:
        certificate = (
            HonorCertificate.objects.select_related("student").filter(pk=certificate_id).first()
        )
        if certificate is None:
            raise ValueError("Onur belgesi teklifi bulunamadı.")
        if certificate.school_year_id != meeting.school_year_id:
            raise ValueError("Teklif ile toplantı aynı ders yılına ait olmalıdır.")
        if certificate.status != expected_status:
            raise ValueError(f"{certificate.student.full_name}: {status_message}")
        if CouncilAgendaItem.objects.filter(
            honor_certificate=certificate, outcome=AgendaItemOutcome.PENDING
        ).exists():
            raise ValueError(
                f"{certificate.student.full_name}: teklif başka bir toplantının gündeminde "
                "karar bekliyor."
            )
        if meeting.agenda_items.filter(honor_certificate=certificate).exists():
            raise ValueError(
                f"{certificate.student.full_name}: teklif bu toplantının gündeminde zaten var."
            )
        item = CouncilAgendaItem(
            meeting=meeting,
            order=order,
            item_type=AgendaItemType.HONOR_PROPOSAL,
            honor_certificate=certificate,
        )
        item.save()
        created.append(item)
        order += 1
    return created


@transaction.atomic
def remove_agenda_item(item: CouncilAgendaItem) -> None:
    """Karar bekleyen maddeyi gündemden çıkarır (soft-delete; teklif başka toplantıya alınabilir)."""
    if item.outcome != AgendaItemOutcome.PENDING:
        raise ValueError(
            "Karara bağlanmış madde gündemden çıkarılamaz; önce teklifin son adımını geri alın."
        )
    item.delete()


@transaction.atomic
def decide_agenda_item(
    item: CouncilAgendaItem,
    *,
    outcome: str,
    decision_text: str = "",
    decision_basis: str = CouncilDecisionBasis.UNANIMITY,
    dissent_note: str = "",
) -> CouncilAgendaItem:
    """Gündem maddesini toplantıda karara bağlar ve teklifin durumunu ilerletir.

    Onur Kurulu: olumlu = uygun görüş (md. 183/b), olumsuz = uygun görmeme.
    Ödül ve Disiplin Kurulu: olumlu = kabul (md. 161/1), olumsuz = ret; toplantı
    yeter sayısı (md. 191/1) yoksa karar verilemez. Olumsuz kararda gerekçe
    zorunludur (ödül-disiplin kurulunda md. 196/1). Karar tarihi toplantı tarihidir; tarihi gelmemiş
    (ileri tarihe planlanmış) toplantıda karar verilemez.
    """
    from apps.disiplin.services.honors import (
        apply_committee_decision,
        apply_honor_board_decision,
    )

    if item.outcome != AgendaItemOutcome.PENDING:
        raise ValueError(
            "Bu madde zaten karara bağlandı; değiştirmek için teklifin son adımını geri alın."
        )
    if outcome not in (AgendaItemOutcome.FAVORABLE, AgendaItemOutcome.UNFAVORABLE):
        raise ValueError("Geçersiz karar.")
    if decision_basis not in CouncilDecisionBasis.values:
        raise ValueError("Geçersiz karar esası.")
    certificate = item.honor_certificate
    if certificate is None:
        raise ValueError("Gündem maddesine bağlı teklif bulunamadı.")
    meeting = item.meeting
    assert_not_future(
        meeting.meeting_date,
        "Toplantı tarihi",
        message=(
            f"Toplantı tarihi ({meeting.meeting_date:%d.%m.%Y}) henüz gelmedi; yapılmamış "
            "toplantının kararı kaydedilemez. Toplantı yapıldıysa önce toplantı tarihini "
            "düzeltin."
        ),
    )
    favorable = outcome == AgendaItemOutcome.FAVORABLE
    reason = decision_text.strip()
    if _agenda_stage(meeting) == _STAGE_COMMITTEE:
        _require_quorum(meeting)
        apply_committee_decision(certificate, meeting=meeting, favorable=favorable, reason=reason)
    else:
        _require_honor_board(meeting)
        apply_honor_board_decision(certificate, meeting=meeting, favorable=favorable, reason=reason)
    item.outcome = outcome
    item.decision_text = reason
    item.decision_basis = decision_basis
    item.dissent_note = dissent_note.strip()
    item.save(
        update_fields=["outcome", "decision_text", "decision_basis", "dissent_note", "updated_at"]
    )
    return item


def prefill_attendees(
    council_type: str,
    honor_meeting_kind: str = HonorMeetingKind.BOARD,
) -> list[dict[str, Any]]:
    """Form ön-doldurma: aktif kurulun üyelerini katılımcı taslağına çevirir.

    DISCIPLINE: aktif disiplin kurulu başkanı (md. 188) + asıl üyeler; HONOR:
    aktif onur kurulu başkanı (md. 182) + asıl öğrenci üyeler. Kullanıcı listeyi
    düzenleyebilir (davetli ekleme, çıkarma).
    """
    from apps.disiplin.selectors import (
        get_active_committee,
        get_active_honor_board,
        honor_general_assembly_members,
    )
    from apps.okul import selectors as school_selectors

    out: list[dict[str, Any]] = []
    order = 0

    def _add(
        name: str,
        title: str,
        *,
        is_chair: bool,
        user_id: int | None = None,
        student_id: int | None = None,
    ) -> None:
        nonlocal order
        out.append(
            {
                "person_name": name,
                "title": title,
                "attendee_role": CouncilAttendeeRole.VOTING_MEMBER,
                "is_chair": is_chair,
                "member_user_id": user_id,
                "member_student_id": student_id,
                "order": order,
            }
        )
        order += 1

    if council_type == CouncilType.DISCIPLINE:
        committee = get_active_committee()
        if committee is not None:
            _add(
                committee.chair.full_name,
                CHAIR_TITLE,
                is_chair=True,
                user_id=committee.chair_id,
            )
            for cm in committee.members.filter(is_substitute=False):
                _add(
                    cm.member_name or str(cm.pk),
                    cm.title or cm.get_member_type_display(),
                    is_chair=False,
                    user_id=cm.member_user_id,
                    student_id=cm.member_student_id,
                )
    elif council_type == CouncilType.HONOR:
        board = get_active_honor_board()
        if board is not None:
            _add(
                board.chair.full_name,
                "Onur Kurulu Başkanı",
                is_chair=True,
                user_id=board.chair_id,
            )
            if honor_meeting_kind == HonorMeetingKind.GENERAL_ASSEMBLY:
                year = school_selectors.active_school_year()
                members = (
                    honor_general_assembly_members(
                        school_year_id=year.pk,
                        active_only=True,
                    )
                    if year is not None
                    else []
                )
                for member in members:
                    _add(
                        member.member_name,
                        f"{member.class_level}/{member.class_section} temsilcisi",
                        is_chair=False,
                        student_id=member.member_student_id,
                    )
            else:
                for hm in board.members.filter(
                    is_substitute=False,
                    effective_until__isnull=True,
                ):
                    _add(
                        hm.member_name or str(hm.pk),
                        hm.title or ("İkinci Başkan" if hm.is_second_chair else "Üye"),
                        is_chair=False,
                        student_id=hm.member_student_id,
                    )

    return out
