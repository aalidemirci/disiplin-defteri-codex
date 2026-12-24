import { describe, expect, it } from "vitest";

import { ApiError } from "../../lib/api";
import { asMessage } from "./formHelpers";

describe("asMessage", () => {
  it("alan hatasının nedenini genel iletiye ekler", () => {
    const err = new ApiError(400, "validation_error", "Gönderilen veride hatalar var.", {
      suspension_days: ["Kısa süreli uzaklaştırma 1-5 gün olmalıdır (md. 164/2)."],
    });
    expect(asMessage(err, "x")).toBe(
      "Gönderilen veride hatalar var. Kısa süreli uzaklaştırma 1-5 gün olmalıdır (md. 164/2).",
    );
  });

  it("alan bilgisi yoksa iletiyi değiştirmez", () => {
    expect(asMessage(new ApiError(400, "validation_error", "Olmaz."), "x")).toBe("Olmaz.");
    expect(asMessage(null, "Yedek")).toBe("Yedek");
  });
});
