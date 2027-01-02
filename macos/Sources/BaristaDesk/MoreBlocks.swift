import AVFoundation
import SwiftUI
import UniformTypeIdentifiers

// Các khối nhỏ còn lại của thẻ: chọn một mức (``ui.b_picker``), bản chạy thử (``ui.b_brief``), đoạn nghe, ô mô tả, tệp của hồ sơ.

struct PickerBlock: Decodable {
    struct Item: Decodable, Identifiable {
        let key, title, text: String
        let facts: [String]?
        let action: ActionSpec?
        var id: String { key }
    }
    let title: String
    let items: [Item]
    let current, custom, note, pending: String
}

/// Chọn MỘT mức đặt sẵn: máy chủ nói mức nào đang áp và phiếu nào đang chờ; bấm = chạy lệnh của mức đó bằng quyền người bấm.
struct PickerBlockView: View {
    let block: PickerBlock
    let onChanged: () -> Void
    @Environment(Desk.self) private var desk: Desk?
    @State private var busy: String?

    var body: some View {
        let active = block.items.first { $0.key == block.current }
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 8) {
                Text(block.title).font(.t16)
                Pill(text: active?.title ?? block.custom, tone: active == nil ? .warn : .ok)
            }
            if !block.pending.isEmpty { Label(block.pending, systemImage: "clock").font(.t12).foregroundStyle(Color.warn) }
            ForEach(block.items) { item in row(item) }
            if !block.note.isEmpty { Text(block.note).font(.t12).foregroundStyle(.secondary) }
        }
    }

    private func row(_ item: PickerBlock.Item) -> some View {
        let on = item.key == block.current
        return Button { if !on { Task { await pick(item) } } } label: {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: on ? "checkmark.circle.fill" : "circle").font(.system(size: 20)).foregroundStyle(on ? Color.accent : .secondary)
                VStack(alignment: .leading, spacing: 4) {
                    Text(item.title).font(.t14m)
                    Text(item.text).font(.t12).foregroundStyle(.secondary)
                    ForEach(item.facts ?? [], id: \.self) { Text("· \($0)").font(.t12).foregroundStyle(.secondary) }
                }
                Spacer(minLength: 0)
                if busy == item.key { ProgressView().controlSize(.small) }
            }
            .multilineTextAlignment(.leading)
            .padding(14)
            .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(on ? Color.accent.opacity(0.08) : Color.surface2))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(item.action == nil || busy != nil)
        .accessibilityAddTraits(on ? .isSelected : [])
    }

    private func pick(_ item: PickerBlock.Item) async {
        guard let action = item.action, let desk else { return }
        busy = item.key
        defer { busy = nil }
        do {
            let r = try await desk.api.command(action.command, action.preset, key: UUID().uuidString)
            switch r.status {
            case "ok": desk.show(r.summary ?? "Đã đổi"); onChanged()
            case "pending_approval": desk.show("Đã gửi duyệt"); onChanged()
            default: desk.show(r.error.isEmpty ? "Không đổi được" : r.error, isError: true)
            }
        } catch { desk.show(error.localizedDescription, isError: true) }
    }
}

/// BẢN CHẠY THỬ của một việc chờ duyệt: hồ sơ nào, cũ thành mới, vì sao, đảo lại được không.
struct BriefBlock: Decodable {
    struct Subject: Decodable { let label: String; let open: CardPage.Open? }
    struct Change: Decodable, Hashable { let label: String; let before, after: String? }
    struct Undo: Decodable { let ok: Bool?; let how: String? }
    let title, reason: String?
    let subject: Subject?
    let changes: [Change]?
    let reversible: Undo?
}

