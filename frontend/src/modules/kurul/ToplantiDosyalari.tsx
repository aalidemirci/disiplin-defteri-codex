// Kurul toplantısında görüşülen disiplin dosyaları (kurul işleyişi Aşama 2, 23.12.2026).
//
// Bir oturumda birden çok dosya görüşülür; karar dosya ekranında öğrenci başına girilir,
// tutanak DOSYA BAŞINA ayrı basılır (kullanıcı kararı): imzalar o dosyaya katılanlara göredir
// ve bir öğrencinin evrakında başka dosyanın öğrencisi görünmez.

import { useState } from "react";
import { Link } from "react-router-dom";

import { ApiError } from "../../lib/api";
import { saveBlob } from "../../lib/download";
import { formatDate } from "../../lib/format";
import Button from "../../ui/Button";
import Card from "../../ui/Card";
import Icon from "../../ui/Icon";
import Select from "../../ui/Select";
import { DECISION_BASIS_TR, kurulApi } from "./api";
import type { AwaitingCase, CouncilMeeting, DecisionBasis, SessionCase } from "./api";
import DosyaKatilimi, { EMPTY_CASE_ATTENDANCE } from "./DosyaKatilimi";
import type { CaseAttendanceValue } from "./DosyaKatilimi";
import Textarea from "./Textarea";
import VekaletUyarisi from "./VekaletUyarisi";

const DECISION_TR: Record<SessionCase["students"][number]["decision"], string> = {
  HERE: "karar girildi",
  OTHER: "kararı başka toplantıda",
  NONE: "karar girilmedi",
  RETURNED: "kurula iade edildi, yeniden görüşülecek",
};

interface Props {
  meeting: CouncilMeeting;
  busy: boolean;
  run: (action: () => Promise<CouncilMeeting | void>, success: string) => Promise<boolean>;
  onError: (message: string) => void;
}

export default function ToplantiDosyalari({ meeting, busy, run, onError }: Props) {
  const [waiting, setWaiting] = useState<AwaitingCase[] | null>(null);
  const [caseId, setCaseId] = useState<number | null>(null);
  const [attendance, setAttendance] = useState<CaseAttendanceValue>(EMPTY_CASE_ATTENDANCE);
  const items = meeting.case_items ?? [];

  const openAdd = async () => {
    try {
      const rows = await kurulApi.awaitingCases();
      setWaiting(rows.filter((row) => !items.some((item) => item.case === row.id)));
      setCaseId(null);
      setAttendance(EMPTY_CASE_ATTENDANCE);
    } catch (e: unknown) {
      onError(e instanceof ApiError ? e.message : "Bekleyen dosyalar yüklenemedi.");
    }
  };

  const add = async () => {
    if (caseId === null) return;
    const ok = await run(
      () =>
        kurulApi.addCase(meeting.id, {
          case: caseId,
          substitute_member_ids: attendance.substituteIds,
          acting_chair_member_id: attendance.actingChairId,
        }),
      "Dosya gündeme alındı.",
    );
    if (ok) setWaiting(null);
  };

  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-title-medium text-on-surface">
          Görüşülen disiplin dosyaları ({items.length})
        </h3>
        {waiting === null && (
          <Button variant="text" icon="playlist_add" onClick={() => void openAdd()}>
            Gündeme dosya ekle
          </Button>
        )}
      </div>

      {waiting !== null && (
        <Card elevation={0} className="space-y-3 bg-surface-container-low p-4">
          {waiting.length === 0 ? (
            <p className="text-body-medium text-on-surface-variant">
              Kurul kararı bekleyen başka dosya yok. Dosya önce disiplin kuruluna sevk edilmelidir.
            </p>
          ) : (
            <Select
              label="Gündeme alınacak dosya"
              value={caseId === null ? "" : String(caseId)}
              onChange={(e) => {
                setCaseId(e.target.value ? Number(e.target.value) : null);
                setAttendance(EMPTY_CASE_ATTENDANCE);
              }}
              options={[
                { value: "", label: "Dosya seçin…" },
                ...waiting.map((row) => ({
                  value: String(row.id),
                  label: `${row.case_no} — ${row.students.join(", ")} (sevk ${formatDate(row.referred_on)})`,
                })),
              ]}
            />
          )}
          {caseId !== null && (
            <DosyaKatilimi
              meetingId={meeting.id}
              caseId={caseId}
              value={attendance}
              onChange={setAttendance}
            />
          )}
          <div className="flex justify-end gap-2">
            <Button variant="text" onClick={() => setWaiting(null)} disabled={busy}>
              Vazgeç
            </Button>
            <Button icon="add" onClick={() => void add()} disabled={busy || caseId === null}>
              Dosyayı gündeme al
            </Button>
          </div>
        </Card>
      )}

      {items.length === 0 ? (
        waiting === null && (
          <p className="text-body-medium text-on-surface-variant">
            Bu toplantının gündeminde disiplin dosyası yok.
          </p>
        )
      ) : (
        <>
          <p className="text-body-small text-on-surface-variant">
            Kararlar dosya ekranında (Kurul &amp; Karar) öğrenci başına girilir; tutanak her dosya
            için ayrı alınır.
          </p>
          {items.length > 1 &&
            meeting.attendees.some((a) => a.attendee_role === "NON_VOTING_INVITEE") && (
              <p className="flex items-start gap-1 text-body-small text-on-surface-variant">
                <Icon name="info" size="sm" />
                <span>
                  Toplantıda birden çok dosya olduğundan davetliler (oy hakkı olmayan) dosya
                  tutanaklarına basılmaz: bir dosya için çağrılan kişi öteki dosyanın evrakında
                  görünmesin.
                </span>
              </p>
            )}
          <ol className="space-y-3">
            {items.map((item) => (
              <DosyaKarti
                // Oturumun katılımcıları düzeltilince önizleme de tazelensin (§7.5).
                key={`${item.id}-${item.attendees.join(".")}`}
                item={item}
                meeting={meeting}
                busy={busy}
                run={run}
                onError={onError}
              />
            ))}
          </ol>
        </>
      )}
    </section>
  );
}

