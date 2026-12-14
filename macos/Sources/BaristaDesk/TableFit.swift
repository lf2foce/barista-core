#if os(macOS)
import AppKit
import SwiftUI

/// MỘT màn chỉ có MỘT vùng cuộn dọc. ``Table`` của Mac luôn tự cuộn (NSScrollView) ⇒ đặt nó trong màn cuộn được thì ta cho bảng cao ĐÚNG BẰNG số dòng
/// (đo ở NSTableView) và chuyển thao tác lăn DỌC ra vùng cuộn ngoài. Lăn ngang vẫn thuộc bảng (bảng nhiều cột).
struct TableFit: NSViewRepresentable {
    @Binding var height: CGFloat

    func makeNSView(context: Context) -> Probe { Probe() }

    func updateNSView(_ view: Probe, context: Context) {
        view.report = { h in if abs(h - height) > 0.5 { height = h } }
        view.measureSoon()
    }

    final class Probe: NSView {
        var report: (CGFloat) -> Void = { _ in }
        private var monitor: Any?
        private weak var table: NSTableView?
        private var watcher: NSObjectProtocol?

        override func hitTest(_ point: NSPoint) -> NSView? { nil }   // chỉ đo, không chắn chuột

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            if let monitor { NSEvent.removeMonitor(monitor); self.monitor = nil }
            guard window != nil else { return }
            monitor = NSEvent.addLocalMonitorForEvents(matching: .scrollWheel) { [weak self] event in
                guard let self, event.window === self.window, abs(event.scrollingDeltaY) > abs(event.scrollingDeltaX),
                      self.bounds.contains(self.convert(event.locationInWindow, from: nil)),
                      let outer = self.table?.enclosingScrollView?.enclosingScrollView else { return event }
                outer.scrollWheel(with: event)
                return nil
            }
            measureSoon()
        }

        override func layout() {
            super.layout()
            measureSoon()
        }

        func measureSoon() { DispatchQueue.main.async { [weak self] in self?.measure() } }

        private func measure() {
            guard window != nil, let found = table ?? findTable() else { return }
            if table !== found {
                table = found
                found.postsFrameChangedNotifications = true
                if let watcher { NotificationCenter.default.removeObserver(watcher) }
                watcher = NotificationCenter.default.addObserver(forName: NSView.frameDidChangeNotification, object: found, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.measureSoon() }
                }
            }
            found.enclosingScrollView?.hasVerticalScroller = false   // cả màn cuộn — bảng không vẽ thanh cuộn dọc của riêng nó
            let rows = found.numberOfRows
            guard rows > 0 else { return }
            let scroller: CGFloat = NSScroller.preferredScrollerStyle == .legacy ? 16 : 0
            report(found.rect(ofRow: rows - 1).maxY + (found.headerView?.frame.height ?? 0) + scroller + 4)
        }

        /// Bảng nằm ĐÚNG chỗ của dấu đo (cùng khung trên cửa sổ) — không vớ nhầm bảng khác trên cùng màn.
        private func findTable() -> NSTableView? {
            let mine = convert(bounds, to: nil)
            var node: NSView? = superview
            while let here = node {
                if let hit = Self.tables(in: here).first(where: { t in
                    guard let s = t.enclosingScrollView else { return false }
                    let r = s.convert(s.bounds, to: nil)
                    return abs(r.minX - mine.minX) < 4 && abs(r.maxY - mine.maxY) < 4 && abs(r.width - mine.width) < 8
                }) { return hit }
                node = here.superview
            }
            return nil
        }

        private static func tables(in view: NSView) -> [NSTableView] {
            if let t = view as? NSTableView { return [t] }
            return view.subviews.flatMap { tables(in: $0) }
        }
    }
}
#endif
