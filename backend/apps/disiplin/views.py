"""`disiplin` API uçları — İNCE view'lar (View → Service → Model; ORM selectors'ta).

OYS `ogrenci_isleri/views/{discipline,council,honors}.py`'den temizlenerek
taşındı: permission sınıfları + `log_access`/`_client_ip` satırları SİLİNDİ
(authsuz tek kullanıcı); URL yüzeyi ve akış AYNEN (FE api.ts F4'te bu yüzeye
bağlanır). Evrak üretim uçları (documents/generate, honor documents) F3'te.

Servis hataları (`ValueError`, `InvalidTransitionError`, `FileValidationError`)
`{code: validation_error, message}` sözleşmesine çevrilir.
"""

from __future__ import annotations

import base64
import binascii
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from django.core.exceptions import ValidationError as DjangoValidationError
from django.http import FileResponse
from django.utils import timezone
from rest_framework import serializers as drf_serializers
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.disiplin import deadlines, file_storage, honor_documents, selectors, services
from apps.disiplin import documents as doc_engine
from apps.disiplin.models import (
    AgendaItemOutcome,
    AttachmentType,
    CouncilAgendaItem,
    CouncilMeeting,
    CouncilType,
    DisciplineCase,
    DisciplineDecision,
    DisciplineDecisionType,
    DisciplineMeeting,
    DocumentType,
    HonorCertificate,
    HonorCertificateStatus,
)
from apps.disiplin.serializers import (
    AppealSerializer,
    AttachmentSerializer,
    CaseCreateSerializer,
    CaseDetailSerializer,
    CaseListSerializer,
    CommitteeSerializer,
    CouncilCaseOptionSerializer,
    CouncilMeetingSerializer,
    DecisionNarrativeSerializer,
    DecisionSerializer,
    DecisionTypeSerializer,
    EventCreateSerializer,
    EventSerializer,
    ExtensionSerializer,
    GeneratedDocumentSerializer,
    HonorBoardSerializer,
    HonorCertificateSerializer,
    HonorGeneralAssemblyMemberSerializer,
    MeetingSerializer,
    ParticipantSerializer,
    PrecautionSerializer,
    WarningSerializer,
)
from apps.disiplin.services import council as council_service
from apps.disiplin.services import council_cases
from apps.disiplin.services.decisions import update_decision_narrative
from apps.disiplin.state_machine import InvalidTransitionError
from apps.disiplin.student_card import build_student_card
from apps.okul import selectors as okul_selectors


@contextmanager
def _service_errors() -> Iterator[None]:
    """Servis hatalarını sözleşmeli 400'e çevirir (Türkçe mesaj korunur)."""
    try:
        yield
    except (ValueError, InvalidTransitionError, file_storage.FileValidationError) as exc:
        raise drf_serializers.ValidationError(str(exc)) from exc
    except TypeError as exc:
        # `int(None)`, `list(5)` gibi tür hatalı gövde de istemci hatasıdır (500 değil).
        raise drf_serializers.ValidationError("Geçersiz istek gövdesi.") from exc
    except DjangoValidationError as exc:
        # Model full_clean/save hataları da sözleşmeli 400'dür (500 değil).
        detail = getattr(exc, "message_dict", None) or getattr(exc, "messages", str(exc))
        raise drf_serializers.ValidationError(detail) from exc


def _parse_bool(value: Any) -> bool:
    """Gövdedeki evet/hayır alanı. `bool("false")` True olur (çok parçalı form):
    DRF BooleanField "false"/"0" değerlerini doğru çözer; geçersiz değer → 400."""
    if value in (None, ""):
        return False
    result: bool = drf_serializers.BooleanField().to_internal_value(value)
    return result


def _parse_date(value: Any) -> date:
    """İstek gövdesindeki tarih alanını çözer; boş/eksikse sözleşmeli 400."""
    if value in (None, ""):
        raise drf_serializers.ValidationError("Tarih alanı zorunludur.")
    result: date = drf_serializers.DateField().to_internal_value(value)
    return result


def _get_meeting_or_400(case: Any, raw: Any) -> Any:
    """İstekteki toplantı kimliğini dosyanın CANLI toplantısına çözer — yoksa sözleşmeli 400."""
    meeting_id = _to_int(raw)
    meeting = selectors.get_meeting_for_case(case, meeting_id) if meeting_id is not None else None
    if meeting is None:
        raise drf_serializers.ValidationError(
            "Seçilen kurul toplantısı bu dosyada bulunamadı (silinmiş olabilir)."
        )
    return meeting


def _to_int(raw: str | None) -> int | None:
    """URL/istek kimliğini güvenle int'e çevirir — çevrilemeyen her şey None.

    `str.isdigit()` üst-simge rakamları ('²') da kabul edip int()'te patlar;
    bu yüzden dönüşümün kendisi denenir (404 sözleşmesi korunur).
    """
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        return None


def _int_list(raw: Any) -> list[int]:
    """İstek gövdesindeki kimlik listesini çözer; liste değilse sözleşmeli 400."""
    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise drf_serializers.ValidationError("Kimlik listesi bekleniyor.")
    result: list[int] = []
    for value in raw:
        parsed = _to_int(str(value))
        if parsed is None:
            raise drf_serializers.ValidationError("Geçersiz kimlik.")
        result.append(parsed)
    return result


def _get_case_or_404(pk: str | None) -> DisciplineCase:
    case_id = _to_int(pk)
    case = selectors.get_case(case_id) if case_id is not None else None
    if case is None:
        raise NotFound("Disiplin dosyası bulunamadı.")
    return case


def _get_decision_or_404(case: DisciplineCase, did: str) -> DisciplineDecision:
    decision_id = _to_int(did)
    decision = selectors.get_decision(case, decision_id) if decision_id is not None else None
    if decision is None:
        raise NotFound("Karar bulunamadı.")
    return decision


class DisciplineDecisionTypeViewSet(viewsets.ModelViewSet[DisciplineDecisionType]):
    """Karar tipi lookup CRUD'u (ayarlar ekranı).

    DELETE kapalıdır (OYS paritesi): karar tipi geçmiş olay/kayıtlara PROTECT
    FK ile bağlıdır — pasifleştirme `is_active=false` PATCH'iyle yapılır.
    """

    serializer_class = DecisionTypeSerializer
    http_method_names = ["get", "post", "put", "patch", "head", "options"]

    def get_queryset(self) -> Any:
        # Liste varsayılanı yalnız aktifler (`?all=1` hepsini verir); detay ve
        # güncelleme HER ZAMAN tümünü görür — aksi hâlde pasifleştirme tek yönlü
        # kapan olur ve kayıt geri açılamaz (OYS paritesi).
        if self.action == "list":
            active_only = self.request.query_params.get("all", "") != "1"
            return selectors.decision_types(active_only=active_only)
        return selectors.decision_types(active_only=False)


