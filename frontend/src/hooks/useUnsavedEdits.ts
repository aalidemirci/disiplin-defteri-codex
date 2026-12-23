// Kaydedilmemiş yazı takibi (denetim 23.12.2026): pencere dışına tıklama, Esc ve sekme
// değişimi yarım kalan formu SESSİZCE siliyordu. Kap (pencere paneli, sekme içeriği) bu
// kancanın iki olayını dinler; formların tek tek bildirim yapması gerekmez.
//
// "Kaydedilmemiş" = kullanıcının değiştirdiği, hâlâ ekranda duran ve ilk değerinden farklı
// alan. Form kaydedilip kapanınca alan DOM'dan kalkar, takipten kendiliğinden düşer.
// - Açılır liste / radyo / dosya seçimi sayılmaz: yeniden seçmesi tek tıktır, sayılsaydı
//   yalnız belge türü seçen kullanıcıya da uyarı çıkardı.
// - `data-unsaved-ignore` taşıyan kabın içi sayılmaz (ör. kendiliğinden kaydedilen EK-1).

import { useCallback, useRef } from "react";
import type { FocusEvent, FormEvent } from "react";

type Field = HTMLInputElement | HTMLTextAreaElement;

const IGNORED_INPUT_TYPES = new Set(["radio", "file", "button", "submit", "reset", "hidden"]);

export const UNSAVED_CONFIRM = {
  title: "Kaydedilmemiş bilgiler var",
  message: "Yazdıklarınız henüz kaydedilmedi. Devam ederseniz silinir.",
  confirmLabel: "Kaydetmeden çık",
  cancelLabel: "Yazmaya dön",
};

function asField(target: EventTarget): Field | null {
  if (target instanceof HTMLTextAreaElement) return target;
  if (target instanceof HTMLInputElement && !IGNORED_INPUT_TYPES.has(target.type)) return target;
  return null;
}

const valueOf = (el: Field): string =>
  el instanceof HTMLInputElement && el.type === "checkbox" ? String(el.checked) : el.value;

export function useUnsavedEdits() {
  const initial = useRef(new WeakMap<Field, string>());
  const edited = useRef(new Set<Field>());

  // İlk değer, alan odaklanınca (değişmeden önce) okunur.
  const onFocusCapture = useCallback((e: FocusEvent) => {
    const el = asField(e.target);
    if (el && !initial.current.has(el)) initial.current.set(el, valueOf(el));
  }, []);

  const onChangeCapture = useCallback((e: FormEvent) => {
    const el = asField(e.target);
    if (el) edited.current.add(el);
  }, []);

  const hasUnsaved = useCallback((): boolean => {
    for (const el of edited.current) {
      if (!el.isConnected) {
        edited.current.delete(el);
        continue;
      }
      if (el.closest("[data-unsaved-ignore]")) continue;
      if (initial.current.get(el) !== valueOf(el)) return true;
    }
    return false;
  }, []);

  return { onFocusCapture, onChangeCapture, hasUnsaved };
}
