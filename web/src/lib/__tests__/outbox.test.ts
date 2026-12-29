import { describe, expect, it, vi } from "vitest";
import { coalesce } from "../coalesce";
import { createOutbox, type Outgoing } from "../outbox";

const tin = (key: string, body = key, subject = "a") => ({ key, subject, input: { body }, file: null, original: false, body, reply: null, at: "2026-12-29T04:00:00Z" });

describe("hàng gửi tin", () => {
  it("hiện ngay khi bấm gửi, gửi lên đúng thứ tự dù tin trước chậm", async () => {
    const order: string[] = [];
    let release = () => {};
    const slow = new Promise<void>((r) => (release = r));
    const box = createOutbox(async (x) => {
      if (x.key === "1") await slow;
      order.push(x.key);
      return Number(x.key);
    });
    const one = box.send(tin("1"));
    const two = box.send(tin("2"));
    expect(box.snapshot().map((x) => x.key)).toEqual(["1", "2"]);
    release();
    await Promise.all([one, two]);
    expect(order).toEqual(["1", "2"]);
    expect(box.snapshot().map((x) => x.messageId)).toEqual([1, 2]);
  });

  it("cuộc trò chuyện khác không phải chờ", async () => {
    const box = createOutbox((x) => (x.subject === "a" ? new Promise<number>(() => {}) : Promise.resolve(9)));
    void box.send(tin("1"));
    expect(await box.send(tin("2", "2", "b"))).toBeNull();
  });

  it("gửi hỏng thì tin ở lại, gửi lại dùng đúng khoá cũ", async () => {
    const keys: string[] = [];
    let ok = false;
    const box = createOutbox(async (x) => {
      keys.push(x.key);
      if (!ok) throw new Error("Mất mạng");
      return 5;
    });
    expect(await box.send(tin("k"))).toBe("Mất mạng");
    expect(box.snapshot()[0]).toMatchObject({ body: "k", error: "Mất mạng", messageId: null });
    ok = true;
    expect(await box.retry("k")).toBeNull();
    expect(keys).toEqual(["k", "k"]);
    expect(box.snapshot()[0]).toMatchObject({ error: null, messageId: 5 });
  });

  it("tin hỏng không chặn tin sau; luồng đọc lại chỉ dọn tin đã có trong đó", async () => {
    const box = createOutbox(async (x: Outgoing) => {
      if (x.key === "1") throw new Error("hỏng");
      return Number(x.key);
    });
    await Promise.all([box.send(tin("1")), box.send(tin("2")), box.send(tin("3")), box.send(tin("4", "4", "b"))]);
    box.settle("a", 2);
    expect(box.snapshot().map((x) => x.key)).toEqual(["1", "3", "4"]);
    box.drop("1");
    expect(box.snapshot().map((x) => x.key)).toEqual(["3", "4"]);
  });
});

describe("gộp lần đọc lại", () => {
  it("nhiều tín hiệu sát nhau thành một lần; tín hiệu tới giữa chừng thành đúng một lần nữa", async () => {
    vi.useFakeTimers();
    let release = () => {};
    const fn = vi.fn(() => new Promise<void>((r) => (release = r)));
    const go = coalesce(fn, 60);
    go(); go(); go();
    await vi.advanceTimersByTimeAsync(60);
    expect(fn).toHaveBeenCalledTimes(1);
    go(); go();
    await vi.advanceTimersByTimeAsync(200);
    expect(fn).toHaveBeenCalledTimes(1);
    release();
    await vi.advanceTimersByTimeAsync(60);
    expect(fn).toHaveBeenCalledTimes(2);
    release();
    await vi.advanceTimersByTimeAsync(500);
    expect(fn).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });
});
