import SwiftUI

/// DÒNG CHẢY (``ui.b_flow``, api 2.55): một lượng chia dần, bề dày dải = giá trị; ``maybe`` = khoản chưa chắc, không cộng vào gốc. Cùng phép xếp với web `lib/flow.ts`.
struct FlowBlock: Decodable {
    struct Node: Decodable, Identifiable {
        let key, label: String
        let value: Double
        let parent, tone, note: String
        let cta: String?
        let action: ActionSpec?
        let ask: String?
        let open: CardPage.Open?
        var id: String { key }
    }
    let title, unit: String
    let nodes, maybe: [Node]

    func show(_ v: Double) -> String { unit == "vnd" ? Fmt.compactMoney(v).replacingOccurrences(of: " tr", with: " triệu") : Fmt.number(v) }
}

/// Chỗ của từng nhánh. Khổ hẹp chỉ vẽ một tầng; nhánh mỏng không đủ chỗ cho chữ trong dải thì phần con thành một câu.
struct FlowPlan {
    struct Place: Identifiable {
        let node: FlowBlock.Node
        var from: CGFloat
        let y, h, mid: CGFloat
        var kids: [Place] = []
        var id: String { node.key }
    }
    let root: FlowBlock.Node
    let top, body, height: CGFloat
    let places: [Place]

    private static let gap: CGFloat = 18, kidGap: CGFloat = 26, text: CGFloat = 46, textWithLink: CGFloat = 92, kidText: CGFloat = 42, split: CGFloat = 56

    init?(_ nodes: [FlowBlock.Node], narrow: Bool) {
        guard let root = nodes.first(where: { $0.parent.isEmpty }), root.value > 0 else { return nil }
        let body: CGFloat = narrow ? 205 : 245
        let thick = { (n: FlowBlock.Node) in max(3, CGFloat(n.value / root.value) * body) }
        let kids = { (key: String) in nodes.filter { $0.parent == key && $0.value > 0 } }
        var at: CGFloat = 0
        var places: [Place] = []
        for node in kids(root.key) {
            let h = thick(node)
            var kidAt = at, kidFrom: CGFloat = 0
            var under: [Place] = []
            for kid in narrow || h < Self.split ? [] : kids(node.key) {
                let kh = thick(kid), slot = max(kh, Self.kidText)
                under.append(Place(node: kid, from: kidFrom, y: kidAt + (slot - kh) / 2, h: kh, mid: kidAt + slot / 2))
                kidAt += slot + Self.kidGap
                kidFrom += kh
            }
            let slot = max(h, narrow && node.cta != nil ? Self.textWithLink : Self.text, under.isEmpty ? 0 : kidAt - Self.kidGap - at)
            let y = at + (slot - h) / 2
            for i in under.indices { under[i].from += y }
            places.append(Place(node: node, from: 0, y: y, h: h, mid: at + slot / 2, kids: under))
            at += slot + Self.gap
        }
        let height = max(at - Self.gap, body), top = (height - body) / 2
        var from = top
        for i in places.indices { places[i].from = from; from += places[i].h }
        self.root = root; self.body = body; self.height = height; self.top = top; self.places = places
    }
}

struct FlowView: View {
    let flow: FlowBlock
    let run: (FlowBlock.Node) -> Void
    @State private var width: CGFloat = 0

    private var narrow: Bool { width < 620 }
    private var x1: CGFloat { narrow ? 88 : (width * 0.225).rounded() }
    private var x2: CGFloat { narrow ? 146 : (width * 0.49).rounded() }
    private var x3: CGFloat { (width * 0.665).rounded() }
    private var textX: CGFloat { x2 + (narrow ? 12 : 18) }

    private static let rootColor = Color.accent.mix(with: .white, by: 0.12), deep = Color.accent.mix(with: .black, by: 0.1)

    private func end(_ tone: String) -> Color {
        switch tone {
        case "warn": .warn
        case "bad": .bad
        case "muted": Color.accent.mix(with: .surface, by: 0.7)
        default: Self.deep
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            if width > 0, let plan = FlowPlan(flow.nodes, narrow: narrow) {
                diagram(plan).frame(height: plan.height)
                ForEach(flow.maybe) { maybe($0) }
            }
        }
        .frame(maxWidth: .infinity, minHeight: 1, alignment: .leading)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(flow.title)
    }