struct BriefView: View {
    let brief: BriefBlock
    let open: (CardPage.Open, String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if let t = brief.title, !t.isEmpty { Text(t).font(.t16) }
            if let s = brief.subject {
                if let o = s.open { Button(s.label) { open(o, s.label) }.buttonStyle(.plain).font(.t14m).foregroundStyle(Color.accent) } else { Text(s.label).font(.t14m) }
            }
            ForEach(brief.changes ?? [], id: \.self) { c in
                VStack(alignment: .leading, spacing: 2) {
                    Text(c.label).font(.t12).foregroundStyle(.secondary)
                    HStack(alignment: .firstTextBaseline, spacing: 6) {
                        if let b = c.before, !b.isEmpty {
                            Text(b).strikethrough().foregroundStyle(.secondary)
                            Image(systemName: "arrow.right").font(.system(size: 11)).foregroundStyle(.tertiary)
                        }
                        Text(c.after?.isEmpty == false ? c.after! : "(bỏ trống)").fontWeight(.medium)
                    }
                    .font(.t14)
                }
            }
            if let why = brief.reason, !why.isEmpty { Text(why).font(.t14).foregroundStyle(.secondary) }
            if let how = brief.reversible?.how, !how.isEmpty {
                Label(how, systemImage: brief.reversible?.ok == false ? "exclamationmark.triangle" : "arrow.uturn.backward")
                    .font(.t12).foregroundStyle(brief.reversible?.ok == false ? Color.warn : .secondary)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.surface2))
    }
}

/// Đoạn nghe (bản ghi cuộc gọi): chỉ đường của chính core, tải khi bấm nghe lần đầu.
struct AudioBlock: Decodable {
    let title: String?
    let src: String
    let duration_s: Double?
}

struct AudioBlockView: View {
    let block: AudioBlock
    @Environment(Desk.self) private var desk: Desk?
    @State private var player: AVAudioPlayer?
    @State private var loading = false
    @State private var playing = false
    @State private var at: Double = 0

    private var length: Double { player?.duration ?? block.duration_s ?? 0 }

    var body: some View {
        HStack(spacing: 12) {
            Button { Task { await toggle() } } label: {
                Group { if loading { ProgressView().controlSize(.small) } else { Image(systemName: playing ? "pause.fill" : "play.fill") } }
                    .frame(width: 40, height: 40).background(Circle().fill(Color.accent.opacity(0.14))).foregroundStyle(Color.accent)
            }
            .buttonStyle(.plain).disabled(loading)
            .accessibilityLabel(playing ? "Dừng" : "Nghe")
            VStack(alignment: .leading, spacing: 4) {
                if let t = block.title, !t.isEmpty { Text(t).font(.t14m) }
                Slider(value: Binding(get: { at }, set: { at = $0; player?.currentTime = $0 }), in: 0...max(length, 1)).disabled(player == nil)
                    .accessibilityLabel("Vị trí đang nghe")
            }
            Text(clock(playing || at > 0 ? at : length)).font(.t12).monospacedDigit().foregroundStyle(.secondary)
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.surface2))
        .task(id: playing) {
            while playing, !Task.isCancelled {
                at = player?.currentTime ?? 0
                if player?.isPlaying != true { playing = false; if at >= length - 0.5 { at = 0 } }
                try? await Task.sleep(for: .milliseconds(250))
            }
        }
        .onDisappear { player?.stop() }
    }

    private func toggle() async {
        if playing { player?.pause(); playing = false; return }
        if player == nil {
            guard let desk else { return }
            loading = true
            defer { loading = false }
            do {
                let data = try await desk.api.download(block.src)
                #if os(iOS)
                try AVAudioSession.sharedInstance().setCategory(.playback)
                try AVAudioSession.sharedInstance().setActive(true)
                #endif
                player = try AVAudioPlayer(data: data)
            } catch { desk.show("Không mở được đoạn nghe này", isError: true); return }
        }
        playing = player?.play() == true
    }

    private func clock(_ s: Double) -> String { String(format: "%d:%02d", Int(s) / 60, Int(s) % 60) }
}

/// Ô mô tả mở trình tạo app, kèm gợi ý bấm được.
struct PromptBlock: Decodable {
    let mode, title, placeholder: String
    let submit, note: String?
    let ideas: [String]?
    let off: Bool?
}

struct PromptBlockView: View {
    let block: PromptBlock
    @Environment(Desk.self) private var desk: Desk?
    @State private var text = ""

