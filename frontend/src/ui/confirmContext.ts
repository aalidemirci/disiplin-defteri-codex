// Onay bağlamı — ConfirmProvider ile Dialog'un ortak parçası (Dialog kaydedilmemiş yazı
// için onay ister, ConfirmProvider da Dialog çizer; ayrı dosya döngüsel içe aktarmayı önler).

import { createContext } from "react";

export interface ConfirmOptions {
  /** Gövde metni (zorunlu). */
  message: string;
  /** Başlık (varsayılan "Onay"). */
  title?: string;
  /** Onay butonu etiketi — eylemi tarif etmeli, örn. "Sil"/"Çıkar" (varsayılan "Onayla"). */
  confirmLabel?: string;
  /** İptal butonu etiketi (varsayılan "Vazgeç"). */
  cancelLabel?: string;
}

export type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>;

export const ConfirmContext = createContext<ConfirmFn | null>(null);