    private func diagram(_ plan: FlowPlan) -> some View {
        ZStack(alignment: .topLeading) {
            Canvas { ctx, _ in
                let trunk = UnevenRoundedRectangle(topLeadingRadius: 16, bottomLeadingRadius: 16)
                    .path(in: CGRect(x: 0, y: plan.top, width: x1, height: plan.body))
                ctx.fill(trunk, with: .color(Self.rootColor))
                for p in plan.places {
                    ribbon(ctx, p, x1, x2, from: Self.rootColor, to: p.kids.isEmpty ? end(p.node.tone) : Self.deep)
                    for k in p.kids { ribbon(ctx, k, x2, x3, from: Self.deep, to: end(k.node.tone)) }
                }
            }
            .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(plan.root.label).font(narrow ? .t12m : .t14m)
                Text(flow.show(plan.root.value)).font(.system(size: narrow ? 18 : 30, weight: .semibold)).monospacedDigit().minimumScaleFactor(0.7)
                if !narrow, !plan.root.note.isEmpty { Text(plan.root.note).font(.t12).opacity(0.85) }
            }
            .foregroundStyle(.white)
            .frame(width: x1 - (narrow ? 14 : 28), height: plan.body, alignment: .leading)
            .offset(x: narrow ? 10 : 20, y: plan.top)
            ForEach(plan.places) { p in
                if p.kids.isEmpty {
                    side(p.node, title: "\(flow.show(p.node.value)) \(lower(p.node.label))", note: p.node.note.isEmpty ? parts(of: p.node) : p.node.note)
                        .modifier(CenteredAt(x: textX, y: p.mid, width: width - textX))
                } else {
                    VStack(alignment: .trailing, spacing: 0) {
                        Text(p.node.label).font(.t12m)
                        Text(flow.show(p.node.value)).font(.t16).monospacedDigit()
                    }
                    .foregroundStyle(.white)
                    .frame(width: x2 - x1 - 12, height: p.h, alignment: .trailing)
                    .offset(x: x1, y: p.y)
                    ForEach(p.kids) { k in
                        VStack(alignment: .leading, spacing: 0) {
                            Text("\(k.node.label) \(flow.show(k.node.value))").font(.t16)
                            if !k.node.note.isEmpty { Text(k.node.note).font(.t14).foregroundStyle(.secondary) }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .modifier(CenteredAt(x: x3 + 14, y: k.mid, width: width - x3 - 14))
                    }
                }
            }
        }
    }

    private func ribbon(_ ctx: GraphicsContext, _ p: FlowPlan.Place, _ a: CGFloat, _ b: CGFloat, from: Color, to: Color) {
        let m = (a + b) / 2, l = a - 0.5   // gối nửa điểm vào nhánh trước để không hở vạch
        var path = Path()
        path.move(to: CGPoint(x: l, y: p.from))
        path.addCurve(to: CGPoint(x: b, y: p.y), control1: CGPoint(x: m, y: p.from), control2: CGPoint(x: m, y: p.y))
        path.addLine(to: CGPoint(x: b, y: p.y + p.h))
        path.addCurve(to: CGPoint(x: l, y: p.from + p.h), control1: CGPoint(x: m, y: p.y + p.h), control2: CGPoint(x: m, y: p.from + p.h))
        path.closeSubpath()
        ctx.fill(path, with: .linearGradient(Gradient(colors: [from, to]), startPoint: CGPoint(x: a, y: 0), endPoint: CGPoint(x: b, y: 0)))
    }

    private func side(_ node: FlowBlock.Node, title: String, note: String) -> some View {
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.t16).foregroundStyle(node.tone == "bad" ? Color.bad : .primary)
                if !note.isEmpty { Text(note).font(.t14).foregroundStyle(.secondary) }
                if narrow, let cta = node.cta { Button(cta) { run(node) }.buttonStyle(.plain).font(.t14m).foregroundStyle(Color.accent) }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if !narrow, let cta = node.cta { Button(cta) { run(node) }.buttonStyle(.borderedProminent) }
        }
    }

    private func maybe(_ node: FlowBlock.Node) -> some View {
        HStack(spacing: textX - x2) {
            Text(node.label).font(.t14m).foregroundStyle(.secondary)
                .padding(.horizontal, narrow ? 10 : 20).padding(.vertical, 8)
                .frame(width: x2, alignment: .leading).frame(minHeight: 40)
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.accent.opacity(0.04)))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(Color.accent.opacity(0.4), style: StrokeStyle(lineWidth: 2, dash: [2, 4])))
            side(node, title: "Thêm \(flow.show(node.value)) nếu xong", note: node.note)
        }
    }

    private func parts(of node: FlowBlock.Node) -> String {
        let s = flow.nodes.filter { $0.parent == node.key }.map { "\(lower($0.label)) \(flow.show($0.value))" }.joined(separator: ", ")
        return s.prefix(1).uppercased() + s.dropFirst()
    }

    private func lower(_ s: String) -> String { s.prefix(1).lowercased() + s.dropFirst() }
}

/// Đặt khung chữ sao cho GIỮA khung nằm đúng mốc ``y`` của nhánh, dù chữ một hay ba dòng.
private struct CenteredAt: ViewModifier {
    let x, y, width: CGFloat
    func body(content: Content) -> some View {
        content.frame(width: max(0, width)).fixedSize(horizontal: false, vertical: true)
            .alignmentGuide(.top) { $0[VerticalAlignment.center] - y }
            .offset(x: x)
    }
}
