"""Disiplin kararı + itiraz salt-okunur sorguları (md. 163-171) — davranış puanı dahil.

OYS `selectors/discipline_decisions.py`'den uyarlama: `decisions_for_student`
görünürlük filtresiz (tek kullanıcı); iş günü yüklemi yerel takvimden; ders yılı
`okul.selectors`'tan çözülür. Kesinleşme/kapanış kuralları AYNEN.
"""

from __future__ import annotations

from datetime import date

from django.db.models import Q, QuerySet, Sum
from django.utils import timezone

from apps.disiplin import discipline_periods
from apps.disiplin.discipline_periods import BEHAVIOR_POINT_START
from apps.disiplin.models import (
    AppealResult,
    DecisionApprovalStatus,
    DisciplineAppeal,
    DisciplineCase,
    DisciplineDecision,
    PenaltyType,
)
from apps.disiplin.selectors.precautions import committee_referred_on
from apps.okul import selectors as okul_selectors
from apps.okul.models import SchoolYear
from apps.okul.services.calendar import is_working_day


def penalties_in_force(qs: QuerySet[DisciplineDecision]) -> QuerySet[DisciplineDecision]:
    """Hukuken VAR sayılan cezalar: onaylı, gerçek ceza, bozulmamış, kaldırılmamış.

    - Onaysız (PENDING/iade/ilçede) karar henüz ceza değildir (md. 163/2, 169/2
      "onayından sonra uygulanır").
    - "Ceza verilmesine yer olmadığı" ceza değildir.
    - İtirazla bozulan (REJECTED/OVERTURNED) ve öğretmenler kurulunca kaldırılan
      (md. 171/2) ceza "bulunmadığı" kabul edilir (md. 171/3).

    Davranış puanı, triaj (md. 157/7, 166) ve EK-1 "önceki cezalar" bunu kullanır.
    """
    overturned = DisciplineAppeal.objects.filter(result=AppealResult.OVERTURNED).values_list(
        "decision_id", flat=True
    )
    return (
        qs.filter(approval_status=DecisionApprovalStatus.APPROVED, penalty_removed_on__isnull=True)
        .exclude(penalty_type=PenaltyType.NO_PENALTY)
        .exclude(pk__in=overturned)
    )


def compile_prior_penalties(
    student_id: int,
    *,
    exclude_case_id: int,
    on: date,
    before: DisciplineDecision | None = None,
    signature: bool = False,
) -> str:
    """EK-1 'şimdiye kadar aldığı cezalar' — öğrencinin YÜRÜRLÜKTEKİ önceki cezaları.

    Onaysız, "ceza verilmesine yer olmadığı", itirazla bozulmuş ve md. 171/2 ile
    kaldırılmış kararlar yazılmaz — md. 171/3: kaldırılan ceza için "disiplin
    cezası bulunmadığı bildirilir". Aynı dosyanın kararları hariçtir.

    "Önce"lik TARİH + KAYIT SIRASIDIR (S11c): `on` (kararın tarihi) gününden önce
    verilmiş cezalar ile aynı gün verilip `before` kararından ÖNCE kaydedilmiş
    (`created_at`, eşitse `pk`) cezalar derlenir. Sonradan verilen ceza "şimdiye kadar
    aldığı" ceza değildir ve eski kararın özetini bayatlatmaz; aynı toplantıda karara
    bağlanan iki dosya birbirini karşılıklı "önceki ceza" sayamaz. `before` verilmezse
    (karar henüz kaydedilmedi) aynı günün mevcut kararlarının hepsi öncedir.

    `signature=True`: karar NO'SUZ imza ("gg.aa.yyyy — Ceza türü") — bayatlık izi budur
    (`prior_penalties_compiled`). Karar numarası evrak üretiminde sonradan atanabilir
    (`ensure_decision_no`); numaranın gelmesi cezanın değiştiği anlamına gelmez.
    """
    earlier = Q(decision_date__lt=on)
    if before is None or before.pk is None:
        earlier |= Q(decision_date=on)
    else:
        earlier |= Q(decision_date=on) & (
            Q(created_at__lt=before.created_at) | Q(created_at=before.created_at, pk__lt=before.pk)
        )
    prior = penalties_in_force(
        DisciplineDecision.objects.filter(earlier, student_id=student_id).exclude(
            case_id=exclude_case_id
        )
    ).order_by("decision_date", "created_at", "pk")
    lines = [
        f"{d.decision_date:%d.%m.%Y} — {d.get_penalty_type_display()}"
        + (f" (karar no {d.decision_no})" if d.decision_no and not signature else "")
        for d in prior
    ]
    return "\n".join(lines)


