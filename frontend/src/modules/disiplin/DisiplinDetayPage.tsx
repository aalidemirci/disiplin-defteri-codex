// Disiplin dosyası detay sayfası. Bölümler:
//   - Üst kart (tek kart, denetim 23.12.2026): künye + öğrenciler, ince aşama şeridi,
//     "Sıradaki" (öğrenci başına somut işler + state-machine eylemleri + override)
//   - Olay zaman çizelgesi (events) — her event card'ı aşamaya özgü alanlar gösterir
//   - Ekler (yükleme/indirme/silme)
//
// OYS `modules/disiplin/DisiplinDetayPage.tsx`'ten UYARLANDI (F4-D2). Sapmalar: auth yok
// (caps=ALL_CAPABILITIES; rol kapıları sabit açık, Limited/KVKK blokları yapısal korunur ama
// tetiklenmez); CaseStudent `student_id`→`id` (öğrenci çipi öğrenci kartına gider);
// rehber sevki personel sicili + sınıf sorumluluğundan önerilir, olayda ad snapshot'ı tutulur; ek yanıtı düz
// `is_duplicate` (warnings zarfı yok → snackbar bilgisi); toplantı katılanları `attendee_names`
// + kayıtta event bağı yok (uç kabul etmiyor); uyarıda `issued_by_name` yok; kişi arama
// studentLookupApi (düz dizi) / personnelLookupApi.

import { useCallback, useEffect, useId, useState } from "react";
import type { FormEvent } from "react";
import { Link, useParams } from "react-router-dom";

import { useTabParam } from "../../hooks/useTabParam";
import { UNSAVED_CONFIRM, useUnsavedEdits } from "../../hooks/useUnsavedEdits";
import { ApiError } from "../../lib/api";
import { saveBlob } from "../../lib/download";
import { SkeletonList } from "../../ui/Skeleton";
import { formatDate, formatDateTime, todayIso } from "../../lib/format";
import DecisionsSection from "./DecisionsSection";
import DocumentsSection from "./DocumentsSection";
import PeriodsSection from "./PeriodsSection";
import Autocomplete from "../../ui/Autocomplete";
import Button from "../../ui/Button";
import Card from "../../ui/Card";
import Dialog from "../../ui/Dialog";
import Icon from "../../ui/Icon";
import Select from "../../ui/Select";
import { useConfirm } from "../../ui/ConfirmProvider";
import { useSnackbar } from "../../ui/SnackbarProvider";
import Stepper from "../../ui/Stepper";
import Tabs, { tabPanelProps } from "../../ui/Tabs";
import TextField from "../../ui/TextField";
import { okulApi } from "../okul/api";
import type { Personnel } from "../okul/api";
import { kurulApi } from "../kurul/api";
import type { CouncilMeeting } from "../kurul/api";
import DosyaKatilimi, { EMPTY_CASE_ATTENDANCE } from "../kurul/DosyaKatilimi";
import type { CaseAttendanceValue } from "../kurul/DosyaKatilimi";
import VekaletUyarisi from "../kurul/VekaletUyarisi";
import {
  ALL_CAPABILITIES,
  BRANCH_TR,
  caseBranch,
  caseSteps,
  earlierStages,
  isDisciplineCommitteeReferred,
  isHonorCommitteeOnly,
  nextStepFor,
} from "./workflow";
import type { CaseBranch, CardAction, DisciplineTab } from "./workflow";
import {
  ATTACHMENT_TYPE_TR,
  COMMITTEE_MEMBER_TYPE_TR,
  disiplinApi,
  isTerminalStage,
  PARTICIPANT_PERSON_TYPE_TR,
  PARTICIPANT_ROLE_TR,
  personnelLookupApi,
  PETITIONER_TR,
  PRINCIPAL_DECISION_TR,
  STAGE_TR,
  studentLookupApi,
} from "./api";
import type {
  ActingChairOptions,
  AttachmentType,
  CaseStage,
  CaseStudent,
  CaseTask,
  DisciplineAttachment,
  DisciplineCase,
  DisciplineCommittee,
  DisciplineDecisionType,
  DisciplineEvent,
  DisciplineEventCreateBody,
  DisciplineMeeting,
  DisciplineParticipant,
  DisciplineWarning,
  ParticipantCreateBody,
  ParticipantPersonType,
  ParticipantRole,
  PetitionerRole,
  PrincipalDecision,
  TriageSuggestion,
} from "./api";

const STAGE_CHIP: Record<CaseStage, string> = {
  PETITION: "bg-tertiary-container text-on-tertiary-container",
  GUIDANCE_REFERRED: "bg-primary-container text-on-primary-container",
  GUIDANCE_RETURNED: "bg-secondary-container text-on-secondary-container",
  DECIDED: "bg-secondary-container text-on-secondary-container",
  COMMITTEE_DONE: "bg-primary-container text-on-primary-container",
  CLOSED: "bg-surface-container-high text-on-surface-variant",
};

