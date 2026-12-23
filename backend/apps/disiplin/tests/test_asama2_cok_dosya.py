"""Kurul işleyişi Aşama 2 (kullanıcı kararı, 23.12.2026): bir oturumda birden çok disiplin dosyası.

Toplantı bir kez kaydedilir (karar defteri oturumu), dosya başına tutanak ayrı basılır; eski
kayıtlar dönüştürülmez. Adlar uydurmadır.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from django.template.loader import render_to_string
from rest_framework.test import APIClient

from apps.disiplin import documents as doc_engine
from apps.disiplin import selectors, services
from apps.disiplin.models import (
    CouncilMeeting,
    DisciplineCase,
    DisciplineDecision,
    DisciplineMeeting,
    PenaltyType,
)
from apps.disiplin.services import council_cases
from apps.disiplin.services.committee import (
    case_meeting_quorum,
    meeting_attendees,
)
from apps.disiplin.tests.factories import PersonnelFactory, legacy_decision
from apps.disiplin.tests.test_s7_vekalet import _Kurul

pytestmark = pytest.mark.django_db

T1 = date(2026, 5, 22)
T2 = date(2026, 5, 27)
_MINUTES = "disiplin/documents/council_meeting_minutes.html"


@pytest.fixture
def kurul() -> _Kurul:
    return _Kurul()


def _session(
    kurul: _Kurul, *, on: date = T1, extra: list[dict[str, Any]] | None = None, **kwargs: Any
) -> CouncilMeeting:
    """Başkan + iki asıl öğretmen + asıl veli katılmış oturum (tam sayı 4)."""
    rows = [
        kurul.chair_row(),
        kurul.row(kurul.t1),
        kurul.row(kurul.t2),
        kurul.row(kurul.parent),
        *(extra or []),
    ]
    session: CouncilMeeting = services.create_council_meeting(
        school_year_id=kurul.year.pk,
        council_type="DISCIPLINE",
        meeting_date=on,
        attendees=rows,
        **kwargs,
    )
    return session


def _decide(meeting: DisciplineMeeting, *, no: str = "2026/1", **kwargs: Any) -> DisciplineDecision:
    case = meeting.case
    link = case.case_students.first()
    assert link is not None
    decision: DisciplineDecision = services.record_decision(
        case,
        student_id=link.student_id,
        penalty_type=kwargs.pop("penalty_type", PenaltyType.REPRIMAND),
        meeting=meeting,
        decision_no=no,
        penalty_detail=kwargs.pop("penalty_detail", "Kavgaya karışmak."),
        **kwargs,
    )
    return decision


def _names(meeting: DisciplineMeeting) -> set[str]:
    return {m.member_name for m in meeting_attendees(meeting)}


def _html(meeting: DisciplineMeeting) -> str:
    meeting.refresh_from_db()
    context = doc_engine.case_session_minutes_context(meeting)
    return " ".join(render_to_string(_MINUTES, context).split())


# ---------------------------------------------------------------- oturumda çok dosya
def test_bir_oturumda_iki_dosya_gorusulur_ve_karara_baglanir(kurul: _Kurul) -> None:
    first, second = kurul.case(), kurul.case()
    session = _session(kurul, case_ids=[first.pk, second.pk])

    linked = council_cases.linked_case_meetings(session)
    assert [m.case_id for m in linked] == [first.pk, second.pk]
    for meeting in linked:
        assert meeting.meeting_date == T1
        assert case_meeting_quorum(meeting) == {
            "full": 4,
            "required": 3,
            "present": 4,
            "ok": True,
        }
    a, b = _decide(linked[0]), _decide(linked[1], no="2026/2")
    assert a.decision_date == b.decision_date == T1
    # Karar defterinde TEK toplantı numarası kullanıldı.
    assert CouncilMeeting.objects.count() == 1


def test_ayni_dosya_oturuma_iki_kez_alinmaz(kurul: _Kurul) -> None:
    case = kurul.case()
    session = _session(kurul, case_ids=[case.pk])
    with pytest.raises(ValueError, match="gündeminde zaten var"):
        council_cases.add_case_to_session(session, case)


def test_sevksiz_dosya_gundeme_alinmaz_ve_toplanti_acilmaz(kurul: _Kurul) -> None:
    from apps.disiplin.tests.factories import StudentFactory

    case = services.create_case(
        petition_date=date(2026, 5, 18),
        petitioner_name="İdare",
        petitioner_role="IDARE",
        summary="Uydurma.",
        student_ids=[StudentFactory().pk],
    )
    with pytest.raises(ValueError, match=f"{case.case_no} sayılı dosya gündeme alınamadı"):
        _session(kurul, case_ids=[case.pk])
    assert not CouncilMeeting.objects.exists()


# ---------------------------------------------------------------- md. 191/2
def test_sikayetci_uye_yalniz_kendi_dosyasinda_katilamaz_yerine_yedek(kurul: _Kurul) -> None:
    own = kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    other = kurul.case()
    session = _session(kurul)

    preview = council_cases.case_attendance_preview(session, own)
    assert [r["member_name"] for r in preview["excluded"]] == [kurul.t1.member_name]
    assert [r["member_id"] for r in preview["substitutes"]] == [kurul.sub.pk]

    m_own = council_cases.add_case_to_session(session, own, substitute_member_ids=[kurul.sub.pk])
    m_other = council_cases.add_case_to_session(session, other)
    assert _names(m_own) == {
        kurul.t2.member_name,
        kurul.parent.member_name,
        kurul.sub.member_name,
    }
    assert _names(m_other) == {
        kurul.t1.member_name,
        kurul.t2.member_name,
        kurul.parent.member_name,
    }


def test_dosyaya_ozgu_cagrilan_yalniz_yedek_uye_olabilir(kurul: _Kurul) -> None:
    session = _session(kurul)
    with pytest.raises(ValueError, match="yedek üyesi olmalıdır"):
        council_cases.add_case_to_session(
            session, kurul.case(), substitute_member_ids=[kurul.t1.pk]
        )


def test_sikayetci_baskan_yalniz_o_dosyada_vekaletle(kurul: _Kurul) -> None:
    own, other = kurul.case(petitioner_user_id=kurul.chair.pk), kurul.case()
    session = _session(kurul)
    preview = council_cases.case_attendance_preview(session, own)
    assert preview["acting_chair_needed"] is True
    with pytest.raises(ValueError, match="başkanlık eden"):
        council_cases.add_case_to_session(session, own)

    m_own = council_cases.add_case_to_session(session, own, acting_chair_member_id=kurul.t1.pk)
    m_other = council_cases.add_case_to_session(session, other)
    assert m_own.chair_absent and m_own.acting_chair_id == kurul.t1.pk
    assert m_own.absent_chair_name == kurul.chair.full_name
    assert not m_other.chair_absent
    session.refresh_from_db()
    assert not session.chair_absent


def test_baskansiz_oturumda_baskanlik_eden_dosyaya_tasinir(kurul: _Kurul) -> None:
    session: CouncilMeeting = services.create_council_meeting(
        school_year_id=kurul.year.pk,
        council_type="DISCIPLINE",
        meeting_date=T1,
        attendees=[
            kurul.row(kurul.t1, chair=True),
            kurul.row(kurul.t2),
            kurul.row(kurul.parent),
            kurul.row(kurul.sub),
        ],
        chair_absent=True,
    )
    meeting = council_cases.add_case_to_session(session, kurul.case())
    assert meeting.chair_absent and meeting.acting_chair_id == kurul.t1.pk


def test_yeter_sayi_dosya_basina_aranir(kurul: _Kurul) -> None:
    """Oturum 3/4 ile yeterli; şikâyetçi üye çıkınca o dosyada 2 kalır (md. 191/1)."""
    own = kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    session: CouncilMeeting = services.create_council_meeting(
        school_year_id=kurul.year.pk,
        council_type="DISCIPLINE",
        meeting_date=T1,
        attendees=[kurul.chair_row(), kurul.row(kurul.t1), kurul.row(kurul.t2)],
    )
    with pytest.raises(ValueError, match="yeter sayı"):
        council_cases.add_case_to_session(session, own)
    council_cases.add_case_to_session(session, own, substitute_member_ids=[kurul.sub.pk])


# ---------------------------------------------------------------- oturum düzeltilince
def test_oturum_katilimcisi_degisince_dosyalar_esitlenir_yedek_korunur(kurul: _Kurul) -> None:
    own = kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    session = _session(kurul)
    meeting = council_cases.add_case_to_session(session, own, substitute_member_ids=[kurul.sub.pk])
    _decide(meeting)
    # Veli üye aslında katılmamış: karar bağlı olsa da düzeltilebilir (yeter sayı sürüyor).
    services.update_council_meeting(
        session,
        attendees=[kurul.chair_row(), kurul.row(kurul.t1), kurul.row(kurul.t2)],
    )
    assert _names(meeting) == {kurul.t2.member_name, kurul.sub.member_name}


def test_oturum_duzeltmesi_dosyanin_yeter_sayisini_bozamaz(kurul: _Kurul) -> None:
    own = kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    session = _session(kurul)
    meeting = council_cases.add_case_to_session(session, own)  # başkan + t2 + veli = 3
    with pytest.raises(ValueError, match=f"{own.case_no} sayılı dosya için yeter sayı bozulur"):
        services.update_council_meeting(
            session,
            attendees=[kurul.chair_row(), kurul.row(kurul.t1), kurul.row(kurul.t2)],
        )
    assert _names(meeting) == {kurul.t2.member_name, kurul.parent.member_name}
    assert session.attendees.count() == 4  # hiçbir şey yarım yazılmadı


def test_kuruldan_cikarilan_uye_duzeltmede_kaybolmaz_ve_cakismaz(kurul: _Kurul) -> None:
    session = _session(kurul)
    meeting = council_cases.add_case_to_session(
        session, kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    )
    services.remove_committee_member(kurul.t2)
    council_cases.update_case_attendance(meeting, substitute_member_ids=[kurul.sub.pk])
    assert _names(meeting) == {
        kurul.t2.member_name,
        kurul.parent.member_name,
        kurul.sub.member_name,
    }


def test_tarih_karardan_once_duzeltilir_sonra_kilitlenir(kurul: _Kurul) -> None:
    case = kurul.case()
    session = _session(kurul, case_ids=[case.pk])
    with pytest.raises(ValueError, match="bundan önce olamaz"):
        services.update_council_meeting(session, meeting_date=date(2026, 5, 18))
    session.refresh_from_db()
    services.update_council_meeting(session, meeting_date=T2)
    meeting = council_cases.linked_case_meetings(session)[0]
    assert meeting.meeting_date == T2
    _decide(meeting)
    with pytest.raises(ValueError, match="tarihi değiştirilemez"):
        services.update_council_meeting(session, meeting_date=T1)


def test_tarihi_duzeltilen_oturumun_silinmis_karari_eski_tarihle_geri_gelmez(
    kurul: _Kurul,
) -> None:
    session = _session(kurul, case_ids=[kurul.case().pk])
    decision = _decide(council_cases.linked_case_meetings(session)[0])
    services.delete_decision(decision)
    services.update_council_meeting(session, meeting_date=T2)
    deleted = DisciplineDecision.all_objects.get(pk=decision.pk)
    with pytest.raises(ValueError, match="olarak düzeltilmiş"):
        services.restore_decision(deleted)


def test_kapali_dosyanin_katilimi_oturumdan_degismez(kurul: _Kurul) -> None:
    from django.utils import timezone

    case = kurul.case()
    session = _session(kurul, case_ids=[case.pk])
    DisciplineCase.objects.filter(pk=case.pk).update(closed_at=timezone.now())
    with pytest.raises(ValueError, match="kapalı"):
        services.update_council_meeting(
            session, attendees=[kurul.chair_row(), kurul.row(kurul.t1), kurul.row(kurul.t2)]
        )
    # Katılımı etkilemeyen düzeltme (davetli eklemek) kilitlenmez (§7.6).
    invitee = {"person_name": "REHBER ÖRNEK", "attendee_role": "NON_VOTING_INVITEE"}
    services.update_council_meeting(
        session,
        attendees=[
            kurul.chair_row(),
            kurul.row(kurul.t1),
            kurul.row(kurul.t2),
            kurul.row(kurul.parent),
            invitee,
        ],
    )


# ---------------------------------------------------------------- silme
def test_karar_verilmis_dosyasi_olan_oturum_silinmez(kurul: _Kurul) -> None:
    session = _session(kurul, case_ids=[kurul.case().pk])
    decision = _decide(council_cases.linked_case_meetings(session)[0])
    with pytest.raises(ValueError, match="toplantı silinemez"):
        services.delete_council_meeting(session)
    services.delete_decision(decision)
    services.delete_council_meeting(session)
    assert not DisciplineMeeting.objects.exists()


# ---------------------------------------------------------------- tutanak (dosya başına)
def test_tutanak_dosya_basina_ayri_oteki_dosyanin_ogrencisi_gorunmez(kurul: _Kurul) -> None:
    own = kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    other = kurul.case()
    session = _session(kurul)
    m_own = council_cases.add_case_to_session(session, own, substitute_member_ids=[kurul.sub.pk])
    m_other = council_cases.add_case_to_session(session, other)
    d_own, d_other = _decide(m_own), _decide(m_other, no="2026/2")
    council_cases.update_case_attendance(
        m_own, decision_basis="MAJORITY", dissent_note="ILGAZ ŞAHİN: ceza ağır."
    )

    html = _html(m_own)
    assert session.meeting_no_display in html and own.case_no in html
    assert d_own.student.full_name in html
    assert d_other.student.full_name not in html and other.case_no not in html
    assert kurul.sub.member_name in html and kurul.t1.member_name not in html
    assert "oy çoğunluğu" in html and "ceza ağır." in html
    html = _html(m_other)
    assert kurul.t1.member_name in html and kurul.sub.member_name not in html
    assert "oy birliği" in html and "ceza ağır." not in html


def test_tutanak_vekaletli_dosyada_baskanlik_edeni_basar(kurul: _Kurul) -> None:
    own = kurul.case(petitioner_user_id=kurul.chair.pk)
    session = _session(kurul)
    meeting = council_cases.add_case_to_session(session, own, acting_chair_member_id=kurul.t1.pk)
    _decide(meeting)
    html = _html(meeting)
    assert f"Kurul başkanı {kurul.chair.full_name} toplantıya katılmamış" in html
    assert "(Başkan)" not in html
    assert doc_engine.ACTING_CHAIR_ROLE in html


def test_kararsiz_dosyanin_tutanagi_basilmaz(kurul: _Kurul) -> None:
    session = _session(kurul, case_ids=[kurul.case().pk])
    with pytest.raises(ValueError, match="kayıtlı karar yok"):
        doc_engine.render_case_session_minutes(council_cases.linked_case_meetings(session)[0])


def test_md197_her_gorusmenin_tutanagi_kendi_kararini_basar(kurul: _Kurul) -> None:
    case = kurul.case()
    first = council_cases.add_case_to_session(_session(kurul), case)
    decision = _decide(first, no="2026/1", penalty_type=PenaltyType.REPRIMAND)
    services.record_principal_review(
        decision, action="RETURN", reason="Yeniden görüşülsün.", decided_on=date(2026, 5, 25)
    )
    assert [c.pk for c, _on in selectors.cases_awaiting_committee()] == [case.pk]
    second = council_cases.add_case_to_session(_session(kurul, on=T2), case)
    decision.refresh_from_db()
    services.set_decision_approval(decision, approval_status="PENDING")
    services.update_decision(
        decision,
        penalty_type=PenaltyType.NO_PENALTY,
        meeting=second,
        decision_no="2026/9",
        penalty_detail="İkinci görüşme gerekçesi.",
    )
    one, two = _html(first), _html(second)
    assert "2026/1" in one and "Kınama" in one and "22.05.2026" in one
    assert "2026/9" not in one and "İkinci görüşme gerekçesi." not in one
    assert "2026/9" in two and "2026/1<" not in two and "27.05.2026" in two


def test_tutanak_pdf_uretilir(kurul: _Kurul) -> None:
    session = _session(kurul, case_ids=[kurul.case().pk])
    meeting = council_cases.linked_case_meetings(session)[0]
    _decide(meeting)
    meeting.refresh_from_db()
    assert doc_engine.render_case_session_minutes(meeting).startswith(b"%PDF")


# ---------------------------------------------------------------- tek kayıt, iki kapı
def test_dosyadan_acilan_toplanti_karar_defterine_de_yazilir(kurul: _Kurul) -> None:
    case = kurul.case()
    meeting = council_cases.record_case_session(
        case, meeting_date=T1, attendee_member_ids=[kurul.t1.pk, kurul.t2.pk]
    )
    session = meeting.council_meeting
    assert session is not None and session.meeting_no == 1
    chair = session.attendees.get(is_chair=True)
    assert chair.person_name == kurul.chair.full_name
    assert {m.pk for m in council_cases.session_members(session)} == {kurul.t1.pk, kurul.t2.pk}


def test_ayni_gun_ikinci_toplanti_acilmaz_gundeme_yonlendirilir(kurul: _Kurul) -> None:
    session = _session(kurul)
    case = kurul.case()
    with pytest.raises(ValueError, match=session.meeting_no_display):
        council_cases.record_case_session(
            case, meeting_date=T1, attendee_member_ids=[kurul.t1.pk, kurul.t2.pk]
        )
    assert not case.meetings.exists()


def test_dosyadan_silinen_tek_dosyali_toplanti_defterden_de_silinir(kurul: _Kurul) -> None:
    meeting = council_cases.record_case_session(
        kurul.case(), meeting_date=T1, attendee_member_ids=[kurul.t1.pk, kurul.t2.pk]
    )
    council_cases.remove_case_from_session(meeting, drop_empty=True)
    assert not CouncilMeeting.objects.exists()


def test_dosyadan_silmede_baska_dosyasi_olan_oturum_kalir(kurul: _Kurul) -> None:
    first, second = kurul.case(), kurul.case()
    session = _session(kurul, case_ids=[first.pk, second.pk])
    council_cases.remove_case_from_session(
        council_cases.linked_case_meetings(session)[0], drop_empty=True
    )
    assert [m.case_id for m in council_cases.linked_case_meetings(session)] == [second.pk]


def test_gecen_yila_dusen_tarih_eskisi_gibi_oturumsuz_kaydedilir(kurul: _Kurul) -> None:
    case = kurul.case()
    year = kurul.year
    type(year).objects.filter(pk=year.pk).update(start_date=date(2026, 5, 25))
    meeting = council_cases.record_case_session(
        case, meeting_date=T1, attendee_member_ids=[kurul.t1.pk, kurul.t2.pk]
    )
    assert meeting.council_meeting_id is None


# ---------------------------------------------------------------- eski kayıtlar
def test_eski_kararli_dosyada_eski_tutanak_yolu_acik_yenisinde_kapali(kurul: _Kurul) -> None:
    old, new = kurul.case(), kurul.case()
    link = old.case_students.first()
    assert link is not None
    legacy_decision(
        old, decision_date=T1, student_id=link.student_id, penalty_type=PenaltyType.REPRIMAND
    )
    _decide(council_cases.add_case_to_session(_session(kurul), new))
    assert [c.pk for c in selectors.committee_cases_for_minutes()] == [old.pk]
    with pytest.raises(ValueError, match="ayrı tutanak açılmaz"):
        _session(kurul, on=T2, minutes_type="CASE_REVIEW", discipline_case_id=new.pk)
    _session(kurul, on=T2, minutes_type="CASE_REVIEW", discipline_case_id=old.pk)


def test_bekleyen_dosyalar_karardan_sonra_listeden_duser(kurul: _Kurul) -> None:
    case = kurul.case()
    assert [c.pk for c, _on in selectors.cases_awaiting_committee()] == [case.pk]
    _decide(council_cases.add_case_to_session(_session(kurul), case))
    assert selectors.cases_awaiting_committee() == []


# ---------------------------------------------------------------- API
def test_api_oturum_dosya_akisi(kurul: _Kurul) -> None:
    client = APIClient()
    own = kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    session = _session(kurul)
    base = f"/api/v1/council/meetings/{session.pk}"

    waiting = client.get("/api/v1/council/meetings/awaiting-cases/").json()
    assert [w["case_no"] for w in waiting] == [own.case_no]
    assert waiting[0]["referred_on"] == "2026-05-19" and waiting[0]["decision_deadline"]
    preview = client.get(f"{base}/case-preview/", {"case": own.pk}).json()
    assert [r["member_name"] for r in preview["excluded"]] == [kurul.t1.member_name]

    body = client.post(f"{base}/cases/", {"case": own.pk}, format="json").json()
    item = body["case_items"][0]
    assert item["case_no"] == own.case_no
    assert item["excluded_names"] == [kurul.t1.member_name]
    assert [s["decision"] for s in item["students"]] == ["NONE"]
    assert item["has_minutes"] is False
    url = f"{base}/cases/{item['id']}"
    assert client.get(f"{url}/minutes/").status_code == 400

    body = client.patch(f"{url}/", {"substitute_member_ids": [kurul.sub.pk]}, format="json").json()
    assert body["case_items"][0]["substitute_ids"] == [kurul.sub.pk]
    _decide(DisciplineMeeting.objects.get(pk=item["id"]))
    response = client.get(f"{url}/minutes/")
    assert response.status_code == 200 and response["Content-Type"] == "application/pdf"
    assert client.delete(f"{url}/").status_code == 400  # karar bağlı
    assert client.get(f"{base}/cases/999999/minutes/").status_code == 404


def test_api_dosya_kapisi_oturuma_katilir(kurul: _Kurul) -> None:
    client = APIClient()
    case = kurul.case()
    session = _session(kurul)
    url = f"/api/v1/discipline/cases/{case.pk}/meeting/"
    body = client.post(url, {"council_meeting": session.pk}, format="json").json()
    assert body["council_meeting_no"] == session.meeting_no_display
    assert client.delete(f"{url}{body['id']}/").status_code == 204
    # Kullanıcının kurul sayfasından açtığı oturum, içi boşsa dosyadan silmeyle kalkar.
    assert not CouncilMeeting.objects.exists()


# ---------------------------------------------------------------- bağımsız denetim (23.12.2026)
def _rows(kurul: _Kurul, *members: Any) -> list[dict[str, Any]]:
    return [kurul.chair_row(), *(kurul.row(m) for m in members)]


def test_baskan_degisince_ilgisiz_duzeltme_vekaleti_silmez(kurul: _Kurul) -> None:
    own = kurul.case(petitioner_user_id=kurul.chair.pk)
    old_name = kurul.chair.full_name
    session = _session(kurul)
    meeting = council_cases.add_case_to_session(session, own, acting_chair_member_id=kurul.t1.pk)
    _decide(meeting)
    services.set_committee_chair(kurul.committee, chair_id=PersonnelFactory().pk)
    council_cases.update_case_attendance(meeting, decision_basis="MAJORITY")
    invitee = {"person_name": "REHBER ÖRNEK", "attendee_role": "NON_VOTING_INVITEE"}
    services.update_council_meeting(
        session, attendees=[*_rows(kurul, kurul.t1, kurul.t2, kurul.parent), invitee]
    )
    meeting = council_cases.linked_case_meetings(session)[0]
    assert meeting.chair_absent and meeting.acting_chair_id == kurul.t1.pk
    assert meeting.absent_chair_name == old_name


def test_yedek_asil_uye_yapilinca_iki_kez_sayilmaz(kurul: _Kurul) -> None:
    session = _session(kurul)
    services.update_council_meeting(session, attendees=_rows(kurul, kurul.t1, kurul.t2, kurul.sub))
    meeting = council_cases.add_case_to_session(session, kurul.case())
    services.remove_committee_member(kurul.sub)
    services.remove_committee_member(kurul.parent)
    services.add_committee_member(
        kurul.committee, member_type="TEACHER", person_id=kurul.sub.member_user_id
    )
    services.update_council_meeting(session, attendees=_rows(kurul, kurul.t2, kurul.sub))
    assert sorted(m.member_name for m in meeting_attendees(meeting)) == sorted(
        [kurul.t2.member_name, kurul.sub.member_name]
    )


def test_dosyadan_acilan_oturumda_yedek_dosyaya_ozgu_kalir(kurul: _Kurul) -> None:
    own, other = kurul.case(petitioner_user_id=kurul.t1.member_user_id), kurul.case()
    m_own = council_cases.record_case_session(
        own, meeting_date=T1, attendee_member_ids=[kurul.t2.pk, kurul.sub.pk]
    )
    _decide(m_own)
    session = m_own.council_meeting
    assert session is not None
    m_other = council_cases.add_case_to_session(session, other)
    services.update_council_meeting(session, attendees=_rows(kurul, kurul.t1, kurul.t2))
    assert _names(m_own) == {kurul.t2.member_name, kurul.sub.member_name}
    assert _names(m_other) == {kurul.t1.member_name, kurul.t2.member_name}


def test_md197_ilk_gorusmesi_gundemden_cikarilmaz(kurul: _Kurul) -> None:
    case = kurul.case()
    first = council_cases.add_case_to_session(_session(kurul), case)
    decision = _decide(first)
    services.record_principal_review(
        decision, action="RETURN", reason="Yeniden görüşülsün.", decided_on=date(2026, 5, 25)
    )
    second = council_cases.add_case_to_session(_session(kurul, on=T2), case)
    url = f"/api/v1/council/meetings/{second.council_meeting_id}/"
    (item,) = APIClient().get(url).json()["case_items"]
    assert [s["decision"] for s in item["students"]] == ["RETURNED"]
    decision.refresh_from_db()
    services.set_decision_approval(decision, approval_status="PENDING")
    services.update_decision(decision, penalty_type=PenaltyType.REPRIMAND, meeting=second)
    with pytest.raises(ValueError, match="ilk görüşmesidir"):
        council_cases.remove_case_from_session(first, drop_empty=True)
    assert CouncilMeeting.objects.count() == 2
    # Silinen karar: ilk oturumun tarihi düzeltildiyse iki tarih çelişmesin.
    decision.refresh_from_db()
    services.delete_decision(decision)
    assert first.council_meeting is not None
    services.update_council_meeting(first.council_meeting, meeting_date=date(2026, 5, 21))
    with pytest.raises(ValueError, match="ilk görüşüldüğü toplantının tarihi"):
        services.restore_decision(DisciplineDecision.all_objects.get(pk=decision.pk))


def test_yeniden_eklenen_uye_duzenlemeyi_kilitlemez(kurul: _Kurul) -> None:
    session = _session(kurul)
    meeting = council_cases.add_case_to_session(session, kurul.case())
    services.remove_committee_member(kurul.t2)
    services.add_committee_member(
        kurul.committee, member_type="TEACHER", person_id=kurul.t2.member_user_id
    )
    url = f"/api/v1/council/meetings/{session.pk}/"
    (item,) = APIClient().get(url).json()["case_items"]
    assert item["substitute_ids"] == [] and item["excluded_names"] == []
    council_cases.update_case_attendance(
        meeting, substitute_member_ids=item["substitute_ids"], dissent_note="Karşı."
    )
    assert len(meeting_attendees(meeting)) == 3


def test_oturum_sonradan_vekalete_cevrilir_ve_yol_soylenir(kurul: _Kurul) -> None:
    """Dosyada t1 şikâyetçi; oturuma t1, dosyaya t2 başkanlık etti."""
    own = kurul.case(petitioner_user_id=kurul.t1.member_user_id)
    session = _session(kurul)
    meeting = council_cases.add_case_to_session(session, own, substitute_member_ids=[kurul.sub.pk])
    _decide(meeting)

    def rows(chair: Any) -> list[dict[str, Any]]:
        return [kurul.row(m, chair=m is chair) for m in (kurul.t1, kurul.t2, kurul.parent)]

    with pytest.raises(ValueError, match="başkanlık eden üye seçilemez"):
        council_cases.update_case_attendance(meeting, acting_chair_member_id=kurul.t2.pk)
    with pytest.raises(ValueError, match="ilk seçtiğiniz üye"):
        services.update_council_meeting(session, attendees=rows(kurul.t1), chair_absent=True)
    session.refresh_from_db()
    services.update_council_meeting(session, attendees=rows(kurul.t2), chair_absent=True)
    services.update_council_meeting(session, attendees=rows(kurul.t1))
    meeting = council_cases.linked_case_meetings(session)[0]
    assert meeting.chair_absent and meeting.acting_chair_id == kurul.t2.pk


def test_dosyada_kurul_tam_sayisi_asilamaz(kurul: _Kurul) -> None:
    session, case = _session(kurul), kurul.case()
    with pytest.raises(ValueError, match="tam sayısını"):
        council_cases.add_case_to_session(session, case, substitute_member_ids=[kurul.sub.pk])
    meeting = council_cases.add_case_to_session(session, case)
    with pytest.raises(ValueError, match="tam sayısını"):
        council_cases.update_case_attendance(meeting, substitute_member_ids=[kurul.sub.pk])
    assert len(meeting_attendees(meeting)) == 3


def test_davetli_cok_dosyali_oturumda_dosya_tutanagina_basilmaz(kurul: _Kurul) -> None:
    invitee = {"person_name": "VELİ ÖRNEK", "attendee_role": "NON_VOTING_INVITEE"}
    session = _session(kurul, extra=[invitee])
    first = council_cases.add_case_to_session(session, kurul.case())
    _decide(first)
    assert "VELİ ÖRNEK" in _html(first)
    council_cases.add_case_to_session(session, kurul.case())
    assert "VELİ ÖRNEK" not in _html(first)