def prior_penalties_summary_is_stale(decision: DisciplineDecision) -> bool:
    """EK-1 "önceki cezalar" özeti güncel durumu yansıtmıyor mu (S11c, 14.11.2026).

    Özet (`prior_penalties_summary`) karar anında derlenen, kullanıcının düzenleyebildiği
    bir ANLIK KOPYADIR; sonradan itirazla bozulan, md. 171/2 ile kaldırılan, değişen ya
    da onaylanan bir önceki ceza kopyaya yansımaz. Ölçüt kullanıcının metni DEĞİLDİR:
    kopyanın derlendiği andaki karar no'suz imza (`prior_penalties_compiled`) güncel
    imzadan farklıysa bayattır — serbest düzenleme ve önceki karara sonradan numara
    atanması tek başına bayatlatmaz. Bu kararın TARİHİ düzenlenirse (`update_decision`)
    iz bilinçli olarak yenilenmez: "önceki" kümesi yeni tarihe göre değiştiyse uyarı
    çıkar. Otomatik yeniden derleme yoktur (`services.recompile_prior_penalties`
    kullanıcı onayıyla). Silinmiş (çöp kutusundaki) karar için uyarı üretilmez.
    """
    if decision.deleted_at is not None:
        return False
    current = compile_prior_penalties(
        decision.student_id,
        exclude_case_id=decision.case_id,
        on=decision.decision_date,
        before=decision,
        signature=True,
    )
    return current != decision.prior_penalties_compiled


# md. 166 "bir derece ağır ceza" sıralaması (md. 164 fıkra sırası). Cezasız karar yok.
PENALTY_SEVERITY: dict[str, int] = {
    PenaltyType.REPRIMAND: 1,
    PenaltyType.SHORT_TERM_SUSPENSION: 2,
    PenaltyType.SCHOOL_CHANGE: 3,
    PenaltyType.EXPULSION: 4,
}


def school_year_for_decision_date(on: date) -> SchoolYear | None:
    """Bir karar tarihinin sayıldığı öğretim yılı — md. 166 ve md. 170 için TEK tanım.

    Başlangıcı `on`dan önce (ya da o gün) olan en son `SchoolYear`dır: yaz aylarında
    (ders yılı bitişinden sonra, yeni yıl başlamadan) verilen karar BİTEN yıla sayılır.
    İlk yılın başlangıcından önceki tarih hiçbir yıla düşmez (None).
    """
    return SchoolYear.objects.filter(start_date__lte=on).order_by("-start_date").first()


def decisions_in_school_year(
    qs: QuerySet[DisciplineDecision], year: SchoolYear
) -> QuerySet[DisciplineDecision]:
    """`qs`'i `year`a SAYILAN kararlara süzer (`school_year_for_decision_date` ile aynı kural).

    Pencere yılın başlangıcından bir SONRAKİ yılın başlangıcına kadardır (sonraki yıl
    yoksa ucu açık) — `end_date` kullanılmaz; yoksa bitişten sonra verilen ceza hiçbir
    yılın davranış puanına girmezken md. 166'da "aynı yıl" sayılırdı (denetim 13.11.2026).
    """
    qs = qs.filter(decision_date__gte=year.start_date)
    following = (
        SchoolYear.objects.filter(start_date__gt=year.start_date).order_by("start_date").first()
    )
    if following is not None:
        qs = qs.filter(decision_date__lt=following.start_date)
    return qs


