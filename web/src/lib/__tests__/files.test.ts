import { describe, expect, it } from "vitest";
import { cleanFilename } from "../files";

describe("cleanFilename", () => {
  it("giữ chữ có dấu, bỏ ký tự không hợp lệ", () => {
    expect(cleanFilename("Đề xuất hợp tác (bản 2).docx")).toBe("Đề xuất hợp tác (bản 2).docx");
    expect(cleanFilename("../../etc/passwd")).toBe("_.._etc_passwd");
    expect(cleanFilename("a:b*c?.pdf")).toBe("a_b_c_.pdf");
    expect(cleanFilename("  ")).toBe("barista-file");
  });
  it("tên dài: cắt tên, giữ đuôi", () => {
    const out = cleanFilename("á".repeat(300) + ".pptx");
    expect(out).toHaveLength(120);
    expect(out.endsWith(".pptx")).toBe(true);
  });
});
