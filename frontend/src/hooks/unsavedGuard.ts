// Sayfa düzeyinde kaydedilmemiş yazı koruması — bağlam (sağlayıcı: ui/UnsavedGuard.tsx).
// Sağlayıcı yoksa (bileşen testleri) hiçbir geçiş engellenmez.

import { createContext, useContext } from "react";

export interface UnsavedGuard {
  /** Sayfa içinde formu ekrandan kaldıran geçiş (sekme, "geri"): yarım yazı varsa önce sorar. */
  leave: (proceed: () => void) => void;
  /** Kaydedildikten sonra ekranda KALAN form (ör. okul bilgileri) artık "kaydedilmemiş" değil. */
  markSaved: (scope: Element | null) => void;
}

export const UnsavedGuardContext = createContext<UnsavedGuard>({
  leave: (proceed) => proceed(),
  markSaved: () => undefined,
});

export const useUnsavedGuard = (): UnsavedGuard => useContext(UnsavedGuardContext);
