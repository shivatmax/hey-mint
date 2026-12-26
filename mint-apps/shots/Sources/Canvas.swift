// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The picture in the window: where the hand draws. A click on something that is there picks it up; anywhere else it draws something new.

import AppKit

@MainActor
final class Canvas: NSView, NSTextViewDelegate {
    let painter: Painter
    private(set) var sheet: Sheet, tool = Tool.arrow, color = 0, size = 1
    private(set) var picked: Int?
    var onChange: ((Sheet) -> Void)?, onPicked: (() -> Void)?            // the sheet as it was before; another mark, colour or size
    private var before: Sheet?, last = CGPoint.zero, start = CGPoint.zero, grip: Int?, makes = false, moved = false, cutting: CGRect?
    private var field: Writing?, writes: Mark?
    private static let near: CGFloat = 7

    init(_ painter: Painter, _ sheet: Sheet) {
        (self.painter, self.sheet) = (painter, sheet)
        super.init(frame: NSRect(origin: .zero, size: painter.size(sheet)))
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel("The picture")
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.activeInKeyWindow, .mouseMoved, .cursorUpdate, .inVisibleRect], owner: self))
    }
    required init?(coder: NSCoder) { nil }
    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    // --- places: while the picture is being cut, all of it is seen

    private var shown: Sheet { var all = sheet; if tool == .cut { (all.cut, all.ground) = (nil, 0) }; return all }
    private var origin: CGPoint { let kept = painter.kept(shown), margin = painter.margin(shown); return CGPoint(x: kept.minX - margin, y: kept.minY - margin) }
    private func place(_ p: CGPoint) -> CGPoint { CGPoint(x: p.x + origin.x, y: p.y + origin.y) }
    /// In the part that is kept: anything drawn beside it would not be seen.
    private func inside(_ p: CGPoint) -> CGPoint { let room = painter.kept(shown); return CGPoint(x: min(max(p.x, room.minX), room.maxX), y: min(max(p.y, room.minY), room.maxY)) }
    /// What was moved can still be taken hold of: its middle stays in the picture.
    private func hold(_ at: Int) {
        let box = painter.bounds(sheet.marks[at]), middle = CGPoint(x: box.midX, y: box.midY), to = inside(middle)
        if to != middle { sheet.marks[at].move(to.x - middle.x, to.y - middle.y) }
    }
    /// So many points of the screen, in the picture's.
    private func points(_ n: CGFloat) -> CGFloat { n / max(0.02, enclosingScrollView?.magnification ?? 1 / painter.unit) }

    func put(_ next: Sheet) {
        sheet = next
        if let picked, !next.marks.contains(where: { $0.id == picked }) { self.picked = nil }
        fresh()
        onPicked?()
    }
    private func fresh() {
        let size = painter.size(shown)
        if frame.size != size { setFrameSize(size) }
        needsDisplay = true
    }

    // --- drawing

    override func draw(_ dirty: NSRect) {
        guard let context = NSGraphicsContext.current?.cgContext else { return }
        painter.draw(shown, in: context, only: dirty, without: writes?.id)
        if tool == .cut { return drawCut(context) }
        guard let picked, let mark = sheet.marks.first(where: { $0.id == picked }), field == nil else { return }
        context.saveGState()
        context.translateBy(x: -origin.x, y: -origin.y)
        if mark.kind != .arrow {
            context.setStrokeColor(Look.blue.cgColor)
            context.setLineWidth(points(1.5))
            context.setLineDash(phase: 0, lengths: [points(4), points(3)])
            context.stroke(painter.bounds(mark).insetBy(dx: -points(4), dy: -points(4)))
            context.setLineDash(phase: 0, lengths: [])
        }
        for spot in grips(mark) { knob(spot, context) }
        context.restoreGState()
    }
    private func knob(_ p: CGPoint, _ context: CGContext) {
        let r = points(5), place = CGRect(x: p.x - r, y: p.y - r, width: 2 * r, height: 2 * r)
        context.setFillColor(gray: 1, alpha: 1)
        context.fillEllipse(in: place)
        context.setStrokeColor(Look.blue.cgColor)
        context.setLineWidth(points(2))
        context.strokeEllipse(in: place)
    }
    private func drawCut(_ context: CGContext) {
        let cut = cutting ?? sheet.cut ?? painter.whole
        context.saveGState()
        context.setFillColor(gray: 0, alpha: 0.55)
        context.addRect(painter.whole)
        context.addRect(cut)
        context.fillPath(using: .evenOdd)
        context.setStrokeColor(gray: 1, alpha: 0.95)
        context.setLineWidth(points(1.5))
        context.stroke(cut)
        for spot in Canvas.corners(cut) { knob(spot, context) }
        context.restoreGState()
    }
    static func corners(_ box: CGRect) -> [CGPoint] { [CGPoint(x: box.minX, y: box.minY), CGPoint(x: box.maxX, y: box.minY), CGPoint(x: box.maxX, y: box.maxY), CGPoint(x: box.minX, y: box.maxY)] }
    private func grips(_ mark: Mark) -> [CGPoint] {
        switch mark.kind {
        case .arrow: return [mark.from, mark.to]
        case .box, .hide: return Canvas.corners(mark.box)
        default: return []
        }
    }

    // --- the tool, and what is picked

    func pick(_ tool: Tool) {
        settle()
        (self.tool, picked, cutting) = (tool, nil, nil)
        let size = frame.size
        fresh()
        if frame.size != size { (window?.delegate as? Editor)?.fit() }
        window?.invalidateCursorRects(for: self)
        onPicked?()
    }
    func dress(color: Int? = nil, size: Int? = nil) {
        if let color { self.color = color }
        if let size { self.size = size }
        if var mark = writes {
            (mark.color, mark.size) = (self.color, self.size)
            writes = mark
            field?.dress(painter, mark)
            settlePlace()
            return
        }
        guard let picked, let at = sheet.marks.firstIndex(where: { $0.id == picked }), sheet.marks[at].kind != .hide else { return }
        let old = sheet
        (sheet.marks[at].color, sheet.marks[at].size) = (color ?? sheet.marks[at].color, size ?? sheet.marks[at].size)
        if sheet.marks[at].kind == .text { sheet.marks[at] = painter.fitted(sheet.marks[at], in: painter.kept(sheet)) }
        if sheet != old { needsDisplay = true; onChange?(old) }
    }
    func remove() -> Bool {
        guard let picked, field == nil else { return false }
        let old = sheet
        sheet.marks.removeAll { $0.id == picked }
        self.picked = nil
        needsDisplay = true
        onChange?(old)
        return true
    }
    func unpick() -> Bool {
        if field != nil { settle(); return true }
        if tool == .cut { pick(.arrow); return true }
        guard picked != nil else { return false }
        picked = nil
        needsDisplay = true
        return true
    }
    func nudge(_ dx: CGFloat, _ dy: CGFloat) -> Bool {
        guard let picked, field == nil, let at = sheet.marks.firstIndex(where: { $0.id == picked }) else { return false }
        let old = sheet
        sheet.marks[at].move(dx, dy)
        hold(at)
        guard sheet != old else { return true }
        needsDisplay = true
        onChange?(old)
        return true
    }

    // --- the hand

    override func resetCursorRects() { addCursorRect(visibleRect, cursor: tool == .text ? .iBeam : .crosshair) }
    override func mouseMoved(with event: NSEvent) {
        let p = place(convert(event.locationInWindow, from: nil))
        if tool != .cut, field == nil, painter.mark(at: p, sheet, near: points(Canvas.near)) != nil { NSCursor.openHand.set() } else { (tool == .text ? NSCursor.iBeam : .crosshair).set() }
    }
    override func mouseDown(with event: NSEvent) { press(convert(event.locationInWindow, from: nil), twice: event.clickCount == 2) }
    override func mouseDragged(with event: NSEvent) { drag(convert(event.locationInWindow, from: nil), straight: event.modifierFlags.contains(.shift)); autoscroll(with: event) }
    override func mouseUp(with event: NSEvent) { release() }

    func press(_ at: CGPoint, twice: Bool = false) {
        let p = place(at), near = points(Canvas.near)
        if field != nil { settle(); window?.makeFirstResponder(self) }
        (before, start, last, grip, makes, moved) = (sheet, p, p, nil, false, false)
        if tool == .cut {
            let cut = sheet.cut ?? painter.whole
            grip = Canvas.corners(cut).firstIndex { hypot($0.x - p.x, $0.y - p.y) <= near * 1.6 }
            cutting = cut
            return
        }
        if let picked, let mark = sheet.marks.first(where: { $0.id == picked }), let at = grips(mark).firstIndex(where: { hypot($0.x - p.x, $0.y - p.y) <= near * 1.4 }) { grip = at; return }
        if let mark = painter.mark(at: p, sheet, near: near) {
            picked = mark.id
            if mark.kind == .text, twice { return write(mark) }
            if mark.kind != .hide { (color, size) = (mark.color, mark.size) }
            needsDisplay = true
            onPicked?()
            return
        }
        picked = nil
        needsDisplay = true
        guard let kind = tool.kind else { return }
        let spot = inside(p)
        var mark = Mark(id: sheet.next, kind: kind, from: spot, to: spot, color: color, size: size)
        switch kind {
        case .text:
            mark.from.y -= painter.letters(mark) * 0.6                    // the words' middle where the click was
            return write(mark)
        case .number:
            sheet.add(mark)
            (picked, makes, moved) = (mark.id, true, true)
        case .pen, .marker:
            mark.line = [spot]
            mark.dark = kind == .marker && painter.isDark(CGRect(x: spot.x, y: spot.y, width: 1, height: 1).insetBy(dx: -painter.thick(mark), dy: -painter.thick(mark) / 2))
            fallthrough
        default:
            sheet.add(mark)
            makes = true
        }
    }

    func drag(_ at: CGPoint, straight: Bool = false) {
        let p = place(at)
        guard before != nil else { return }
        if !moved, hypot(p.x - start.x, p.y - start.y) < points(3) { return }
        moved = true
        defer { last = p; needsDisplay = true }
        if tool == .cut { return dragCut(inside(p)) }
        if makes, let at = sheet.marks.indices.last {
            let q = inside(p)
            switch sheet.marks[at].kind {
            case .number: sheet.marks[at].from = q; sheet.marks[at].to = q
            case .pen, .marker:
                if straight { sheet.marks[at].line = [start, CGPoint(x: q.x, y: start.y)] } else if let end = sheet.marks[at].line.last, hypot(end.x - q.x, end.y - q.y) > points(2) { sheet.marks[at].line.append(q) }
            default: sheet.marks[at].to = straight ? Canvas.straight(start, q, box: sheet.marks[at].kind != .arrow) : q
            }
            return
        }
        guard let picked, let at = sheet.marks.firstIndex(where: { $0.id == picked }) else { return }
        guard let grip else {                                                         // (from where it was at first, so that it comes back with the hand)
            guard let first = before?.marks.first(where: { $0.id == picked }) else { return }
            sheet.marks[at] = first
            sheet.marks[at].move(p.x - start.x, p.y - start.y)
            return hold(at)
        }
        if sheet.marks[at].kind == .arrow { if grip == 0 { sheet.marks[at].from = p } else { sheet.marks[at].to = p }; return }
        let far = Canvas.corners((before?.marks.first { $0.id == picked } ?? sheet.marks[at]).box)[(grip + 2) % 4]
        (sheet.marks[at].from, sheet.marks[at].to) = (far, inside(p))
    }
    static func straight(_ a: CGPoint, _ b: CGPoint, box: Bool) -> CGPoint {
        let (dx, dy) = (b.x - a.x, b.y - a.y)
        if box { let side = max(abs(dx), abs(dy)); return CGPoint(x: a.x + (dx < 0 ? -side : side), y: a.y + (dy < 0 ? -side : side)) }
        let way = (atan2(dy, dx) / (.pi / 4)).rounded() * .pi / 4, long = hypot(dx, dy)
        return CGPoint(x: a.x + cos(way) * long, y: a.y + sin(way) * long)
    }
    private func dragCut(_ p: CGPoint) {
        let cut = sheet.cut ?? painter.whole
        if let grip {
            let far = Canvas.corners(cut)[(grip + 2) % 4]
            cutting = CGRect(x: min(far.x, p.x), y: min(far.y, p.y), width: abs(far.x - p.x), height: abs(far.y - p.y))
        } else {
            let from = inside(start)
            cutting = CGRect(x: min(from.x, p.x), y: min(from.y, p.y), width: abs(from.x - p.x), height: abs(from.y - p.y))
        }
    }

    func release() {
        guard let before else { return }
        self.before = nil
        defer { needsDisplay = true; onPicked?() }
        if tool == .cut {
            if moved, let cutting, cutting.width >= 8, cutting.height >= 8 { sheet.cut = cutting.integral == painter.whole ? nil : cutting.integral }
            cutting = nil
        } else if makes, let mark = sheet.marks.last {
            let small = mark.kind == .arrow ? hypot(mark.to.x - mark.from.x, mark.to.y - mark.from.y) < 4 * painter.unit : [.box, .hide].contains(mark.kind) && (mark.box.width < 3 * painter.unit || mark.box.height < 3 * painter.unit)
            if small || !moved && mark.kind != .number { sheet = before; return }                                     // (a click that drew nothing)
            picked = [.pen, .marker].contains(mark.kind) ? nil : mark.id
        }
        makes = false
        if sheet != before { onChange?(before) }
    }

    // --- words

    private func write(_ mark: Mark) {
        (writes, picked, before) = (mark, nil, nil)
        let field = Writing.make()
        field.delegate = self
        field.onEnd = { [weak self] in self?.settle(); self?.window?.makeFirstResponder(self) }
        self.field = field
        field.string = mark.words
        addSubview(field)
        field.dress(painter, mark)
        settlePlace()
        window?.makeFirstResponder(field)
        field.selectAll(nil)
        needsDisplay = true
    }
    var writing: NSTextView? { field }
    func textDidChange(_ notification: Notification) { if let writes { field?.fit(painter, writes); settlePlace() } }
    /// Near an edge the field goes to the left while the words get longer.
    private func settlePlace() {
        guard let field, let writes else { return }
        let kept = painter.kept(sheet), size = painter.size(of: field.string, writes)
        field.setFrameOrigin(NSPoint(x: max(kept.minX, min(writes.from.x, kept.maxX - size.width)) - origin.x, y: max(kept.minY, min(writes.from.y, kept.maxY - size.height)) - origin.y))
    }

    /// What is being typed counts now.
    func settle() {
        guard let field, var mark = writes else { return }
        (self.field, writes) = (nil, nil)
        mark.words = field.string.trimmingCharacters(in: .whitespacesAndNewlines)
        if !mark.words.isEmpty { mark = painter.fitted(mark, in: painter.kept(sheet)) }
        field.removeFromSuperview()
        let old = sheet
        if let at = sheet.marks.firstIndex(where: { $0.id == mark.id }) {
            if mark.words.isEmpty { sheet.marks.remove(at: at) } else { sheet.marks[at] = mark }
        } else if !mark.words.isEmpty { sheet.add(mark) }
        needsDisplay = true
        if sheet != old { onChange?(old) }
    }
}

