// Sayfa geçişinde ve pencere kapanışında yarım yazı koruması (denetim 23.12.2026).

import { useState } from "react";

import { act, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, Link, RouterProvider } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { useUnsavedGuard } from "../hooks/unsavedGuard";
import { ConfirmProvider } from "./ConfirmProvider";
import UnsavedGuard from "./UnsavedGuard";

function Form() {
  const { leave, markSaved } = useUnsavedGuard();
  const [acik, setAcik] = useState(true);
  return (
    <div>
      <Link to="/baska">Başka sayfa</Link>
      <Link to="/?sekme=iki">Sekme</Link>
      <button type="button" onClick={() => leave(() => setAcik(false))}>
        Formdan çık
      </button>
      {acik && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            markSaved(e.currentTarget);
          }}
        >
          <textarea aria-label="Not" />
          <input aria-label="Ara" data-unsaved-ignore />
          <input aria-label="İşaret" type="checkbox" />
          <button type="submit">Kaydet</button>
        </form>
      )}
    </div>
  );
}

function kur() {
  const router = createMemoryRouter([
    {
      path: "/",
      element: (
        <ConfirmProvider>
          <UnsavedGuard>
            <Form />
          </UnsavedGuard>
        </ConfirmProvider>
      ),
    },
    { path: "/baska", element: <p>Başka sayfadasınız</p> },
  ]);
  render(<RouterProvider router={router} />);
  return userEvent.setup();
}

afterEach(() => {
  vi.useRealTimers();
  delete window.pywebview;
});

describe("UnsavedGuard", () => {
  it("yarım yazı varken sayfa geçişini sorar; 'Yazmaya dön' yazıyı korur", async () => {
    const user = kur();
    await user.type(screen.getByLabelText("Not"), "taslak");
    await user.click(screen.getByText("Başka sayfa"));
    await user.click(await screen.findByRole("button", { name: "Yazmaya dön" }));
    expect(screen.getByLabelText("Not")).toHaveValue("taslak");

    await user.click(screen.getByText("Başka sayfa"));
    await user.click(await screen.findByRole("button", { name: "Kaydetmeden çık" }));
    expect(await screen.findByText("Başka sayfadasınız")).toBeInTheDocument();
  });

  it("yazı yoksa, yalnız arama/işaret değiştiyse ya da kaydedildiyse sormaz", async () => {
    const user = kur();
    await user.type(screen.getByLabelText("Ara"), "ali");
    await user.click(screen.getByLabelText("İşaret"));
    await user.type(screen.getByLabelText("Not"), "metin");
    await user.click(screen.getByRole("button", { name: "Kaydet" }));
    await user.click(screen.getByText("Başka sayfa"));
    expect(await screen.findByText("Başka sayfadasınız")).toBeInTheDocument();
  });

  it("aynı sayfadaki adres değişimini durdurmaz; sayfa içi çıkış `leave` ile sorar", async () => {
    const user = kur();
    await user.type(screen.getByLabelText("Not"), "taslak");
    await user.click(screen.getByText("Sekme"));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Formdan çık" }));
    await user.click(await screen.findByRole("button", { name: "Kaydetmeden çık" }));
    expect(screen.queryByLabelText("Not")).not.toBeInTheDocument();
  });

  it("durumu masaüstü penceresine yalnız değişince bildirir", () => {
    vi.useFakeTimers();
    const set_unsaved = vi.fn().mockResolvedValue(true);
    window.pywebview = { api: { set_unsaved } };
    kur();
    act(() => void vi.advanceTimersByTime(3000));
    expect(set_unsaved).not.toHaveBeenCalled();

    const alan = screen.getByLabelText("Not");
    fireEvent.focus(alan);
    fireEvent.change(alan, { target: { value: "taslak" } });
    act(() => void vi.advanceTimersByTime(3000));
    expect(set_unsaved.mock.calls).toEqual([[true]]);

    fireEvent.change(alan, { target: { value: "" } });
    act(() => void vi.advanceTimersByTime(3000));
    expect(set_unsaved.mock.calls).toEqual([[true], [false]]);
  });
});