// Aşama geri al (yalnız ADMIN; Tur 155, Talep 4 Faz 4c) — dosyayı seçilen daha erken aşamaya
// geri alır. Gerçek koruma (admin/orphan/gerekçe) backend'de; bu form yalnız hedef+gerekçe alır.
function RevertStageForm({
  caseId,
  currentStage,
  onCancel,
  onDone,
}: {
  caseId: number;
  currentStage: CaseStage;
  onCancel: () => void;
  onDone: () => void;
}) {
  const targets = earlierStages(currentStage);
  const fieldIdBase = useId();
  const [target, setTarget] = useState<string>(targets[targets.length - 1] ?? "");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const snackbar = useSnackbar();

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      if (!reason.trim()) throw new Error("Gerekçe zorunludur.");
      await disiplinApi.revertStage(caseId, {
        target_stage: target as CaseStage,
        reason: reason.trim(),
      });
      snackbar.success("Aşama geri alındı.");
      onDone();
    } catch (err) {
      const msg = err instanceof ApiError || err instanceof Error ? err.message : "Geri alınamadı.";
      setError(msg);
      setBusy(false);
    }
  };

  return (
    <div className="mt-4 space-y-3 rounded-shape-md border border-outline-variant bg-surface-container-low p-4">
      <p className="flex items-center gap-2 text-title-small text-on-surface">
        <Icon name="undo" size="base" className="text-primary" />
        Aşamayı geri al (yalnız yönetici)
      </p>
      <p className="text-body-small text-on-surface-variant">
        Dosyayı daha erken bir aşamaya geri alır (düzeltme). Gerekçe, işlemi bilinçli yapmanız için
        istenir; program bu metni saklamaz — kalıcı iz gerekiyorsa Evraklar sekmesindeki evrak
        kütüğüne “Belge ekle (manuel)” ile kısa bir not düşün. Karar aşaması öncesine geri almak
        için dosyada karar varsa önce kararı silmelisiniz.
      </p>
      <Select
        label="Hedef aşama"
        value={target}
        onChange={(e) => setTarget(e.target.value)}
        options={targets.map((s) => ({ value: s, label: STAGE_TR[s] }))}
      />
      <div>
        <label
          htmlFor={fieldIdBase}
          className="mb-1 block text-label-large text-on-surface-variant"
        >
          Gerekçe <span className="text-error">*</span>
        </label>
        <textarea
          id={fieldIdBase}
          rows={2}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
        />
      </div>
      {error && (
        <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="text" onClick={onCancel}>
          Vazgeç
        </Button>
        <Button icon="undo" onClick={submit} disabled={busy || !target}>
          {busy ? "Geri alınıyor…" : "Aşamayı geri al"}
        </Button>
      </div>
    </div>
  );
}

// Dosyayı kapat (Tur 180, Talep 1a) — kurul başkanı/ADMIN. Uygunluk backend'de
// hesaplanıp `close_eligible`/`close_eligible_on` ile gelir; uygun değilse buton pasif,
// ADMIN gerekçeyle erken (override) kapatabilir.
function CloseCaseForm({
  caseObj,
  isAdmin,
  onCancel,
  onDone,
}: {
  caseObj: DisciplineCase;
  isAdmin: boolean;
  onCancel: () => void;
  onDone: () => void;
}) {
  const fieldId = useId();
  const eligible = caseObj.close_eligible === true;
  const eligibleOn = caseObj.close_eligible_on;
  const eligibleReason = caseObj.close_eligible_reason;
  const [overrideReason, setOverrideReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const snackbar = useSnackbar();

  const doClose = async (override: boolean) => {
    setBusy(true);
    setError(null);
    try {
      await disiplinApi.closeCase(
        caseObj.id,
        override ? { override: true, override_reason: overrideReason.trim() } : {},
      );
      snackbar.success("Dosya kapatıldı.");
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Dosya kapatılamadı.");
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3 rounded-shape-md border border-outline-variant bg-surface-container-low p-4">
      <p className="flex items-center gap-2 text-title-small text-on-surface">
        <Icon name="lock" size="base" className="text-primary" />
        Dosyayı kapat
      </p>
      {eligible ? (
        <p className="text-body-small text-on-surface-variant">
          Dosya kapatılabilir. Kapanış sonrası yeni aşama eklenemez (gerekirse “Aşamayı geri al” ile
          dosya yeniden açılır).
        </p>
      ) : (
        <div className="flex items-start gap-2 rounded-shape-sm bg-tertiary-container px-4 py-3 text-body-small text-on-tertiary-container">
          <Icon name="schedule" size="base" />
          <span>
            Dosya henüz kapatılamaz;{" "}
            {eligibleReason?.replace(/\.$/, "") ||
              "karar(lar) için kapanış koşulları oluşmadı (onay / tebliğ / itiraz)"}
            {eligibleOn ? ` — en erken ${formatDate(eligibleOn)}` : ""}.
            {isAdmin && " Gerekçe yazarak erken kapatabilirsiniz."}
          </span>
        </div>
      )}
      {/* Kullanıcı kararı, 14.11.2026 — S9: cezasız karar tebliğle kapanışa hazırdır. */}
      <p className="text-label-small text-on-surface-variant">
        Kapanış kuralı: “Ceza verilmesine yer olmadığı” kararının tebliğ edilmesi yeterlidir —
        itiraz yolu olmadığından (md. 169/3) itiraz süresi ve tampon beklenmez. Cezalı kararda
        tebliğden sonra itiraz süresi (5 iş günü) ve 5 iş günü tampon beklenir; çok öğrencili dosya
        bütün kararlar uygun olunca kapanır.
      </p>
      {!eligible && isAdmin && (
        <div>
          <label htmlFor={fieldId} className="mb-1 block text-label-large text-on-surface-variant">
            Erken kapatma gerekçesi <span className="text-error">*</span>
          </label>
          <textarea
            id={fieldId}
            rows={2}
            value={overrideReason}
            onChange={(e) => setOverrideReason(e.target.value)}
            placeholder="Örn. veli elden tebligat almadı, PTT ile tebliğe çıkıldı…"
            className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
          />
          <p className="mt-1 text-label-small text-on-surface-variant">
            Gerekçe, erken kapatmayı bilinçli yapmanız için istenir; program bu metni saklamaz —
            kalıcı iz gerekiyorsa evrak kütüğüne manuel bir belge notu ekleyin.
          </p>
        </div>
      )}
      {error && (
        <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="text" onClick={onCancel} disabled={busy}>
          Vazgeç
        </Button>
        {eligible ? (
          <Button icon="lock" onClick={() => void doClose(false)} disabled={busy}>
            {busy ? "Kapatılıyor…" : "Dosyayı kapat"}
          </Button>
        ) : (
          isAdmin && (
            <Button
              icon="lock"
              onClick={() => void doClose(true)}
              disabled={busy || !overrideReason.trim()}
            >
              {busy ? "Kapatılıyor…" : "Erken kapat"}
            </Button>
          )
        )}
      </div>
    </div>
  );
}

// Dosya künyesi düzeltme (bulgu #22) — dilekçe tarihi/veren/rol/özet. Dosyanın
// öğrenci listesi ve aşaması BURADAN değişmez (onların kendi yolları var);
// backend `PATCH cases/<id>/` yalnız bu dört alanı kabul eder ve kapalı dosyada
// reddeder — buton da o durumda gösterilmez.
function CaseIdentityDialog({
  caseObj,
  onClose,
  onSaved,
}: {
  caseObj: DisciplineCase;
  onClose: () => void;
  onSaved: () => void;
}) {
  const [petitionDate, setPetitionDate] = useState(caseObj.petition_date);
  const [petitionerName, setPetitionerName] = useState(caseObj.petitioner_name);
  const [petitionerRole, setPetitionerRole] = useState<PetitionerRole>(caseObj.petitioner_role);
  const [summary, setSummary] = useState(caseObj.summary);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const snackbar = useSnackbar();
  const fieldId = useId();

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      if (!petitionDate) throw new Error("Dilekçe tarihi zorunludur.");
      if (!petitionerName.trim()) throw new Error("Dilekçeyi veren kişi zorunludur.");
      await disiplinApi.patchCase(caseObj.id, {
        petition_date: petitionDate,
        petitioner_name: petitionerName.trim(),
        petitioner_role: petitionerRole,
        summary: summary.trim(),
      });
      snackbar.success("Dosya künyesi güncellendi.");
      onSaved();
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Künye güncellenemedi.";
      setError(msg);
      setBusy(false);
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title="Dosya künyesini düzenle"
      wide
      actions={
        <>
          <Button type="button" variant="text" onClick={onClose} disabled={busy}>
            Vazgeç
          </Button>
          <Button icon="check" onClick={submit} disabled={busy}>
            {busy ? "Kaydediliyor…" : "Kaydet"}
          </Button>
        </>
      }
    >
      <div className="space-y-4 text-on-surface">
        <p className="text-body-small text-on-surface-variant">
          Yalnız dosya künyesi düzeltilir; öğrenciler Taraflar sekmesinden, aşama ise eylem
          çubuğundan yönetilir.
        </p>
        <TextField
          label="Dilekçe tarihi"
          type="date"
          required
          value={petitionDate}
          onChange={(e) => setPetitionDate(e.target.value)}
        />
        <TextField
          label="Dilekçeyi veren kişi"
          required
          value={petitionerName}
          onChange={(e) => setPetitionerName(e.target.value)}
          placeholder="Ad soyad"
        />
        <Select
          label="Dilekçeyi verenin rolü"
          required
          value={petitionerRole}
          onChange={(e) => setPetitionerRole(e.target.value as PetitionerRole)}
          options={(Object.entries(PETITIONER_TR) as [PetitionerRole, string][]).map(
            ([value, label]) => ({ value, label }),
          )}
        />
        <div>
          <label htmlFor={fieldId} className="mb-1 block text-label-large text-on-surface-variant">
            Olay özeti
          </label>
          <textarea
            id={fieldId}
            rows={4}
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
          />
        </div>

        {error && (
          <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
            <Icon name="error" size="sm" />
            <span>{error}</span>
          </div>
        )}
      </div>
    </Dialog>
  );
}

const CASE_TABS: readonly DisciplineTab[] = ["genel", "taraflar", "kurul", "evraklar"];

export default function DisiplinDetayPage() {
  const { id } = useParams<{ id: string }>();
  const caseId = Number(id);
  // Auth yok (tek kullanıcı): operatör tüm aktörleri üstlenir — OYS rol kapıları
  // (CAN_UPDATE_DISCIPLINE_CASE, ADMIN) sabit açık (workflow.ALL_CAPABILITIES).
  const caps = ALL_CAPABILITIES;
  const canUpdate = caps.isMudur || caps.isAdmin;
  const isAdmin = caps.isAdmin;

  const [data, setData] = useState<DisciplineCase | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState<CaseStage | "OVERRIDE" | "CLOSE" | null>(null);
  const [uploading, setUploading] = useState(false);
  // Sekme adres çubuğunda: panel ve toplantı bağlantıları ilgili sekmeyi doğrudan açar.
  const [tab, setTab] = useTabParam<DisciplineTab>("sekme", CASE_TABS, "genel");
  const { onFocusCapture, onChangeCapture, hasUnsaved } = useUnsavedEdits();
  const confirm = useConfirm();
  const [reverting, setReverting] = useState(false);
  const [editingIdentity, setEditingIdentity] = useState(false);
  // §7.5 tazeleme sayaçları: uyarı kaydı yönlendirme önerisini, dosya toplantısı EK-1/karar
  // bölümünün verisini besler — biri değişince öteki bayat kalmasın.
  const [triageVersion, setTriageVersion] = useState(0);
  const [meetingVersion, setMeetingVersion] = useState(0);
  // S8: karar toplantıya bağlıdır — karar eklenince/silinince/başka toplantıya bağlanınca
  // toplantı kartları (bağlı kararlar, "Sil" görünürlüğü) yeniden çekilir.
  const [decisionVersion, setDecisionVersion] = useState(0);

  // `silent`: iskelet göstermeden arka planda tazeler — bölüm içi işlemlerden
  // (katılımcı senkronu gibi) sonra kartların yerinde kalması için.
  const load = useCallback(
    (silent = false) => {
      if (!silent) setLoading(true);
      disiplinApi
        .getCase(caseId)
        .then((c) => {
          setData(c);
          setError(null);
        })
        .catch((e: unknown) => setError(e instanceof ApiError ? e.message : "Dosya yüklenemedi."))
        .finally(() => setLoading(false));
    },
    [caseId],
  );
  useEffect(() => {
    if (Number.isFinite(caseId)) load();
  }, [caseId, load]);

  if (loading) {
    return <SkeletonList rows={5} />;
  }
  if (error || !data) {
    return (
      <div className="space-y-4">
        <Link to="/disiplin" className="text-label-large text-primary hover:underline">
          ← Disiplin listesine dön
        </Link>
        <Card elevation={1} className="p-6">
          <p className="text-body-medium text-error">{error ?? "Dosya bulunamadı."}</p>
        </Card>
      </div>
    );
  }

  // OYS'de backend Limited (KVKK) görünümde events döndürmezdi; tek kullanıcılı
  // masaüstünde detay daima tam döner — bayrak yapısal sadakat için korunur.
  const isLimited = data.events === undefined;
  const terminal = isTerminalStage(data.current_stage);
  const branch = caseBranch(data.events);
  const steps = caseSteps(data.current_stage, branch, data.events);
  // Rol-duyarlı ekran (Tur 112) → tek kullanıcıda tüm yetenekler sabit açık;
  // kurul başkanı eşlemesi (committee_chair_id) gereksizleşti.
  const honorOnly = isHonorCommitteeOnly(data.events);
  const nextStep = nextStepFor(data.current_stage, branch, caps, honorOnly);
  const tasks = data.next_tasks ?? [];
  // Sekme değişince içerik DOM'dan kalkar; yarım kalan form sorulmadan silinmez.
  const changeTab = async (next: DisciplineTab) => {
    if (next === tab) return;
    if (hasUnsaved() && !(await confirm(UNSAVED_CONFIRM))) return;
    setTab(next);
  };
  const runAction = (action: CardAction): void => {
    if (action.kind.type === "stage") setAdding(action.kind.stage);
    else if (action.kind.type === "close") setAdding("CLOSE");
    else void changeTab(action.kind.tab);
  };
  // Sekme içi bölüm kapıları (Tur 112) — görev ayrımı (müdür / kurul başkanı / memur).
  const canRecordMeeting = caps.isChair || caps.isAdmin;
  const canManageParticipants = caps.isMudur || caps.isChair || caps.isAdmin;
  const canIssueWarning = caps.isMudur || caps.isAdmin;
  const canManageEvrak = caps.isMudur || caps.isChair || caps.isMemur || caps.isAdmin;

  return (
    <div className="space-y-6">
      <div className="flex items-center gap-2 text-label-large text-on-surface-variant">
        <Link to="/disiplin" className="hover:text-on-surface">
          ← Disiplin
        </Link>
        <span>/</span>
        <span className="font-mono text-on-surface">{data.case_no}</span>
      </div>

      {/* Üst bilgi kartı */}
      <Card elevation={2} className="space-y-3 px-5 py-4">
        <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-title-large text-on-surface">{data.case_no}</p>
              <span
                className={`inline-flex items-center rounded-shape-xl px-2.5 py-0.5 text-label-medium ${STAGE_CHIP[data.current_stage]}`}
              >
                {STAGE_TR[data.current_stage]}
              </span>
              {branch && (
                <span
                  className={`inline-flex items-center rounded-shape-xl px-2.5 py-0.5 text-label-medium ${
                    branch === "B"
                      ? "bg-primary-container text-on-primary-container"
                      : "bg-tertiary-container text-on-tertiary-container"
                  }`}
                  title={
                    branch === "B"
                      ? honorOnly
                        ? "Onur Kuruluna sevk edildi"
                        : "Disiplin kuruluna sevk edildi"
                      : "Yazılı uyarı ile yürüyor (kurul yok)"
                  }
                >
                  {honorOnly ? "Onur kurulu" : BRANCH_TR[branch]}
                </span>
              )}
              {data.closed_at && (
                <span className="inline-flex items-center rounded-shape-xl bg-surface-container-high px-2 py-0.5 text-label-small text-on-surface-variant">
                  Kapanış: {formatDate(data.closed_at)}
                </span>
              )}
              {isLimited && (
                <span
                  className="inline-flex items-center gap-1 rounded-shape-xl bg-surface-container-high px-2 py-0.5 text-label-small text-on-surface-variant"
                  title="Tam erişim yok; özet, olaylar ve ekler gizli."
                >
                  <Icon name="lock" size="sm" />
                  Sınırlı görünüm
                </span>
              )}
            </div>
            <p className="mt-1 text-body-medium text-on-surface-variant">
              Dilekçe: {formatDate(data.petition_date)}
              {data.petitioner_name && ` · ${data.petitioner_name}`}
              {data.petitioner_role && ` (${PETITIONER_TR[data.petitioner_role]})`}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-1">
            {/* Künye düzeltmesi kapalı dosyada yapılamaz (backend `update_case`
                da reddeder); kapanış öncesi aşamaya geri alınmalıdır. */}
            {canUpdate && !data.closed_at && (
              <Button variant="text" icon="edit" onClick={() => setEditingIdentity(true)}>
                Künye düzenle
              </Button>
            )}
            {isAdmin && earlierStages(data.current_stage).length > 0 && (
              <Button variant="text" icon="undo" onClick={() => setReverting((v) => !v)}>
                Aşamayı geri al
              </Button>
            )}
          </div>
        </div>
        {editingIdentity && (
          <CaseIdentityDialog
            caseObj={data}
            onClose={() => setEditingIdentity(false)}
            onSaved={() => {
              setEditingIdentity(false);
              load(true);
            }}
          />
        )}
        {reverting && (
          <RevertStageForm
            caseId={caseId}
            currentStage={data.current_stage}
            onCancel={() => setReverting(false)}
            onDone={() => {
              setReverting(false);
              load();
            }}
          />
        )}

        {/* Öğrenciler — çip öğrenci kartını açar (geçmiş dosyalar, cezalar, puan). */}
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-label-medium text-on-surface-variant">İlgili öğrenciler</p>
          <ul className="flex flex-wrap gap-2">
            {data.students.map((s) => (
              <li key={s.id}>
                <Link
                  to={`/kisiler/ogrenci/${s.id}`}
                  title="Öğrenci kartını aç"
                  className="inline-flex items-center gap-2 rounded-shape-xl bg-surface-container-low px-3 py-1 text-body-medium text-on-surface transition hover:bg-surface-container-high focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                >
                  <Icon name="person" size="sm" />
                  {s.full_name}
                  {s.class_label && (
                    <span className="text-label-small text-on-surface-variant">
                      · {s.class_label} · #{s.student_number}
                    </span>
                  )}
                </Link>
              </li>
            ))}
          </ul>
        </div>

        {/* Aşama rayı — state-machine görselleştirmesi (Tur 108) */}
        {!isLimited && <Stepper compact items={steps} ariaLabel="Disiplin süreci aşamaları" />}

        {/* Sıradaki adım — somut işler + state-machine eylemleri (Tur 108) */}
        {!isLimited && canUpdate && (
          <div className="border-t border-outline-variant/70 pt-3">
            {adding === null ? (
              <div className="space-y-2">
                <div className="flex items-start gap-2">
                  <Icon name="arrow_forward" className="mt-0.5 text-primary" />
                  <div className="min-w-0 flex-1">
                    <p className="text-title-small text-on-surface">{nextStep.title}</p>
                    {tasks.length > 0 ? (
                      <>
                        <CaseTaskList tasks={tasks} />
                        <details className="mt-1 text-body-small text-on-surface-variant">
                          <summary className="w-fit cursor-pointer rounded-shape-xs text-label-medium text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary">
                            Bu aşamada ne yapılır?
                          </summary>
                          <p className="mt-1">{nextStep.description}</p>
                        </details>
                      </>
                    ) : (
                      <p className="text-body-small text-on-surface-variant">
                        {nextStep.description}
                      </p>
                    )}
                    {nextStep.ownerNote && (
                      <p className="mt-1 flex items-center gap-1 text-label-small text-on-surface-variant">
                        <Icon name="info" size="sm" />
                        {nextStep.ownerNote}
                      </p>
                    )}
                  </div>
                </div>
                {(nextStep.actions.length > 0 || (isAdmin && !terminal)) && (
                  <div className="flex flex-wrap gap-2">
                    {nextStep.actions.map((action) => (
                      <Button
                        key={action.key}
                        variant={action.variant}
                        icon={action.icon}
                        onClick={() => runAction(action)}
                      >
                        {action.label}
                      </Button>
                    ))}
                    {isAdmin && !terminal && (
                      <Button
                        variant="text"
                        icon="admin_panel_settings"
                        onClick={() => setAdding("OVERRIDE")}
                      >
                        Aşama atla (gerekçeli)
                      </Button>
                    )}
                  </div>
                )}
              </div>
            ) : adding === "CLOSE" ? (
              <CloseCaseForm
                caseObj={data}
                isAdmin={isAdmin}
                onCancel={() => setAdding(null)}
                onDone={() => {
                  setAdding(null);
                  load();
                }}
              />
            ) : (
              <EventForm
                caseObj={data}
                stage={adding === "OVERRIDE" ? "DECIDED" : adding}
                isOverride={adding === "OVERRIDE"}
                onCancel={() => setAdding(null)}
                onAdded={() => {
                  setAdding(null);
                  load(); // events listesini güncellemek için detayı yeniden çek
                }}
              />
            )}
          </div>
        )}
      </Card>

      {/* Aşama-bağlamlı çalışma alanı — sekmeler (Tur 108) */}
      {!isLimited && (
        <div className="space-y-4">
          <Tabs
            ariaLabel="Disiplin dosyası bölümleri"
            active={tab}
            onChange={(key) => void changeTab(key as DisciplineTab)}
            items={[
              { key: "genel", label: "Genel", icon: "summarize" },
              { key: "taraflar", label: "Taraflar", icon: "groups" },
              { key: "kurul", label: "Kurul & Karar", icon: "gavel" },
              { key: "evraklar", label: "Evraklar", icon: "folder" },
            ]}
            idBase="disiplin-dosya"
          />

          <div
            {...tabPanelProps("disiplin-dosya", tab)}
            onFocusCapture={onFocusCapture}
            onChangeCapture={onChangeCapture}
          >
            {/* Genel: olay özeti + aşama geçmişi + triaj */}
            {tab === "genel" && (
              <div className="space-y-6">
                {data.summary && (
                  <Card elevation={1} className="p-6">
                    <p className="text-title-medium text-on-surface">Olay özeti</p>
                    <p className="mt-2 whitespace-pre-wrap text-body-medium text-on-surface">
                      {data.summary}
                    </p>
                  </Card>
                )}
                <EventsTimeline events={data.events ?? []} />
                <TriageSection caseObj={data} refreshKey={triageVersion} />
              </div>
            )}

            {/* Taraflar: rollü katılımcılar + müdür uyarıları */}
            {tab === "taraflar" && (
              <div className="space-y-6">
                <ParticipantsSection
                  caseObj={data}
                  canManage={canManageParticipants}
                  onCaseChanged={() => load(true)}
                />
                <WarningsSection
                  caseObj={data}
                  canManage={canIssueWarning}
                  branch={branch}
                  onChanged={() => setTriageVersion((v) => v + 1)}
                />
              </div>
            )}

            {/* Kurul & Karar: toplantılar + resmî kararlar/EK-1/itiraz + süreler/uzatma/tedbir */}
            {tab === "kurul" && (
              <div className="space-y-6">
                <MeetingsSection
                  caseObj={data}
                  canManage={canRecordMeeting}
                  refreshToken={decisionVersion}
                  onChanged={() => {
                    setMeetingVersion((v) => v + 1);
                    load(true);
                  }}
                />
                {/* key: toplantı kaydı/silme sonrası karar bölümü verisini yeniden çeker. */}
                <DecisionsSection
                  key={meetingVersion}
                  caseObj={data}
                  caps={caps}
                  onCaseChanged={() => {
                    setDecisionVersion((v) => v + 1);
                    load(true);
                  }}
                />
                <PeriodsSection caseObj={data} caps={caps} onChanged={() => load(true)} />
              </div>
            )}

            {/* Evraklar: evrak üretimi + kütük + dosya ekleri */}
            {tab === "evraklar" && (
              <div className="space-y-6">
                {/* S7/K4: belgelerde başkan hanesinin neden boş basıldığı evrak üretilirken
                    de görünür. */}
                <VekaletUyarisi warnings={data.chair_warnings} />
                <DocumentsSection caseObj={data} canManage={canManageEvrak} />
                {/* Auth yok: OYS'nin indirme rol kapısı (CAN_DOWNLOAD_DISCIPLINE_FILE)
                    evrak yetkisiyle aynı — sabit açık. */}
                <AttachmentsSection
                  caseObj={data}
                  canDownload={canManageEvrak}
                  canManage={canManageEvrak}
                  uploading={uploading}
                  setUploading={setUploading}
                  onChanged={load}
                />
              </div>
            )}
          </div>
        </div>
      )}

      {isLimited && (
        <Card elevation={1} className="p-6">
          <p className="text-body-medium text-on-surface-variant">
            <Icon name="info" size="base" className="mr-1 align-middle" />
            Bu dosyanın olay özeti, aşama detayları ve dosya ekleri bu görünümde gösterilmiyor.
          </p>
        </Card>
      )}
    </div>
  );
}

/** "Sıradaki" kartının öğrenci başına işleri: yapılacaklar dolu, beklenenler soluk satır. */
function CaseTaskList({ tasks }: { tasks: CaseTask[] }) {
  return (
    <ul aria-label="Bekleyen işler" className="mt-1 space-y-1">
      {tasks.map((task, i) => (
        // Aynı adlı iki öğrenci olabilir; satırların kimliği yoktur.
        <li
          key={i}
          className={`flex items-start gap-2 text-body-medium ${
            task.waiting ? "text-on-surface-variant" : "text-on-surface"
          }`}
        >
          <Icon
            name={
              task.waiting ? "hourglass_empty" : task.overdue ? "warning" : "radio_button_unchecked"
            }
            size="sm"
            className={`mt-1 ${task.overdue ? "text-error" : task.waiting ? "" : "text-primary"}`}
          />
          <span>
            {task.title}
            {task.due_date && (
              <span className={task.overdue ? "font-semibold text-error" : ""}>
                {" "}
                · {task.waiting ? "" : "son gün "}
                {formatDate(task.due_date)}
                {task.overdue && " (geçti)"}
              </span>
            )}
            {task.statute_ref && (
              <span className="text-label-small text-on-surface-variant">
                {" "}
                · {task.statute_ref}
              </span>
            )}
          </span>
        </li>
      ))}
    </ul>
  );
}

function stageIcon(stage: CaseStage): string {
  switch (stage) {
    case "GUIDANCE_REFERRED":
      return "psychology";
    case "GUIDANCE_RETURNED":
      return "psychology_alt";
    case "DECIDED":
      return "gavel";
    case "COMMITTEE_DONE":
      return "how_to_vote";
    case "CLOSED":
      return "lock";
    default:
      return "add";
  }
}

// ---------------------------------------------------------------------------
// Olay zaman çizelgesi
// ---------------------------------------------------------------------------

function EventsTimeline({ events }: { events: DisciplineEvent[] }) {
  if (events.length === 0) {
    return (
      <Card elevation={1} className="p-6">
        <p className="text-title-medium text-on-surface">Aşama geçmişi</p>
        <p className="mt-2 text-body-medium text-on-surface-variant">Henüz aşama kaydı yok.</p>
      </Card>
    );
  }
  return (
    <Card elevation={1} className="p-6">
      <p className="text-title-medium text-on-surface">Aşama geçmişi ({events.length})</p>
      <ol className="mt-4 space-y-4">
        {events.map((e) => (
          <li key={e.id} className="relative pl-8">
            <span className="absolute left-0 top-1 flex h-6 w-6 items-center justify-center rounded-full bg-primary text-on-primary">
              <Icon name={stageIcon(e.stage)} size="sm" />
            </span>
            <div className="rounded-shape-md border border-outline-variant bg-surface-container-low p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-body-large text-on-surface">{STAGE_TR[e.stage]}</p>
                <p className="text-label-small text-on-surface-variant">
                  {formatDate(e.event_date)} · kayıt: {formatDateTime(e.recorded_at)}
                </p>
              </div>
              {e.is_override && (
                <p className="mt-1 inline-flex items-center gap-1 rounded-shape-xs bg-error-container px-2 py-0.5 text-label-small text-on-error-container">
                  <Icon name="admin_panel_settings" size="xs" />
                  Gerekçeli istisna · {e.override_reason || "(gerekçe yok)"}
                </p>
              )}
              <EventStageDetails event={e} />
              {e.notes && (
                <p className="mt-2 whitespace-pre-wrap text-body-medium text-on-surface-variant">
                  {e.notes}
                </p>
              )}
            </div>
          </li>
        ))}
      </ol>
    </Card>
  );
}

function EventStageDetails({ event: e }: { event: DisciplineEvent }) {
  // Sapma: rehber FK yok — yalnız ad snapshot'ı (assigned_guidance_name).
  if (e.stage === "GUIDANCE_REFERRED" && e.assigned_guidance_name) {
    return (
      <p className="mt-1 text-body-small text-on-surface-variant">
        Sevk edilen rehber: {e.assigned_guidance_name}
      </p>
    );
  }
  if (e.stage === "GUIDANCE_RETURNED" && e.guidance_outcome) {
    return (
      <p className="mt-1 whitespace-pre-wrap text-body-medium text-on-surface">
        <span className="text-label-small text-on-surface-variant">Rehberlik raporu: </span>
        {e.guidance_outcome}
      </p>
    );
  }
  if (e.stage === "DECIDED" && e.principal_decisions && e.principal_decisions.length > 0) {
    return (
      <div className="mt-1 flex flex-wrap gap-1">
        {e.principal_decisions.map((d) => (
          <span
            key={d}
            className="inline-flex items-center rounded-shape-xl bg-secondary-container px-2 py-0.5 text-label-small text-on-secondary-container"
          >
            {PRINCIPAL_DECISION_TR[d]}
          </span>
        ))}
      </div>
    );
  }
  if (e.stage === "COMMITTEE_DONE") {
    return (
      <div className="mt-1 space-y-1">
        {e.committee_decision_type && (
          <p className="text-body-small text-on-surface-variant">
            Karar tipi: {e.committee_decision_type_name ?? `#${e.committee_decision_type}`}
          </p>
        )}
        {e.committee_decision_text && (
          <p className="whitespace-pre-wrap text-body-medium text-on-surface">
            {e.committee_decision_text}
          </p>
        )}
      </div>
    );
  }
  return null;
}

// ---------------------------------------------------------------------------
// Yeni aşama formu (state'e özgü alanlar)
// ---------------------------------------------------------------------------

function EventForm({
  caseObj,
  stage,
  isOverride,
  onCancel,
  onAdded,
}: {
  caseObj: DisciplineCase;
  stage: CaseStage;
  isOverride: boolean;
  onCancel: () => void;
  onAdded: () => void;
}) {
  const today = todayIso();

  const [eventDate, setEventDate] = useState(today);
  const [notes, setNotes] = useState("");
  const [selectedStage, setSelectedStage] = useState<CaseStage>(stage);

  // GUIDANCE_REFERRED: seçim personel sicilinden yapılır; sınıf sorumluluğu varsa
  // otomatik önerilir. Olayda FK yerine ad snapshot'ı kalır (geçmiş bütünlüğü).
  const [guidanceName, setGuidanceName] = useState("");
  const [guidancePerson, setGuidancePerson] = useState<Personnel | null>(null);
  const [guidanceHint, setGuidanceHint] = useState(
    "Personel listesinden seçin; ad, unvan veya branşla arayabilirsiniz.",
  );

  const [guidanceOutcome, setGuidanceOutcome] = useState("");

  // Tek seçim (Tur 109): müdür ya uyarır ya bir kurula sevk eder — bir arada olmaz.
  const [principalDecision, setPrincipalDecision] = useState<PrincipalDecision | "">("");

  const [committeeTypeId, setCommitteeTypeId] = useState<string>("");
  const [committeeText, setCommitteeText] = useState("");
  const [decisionTypes, setDecisionTypes] = useState<DisciplineDecisionType[]>([]);

  const [overrideReason, setOverrideReason] = useState("");

  // Kullanıcı kararı, 14.11.2026 — S10: md. 157/7-e engeli (önceki ceza/uyarısı olan
  // öğrenciye yazılı uyarı) aşama atlama override'ından AYRI onay + AYRI gerekçe ister.
  // Geçmiş triaj ucundan okunur; okunamazsa kutu yine sunulur (sunucu engel yoksa yok sayar).
  const [priorHistory, setPriorHistory] = useState<"none" | "blocked" | "unknown">("none");
  const [blockedNames, setBlockedNames] = useState<string[]>([]);
  const [warningBlockOverride, setWarningBlockOverride] = useState(false);
  const [warningBlockReason, setWarningBlockReason] = useState("");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const snackbar = useSnackbar();
  const fieldIdBase = useId();

  useEffect(() => {
    let cancelled = false;
    disiplinApi
      .triageSuggestion(caseObj.id)
      .then((triage) => {
        if (cancelled) return;
        const blocked = triage.students.filter((s) => s.should_route_to_committee);
        setBlockedNames(
          blocked
            .map((s) => caseObj.students.find((st) => st.id === s.student_id)?.full_name ?? "")
            .filter(Boolean),
        );
        setPriorHistory(
          blocked.length > 0 || triage.should_route_to_committee ? "blocked" : "none",
        );
      })
      .catch(() => {
        if (!cancelled) setPriorHistory("unknown");
      });
    return () => {
      cancelled = true;
    };
  }, [caseObj.id, caseObj.students]);

  const needsWarningBlockOverride =
    selectedStage === "DECIDED" &&
    principalDecision === "WRITTEN_WARNING" &&
    priorHistory !== "none";

  // COMMITTEE_DONE için karar tipi listesi
  useEffect(() => {
    if (selectedStage === "COMMITTEE_DONE") {
      disiplinApi
        .listDecisionTypes()
        .then((types) => setDecisionTypes(types.filter((t) => t.is_active)))
        .catch(() => setDecisionTypes([]));
    }
  }, [selectedStage]);

  useEffect(() => {
    if (selectedStage !== "GUIDANCE_REFERRED" || guidanceName) return;
    let cancelled = false;
    okulApi
      .listClassResponsibilities()
      .then((responsibilities) => {
        if (cancelled) return;
        const labels = new Set(
          caseObj.students.map((student) => student.class_label).filter(Boolean),
        );
        const matched = responsibilities.filter(
          (row) => labels.has(row.class_label) && row.guidance_teacher_detail,
        );
        const candidates = Array.from(
          new Map(
            matched
              .map((row) => row.guidance_teacher_detail)
              .filter((person): person is Personnel => person !== null)
              .map((person) => [person.id, person]),
          ).values(),
        );
        if (candidates.length === 1) {
          setGuidancePerson(candidates[0]);
          setGuidanceName(candidates[0].full_name);
          setGuidanceHint(
            `${Array.from(labels).join(", ")} sınıf sorumluluğundan otomatik önerildi; isterseniz değiştirebilirsiniz.`,
          );
        } else if (candidates.length > 1) {
          setGuidanceHint(
            "Dosyadaki sınıfların rehber öğretmenleri farklı; sevki yürütecek personeli seçin.",
          );
        } else {
          setGuidanceHint(
            "Bu sınıf için eşleştirme yok; bütün personel sicilinde ad, unvan veya branşla arayın.",
          );
        }
      })
      .catch(() =>
        setGuidanceHint(
          "Sınıf eşleştirmesi okunamadı; bütün personel sicilinde arama yapabilirsiniz.",
        ),
      );
    return () => {
      cancelled = true;
    };
  }, [caseObj.students, guidanceName, selectedStage]);

  const searchGuidancePersonnel = useCallback(async (query: string) => {
    const page = await okulApi.listPersonnel({ search: query, limit: 50 });
    return page.results;
  }, []);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body: DisciplineEventCreateBody = {
        stage: selectedStage,
        event_date: eventDate,
        notes: notes.trim(),
        override: isOverride,
        override_reason: isOverride ? overrideReason.trim() : "",
      };
      if (selectedStage === "GUIDANCE_REFERRED") {
        if (!guidanceName.trim()) throw new Error("Rehber öğretmen adı zorunludur.");
        body.assigned_guidance_name = guidanceName.trim();
      }
      if (selectedStage === "GUIDANCE_RETURNED") {
        if (!guidanceOutcome.trim()) throw new Error("Rehberlik raporu zorunludur.");
        body.guidance_outcome = guidanceOutcome.trim();
      }
      if (selectedStage === "DECIDED") {
        if (!principalDecision) throw new Error("Müdür değerlendirmesi seçilmelidir (tek seçim).");
        body.principal_decisions = [principalDecision];
        if (needsWarningBlockOverride) {
          if (priorHistory === "blocked" && !warningBlockOverride) {
            throw new Error(
              "md. 157/7-e engeli ayrı onay ister: öğrencinin önceki cezası/uyarısı var. " +
                "Yazılı uyarı verilecekse 'md. 157/7-e engelini aşıyorum' kutusunu işaretleyin " +
                "ya da dosyayı disiplin kuruluna sevk edin.",
            );
          }
          if (warningBlockOverride) {
            if (!warningBlockReason.trim()) {
              throw new Error("md. 157/7-e engelini aşma gerekçesi zorunludur.");
            }
            body.warning_block_override = true;
            body.warning_block_override_reason = warningBlockReason.trim();
          }
        }
      }
      if (selectedStage === "COMMITTEE_DONE") {
        if (!committeeTypeId) throw new Error("Kurul karar tipi seçilmelidir.");
        if (!committeeText.trim()) throw new Error("Kurul karar metni zorunludur.");
        body.committee_decision_type_id = Number(committeeTypeId);
        body.committee_decision_text = committeeText.trim();
      }
      await disiplinApi.addEvent(caseObj.id, body);
      snackbar.success("Aşama eklendi.");
      onAdded();
    } catch (err) {
      const msg =
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Aşama eklenemedi.";
      setError(msg);
      setBusy(false);
    }
  };

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <p className="text-title-medium text-on-surface">
        {isOverride ? "Aşama atla (gerekçeli)" : `Yeni aşama: ${STAGE_TR[selectedStage]}`}
      </p>

      {isOverride && (
        <>
          <Select
            label="Hedef aşama"
            required
            value={selectedStage}
            onChange={(e) => setSelectedStage(e.target.value as CaseStage)}
            options={Object.entries(STAGE_TR).map(([value, label]) => ({ value, label }))}
          />
          <TextField
            label="Aşama atlama gerekçesi"
            required
            value={overrideReason}
            onChange={(e) => setOverrideReason(e.target.value)}
            helperText="Gerekçe aşama kaydında saklanır; zaman çizelgesinde 'Gerekçeli istisna' rozetiyle görünür."
          />
        </>
      )}

      <TextField
        label="Aşama tarihi"
        type="date"
        required
        value={eventDate}
        onChange={(e) => setEventDate(e.target.value)}
      />

      {/* Aşamaya özgü alanlar */}
      {selectedStage === "GUIDANCE_REFERRED" && (
        <Autocomplete<Personnel>
          label="Rehber öğretmen"
          required
          selected={guidancePerson}
          onSelect={(person) => {
            setGuidancePerson(person);
            setGuidanceName(person.full_name);
          }}
          onClear={() => {
            setGuidancePerson(null);
            setGuidanceName("");
          }}
          search={searchGuidancePersonnel}
          getKey={(person) => person.id}
          getLabel={(person) => person.full_name}
          getSublabel={(person) => [person.title, person.branch].filter(Boolean).join(" · ")}
          minChars={0}
          allowFreeText
          freeText={guidancePerson ? "" : guidanceName}
          onFreeText={setGuidanceName}
          placeholder="Personel listesinden seçin veya ad yazın…"
          helperText={guidanceHint}
        />
      )}

      {selectedStage === "GUIDANCE_RETURNED" && (
        <div>
          <label
            htmlFor={`${fieldIdBase}-guidance`}
            className="mb-1 block text-label-large text-on-surface-variant"
          >
            Rehberlik raporu <span className="text-error">*</span>
          </label>
          <textarea
            id={`${fieldIdBase}-guidance`}
            required
            rows={4}
            value={guidanceOutcome}
            onChange={(e) => setGuidanceOutcome(e.target.value)}
            placeholder="Rehberliğin değerlendirme/raporu (müdür değerlendirmesine esas)."
            className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
          />
        </div>
      )}

      {selectedStage === "DECIDED" && (
        // Erişilebilirlik: grup başlığıyla adlandırılır (radiogroup + aria-labelledby),
        // her düğme kendi etiket metnine açıkça bağlanır ve `value` taşır — yoksa
        // erişilebilirlik ağacında üç düğme de tarayıcı varsayılanı "on" görünüyordu.
        <div
          role="radiogroup"
          aria-required="true"
          aria-labelledby={`${fieldIdBase}-principal-label`}
          aria-describedby={`${fieldIdBase}-principal-desc`}
        >
          <p
            id={`${fieldIdBase}-principal-label`}
            className="mb-1 text-label-large text-on-surface-variant"
          >
            Müdür değerlendirmesi / sevk kararı <span className="text-error">*</span> (tek seçim)
          </p>
          <p
            id={`${fieldIdBase}-principal-desc`}
            className="mb-2 text-body-small text-on-surface-variant"
          >
            Müdür ya yazılı uyarı verir (yalnız daha önce ceza/uyarı almamış öğrenciye — md. 157/7;
            e-Okul&apos;a işlenmez, dosya kapanır) ya da bir kurula sevk eder; ikisi bir arada
            olmaz. Kurula sevkte süreci kurul başkanı yürütür.
          </p>
          <div className="flex flex-col gap-2">
            {(Object.entries(PRINCIPAL_DECISION_TR) as [PrincipalDecision, string][]).map(
              ([code, label]) => (
                <label
                  key={code}
                  htmlFor={`${fieldIdBase}-principal-${code}`}
                  className="flex min-h-12 items-center gap-3 rounded-shape-xs px-2 py-1.5 text-body-medium text-on-surface hover:bg-surface-container-low"
                >
                  <input
                    id={`${fieldIdBase}-principal-${code}`}
                    type="radio"
                    name="principal_decision"
                    value={code}
                    aria-labelledby={`${fieldIdBase}-principal-${code}-text`}
                    checked={principalDecision === code}
                    onChange={() => setPrincipalDecision(code)}
                    className="h-5 w-5 accent-primary"
                  />
                  <span id={`${fieldIdBase}-principal-${code}-text`}>{label}</span>
                </label>
              ),
            )}
          </div>
        </div>
      )}

      {needsWarningBlockOverride && (
        <div
          role="alert"
          className="space-y-3 rounded-shape-sm border border-outline-variant bg-tertiary-container px-4 py-3 text-on-tertiary-container"
        >
          <p className="flex items-start gap-2 text-body-small">
            <Icon name="warning" size="base" />
            <span>
              {priorHistory === "blocked" ? (
                <>
                  {blockedNames.length > 0 ? `${blockedNames.join(", ")} ` : "Dosyadaki öğrenci "}
                  daha önce disiplin cezası/uyarısı almış. Kınama cezasını gerektiren ikinci
                  davranışta öğrenci doğrudan disiplin kuruluna sevk edilir (md. 157/7-e); yazılı
                  uyarı yolu kapalıdır.
                </>
              ) : (
                <>
                  Öğrencinin geçmişi okunamadı. Daha önce disiplin cezası/uyarısı almış öğrenciye
                  yazılı uyarı verilemez; öğrenci doğrudan disiplin kuruluna sevk edilir (md.
                  157/7-e).
                </>
              )}{" "}
              Yine de yazılı uyarı verecekseniz bu engeli ayrıca onaylayıp gerekçesini yazın — aşama
              atlama gerekçesi bu engeli kapsamaz.
            </span>
          </p>
          <label
            htmlFor={`${fieldIdBase}-warning-block`}
            className="flex min-h-12 items-center gap-3 text-body-medium"
          >
            <input
              id={`${fieldIdBase}-warning-block`}
              type="checkbox"
              checked={warningBlockOverride}
              onChange={(e) => setWarningBlockOverride(e.target.checked)}
              className="h-5 w-5 accent-primary"
            />
            md. 157/7-e engelini aşıyorum: önceki cezası/uyarısı olan öğrenciye yazılı uyarı
            veriyorum
          </label>
          {warningBlockOverride && (
            <TextField
              label="md. 157/7-e engelini aşma gerekçesi"
              required
              value={warningBlockReason}
              onChange={(e) => setWarningBlockReason(e.target.value)}
              helperText="Aşama atlama gerekçesinden ayrıdır; aşama kaydında 'md. 157/7-e engeli aşıldı' notuyla saklanır."
            />
          )}
        </div>
      )}

      {selectedStage === "COMMITTEE_DONE" && (
        <>
          <Select
            label="Kurul karar tipi"
            required
            value={committeeTypeId}
            onChange={(e) => setCommitteeTypeId(e.target.value)}
            options={decisionTypes.map((t) => ({ value: String(t.id), label: t.name }))}
          />
          {decisionTypes.length === 0 && (
            <p className="text-body-small text-error">
              Aktif karar tipi yok. Önce{" "}
              <Link to="/disiplin/karar-tipleri" className="underline">
                karar tipleri
              </Link>{" "}
              sayfasından eklemelisiniz.
            </p>
          )}
          <div>
            <label
              htmlFor={`${fieldIdBase}-committee`}
              className="mb-1 block text-label-large text-on-surface-variant"
            >
              Kurul karar metni <span className="text-error">*</span>
            </label>
            <textarea
              id={`${fieldIdBase}-committee`}
              required
              rows={4}
              value={committeeText}
              onChange={(e) => setCommitteeText(e.target.value)}
              className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
            />
          </div>
        </>
      )}

      <div>
        <label
          htmlFor={`${fieldIdBase}-notes`}
          className="mb-1 block text-label-large text-on-surface-variant"
        >
          Açıklama (opsiyonel)
        </label>
        <textarea
          id={`${fieldIdBase}-notes`}
          rows={2}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
        />
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-3 text-body-medium text-on-error-container">
          <Icon name="error" size="lg" />
          <span>{error}</span>
        </div>
      )}

      <div className="flex justify-end gap-2">
        <Button type="button" variant="text" onClick={onCancel}>
          Vazgeç
        </Button>
        <Button type="submit" icon="check" disabled={busy}>
          {busy ? "Kaydediliyor…" : "Aşamayı ekle"}
        </Button>
      </div>
    </form>
  );
}