def same_year_prior_penalty(
    student_id: int, on: date, *, exclude_case_id: int | None = None
) -> DisciplineDecision | None:
    """md. 166: öğrencinin `on` gününün öğretim yılında yürürlükteki EN AĞIR cezası.

    Öğretim yılı `school_year_for_decision_date(on)`dır (yaz aylarında verilen karar da
    biten yıla sayılır). Karar tarihi yıl başı ile `on` arasındaki,
    `penalties_in_force` süzgecinden geçen cezalar dikkate alınır; aynı dosya hariç.
    """
    year = school_year_for_decision_date(on)
    if year is None:
        return None
    qs = penalties_in_force(
        decisions_in_school_year(
            DisciplineDecision.objects.filter(student_id=student_id, decision_date__lte=on), year
        )
    )
    if exclude_case_id is not None:
        qs = qs.exclude(case_id=exclude_case_id)
    candidates = list(qs.order_by("-decision_date"))
    if not candidates:
        return None
    return max(candidates, key=lambda d: PENALTY_SEVERITY.get(d.penalty_type, 0))


def latest_penalty_since(student_id: int, since: date) -> DisciplineDecision | None:
    """md. 181/1: öğrencinin `since`ten bu yana verilmiş, yürürlükteki en son cezası.

    Onur genel kurulu / onur kurulu üyeliğinin düşmesi gerektiğini göstermek için
    (kullanıcı kararı 26.09.2026: uyarı gösterilir, üyelik elle sonlandırılır).
    """
    return (
        penalties_in_force(
            DisciplineDecision.objects.filter(student_id=student_id, decision_date__gte=since)
        )
        .order_by("-decision_date", "-created_at")
        .first()
    )


def decisions_for_case(case: DisciplineCase) -> QuerySet[DisciplineDecision]:
    """Bir dosyanın resmî kararları (itirazları + öğrenci önceden çekilir)."""
    return case.decisions.select_related("student").prefetch_related("appeals")


def same_numbered_decisions(decision: DisciplineDecision) -> list[DisciplineDecision]:
    """Aynı ders yılında, BAŞKA dosyada aynı karar numarasını taşıyan canlı kararlar.

    Karar defterindeki sıra her ders yılı yeniden başlayabilir; önceki yılın aynı numarası
    çakışma değildir. Aynı dosyanın öğrencileri tek kararla (tek numarayla) görüşülmüş
    olabileceğinden aynı dosya sayılmaz. Yalnız UYARI içindir (denetim 22.12.2026).
    """
    number = (decision.decision_no or "").strip()
    if not number or decision.decision_date is None:
        return []
    rows = DisciplineDecision.objects.filter(decision_no=number).exclude(case_id=decision.case_id)
    on = decision.decision_date
    year = SchoolYear.objects.filter(start_date__lte=on, end_date__gte=on).first()
    if year is not None:
        rows = rows.filter(decision_date__range=(year.start_date, year.end_date))
    else:
        rows = rows.filter(decision_date__year=on.year)
    return list(rows.select_related("case", "student").order_by("decision_date", "pk"))


