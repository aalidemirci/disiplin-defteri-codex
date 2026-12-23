// Toplantı listesi 200. kayıttan sonrasını sessizce kesiyordu (denetim 23.12.2026).

import { expect, it, vi } from "vitest";

const apiMock = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock("../../lib/api", async (importActual) => ({
  ...(await importActual<typeof import("../../lib/api")>()),
  api: apiMock,
}));

import { kurulApi } from "./api";

it("listMeetings bütün sayfaları toplar", async () => {
  apiMock.get
    .mockResolvedValueOnce({ count: 3, next: "x", previous: null, results: [{ id: 1 }, { id: 2 }] })
    .mockResolvedValueOnce({ count: 3, next: null, previous: null, results: [{ id: 3 }] });
  const rows = await kurulApi.listMeetings("DISCIPLINE");
  expect(rows.map((r) => r.id)).toEqual([1, 2, 3]);
  expect(apiMock.get).toHaveBeenLastCalledWith(
    "/council/meetings/?limit=200&council_type=DISCIPLINE&offset=2",
  );
});
