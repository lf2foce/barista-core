import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  devIndicators: false,
  // khung của gói (và app do AI viết) không tự chuyển sang trang ngoài được — đường duy nhất mà luật ghi trong khung không chặn (http_api._sealed_frame).
  // Nút đăng nhập Google tự vẽ trong khung của Google ⇒ phải cho đúng đường dẫn đó, thiếu là không ai đăng nhập được.
  headers: async () => [{ source: "/((?!api/).*)", headers: [{ key: "Content-Security-Policy", value: "frame-src 'self' blob: https://accounts.google.com/gsi/" }] }],
  // dev: bản cài thứ hai mở bằng 127.0.0.1 (cookie tách khỏi localhost của bản chính — runbook 01); Next dev mặc định chặn tài nguyên dev từ host khác
  allowedDevOrigins: ["127.0.0.1"],
  // bản cài thứ hai chạy song song ở máy dev (môi trường kế toán — runbook 01): thư mục build riêng, không giẫm .next của bản chính
  ...(process.env.BARISTA_DIST_DIR ? { distDir: process.env.BARISTA_DIST_DIR } : {}),
  // ảnh Docker (deploy/web.Dockerfile): server.js + node_modules tối thiểu; chạy dev không đổi
  ...(process.env.BARISTA_STANDALONE ? { output: "standalone" as const } : {}),
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
