// Yarım kalan yazıyı menüden başka sayfaya geçişte ve program penceresi kapatılırken korur
// (denetim 23.12.2026, ikinci paket). Pencere/sekme düzeyi `ui/Dialog` ve dosya ekranındadır;
// bu kap uygulamanın TAMAMINI dinler (React olayları portal ve pencerelerden de buraya gelir).
//
// - Yalnız YAZI sayılır: liste işaretleri ve parola alanları sayfa geçişinde soru çıkarmaz.
// - Arama/süzgeç alanlarının kabına `data-unsaved-ignore` konur (yazıp satıra tıklamak olağandır).
// - Program penceresi: WebView kapanışta `beforeunload` çalıştırmaz ve kapanış anında sayfaya
//   soru sorulamaz; durum masaüstü köprüsüne ÖNCEDEN bildirilir (desktop/window.py onayı gösterir).

import { useCallback, useEffect, useMemo, useRef } from "react";
import type { ReactNode } from "react";
import { useBlocker } from "react-router-dom";

import { UnsavedGuardContext } from "../hooks/unsavedGuard";
import { UNSAVED_CONFIRM, useUnsavedEdits } from "../hooks/useUnsavedEdits";
import { useConfirm } from "./ConfirmProvider";

/** Durumun masaüstü penceresine bildirilme aralığı (form kaydedilince olay doğmaz, yoklanır). */
const REPORT_MS = 1000;

export default function UnsavedGuard({ children }: { children: ReactNode }) {
  const confirm = useConfirm();
  const { onFocusCapture, onChangeCapture, hasUnsaved, markSaved } = useUnsavedEdits({
    textOnly: true,
  });

  // Aynı sayfadaki sorgu değişimi (sekme, süzgeç) burada durdurulmaz: sekmeler `leave` kullanır.
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      currentLocation.pathname !== nextLocation.pathname && hasUnsaved(),
  );
  const asking = useRef(false);
  useEffect(() => {
    if (blocker.state !== "blocked" || asking.current) return;
    asking.current = true;
    void confirm(UNSAVED_CONFIRM).then((ok) => {
      asking.current = false;
      if (ok) blocker.proceed();
      else blocker.reset();
    });
  }, [blocker, confirm]);

  useEffect(() => {
    let reported = false;
    const timer = window.setInterval(() => {
      const report = window.pywebview?.api?.set_unsaved;
      const current = hasUnsaved();
      if (!report || current === reported) return;
      reported = current;
      void report(current).catch(() => undefined);
    }, REPORT_MS);
    return () => window.clearInterval(timer);
  }, [hasUnsaved]);

  const leave = useCallback(
    (proceed: () => void) => {
      if (!hasUnsaved()) {
        proceed();
        return;
      }
      void confirm(UNSAVED_CONFIRM).then((ok) => {
        if (ok) proceed();
      });
    },
    [confirm, hasUnsaved],
  );
  const value = useMemo(() => ({ leave, markSaved }), [leave, markSaved]);

  return (
    <UnsavedGuardContext.Provider value={value}>
      <div className="contents" onFocusCapture={onFocusCapture} onChangeCapture={onChangeCapture}>
        {children}
      </div>
    </UnsavedGuardContext.Provider>
  );
}
