"""`disiplin` DRF serializer'ları — doğrulama burada, yazma serviste.

OYS `ogrenci_isleri/serializers/` paketinin disiplin yüzeyinden UYARLANDI:
alan adları model alanlarını izler (FE api.ts eşlemesi F4'te bu yüzeye göre
güncellenir); rol/yetki alanları ve `performed_by` türevleri yok.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers

from apps.disiplin.models import (
    AGENDA_OUTCOME_LABELS,
    CouncilAgendaItem,
    CouncilMeeting,
    CouncilMeetingAttendee,
    DecisionApprovalStatus,
    DisciplineAppeal,
    DisciplineAttachment,
    DisciplineCase,
    DisciplineCommittee,
    DisciplineCommitteeMember,
    DisciplineDeadlineExtension,
    DisciplineDecision,
    DisciplineDecisionType,
    DisciplineEvent,
    DisciplineMeeting,
    DisciplineParticipant,
    DisciplinePrecaution,
    DisciplineWarning,
    GeneratedDocument,
    HonorBoard,
    HonorBoardMember,
    HonorCertificate,
    HonorCertificateEvent,
    HonorGeneralAssemblyMember,
)


class DecisionTypeSerializer(serializers.ModelSerializer[DisciplineDecisionType]):
    class Meta:
        model = DisciplineDecisionType
        fields = ["id", "code", "name", "description", "is_active", "sort_order"]


class EventSerializer(serializers.ModelSerializer[DisciplineEvent]):
    stage_display = serializers.CharField(source="get_stage_display", read_only=True)
    committee_decision_type_name = serializers.CharField(
        source="committee_decision_type.name", read_only=True, default=None
    )

    class Meta:
        model = DisciplineEvent
        fields = [
            "id",
            "stage",
            "stage_display",
            "event_date",
            "recorded_at",
            "notes",
            "assigned_guidance_name",
            "guidance_outcome",
            "principal_decisions",
            "committee_decision_type",
            "committee_decision_type_name",
            "committee_decision_text",
            "is_override",
            "override_reason",
        ]


class AttachmentSerializer(serializers.ModelSerializer[DisciplineAttachment]):
    file_type_display = serializers.CharField(source="get_file_type_display", read_only=True)

    class Meta:
        model = DisciplineAttachment
        fields = [
            "id",
            "event",
            "original_filename",
            "file_type",
            "file_type_display",
            "file_size_bytes",
            "mime_type",
            "sha256",
            "uploaded_at",
        ]


class ParticipantSerializer(serializers.ModelSerializer[DisciplineParticipant]):
    role_display = serializers.CharField(source="get_role_display", read_only=True)
    person_type_display = serializers.CharField(source="get_person_type_display", read_only=True)

    class Meta:
        model = DisciplineParticipant
        fields = [
            "id",
            "role",
            "role_display",
            "person_type",
            "person_type_display",
            "student",
            "user",
            "external_name",
            "external_title",
            "name_snapshot",
            "notes",
        ]


class WarningSerializer(serializers.ModelSerializer[DisciplineWarning]):
    student_name = serializers.CharField(source="student.full_name", read_only=True)

    class Meta:
        model = DisciplineWarning
        fields = ["id", "student", "student_name", "warning_date", "summary"]


class AppealSerializer(serializers.ModelSerializer[DisciplineAppeal]):
    result_display = serializers.CharField(source="get_result_display", read_only=True)
    appeal_authority_display = serializers.CharField(
        source="get_appeal_authority_display", read_only=True
    )

    class Meta:
        model = DisciplineAppeal
        fields = [
            "id",
            "decision",
            "filed_on",
            "filed_by_role",
            "filed_by_name",
            "within_deadline",
            "appeal_authority",
            "appeal_authority_display",
            "forward_deadline",
            "forwarded_on",
            "result",
            "result_display",
            "resulted_on",
            "result_notes",
            "previous_penalty_type",
            "previous_suspension_days",
        ]
        read_only_fields = [
            "previous_penalty_type",
            "previous_suspension_days",
            "decision",
            "within_deadline",
            "appeal_authority",
            "forward_deadline",
            "forwarded_on",
            "result",
            "resulted_on",
            "result_notes",
        ]


class DecisionSerializer(serializers.ModelSerializer[DisciplineDecision]):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    # OYS paritesi (F4 FE): kesinleşme durumu (Form-16/17 kilidi UI ipucu, md. 169/3-4)
    # + sicildeki doğum tarihi (EK-1 anlatı formu prefill — karara değil sicile yazılır).
    is_final = serializers.SerializerMethodField()
    student_birth_date = serializers.DateField(source="student.birth_date", read_only=True)
    penalty_type_display = serializers.CharField(source="get_penalty_type_display", read_only=True)
    approval_status_display = serializers.CharField(
        source="get_approval_status_display", read_only=True
    )
    approval_authority_display = serializers.CharField(
        source="get_approval_authority_display", read_only=True
    )
    appeals = AppealSerializer(many=True, read_only=True)
    # md. 197 (16.11.2026): ilk kararın cezası — iz yoksa "".
    first_penalty_type_display = serializers.CharField(
        source="get_first_penalty_type_display", read_only=True
    )

    # S11c: EK-1 "önceki cezalar" özeti güncel durumu yansıtmıyor mu (salt-okur uyarı).
    prior_penalties_stale = serializers.SerializerMethodField()

    def get_prior_penalties_stale(self, obj: DisciplineDecision) -> bool:
        from apps.disiplin import selectors

        return selectors.prior_penalties_summary_is_stale(obj)

    # S8: kararın bağlı olduğu kurul toplantısının tarihi. `meeting` boşsa karar toplantı
    # zorunluluğundan ÖNCE girilmiştir ("toplantı kaydı yok" bilgisi bundan türer); bağlı
    # toplantı silinmişse (yalnız çöp kutusundaki kararda olur) tarih de boş döner.
    meeting_date = serializers.SerializerMethodField()

    def get_meeting_date(self, obj: DisciplineDecision) -> str | None:
        if obj.meeting_id is None:
            return None
        meeting = obj.meeting
        if meeting is None or meeting.deleted_at is not None:
            return None
        return meeting.meeting_date.isoformat()

    # K11 (15.11.2026): çöp kutusundaki karar NEDEN geri yüklenemez — yüklenebiliyorsa ve
    # canlı kararda boş. Arayüz "Geri yükle" yerine bu metni yazar (denetim sunucuda tek yer).
    restore_blocked_reason = serializers.SerializerMethodField()

    # Aynı ders yılında başka dosyada aynı karar numarası (yalnız uyarı, denetim 22.12.2026).
    same_number_warnings = serializers.SerializerMethodField()

    def get_same_number_warnings(self, obj: DisciplineDecision) -> list[str]:
        from apps.disiplin import selectors

        return [
            f"{d.case.case_no} — {d.student.full_name}"
            for d in selectors.same_numbered_decisions(obj)
        ]

    def get_restore_blocked_reason(self, obj: DisciplineDecision) -> str:
        from apps.disiplin.services.decisions import restore_block_reason

        return restore_block_reason(obj)

    def get_is_final(self, obj: DisciplineDecision) -> bool:
        from apps.disiplin import selectors

        final, _reason = selectors.decision_is_final(obj)
        return final

    class Meta:
        model = DisciplineDecision
        fields = [
            "id",
            "student",
            "student_name",
            "is_final",
            "student_birth_date",
            "event",
            "meeting",
            "meeting_date",
            "penalty_type",
            "penalty_type_display",
            "statute_ref",
            "penalty_detail",
            "decision_no",
            "same_number_warnings",
            "decision_date",
            "suspension_days",
            "enforcement_start_date",
            "behavior_point_deduction",
            "approval_authority",
            "approval_authority_display",
            "approval_status",
            "approval_status_display",
            "approved_at",
            "return_reason",
            "returned_at",
            "first_returned_at",
            # K10: md. 197 iadesinden sonra karar başka toplantıya taşındıysa İLK görüşme.
            "first_decision_date",
            "first_meeting",
            "first_decision_no",
            "first_penalty_type",
            "first_penalty_type_display",
            "first_suspension_days",
            "board_penalty_type",
            "board_suspension_days",
            "notified_at",
            "notification_method",
            "appeal_deadline",
            "e_school_processed_on",
            "is_enforced",
            "referred_to_district",
            "penalty_removed_on",
            "penalty_removal_note",
            "notes",
            "md166_override_reason",
            "deleted_at",
            "restore_blocked_reason",
            "appeals",
            # EK-1 anlatı + öğrenci-bağlam alanları
            "accused_statement_summary",
            "witness_statement_summary",
            "other_evidence",
            "mitigating_aggravating",
            "committee_opinion",
            "psychosocial_summary",
            "boarding_status",
            "academic_standing",
            "health_status",
            "family_economic_status",
            "lives_with_family",
            "parents_alive",
            "parents_biological",
            "studies_near_family",
            "upbringing_environment",
            "family_residence_area",
            "incident_place",
            "incident_date",
            "prior_penalties_summary",
            "prior_penalties_stale",
        ]
        read_only_fields = [
            "behavior_point_deduction",
            "approval_authority",
            "approval_status",
            "approved_at",
            "return_reason",
            "returned_at",
            "first_returned_at",
            "first_decision_date",
            "first_meeting",
            "first_decision_no",
            "first_penalty_type",
            "first_suspension_days",
            "board_penalty_type",
            "board_suspension_days",
            "notified_at",
            "notification_method",
            "appeal_deadline",
            "e_school_processed_on",
            "is_enforced",
            "referred_to_district",
            "penalty_removed_on",
            "penalty_removal_note",
            "deleted_at",
        ]
        # S8: karar tarihi toplantı tarihidir — istekte gönderilmesi gerekmez (gönderilirse
        # servis toplantı tarihine eşitliğini denetler).
        extra_kwargs = {"decision_date": {"required": False}}


class ExtensionSerializer(serializers.ModelSerializer[DisciplineDeadlineExtension]):
    class Meta:
        model = DisciplineDeadlineExtension
        fields = [
            "id",
            "requested_days",
            "reason",
            "decided_on",
            "approved_by_principal",
            "approved_on",
            "original_deadline",
            "new_deadline",
            "notes",
        ]
        read_only_fields = [
            "approved_by_principal",
            "approved_on",
            "original_deadline",
            "new_deadline",
        ]


class PrecautionSerializer(serializers.ModelSerializer[DisciplinePrecaution]):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = DisciplinePrecaution
        fields = [
            "id",
            "student",
            "student_name",
            "event",
            "start_date",
            "requested_days",
            "end_date",
            "process_start_deadline",
            "mne_notified",
            "extension_count",
            "status",
            "status_display",
            "lifted_on",
            "reason",
            "notes",
        ]
        read_only_fields = [
            "end_date",
            "process_start_deadline",
            "extension_count",
            "status",
            "lifted_on",
        ]


class MeetingSerializer(serializers.ModelSerializer[DisciplineMeeting]):
    attendee_names = serializers.SerializerMethodField()
    acting_chair_name = serializers.SerializerMethodField()
    chair_warnings = serializers.SerializerMethodField()
    # S8: karar bu toplantıya bağlanabilir mi (yeter sayı, md. 191/1) + bağlı CANLI kararlar
    # (karar bağlı toplantı silinemez).
    quorum = serializers.SerializerMethodField()
    decisions = serializers.SerializerMethodField()
    # K7 (15.11.2026): toplantı tarihi bugünden (yerel tarih) sonra — karar bağlanamaz.
    is_future = serializers.SerializerMethodField()
    # Aşama 2 (23.12.2026): kaydın bağlı olduğu kurul oturumu (karar defteri). null = eski kayıt.
    council_meeting_no = serializers.CharField(
        source="council_meeting.meeting_no_display", read_only=True, default=None
    )

    has_minutes = serializers.SerializerMethodField()

    def get_has_minutes(self, obj: DisciplineMeeting) -> bool:
        """Bu toplantıda karar var mı — dosya tutanağı ancak o zaman basılır."""
        return DisciplineDecision.objects.filter(
            Q(meeting=obj) | (Q(first_meeting=obj) & ~Q(first_penalty_type=""))
        ).exists()

    def get_is_future(self, obj: DisciplineMeeting) -> bool:
        from apps.disiplin.services.committee import meeting_is_future

        return meeting_is_future(obj)

    def get_quorum(self, obj: DisciplineMeeting) -> dict[str, Any]:
        from apps.disiplin.services.committee import case_meeting_quorum

        return case_meeting_quorum(obj)

    def get_decisions(self, obj: DisciplineMeeting) -> list[dict[str, Any]]:
        return [
            {
                "id": d.pk,
                "student": d.student_id,
                "student_name": d.student.full_name,
                "decision_no": d.decision_no,
            }
            for d in DisciplineDecision.objects.filter(meeting=obj)
            .select_related("student")
            .order_by("decision_no")
        ]

    class Meta:
        model = DisciplineMeeting
        fields = [
            "id",
            "event",
            "meeting_date",
            "attendees",
            "attendee_names",
            "notes",
            "chair_absent",
            "acting_chair",
            "acting_chair_name",
            # K5: vekâletli kayıtta o günkü başkanın adı (boş = başkan katıldı / eski kayıt).
            "absent_chair_name",
            "chair_warnings",
            "quorum",
            "decisions",
            "is_future",
            "council_meeting",
            "council_meeting_no",
            "has_minutes",
        ]
        read_only_fields = [
            "attendees",
            "chair_absent",
            "acting_chair",
            "absent_chair_name",
            "council_meeting",
        ]

    def get_attendee_names(self, obj: DisciplineMeeting) -> list[str]:
        # Sonradan kuruldan çıkarılan üye de listelenir (yeter sayı `present` ile aynı küme).
        from apps.disiplin.services.committee import meeting_attendees

        return [a.member_name or str(a.pk) for a in meeting_attendees(obj)]

    def get_acting_chair_name(self, obj: DisciplineMeeting) -> str:
        """VEKÂLET KAYDI (S7): başkan katılmadıysa kurula başkanlık eden üyenin adı (md. 188)."""
        if not obj.chair_absent or obj.acting_chair is None:
            return ""
        return obj.acting_chair.member_name or str(obj.acting_chair.pk)

    def get_chair_warnings(self, obj: DisciplineMeeting) -> list[str]:
        """VEKÂLET KAYDI uyarıları (S7): başkan katılmadı ama yedek üye yok (md. 188) — engel değil."""
        from apps.disiplin.services.committee import meeting_chair_warnings

        return meeting_chair_warnings(obj)


class CaseStudentSerializer(serializers.Serializer[Any]):
    """Dosyadaki öğrenci özeti (through tablodan düzleştirilmiş)."""

    id = serializers.IntegerField(read_only=True)
    full_name = serializers.CharField(read_only=True)
    class_label = serializers.CharField(read_only=True)
    student_number = serializers.CharField(read_only=True)


class CaseListSerializer(serializers.ModelSerializer[DisciplineCase]):
    current_stage_display = serializers.CharField(
        source="get_current_stage_display", read_only=True
    )
    students = serializers.SerializerMethodField()

    class Meta:
        model = DisciplineCase
        fields = [
            "id",
            "case_no",
            "petition_date",
            "petitioner_name",
            "petitioner_role",
            "summary",
            "current_stage",
            "current_stage_display",
            "closed_at",
            "students",
        ]

    def get_students(self, obj: DisciplineCase) -> list[dict[str, Any]]:
        return [CaseStudentSerializer(link.student).data for link in obj.case_students.all()]


class CaseDetailSerializer(CaseListSerializer):
    events = EventSerializer(many=True, read_only=True)
    attachments = AttachmentSerializer(many=True, read_only=True)
    close_eligible = serializers.SerializerMethodField()
    close_eligible_on = serializers.SerializerMethodField()
    close_eligible_reason = serializers.SerializerMethodField()
    chair_warnings = serializers.SerializerMethodField()
    next_tasks = serializers.SerializerMethodField()

    class Meta(CaseListSerializer.Meta):
        fields = [
            *CaseListSerializer.Meta.fields,
            "petitioner_user",
            "petitioner_student",
            "events",
            "attachments",
            "close_eligible",
            "close_eligible_on",
            "close_eligible_reason",
            "chair_warnings",
            "next_tasks",
        ]

    def get_next_tasks(self, obj: DisciplineCase) -> list[dict[str, Any]]:
        """Dosya ekranı "Sıradaki" kartının öğrenci başına somut işleri (`case_tasks`)."""
        from apps.disiplin.case_tasks import case_next_tasks

        return [task.to_dict() for task in case_next_tasks(obj, timezone.localdate())]

    def get_chair_warnings(self, obj: DisciplineCase) -> list[str]:
        """VEKÂLET uyarısı (S7/K4): başkan dosyada şikâyetçi / zarar gören ve vekâlet kaydı
        yok — belgelerde başkan hanesi boş basılır (md. 191/2). Uyarıdır, engellemez."""
        from apps.disiplin.services.committee import case_chair_warnings

        return case_chair_warnings(obj)

    def get_close_eligible(self, obj: DisciplineCase) -> bool:
        from apps.disiplin import selectors

        eligible, _on = selectors.close_eligible(obj)
        return eligible

    def get_close_eligible_on(self, obj: DisciplineCase) -> str | None:
        from apps.disiplin import selectors

        _eligible, on = selectors.close_eligible(obj)
        return on.isoformat() if on else None

    def get_close_eligible_reason(self, obj: DisciplineCase) -> str:
        from apps.disiplin import selectors

        _eligible, _on, reason = selectors.close_eligibility_details(obj)
        return reason


class CaseCreateSerializer(serializers.Serializer[dict[str, Any]]):
    """Dosya açma isteği (create_case servisine geçirilir)."""

    petition_date = serializers.DateField()
    petitioner_name = serializers.CharField(max_length=200, allow_blank=True, default="")
    petitioner_role = serializers.CharField(max_length=20)
    summary = serializers.CharField()
    student_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=False)
    petitioner_user_id = serializers.IntegerField(required=False, allow_null=True)
    petitioner_student_id = serializers.IntegerField(required=False, allow_null=True)


class EventCreateSerializer(serializers.Serializer[dict[str, Any]]):
    """Aşama olayı isteği (add_event servisine geçirilir)."""

    stage = serializers.CharField(max_length=20)
    event_date = serializers.DateField()
    override = serializers.BooleanField(default=False)
    override_reason = serializers.CharField(required=False, allow_blank=True, default="")
    # Kullanıcı kararı, 14.11.2026 — S10: md. 157/7-e engelini aşma AYRI işaret + gerekçe.
    warning_block_override = serializers.BooleanField(default=False)
    warning_block_override_reason = serializers.CharField(
        required=False, allow_blank=True, default=""
    )
    assigned_guidance_name = serializers.CharField(
        required=False, allow_blank=True, default="", max_length=200
    )
    notes = serializers.CharField(required=False, allow_blank=True, default="")
    guidance_outcome = serializers.CharField(required=False, allow_blank=True, default="")
    principal_decisions = serializers.ListField(
        child=serializers.CharField(), required=False, allow_null=True
    )
    committee_decision_type = serializers.IntegerField(required=False, allow_null=True)
    committee_decision_text = serializers.CharField(required=False, allow_blank=True, default="")


class CommitteeMemberSerializer(serializers.ModelSerializer[DisciplineCommitteeMember]):
    member_type_display = serializers.CharField(source="get_member_type_display", read_only=True)

    class Meta:
        model = DisciplineCommitteeMember
        fields = [
            "id",
            "member_type",
            "member_type_display",
            "is_substitute",
            "order",
            "title",
            "member_user",
            "member_student",
            "member_name",
        ]


class CommitteeSerializer(serializers.ModelSerializer[DisciplineCommittee]):
    chair_name = serializers.CharField(source="chair.full_name", read_only=True)
    members = CommitteeMemberSerializer(many=True, read_only=True)
    composition_warnings = serializers.SerializerMethodField()

    class Meta:
        model = DisciplineCommittee
        fields = [
            "id",
            "school_year",
            "chair",
            "chair_name",
            "notes",
            "members",
            "composition_warnings",
        ]

    def get_composition_warnings(self, obj: DisciplineCommittee) -> list[str]:
        """md. 185/1 bileşim uyarıları — uyarır, engellemez (kullanıcı kararı, 14.11.2026 — S5)."""
        from apps.disiplin.selectors.committee import committee_composition_warnings

        return committee_composition_warnings(obj)


def _md181_penalty(student_id: int | None, since: Any, active: bool) -> dict[str, str] | None:
    """md. 181/1: aktif üyenin bu ders yılında yürürlükte cezası varsa özet (uyarı için)."""
    from apps.disiplin import selectors

    if not active or student_id is None or since is None:
        return None
    d = selectors.latest_penalty_since(student_id, since)
    if d is None:
        return None
    return {
        "penalty_type_display": d.get_penalty_type_display(),
        "decision_no": d.decision_no,
        "decision_date": d.decision_date.isoformat(),
    }


class HonorBoardMemberSerializer(serializers.ModelSerializer[HonorBoardMember]):
    is_active = serializers.BooleanField(read_only=True)
    md181_penalty = serializers.SerializerMethodField()

    def get_md181_penalty(self, obj: HonorBoardMember) -> dict[str, str] | None:
        return _md181_penalty(
            obj.member_student_id, obj.board.school_year.start_date, obj.is_active
        )

    class Meta:
        model = HonorBoardMember
        fields = [
            "id",
            "member_student",
            "assembly_member",
            "grade_level",
            "is_second_chair",
            "is_substitute",
            "order",
            "title",
            "member_name",
            "effective_from",
            "effective_until",
            "end_reason",
            "is_active",
            "md181_penalty",
        ]


class HonorBoardSerializer(serializers.ModelSerializer[HonorBoard]):
    chair_name = serializers.CharField(source="chair.full_name", read_only=True)
    substitute_chair_name = serializers.CharField(
        source="substitute_chair.full_name",
        read_only=True,
        default="",
    )
    members = HonorBoardMemberSerializer(many=True, read_only=True)

    class Meta:
        model = HonorBoard
        fields = [
            "id",
            "school_year",
            "chair",
            "chair_name",
            "substitute_chair",
            "substitute_chair_name",
            "notes",
            "members",
        ]


class HonorGeneralAssemblyMemberSerializer(serializers.ModelSerializer[HonorGeneralAssemblyMember]):
    # Aktiflik tarihe göredir (md. 178/1): ileri tarihli değişiklikte eski temsilci dönem
    # başına dek görevde, yenisi henüz görevde değildir — "bitiş boş" ölçütü yanıltır.
    is_active = serializers.SerializerMethodField()
    md181_penalty = serializers.SerializerMethodField()

    def get_is_active(self, obj: HonorGeneralAssemblyMember) -> bool:
        from apps.disiplin.selectors.committee import is_assembly_member_in_office

        return is_assembly_member_in_office(obj)

    def get_md181_penalty(self, obj: HonorGeneralAssemblyMember) -> dict[str, str] | None:
        return _md181_penalty(
            obj.member_student_id, obj.school_year.start_date, self.get_is_active(obj)
        )

    class Meta:
        model = HonorGeneralAssemblyMember
        fields = [
            "id",
            "school_year",
            "member_student",
            "member_name",
            "class_level",
            "class_section",
            "effective_from",
            "effective_until",
            "end_reason",
            "replaced_member",
            "is_active",
            "md181_penalty",
        ]


class HonorCertificateEventSerializer(serializers.ModelSerializer[HonorCertificateEvent]):
    term_name = serializers.CharField(source="school_term.name", read_only=True, default=None)

    class Meta:
        model = HonorCertificateEvent
        fields = [
            "id",
            "event_type",
            "event_date",
            "school_term",
            "term_name",
            "meeting",
            "explanation",
        ]


class HonorCertificateSerializer(serializers.ModelSerializer[HonorCertificate]):
    student_name = serializers.CharField(source="student.full_name", read_only=True)
    status_display = serializers.CharField(source="get_status_display", read_only=True)
    proposer_role_display = serializers.CharField(
        source="get_proposer_role_display", read_only=True
    )
    events = HonorCertificateEventSerializer(many=True, read_only=True)
    term_name = serializers.CharField(source="school_term.name", read_only=True, default=None)

    class Meta:
        model = HonorCertificate
        fields = [
            "id",
            "student",
            "student_name",
            "school_year",
            "school_term",
            "term_name",
            "status",
            "status_display",
            "proposer_role",
            "proposer_role_display",
            "proposer_name",
            "criteria",
            "justification",
            "recommended_at",
            "awarded_at",
            "principal_decided_at",
            "principal_decision_reason",
            "rejection_reason",
            "rejected_at",
            "events",
        ]
        read_only_fields = [
            "status",
            "recommended_at",
            "awarded_at",
            "principal_decided_at",
            "principal_decision_reason",
            "rejection_reason",
            "rejected_at",
        ]


class CouncilAttendeeSerializer(serializers.ModelSerializer[CouncilMeetingAttendee]):
    class Meta:
        model = CouncilMeetingAttendee
        fields = [
            "id",
            "attendee_role",
            "person_name",
            "title",
            "is_chair",
            "dissent_note",
            "order",
            "member_user",
            "member_student",
        ]


class CouncilAgendaItemSerializer(serializers.ModelSerializer[CouncilAgendaItem]):
    """Gündem maddesi + bağlı teklifin özeti (konu karar defterine buradan basılır)."""

    outcome_display = serializers.SerializerMethodField()
    student = serializers.IntegerField(source="honor_certificate.student_id", read_only=True)
    student_name = serializers.CharField(
        source="honor_certificate.student.full_name", read_only=True, default=""
    )
    class_label = serializers.CharField(
        source="honor_certificate.student.class_label", read_only=True, default=""
    )
    criteria = serializers.JSONField(source="honor_certificate.criteria", read_only=True)
    justification = serializers.CharField(
        source="honor_certificate.justification", read_only=True, default=""
    )
    proposer_role_display = serializers.CharField(
        source="honor_certificate.get_proposer_role_display", read_only=True, default=""
    )
    certificate_status = serializers.CharField(
        source="honor_certificate.status", read_only=True, default=""
    )
    honor_eligible = serializers.SerializerMethodField()

    class Meta:
        model = CouncilAgendaItem
        fields = [
            "id",
            "order",
            "item_type",
            "honor_certificate",
            "student",
            "student_name",
            "class_label",
            "criteria",
            "justification",
            "proposer_role_display",
            "certificate_status",
            "honor_eligible",
            "outcome",
            "outcome_display",
            "decision_text",
            "decision_basis",
            "dissent_note",
        ]
        read_only_fields = fields

    def get_honor_eligible(self, obj: CouncilAgendaItem) -> bool | None:
        """Öğrenci onur belgesine uygun mu (md. 161/1: davranış puanı indirilmemiş).

        Kullanıcı kararı, 14.11.2026 — S6: Onur Kurulu karar ekranı bununla UYARIR; uygun
        görüş yine verilebilir (md. 183/b). Kabul ve müdür onayındaki denetim serviste sürer.
        """
        from apps.disiplin.selectors.committee import is_eligible_for_honor

        certificate = obj.honor_certificate
        if certificate is None:
            return None
        return is_eligible_for_honor(certificate.student_id, certificate.school_year_id)

    def get_outcome_display(self, obj: CouncilAgendaItem) -> str:
        labels = AGENDA_OUTCOME_LABELS.get(obj.meeting.council_type, {})
        return labels.get(obj.outcome, obj.get_outcome_display())


class SessionCaseSerializer(MeetingSerializer):
    """Kurul oturumunun gündemindeki dosya (Aşama 2, 23.12.2026)."""

    case_no = serializers.CharField(source="case.case_no", read_only=True)
    case_closed = serializers.SerializerMethodField()
    students = serializers.SerializerMethodField()
    substitute_ids = serializers.SerializerMethodField()
    excluded_names = serializers.SerializerMethodField()

    class Meta(MeetingSerializer.Meta):
        fields = [
            *MeetingSerializer.Meta.fields,
            "case",
            "case_no",
            "case_closed",
            "students",
            "substitute_ids",
            "excluded_names",
            "decision_basis",
            "dissent_note",
        ]

    def get_case_closed(self, obj: DisciplineMeeting) -> bool:
        return obj.case.closed_at is not None

    def get_students(self, obj: DisciplineMeeting) -> list[dict[str, Any]]:
        """Hakkında işlem yapılanlar ve bu dosyadaki karar durumları."""
        decisions = {
            d.student_id: d for d in DisciplineDecision.objects.filter(case_id=obj.case_id)
        }

        def state(student_id: int) -> str:
            # HERE: bu toplantıda · OTHER: başka toplantıda · NONE: karar yok · RETURNED: md. 197
            # ile kurula iade edildi, yeniden görüşülecek.
            decision = decisions.get(student_id)
            if decision is None:
                return "NONE"
            if decision.meeting_id == obj.pk:
                return "HERE"
            returned = DecisionApprovalStatus.RETURNED_TO_COMMITTEE
            return "RETURNED" if decision.approval_status == returned else "OTHER"

        return [
            {
                "id": link.student_id,
                "name": link.student.full_name,
                "decision": state(link.student_id),
            }
            for link in obj.case.case_students.select_related("student")
        ]

    def _split(self, obj: DisciplineMeeting) -> tuple[list[int], list[str]]:
        from apps.disiplin.services.committee import meeting_attendees
        from apps.disiplin.services.council_cases import (
            absent_members,
            case_only_substitutes,
            session_members,
        )

        if obj.council_meeting is None:
            return [], []
        members = session_members(obj.council_meeting)
        attending = meeting_attendees(obj)
        return (
            [m.pk for m in case_only_substitutes(attending, members)],
            [m.member_name for m in absent_members(attending, members)],
        )

    def get_substitute_ids(self, obj: DisciplineMeeting) -> list[int]:
        """Yalnız bu dosya için çağrılmış yedek üyeler (md. 191/2)."""
        return self._split(obj)[0]

    def get_excluded_names(self, obj: DisciplineMeeting) -> list[str]:
        """Oturuma katılıp bu dosyada kurula katılamayan üyeler (md. 191/2)."""
        return self._split(obj)[1]


class CouncilMeetingSerializer(serializers.ModelSerializer[CouncilMeeting]):
    council_type_display = serializers.CharField(source="get_council_type_display", read_only=True)
    meeting_no_display = serializers.CharField(read_only=True)
    attendees = CouncilAttendeeSerializer(many=True, read_only=True)
    agenda_items = CouncilAgendaItemSerializer(many=True, read_only=True)
    case_items = serializers.SerializerMethodField()
    quorum = serializers.SerializerMethodField()
    composition_warnings = serializers.SerializerMethodField()
    chair_warnings = serializers.SerializerMethodField()
    discipline_case_no = serializers.CharField(
        source="discipline_case.case_no", read_only=True, default=None
    )
    term_name = serializers.CharField(source="school_term.name", read_only=True, default=None)
    honor_meeting_kind_display = serializers.CharField(
        source="get_honor_meeting_kind_display",
        read_only=True,
    )

    class Meta:
        model = CouncilMeeting
        fields = [
            "id",
            "school_year",
            "school_term",
            "term_name",
            "council_type",
            "council_type_display",
            "meeting_no",
            "meeting_no_display",
            "meeting_date",
            "honor_meeting_kind",
            "honor_meeting_kind_display",
            "agenda",
            "decision_text",
            "decision_basis",
            "notes",
            "minutes_type",
            "discipline_case",
            "discipline_case_no",
            "chair_absent",
            "absent_chair_name",
            "attendees",
            "agenda_items",
            "case_items",
            "quorum",
            "composition_warnings",
            "chair_warnings",
        ]
        read_only_fields = [
            "meeting_no",
            "council_type",
            "minutes_type",
            "discipline_case",
            "chair_absent",
            "absent_chair_name",
        ]

    def get_case_items(self, obj: CouncilMeeting) -> list[dict[str, Any]]:
        """Oturumda görüşülen disiplin dosyaları (Aşama 2) — eski kayıtta boş."""
        from apps.disiplin.services.council_cases import linked_case_meetings

        if obj.council_type != "DISCIPLINE":
            return []
        rows: list[dict[str, Any]] = [
            dict(row) for row in SessionCaseSerializer(linked_case_meetings(obj), many=True).data
        ]
        return rows

    def get_quorum(self, obj: CouncilMeeting) -> dict[str, Any] | None:
        """Ödül ve Disiplin Kurulu yeter sayısı (md. 191/1); Onur Kurulunda None.

        `unmatched`: yeter sayıya girmeyen oy hakkı satırları (kullanıcı kararı, 14.11.2026 — S13).
        `chair_skipped`: "başkan katılmadı" kayıtlı toplantıda bugünkü başkanla eşleştiği için
        sayılmayan satırlar (S7) — ekranda nedeniyle gösterilir.
        """
        from apps.disiplin.services.council import meeting_quorum_detail

        return meeting_quorum_detail(obj)

    def get_composition_warnings(self, obj: CouncilMeeting) -> list[str]:
        """Kurulun md. 185/1 bileşim uyarıları (kullanıcı kararı, 14.11.2026 — S5)."""
        from apps.disiplin.services.council import meeting_composition_warnings

        return meeting_composition_warnings(obj)

    def get_chair_warnings(self, obj: CouncilMeeting) -> list[str]:
        """VEKÂLET KAYDI uyarıları (S7): yedek üye çağrılmamış (md. 188) ya da dosya görüşme
        tutanağı dosya toplantısı kaydıyla başkanlık bakımından çelişiyor — engel değil."""
        from apps.disiplin.services.council import council_chair_warnings

        return council_chair_warnings(obj)


class DecisionNarrativeSerializer(serializers.Serializer[dict[str, Any]]):
    """EK-1 anlatı/bağlam güncelleme isteği — OYS DecisionNarrativeSerializer paritesi.

    `enforcement_start_date` post-hoc set/temizlenebilir (md. 164/2 — OYS Tur 102);
    `student_birth_date` karara değil öğrenci SİCİLİNE yazılır (OYS Tur 220).
    """

    accused_statement_summary = serializers.CharField(required=False, allow_blank=True)
    witness_statement_summary = serializers.CharField(required=False, allow_blank=True)
    other_evidence = serializers.CharField(required=False, allow_blank=True)
    mitigating_aggravating = serializers.CharField(required=False, allow_blank=True)
    committee_opinion = serializers.CharField(required=False, allow_blank=True)
    psychosocial_summary = serializers.CharField(required=False, allow_blank=True)
    boarding_status = serializers.CharField(required=False, allow_blank=True, max_length=120)
    academic_standing = serializers.CharField(required=False, allow_blank=True, max_length=200)
    health_status = serializers.CharField(required=False, allow_blank=True)
    family_economic_status = serializers.CharField(required=False, allow_blank=True, max_length=200)
    lives_with_family = serializers.CharField(required=False, allow_blank=True, max_length=120)
    parents_alive = serializers.CharField(required=False, allow_blank=True, max_length=120)
    parents_biological = serializers.CharField(required=False, allow_blank=True, max_length=120)
    studies_near_family = serializers.CharField(required=False, allow_blank=True, max_length=120)
    upbringing_environment = serializers.CharField(required=False, allow_blank=True)
    family_residence_area = serializers.CharField(required=False, allow_blank=True)
    incident_place = serializers.CharField(required=False, allow_blank=True, max_length=200)
    incident_date = serializers.DateField(required=False, allow_null=True)
    prior_penalties_summary = serializers.CharField(required=False, allow_blank=True)
    enforcement_start_date = serializers.DateField(required=False, allow_null=True)
    student_birth_date = serializers.DateField(required=False, allow_null=True)


class CouncilCaseOptionSerializer(serializers.ModelSerializer[DisciplineCase]):
    """Dosya görüşme tutanağına bağlanabilecek dosya seçeneği (OYS case-options paritesi)."""

    students = serializers.SerializerMethodField()

    class Meta:
        model = DisciplineCase
        fields = ["id", "case_no", "students"]

    def get_students(self, obj: DisciplineCase) -> list[str]:
        return [link.student.full_name for link in obj.case_students.all()]


class GeneratedSubDocumentSerializer(serializers.ModelSerializer[GeneratedDocument]):
    """Alt/destekleyici evrak (okuma) — ana evrak altında listelenir (tek seviye)."""

    document_type_display = serializers.CharField(
        source="get_document_type_display", read_only=True
    )
    has_stored_pdf = serializers.SerializerMethodField()

    def get_has_stored_pdf(self, obj: GeneratedDocument) -> bool:
        return obj.stored_pdf_size > 0

    class Meta:
        model = GeneratedDocument
        fields = [
            "id",
            "student",
            "document_type",
            "document_type_display",
            "title",
            "document_no",
            "source_label",
            "source_name",
            "generated_on",
            "notes",
            "page_count",
            "has_stored_pdf",
            "stored_pdf_size",
            "stored_filename",
            "parent_document",
            "sort_order",
            "created_at",
        ]
        read_only_fields = fields


class GeneratedDocumentSerializer(serializers.ModelSerializer[GeneratedDocument]):
    """Evrak kütüğü metadatası; PDF içeriğini açığa çıkarmadan kopya varlığını bildirir."""

    document_type_display = serializers.CharField(
        source="get_document_type_display", read_only=True
    )
    has_stored_pdf = serializers.SerializerMethodField()
    sub_documents = GeneratedSubDocumentSerializer(many=True, read_only=True)

    def get_has_stored_pdf(self, obj: GeneratedDocument) -> bool:
        return obj.stored_pdf_size > 0

    class Meta:
        model = GeneratedDocument
        fields = [
            "id",
            "student",
            "document_type",
            "document_type_display",
            "title",
            "document_no",
            "source_label",
            "source_name",
            "generated_on",
            "notes",
            "page_count",
            "has_stored_pdf",
            "stored_pdf_size",
            "stored_filename",
            "parent_document",
            "sort_order",
            "deleted_at",
            "created_at",
            "sub_documents",
        ]
        read_only_fields = fields