class DisciplineCaseViewSet(viewsets.GenericViewSet[DisciplineCase]):
    """Disiplin dosyası yaşam döngüsü — OYS aksiyon yüzeyi (evrak uçları F3'te)."""

    serializer_class = CaseListSerializer

    def get_queryset(self) -> Any:
        params = self.request.query_params
        student_raw = params.get("student", "")
        if student_raw.isdigit():
            return selectors.cases_for_student(int(student_raw))
        return selectors.all_cases(stage=params.get("stage", ""), search=params.get("search", ""))

    def list(self, request: Request) -> Response:
        qs = self.get_queryset().prefetch_related("case_students__student")
        page = self.paginate_queryset(qs)
        serializer = CaseListSerializer(page, many=True)
        return self.get_paginated_response(serializer.data)

    def create(self, request: Request) -> Response:
        req = CaseCreateSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        with _service_errors():
            case = services.create_case(**dict(req.validated_data))
        return Response(CaseDetailSerializer(case).data, status=201)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(CaseDetailSerializer(_get_case_or_404(pk)).data)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        allowed: dict[str, Any] = {
            k: v
            for k, v in request.data.items()
            if k in ("summary", "petitioner_name", "petitioner_role")
        }
        if "petition_date" in request.data:
            allowed["petition_date"] = _parse_date(request.data.get("petition_date"))
        with _service_errors():
            services.update_case(case, **allowed)
        return Response(CaseDetailSerializer(case).data)

    # ------------------------------------------------------------- aşama/kapanış
    @action(detail=True, methods=["post"], url_path="events")
    def events(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        req = EventCreateSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        data = dict(req.validated_data)
        dtype_id = data.pop("committee_decision_type", None)
        dtype = selectors.get_decision_type(dtype_id) if dtype_id else None
        stage = data.pop("stage")
        event_date = data.pop("event_date")
        with _service_errors():
            event = services.add_event(
                case, stage, event_date, committee_decision_type=dtype, **data
            )
        return Response(EventSerializer(event).data, status=201)

    @action(detail=True, methods=["post"], url_path="revert-stage")
    def revert_stage(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        with _service_errors():
            services.revert_stage(
                case,
                target_stage=str(request.data.get("target_stage", "")),
                reason=str(request.data.get("reason", "")),
            )
        return Response(CaseDetailSerializer(case).data)

    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        with _service_errors():
            services.close_case(
                case,
                override=_parse_bool(request.data.get("override")),
                override_reason=str(request.data.get("override_reason", "")),
            )
        return Response(CaseDetailSerializer(case).data)

    @action(detail=True, methods=["get"], url_path="close-eligibility")
    def close_eligibility(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        eligible, eligible_on, reason = selectors.close_eligibility_details(case)
        return Response(
            {
                "eligible": eligible,
                "eligible_on": eligible_on.isoformat() if eligible_on else None,
                "reason": reason,
            }
        )

    # ------------------------------------------------------------------- ekler
    @action(detail=True, methods=["post"], url_path="attachments")
    def upload_attachment(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        uploaded = request.FILES.get("file")
        if uploaded is None:
            raise drf_serializers.ValidationError("Dosya (file) alanı zorunludur.")
        event_id = _to_int(str(request.data.get("event", "") or ""))
        event = selectors.get_event_for_case(case, event_id) if event_id is not None else None
        file_type = str(request.data.get("file_type", AttachmentType.OTHER))
        if file_type not in set(AttachmentType.values):
            raise drf_serializers.ValidationError("Geçersiz ek türü (file_type).")
        with _service_errors():
            attachment, is_duplicate = services.add_attachment(
                case=case,
                file_bytes=uploaded.read(),
                original_filename=uploaded.name or "ek",
                file_type=file_type,
                event=event,
            )
        data = AttachmentSerializer(attachment).data
        data["is_duplicate"] = is_duplicate
        return Response(data, status=201)

    @action(detail=True, methods=["get"], url_path=r"attachments/(?P<aid>[0-9]+)/download")
    def download_attachment(
        self, request: Request, pk: str | None = None, aid: str = ""
    ) -> FileResponse:
        case = _get_case_or_404(pk)
        attachment = selectors.get_attachment(case, int(aid))
        if attachment is None:
            raise NotFound("Ek bulunamadı.")
        path = file_storage.absolute_path(attachment.file_path)
        if not path.exists():
            raise NotFound("Ek dosyası diskte bulunamadı.")
        return FileResponse(
            path.open("rb"),
            as_attachment=True,
            filename=attachment.original_filename,
            content_type=attachment.mime_type,
        )

    @action(detail=True, methods=["delete"], url_path=r"attachments/(?P<aid>[0-9]+)")
    def delete_attachment(self, request: Request, pk: str | None = None, aid: str = "") -> Response:
        case = _get_case_or_404(pk)
        attachment = selectors.get_attachment(case, int(aid))
        if attachment is None:
            raise NotFound("Ek bulunamadı.")
        services.delete_attachment(attachment)
        return Response(status=204)

    # ------------------------------------------------------- toplantı/katılımcı
    @action(detail=True, methods=["get", "post"], url_path="meeting")
    def meeting(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        if request.method == "GET":
            return Response(MeetingSerializer(selectors.meetings_for_case(case), many=True).data)
        # Aşama 2 (23.12.2026) — tek kayıt, iki kapı: `council_meeting` verilirse dosya o kurul
        # oturumunun gündemine alınır; verilmezse yeni oturum açılır.
        session_id = _to_int(request.data.get("council_meeting"))
        if session_id is not None:
            session = selectors.get_council_meeting(session_id)
            if session is None:
                raise NotFound("Kurul toplantısı bulunamadı.")
            with _service_errors():
                joined = council_cases.add_case_to_session(
                    session,
                    case,
                    substitute_member_ids=_int_list(request.data.get("substitute_member_ids")),
                    acting_chair_member_id=_to_int(request.data.get("acting_chair_member_id")),
                    notes=str(request.data.get("notes", "")),
                )
            return Response(MeetingSerializer(joined).data, status=201)
        with _service_errors():
            meeting = council_cases.record_case_session(
                case,
                meeting_date=_parse_date(request.data.get("meeting_date")),
                attendee_member_ids=[int(i) for i in request.data.get("attendee_member_ids", [])],
                notes=str(request.data.get("notes", "")),
                chair_absent=_parse_bool(request.data.get("chair_absent")),
                acting_chair_member_id=_to_int(request.data.get("acting_chair_member_id")),
            )
        return Response(MeetingSerializer(meeting).data, status=201)

    @action(detail=True, methods=["delete"], url_path=r"meeting/(?P<meeting_id>[0-9]+)")
    def delete_meeting(
        self, request: Request, pk: str | None = None, meeting_id: str = ""
    ) -> Response:
        """Yanlış girilen kurul toplantısı kaydını siler (kapalı dosyada reddedilir)."""
        case = _get_case_or_404(pk)
        meeting = selectors.get_meeting_for_case(case, int(meeting_id))
        if meeting is None:
            raise NotFound("Toplantı kaydı bulunamadı.")
        with _service_errors():
            council_cases.remove_case_from_session(meeting, drop_empty=True)
        return Response(status=204)

    @action(detail=True, methods=["get", "post"], url_path="participants")
    def participants(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        if request.method == "GET":
            return Response(
                ParticipantSerializer(selectors.participants_for_case(case), many=True).data
            )
        raw_person = str(request.data.get("person_id", "") or "")
        with _service_errors():
            participant = services.add_participant(
                case,
                role=str(request.data.get("role", "")),
                person_type=str(request.data.get("person_type", "")),
                person_id=int(raw_person) if raw_person.isdigit() else None,
                external_name=str(request.data.get("external_name", "")),
                external_title=str(request.data.get("external_title", "")),
                notes=str(request.data.get("notes", "")),
            )
        return Response(ParticipantSerializer(participant).data, status=201)

    @action(detail=True, methods=["delete"], url_path=r"participants/(?P<prt>[0-9]+)")
    def delete_participant(
        self, request: Request, pk: str | None = None, prt: str = ""
    ) -> Response:
        case = _get_case_or_404(pk)
        participant = selectors.get_participant(case, int(prt))
        if participant is None:
            raise NotFound("Katılımcı bulunamadı.")
        with _service_errors():
            services.remove_participant(participant)
        return Response(status=204)

    @action(detail=True, methods=["get", "post"], url_path="warnings")
    def warnings(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        if request.method == "GET":
            return Response(WarningSerializer(selectors.warnings_for_case(case), many=True).data)
        with _service_errors():
            warning = services.issue_warning(
                case,
                student_id=int(request.data.get("student", 0)),
                warning_date=_parse_date(request.data.get("warning_date")),
                summary=str(request.data.get("summary", "")),
            )
        return Response(WarningSerializer(warning).data, status=201)

    @action(detail=True, methods=["delete"], url_path=r"warnings/(?P<wrn>[0-9]+)")
    def warning_delete(self, request: Request, pk: str | None = None, wrn: str = "") -> Response:
        """Yanlış girilen müdür uyarısı kaydını siler (öğrenci başına tek kayıt kuralı)."""
        case = _get_case_or_404(pk)
        warning = selectors.warnings_for_case(case).filter(pk=int(wrn)).first()
        if warning is None:
            raise NotFound("Uyarı kaydı bulunamadı.")
        with _service_errors():
            services.delete_warning(warning)
        return Response(status=204)

    @action(detail=True, methods=["get"], url_path="triage-suggestion")
    def triage_suggestion(self, request: Request, pk: str | None = None) -> Response:
        """Dosyadaki her suçlanan için md. 157/7/166 triaj önerisi (Dal A/B)."""
        case = _get_case_or_404(pk)
        out = []
        for sid in selectors.accused_student_ids(case):
            history = selectors.student_discipline_history(sid, exclude_case_id=case.pk)
            out.append(
                {
                    "student_id": history.student_id,
                    "warning_count": history.warning_count,
                    "penalty_count": history.penalty_count,
                    "should_route_to_committee": history.should_route_to_committee,
                }
            )
        return Response(out)

    # ----------------------------------------------------------------- kararlar
    @action(detail=True, methods=["get", "post"], url_path="decisions")
    def decisions(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        if request.method == "GET":
            # OYS zarfı (F4 FE paritesi): kararlar + öğrenci başına davranış puanı (md. 170).
            points = {
                str(link.student_id): selectors.behavior_point_for_student(link.student_id)
                for link in case.case_students.all()
            }
            # md. 166 (kullanıcı kararı 26.09.2026): öğrencinin bu öğretim yılındaki en ağır
            # yürürlükteki cezası — form "bir derece ağır ceza" uyarısı + gerekçe alanı için.
            today = timezone.localdate()
            md166_priors: dict[str, dict[str, object]] = {}
            for link in case.case_students.all():
                prior = selectors.same_year_prior_penalty(
                    link.student_id, today, exclude_case_id=case.pk
                )
                if prior is not None:
                    md166_priors[str(link.student_id)] = {
                        "penalty_type": prior.penalty_type,
                        "penalty_type_display": prior.get_penalty_type_display(),
                        "decision_no": prior.decision_no,
                        "decision_date": prior.decision_date.isoformat(),
                    }
            return Response(
                {
                    "decisions": DecisionSerializer(
                        selectors.decisions_for_case(case), many=True
                    ).data,
                    "behavior_points": points,
                    "md166_priors": md166_priors,
                }
            )
        req = DecisionSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        data = dict(req.validated_data)
        student = data.pop("student")
        with _service_errors():
            decision = services.record_decision(
                case,
                student_id=student.pk,
                penalty_type=data["penalty_type"],
                # S8: karar toplantıya bağlı girilir; tarih toplantı tarihidir. `meeting`
                # verilmezse servis dosyanın TEK toplantısını seçer; `decision_date`
                # gönderilirse toplantı tarihine eşit olmalıdır.
                meeting=data.get("meeting"),
                decision_date=data.get("decision_date"),
                suspension_days=data.get("suspension_days"),
                enforcement_start_date=data.get("enforcement_start_date"),
                statute_ref=data.get("statute_ref", ""),
                penalty_detail=data.get("penalty_detail", ""),
                decision_no=data.get("decision_no", ""),
                notes=data.get("notes", ""),
                md166_override_reason=data.get("md166_override_reason", ""),
            )
        return Response(DecisionSerializer(decision).data, status=201)

    @action(detail=True, methods=["patch", "delete"], url_path=r"decisions/(?P<did>[0-9]+)")
    def decision_edit_delete(
        self, request: Request, pk: str | None = None, did: str = ""
    ) -> Response:
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        if request.method == "DELETE":
            with _service_errors():
                services.delete_decision(decision)
            return Response(status=204)
        # Kısmi PATCH: verilmeyen alan MEVCUT değerini korur (yalnız-not
        # güncellemesi uzaklaştırma günlerini/uygulama tarihini silmemeli).
        raw_days = request.data.get("suspension_days", decision.suspension_days)
        suspension_days = _to_int(str(raw_days)) if raw_days is not None else None
        if "enforcement_start_date" in request.data:
            raw_esd = request.data.get("enforcement_start_date")
            enforcement_start = _parse_date(raw_esd) if raw_esd else None
        else:
            enforcement_start = decision.enforcement_start_date
        # S8: `meeting` gönderildiyse karar o toplantıya bağlanır (tarih toplantı tarihine
        # geçer). Verilmeyen tarih serviste korunur (bağlı kararda toplantı tarihi).
        meeting_kwargs: dict[str, Any] = {}
        if "meeting" in request.data:
            raw_meeting = request.data.get("meeting")
            if raw_meeting in (None, ""):
                meeting_kwargs["meeting"] = None
            else:
                meeting_kwargs["meeting"] = _get_meeting_or_400(case, raw_meeting)
        raw_date = request.data.get("decision_date")
        with _service_errors():
            services.update_decision(
                decision,
                penalty_type=str(request.data.get("penalty_type", decision.penalty_type)),
                decision_date=_parse_date(raw_date) if raw_date else None,
                **meeting_kwargs,
                suspension_days=suspension_days,
                enforcement_start_date=enforcement_start,
                statute_ref=str(request.data.get("statute_ref", decision.statute_ref)),
                penalty_detail=str(request.data.get("penalty_detail", decision.penalty_detail)),
                decision_no=str(request.data.get("decision_no", decision.decision_no)),
                notes=str(request.data.get("notes", decision.notes)),
                md166_override_reason=(
                    str(request.data["md166_override_reason"])
                    if "md166_override_reason" in request.data
                    else None
                ),
            )
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["post"], url_path=r"decisions/(?P<did>[0-9]+)/meeting")
    def decision_meeting(self, request: Request, pk: str | None = None, did: str = "") -> Response:
        """Kararı AYNI tarihli başka bir toplantı kaydına bağlar (S8 — tarih değişmez)."""
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        meeting = _get_meeting_or_400(case, request.data.get("meeting"))
        with _service_errors():
            services.rebind_decision_meeting(decision, meeting)
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["post"], url_path=r"decisions/(?P<did>[0-9]+)/restore")
    def decision_restore(self, request: Request, pk: str | None = None, did: str = "") -> Response:
        case = _get_case_or_404(pk)
        decision = selectors.get_any_decision(case, int(did))
        if decision is None:
            raise NotFound("Karar bulunamadı.")
        with _service_errors():
            services.restore_decision(decision)
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["get"], url_path="decisions/deleted")
    def decisions_deleted(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        return Response(DecisionSerializer(selectors.deleted_decisions(case), many=True).data)

    @action(detail=True, methods=["post"], url_path=r"decisions/(?P<did>[0-9]+)/approve")
    def decision_approve(self, request: Request, pk: str | None = None, did: str = "") -> Response:
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        approved_on = request.data.get("approved_on")
        with _service_errors():
            raw_mod_days = request.data.get("modified_suspension_days")
            services.set_decision_approval(
                decision,
                approval_status=str(request.data.get("approval_status", "")),
                approved_on=(_parse_date(approved_on) if approved_on else None),
                modified_penalty_type=str(request.data.get("modified_penalty_type") or ""),
                modified_suspension_days=(
                    _to_int(str(raw_mod_days)) if raw_mod_days not in (None, "") else None
                ),
            )
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["post"], url_path=r"decisions/(?P<did>[0-9]+)/review")
    def decision_review(self, request: Request, pk: str | None = None, did: str = "") -> Response:
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        with _service_errors():
            services.record_principal_review(
                decision,
                action=str(request.data.get("action", "")),
                reason=str(request.data.get("reason", "")),
                decided_on=_parse_date(request.data.get("decided_on")),
            )
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["post"], url_path=r"decisions/(?P<did>[0-9]+)/notify")
    def decision_notify(self, request: Request, pk: str | None = None, did: str = "") -> Response:
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        with _service_errors():
            services.notify_decision(
                decision,
                notified_on=_parse_date(request.data.get("notified_on")),
                notification_method=str(request.data.get("notification_method", "")),
            )
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["post"], url_path=r"decisions/(?P<did>[0-9]+)/e-school")
    def decision_e_school(self, request: Request, pk: str | None = None, did: str = "") -> Response:
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        with _service_errors():
            services.confirm_e_school_entry(
                decision,
                processed_on=_parse_date(request.data.get("processed_on")),
            )
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["post"], url_path=r"decisions/(?P<did>[0-9]+)/narrative")
    def decision_narrative(
        self, request: Request, pk: str | None = None, did: str = ""
    ) -> Response:
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        req = DecisionNarrativeSerializer(data=request.data)
        req.is_valid(raise_exception=True)
        data = dict(req.validated_data)
        kwargs: dict[str, Any] = {}
        if "enforcement_start_date" in data:
            kwargs["enforcement_start_date"] = data.pop("enforcement_start_date")
        if "student_birth_date" in data:
            kwargs["student_birth_date"] = data.pop("student_birth_date")
        with _service_errors():
            update_decision_narrative(decision, fields=data, **kwargs)
        return Response(DecisionSerializer(decision).data)

    @action(
        detail=True,
        methods=["post"],
        url_path=r"decisions/(?P<did>[0-9]+)/recompile-prior-penalties",
    )
    def decision_recompile_prior_penalties(
        self, request: Request, pk: str | None = None, did: str = ""
    ) -> Response:
        """S11c — EK-1 "önceki cezalar" özetini güncel durumdan yeniden derler (açık dosya)."""
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        with _service_errors():
            services.recompile_prior_penalties(decision)
        return Response(DecisionSerializer(decision).data)

    @action(detail=True, methods=["get", "post"], url_path=r"decisions/(?P<did>[0-9]+)/appeals")
    def decision_appeals(self, request: Request, pk: str | None = None, did: str = "") -> Response:
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        if request.method == "GET":
            return Response(
                AppealSerializer(selectors.appeals_for_decision(decision), many=True).data
            )
        with _service_errors():
            appeal = services.file_appeal(
                decision,
                filed_on=_parse_date(request.data.get("filed_on")),
                filed_by_role=str(request.data.get("filed_by_role", "")),
                filed_by_name=str(request.data.get("filed_by_name", "")),
            )
        return Response(AppealSerializer(appeal).data, status=201)

    @action(detail=True, methods=["post"], url_path=r"appeals/(?P<aid>[0-9]+)/forward")
    def appeal_forward(self, request: Request, pk: str | None = None, aid: str = "") -> Response:
        case = _get_case_or_404(pk)
        appeal = selectors.get_appeal_by_id(int(aid))
        if appeal is None or appeal.decision.case_id != case.pk:
            raise NotFound("İtiraz bulunamadı.")
        with _service_errors():
            services.forward_appeal(
                appeal,
                forwarded_on=_parse_date(request.data.get("forwarded_on")),
            )
        return Response(AppealSerializer(appeal).data)

    @action(detail=True, methods=["post"], url_path=r"appeals/(?P<aid>[0-9]+)/resolve")
    def appeal_resolve(self, request: Request, pk: str | None = None, aid: str = "") -> Response:
        case = _get_case_or_404(pk)
        appeal = selectors.get_appeal_by_id(int(aid))
        if appeal is None or appeal.decision.case_id != case.pk:
            raise NotFound("İtiraz bulunamadı.")
        with _service_errors():
            raw_new_days = request.data.get("new_suspension_days")
            services.resolve_appeal(
                appeal,
                result=str(request.data.get("result", "")),
                resulted_on=_parse_date(request.data.get("resulted_on")),
                result_notes=str(request.data.get("result_notes", "")),
                new_penalty_type=str(request.data.get("new_penalty_type") or ""),
                new_suspension_days=(
                    _to_int(str(raw_new_days)) if raw_new_days not in (None, "") else None
                ),
            )
        return Response(AppealSerializer(appeal).data)

    @action(
        detail=True,
        methods=["post", "delete"],
        url_path=r"decisions/(?P<did>[0-9]+)/penalty-removal",
    )
    def decision_penalty_removal(
        self, request: Request, pk: str | None = None, did: str = ""
    ) -> Response:
        """md. 171/2 — öğretmenler kurulunca ceza kaldırma + puan iadesi (DELETE: geri al)."""
        case = _get_case_or_404(pk)
        decision = _get_decision_or_404(case, did)
        with _service_errors():
            if request.method == "DELETE":
                services.undo_penalty_removal(decision)
            else:
                services.remove_penalty(
                    decision,
                    removed_on=_parse_date(request.data.get("removed_on")),
                    note=str(request.data.get("note", "")),
                )
        return Response(DecisionSerializer(decision).data)

    # ------------------------------------------------------- uzatma/tedbir
    @action(detail=True, methods=["get", "post"], url_path="extensions")
    def extensions(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        if request.method == "GET":
            # OYS zarfı (F4 FE paritesi): uzatmalar + kurula geliş/karar son günü (md. 192/3).
            referred_on = selectors.committee_referred_on(case)
            deadline = selectors.committee_decision_deadline(case)
            return Response(
                {
                    "extensions": ExtensionSerializer(
                        selectors.extensions_for_case(case), many=True
                    ).data,
                    "committee_referred_on": referred_on.isoformat() if referred_on else None,
                    "committee_decision_deadline": deadline.isoformat() if deadline else None,
                }
            )
        with _service_errors():
            extension = services.create_extension(
                case,
                requested_days=int(request.data.get("requested_days", 0)),
                reason=str(request.data.get("reason", "")),
                decided_on=_parse_date(request.data.get("decided_on")),
                notes=str(request.data.get("notes", "")),
            )
        return Response(ExtensionSerializer(extension).data, status=201)

    @action(detail=True, methods=["delete"], url_path=r"extensions/(?P<ext>[0-9]+)")
    def extension_delete(self, request: Request, pk: str | None = None, ext: str = "") -> Response:
        """Onaylanmamış süre uzatmasını siler (yanlış giriş / müdür onay vermedi)."""
        case = _get_case_or_404(pk)
        extension = selectors.get_extension(case, int(ext))
        if extension is None:
            raise NotFound("Süre uzatması bulunamadı.")
        with _service_errors():
            services.delete_extension(extension)
        return Response(status=204)

    @action(detail=True, methods=["post"], url_path=r"extensions/(?P<ext>[0-9]+)/approve")
    def extension_approve(self, request: Request, pk: str | None = None, ext: str = "") -> Response:
        case = _get_case_or_404(pk)
        extension = selectors.get_extension(case, int(ext))
        if extension is None:
            raise NotFound("Süre uzatması bulunamadı.")
        with _service_errors():
            services.approve_extension(
                extension,
                approved_on=_parse_date(request.data.get("approved_on")),
            )
        return Response(ExtensionSerializer(extension).data)

    @action(detail=True, methods=["get", "post"], url_path="precautions")
    def precautions(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        if request.method == "GET":
            return Response(
                PrecautionSerializer(selectors.precautions_for_case(case), many=True).data
            )
        with _service_errors():
            precaution = services.create_precaution(
                case,
                student_id=int(request.data.get("student", 0)),
                start_date=_parse_date(request.data.get("start_date")),
                requested_days=int(request.data.get("requested_days", 0)),
                reason=str(request.data.get("reason", "")),
                mne_notified=_parse_bool(request.data.get("mne_notified")),
                notes=str(request.data.get("notes", "")),
            )
        return Response(PrecautionSerializer(precaution).data, status=201)

    @action(detail=True, methods=["post"], url_path=r"precautions/(?P<prc>[0-9]+)/lift")
    def precaution_lift(self, request: Request, pk: str | None = None, prc: str = "") -> Response:
        case = _get_case_or_404(pk)
        precaution = selectors.get_precaution(case, int(prc))
        if precaution is None:
            raise NotFound("Tedbir bulunamadı.")
        with _service_errors():
            services.lift_precaution(
                precaution,
                lifted_on=_parse_date(request.data.get("lifted_on")),
                expired=_parse_bool(request.data.get("expired")),
            )
        return Response(PrecautionSerializer(precaution).data)

    @action(detail=True, methods=["post"], url_path=r"precautions/(?P<prc>[0-9]+)/extend")
    def precaution_extend(self, request: Request, pk: str | None = None, prc: str = "") -> Response:
        case = _get_case_or_404(pk)
        precaution = selectors.get_precaution(case, int(prc))
        if precaution is None:
            raise NotFound("Tedbir bulunamadı.")
        with _service_errors():
            services.extend_precaution(
                precaution,
                additional_days=int(request.data.get("additional_days", 0)),
                mne_notified=_parse_bool(request.data.get("mne_notified")),
            )
        return Response(PrecautionSerializer(precaution).data)

    # ------------------------------------------------------------------ evrak
    @action(detail=True, methods=["get", "post"], url_path="documents")
    def documents(self, request: Request, pk: str | None = None) -> Response:
        """GET: evrak zaman çizelgesi (ana + alt). POST: elle/harici evrak kütüğü kaydı."""
        case = _get_case_or_404(pk)
        if request.method == "GET":
            timeline = selectors.document_timeline(case)
            return Response(GeneratedDocumentSerializer(timeline, many=True).data)
        raw_student = str(request.data.get("student", "") or "")
        raw_parent = str(request.data.get("parent_document", "") or "")
        with _service_errors():
            record = services.log_generated_document(
                case,
                document_type=str(request.data.get("document_type", "OTHER")),
                title=str(request.data.get("title", "")),
                generated_on=_parse_date(request.data.get("generated_on")),
                document_no=str(request.data.get("document_no", "")),
                student_id=_to_int(raw_student) if raw_student else None,
                source_label=str(request.data.get("source_label", "")),
                source_name=str(request.data.get("source_name", "")),
                notes=str(request.data.get("notes", "")),
                page_count=_to_int(str(request.data.get("page_count", 1))) or 1,
                parent_document_id=_to_int(raw_parent) if raw_parent else None,
            )
        return Response(GeneratedDocumentSerializer(record).data, status=201)

    @action(detail=True, methods=["post"], url_path="documents/generate")
    def documents_generate(self, request: Request, pk: str | None = None) -> FileResponse:
        """Belge üretir (WeasyPrint PDF) ve izlenebilirse kütüğe kaydeder.

        Geçici alanlar (ifade/savunma gövdesi, davranış özeti, üst kurul karar
        bilgileri) DB'ye YAZILMAZ — yalnız PDF'e basılır (no-trace; KVKK).
        """
        case = _get_case_or_404(pk)
        data = request.data
        # Dizi pusulası bu uçtan üretilmez (OYS paritesi): fihrist KAPAKTIR, kütüğe
        # yazılmaz — ayrı GET documents/index-sheet ucu log=False üretir.
        if str(data.get("document_type", "")) == DocumentType.INDEX_SHEET:
            raise drf_serializers.ValidationError(
                "Dizi pusulası bu uçtan üretilmez; GET documents/index-sheet kullanın."
            )
        raw_student = str(data.get("student", "") or "")
        raw_participant = str(data.get("participant", "") or "")
        raw_stmt_date = data.get("statement_date")
        raw_board_date = data.get("board_decision_date")
        with _service_errors():
            pdf_bytes, record = doc_engine.generate_document(
                case,
                document_type=str(data.get("document_type", "")),
                generated_on=_parse_date(data.get("generated_on")),
                recipient=str(data.get("recipient", doc_engine.RECIPIENT_STUDENT)),
                student_id=_to_int(raw_student) if raw_student else None,
                participant_id=_to_int(raw_participant) if raw_participant else None,
                statement_date=_parse_date(raw_stmt_date) if raw_stmt_date else None,
                statement_time=str(data.get("statement_time", "")),
                statement_place=str(data.get("statement_place", "")),
                statement_subject=str(data.get("statement_subject", "")),
                statement_body=str(data.get("statement_body", "")),
                behavior_summary=str(data.get("behavior_summary", "")),
                notice_kind=str(data.get("notice_kind", "")),
                board_authority=str(data.get("board_authority", "")),
                board_decision_no=str(data.get("board_decision_no", "")),
                board_decision_date=_parse_date(raw_board_date) if raw_board_date else None,
                board_outcome=str(data.get("board_outcome", "")),
                result_summary=str(data.get("result_summary", "")),
                variant=str(data.get("variant", "")),
                vote_basis=str(data.get("vote_basis", "")),
                document_no=str(data.get("document_no", "")),
                title=str(data.get("title", "")),
                source_label=str(data.get("source_label", "")),
                # OYS paritesi (KVKK): API'den üretilen resmî belge DAİMA kütüğe
                # yazılır — istemci kapatamaz (multipart "false" tuzağı da kalkar).
                log=True,
            )
        from io import BytesIO

        filename = record.stored_filename if record is not None else f"{case.case_no}-belge.pdf"
        response = FileResponse(
            BytesIO(pdf_bytes), filename=filename, content_type="application/pdf"
        )
        response["Content-Disposition"] = f'inline; filename="{filename}"'
        if record is not None:
            response["X-Document-Id"] = str(record.pk)
        return response

    @action(detail=True, methods=["get"], url_path="documents/index-sheet")
    def documents_index_sheet(self, request: Request, pk: str | None = None) -> FileResponse:
        """Dizi pusulası (fihrist kapağı) — kütüğe YAZILMADAN üretilir (OYS paritesi)."""
        from io import BytesIO

        case = _get_case_or_404(pk)
        with _service_errors():
            pdf_bytes, _record = doc_engine.generate_document(
                case,
                document_type=DocumentType.INDEX_SHEET,
                generated_on=timezone.localdate(),
                log=False,
            )
        filename = f"{case.case_no}-dizi-pusulasi.pdf"
        response = FileResponse(
            BytesIO(pdf_bytes), filename=filename, content_type="application/pdf"
        )
        response["Content-Disposition"] = f'inline; filename="{filename}"'
        return response

    @action(detail=True, methods=["patch"], url_path="documents/reorder")
    def documents_reorder(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        raw = request.data.get("document_ids")  # OYS gövde anahtarı (FE api.ts paritesi)
        if not isinstance(raw, list) or not raw:
            raise drf_serializers.ValidationError(
                "document_ids: istenen sırada belge id listesi zorunludur."
            )
        ordered_ids = [i for i in (_to_int(str(x)) for x in raw) if i is not None]
        if len(ordered_ids) != len(raw):
            raise drf_serializers.ValidationError("document_ids yalnız sayısal id içermelidir.")
        with _service_errors():
            services.reorder_documents(case, ordered_ids=ordered_ids)
        return Response(
            GeneratedDocumentSerializer(selectors.document_timeline(case), many=True).data
        )

    @action(detail=True, methods=["get"], url_path="documents/deleted")
    def documents_deleted(self, request: Request, pk: str | None = None) -> Response:
        case = _get_case_or_404(pk)
        return Response(
            GeneratedDocumentSerializer(selectors.deleted_documents(case), many=True).data
        )

    @action(detail=True, methods=["patch", "delete"], url_path=r"documents/(?P<doc>[0-9]+)")
    def document_edit_delete(
        self, request: Request, pk: str | None = None, doc: str = ""
    ) -> Response:
        case = _get_case_or_404(pk)
        doc_id = _to_int(doc)
        record = selectors.get_document(case, doc_id) if doc_id is not None else None
        if record is None:
            raise NotFound("Belge kaydı bulunamadı.")
        if request.method == "DELETE":
            with _service_errors():
                services.delete_document(record)
            return Response(status=204)
        kwargs: dict[str, Any] = {}
        for field in ("page_count", "title", "notes", "source_label", "source_name"):
            if field not in request.data:
                continue
            value = request.data.get(field)
            if field == "page_count":
                parsed = _to_int(str(value))
                if parsed is None or parsed < 1:
                    raise drf_serializers.ValidationError(
                        "page_count 1 veya daha büyük bir sayı olmalıdır."
                    )
                kwargs[field] = parsed
            else:
                if value is not None and not isinstance(value, str):
                    raise drf_serializers.ValidationError(f"{field} metin olmalıdır.")
                kwargs[field] = value
        with _service_errors():
            services.update_document(record, **kwargs)
        return Response(GeneratedDocumentSerializer(record).data)

    @action(detail=True, methods=["post"], url_path=r"documents/(?P<doc>[0-9]+)/restore")
    def document_restore(self, request: Request, pk: str | None = None, doc: str = "") -> Response:
        case = _get_case_or_404(pk)
        doc_id = _to_int(doc)
        record = selectors.get_any_document(case, doc_id) if doc_id is not None else None
        if record is None:
            raise NotFound("Belge kaydı bulunamadı.")
        with _service_errors():
            services.restore_document(record)
        return Response(GeneratedDocumentSerializer(record).data)

    @action(detail=True, methods=["get"], url_path=r"documents/(?P<doc>[0-9]+)/download")
    def document_download(
        self, request: Request, pk: str | None = None, doc: str = ""
    ) -> FileResponse:
        """Saklanan PDF kopyasını indirir; soft-delete edilmiş evraklar da erişilebilir."""
        from io import BytesIO

        case = _get_case_or_404(pk)
        doc_id = _to_int(doc)
        record = selectors.get_any_document(case, doc_id) if doc_id is not None else None
        if record is None:
            raise NotFound("Belge kaydı bulunamadı.")
        if record.stored_pdf_size < 1 or not record.stored_pdf_b64:
            raise NotFound("Bu belge için saklanmış PDF kopyası bulunmuyor.")
        try:
            pdf_bytes = base64.b64decode(record.stored_pdf_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise drf_serializers.ValidationError(
                "Saklanan PDF kopyası okunamadı; yedekten geri yükleme gerekebilir."
            ) from exc
        if len(pdf_bytes) != record.stored_pdf_size or not pdf_bytes.startswith(b"%PDF"):
            raise drf_serializers.ValidationError(
                "Saklanan PDF kopyasının bütünlük denetimi başarısız."
            )
        filename = record.stored_filename or f"{case.case_no}-belge-{record.pk}.pdf"
        response = FileResponse(
            BytesIO(pdf_bytes), filename=filename, content_type="application/pdf"
        )
        response["Content-Disposition"] = f'inline; filename="{filename}"'
        return response


# ---------------------------------------------------------------------------
# Kurul tanımı (aktif yıl) — OYS DisciplineCommitteeView yüzeyi
# ---------------------------------------------------------------------------
class DisciplineCommitteeView(APIView):
    def get(self, request: Request) -> Response:
        committee = selectors.get_active_committee()
        if committee is None:
            return Response(status=204)  # aktif yıl için kurul tanımsız
        return Response(CommitteeSerializer(committee).data)

    def post(self, request: Request) -> Response:
        with _service_errors():
            committee = services.create_committee(
                school_year_id=int(request.data.get("school_year", 0)),
                chair_id=int(request.data.get("chair", 0)),
                notes=str(request.data.get("notes", "")),
            )
        return Response(CommitteeSerializer(committee).data, status=201)


class DisciplineCommitteeActingChairOptionsView(APIView):
    """VEKÂLET KAYDI (S7) — toplantı formları için: başkan, başkan dosyada engelli mi, adaylar.

    `?case=<id>` verilirse o dosyanın şikâyetçi / zarar görenleri hesaba katılır (md. 191/2);
    adaylar kurulun asıl öğretmen üyeleridir (md. 188). Kurul tanımsızsa 204.
    """

    def get(self, request: Request) -> Response:
        committee = selectors.get_active_committee()
        if committee is None:
            return Response(status=204)
        raw_case = request.query_params.get("case")
        case = _get_case_or_404(raw_case) if raw_case else None
        return Response(services.acting_chair_options(committee, case))


class DisciplineCommitteeChairView(APIView):
    def post(self, request: Request) -> Response:
        committee = selectors.get_active_committee()
        if committee is None:
            raise NotFound("Aktif ders yılı için disiplin kurulu yok.")
        with _service_errors():
            services.set_committee_chair(committee, int(request.data.get("chair", 0)))
        return Response(CommitteeSerializer(committee).data)


class DisciplineCommitteeMemberAddView(APIView):
    def post(self, request: Request) -> Response:
        committee = selectors.get_active_committee()
        if committee is None:
            raise NotFound("Aktif ders yılı için disiplin kurulu yok.")
        raw_person = str(request.data.get("person_id", "") or "")
        with _service_errors():
            services.add_committee_member(
                committee,
                member_type=str(request.data.get("member_type", "")),
                person_id=int(raw_person) if raw_person.isdigit() else None,
                member_name=str(request.data.get("member_name", "")),
                is_substitute=_parse_bool(request.data.get("is_substitute")),
                order=int(request.data.get("order", 0)),
                title=str(request.data.get("title", "")),
            )
        # Kurul selector'dan prefetch'li geldi; argümansız refresh önbelleği
        # boşaltır, aksi hâlde yanıt yeni üyeyi taşımaz (FE listeyi bununla tazeler).
        committee.refresh_from_db()
        return Response(CommitteeSerializer(committee).data, status=201)


class DisciplineCommitteeMemberRemoveView(APIView):
    def delete(self, request: Request, member_id: int) -> Response:
        committee = selectors.get_active_committee()
        if committee is None:
            raise NotFound("Aktif ders yılı için disiplin kurulu yok.")
        member = selectors.get_committee_member(committee, member_id)
        if member is None:
            raise NotFound("Kurul üyesi bulunamadı.")
        services.remove_committee_member(member)
        return Response(status=204)


# ---------------------------------------------------------------------------
# Onur kurulu + onur belgeleri (honors-lite)
# ---------------------------------------------------------------------------
class HonorBoardView(APIView):
    def get(self, request: Request) -> Response:
        board = selectors.get_active_honor_board()
        if board is None:
            return Response(status=204)  # aktif yıl için onur kurulu tanımsız
        return Response(HonorBoardSerializer(board).data)

    def post(self, request: Request) -> Response:
        with _service_errors():
            board = services.create_honor_board(
                school_year_id=int(request.data.get("school_year", 0)),
                chair_id=int(request.data.get("chair", 0)),
                substitute_chair_id=_to_int(request.data.get("substitute_chair")),
                notes=str(request.data.get("notes", "")),
            )
        return Response(HonorBoardSerializer(board).data, status=201)


class HonorBoardChairView(APIView):
    def post(self, request: Request) -> Response:
        board = selectors.get_active_honor_board()
        if board is None:
            raise NotFound("Aktif ders yılı için onur kurulu yok.")
        with _service_errors():
            services.set_honor_board_chair(board, int(request.data.get("chair", 0)))
        return Response(HonorBoardSerializer(board).data)


class HonorBoardSubstituteChairView(APIView):
    def post(self, request: Request) -> Response:
        board = selectors.get_active_honor_board()
        if board is None:
            raise NotFound("Aktif ders yılı için onur kurulu yok.")
        with _service_errors():
            services.set_honor_board_substitute_chair(
                board,
                int(request.data.get("substitute_chair", 0)),
            )
        return Response(HonorBoardSerializer(board).data)


class HonorBoardMemberAddView(APIView):
    def post(self, request: Request) -> Response:
        board = selectors.get_active_honor_board()
        if board is None:
            raise NotFound("Aktif ders yılı için onur kurulu yok.")
        with _service_errors():
            services.add_honor_board_member(
                board,
                student_id=int(request.data.get("student", 0)),
                grade_level=request.data.get("grade_level"),
                is_second_chair=_parse_bool(request.data.get("is_second_chair")),
                is_substitute=_parse_bool(request.data.get("is_substitute")),
                order=int(request.data.get("order", 0)),
                title=str(request.data.get("title", "")),
                assembly_member_id=_to_int(request.data.get("assembly_member")),
            )
        # Bkz. DisciplineCommitteeMemberAddView: bayat prefetch önbelleği boşaltılır.
        board.refresh_from_db()
        return Response(HonorBoardSerializer(board).data, status=201)


class HonorBoardMemberRemoveView(APIView):
    def delete(self, request: Request, member_id: int) -> Response:
        board = selectors.get_active_honor_board()
        if board is None:
            raise NotFound("Aktif ders yılı için onur kurulu yok.")
        member = selectors.get_honor_board_member(board, member_id)
        if member is None:
            raise NotFound("Onur kurulu üyesi bulunamadı.")
        services.remove_honor_board_member(member)
        return Response(status=204)


class HonorGeneralAssemblyView(APIView):
    def get(self, request: Request) -> Response:
        raw_year = request.query_params.get("school_year")
        school_year_id = _to_int(raw_year)
        if school_year_id is None:
            active_year = okul_selectors.active_school_year()
            if active_year is None:
                return Response([])
            school_year_id = active_year.pk
        members = selectors.honor_general_assembly_members(school_year_id=school_year_id)
        return Response(HonorGeneralAssemblyMemberSerializer(members, many=True).data)

    def post(self, request: Request) -> Response:
        raw_year = request.data.get("school_year")
        school_year_id = _to_int(raw_year)
        if school_year_id is None:
            active_year = okul_selectors.active_school_year()
            if active_year is None:
                raise NotFound("Aktif ders yılı bulunamadı.")
            school_year_id = active_year.pk
        with _service_errors():
            member = services.add_general_assembly_member(
                school_year_id=school_year_id,
                student_id=int(request.data.get("student", 0)),
                effective_from=(
                    _parse_date(request.data.get("effective_from"))
                    if request.data.get("effective_from")
                    else None
                ),
                replaced_member_id=_to_int(request.data.get("replaced_member")),
            )
        return Response(HonorGeneralAssemblyMemberSerializer(member).data, status=201)


class HonorGeneralAssemblyMemberEndView(APIView):
    def post(self, request: Request, member_id: int) -> Response:
        member = selectors.get_honor_general_assembly_member(member_id)
        if member is None:
            raise NotFound("Onur Genel Kurulu üyesi bulunamadı.")
        with _service_errors():
            services.end_general_assembly_membership(
                member,
                effective_until=(
                    _parse_date(request.data.get("effective_until"))
                    if request.data.get("effective_until")
                    else None
                ),
                reason=str(request.data.get("reason", "")),
            )
        return Response(HonorGeneralAssemblyMemberSerializer(member).data)


class HonorGeneralAssemblyMemberCancelPlannedView(APIView):
    """Henüz göreve başlamamış temsilcilik kaydını (planlanan değişikliği) iptal eder."""

    def post(self, request: Request, member_id: int) -> Response:
        member = selectors.get_honor_general_assembly_member(member_id)
        if member is None:
            raise NotFound("Onur Genel Kurulu üyesi bulunamadı.")
        with _service_errors():
            services.cancel_planned_general_assembly_change(member)
        return Response(status=204)


class HonorComplianceView(APIView):
    def get(self, request: Request) -> Response:
        raw_year = request.query_params.get("school_year")
        school_year_id = _to_int(raw_year)
        if school_year_id is None:
            active_year = okul_selectors.active_school_year()
            if active_year is None:
                raise NotFound("Aktif ders yılı bulunamadı.")
            school_year_id = active_year.pk
        return Response(selectors.honor_compliance_status(school_year_id))


class HonorCertificateViewSet(viewsets.GenericViewSet[HonorCertificate]):
    serializer_class = HonorCertificateSerializer

    def get_queryset(self) -> Any:
        params = self.request.query_params
        year_raw = params.get("school_year", "")
        term_raw = params.get("school_term", "")
        student_raw = params.get("student", "")
        return selectors.honor_certificates(
            status=params.get("status", ""),
            school_year_id=int(year_raw) if year_raw.isdigit() else None,
            school_term_id=int(term_raw) if term_raw.isdigit() else None,
            student_id=int(student_raw) if student_raw.isdigit() else None,
        )

    def list(self, request: Request) -> Response:
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(HonorCertificateSerializer(page, many=True).data)

    def create(self, request: Request) -> Response:
        school_term_id = _to_int(request.data.get("school_term"))
        with _service_errors():
            certificate = services.propose_honor_certificate(
                student_id=int(request.data.get("student", 0)),
                proposer_role=str(request.data.get("proposer_role", "")),
                school_year_id=request.data.get("school_year"),
                school_term_id=school_term_id,
                criteria=request.data.get("criteria"),
                justification=str(request.data.get("justification", "")),
                proposer_name=str(request.data.get("proposer_name", "")),
            )
        return Response(HonorCertificateSerializer(certificate).data, status=201)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        certificate_id = _to_int(pk)
        certificate = (
            selectors.get_honor_certificate(certificate_id) if certificate_id is not None else None
        )
        if certificate is None:
            raise NotFound("Onur belgesi bulunamadı.")
        return Response(HonorCertificateSerializer(certificate).data)

    def _get(self, pk: str | None) -> HonorCertificate:
        certificate_id = _to_int(pk)
        certificate = (
            selectors.get_honor_certificate(certificate_id) if certificate_id is not None else None
        )
        if certificate is None:
            raise NotFound("Onur belgesi bulunamadı.")
        return certificate

    # Kurul kararları (uygun görüş / kabul / ret) bu uçlarda YOK: yalnız toplantı
    # gündeminden verilir — `council/meetings/<id>/agenda-items/<item>/decide/` (04.10.2026).

    @action(detail=True, methods=["post"], url_path="principal-approve")
    def principal_approve(self, request: Request, pk: str | None = None) -> Response:
        certificate = self._get(pk)
        with _service_errors():
            services.approve_honor_proposal_by_principal(
                certificate,
                decided_on=_parse_date(request.data.get("decided_on")),
                explanation=str(request.data.get("explanation", "")),
            )
        return Response(HonorCertificateSerializer(certificate).data)

    @action(detail=True, methods=["post"], url_path="principal-reject")
    def principal_reject(self, request: Request, pk: str | None = None) -> Response:
        certificate = self._get(pk)
        with _service_errors():
            services.reject_honor_proposal_by_principal(
                certificate,
                decided_on=_parse_date(request.data.get("decided_on")),
                reason=str(request.data.get("reason", "")),
            )
        return Response(HonorCertificateSerializer(certificate).data)

    @action(detail=True, methods=["post"], url_path="undo")
    def undo(self, request: Request, pk: str | None = None) -> Response:
        """Son adımı gerekçeyle geri alır (müdür onayı hariç; kullanıcı kararı M8)."""
        certificate = self._get(pk)
        with _service_errors():
            services.undo_honor_certificate_step(
                certificate, reason=str(request.data.get("reason", ""))
            )
        return Response(HonorCertificateSerializer(certificate).data)


# ---------------------------------------------------------------------------
# Karar defteri (CouncilMeeting)
# ---------------------------------------------------------------------------
class CouncilMeetingViewSet(viewsets.GenericViewSet[Any]):
    serializer_class = CouncilMeetingSerializer

    def get_queryset(self) -> Any:
        params = self.request.query_params
        year_raw = params.get("school_year", "")
        return selectors.list_council_meetings(
            council_type=params.get("council_type") or None,
            school_year_id=int(year_raw) if year_raw.isdigit() else None,
        )

    def list(self, request: Request) -> Response:
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(CouncilMeetingSerializer(page, many=True).data)

    def create(self, request: Request) -> Response:
        raw_case = request.data.get("discipline_case")
        with _service_errors():
            meeting = council_service.create_council_meeting(
                school_year_id=int(request.data.get("school_year", 0)),
                council_type=str(request.data.get("council_type", "")),
                meeting_date=_parse_date(request.data.get("meeting_date")),
                attendees=list(request.data.get("attendees", [])),
                agenda=str(request.data.get("agenda", "")),
                decision_text=str(request.data.get("decision_text", "")),
                decision_basis=str(request.data.get("decision_basis", "UNANIMITY")),
                notes=str(request.data.get("notes", "")),
                minutes_type=str(request.data.get("minutes_type", "GENERAL")),
                discipline_case_id=int(raw_case) if raw_case else None,
                honor_meeting_kind=str(request.data.get("honor_meeting_kind", "BOARD")),
                honor_certificate_ids=_int_list(request.data.get("honor_certificate_ids")),
                chair_absent=_parse_bool(request.data.get("chair_absent")),
                case_ids=_int_list(request.data.get("case_ids")),
            )
        refreshed = selectors.get_council_meeting(meeting.pk)
        return Response(CouncilMeetingSerializer(refreshed or meeting).data, status=201)

    def _get(self, pk: str | None) -> CouncilMeeting:
        meeting_id = _to_int(pk)
        meeting = selectors.get_council_meeting(meeting_id) if meeting_id is not None else None
        if meeting is None:
            raise NotFound("Tutanak bulunamadı.")
        return meeting

    def _fresh(self, meeting: CouncilMeeting) -> Response:
        # Gündem/katılımcı değişikliğinden sonra prefetch önbelleği bayatlar — tazele.
        return Response(CouncilMeetingSerializer(selectors.get_council_meeting(meeting.pk)).data)

    def retrieve(self, request: Request, pk: str | None = None) -> Response:
        return Response(CouncilMeetingSerializer(self._get(pk)).data)

    def partial_update(self, request: Request, pk: str | None = None) -> Response:
        meeting = self._get(pk)
        raw_date = request.data.get("meeting_date")
        with _service_errors():
            council_service.update_council_meeting(
                meeting,
                meeting_date=(_parse_date(raw_date) if raw_date else None),
                agenda=request.data.get("agenda"),
                decision_text=request.data.get("decision_text"),
                decision_basis=request.data.get("decision_basis"),
                notes=request.data.get("notes"),
                attendees=request.data.get("attendees"),
                chair_absent=(
                    _parse_bool(request.data.get("chair_absent"))
                    if "chair_absent" in request.data
                    else None
                ),
            )
        return self._fresh(meeting)

    def destroy(self, request: Request, pk: str | None = None) -> Response:
        meeting = self._get(pk)
        with _service_errors():
            council_service.delete_council_meeting(meeting)
        return Response(status=204)

    @action(detail=True, methods=["post"], url_path="agenda-items")
    def agenda_items(self, request: Request, pk: str | None = None) -> Response:
        """Onur belgesi tekliflerini gündeme alır (`honor_certificate_ids`)."""
        meeting = self._get(pk)
        with _service_errors():
            council_service.add_agenda_items(
                meeting,
                honor_certificate_ids=_int_list(request.data.get("honor_certificate_ids")),
            )
        return self._fresh(meeting)

    def _get_item(self, pk: str | None, item_id: str) -> CouncilAgendaItem:
        meeting = self._get(pk)
        parsed = _to_int(item_id)
        item = selectors.get_agenda_item(meeting.pk, parsed) if parsed is not None else None
        if item is None:
            raise NotFound("Gündem maddesi bulunamadı.")
        return item

    @action(detail=True, methods=["delete"], url_path=r"agenda-items/(?P<item_id>[0-9]+)")
    def agenda_item_remove(self, request: Request, item_id: str, pk: str | None = None) -> Response:
        item = self._get_item(pk, item_id)
        with _service_errors():
            council_service.remove_agenda_item(item)
        return self._fresh(item.meeting)

    @action(detail=True, methods=["post"], url_path=r"agenda-items/(?P<item_id>[0-9]+)/decide")
    def agenda_item_decide(self, request: Request, item_id: str, pk: str | None = None) -> Response:
        """Maddeyi toplantıda karara bağlar: outcome FAVORABLE/UNFAVORABLE (+ gerekçe)."""
        item = self._get_item(pk, item_id)
        with _service_errors():
            council_service.decide_agenda_item(
                item,
                outcome=str(request.data.get("outcome", "")),
                decision_text=str(request.data.get("decision_text", "")),
                decision_basis=str(request.data.get("decision_basis", "UNANIMITY")),
                dissent_note=str(request.data.get("dissent_note", "")),
            )
        return self._fresh(item.meeting)

    @action(detail=False, methods=["get"], url_path="agenda-candidates")
    def agenda_candidates(self, request: Request) -> Response:
        """Gündeme alınmayı bekleyen teklifler (`council_type`, isteğe bağlı `school_year`)."""
        year_id = _to_int(request.query_params.get("school_year"))
        if year_id is None:
            active_year = okul_selectors.active_school_year()
            if active_year is None:
                return Response([])
            year_id = active_year.pk
        candidates = selectors.honor_agenda_candidates(
            council_type=str(request.query_params.get("council_type", "")),
            school_year_id=year_id,
        )
        return Response(HonorCertificateSerializer(candidates, many=True).data)

    # ---------------------------------------------- oturumdaki dosyalar (Aşama 2)
    @action(detail=False, methods=["get"], url_path="awaiting-cases")
    def awaiting_cases(self, request: Request) -> Response:
        """Kurul gündemini bekleyen disiplin dosyaları (en eski sevk önce)."""
        return Response(
            [
                {
                    "id": case.pk,
                    "case_no": case.case_no,
                    "students": [link.student.full_name for link in case.case_students.all()],
                    "referred_on": referred_on.isoformat(),
                    "decision_deadline": (
                        deadline.isoformat()
                        if (deadline := selectors.committee_decision_deadline(case)) is not None
                        else None
                    ),
                    # Gündeme alındığı, bugün ya da ileri tarihli toplantılar.
                    "meetings": [
                        {"id": s.pk, "meeting_no_display": s.meeting_no_display}
                        for s in selectors.upcoming_sessions_for_case(case)
                    ],
                }
                for case, referred_on in selectors.cases_awaiting_committee()
            ]
        )

    @action(detail=True, methods=["post"], url_path="cases")
    def cases(self, request: Request, pk: str | None = None) -> Response:
        """Dosyayı oturumun gündemine alır."""
        session = self._get(pk)
        case = _get_case_or_404(str(request.data.get("case", "")))
        with _service_errors():
            council_cases.add_case_to_session(
                session,
                case,
                substitute_member_ids=_int_list(request.data.get("substitute_member_ids")),
                acting_chair_member_id=_to_int(request.data.get("acting_chair_member_id")),
            )
        return self._fresh(session)

    @action(detail=True, methods=["get"], url_path="case-preview")
    def case_preview(self, request: Request, pk: str | None = None) -> Response:
        """Dosya bu oturumda görüşülürse katılanlar, katılamayanlar, yedekler (`?case=`)."""
        session = self._get(pk)
        case = _get_case_or_404(request.query_params.get("case"))
        with _service_errors():
            return Response(council_cases.case_attendance_preview(session, case))

    def _get_case_item(self, pk: str | None, item_id: str) -> DisciplineMeeting:
        session = self._get(pk)
        for item in council_cases.linked_case_meetings(session):
            if str(item.pk) == item_id:
                return item
        raise NotFound("Dosya bu toplantının gündeminde bulunamadı.")

    @action(detail=True, methods=["patch", "delete"], url_path=r"cases/(?P<item_id>[0-9]+)")
    def case_item(self, request: Request, item_id: str, pk: str | None = None) -> Response:
        """Dosyanın katılımını / karar esasını / karşı görüşünü düzeltir ya da gündemden çıkarır."""
        item = self._get_case_item(pk, item_id)
        with _service_errors():
            if request.method == "DELETE":
                council_cases.remove_case_from_session(item)
            else:
                data = request.data
                council_cases.update_case_attendance(
                    item,
                    substitute_member_ids=(
                        _int_list(data.get("substitute_member_ids"))
                        if "substitute_member_ids" in data
                        else None
                    ),
                    acting_chair_member_id=_to_int(data.get("acting_chair_member_id")),
                    decision_basis=data.get("decision_basis"),
                    dissent_note=data.get("dissent_note"),
                )
        return self._fresh(self._get(pk))

    @action(detail=True, methods=["get"], url_path=r"cases/(?P<item_id>[0-9]+)/minutes")
    def case_minutes(self, request: Request, item_id: str, pk: str | None = None) -> FileResponse:
        """Oturumdaki tek dosyanın karar defteri tutanağı — içerik DB'de saklanmaz."""
        from io import BytesIO

        item = self._get_case_item(pk, item_id)
        with _service_errors():
            pdf_bytes = doc_engine.render_case_session_minutes(item)
        session = item.council_meeting
        number = session.meeting_no_display if session is not None else ""
        filename = f"kurul-toplanti-tutanagi-{number}-{item.case.case_no}.pdf"
        response = FileResponse(
            BytesIO(pdf_bytes), filename=filename, content_type="application/pdf"
        )
        response["Content-Disposition"] = f'inline; filename="{filename}"'
        return response

    @action(detail=False, methods=["get"], url_path="prefill")
    def prefill(self, request: Request) -> Response:
        return Response(
            council_service.prefill_attendees(
                str(request.query_params.get("council_type", "")),
                honor_meeting_kind=str(request.query_params.get("honor_meeting_kind", "BOARD")),
            )
        )

    @action(detail=True, methods=["get"], url_path="minutes")
    def minutes(self, request: Request, pk: str | None = None) -> FileResponse:
        """Tutanağı PDF'e döker (md. 184, 196) — içerik DB'de saklanmaz."""
        meeting_id = _to_int(pk)
        meeting = selectors.get_council_meeting(meeting_id) if meeting_id is not None else None
        if meeting is None:
            raise NotFound("Tutanak bulunamadı.")
        from io import BytesIO

        pdf_bytes = doc_engine.render_council_meeting_minutes(meeting)
        filename = f"kurul-toplanti-tutanagi-{meeting.meeting_no_display}.pdf"
        response = FileResponse(
            BytesIO(pdf_bytes), filename=filename, content_type="application/pdf"
        )
        response["Content-Disposition"] = f'inline; filename="{filename}"'
        return response

    @action(detail=False, methods=["get"], url_path="case-options")
    def case_options(self, request: Request) -> Response:
        """Dosya görüşme tutanağına bağlanabilecek dosyalar (OYS zarfı: {"cases": [...]})."""
        options = CouncilCaseOptionSerializer(selectors.committee_cases_for_minutes(), many=True)
        return Response({"cases": options.data})


# ---------------------------------------------------------------------------
# "Yaklaşan Süreler" paneli (tasarım §4.5)
# ---------------------------------------------------------------------------
class DeadlinesView(APIView):
    def get(self, request: Request) -> Response:
        items = deadlines.collect_deadline_items(timezone.localdate())
        return Response([item.to_dict() for item in items])


class StudentCardView(APIView):
    """Öğrenci kartı — disiplin ve ödül geçmişi (yalnız okur; TCKN / veli bilgisi yok)."""

    def get(self, request: Request, student_id: int) -> Response:
        student = okul_selectors.get_student(student_id)
        if student is None:
            raise NotFound("Öğrenci bulunamadı.")
        return Response(build_student_card(student))


class PrincipalPendingView(APIView):
    """Panel "Müdür onayı bekleyenler" kartı — onur belgesi + disiplin kurulu kararları."""

    def get(self, request: Request) -> Response:
        pending = selectors.principal_pending()
        return Response(
            {
                "honor_certificates": [
                    {
                        "id": c.pk,
                        "student_name": c.student.full_name,
                        "class_label": c.student.class_label,
                        "awarded_at": c.awarded_at,
                    }
                    for c in pending["honor_certificates"]
                ],
                "decisions": [
                    {
                        "id": d.pk,
                        "case": d.case_id,
                        "case_no": d.case.case_no,
                        "student_name": d.student.full_name,
                        "penalty_type_display": d.get_penalty_type_display(),
                        "decision_no": d.decision_no,
                        "decision_date": d.decision_date,
                    }
                    for d in pending["decisions"]
                ],
            }
        )


# ---------------------------------------------------------------------------
# Onur evrakları (3 PDF — md. 161, 183/b) — içerik DB'de saklanmaz, kütük tutulmaz
# ---------------------------------------------------------------------------
def _certificates_or_400(
    ids: Any,
    *,
    required_status: str | tuple[str, ...] = "",
    require_same_term: bool = False,
) -> list[Any]:
    """certificate_ids listesini çözer; md. 161 durum kapısı uygulanabilir.

    Resmî tutanak yalnız BEKLENEN durumdaki belgeyi taşır (OYS paritesi):
    uygun görüş tutanağı → HONOR_BOARD_RECOMMENDED, ödül kararı → AWARDED.
    """
    if not isinstance(ids, list) or not ids:
        raise drf_serializers.ValidationError(
            "certificate_ids: en az bir belge id'si içeren liste zorunludur."
        )
    resolved = []
    for raw in ids:
        cert_id = _to_int(str(raw))
        cert = selectors.get_honor_certificate(cert_id) if cert_id is not None else None
        if cert is None:
            raise drf_serializers.ValidationError("Geçersiz onur belgesi kimliği.")
        allowed_statuses = (
            (required_status,) if isinstance(required_status, str) else required_status
        )
        if required_status and cert.status not in allowed_statuses:
            raise drf_serializers.ValidationError(
                "Resmî tutanak yalnız beklenen durumdaki belgeyi taşır (md. 161): "
                f"{cert.get_status_display()} durumundaki belge eklenemez."
            )
        resolved.append(cert)
    if require_same_term and len({cert.school_term_id for cert in resolved}) != 1:
        raise drf_serializers.ValidationError(
            "Teklif çizelgesi yalnız aynı döneme ait kayıtlarla üretilebilir."
        )
    return resolved


def _pdf_response(pdf_bytes: bytes, filename: str) -> FileResponse:
    """PDF'i tarayıcıda GÖSTERİLECEK (inline) yanıta sarar — OYS paritesi."""
    from io import BytesIO

    response = FileResponse(BytesIO(pdf_bytes), filename=filename, content_type="application/pdf")
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    return response


class HonorProposalFormBlankView(APIView):
    def get(self, request: Request) -> FileResponse:
        return _pdf_response(
            honor_documents.render_proposal_form_blank(), "onur-belgesi-teklif-formu-bos.pdf"
        )


class HonorProposalFormView(APIView):
    def post(self, request: Request) -> FileResponse:
        certificates = _certificates_or_400(request.data.get("certificate_ids"))
        with _service_errors():
            pdf = honor_documents.render_proposal_form(
                certificates, proposer_name=str(request.data.get("proposer_name", ""))
            )
        return _pdf_response(pdf, "onur-belgesi-teklif-formu.pdf")


def _meeting_favorable_certificates(
    raw_meeting: Any, *, council_type: str
) -> tuple[Any, list[Any]]:
    """Çizelge toplantıdan üretilir: toplantının olumlu karara bağlanmış teklifleri.

    Onur Kurulu toplantısı → uygun görülenler; Ödül ve Disiplin Kurulu → kabul edilenler.
    """
    meeting_id = _to_int(str(raw_meeting))
    meeting = selectors.get_council_meeting(meeting_id) if meeting_id is not None else None
    if meeting is None:
        raise NotFound("Tutanak bulunamadı.")
    if meeting.council_type != council_type:
        raise drf_serializers.ValidationError("Çizelge bu kurulun toplantısından üretilemez.")
    certificates = [
        item.honor_certificate
        for item in meeting.agenda_items.all()
        if item.outcome == AgendaItemOutcome.FAVORABLE and item.honor_certificate is not None
    ]
    if not certificates:
        raise drf_serializers.ValidationError(
            "Bu toplantıda olumlu karara bağlanmış onur belgesi teklifi yok."
        )
    return meeting, certificates


class HonorRecommendationRecordView(APIView):
    def post(self, request: Request) -> FileResponse:
        if request.data.get("meeting") not in (None, ""):
            meeting, approved = _meeting_favorable_certificates(
                request.data.get("meeting"), council_type=CouncilType.HONOR
            )
            with _service_errors():
                pdf = honor_documents.render_recommendation_record(
                    approved,
                    board=meeting.honor_board or selectors.get_active_honor_board(),
                    committee=selectors.get_active_committee(),
                    meeting=meeting,
                )
            return _pdf_response(
                pdf, f"onur-kurulu-teklif-tutanagi-{meeting.meeting_no_display}.pdf"
            )
        # Toplantısız eski kayıtlar için (04.10.2026 öncesi) belge listesiyle üretim.
        certificates = _certificates_or_400(
            request.data.get("certificate_ids"),
            required_status=HonorCertificateStatus.HONOR_BOARD_RECOMMENDED,
            require_same_term=True,
        )
        with _service_errors():
            pdf = honor_documents.render_recommendation_record(
                certificates,
                board=selectors.get_active_honor_board(),
                committee=selectors.get_active_committee(),
            )
        return _pdf_response(pdf, "onur-kurulu-teklif-tutanagi.pdf")


class HonorAwardRecordView(APIView):
    def post(self, request: Request) -> FileResponse:
        if request.data.get("meeting") not in (None, ""):
            meeting, accepted = _meeting_favorable_certificates(
                request.data.get("meeting"), council_type=CouncilType.DISCIPLINE
            )
            with _service_errors():
                pdf = honor_documents.render_award_decision_record(accepted, meeting=meeting)
            return _pdf_response(
                pdf, f"odul-disiplin-kurulu-onur-karari-{meeting.meeting_no_display}.pdf"
            )
        # Toplantısız eski kayıtlar için (04.10.2026 öncesi) belge listesiyle üretim.
        certificates = _certificates_or_400(
            request.data.get("certificate_ids"),
            required_status=(
                HonorCertificateStatus.AWARDED,
                HonorCertificateStatus.PRINCIPAL_APPROVED,
                HonorCertificateStatus.PRINCIPAL_REJECTED,
            ),
            require_same_term=True,
        )
        with _service_errors():
            pdf = honor_documents.render_award_decision_record(
                certificates, committee=selectors.get_active_committee()
            )
        return _pdf_response(pdf, "odul-disiplin-kurulu-onur-karari.pdf")