// ---------------------------------------------------------------------------
// Ekler bölümü
// ---------------------------------------------------------------------------

function AttachmentsSection({
  caseObj,
  canDownload,
  canManage,
  uploading,
  setUploading,
  onChanged,
}: {
  caseObj: DisciplineCase;
  canDownload: boolean;
  canManage: boolean;
  uploading: boolean;
  setUploading: (b: boolean) => void;
  onChanged: () => void;
}) {
  const attachments = caseObj.attachments ?? [];
  const [showUpload, setShowUpload] = useState(false);
  return (
    <Card elevation={1} className="p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-title-medium text-on-surface">Ekler ({attachments.length})</p>
        {canManage && !showUpload && (
          <Button variant="tonal" icon="upload_file" onClick={() => setShowUpload(true)}>
            Ek yükle
          </Button>
        )}
      </div>

      {showUpload && (
        <div className="mt-3">
          <AttachmentUploadForm
            caseObj={caseObj}
            uploading={uploading}
            setUploading={setUploading}
            onDone={() => {
              setShowUpload(false);
              onChanged();
            }}
            onCancel={() => setShowUpload(false)}
          />
        </div>
      )}

      {attachments.length === 0 ? (
        <p className="mt-3 text-body-medium text-on-surface-variant">Yüklenmiş ek yok.</p>
      ) : (
        <ul className="mt-3 divide-y divide-outline-variant/50">
          {attachments.map((a) => (
            <AttachmentRow
              key={a.id}
              caseId={caseObj.id}
              attachment={a}
              canDownload={canDownload}
              canManage={canManage}
              onChanged={onChanged}
            />
          ))}
        </ul>
      )}
    </Card>
  );
}