def close_eligibility_details(
    case: DisciplineCase, *, today: date | None = None
) -> tuple[bool, date | None, str]:
    """Dosya ELLE kapatılabilir mi + en erken uygun gün + engel açıklaması.

    Gerçek kapanış kararın KESİNLEŞMESİNE bağlıdır (md. 169). Her CANLI ceza
    kararı için: md. 197 askısı → uygun değil; itirazı İNCELENİYOR → uygun değil;
    itiraz sonuçlanmış → kesin; tebliğ edilmiş + itirazsız → itiraz son günü +
    tampon sonrası uygun; tebliğsiz (REJECTED değil) → uygun değil. Kesinleşen
    uygulanabilir cezaların e-Okul'a işlendiği de onaylanmalıdır.

    KARARI EKSİK dosya uygun değildir (denetim 22.12.2026): kurul kendisine iletilen olayı
    karara bağlamak zorundadır (md. 191/1). Kurula sevkli ya da kararı olan dosyada hakkında
    işlem yapılan HER öğrencinin canlı kararı aranır — karar silinmiş ya da karardan sonra
    dosyaya öğrenci eklenmiş olabilir; aşama ikisinde de geri alınmaz. Kurula sevksiz ve
    kararsız dosya (yazılı uyarı, onur kuruluna sevk) hemen uygundur.

    Kullanıcı kararı, 14.11.2026 — S9: "ceza verilmesine yer olmadığı" kararı TEBLİĞ
    edildikten sonra itiraz süresi ve kapanış tamponu BEKLENMEZ — itiraz "cezalara
    karşı" yapılır (md. 169/3), cezasız kararda itiraz yolu yoktur
    (`services.file_appeal`), beklenecek süre de yoktur. Onay (md. 163/2), md. 197
    askısı ve tebliğ şartı cezasız kararda da aranır. Kural KARAR bazındadır: çok
    öğrencili dosyada cezalı kararların süreleri eskisi gibi beklenir.
    """
    if today is None:
        today = timezone.localdate()
    decisions = list(case.decisions.prefetch_related("appeals"))
    if decisions or committee_referred_on(case) is not None:
        decided = {d.student_id for d in decisions}
        undecided = [
            link.student.full_name or f"#{link.student_id}"
            for link in case.case_students.select_related("student")
            if link.student_id not in decided
        ]
        if undecided or not decisions:
            missing = f" Kararı eksik: {', '.join(undecided)}." if undecided else ""
            return (
                False,
                None,
                "Hakkında işlem yapılan her öğrenci için karar girilmeden dosya "
                f"kapatılamaz (md. 191/1).{missing}",
            )
    if not decisions:
        return (True, None, "")

    eligible_dates: list[date] = []
    for d in decisions:
        if d.approval_status in (
            DecisionApprovalStatus.RETURNED_TO_COMMITTEE,
            DecisionApprovalStatus.REFERRED_TO_DISTRICT,
        ):
            return (False, None, "Karar müdür incelemesinde veya ilçe kurulunda.")
        appeals = list(d.appeals.all())
        if any(a.result == AppealResult.PENDING for a in appeals):
            return (False, None, "İtiraz incelemesi sonuçlanmadı.")
        if any(a.resulted_on is not None for a in appeals):
            continue  # itiraz kesinleşti → bu karar kapanışa engel değil
        if d.approval_status == DecisionApprovalStatus.REJECTED:
            continue  # itiraz bozması ile kaldırılmış → kesin
        if d.approval_status != DecisionApprovalStatus.APPROVED:
            return (False, None, "Karar henüz onaylanmadı (md. 163/2).")
        if d.notified_at is None or d.appeal_deadline is None:
            return (False, None, "Karar önce öğrenciye/veliye tebliğ edilmelidir.")
        if d.penalty_type == PenaltyType.NO_PENALTY:
            continue  # S9 (14.11.2026): tebliğ edilmiş cezasız karar süre beklemez
        eligible_dates.append(
            discipline_periods.close_eligible_deadline(
                d.appeal_deadline, is_working_day=is_working_day
            )
        )

    latest = max(eligible_dates) if eligible_dates else None
    if latest is not None and today < latest:
        return (False, latest, "İtiraz süresi ve kapanış tamponu henüz dolmadı.")

    for d in decisions:
        if (
            d.penalty_type != "NO_PENALTY"
            and d.approval_status != DecisionApprovalStatus.REJECTED
            and d.e_school_processed_on is None
        ):
            return (
                False,
                None,
                "Kesinleşen cezanın e-Okul'a işlendiği onaylanmalıdır.",
            )
    return (True, latest, "")


