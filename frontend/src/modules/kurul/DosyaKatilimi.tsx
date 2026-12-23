// Kurul oturumunda BİR dosyanın katılımı (kurul işleyişi Aşama 2, 23.12.2026).
//
// Katılım elle girilmez: oturuma katılanlardan türetilir. Dosyada şikâyetçi / zarar gören /
// hakkında işlem yapılan üye o dosyada kurula katılamaz (md. 191/2) ve adıyla gösterilir;
// yerine yalnız bu dosya için yedek üye çağrılabilir. Başkan bu dosyada katılamıyorsa kurula
// başkanlık eden öğretmen üye seçilir (md. 188). Hem kurul toplantısı ekranı hem dosya
// ekranındaki "Toplantı kaydet" bu bileşeni kullanır.

import { useEffect, useState } from "react";

import { ApiError } from "../../lib/api";
import Icon from "../../ui/Icon";
import Select from "../../ui/Select";
import { SkeletonList } from "../../ui/Skeleton";
import { kurulApi } from "./api";
import type { CaseAttendancePreview } from "./api";

export interface CaseAttendanceValue {
  substituteIds: number[];
  actingChairId: number | null;
}

export const EMPTY_CASE_ATTENDANCE: CaseAttendanceValue = {
  substituteIds: [],
  actingChairId: null,
};

interface Props {
  meetingId: number;
  caseId: number;
  value: CaseAttendanceValue;
  onChange: (value: CaseAttendanceValue) => void;
}

export default function DosyaKatilimi({ meetingId, caseId, value, onChange }: Props) {
  const [preview, setPreview] = useState<CaseAttendancePreview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setPreview(null);
    setError(null);
    kurulApi
      .casePreview(meetingId, caseId)
      .then((data) => {
        if (!cancelled) setPreview(data);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof ApiError ? e.message : "Katılım bilgisi alınamadı.");
      });
    return () => {
      cancelled = true;
    };
  }, [meetingId, caseId]);

  if (error) {
    return (
      <p className="flex items-start gap-1 text-body-small text-error">
        <Icon name="error" size="sm" />
        <span>{error}</span>
      </p>
    );
  }
  if (preview === null) return <SkeletonList rows={2} />;

  const present = [
    ...(preview.chair_absent ? [] : [`${preview.chair_name} (Başkan)`]),
    ...preview.attending.map((m) =>
      m.member_id === preview.acting_chair ? `${m.member_name} (Başkanlık eden)` : m.member_name,
    ),
  ];

  return (
    <div className="space-y-3">
      <p className="text-body-small text-on-surface-variant">
        Bu dosyada kurula katılanlar: {present.length > 0 ? present.join(", ") : "—"}
      </p>
      {(preview.excluded.length > 0 || preview.chair_conflicted) && (
        <p className="flex items-start gap-1 text-body-small text-on-surface-variant">
          <Icon name="info" size="sm" />
          <span>
            Dosyayla ilgisi nedeniyle bu dosyada kurula katılamaz (md. 191/2):{" "}
            {[
              ...(preview.chair_conflicted ? [`${preview.chair_name} (Başkan)`] : []),
              ...preview.excluded.map((m) => m.member_name),
            ].join(", ")}
          </span>
        </p>
      )}
      {preview.chair_absent && !preview.chair_conflicted && (
        <p className="flex items-start gap-1 text-body-small text-on-surface-variant">
          <Icon name="info" size="sm" />
          <span>
            Başkan ({preview.chair_name}) bu toplantıya katılmadı olarak kayıtlı. Bu dosyanın
            görüşmesine katıldıysa önce toplantının katılımcılarını düzeltin.
          </span>
        </p>
      )}
      {preview.acting_chair_needed &&
        (preview.acting_chair_options.length === 0 ? (
          <p className="flex items-start gap-1 text-body-small text-error">
            <Icon name="error" size="sm" />
            <span>
              Bu dosyada kurula başkanlık edebilecek asıl öğretmen üye toplantıya katılmamış (md.
              188). Dosya bu toplantıda görüşülemez; toplantının katılımcılarını düzeltin.
            </span>
          </p>
        ) : (
          <Select
            label="Bu dosyada başkanlık eden öğretmen üye (md. 188)"
            value={value.actingChairId === null ? "" : String(value.actingChairId)}
            onChange={(e) =>
              onChange({ ...value, actingChairId: e.target.value ? Number(e.target.value) : null })
            }
            options={[
              { value: "", label: "Seçin…" },
              ...preview.acting_chair_options.map((m) => ({
                value: String(m.member_id),
                label: m.member_name,
              })),
            ]}
          />
        ))}
      {preview.substitutes.length > 0 && (
        <fieldset>
          <legend className="text-label-large text-on-surface-variant">
            Yalnız bu dosya için çağrılan yedek üye
          </legend>
          {preview.substitutes.map((m) => (
            <label
              key={m.member_id}
              className="flex min-h-12 items-center gap-3 text-body-medium text-on-surface"
            >
              <input
                type="checkbox"
                className="size-5 accent-primary"
                checked={value.substituteIds.includes(m.member_id)}
                onChange={(e) =>
                  onChange({
                    ...value,
                    substituteIds: e.target.checked
                      ? [...value.substituteIds, m.member_id]
                      : value.substituteIds.filter((id) => id !== m.member_id),
                  })
                }
              />
              <span>
                {m.member_name}
                {m.title && <span className="text-on-surface-variant"> · {m.title}</span>}
              </span>
            </label>
          ))}
        </fieldset>
      )}
    </div>
  );
}