/// Words typed straight onto the picture. Return ends, with Shift it makes a new line.
@MainActor
final class Writing: NSTextView {
    var onEnd: (() -> Void)?
    private var kept: NSTextStorage?                                      // (a text view made by hand doesn't hold its own words)
    static func make() -> Writing {
        let box = NSTextContainer(size: NSSize(width: 100_000, height: 100_000)), layout = NSLayoutManager(), text = NSTextStorage()
        text.addLayoutManager(layout)
        layout.addTextContainer(box)
        box.lineFragmentPadding = 0
        let view = Writing(frame: NSRect(x: 0, y: 0, width: 20, height: 20), textContainer: box)
        (view.kept, view.isRichText, view.drawsBackground, view.allowsUndo) = (text, false, false, true)
        (view.isHorizontallyResizable, view.isVerticallyResizable, view.textContainerInset) = (false, false, .zero)
        (view.isAutomaticQuoteSubstitutionEnabled, view.isAutomaticDashSubstitutionEnabled, view.isContinuousSpellCheckingEnabled) = (false, false, false)
        view.setAccessibilityLabel("Words on the picture")
        return view
    }
    func dress(_ painter: Painter, _ mark: Mark) {
        let style = Painter.text(painter.letters(mark), Ink.all[mark.color], painter.unit)
        typingAttributes = style
        textStorage?.setAttributes(style, range: NSRange(location: 0, length: (string as NSString).length))
        insertionPointColor = Ink.all[mark.color]
        fit(painter, mark)
    }
    func fit(_ painter: Painter, _ mark: Mark) {
        let size = painter.size(of: string.isEmpty ? "M" : string + (string.hasSuffix("\n") ? "M" : ""), mark)
        setFrameSize(NSSize(width: ceil(size.width) + painter.letters(mark), height: ceil(size.height)))
    }
    override func insertNewline(_ sender: Any?) { NSApp.currentEvent?.modifierFlags.contains(.shift) == true ? super.insertNewline(sender) : onEnd?() }
    override func cancelOperation(_ sender: Any?) { onEnd?() }
}