def close_eligible(case: DisciplineCase, *, today: date | None = None) -> tuple[bool, date | None]:
    """Geriye uyumlu kısa kapanış sonucu."""
    eligible, eligible_on, _reason = close_eligibility_details(case, today=today)
    return eligible, eligible_on


def decision_is_final(
    decision: DisciplineDecision, *, today: date | None = None
) -> tuple[bool, str]:
    """Tek kararın KESİNLEŞME durumu (md. 169/3-4) — (kesin_mi, değilse Türkçe sebep).

    Ceza günleri tebliği (Form-16/17) kilidi için: ceza ancak kesinleştikten
    sonra uygulanır/tebliğ edilir. (`close_eligible`'dan farklı soru — REJECTED
    orada "kapanışa engel değil", burada "uygulanacak ceza yok" sayılır.)
    """
    if today is None:
        today = timezone.localdate()
    if decision.approval_status in (
        DecisionApprovalStatus.RETURNED_TO_COMMITTEE,
        DecisionApprovalStatus.REFERRED_TO_DISTRICT,
    ):
        return (False, "karar müdür incelemesinde/ilçe kurulunda (md. 197)")
    if decision.approval_status == DecisionApprovalStatus.REJECTED:
        return (False, "karar itiraz sonucu bozulmuş/kaldırılmış")
    if decision.approval_status != DecisionApprovalStatus.APPROVED:
        # md. 163/2, 169/2: ceza ONAYINDAN sonra uygulanır — onaysız karar kesinleşemez.
        return (False, "karar henüz onaylanmadı (md. 163/2)")
    appeals = list(decision.appeals.all())
    if any(a.result == AppealResult.PENDING for a in appeals):
        return (False, "itiraz incelemesi sürüyor (md. 172/2-ç)")
    if any(a.resulted_on is not None for a in appeals):
        return (True, "")  # itiraz sonuçlandı → kesin (md. 169/4)
    if decision.notified_at is None or decision.appeal_deadline is None:
        return (False, "ceza henüz tebliğ edilmedi (itiraz süresi tebliğle başlar)")
    if today <= decision.appeal_deadline:
        return (
            False,
            f"itiraz süresi dolmadı (son gün {decision.appeal_deadline.strftime('%d.%m.%Y')})",
        )
    return (True, "")


def get_decision(case: DisciplineCase, decision_id: int) -> DisciplineDecision | None:
    """Belirli dosyaya ait tek karar (silinmemiş) — yoksa None."""
    return DisciplineDecision.objects.filter(case=case, pk=decision_id).first()


def get_any_decision(case: DisciplineCase, decision_id: int) -> DisciplineDecision | None:
    """Belirli dosyaya ait tek karar — SİLİNMİŞLER DAHİL (geri yükleme için)."""
    return DisciplineDecision.all_objects.filter(case=case, pk=decision_id).first()


def deleted_decisions(case: DisciplineCase) -> list[DisciplineDecision]:
    """Dosyanın SİLİNMİŞ kararları (çöp kutusu) — en son silinen önce."""
    return list(
        DisciplineDecision.all_objects.filter(case=case, deleted_at__isnull=False)
        .select_related("student")
        .order_by("-deleted_at")
    )


def get_decision_by_id(decision_id: int) -> DisciplineDecision | None:
    """Tek karar (id ile) — dosyasıyla birlikte. Yoksa None."""
    return DisciplineDecision.objects.select_related("case").filter(pk=decision_id).first()


def appeals_for_decision(decision: DisciplineDecision) -> QuerySet[DisciplineAppeal]:
    """Bir kararın itirazları (en yeni önce)."""
    return decision.appeals.all()


def latest_resolved_appeal(decision: DisciplineDecision) -> DisciplineAppeal | None:
    """Kararın EN SON sonuçlanmış itirazı (md. 169/4) — yoksa None.

    Üst kurul kararı tebliğinde (BOARD_DECISION_NOTICE) merci/sonuç ön-dolumu için.
    """
    return (
        decision.appeals.filter(resulted_on__isnull=False)
        .exclude(result=AppealResult.PENDING)
        .order_by("-resulted_on", "-created_at")
        .first()
    )


