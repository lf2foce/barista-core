/**
 * Gộp nhiều lần gọi sát nhau thành MỘT lần chạy (một tin mới kéo theo vài tín hiệu cùng lúc). Đang chạy mà có gọi thêm ⇒ chạy đúng một lần nữa khi xong:
 * không bỏ sót thay đổi tới sau, không có hai lần đọc chồng nhau trả về ngược thứ tự.
 */
export function coalesce(fn: () => Promise<unknown>, waitMs = 60): () => void {
  let timer: ReturnType<typeof setTimeout> | null = null;
  let running = false;
  let again = false;
  const start = () => {
    timer = setTimeout(async () => {
      timer = null;
      running = true;
      try {
        await fn();
      } catch {
        /* hàm được gộp tự báo lỗi của nó */
      } finally {
        running = false;
        if (again) {
          again = false;
          start();
        }
      }
    }, waitMs);
  };
  return () => {
    if (running) again = true;
    else if (timer === null) start();
  };
}
