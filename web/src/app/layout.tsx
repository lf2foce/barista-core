import { ViewportFix } from "@/components/viewport-fix";
import type { Metadata, Viewport } from "next";
import { Inter } from "next/font/google";
import { CallProvider } from "@/components/call/call-provider";
import "./globals.css";

// Máy Apple dùng San Francisco có sẵn (như app iPhone / Mac); máy khác dùng Inter, dáng gần giống và đủ dấu tiếng Việt (thứ tự ở --font-sans, globals.css).
// Không tải trước: máy Apple không cần tệp này. Trục opsz: chữ lớn tự khít lại như San Francisco, nên kiểu chữ không đặt letter-spacing âm cho chữ lớn.
const font = Inter({
  variable: "--font-inter",
  subsets: ["vietnamese", "latin"],
  axes: ["opsz"],
  display: "swap",
  preload: false,
});

export const metadata: Metadata = {
  title: "Barista",
  description: "Barista giúp đội ngũ quản lý công việc, tài liệu và quy trình cùng trợ lý AI.",
};

export const viewport: Viewport = {
  // bàn phím bật ⇒ Chrome Android co NỘI DUNG (không phủ lên ô nhập); iOS Safari không hỗ trợ ⇒ ViewportFix lo. Không đặt maximumScale: vẫn phóng to tay được
  interactiveWidget: "resizes-content",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f2f2f7" },
    { media: "(prefers-color-scheme: dark)", color: "#000000" },
  ],
};

// Đặt lớp .dark trước khi vẽ để không nháy sáng → tối. "barista-theme": light | dark | (trống = theo hệ thống).
const themeScript = `(function(){try{var t=localStorage.getItem('barista-theme');var d=t==='dark'||(t!=='light'&&window.matchMedia('(prefers-color-scheme: dark)').matches);document.documentElement.classList.toggle('dark',d);}catch(e){}})();`;

// Mở bằng địa chỉ có kèm mật khẩu cổng (https://user:pass@host — cách vào khi trình duyệt không hiện hộp thoại basic auth) ⇒ Chrome CẤM fetch
// đường dẫn tương đối ("Request cannot be constructed from a URL that includes credentials") ⇒ app báo "không kết nối được core". Bỏ phần user:pass
// khỏi địa chỉ NGAY trước khi vẽ: trình duyệt đã nhớ mật khẩu cổng cho trang này nên vào thẳng (11/11/2026). Trình duyệt nhúng (VS Code) có thể
// không cho đổi địa chỉ ⇒ thêm lớp đỡ: fetch tới đường dẫn tương đối được gắn vào location.origin (KHÔNG bao giờ chứa user:pass) — chỉ khi địa chỉ có mật khẩu.
const cleanUrlScript = `(function(){try{var l=window.location;if(l.username||l.password){var f=window.fetch;window.fetch=function(i,o){if(typeof i==='string'&&i.charAt(0)==='/'&&i.charAt(1)!=='/'){i=l.origin+i;}return f.call(this,i,o);};l.replace(l.protocol+'//'+l.host+l.pathname+l.search+l.hash);}}catch(e){}})();`;

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="vi" className={`${font.variable} h-full`} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: cleanUrlScript }} />
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="h-full">
        <ViewportFix />
        <CallProvider>{children}</CallProvider>
      </body>
    </html>
  );
}