def get_appeal_by_id(appeal_id: int) -> DisciplineAppeal | None:
    """Tek itiraz (id ile) — kararı + dosyası ile. Yoksa None."""
    return DisciplineAppeal.objects.select_related("decision__case").filter(pk=appeal_id).first()


def decisions_for_student(student_id: int) -> QuerySet[DisciplineDecision]:
    """Öğrencinin (tüm dosyalardaki) kararları — sicil ekranı için."""
    return DisciplineDecision.objects.filter(student_id=student_id).select_related("case")


def behavior_point_for_student(student_id: int, school_year_id: int | None = None) -> int:
    """Öğrencinin güncel davranış puanı (md. 170): 100 − yürürlükteki cezaların indirimi.

    Ders yılı `decision_date`ten çözülür (verilmezse aktif yıl) — md. 166 ile AYNI yıl
    tanımı (`decisions_in_school_year`): ders yılı bitişinden sonra, yeni yıl başlamadan
    verilen ceza biten yılın puanını düşürür. Yalnız `penalties_in_force` sayılır:
    onaysız, cezasız, itirazla bozulmuş ve md. 171/2 ile kaldırılmış kararlar puan
    düşürmez. Aktif yıl yoksa tüm kararlar dikkate alınır.
    """
    year: SchoolYear | None
    if school_year_id is not None:
        year = SchoolYear.objects.filter(pk=school_year_id).first()
    else:
        year = okul_selectors.active_school_year()
    qs = DisciplineDecision.objects.filter(student_id=student_id)
    if year is not None:
        qs = decisions_in_school_year(qs, year)
    qs = penalties_in_force(qs)
    total = qs.aggregate(s=Sum("behavior_point_deduction"))["s"] or 0
    return max(0, BEHAVIOR_POINT_START - int(total))


def decisions_awaiting_notification() -> QuerySet[DisciplineDecision]:
    """Tebliğ bekleyen kararlar (md. 169/5) — açık dosyada, ONAYLANMIŞ ve tebliğsiz.

    Onaysız karar tebliğ edilemez (md. 163/2, 169/2; `services.notify_decision`):
    onay bekleyenler `decisions_awaiting_approval`'dadır. "Yaklaşan Süreler" paneli
    4. bölümü bunu okur.
    """
    return (
        DisciplineDecision.objects.filter(
            notified_at__isnull=True, approval_status=DecisionApprovalStatus.APPROVED
        )
        .filter(case__closed_at__isnull=True)
        .select_related("case", "student")
    )


def decisions_awaiting_approval() -> QuerySet[DisciplineDecision]:
    """Onay bekleyen kurul kararları (md. 163/2) — açık dosyada, onay mercii ne olursa olsun.

    Okul müdürü onayındakiler Panel'in "Müdür onayı bekleyenler" kartında da görünür;
    üst kurul (ilçe/il) onayındakiler yalnız buradan izlenir.
    """
    return (
        DisciplineDecision.objects.filter(approval_status=DecisionApprovalStatus.PENDING)
        .filter(case__closed_at__isnull=True)
        .select_related("case", "student")
    )


def appeals_awaiting_forward(through_date: date) -> QuerySet[DisciplineAppeal]:
    """Sevk edilmemiş, sonucu bekleyen ve sevk süresi `through_date`'e kadar olan itirazlar.

    "Yaklaşan Süreler" paneli (deadlines.py) bunu okur — müdürlüğün üst kurula
    sevk yükümlülüğü (md. 169/3, en geç 5 iş günü).
    """
    return DisciplineAppeal.objects.filter(
        forwarded_on__isnull=True,
        result=AppealResult.PENDING,
        forward_deadline__isnull=False,
        forward_deadline__lte=through_date,
    ).select_related("decision__case")
