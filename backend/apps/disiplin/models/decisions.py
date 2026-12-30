"""Disiplin kararı + yasal süreler + itiraz — md. 163-175.

OYS `discipline_decisions.py`'den uyarlama (tasarım §4.2): alan listeleri
(EK-1 anlatı + öğrenci-bağlam blokları dahil) AYNEN; yalnız `student` FK'sı
`okul.Student`'a bağlanır. Koşullu unique SQLite'ta çalışır (test_models).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import models

from apps.disiplin.models.cases import DisciplineCase, DisciplineEvent
from apps.disiplin.models.committee import DisciplineMeeting
from shared.models import BaseModel


class PenaltyType(models.TextChoices):
    """Disiplin kurulu karar sonuçları — md. 163/1 cezaları + "ceza verilmesine yer
    olmadığı" (md. 191: kurul olayı "karara bağlamak zorundadır", ceza vermek zorunda
    değil). İlk dördü kanunla sabit ceza türleri; NO_PENALTY ceza-dışı karar sonucudur
    (davranış puanı indirimi 0, üst mercie onay/itiraz gerektirmez)."""

    REPRIMAND = "REPRIMAND", "Kınama"
    SHORT_TERM_SUSPENSION = "SHORT_TERM_SUSPENSION", "Okuldan kısa süreli uzaklaştırma"
    SCHOOL_CHANGE = "SCHOOL_CHANGE", "Okul değiştirme"
    EXPULSION = "EXPULSION", "Örgün eğitim dışına çıkarma"
    NO_PENALTY = "NO_PENALTY", "Ceza verilmesine yer olmadığı"


class ApprovalAuthority(models.TextChoices):
    """Onay/itiraz mercii — md. 163/2 + md. 169/2-3."""

    PRINCIPAL = "PRINCIPAL", "Okul müdürü"
    DISTRICT_BOARD = "DISTRICT_BOARD", "İlçe öğrenci disiplin kurulu"
    PROVINCIAL_BOARD = "PROVINCIAL_BOARD", "İl öğrenci disiplin kurulu"
    UPPER_BOARD = "UPPER_BOARD", "Öğrenci üst disiplin kurulu"


class DecisionApprovalStatus(models.TextChoices):
    """Kararın onay durumu (md. 163/2, 197).

    Müdür kararı ya onaylar ya da uygun bulmazsa gerekçeyle kurula iade eder
    (md. 197) — REDDEDEMEZ. Kurul ısrar ederse müdür ilçe kuruluna gönderir.
    REJECTED yalnız itiraz **bozması** (md. 171, resolve_appeal) ile oluşur.
    """

    PENDING = "PENDING", "Onay bekliyor"
    APPROVED = "APPROVED", "Onaylandı"
    RETURNED_TO_COMMITTEE = "RETURNED", "Kurula iade edildi (md. 197)"
    REFERRED_TO_DISTRICT = "REFERRED", "İlçe kuruluna gönderildi (md. 197)"
    REJECTED = "REJECTED", "Kaldırıldı (itiraz bozdu)"


class AppealFiledByRole(models.TextChoices):
    """İtirazı yapan — md. 169/3 (okul müdürü, 18+ öğrenci, veli)."""

    PRINCIPAL = "PRINCIPAL", "Okul müdürü"
    STUDENT_ADULT = "STUDENT_ADULT", "Öğrenci (18 yaşını tamamlamış)"
    PARENT = "PARENT", "Veli"


class AppealResult(models.TextChoices):
    """İtiraz sonucu — md. 169/4 (sonuç kesindir, yeniden itiraz edilemez)."""

    PENDING = "PENDING", "İnceleniyor"
    UPHELD = "UPHELD", "Onandı (ceza aynen)"
    REDUCED = "REDUCED", "Hafifletildi/değiştirildi"
    OVERTURNED = "OVERTURNED", "Bozuldu (ceza kaldırıldı)"


class DisciplineDecision(BaseModel):
    """Bir disiplin dosyasının bir öğrenci için resmî ceza kararı (md. 163).

    Ceza türü (`penalty_type`) kanunla sabit. `behavior_point_deduction` (md. 170) ve
    `approval_authority` (md. 163/2) cezadan OTOMATİK türetilir (services →
    discipline_periods). Tebliğ (md. 169/5) sonrası `appeal_deadline` = tebliğ + 5 iş
    günü snapshot olarak yazılır. Dosya başına öğrenciye tek (silinmemiş) karar.
    """

    case = models.ForeignKey(
        DisciplineCase,
        on_delete=models.CASCADE,
        related_name="decisions",
        verbose_name="dosya",
    )
    student = models.ForeignKey(
        "okul.Student",
        on_delete=models.PROTECT,
        related_name="discipline_decisions",
        verbose_name="öğrenci",
    )
    event = models.ForeignKey(
        DisciplineEvent,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="decisions",
        verbose_name="ilgili kurul kararı olayı",
    )
    # TOPLANTI ZORUNLU (kullanıcı kararı, 14.11.2026 — S8): yeni karar yalnız kayıtlı, yeter
    # sayılı dosya toplantısına bağlı girilir ve karar tarihi toplantı tarihidir
    # (`services.decisions.record_decision`). BOŞ = S8 öncesi toplantısız girilmiş karar:
    # geçerlidir, kendiliğinden DEĞİŞTİRİLMEZ. Kurallar serviste: canlı kararı bağlı toplantı
    # silinemez, bağ kaldırılamaz (yalnız başka toplantıya taşınır). Toplantı hiçbir serviste
    # hard-delete edilmediğinden SET_NULL fiilen yalnız dosya CASCADE'inde çalışır.
    meeting = models.ForeignKey(
        DisciplineMeeting,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="decisions",
        verbose_name="kurul toplantısı",
    )
    penalty_type = models.CharField("ceza türü", max_length=24, choices=PenaltyType.choices)
    statute_ref = models.CharField(
        "mevzuat madde atfı",
        max_length=64,
        blank=True,
        default="",
        help_text="Kanonik çapa (örn. '#madde-164'); tutanak/PDF dayanağı.",
    )
    penalty_detail = models.TextField(
        "gerekçe / fiil",
        blank=True,
        default="",
        help_text="Cezaya esas fiil ve gerekçe (md. 168 takdir hususları).",
    )
    decision_no = models.CharField("karar no", max_length=40, blank=True, default="")
    decision_date = models.DateField("karar tarihi")
    suspension_days = models.PositiveSmallIntegerField(
        "uzaklaştırma süresi (gün)",
        null=True,
        blank=True,
        help_text="Yalnız kısa süreli uzaklaştırmada 1-5 gün (md. 164/2).",
    )
    enforcement_start_date = models.DateField(
        "uzaklaştırma uygulama başlangıcı",
        null=True,
        blank=True,
        help_text="Kısa süreli uzaklaştırmanın fiilen başladığı gün; bitiş ve okula "
        "başlama iş günü (tatil hariç) hesaplanır (md. 164/2, 172).",
    )
    behavior_point_deduction = models.PositiveSmallIntegerField(
        "davranış puanı indirimi",
        default=0,
        help_text="md. 170: kınama 10, uzaklaştırma 20, okul değiştirme 40, örgün dışı 80.",
    )
    approval_authority = models.CharField(
        "onay mercii", max_length=20, choices=ApprovalAuthority.choices
    )
    approval_status = models.CharField(
        "onay durumu",
        max_length=12,
        choices=DecisionApprovalStatus.choices,
        default=DecisionApprovalStatus.PENDING,
        db_index=True,
    )
    approved_at = models.DateField("onay tarihi", null=True, blank=True)
    # md. 197 — müdürün kurula iade / ilçeye sevk gerekçesi ve tarihi (RETURNED/REFERRED).
    return_reason = models.TextField(
        "kurula iade / sevk gerekçesi",
        blank=True,
        default="",
        help_text="md. 197: müdür kararı uygun bulmazsa kurula iade veya (ısrarda) ilçeye sevk gerekçesi.",
    )
    returned_at = models.DateField(
        "iade / sevk tarihi",
        null=True,
        blank=True,
        help_text="md. 197: SON adımın (kurula iade veya ilçe kuruluna gönderme) tarihi; "
        "iade tarihi ayrıca `first_returned_at`'te korunur.",
    )
    # md. 197 — kurula İADE tarihi (kullanıcı kararı 14.11.2026 — S11b). İADE'de yazılır,
    # ilçeye sevk (REFER) bunu EZMEZ; `returned_at` ise son md. 197 adımının (iade ya da
    # sevk) tarihidir. S11 göçünden önce sevk edilmiş kararlarda boştur (bilinemez).
    first_returned_at = models.DateField(
        "kurula iade tarihi",
        null=True,
        blank=True,
        help_text="md. 197: kararın kurula iade edildiği tarih; ilçeye sevkte korunur.",
    )
    # Okul kurulunun VERDİĞİ ceza (S11b). Yalnız ceza sonradan DEĞİŞTİYSE doludur:
    # üst kurul onayda (md. 200/1-a, 202/1-a; md. 197 sevki dahil) ya da itiraz kurulu
    # (md. 169/4) cezayı İLK KEZ değiştirirken `services.decisions._apply_penalty_change`
    # o andaki cezayı buraya yazar; sonraki değişiklikler bunu ezmez, ceza kurulun
    # verdiğine geri dönse de alan BOŞALTILMAZ (o zaman yürürlükteki cezaya eşittir —
    # fark yok). Boşsa ceza hiç değişmemiştir (ya da S11 göçünden önce değişmiştir —
    # özgün ceza bilinemez). Yalnız üst kurul onayı geri alınırken (ceza geri yüklenir)
    # ve karar düzenlenirken temizlenir.
    # `DisciplineAppeal.previous_*` FARKLI bir şeydir: o itiraza KONU cezadır (itiraz
    # kurulunun değiştirdiği, onayda değişmişse okul kurulununkinden farklı olabilir).
    # `penalty_type` / `suspension_days` her zaman YÜRÜRLÜKTEKİ cezadır: puan, yürürlük,
    # itiraz mercii ve tebliğler ondan türer; bu alanlar yalnız okul kurulu belgeleri
    # (EK-1, karar defteri, onaya sevk yazısı…) ve ekrandaki bilgi satırı içindir.
    board_penalty_type = models.CharField(
        "okul kurulunun verdiği ceza",
        max_length=24,
        choices=PenaltyType.choices,
        blank=True,
        default="",
        help_text="Ceza üst kurulca/itirazla değiştiyse okul kurulunun verdiği özgün ceza.",
    )
    board_suspension_days = models.PositiveSmallIntegerField(
        "okul kurulunun verdiği uzaklaştırma süresi (gün)",
        null=True,
        blank=True,
        help_text="Özgün ceza kısa süreli uzaklaştırmaysa kurulun verdiği gün sayısı.",
    )
    # md. 197 — karar ilçe kuruluna gönderildiyse işaretlenir; ilçe kararına itiraz
    # bir üst kurulda (il) görülür (md. 169/4 "kararı onayan kurul aynı karara
    # yönelik itirazları görüşemez", md. 202/1-b).
    referred_to_district = models.BooleanField(
        "ilçe kuruluna gönderildi (md. 197)",
        default=False,
        help_text="md. 197 ısrar-sevki yapıldıysa itiraz mercii bir üst kurula (il) kayar.",
    )
    notified_at = models.DateField("tebliğ tarihi", null=True, blank=True)
    notification_method = models.CharField(
        "tebliğ yöntemi",
        max_length=120,
        blank=True,
        default="",
        help_text="Tebligat Kanunu yöntemi (md. 169/5); tebellüğ belgesi dosyada saklanır.",
    )
    appeal_deadline = models.DateField(
        "itiraz son günü",
        null=True,
        blank=True,
        help_text="Tebliğ + 5 iş günü (md. 169/3) — tebliğde otomatik hesaplanır.",
    )
    e_school_processed_on = models.DateField(
        "e-Okul'a işlenme tarihi",
        null=True,
        blank=True,
        help_text=(
            "Kesinleşen cezanın e-Okul'a işlendiğinin kullanıcı tarafından onaylandığı tarih."
        ),
    )
    # md. 171/2 — öğretmenler kurulunca cezanın kaldırılması + davranış puanı iadesi.
    penalty_removed_on = models.DateField(
        "ceza kaldırma tarihi (md. 171/2)",
        null=True,
        blank=True,
        help_text="Öğretmenler kurulunca cezanın kaldırılıp davranış puanının iade edildiği "
        "tarih; kaldırılan ceza puana, triaja ve EK-1 önceki cezalarına girmez (md. 171/3).",
    )
    penalty_removal_note = models.TextField(
        "ceza kaldırma açıklaması",
        blank=True,
        default="",
        help_text="Öğretmenler kurulu karar tarihi/sayısı vb. (md. 171/2).",
    )
    is_enforced = models.BooleanField(
        "uygulandı",
        default=False,
        help_text="md. 172/2-ç: okul değiştirmede süresi içinde itiraz varsa karar verilene "
        "kadar uygulanmaz.",
    )
    # --- EK-1 anlatı alanları — karar anında girilir, sicile işlenir (md. 168, 193).
    accused_statement_summary = models.TextField(
        "öğrencinin ifadesinin özeti",
        blank=True,
        default="",
        help_text="EK-1 (a): cezalandırılan öğrencinin ifadesinin özeti (md. 193).",
    )
    witness_statement_summary = models.TextField(
        "tanıkların ifadesinin özeti",
        blank=True,
        default="",
        help_text="EK-1 (b): tanıkların ifadesinin özeti (md. 193).",
    )
    other_evidence = models.TextField(
        "diğer deliller",
        blank=True,
        default="",
        help_text="EK-1 (c): davranışın tespitine yarayan diğer deliller.",
    )
    mitigating_aggravating = models.TextField(
        "hafifleten/şiddetlendiren nedenler",
        blank=True,
        default="",
        help_text="EK-1: cezayı hafifleten veya şiddetlendiren nedenler (md. 168).",
    )
    committee_opinion = models.TextField(
        "kurulun kanaati",
        blank=True,
        default="",
        help_text="EK-1: okul öğrenci ödül ve disiplin kurulunun kanaati.",
    )
    psychosocial_summary = models.TextField(
        "psikososyal değerlendirme özeti",
        blank=True,
        default="",
        help_text="Rehberlik Form-2 raporundan psikososyal durum özeti (md. 192).",
    )
    # --- EK-1 öğrenci-bağlam alanları — resmî EK-1 formunun "ÖĞRENCİNİN" bloğu.
    boarding_status = models.CharField(
        "yatılılık durumu",
        max_length=120,
        blank=True,
        default="",
        help_text="EK-1: paralı/parasız yatılı ya da gündüzlü olduğu.",
    )
    academic_standing = models.CharField(
        "başarı durumu", max_length=200, blank=True, default="", help_text="EK-1: başarı durumu."
    )
    health_status = models.TextField(
        "sağlık durumu", blank=True, default="", help_text="EK-1: sağlık durumu."
    )
    family_economic_status = models.CharField(
        "ailesinin ekonomik durumu",
        max_length=200,
        blank=True,
        default="",
        help_text="EK-1: ailesinin ekonomik durumu.",
    )
    lives_with_family = models.CharField(
        "ailesiyle oturma durumu",
        max_length=120,
        blank=True,
        default="",
        help_text="EK-1: ailesi ile birlikte oturup oturmadığı.",
    )
    parents_alive = models.CharField(
        "anne-baba sağ mı",
        max_length=120,
        blank=True,
        default="",
        help_text="EK-1: anne-babasının sağ olup olmadığı.",
    )
    parents_biological = models.CharField(
        "anne-baba öz mü",
        max_length=120,
        blank=True,
        default="",
        help_text="EK-1: anne-babasının öz olup olmadığı.",
    )
    studies_near_family = models.CharField(
        "aile yanında okuma durumu",
        max_length=120,
        blank=True,
        default="",
        help_text="EK-1: ailesinin yanında okuyup okumadığı.",
    )
    upbringing_environment = models.TextField(
        "büyüyüp yetiştiği çevre",
        blank=True,
        default="",
        help_text="EK-1: büyüyüp yetiştiği çevre.",
    )
    family_residence_area = models.TextField(
        "ailesinin oturduğu yer ve çevresi",
        blank=True,
        default="",
        help_text="EK-1: ailesinin oturduğu yer ve çevresi.",
    )
    incident_place = models.CharField(
        "davranışın yapıldığı yer",
        max_length=200,
        blank=True,
        default="",
        help_text="EK-1: cezayı gerektiren davranışının yapıldığı yer.",
    )
    incident_date = models.DateField(
        "davranışın yapıldığı tarih",
        null=True,
        blank=True,
        help_text="EK-1: cezayı gerektiren davranışının yapıldığı tarih.",
    )
    prior_penalties_summary = models.TextField(
        "şimdiye kadar aldığı cezalar ve genel durumu",
        blank=True,
        default="",
        help_text="EK-1: önceki cezalar (karar anında otomatik derlenir) + genel durum.",
    )
    # S11c (kullanıcı kararı 14.11.2026): özetin DERLENDİĞİ andaki otomatik derleme.
    # Bayatlık bununla ölçülür (güncel derleme ≠ bu iz); kullanıcının özet metnindeki
    # serbest düzenleme bu alanı değiştirmez, dolayısıyla "bayat" sayılmaz. İçerik karar
    # NO'SUZ imzadır (satır başına "gg.aa.yyyy — Ceza türü"): önceki karara sonradan
    # numara atanması bayatlatmaz. Şifreli alan değildir (özetin kendisi de düz metindir).
    prior_penalties_compiled = models.TextField(
        "önceki cezalar — derleme izi",
        blank=True,
        default="",
        editable=False,
        help_text="Özetin son derlendiği andaki otomatik derleme; 'özet güncel değil' "
        "uyarısı güncel derlemeyle bunun farkından doğar. Evraka basılmaz.",
    )
    # md. 197 — İLK GÖRÜŞME (kullanıcı kararı, 15.11.2026 — K10). Müdürün kurula iade ettiği
    # (`first_returned_at` dolu) karar başka bir toplantıya İLK KEZ taşınırken
    # (`services.decisions.update_decision`) o andaki karar tarihi ve — varsa — bağlı toplantı
    # buraya yazılır; sonraki taşımalar EZMEZ, alanlar BOŞALTILMAZ. Boş = karar iade sonrası
    # hiç taşınmadı (ya da K10 göçünden önce taşındı — ilk görüşme tarihi bilinemez).
    # `decision_date` her zaman YÜRÜRLÜKTEKİ karar tarihidir: süreler, onay/tebliğ denetimleri
    # ve öteki belgeler ondan türer; bu alanlar yalnız kurula iade yazısı (ilk kararın tarihi)
    # ve karar kartındaki "İlk görüşme" bilgisi içindir.
    # İLK KARARIN SAYISI VE CEZASI (kullanıcı kararı, 16.11.2026): aynı anda, düzenleme
    # uygulanmadan ÖNCEKİ karar no / ceza / gün / madde atfı `first_decision_no`,
    # `first_penalty_type`, `first_suspension_days`, `first_statute_ref` alanlarına yazılır;
    # kurula iade yazısı bunları basar. `first_penalty_type` boş = ilk karar izi yok (taşınmadı
    # ya da 0019 göçünden önce taşındı): yazı yürürlükteki sayı ve cezayı basar, UYDURULMAZ.
    # `first_decision_no` iz varken de boş olabilir (ilk karara sayı girilmemişti).
    first_decision_date = models.DateField(
        "ilk görüşme (karar) tarihi",
        null=True,
        blank=True,
        help_text="md. 197: kurula iade edilen kararın, yeniden görüşülmeden önceki tarihi.",
    )
    first_meeting = models.ForeignKey(
        DisciplineMeeting,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="first_decisions",
        verbose_name="ilk görüşmenin toplantısı",
        help_text="md. 197: kararın iade edilmeden önce bağlı olduğu kurul toplantısı (varsa).",
    )
    first_decision_no = models.CharField(
        "ilk kararın sayısı",
        max_length=40,
        blank=True,
        default="",
        help_text="md. 197: kurula iade edilen kararın, yeniden görüşülmeden önceki sayısı.",
    )
    first_penalty_type = models.CharField(
        "ilk kararın cezası",
        max_length=24,
        choices=PenaltyType.choices,
        blank=True,
        default="",
        help_text="md. 197: kurula iade edilen kararın, yeniden görüşülmeden önceki cezası.",
    )
    first_suspension_days = models.PositiveSmallIntegerField(
        "ilk kararın uzaklaştırma süresi (gün)",
        null=True,
        blank=True,
        help_text="İlk karar kısa süreli uzaklaştırmaysa gün sayısı.",
    )
    first_statute_ref = models.CharField(
        "ilk kararın madde atfı",
        max_length=64,
        blank=True,
        default="",
        help_text="md. 197: kurula iade edilen kararın, yeniden görüşülmeden önceki madde atfı.",
    )
    notes = models.TextField("açıklama", blank=True, default="")
    md166_override_reason = models.TextField(
        "md. 166 gerekçesi",
        blank=True,
        default="",
        help_text="Aynı öğretim yılında önceki cezadan ağır olmayan ceza verildiyse kurulun "
        "gerekçesi (md. 166 — kullanıcı kararı 26.09.2026). Evraka basılmaz.",
    )

    class Meta:
        verbose_name = "disiplin kararı"
        verbose_name_plural = "disiplin kararları"
        ordering = ["-decision_date", "-created_at"]
        constraints = [
            # Dosya başına öğrenciye tek (silinmemiş) resmî karar.
            models.UniqueConstraint(
                fields=["case", "student"],
                condition=models.Q(deleted_at__isnull=True),
                name="uq_disc_decision_case_student_alive",
            )
        ]
        indexes = [
            models.Index(fields=["case"], name="disc_decision_case_idx"),
            models.Index(fields=["student"], name="disc_decision_student_idx"),
            models.Index(fields=["approval_status"], name="disc_decision_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.case_id}/{self.student_id} — {self.get_penalty_type_display()}"

    def clean(self) -> None:
        """Ceza türüne özgü tutarlılık (md. 164/2 uzaklaştırma süresi)."""
        errors: dict[str, str] = {}
        if self.penalty_type == PenaltyType.SHORT_TERM_SUSPENSION:
            days = self.suspension_days
            if days is None or not (1 <= days <= 5):
                errors["suspension_days"] = (
                    "Kısa süreli uzaklaştırma 1-5 gün olmalıdır (md. 164/2)."
                )
        elif self.suspension_days is not None:
            errors["suspension_days"] = (
                "Uzaklaştırma süresi yalnız kısa süreli uzaklaştırmada girilir."
            )
        if errors:
            raise ValidationError(errors)


class DisciplineAppeal(BaseModel):
    """Bir disiplin kararına itiraz — md. 169/3-4.

    `appeal_authority` (üst kurul) cezadan OTOMATİK türetilir. `within_deadline` ve
    `forward_deadline` itiraz açılışında snapshot yazılır (iş günü mantığı). İtiraz
    sonucu (`result`) kesindir (md. 169/4 — yeniden itiraz edilemez).
    """

    decision = models.ForeignKey(
        DisciplineDecision,
        on_delete=models.CASCADE,
        related_name="appeals",
        verbose_name="karar",
    )
    filed_on = models.DateField("itiraz başvuru tarihi")
    filed_by_role = models.CharField(
        "itirazı yapan", max_length=16, choices=AppealFiledByRole.choices
    )
    filed_by_name = models.CharField("itirazı yapan (ad)", max_length=200, blank=True, default="")
    within_deadline = models.BooleanField(
        "süresinde mi",
        default=True,
        help_text="Başvuru, tebliğ + 5 iş günü itiraz süresi içinde mi (md. 169/3).",
    )
    appeal_authority = models.CharField(
        "itiraz mercii", max_length=20, choices=ApprovalAuthority.choices
    )
    forward_deadline = models.DateField(
        "sevk son günü",
        null=True,
        blank=True,
        help_text="Başvuru + 5 iş günü; müdürlüğün üst kurula sevk süresi (md. 169/3).",
    )
    forwarded_on = models.DateField("üst kurula sevk tarihi", null=True, blank=True)
    result = models.CharField(
        "sonuç",
        max_length=12,
        choices=AppealResult.choices,
        default=AppealResult.PENDING,
        db_index=True,
    )
    resulted_on = models.DateField("sonuç tarihi", null=True, blank=True)
    result_notes = models.TextField("sonuç açıklaması", blank=True, default="")
    # md. 200/1-ç, 202/1-c, 204/1-b — itiraz kurulu kararı "değiştirdiyse" (REDUCED) kararın
    # eski ceza türü burada saklanır; karar yeni cezaya güncellenir (md. 170 puanı dahil).
    previous_penalty_type = models.CharField(
        "değişiklik öncesi ceza türü",
        max_length=24,
        choices=PenaltyType.choices,
        blank=True,
        default="",
    )
    # Eski ceza uzaklaştırmaysa gün sayısı: itiraz kurulu yalnız SÜREYİ indirmiş
    # olabilir (tür aynı kalır) — eski ceza tür + gün olarak okunabilsin (saha 14.11.2026).
    previous_suspension_days = models.PositiveSmallIntegerField(
        "değişiklik öncesi uzaklaştırma süresi (gün)", null=True, blank=True
    )

    class Meta:
        verbose_name = "disiplin itirazı"
        verbose_name_plural = "disiplin itirazları"
        ordering = ["-filed_on", "-created_at"]
        indexes = [
            models.Index(fields=["decision"], name="disc_appeal_decision_idx"),
            models.Index(fields=["result"], name="disc_appeal_result_idx"),
        ]

    def __str__(self) -> str:
        return f"İtiraz #{self.pk} (karar {self.decision_id}) — {self.get_result_display()}"
