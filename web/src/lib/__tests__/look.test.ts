import { describe, expect, it } from "vitest";
import { contrast, lookOf } from "../look";

const FILES = { paper: "#ffffff", ink: "#17163a", accent: "#3d3ae0", wash: ["#d9d6ff", "#ffd6e2", "#ffe9d2"] };

describe("lookOf", () => {
  it("mặc theo màu của khung", () => {
    const l = lookOf(FILES);
    expect(l?.vars["--primary"]).toBe("#3d3ae0");
    expect(l?.vars["--primary-foreground"]).toBe("#ffffff");
    expect(l?.wash).toBe("linear-gradient(120deg, #d9d6ff, #ffd6e2, #ffe9d2)");
    expect(l?.dark).toBe(false);
  });
  it("nền tối, nút sáng thì chữ trên nút tối", () => {
    const l = lookOf({ paper: "#23232e", ink: "#f0effa", accent: "#9d9bff" });
    expect([l?.dark, l?.vars["--primary-foreground"]]).toEqual([true, "#111111"]);
  });
  it("màu lạ hoặc khó đọc thì không mặc", () => {
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21);
    for (const raw of [null, "đỏ", {}, { paper: "#ffffff", ink: "#dddddd" }, { paper: "url(https://a.example)", ink: "#000000" }]) expect(lookOf(raw)).toBeNull();
    const l = lookOf({ ...FILES, accent: "#fff8f0", wash: ["#17163a", "red;}"] });
    expect([l?.vars["--primary"], l?.wash]).toEqual([undefined, ""]);
  });
});