function AttachmentRow({
  caseId,
  attachment: a,
  canDownload,
  canManage,
  onChanged,
}: {
  caseId: number;
  attachment: DisciplineAttachment;
  canDownload: boolean;
  canManage: boolean;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const snackbar = useSnackbar();
  const confirm = useConfirm();
  const onDownload = async () => {
    setBusy(true);
    setErr(null);
    try {
      const blob = await disiplinApi.downloadAttachment(caseId, a.id);
      saveBlob(blob, a.original_filename);
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "İndirme başarısız.");
    } finally {
      setBusy(false);
    }
  };
  const onDelete = async () => {
    if (
      !(await confirm({
        message: `'${a.original_filename}' silinsin mi? (Yumuşak silme — geri alınabilir)`,
        confirmLabel: "Sil",
      }))
    )
      return;
    setBusy(true);
    setErr(null);
    try {
      await disiplinApi.deleteAttachment(caseId, a.id);
      snackbar.success("Ek silindi.");
      onChanged();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Silme başarısız.");
      setBusy(false);
    }
  };
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div className="min-w-0">
        <p className="truncate text-body-medium text-on-surface">{a.original_filename}</p>
        <p className="text-label-small text-on-surface-variant">
          {ATTACHMENT_TYPE_TR[a.file_type]} · {formatSize(a.file_size_bytes)} ·{" "}
          {formatDateTime(a.uploaded_at)}
        </p>
        {err && <p className="text-label-small text-error">{err}</p>}
      </div>
      <div className="flex gap-1">
        {canDownload && (
          <Button variant="text" icon="download" onClick={onDownload} disabled={busy}>
            İndir
          </Button>
        )}
        {canManage && (
          <Button variant="text" icon="delete" onClick={onDelete} disabled={busy}>
            Sil
          </Button>
        )}
      </div>
    </li>
  );
}