function DosyaKarti({
  item,
  meeting,
  busy,
  run,
  onError,
}: { item: SessionCase } & Pick<Props, "meeting" | "busy" | "run" | "onError">) {
  const [editing, setEditing] = useState(false);
  const [attendance, setAttendance] = useState<CaseAttendanceValue>(EMPTY_CASE_ATTENDANCE);
  const [basis, setBasis] = useState<DecisionBasis>(item.decision_basis);
  const [dissent, setDissent] = useState(item.dissent_note);
  const hasDecision = (item.decisions ?? []).length > 0;

  const startEdit = () => {
    setAttendance({ substituteIds: item.substitute_ids, actingChairId: item.acting_chair });
    setBasis(item.decision_basis);
    setDissent(item.dissent_note);
    setEditing(true);
  };

  const save = async () => {
    const ok = await run(
      () =>
        kurulApi.updateCase(meeting.id, item.id, {
          substitute_member_ids: attendance.substituteIds,
          acting_chair_member_id: attendance.actingChairId,
          decision_basis: basis,
          dissent_note: dissent.trim(),
        }),
      "Dosyanın görüşme kaydı güncellendi.",
    );
    if (ok) setEditing(false);
  };

  const download = async () => {
    try {
      saveBlob(
        await kurulApi.caseMinutes(meeting.id, item.id),
        `kurul-toplanti-tutanagi-${meeting.meeting_no_display}-${item.case_no}.pdf`,
      );
    } catch (e: unknown) {
      onError(e instanceof ApiError ? e.message : "Tutanak üretilemedi.");
    }
  };

  return (
    <li>
      <Card elevation={1} className="space-y-3 p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <Link
              to={`/disiplin/${item.case}?sekme=kurul`}
              className="text-title-small text-primary underline-offset-2 hover:underline"
            >
              {item.case_no}
            </Link>
            <ul className="text-body-small text-on-surface-variant">
              {item.students.map((student) => (
                <li key={student.id}>
                  {student.name} — {DECISION_TR[student.decision]}
                </li>
              ))}
            </ul>
          </div>
          <div className="flex flex-wrap gap-1">
            {item.has_minutes && (
              <Button variant="outlined" icon="picture_as_pdf" onClick={() => void download()}>
                Dosya tutanağı
              </Button>
            )}
            {!item.case_closed && !editing && (
              <Button variant="text" icon="edit" onClick={startEdit} disabled={busy}>
                Düzenle
              </Button>
            )}
            {!item.case_closed && !hasDecision && !item.has_minutes && (
              <Button
                variant="text"
                icon="playlist_remove"
                disabled={busy}
                onClick={() =>
                  void run(
                    () => kurulApi.removeCase(meeting.id, item.id),
                    "Dosya gündemden çıkarıldı.",
                  )
                }
              >
                Gündemden çıkar
              </Button>
            )}
          </div>
        </div>

        {editing ? (
          <div className="space-y-3">
            <DosyaKatilimi
              meetingId={meeting.id}
              caseId={item.case}
              value={attendance}
              onChange={setAttendance}
            />
            <Select
              label="Karar esası"
              value={basis}
              onChange={(e) => setBasis(e.target.value as DecisionBasis)}
              options={(Object.keys(DECISION_BASIS_TR) as DecisionBasis[]).map((v) => ({
                value: v,
                label: DECISION_BASIS_TR[v],
              }))}
            />
            <Textarea
              id={`karsi-gorus-${item.id}`}
              label="Karşı görüş (üyenin adı ve gerekçesi — varsa, md. 196/2)"
              value={dissent}
              onChange={(e) => setDissent(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <Button variant="text" onClick={() => setEditing(false)} disabled={busy}>
                Vazgeç
              </Button>
              <Button icon="save" onClick={() => void save()} disabled={busy}>
                Kaydet
              </Button>
            </div>
          </div>
        ) : (
          <div className="space-y-1 text-body-small text-on-surface-variant">
            <p>Üyeler: {item.attendee_names.join(", ") || "—"}</p>
            {item.excluded_names.length > 0 && (
              <p>Bu dosyada kurula katılamayan (md. 191/2): {item.excluded_names.join(", ")}</p>
            )}
            {item.chair_absent && (
              <p>
                Başkan{item.absent_chair_name ? ` (${item.absent_chair_name})` : ""} bu dosyada
                katılmadı; {item.acting_chair_name || "öğretmen üye"} başkanlık etti (md. 188).
              </p>
            )}
            <p>
              {DECISION_BASIS_TR[item.decision_basis]}
              {item.dissent_note ? ` · Karşı görüş: ${item.dissent_note}` : ""}
            </p>
            {item.quorum && !item.quorum.ok && (
              <p className="flex items-start gap-1 text-error">
                <Icon name="warning" size="sm" />
                <span>
                  Bu dosyada yeter sayı yok: en az {item.quorum.required} kişi gerekir, katılan{" "}
                  {item.quorum.present} (md. 191/1).
                </span>
              </p>
            )}
          </div>
        )}
        <VekaletUyarisi warnings={item.chair_warnings} />
      </Card>
    </li>
  );
}
