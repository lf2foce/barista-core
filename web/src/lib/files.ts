/** Tên tệp tải về do khung của gói đề nghị: giữ chữ tiếng Việt và dấu cách, bỏ đường dẫn, ký tự điều khiển và ký tự hệ điều hành cấm; dài quá thì cắt phần tên, giữ đuôi. */
export function cleanFilename(raw: string): string {
  const name = raw.normalize("NFC").replace(/[^\p{L}\p{N}\p{M}._\-() ]/gu, "_").replace(/\s+/g, " ").trim().replace(/^\.+/, "");
  const ext = /\.[A-Za-z0-9]{1,8}$/.exec(name)?.[0] ?? "";
  return name ? name.slice(0, name.length - ext.length).slice(0, 120 - ext.length).trimEnd() + ext : "barista-file";
}
