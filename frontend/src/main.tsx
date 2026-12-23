// main.tsx — OYS `src/main.tsx`'ten UYARLANMIŞTIR (Görev 3).
// AuthProvider, Sentry init ve Google OAuth 127.0.0.1→localhost yönlendirmesi
// TAMAMEN ÇIKARILDI (Disiplin Defteri authsuz/tek-kullanıcılı — README
// "Mimari"). QueryClient/Snackbar/Confirm sağlayıcıları ve tema ilklemesi
// (FOUC önleme) korunur.

import { QueryClientProvider } from "@tanstack/react-query";
import { ReactQueryDevtools } from "@tanstack/react-query-devtools";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { createBrowserRouter, RouterProvider } from "react-router-dom";

import App from "./App";
import { initDensityFromStorage } from "./hooks/useDensity";
import { initThemeFromStorage } from "./hooks/useTheme";
import { queryClient } from "./lib/queryClient";
import { ConfirmProvider } from "./ui/ConfirmProvider";
import { SnackbarProvider } from "./ui/SnackbarProvider";
import UnsavedGuard from "./ui/UnsavedGuard";
import "./index.css";

// Tema'yı React mount'undan ÖNCE uygula — FOUC olmadan açık/karanlık. Kullanıcı
// tercihi localStorage'da yoksa sistem `prefers-color-scheme` esas alınır
// (CLAUDE.md §7.5).
initThemeFromStorage();
initDensityFromStorage();

// Veri yönlendiricisi: sayfa geçişini durdurabilmek (`useBlocker`, ui/UnsavedGuard) yalnız
// bununla mümkün. Rota ağacı App.tsx'te kalır.
// Beklenmeyen çizim hatasında yönlendiricinin İngilizce hata ekranı yerine Türkçe ileti çıkar.
const router = createBrowserRouter([
  {
    path: "*",
    errorElement: (
      <div role="alert" className="space-y-3 p-6 text-body-large text-on-surface">
        <p>Ekran açılırken beklenmeyen bir hata oluştu. Kayıtlı bilgileriniz etkilenmedi.</p>
        <a href="/" className="font-semibold text-primary hover:underline">
          Programı yeniden aç
        </a>
      </div>
    ),
    element: (
      <SnackbarProvider>
        <ConfirmProvider>
          <UnsavedGuard>
            <App />
          </UnsavedGuard>
        </ConfirmProvider>
      </SnackbarProvider>
    ),
  },
]);

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
      {import.meta.env.DEV && (
        <ReactQueryDevtools initialIsOpen={false} buttonPosition="bottom-left" />
      )}
    </QueryClientProvider>
  </StrictMode>,
);