function AttachmentUploadForm({
  caseObj,
  uploading,
  setUploading,
  onDone,
  onCancel,
}: {
  caseObj: DisciplineCase;
  uploading: boolean;
  setUploading: (b: boolean) => void;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [fileType, setFileType] = useState<AttachmentType>("OTHER");
  const [eventId, setEventId] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const snackbar = useSnackbar();
  const fieldIdBase = useId();

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      const res = await disiplinApi.uploadAttachment(
        caseObj.id,
        file,
        fileType,
        eventId ? Number(eventId) : undefined,
      );
      snackbar.success("Ek yüklendi.");
      // Sapma #5: OYS {attachment, warnings} zarfı yok — düz kayıt + is_duplicate
      // bayrağı döner; mükerrer içerik snackbar ile bildirilir.
      if (res.is_duplicate) {
        snackbar.show("Bilgi: aynı içerikli bir dosya bu dosyaya daha önce yüklenmişti.");
      }
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Yükleme başarısız.");
    } finally {
      setUploading(false);
    }
  };

  return (
    <form onSubmit={onSubmit} className="space-y-3 rounded-shape-md bg-surface-container-low p-4">
      <div>
        <label
          htmlFor={fieldIdBase}
          className="mb-1 block text-label-large text-on-surface-variant"
        >
          Dosya <span className="text-error">*</span>
        </label>
        <input
          id={fieldIdBase}
          type="file"
          required
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          className="block w-full text-body-medium text-on-surface file:mr-3 file:rounded-shape-xl file:border-0 file:bg-secondary-container file:px-4 file:py-2 file:text-label-large file:text-on-secondary-container hover:file:opacity-90"
        />
      </div>
      <Select
        label="Ek türü"
        required
        value={fileType}
        onChange={(e) => setFileType(e.target.value as AttachmentType)}
        options={Object.entries(ATTACHMENT_TYPE_TR).map(([value, label]) => ({ value, label }))}
      />
      {(caseObj.events ?? []).length > 0 && (
        <Select
          label="İlgili aşama (opsiyonel)"
          placeholder="Hiçbiri"
          value={eventId}
          onChange={(e) => setEventId(e.target.value)}
          options={(caseObj.events ?? []).map((e) => ({
            value: String(e.id),
            label: `${STAGE_TR[e.stage]} — ${formatDate(e.event_date)}`,
          }))}
        />
      )}
      {error && (
        <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="text" onClick={onCancel}>
          Vazgeç
        </Button>
        <Button type="submit" icon="upload" disabled={!file || uploading}>
          {uploading ? "Yükleniyor…" : "Yükle"}
        </Button>
      </div>
    </form>
  );
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

// ---------------------------------------------------------------------------
// Kurul toplantıları (Tur 70) — katılanlar kurul üyelerinden seçilir
// ---------------------------------------------------------------------------

function MeetingsSection({
  caseObj,
  canManage,
  refreshToken = 0,
  onChanged,
}: {
  caseObj: DisciplineCase;
  canManage: boolean;
  /** S8: karar bölümündeki değişiklik sayacı — değişince liste yeniden çekilir (bağlı
   *  kararlar). `key` ile yeniden bağlama açık toplantı diyaloğunu kapatırdı. */
  refreshToken?: number;
  /** Toplantı kaydı karar girişini ve EK-1 imza heyetini belirler — karar bölümü verisi de
   *  tazelenir. */
  onChanged: () => void;
}) {
  const [meetings, setMeetings] = useState<DisciplineMeeting[] | null>(null);
  const [hidden, setHidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [recording, setRecording] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const snackbar = useSnackbar();
  const confirm = useConfirm();
  // Backend `record_meeting` kapalı ve kurula sevk edilmemiş dosyada reddeder; ölçüt
  // DecisionsSection'daki karar girişiyle aynıdır (md. 163/2). Silme yalnız kapalı
  // dosyada kilitlidir (`delete_meeting` — kapanış dayanağı).
  const caseOpen = caseObj.closed_at === null;
  const meetingEntryOpen =
    caseOpen &&
    (caseObj.current_stage === "DECIDED" || caseObj.current_stage === "COMMITTEE_DONE") &&
    isDisciplineCommitteeReferred(caseObj.events);

  const load = useCallback(() => {
    disiplinApi
      .listMeetings(caseObj.id)
      .then((list) => {
        setMeetings(list);
        setError(null);
      })
      .catch((e: unknown) => {
        // OYS'de tam erişimi olmayan kullanıcı için 403 → bölüm gizlenirdi;
        // authsuz masaüstünde tetiklenmez ama yapısal sadakat için korunur.
        if (e instanceof ApiError && e.status === 403) {
          setHidden(true);
          return;
        }
        setError(e instanceof ApiError ? e.message : "Toplantılar yüklenemedi.");
      });
  }, [caseObj.id]);
  useEffect(load, [load, refreshToken]);

  if (hidden) return null;

  const removeMeeting = async (m: DisciplineMeeting) => {
    if (
      !(await confirm({
        title: "Toplantı kaydını sil",
        message: `${formatDate(m.meeting_date)} tarihli kurul toplantısı kaydı silinsin mi? Karar bu toplantıya bağlı girilir ve EK-1 imza heyeti bu kayıttan alınır; yanlış girildiyse silip doğrusunu kaydedin.${
          m.council_meeting_no
            ? ` Dosya ${m.council_meeting_no} numaralı kurul toplantısının gündeminden çıkar; toplantıda başka gündem yoksa karar defterindeki kaydı da silinir.`
            : ""
        }`,
        confirmLabel: "Sil",
      }))
    )
      return;
    setDeletingId(m.id);
    setError(null);
    try {
      await disiplinApi.deleteMeeting(caseObj.id, m.id);
      snackbar.success("Toplantı kaydı silindi.");
      load();
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Toplantı kaydı silinemedi.");
    } finally {
      setDeletingId(null);
    }
  };

  // Aşama 2: tutanak dosya başınadır ve oturumdan basılır.
  const downloadMinutes = async (m: DisciplineMeeting) => {
    if (!m.council_meeting) return;
    try {
      saveBlob(
        await kurulApi.caseMinutes(m.council_meeting, m.id),
        `kurul-toplanti-tutanagi-${m.council_meeting_no}-${caseObj.case_no}.pdf`,
      );
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Tutanak üretilemedi.");
    }
  };

  return (
    <Card elevation={1} className="p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-title-medium text-on-surface">
          Kurul toplantıları ({meetings?.length ?? 0})
        </p>
        {canManage && meetingEntryOpen && (
          <Button variant="tonal" icon="event" onClick={() => setRecording(true)}>
            Toplantı kaydet
          </Button>
        )}
      </div>
      {/* S7/K4 (14.11.2026): başkan dosyada şikâyetçi / zarar gören ve vekâlet kaydı yok —
          kalıcı uyarı; eski kayıt kendiliğinden değiştirilmez. Toplantı vekâletle kaydedilince
          dosya yeniden yüklenir (`onChanged`) ve uyarı kalkar. */}
      {caseObj.chair_warnings && caseObj.chair_warnings.length > 0 && (
        <div className="mt-3">
          <VekaletUyarisi warnings={caseObj.chair_warnings} />
        </div>
      )}
      {canManage && !meetingEntryOpen && (
        <p className="mt-1 flex items-start gap-1 text-body-small text-on-surface-variant">
          <Icon name="info" size="sm" />
          {caseOpen
            ? "Kurul toplantısı yalnız disiplin kuruluna sevk edilen dosyada kaydedilir."
            : "Dosya kapalı; kurul toplantısı kaydedilemez ve silinemez."}
        </p>
      )}

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}

      {meetings === null ? (
        <SkeletonList rows={3} />
      ) : meetings.length === 0 ? (
        <p className="mt-3 text-body-medium text-on-surface-variant">
          Henüz kurul toplantısı kaydedilmedi. Karar yalnız kayıtlı toplantıya bağlı girilir (md.
          191/1): önce toplantıyı ve katılan üyeleri buradan kaydedin (karar tarihi toplantı
          tarihidir; tutanak verisi buradan üretilir).
        </p>
      ) : (
        <ul className="mt-3 space-y-3">
          {meetings.map((m) => (
            <li
              key={m.id}
              className="rounded-shape-md border border-outline-variant bg-surface-container-low p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-body-large text-on-surface">
                  <Icon name="event" size="base" className="mr-1 align-middle text-primary" />
                  {formatDate(m.meeting_date)}
                  {m.council_meeting && (
                    <Link
                      to={`/odul-disiplin-kurulu?sekme=toplantilar&toplanti=${m.council_meeting}`}
                      className="ml-2 text-body-medium text-primary underline-offset-2 hover:underline"
                    >
                      Kurul toplantısı {m.council_meeting_no}
                    </Link>
                  )}
                </p>
                {m.council_meeting && m.has_minutes && (
                  <Button
                    variant="text"
                    icon="picture_as_pdf"
                    onClick={() => void downloadMinutes(m)}
                  >
                    Tutanak
                  </Button>
                )}
                {/* S8: karar bağlı toplantı silinemez (backend de reddeder) — yapılamayan
                    adım sunulmaz; gerekçe aşağıda yazılır. */}
                {canManage &&
                  caseOpen &&
                  (m.decisions?.length ?? 0) === 0 &&
                  !(m.council_meeting && m.has_minutes) && (
                    <Button
                      variant="text"
                      icon="delete"
                      onClick={() => void removeMeeting(m)}
                      disabled={deletingId !== null}
                    >
                      Sil
                    </Button>
                  )}
              </div>
              <div className="mt-2">
                <p className="text-label-small text-on-surface-variant">
                  Katılanlar ({m.attendee_names.length})
                </p>
                {/* Sapma #8: attendees yalnız üye id listesi — gösterim ad
                    snapshot'ları (attendee_names) üzerinden yapılır. */}
                {m.attendee_names.length === 0 ? (
                  <p className="text-body-small text-on-surface-variant">—</p>
                ) : (
                  <ul className="mt-1 flex flex-wrap gap-2">
                    {m.attendee_names.map((name, i) => (
                      <li
                        key={m.attendees[i] ?? `${m.id}-${i}`}
                        className="inline-flex items-center gap-1 rounded-shape-xl bg-surface-container px-2.5 py-0.5 text-label-small text-on-surface-variant"
                      >
                        <span className="font-medium text-on-surface">{name}</span>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              {/* VEKÂLET KAYDI (S7, 14.11.2026): yalnız başkanın katılmadığı toplantıda. */}
              {m.chair_absent && (
                <p className="mt-2 flex items-start gap-1 text-body-small text-on-surface-variant">
                  <Icon name="info" size="sm" />
                  <span>
                    {/* K5 (15.11.2026): o günkü başkanın adı kayıttan; eski kayıtta boştur. */}
                    Başkan{m.absent_chair_name ? ` (${m.absent_chair_name})` : ""} katılmadı;{" "}
                    {m.acting_chair_name || "öğretmen üye"} başkanlık etti (md. 188).
                  </span>
                </p>
              )}
              {m.chair_warnings && m.chair_warnings.length > 0 && (
                <div className="mt-2">
                  <VekaletUyarisi warnings={m.chair_warnings} />
                </div>
              )}
              {/* K7 (kullanıcı kararı, 15.11.2026): ileri tarihli toplantı kaydedilebilir ama
                  yapılmamış toplantıya karar bağlanamaz (backend de reddeder). Bayrak sunucunun
                  yerel tarihinden gelir (§7.1). Dosya toplantısı düzenlenemediği için çare
                  kayda göre söylenir (§7.6). */}
              {m.is_future && (
                <p className="mt-2 flex items-start gap-1 text-body-small text-on-surface-variant">
                  <Icon name="schedule" size="sm" />
                  <span>
                    Toplantı tarihi henüz gelmedi; bu toplantıya karar bağlanamaz
                    {!(canManage && caseOpen)
                      ? "."
                      : m.council_meeting_no
                        ? `. Toplantı yapıldıysa tarihi kurul toplantısı ekranında (${m.council_meeting_no}) düzeltin; yapılmadıysa kararı toplantı günü ya da sonrasında girin.`
                        : m.decisions && m.decisions.length > 0
                          ? ". Toplantı yapıldıysa doğru tarihle yeni bir toplantı kaydedin."
                          : ". Toplantı yapıldıysa kaydı silip doğru tarihle yeniden kaydedin; yapılmadıysa kararı toplantı günü ya da sonrasında girin."}
                  </span>
                </p>
              )}
              {/* S8: yeter sayısı olmayan (eski) toplantıya karar bağlanamaz (md. 191/1). */}
              {m.quorum && !m.quorum.ok && (
                <p className="mt-2 flex items-start gap-1 text-body-small text-error">
                  <Icon name="warning" size="sm" />
                  <span>
                    Yeter sayı yok: kurul {m.quorum.full} kişi, en az {m.quorum.required} kişi
                    katılmalı; kayıtta {m.quorum.present} kişi (md. 191/1). Bu toplantıya karar
                    bağlanamaz
                    {!(canManage && caseOpen)
                      ? "."
                      : m.council_meeting_no
                        ? `; katılımı kurul toplantısı ekranında (${m.council_meeting_no}) düzeltin.`
                        : m.decisions && m.decisions.length > 0
                          ? "; katılanları doğru girerek yeni bir toplantı kaydedin."
                          : "; kaydı silip katılanları doğru girerek yeniden kaydedin."}
                  </span>
                </p>
              )}
              {m.decisions && m.decisions.length > 0 && (
                <p className="mt-2 flex items-start gap-1 text-body-small text-on-surface-variant">
                  <Icon name="gavel" size="sm" />
                  <span>
                    Bu toplantıda verilen kararlar:{" "}
                    {m.decisions
                      .map((d) =>
                        d.decision_no ? `${d.student_name} (${d.decision_no})` : d.student_name,
                      )
                      .join(", ")}
                    . Bu toplantıda verilmiş karar var; kayıt silinemez
                    {caseOpen ? " (önce kararı silin ya da başka bir toplantıya bağlayın)." : "."}
                  </span>
                </p>
              )}
              {m.notes && (
                <p className="mt-2 whitespace-pre-wrap text-body-medium text-on-surface-variant">
                  {m.notes}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}

      {recording && (
        <RecordMeetingDialog
          onClose={() => setRecording(false)}
          onDone={() => {
            setRecording(false);
            load();
            onChanged();
          }}
          caseObj={caseObj}
        />
      )}
    </Card>
  );
}

function RecordMeetingDialog({
  caseObj,
  onClose,
  onDone,
}: {
  caseObj: DisciplineCase;
  onClose: () => void;
  onDone: () => void;
}) {
  const today = todayIso();
  const [committee, setCommittee] = useState<DisciplineCommittee | null>(null);
  const [loadingCommittee, setLoadingCommittee] = useState(true);
  const [meetingDate, setMeetingDate] = useState(today);
  const [selectedIds, setSelectedIds] = useState<number[]>([]);
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // VEKÂLET KAYDI (kullanıcı kararı, 14.11.2026 — S7): başkan bu formda katılımcı satırı
  // değildir, katıldığı varsayılır. Katılmadıysa kutu işaretlenir ve kurula başkanlık eden
  // asıl öğretmen üye seçilir (md. 188). Başkan dosyada şikâyetçi / zarar gören ise kurula
  // katılamaz (md. 191/2): kutu zorunludur. Bilgi alınamazsa form kutusuz çalışır; backend
  // kuralı yine uygular.
  const [chairOptions, setChairOptions] = useState<ActingChairOptions | null>(null);
  const [chairAbsentChosen, setChairAbsentChosen] = useState(false);
  const [actingChairId, setActingChairId] = useState<number | null>(null);
  // Aşama 2 (kullanıcı kararı, 23.12.2026 — "tek kayıt, iki kapı"): o gün kurul zaten
  // toplanmışsa ikinci kayıt açılmaz, dosya o toplantının gündemine alınır; katılanlar
  // toplantı kaydından gelir. Liste alınamazsa form eskisi gibi çalışır, kural backend'dedir.
  const [sessions, setSessions] = useState<CouncilMeeting[]>([]);
  const [chosenSessionId, setChosenSessionId] = useState<number | null>(null);
  const [attendance, setAttendance] = useState<CaseAttendanceValue>(EMPTY_CASE_ATTENDANCE);
  const daySessions = sessions.filter(
    (s) => s.minutes_type === "GENERAL" && s.meeting_date === meetingDate,
  );
  const session = daySessions.find((s) => s.id === chosenSessionId) ?? daySessions[0] ?? null;
  const alreadyOnAgenda = session?.case_items?.some((item) => item.case === caseObj.id) ?? false;
  const snackbar = useSnackbar();
  const fieldIdBase = useId();

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const rows = await kurulApi.listMeetings("DISCIPLINE");
        if (!cancelled) setSessions(rows);
      } catch {
        // Bilgilendirme amaçlı; aynı günün ikinci kaydını backend reddeder.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    disiplinApi
      .getCommittee()
      .then((r) => setCommittee(r.committee))
      .catch(() => setCommittee(null))
      .finally(() => setLoadingCommittee(false));
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const options = await disiplinApi.getActingChairOptions(caseObj.id);
        if (!cancelled) setChairOptions(options);
      } catch {
        // Bilgilendirme amaçlı; alınamazsa kayıt denetimi backend'de kalır.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [caseObj.id]);

  const chairForced = chairOptions?.chair_conflicted ?? false;
  const chairAbsent = chairForced || chairAbsentChosen;
  const eligible = chairOptions?.eligible ?? [];

  const toggle = (id: number) =>
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  // Başkanlık eden üye toplantıya katılmıştır: seçilince katılanlar arasına alınır.
  const chooseActingChair = (id: number | null) => {
    setActingChairId(id);
    if (id !== null) setSelectedIds((prev) => (prev.includes(id) ? prev : [...prev, id]));
  };

  const submit = async () => {
    if (session !== null) {
      setBusy(true);
      setError(null);
      try {
        await disiplinApi.recordMeeting(caseObj.id, {
          council_meeting: session.id,
          substitute_member_ids: attendance.substituteIds,
          acting_chair_member_id: attendance.actingChairId,
          notes: notes.trim(),
        });
        snackbar.success(`Dosya ${session.meeting_no_display} toplantısının gündemine alındı.`);
        onDone();
      } catch (err) {
        setError(err instanceof ApiError ? err.message : "Dosya gündeme alınamadı.");
        setBusy(false);
      }
      return;
    }
    if (chairAbsent && actingChairId === null) {
      setError("Başkan toplantıya katılmadıysa kurula başkanlık eden öğretmen üyeyi seçin.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      // Sapma: MeetingCreateBody'de event bağı yok (OYS'deki "ilgili kurul kararı"
      // seçimi kalktı — uç yalnız tarih + katılanlar + not kabul eder).
      await disiplinApi.recordMeeting(caseObj.id, {
        meeting_date: meetingDate,
        attendee_member_ids: selectedIds,
        notes: notes.trim(),
        ...(chairAbsent ? { chair_absent: true, acting_chair_member_id: actingChairId } : {}),
      });
      snackbar.success("Toplantı kaydedildi.");
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Toplantı kaydedilemedi.");
      setBusy(false);
    }
  };

  const members = committee?.members ?? [];

  return (
    <Dialog
      open
      onClose={onClose}
      title="Kurul toplantısı kaydet"
      wide
      actions={
        <>
          <Button type="button" variant="text" onClick={onClose}>
            Vazgeç
          </Button>
          <Button
            icon="check"
            onClick={submit}
            disabled={busy || loadingCommittee || committee === null || alreadyOnAgenda}
          >
            {busy ? "Kaydediliyor…" : session ? "Gündeme al" : "Kaydet"}
          </Button>
        </>
      }
    >
      {loadingCommittee ? (
        <p className="text-body-medium text-on-surface-variant">Kurul yükleniyor…</p>
      ) : committee === null ? (
        <p className="text-body-medium text-on-surface-variant">
          Aktif Ödül ve Disiplin Kurulu tanımlı değil. Toplantı katılımcıları kurul üyelerinden
          seçilir; önce{" "}
          <Link to="/odul-disiplin-kurulu?sekme=uyeler" className="text-primary underline">
            Ödül ve Disiplin Kurulu
          </Link>{" "}
          tanımlanmalıdır.
        </p>
      ) : (
        <div className="space-y-4 text-on-surface">
          <TextField
            label="Toplantı tarihi"
            type="date"
            required
            value={meetingDate}
            onChange={(e) => {
              setMeetingDate(e.target.value);
              setAttendance(EMPTY_CASE_ATTENDANCE);
            }}
          />

          {session !== null && (
            <div className="space-y-3 rounded-shape-sm bg-surface-container-low p-3">
              <p className="flex items-start gap-1 text-body-medium text-on-surface">
                <Icon name="info" size="sm" />
                <span>
                  {alreadyOnAgenda
                    ? `Dosya o günkü kurul toplantısının (${session.meeting_no_display}) gündeminde zaten var; katılımı kurul toplantısı ekranında düzeltin.`
                    : `Bu tarihte kayıtlı kurul toplantısı var (${session.meeting_no_display}); dosya onun gündemine alınır. Katılanlar toplantı kaydından gelir.`}
                </span>
              </p>
              {daySessions.length > 1 && (
                <Select
                  label="Kurul toplantısı"
                  value={String(session.id)}
                  onChange={(e) => {
                    setChosenSessionId(Number(e.target.value));
                    setAttendance(EMPTY_CASE_ATTENDANCE);
                  }}
                  options={daySessions.map((s) => ({
                    value: String(s.id),
                    label: `Toplantı ${s.meeting_no_display}`,
                  }))}
                />
              )}
              {!alreadyOnAgenda && (
                <DosyaKatilimi
                  meetingId={session.id}
                  caseId={caseObj.id}
                  value={attendance}
                  onChange={setAttendance}
                />
              )}
            </div>
          )}

          {session === null && chairOptions !== null && (
            <div className="space-y-2 rounded-shape-sm bg-surface-container-low p-3">
              <label className="flex min-h-12 items-center gap-3 text-body-medium text-on-surface">
                <input
                  type="checkbox"
                  checked={chairAbsent}
                  disabled={chairForced}
                  aria-describedby={chairForced ? `${fieldIdBase}-chair-reason` : undefined}
                  onChange={(e) => {
                    setChairAbsentChosen(e.target.checked);
                    if (!e.target.checked) setActingChairId(null);
                  }}
                  className="h-5 w-5 accent-primary"
                />
                <span>Başkan toplantıya katılmadı ({chairOptions.chair_name})</span>
              </label>
              {/* K2 (kullanıcı kararı, 15.11.2026): vekâlet kaydının evraka etkisi. */}
              <p className="flex items-start gap-1 text-body-small text-on-surface-variant">
                <Icon name="info" size="sm" />
                <span>
                  Toplantı bu kutu işaretli kaydedilirse, bu kayıttan sonra dosyanın çağrı ve ifade
                  evrakı ile dizi pusulası başkan yerine kurula başkanlık eden üyeyle basılır. Ek
                  süre evrakı uzatma günündeki toplantıya, EK-1 kararın bağlı olduğu toplantıya göre
                  basılır. Başkan dosyada şikâyetçi ya da zarar gören değilse, bu toplantıdan
                  sonraki tarihli çağrı ve ifade evrakı yeniden başkanla basılır.
                </span>
              </p>
              {chairForced && (
                <p
                  id={`${fieldIdBase}-chair-reason`}
                  className="flex items-start gap-1 text-body-small text-on-surface-variant"
                >
                  <Icon name="info" size="sm" />
                  <span>
                    Kurul başkanı bu dosyada şikâyetçi/zarar gören kişi olduğundan kurula katılamaz
                    (md. 191/2); toplantıya öğretmen üyelerden biri başkanlık eder (md. 188).
                  </span>
                </p>
              )}
              {chairAbsent &&
                (eligible.length === 0 ? (
                  <p className="flex items-start gap-1 text-body-small text-error">
                    <Icon name="error" size="sm" />
                    <span>
                      Kurulda bu toplantıya başkanlık edebilecek asıl öğretmen üye yok (md. 188,
                      191/2). Asıl öğretmen üyeliği boşalmışsa bu üyelik sıraya göre yedek üyeyle
                      doldurulur (md. 186); asıl ve yedek üyelikler boşaldığı için kurul
                      kurulamıyorsa açık üyelikler için yeniden seçim yapılır (md. 187). Kurul kaydı{" "}
                      <Link
                        to="/odul-disiplin-kurulu?sekme=uyeler"
                        className="text-primary underline"
                      >
                        Ödül ve Disiplin Kurulu
                      </Link>{" "}
                      sayfasında bu duruma getirilmeden toplantı kaydedilemez.
                    </span>
                  </p>
                ) : (
                  <Select
                    label="Başkanlık eden öğretmen üye (md. 188)"
                    value={actingChairId === null ? "" : String(actingChairId)}
                    onChange={(e) =>
                      chooseActingChair(e.target.value ? Number(e.target.value) : null)
                    }
                    options={[
                      { value: "", label: "Seçin…" },
                      ...eligible.map((c) => ({
                        value: String(c.member_id),
                        label: c.member_name,
                      })),
                    ]}
                    helperText="Müdürün görevlendirdiği asıl öğretmen üye. Başkan yeter sayıya girmez; başkanın yerine çağrılan yedek üyeyi katılanlar arasında işaretleyin."
                  />
                ))}
            </div>
          )}

          {session === null && (
            <div>
              <p className="mb-1 text-label-large text-on-surface-variant">
                Katılan üyeler ({selectedIds.length} seçili)
              </p>
              {members.length === 0 ? (
                <p className="text-body-small text-on-surface-variant">
                  Kurulun üyesi yok. Önce kurula üye ekleyin.
                </p>
              ) : (
                <ul className="space-y-1">
                  {members.map((m) => (
                    <li key={m.id}>
                      <label className="flex min-h-12 items-center gap-3 rounded-shape-xs px-2 py-1.5 text-body-medium text-on-surface hover:bg-surface-container-low">
                        <input
                          type="checkbox"
                          checked={selectedIds.includes(m.id)}
                          // Başkanlık eden üye katılanlar arasında kalır (backend de ister).
                          disabled={chairAbsent && actingChairId === m.id}
                          onChange={() => toggle(m.id)}
                          className="h-5 w-5 accent-primary"
                        />
                        <span>
                          {m.member_name}{" "}
                          <span className="text-label-small text-on-surface-variant">
                            · {COMMITTEE_MEMBER_TYPE_TR[m.member_type]}
                            {m.is_substitute ? " (yedek)" : ""}
                            {m.title ? ` · ${m.title}` : ""}
                          </span>
                        </span>
                      </label>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}

          <div>
            <label
              htmlFor={fieldIdBase}
              className="mb-1 block text-label-large text-on-surface-variant"
            >
              Notlar (opsiyonel)
            </label>
            <textarea
              id={fieldIdBase}
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
            />
          </div>

          {error && (
            <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
              <Icon name="error" size="sm" />
              <span>{error}</span>
            </div>
          )}
        </div>
      )}
    </Dialog>
  );
}

// ---------------------------------------------------------------------------
// Rollü katılımcılar (Tur 74 Faz A) — suçlanan / mağdur / tanık (md. 193)
// ---------------------------------------------------------------------------

// Dosyadaki öğrenci adlarını id → ad eşlemesi yapar (uyarı/triaj/katılımcı gösterimi).
function studentNameMap(caseObj: DisciplineCase): Record<number, string> {
  const map: Record<number, string> = {};
  for (const s of caseObj.students) map[s.id] = s.full_name;
  return map;
}

const PARTICIPANT_ROLE_CHIP: Record<ParticipantRole, string> = {
  ACCUSED: "bg-error-container text-on-error-container",
  VICTIM: "bg-tertiary-container text-on-tertiary-container",
  WITNESS: "bg-secondary-container text-on-secondary-container",
};

const PARTICIPANT_ROLE_ORDER: ParticipantRole[] = ["ACCUSED", "VICTIM", "WITNESS"];

function ParticipantsSection({
  caseObj,
  canManage,
  onCaseChanged,
}: {
  caseObj: DisciplineCase;
  canManage: boolean;
  /** Dosya detayını tazeler — katılımcı değişimi öğrenci listesini de değiştirir. */
  onCaseChanged: () => void;
}) {
  const [participants, setParticipants] = useState<DisciplineParticipant[] | null>(null);
  const [hidden, setHidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  // Backend add/remove_participant kapalı dosyada reddeder ("taraflar değiştirilemez").
  const caseOpen = caseObj.closed_at === null;

  const load = useCallback(() => {
    disiplinApi
      .listParticipants(caseObj.id)
      .then((list) => {
        setParticipants(list);
        setError(null);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 403) {
          setHidden(true);
          return;
        }
        setError(e instanceof ApiError ? e.message : "Katılımcılar yüklenemedi.");
      });
  }, [caseObj.id]);
  useEffect(load, [load]);

  // Backend "hakkında işlem yapılan" (ACCUSED) öğrenci katılımcısını dosyanın
  // öğrenci listesiyle (case_students) senkronlar; o liste uyarı/karar/tedbir/
  // evrak seçicilerini besler — yalnız katılımcıları tazelemek bayat bırakırdı.
  const refresh = () => {
    load();
    onCaseChanged();
  };

  if (hidden) return null;

  const grouped = PARTICIPANT_ROLE_ORDER.map((role) => ({
    role,
    items: (participants ?? []).filter((p) => p.role === role),
  })).filter((g) => g.items.length > 0);

  return (
    <Card elevation={1} className="p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-title-medium text-on-surface">
          Katılımcılar ({participants?.length ?? 0})
        </p>
        {canManage && caseOpen && !adding && (
          <Button variant="tonal" icon="group_add" onClick={() => setAdding(true)}>
            Katılımcı ekle
          </Button>
        )}
      </div>
      <p className="mt-1 text-body-small text-on-surface-variant">
        Hakkında işlem yapılan öğrenci, mağdur ve tanıklar (md. 193 ifade/savunma formları buradan
        üretilir). Hakkında işlem yapılan öğrenci eklemesi dosyanın öğrenci listesiyle senkronlanır.
      </p>
      {canManage && !caseOpen && (
        <p className="mt-1 flex items-start gap-1 text-body-small text-on-surface-variant">
          <Icon name="info" size="sm" />
          Dosya kapalı; taraflar değiştirilemez.
        </p>
      )}

      {adding && caseOpen && (
        <div className="mt-4">
          <AddParticipantForm
            caseObj={caseObj}
            onCancel={() => setAdding(false)}
            onAdded={() => {
              setAdding(false);
              refresh();
            }}
          />
        </div>
      )}

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}

      {participants === null ? (
        <SkeletonList rows={3} />
      ) : participants.length === 0 ? (
        <p className="mt-3 text-body-medium text-on-surface-variant">Henüz katılımcı eklenmedi.</p>
      ) : (
        <div className="mt-4 space-y-5">
          {grouped.map((g) => (
            <div key={g.role}>
              <p className="text-label-large text-on-surface-variant">
                {PARTICIPANT_ROLE_TR[g.role]} ({g.items.length})
              </p>
              <ul className="mt-2 divide-y divide-outline-variant/50">
                {g.items.map((p) => (
                  <ParticipantRow
                    key={p.id}
                    caseId={caseObj.id}
                    participant={p}
                    canManage={canManage && caseOpen}
                    onChanged={refresh}
                  />
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function ParticipantRow({
  caseId,
  participant: p,
  canManage,
  onChanged,
}: {
  caseId: number;
  participant: DisciplineParticipant;
  canManage: boolean;
  onChanged: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const snackbar = useSnackbar();
  const confirm = useConfirm();

  const name = p.name_snapshot || p.external_name || "—";
  const remove = async () => {
    if (
      !(await confirm({
        message: `'${name}' katılımcı listesinden çıkarılsın mı?`,
        confirmLabel: "Çıkar",
      }))
    )
      return;
    setBusy(true);
    setErr(null);
    try {
      await disiplinApi.removeParticipant(caseId, p.id);
      snackbar.success("Katılımcı çıkarıldı.");
      onChanged();
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : "Çıkarılamadı.");
      setBusy(false);
    }
  };

  return (
    <li className="flex flex-wrap items-center justify-between gap-3 py-3">
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-2 text-body-medium text-on-surface">
          <span
            className={`inline-flex items-center rounded-shape-xl px-2 py-0.5 text-label-small ${PARTICIPANT_ROLE_CHIP[p.role]}`}
          >
            {PARTICIPANT_ROLE_TR[p.role]}
          </span>
          <span className="font-medium">{name}</span>
          <span className="text-label-small text-on-surface-variant">
            · {PARTICIPANT_PERSON_TYPE_TR[p.person_type]}
            {p.external_title ? ` · ${p.external_title}` : ""}
          </span>
        </p>
        {p.notes && <p className="text-label-small text-on-surface-variant">{p.notes}</p>}
        {err && <p className="text-label-small text-error">{err}</p>}
      </div>
      {canManage && (
        <Button variant="text" icon="person_remove" onClick={remove} disabled={busy}>
          Çıkar
        </Button>
      )}
    </li>
  );
}

interface PersonOption {
  id: number;
  label: string;
  sublabel?: string;
}

function AddParticipantForm({
  caseObj,
  onCancel,
  onAdded,
}: {
  caseObj: DisciplineCase;
  onCancel: () => void;
  onAdded: () => void;
}) {
  const [role, setRole] = useState<ParticipantRole>("VICTIM");
  const [personType, setPersonType] = useState<ParticipantPersonType>("STUDENT");
  const [person, setPerson] = useState<PersonOption | null>(null);
  const [externalName, setExternalName] = useState("");
  const [externalTitle, setExternalTitle] = useState("");
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const snackbar = useSnackbar();
  const fieldIdBase = useId();

  // Tipe göre kişi arama (öğrenci → öğrenci lookup, personel → personel lookup).
  // Sapma #4: studentLookupApi düz dizi döner ({count,results} zarfı yok);
  // personel araması personnelLookupApi (OYS userLookupApi'nin karşılığı).
  const searchPerson = (q: string): Promise<PersonOption[]> => {
    if (personType === "STUDENT") {
      return studentLookupApi.search(q).then((rows) =>
        rows.map((s) => ({
          id: s.id,
          label: s.full_name,
          sublabel: `${s.class_label} · #${s.student_number}`,
        })),
      );
    }
    return personnelLookupApi.search(q).then((rows) =>
      rows.map((u) => ({
        id: u.id,
        label: u.full_name,
        sublabel: [u.title, u.branch].filter(Boolean).join(" · "),
      })),
    );
  };

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const body: ParticipantCreateBody = {
        role,
        person_type: personType,
        notes: notes.trim(),
      };
      if (personType === "EXTERNAL") {
        if (!externalName.trim()) throw new Error("Dış kişi için ad zorunludur.");
        body.external_name = externalName.trim();
        body.external_title = externalTitle.trim();
      } else {
        if (!person) throw new Error("Bir kişi seçilmelidir.");
        body.person_id = person.id;
      }
      await disiplinApi.addParticipant(caseObj.id, body);
      snackbar.success("Katılımcı eklendi.");
      onAdded();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Katılımcı eklenemedi.",
      );
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 rounded-shape-md bg-surface-container-low p-4">
      <p className="text-title-medium text-on-surface">Yeni katılımcı</p>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Select
          label="Rol"
          value={role}
          onChange={(e) => setRole(e.target.value as ParticipantRole)}
          options={PARTICIPANT_ROLE_ORDER.map((value) => ({
            value,
            label: PARTICIPANT_ROLE_TR[value],
          }))}
        />
        <Select
          label="Kişi tipi"
          value={personType}
          onChange={(e) => {
            setPersonType(e.target.value as ParticipantPersonType);
            setPerson(null); // tip değişince kişi sıfırla (lookup farklı)
          }}
          options={(
            Object.entries(PARTICIPANT_PERSON_TYPE_TR) as [ParticipantPersonType, string][]
          ).map(([value, label]) => ({ value, label }))}
        />
      </div>

      {personType === "EXTERNAL" ? (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <TextField
            label="Ad soyad"
            required
            value={externalName}
            onChange={(e) => setExternalName(e.target.value)}
            placeholder="Dış kişinin adı"
          />
          <TextField
            label="Ünvan / sıfat (opsiyonel)"
            value={externalTitle}
            onChange={(e) => setExternalTitle(e.target.value)}
            placeholder="Örn. komşu, kolluk görevlisi"
          />
        </div>
      ) : (
        <Autocomplete<PersonOption>
          key={personType}
          label={`${PARTICIPANT_PERSON_TYPE_TR[personType]} seç`}
          required
          selected={person}
          onSelect={setPerson}
          onClear={() => setPerson(null)}
          search={searchPerson}
          getKey={(p) => p.id}
          getLabel={(p) => p.label}
          getSublabel={(p) => p.sublabel ?? ""}
          placeholder={`${PARTICIPANT_PERSON_TYPE_TR[personType]} adı…`}
          helperText="Listeden seçim yapın (yanlış yazımdan ilişkisiz kayıt önlenir)."
        />
      )}

      <div>
        <label
          htmlFor={fieldIdBase}
          className="mb-1 block text-label-large text-on-surface-variant"
        >
          Not (opsiyonel)
        </label>
        <textarea
          id={fieldIdBase}
          rows={2}
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
          className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
        />
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}

      <div className="flex justify-end gap-2">
        <Button type="button" variant="text" onClick={onCancel}>
          Vazgeç
        </Button>
        <Button
          icon="check"
          onClick={submit}
          disabled={busy || (personType !== "EXTERNAL" && !person)}
        >
          {busy ? "Ekleniyor…" : "Katılımcıyı ekle"}
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Müdür uyarıları (Tur 74 Faz A) — md. 157/7. CEZA DEĞİLDİR; davranış puanı düşmez.
// ---------------------------------------------------------------------------

function WarningsSection({
  caseObj,
  canManage,
  branch,
  onChanged,
}: {
  caseObj: DisciplineCase;
  canManage: boolean;
  branch: CaseBranch;
  /** Uyarı kaydı yönlendirme önerisini besler — ekleme/silme sonrası triaj tazelenir (§7.5). */
  onChanged: () => void;
}) {
  // Kurula sevk edilen dosyada (Dal B) müdür uyarısı uygulanmaz: müdür ya uyarır
  // ya sevk eder, ikisi bir arada olmaz (Tur 109).
  const committeeReferred = branch === "B";
  const [warnings, setWarnings] = useState<DisciplineWarning[] | null>(null);
  const [hidden, setHidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const snackbar = useSnackbar();
  const confirm = useConfirm();
  const names = studentNameMap(caseObj);

  const load = useCallback(() => {
    disiplinApi
      .listWarnings(caseObj.id)
      .then((list) => {
        setWarnings(list);
        setError(null);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 403) {
          setHidden(true);
          return;
        }
        setError(e instanceof ApiError ? e.message : "Uyarılar yüklenemedi.");
      });
  }, [caseObj.id]);
  useEffect(load, [load]);

  if (hidden) return null;

  // Dosyada öğrenci başına TEK uyarı kaydı tutulur (md. 157/7-a); yanlış kayıt
  // silinemezse düzeltilemez (§7.6). Backend `delete_warning` kapalı dosyada ve
  // kurula sevkli dosyada da siler (uyarı kaydı kapanış dayanağı değildir) —
  // düğme bu yüzden dosya durumuna bağlı değildir.
  const removeWarning = async (w: DisciplineWarning) => {
    const who = names[w.student] ?? `Öğrenci #${w.student}`;
    if (
      !(await confirm({
        title: "Uyarı kaydını sil",
        message: `${who} için ${formatDate(w.warning_date)} tarihli müdür uyarısı kaydı silinsin mi? Kayıt yanlışsa silip doğrusunu girebilirsiniz; müdürün "yazılı uyarı" kararı (aşama) yerinde kalır.`,
        confirmLabel: "Sil",
      }))
    )
      return;
    setDeletingId(w.id);
    setError(null);
    try {
      await disiplinApi.deleteWarning(caseObj.id, w.id);
      snackbar.success("Uyarı kaydı silindi.");
      load();
      onChanged();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Uyarı kaydı silinemedi.");
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <Card elevation={1} className="p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-title-medium text-on-surface">
          Müdür uyarıları ({warnings?.length ?? 0})
        </p>
        {canManage && !adding && !committeeReferred && (
          <Button variant="tonal" icon="campaign" onClick={() => setAdding(true)}>
            Uyarı ekle
          </Button>
        )}
      </div>
      {committeeReferred ? (
        <p className="mt-1 flex items-start gap-1 text-body-small text-on-surface-variant">
          <Icon name="info" size="sm" />
          Bu dosya kurula sevk edildi; müdür uyarısı uygulanmaz (müdür ya uyarır ya sevk eder).
        </p>
      ) : (
        <p className="mt-1 text-body-small text-on-surface-variant">
          Md. 157/7 ilk uyarı — ceza değildir, davranış puanını düşürmez. Tekrarı kurula sevki
          gerektirebilir (aşağıdaki yönlendirme önerisine bakın).
        </p>
      )}

      {adding && (
        <div className="mt-4">
          <AddWarningForm
            caseObj={caseObj}
            onCancel={() => setAdding(false)}
            onAdded={() => {
              setAdding(false);
              load();
              onChanged();
            }}
          />
        </div>
      )}

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}

      {warnings === null ? (
        <SkeletonList rows={3} />
      ) : warnings.length === 0 ? (
        <p className="mt-3 text-body-medium text-on-surface-variant">
          Henüz müdür uyarısı kaydedilmedi.
        </p>
      ) : (
        <ul className="mt-3 space-y-3">
          {warnings.map((w) => (
            <li
              key={w.id}
              className="rounded-shape-md border border-outline-variant bg-surface-container-low p-4"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-body-large text-on-surface">
                  <Icon name="campaign" size="base" className="mr-1 align-middle text-primary" />
                  {names[w.student] ?? `Öğrenci #${w.student}`}
                </p>
                {/* Sapma #6: issued_by_name yok — yalnız tarih gösterilir. */}
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-label-small text-on-surface-variant">
                    {formatDate(w.warning_date)}
                  </p>
                  {canManage && (
                    <Button
                      variant="text"
                      icon="delete"
                      onClick={() => void removeWarning(w)}
                      disabled={deletingId !== null}
                    >
                      Sil
                    </Button>
                  )}
                </div>
              </div>
              {w.summary && (
                <p className="mt-2 whitespace-pre-wrap text-body-medium text-on-surface-variant">
                  {w.summary}
                </p>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function AddWarningForm({
  caseObj,
  onCancel,
  onAdded,
}: {
  caseObj: DisciplineCase;
  onCancel: () => void;
  onAdded: () => void;
}) {
  const today = todayIso();
  const students = caseObj.students;
  const [studentId, setStudentId] = useState<string>(
    students.length === 1 ? String(students[0].id) : "",
  );
  const [warningDate, setWarningDate] = useState(today);
  const [summary, setSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const snackbar = useSnackbar();
  const fieldIdBase = useId();

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      if (!studentId) throw new Error("Bir öğrenci seçilmelidir.");
      if (!summary.trim()) throw new Error("Uyarı özeti zorunludur.");
      await disiplinApi.addWarning(caseObj.id, {
        student_id: Number(studentId),
        warning_date: warningDate,
        summary: summary.trim(),
      });
      snackbar.success("Uyarı kaydedildi.");
      onAdded();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : err instanceof Error
            ? err.message
            : "Uyarı eklenemedi.",
      );
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4 rounded-shape-md bg-surface-container-low p-4">
      <p className="text-title-medium text-on-surface">Yeni müdür uyarısı</p>
      <Select
        label="Öğrenci"
        required
        placeholder="Seçiniz…"
        value={studentId}
        onChange={(e) => setStudentId(e.target.value)}
        options={students.map((s: CaseStudent) => ({
          value: String(s.id),
          label: s.class_label ? `${s.full_name} · ${s.class_label}` : s.full_name,
        }))}
        helperText="Uyarı dosyadaki bir öğrenciye verilir (md. 157/7)."
      />
      <TextField
        label="Uyarı tarihi"
        type="date"
        required
        value={warningDate}
        onChange={(e) => setWarningDate(e.target.value)}
      />
      <div>
        <label
          htmlFor={fieldIdBase}
          className="mb-1 block text-label-large text-on-surface-variant"
        >
          Uyarı özeti <span className="text-error">*</span>
        </label>
        <textarea
          id={fieldIdBase}
          required
          rows={3}
          value={summary}
          onChange={(e) => setSummary(e.target.value)}
          placeholder="Uyarının konusu / gerekçesi."
          className="block w-full rounded-shape-xs border border-outline bg-surface px-4 py-3 text-body-medium text-on-surface outline-none focus-visible:ring-2 focus-visible:ring-primary focus:border-primary"
        />
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}

      <div className="flex justify-end gap-2">
        <Button type="button" variant="text" onClick={onCancel}>
          Vazgeç
        </Button>
        <Button icon="check" onClick={submit} disabled={busy || !studentId}>
          {busy ? "Kaydediliyor…" : "Uyarıyı kaydet"}
        </Button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Yönlendirme önerisi (Tur 74 Faz A) — md. 157/7, 166. Sadece öneri; nihai karar müdürün.
// ---------------------------------------------------------------------------

function TriageSection({
  caseObj,
  refreshKey = 0,
}: {
  caseObj: DisciplineCase;
  /** Uyarı kaydı değişince artar; öneri yeniden çekilir (§7.5). */
  refreshKey?: number;
}) {
  const [data, setData] = useState<TriageSuggestion | null>(null);
  const [hidden, setHidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const names = studentNameMap(caseObj);

  useEffect(() => {
    disiplinApi
      .triageSuggestion(caseObj.id)
      .then((r) => {
        setData(r);
        setError(null);
      })
      .catch((e: unknown) => {
        if (e instanceof ApiError && e.status === 403) {
          setHidden(true);
          return;
        }
        setError(e instanceof ApiError ? e.message : "Yönlendirme önerisi yüklenemedi.");
      });
  }, [caseObj.id, refreshKey]);

  if (hidden) return null;

  return (
    <Card elevation={1} className="p-6">
      <p className="text-title-medium text-on-surface">Yönlendirme önerisi</p>
      <p className="mt-1 text-body-small text-on-surface-variant">
        Hakkında işlem yapılan öğrencilerin geçmişi (md. 157/7, 166). Yalnızca bir öneridir — nihai
        sevk kararını müdür verir.
      </p>

      {error && (
        <div className="mt-3 flex items-start gap-2 rounded-shape-sm bg-error-container px-4 py-2 text-body-small text-on-error-container">
          <Icon name="error" size="sm" />
          <span>{error}</span>
        </div>
      )}

      {data === null ? (
        !error && <SkeletonList rows={3} />
      ) : data.students.length === 0 ? (
        <p className="mt-3 text-body-medium text-on-surface-variant">
          Suçlanan öğrenci bulunmadığından yönlendirme önerisi yok.
        </p>
      ) : (
        <>
          <div
            className={`mt-3 flex items-start gap-2 rounded-shape-sm px-4 py-3 text-body-medium ${
              data.should_route_to_committee
                ? "bg-error-container text-on-error-container"
                : "bg-secondary-container text-on-secondary-container"
            }`}
          >
            <Icon
              name={data.should_route_to_committee ? "how_to_vote" : "check_circle"}
              size="lg"
            />
            <span>
              {data.should_route_to_committee
                ? "Öneri: en az bir öğrencinin geçmişi disiplin kuruluna sevki gerektirebilir."
                : "Öneri: kurula sevki gerektiren tekrar tespit edilmedi."}
            </span>
          </div>
          <ul className="mt-3 divide-y divide-outline-variant/50">
            {data.students.map((s) => (
              <li
                key={s.student_id}
                className="flex flex-wrap items-center justify-between gap-3 py-3"
              >
                <p className="text-body-medium text-on-surface">
                  {names[s.student_id] ?? `Öğrenci #${s.student_id}`}
                </p>
                <div className="flex flex-wrap items-center gap-2 text-label-small">
                  <span className="inline-flex items-center gap-1 rounded-shape-xl bg-surface-container px-2.5 py-0.5 text-on-surface-variant">
                    <Icon name="campaign" size="xs" />
                    {s.warning_count} uyarı
                  </span>
                  <span className="inline-flex items-center gap-1 rounded-shape-xl bg-surface-container px-2.5 py-0.5 text-on-surface-variant">
                    <Icon name="gavel" size="xs" />
                    {s.penalty_count} ceza
                  </span>
                  {s.should_route_to_committee && (
                    <span className="inline-flex items-center gap-1 rounded-shape-xl bg-error-container px-2.5 py-0.5 text-on-error-container">
                      <Icon name="how_to_vote" size="xs" />
                      Kurula sevk önerilir
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