    private var ready: Bool { text.trimmingCharacters(in: .whitespacesAndNewlines).count >= 2 && block.off != true }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !block.title.isEmpty { Text(block.title).font(.t20) }
            WriteBox(text: $text, placeholder: block.placeholder, ready: ready, send: block.submit ?? "Gửi", submit: submit)
            if let n = block.note, !n.isEmpty { Text(n).font(.t12).foregroundStyle(.secondary) }
            ForEach(block.ideas ?? [], id: \.self) { idea in
                Button { text = idea } label: {
                    HStack { Text(idea).font(.t14).multilineTextAlignment(.leading); Spacer(minLength: 8); Image(systemName: "arrow.up.left").foregroundStyle(.tertiary) }
                        .padding(14).background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.surface2)).contentShape(Rectangle())
                }
                .buttonStyle(.plain).disabled(block.off == true)
            }
        }
    }

    private func submit() {
        let brief = text.trimmingCharacters(in: .whitespacesAndNewlines)
        text = ""
        if block.mode == "builder" { desk?.openBuilder(prompt: brief) } else { desk?.send(brief) }
    }
}

/// Ô viết nhiều dòng với nút gửi tròn ở góc: dùng chung cho ô mô tả app, soạn văn bản, soạn ấn phẩm.
struct WriteBox: View {
    @Binding var text: String
    let placeholder: String
    let ready: Bool
    var send = "Gửi"
    var lines: ClosedRange<Int> = 3...8
    var busy = false
    let submit: () -> Void

    var body: some View {
        HStack(alignment: .bottom, spacing: 8) {
            TextField(placeholder, text: $text, axis: .vertical).textFieldStyle(.plain).font(.t16).fontWeight(.regular).lineLimit(lines)
            Button(action: submit) {
                Group { if busy { ProgressView().controlSize(.small) } else { Image(systemName: "arrow.up").font(.system(size: 15, weight: .bold)) } }
                    .frame(width: 34, height: 34)
                    .background(Circle().fill(ready && !busy ? Color.accent : Color.primary.opacity(0.1)))
                    .foregroundStyle(ready && !busy ? Color.white : .secondary)
            }
            .buttonStyle(.plain).disabled(!ready || busy).accessibilityLabel(send)
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Color.surface2))
    }
}

/// Chỗ gắn tệp của một hồ sơ (ADR 0249): danh sách tệp kèm nút "Thêm tệp". Quyền, cỡ, loại tệp do máy chủ kiểm.
struct ListAttach: Decodable, Hashable {
    let subject_kind, subject_id, path: String
    let subject_title: String?
    let labels: [String]?
}

struct AttachFilesButton: View {
    let attach: ListAttach
    let onChanged: () -> Void
    @Environment(Desk.self) private var desk: Desk?
    @State private var label = ""
    @State private var sending = false

    var body: some View {
        HStack(spacing: 12) {
            if let labels = attach.labels, !labels.isEmpty {
                Picker("Loại tệp", selection: $label) { Text("Không ghi loại").tag(""); ForEach(labels, id: \.self) { Text($0).tag($0) } }.labelsHidden().fixedSize()
            }
            AttachButton(types: [.item], onPick: { data, name in Task { await send(data, name) } }, onError: { desk?.show($0, isError: true) }, limit: 5) {
                Label(sending ? "Đang gắn…" : "Thêm tệp", systemImage: "plus")
            }
            .buttonStyle(.bordered).disabled(sending)
        }
    }

    private func send(_ data: Data, _ name: String) async {
        guard let desk else { return }
        sending = true
        defer { sending = false }
        do {
            let r = try await desk.api.attachFile(attach.path, data: data, filename: name, fields: ["subject_kind": attach.subject_kind, "subject_id": attach.subject_id, "label": label])
            guard r.status == "ok" else { desk.show(r.error.isEmpty ? "Không gắn được \(name)" : r.error, isError: true); return }
            desk.show("Đã gắn \(name)")
            onChanged()
        } catch { desk.show(error.localizedDescription, isError: true) }
    }
}
