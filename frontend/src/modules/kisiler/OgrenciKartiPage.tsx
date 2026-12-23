// Öğrenci kartı (denetim 23.12.2026, ikinci paket): öğrencinin dosyaları, cezaları,
// uyarıları, tedbirleri, davranış puanı ve onur belgeleri tek ekranda. YALNIZ OKUR —
// işlem yapılacak yer dosyanın kendisidir (satırdaki bağlantı ilgili sekmeyi açar).
// T.C. kimlik numarası ve veli bilgisi burada gösterilmez (sicil formundadır).

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";

import { ApiError } from "../../lib/api";
import { formatDate } from "../../lib/format";
import Card from "../../ui/Card";
import DataTable from "../../ui/DataTable";
import { SkeletonList } from "../../ui/Skeleton";
import { disiplinApi } from "../disiplin/api";
import type { StudentCard } from "../disiplin/api";

function DosyaBaglantisi({ id, no, sekme }: { id: number; no: string; sekme?: string }) {
  return (
    <Link
      to={`/disiplin/${id}${sekme ? `?sekme=${sekme}` : ""}`}
      className="font-semibold text-primary hover:underline"
    >
      {no}
    </Link>
  );
}

function Olcu({ etiket, deger, not }: { etiket: string; deger: ReactNode; not?: string }) {
  return (
    <div className="rounded-shape-md bg-surface-container-low px-4 py-3">
      <p className="text-label-medium text-on-surface-variant">{etiket}</p>
      <p className="text-title-large text-on-surface">{deger}</p>
      {not && <p className="text-label-small text-on-surface-variant">{not}</p>}
    </div>
  );
}

/** Başlık + sayı; boş bölüm tek satırlık bilgiyle geçilir. */
function Bolum({
  baslik,
  sayi,
  bos,
  children,
}: {
  baslik: string;
  sayi: number;
  bos: string;
  children: ReactNode;
}) {
  return (
    <section className="space-y-2">
      <h2 className="text-title-medium text-on-surface">
        {baslik}
        {sayi > 0 && ` (${sayi})`}
      </h2>
      {sayi > 0 ? children : <p className="text-body-medium text-on-surface-variant">{bos}</p>}
    </section>
  );
}

export default function OgrenciKartiPage() {
  const { id } = useParams<{ id: string }>();
  const [card, setCard] = useState<StudentCard | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setCard(null);
    setError(null);
    disiplinApi
      .studentCard(Number(id))
      .then((result) => {
        if (!cancelled) setCard(result);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof ApiError ? e.message : "Öğrenci kartı yüklenemedi.");
      });
    return () => {
      cancelled = true;
    };
  }, [id]);

  const geri = (
    <Link to="/kisiler" className="text-label-large text-on-surface-variant hover:text-on-surface">
      ← Kişiler
    </Link>
  );

  if (error)
    return (
      <div className="space-y-4">
        {geri}
        <Card elevation={1} className="p-6">
          <p role="alert" className="text-body-medium text-error">
            {error}
          </p>
        </Card>
      </div>
    );
  if (!card) return <SkeletonList rows={5} />;

  const { student } = card;
  return (
    <div className="space-y-6">
      {geri}
      <Card elevation={2} className="space-y-4 px-5 py-4">
        <div>
          <h1 className="text-title-large text-on-surface">{student.full_name}</h1>
          <p className="text-body-medium text-on-surface-variant">
            {[
              student.class_label,
              student.student_number && `Okul no ${student.student_number}`,
              student.status_display,
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Olcu
            etiket="Davranış puanı"
            deger={card.behavior_point}
            not={card.school_year_name && `${card.school_year_name} ders yılı`}
          />
          <Olcu etiket="Yürürlükteki ceza" deger={card.penalty_count} not="Bütün yıllar" />
          <Olcu etiket="Müdür uyarısı" deger={card.warning_count} not="Ceza sayılmaz (md. 157/7)" />
          <Olcu
            etiket="Davranış puanı koşulu"
            deger={card.honor_eligible ? "Uygun" : "Uygun değil"}
            not="Onur belgesi için (md. 161)"
          />
        </div>
      </Card>

      <Bolum baslik="Dosyalar" sayi={card.cases.length} bos="Bu öğrencinin geçtiği dosya yok.">
        <DataTable
          rows={card.cases}
          columns={[
            { header: "Dosya no", cell: (c) => <DosyaBaglantisi id={c.id} no={c.case_no} /> },
            { header: "Dilekçe", cell: (c) => formatDate(c.petition_date) },
            { header: "Dosyadaki yeri", cell: (c) => c.role_display },
            {
              header: "Durum",
              cell: (c) =>
                c.closed_at ? `Kapalı (${formatDate(c.closed_at)})` : `Açık · ${c.stage_display}`,
            },
          ]}
        />
      </Bolum>

      <Bolum
        baslik="Kurul kararları ve cezalar"
        sayi={card.decisions.length}
        bos="Kurul kararı yok."
      >
        <DataTable
          rows={card.decisions}
          columns={[
            {
              header: "Dosya no",
              cell: (d) => <DosyaBaglantisi id={d.case_id} no={d.case_no} sekme="kurul" />,
            },
            { header: "Karar tarihi", cell: (d) => formatDate(d.decision_date) },
            {
              header: "Karar",
              cell: (d) =>
                d.penalty_type_display + (d.suspension_days ? ` (${d.suspension_days} gün)` : ""),
            },
            { header: "Onay", cell: (d) => d.approval_status_display },
            {
              header: "Yürürlükte",
              cell: (d) =>
                d.in_force
                  ? `Evet · −${d.behavior_point_deduction} puan`
                  : d.removed_on
                    ? `Kaldırıldı (${formatDate(d.removed_on)})`
                    : "Hayır",
            },
          ]}
        />
      </Bolum>

      <Bolum baslik="Müdür uyarıları" sayi={card.warnings.length} bos="Müdür uyarısı yok.">
        <DataTable
          rows={card.warnings.map((w, id) => ({ ...w, id }))}
          columns={[
            {
              header: "Dosya no",
              cell: (w) => <DosyaBaglantisi id={w.case_id} no={w.case_no} sekme="taraflar" />,
            },
            { header: "Uyarı tarihi", cell: (w) => formatDate(w.warning_date) },
          ]}
        />
      </Bolum>

      {card.precautions.length > 0 && (
        <Bolum baslik="Tedbirler" sayi={card.precautions.length} bos="">
          <DataTable
            rows={card.precautions}
            columns={[
              {
                header: "Dosya no",
                cell: (p) => <DosyaBaglantisi id={p.case_id} no={p.case_no} sekme="kurul" />,
              },
              {
                header: "Süre",
                cell: (p) => `${formatDate(p.start_date)} – ${formatDate(p.end_date)}`,
              },
              {
                header: "Durum",
                cell: (p) =>
                  p.status_display + (p.lifted_on ? ` (${formatDate(p.lifted_on)})` : ""),
              },
            ]}
          />
        </Bolum>
      )}

      <Bolum baslik="Onur belgeleri" sayi={card.honors.length} bos="Onur belgesi teklifi yok.">
        <DataTable
          rows={card.honors}
          columns={[
            {
              header: "Dönem",
              cell: (h) => [h.school_year_name, h.term_display].filter(Boolean).join(" · "),
            },
            { header: "Durum", cell: (h) => h.status_display },
          ]}
        />
      </Bolum>
    </div>
  );
}
