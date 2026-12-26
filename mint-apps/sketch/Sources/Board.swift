// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The picture in the window, and the hand on it: draws new marks, picks, moves and changes the ones that are there.

import AppKit

/// What was drawn, with every step to go back to.
@MainActor
final class Paper {
    private(set) var sheet = Sheet()
    private var back: [Sheet] = [], forth: [Sheet] = [], opened: Sheet?
    private var next = 1
    /// As it was last copied, saved or pasted.
    var kept = Sheet()
    var changed: (() -> Void)?

    var isNew: Bool { sheet != kept }
    var canUndo: Bool { !back.isEmpty }
    var canRedo: Bool { !forth.isEmpty }

    /// All changes until `end` are one step.
    func begin() { if opened == nil { opened = sheet } }
    func end() {
        guard let before = opened else { return }
        opened = nil
        guard before != sheet else { return }
        back.append(before)
        if back.count > 200 { back.removeFirst() }
        forth = []
        changed?()
    }
    /// As if it had not begun.
    func forget() {
        guard let before = opened else { return }
        (sheet, opened) = (before, nil)
        changed?()
    }
    func change(_ edit: (inout Sheet) -> Void) {
        let alone = opened == nil
        begin()
        var next = sheet                                      // (`edit` may look at the sheet itself)
        edit(&next)
        next.count()
        sheet = next
        alone ? end() : changed?()
    }
    func add(_ mark: Mark) -> Int {
        var mark = mark
        mark.id = next
        next += 1
        change { $0.marks.append(mark) }
        return mark.id
    }
    func mark(_ id: Int?) -> Mark? { sheet.marks.first { $0.id == id } }
    func change(_ id: Int, _ edit: (inout Mark) -> Void) {
        guard let at = sheet.marks.firstIndex(where: { $0.id == id }) else { return }
        change { edit(&$0.marks[at]) }
    }
    func undo() {
        guard opened == nil, let before = back.popLast() else { return }
        forth.append(sheet)
        sheet = before
        changed?()
    }
    func redo() {
        guard opened == nil, let after = forth.popLast() else { return }
        back.append(sheet)
        sheet = after
        changed?()
    }
}

@MainActor
final class Board: NSView, NSTextViewDelegate {
    let paper: Paper, painter: Painter, measure: Measure
    var size: CGSize { painter.size }
    private var all: CGRect { CGRect(origin: .zero, size: size) }

    // What the hand holds.
    var tool = Tool.draw(.arrow) { didSet { if tool != oldValue { write(false); picked = nil; needsLayout = true; refresh(); onPick?() } } }
    var tint = Tint.red, glow = Tint.yellow                   // (`glow`: the highlighter's)
    var steps: [Kind: Int] = [:], styles: [Kind: Style] = [:]
    var stamp = Tool.stamps[0]
    private(set) var picked: Int?
    var onPick: (() -> Void)?
    /// On a video: when a new mark shows.
    var when: ((Kind) -> (from: Double, to: Double, holds: Bool))?
    /// On a video: is it seen at the picture that is shown?
    var isSeen: ((Mark) -> Bool)?
    /// The hand comes down. (A video that plays stops.)
    var onDown: (() -> Void)?
    /// Nothing can be changed while a video is made of it.
    var isLocked = false

    private enum Grab { case new(Int), move(Int, CGPoint), handle(Int, Int), area(CGPoint), corner(Int), slide(CGPoint, CGRect) }
    private var grab: Grab?, start = CGPoint.zero, moved = false, still: Timer?
    private var typed: NSTextView?, typing: Int?, letters = UndoManager()
    private var zoom: CGFloat = 1, push = CGPoint.zero, due = false

    init(_ paper: Paper, size: CGSize, base: CGImage?) {
        (self.paper, painter, measure) = (paper, Painter(size, base), Measure(size))
        super.init(frame: .zero)
        wantsLayer = true
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel("The picture you sketch on")
    }
    required init?(coder: NSCoder) { nil }
    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    // --- where things are

    /// The part that is shown: while cropping, all of it.
    private var part: CGRect { tool == .crop ? all : paper.sheet.crop ?? all }
    var scale: CGFloat {
        let room = bounds.insetBy(dx: 18, dy: 10)
        guard room.width > 0, room.height > 0 else { return 0.1 }
        return max(0.01, min(room.width / part.width, room.height / part.height, 1.5) * zoom)
    }
    private var origin: CGPoint {
        let big = CGSize(width: part.width * scale, height: part.height * scale)
        return CGPoint(x: (bounds.width - big.width) / 2 + push.x - part.minX * scale, y: (bounds.height - big.height) / 2 + push.y - part.minY * scale)
    }
    func onView(_ p: CGPoint) -> CGPoint { CGPoint(x: origin.x + p.x * scale, y: origin.y + p.y * scale) }
    func onView(_ r: CGRect) -> CGRect { CGRect(origin: onView(r.origin), size: CGSize(width: r.width * scale, height: r.height * scale)) }
    func onPaper(_ p: CGPoint) -> CGPoint { CGPoint(x: (p.x - origin.x) / scale, y: (p.y - origin.y) / scale) }
    /// Where the picture is in the view: a playing video goes there.
    var place: CGRect { onView(part) }

    override func layout() {
        super.layout()
        placeText()
        soon()
        needsDisplay = true
    }
    func show(_ image: CGImage?) {
        painter.base = image
        soon()
        needsDisplay = true
    }

    /// The picture as big as it is shown now, a moment after that stopped changing.
    private func soon() {
        guard !due else { return }
        due = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.08) { [weak self] in
            MainActor.assumeIsolated {
                guard let self else { return }
                self.due = false
                self.quicken()
            }
        }
    }
    private func quicken() {
        let times = scale * (window?.backingScaleFactor ?? 2), big = CGSize(width: (size.width * times).rounded(), height: (size.height * times).rounded())
        guard let base = painter.base, big.width >= 1, big.height >= 1, big.width < CGFloat(base.width) * 0.95, big.width * big.height < 16_000_000 else { painter.quick = nil; return }
        if let quick = painter.quick, quick.width == Int(big.width), quick.height == Int(big.height) { return }
        guard let context = Painter.canvas(big, space: base.colorSpace) else { return }
        context.interpolationQuality = .high
        context.draw(base, in: CGRect(origin: .zero, size: big))
        painter.quick = context.makeImage()
        needsDisplay = true
    }

    func refresh() {
        if let picked, paper.mark(picked) == nil { self.picked = nil; onPick?() }
        if let typing, paper.mark(typing) == nil { endTyping() }
        placeText()
        needsDisplay = true
        window?.invalidateCursorRects(for: self)
    }

    // --- drawing

    private func moments() -> [Moment] {
        paper.sheet.marks.filter { mark in isSeen.map { $0(mark) || mark.id == picked || mark.id == typing } ?? true }.map { Moment(mark: $0) }
    }

    override func draw(_ dirty: NSRect) {
        guard let context = NSGraphicsContext.current?.cgContext else { return }
        context.saveGState()
        context.addPath(Painter.soft(place, 5))
        context.clip()
        context.setFillColor(CGColor(gray: 0.16, alpha: 1))
        context.fill([place])
        context.translateBy(x: origin.x, y: origin.y)
        context.scaleBy(x: scale, y: scale)
        context.interpolationQuality = .medium
        painter.paint(moments(), in: context, writing: typing)
        context.restoreGState()
        if tool == .crop { drawCrop(context) }
        if let mark = paper.mark(picked), typing != mark.id { drawPicked(mark, context) }
    }

    private func drawCrop(_ context: CGContext) {
        let area = onView(paper.sheet.crop ?? all)
        context.saveGState()
        context.setFillColor(CGColor(gray: 0, alpha: 0.58))
        context.addRect(place)
        context.addRect(area)
        context.fillPath(using: .evenOdd)
        context.setStrokeColor(CGColor(gray: 1, alpha: 0.9))
        context.setLineWidth(1.5)
        context.stroke(area)
        context.setStrokeColor(CGColor(gray: 1, alpha: 0.22))
        context.setLineWidth(1)
        for n in 1...2 {
            let x = area.minX + area.width * CGFloat(n) / 3, y = area.minY + area.height * CGFloat(n) / 3
            context.strokeLineSegments(between: [CGPoint(x: x, y: area.minY), CGPoint(x: x, y: area.maxY), CGPoint(x: area.minX, y: y), CGPoint(x: area.maxX, y: y)])
        }
        context.restoreGState()
        for corner in Board.corners(paper.sheet.crop ?? all) { knob(onView(corner), context) }
    }

    private func drawPicked(_ mark: Mark, _ context: CGContext) {
        if !mark.kind.isLine {
            context.setStrokeColor(Look.green.withAlphaComponent(0.9).cgColor)
            context.setLineWidth(1)
            context.setLineDash(phase: 0, lengths: [4, 3])
            context.stroke(onView(Painter.bounds(mark, measure.unit)).insetBy(dx: -3, dy: -3))
            context.setLineDash(phase: 0, lengths: [])
        }
        for spot in handles(mark) { knob(onView(spot), context) }
    }
    private func knob(_ p: CGPoint, _ context: CGContext) {
        let round = CGRect(x: p.x - 5, y: p.y - 5, width: 10, height: 10)
        context.setFillColor(CGColor(gray: 1, alpha: 1))
        context.fillEllipse(in: round)
        context.setStrokeColor(Look.green.cgColor)
        context.setLineWidth(2)
        context.strokeEllipse(in: round)
    }

    // --- what a mark is held by

    static func corners(_ r: CGRect) -> [CGPoint] { Array(Shape.box(r).prefix(4)) }

    func handles(_ mark: Mark) -> [CGPoint] {
        switch mark.kind {
        case .arrow, .line:
            let line = Shape.curve(mark.points[0], mark.points[1], through: mark.points.count > 2 ? mark.points[2] : nil)
            return [mark.points[0], mark.points[1], line.count > 2 ? line[line.count / 2] : Shape.between(line[0], line[1])]
        case .box, .oval, .hide, .light: return Board.corners(Shape.rect(mark.points[0], mark.points[1]))
        case .lens: return [mark.points[1]]
        case .text:
            let room = Painter.room(mark)
            return [CGPoint(x: room.maxX, y: room.maxY)]
        case .stamp: return [CGPoint(x: mark.points[0].x + mark.size / 2, y: mark.points[0].y + mark.size / 2)]
        case .number: return [mark.points.count > 1 ? mark.points[1] : CGPoint(x: mark.points[0].x, y: mark.points[0].y + mark.size * 0.72)]
        case .pen, .marker: return []
        }
    }

    /// The mark with one of its handles pulled to `p`.
    static func pull(_ mark: Mark, _ handle: Int, to p: CGPoint, even: Bool, snap: CGFloat, least: CGFloat) -> Mark {
        var mark = mark
        switch mark.kind {
        case .arrow, .line:
            if handle == 2 {
                if Shape.away(p, [mark.points[0], mark.points[1]]) < snap { mark.points = Array(mark.points.prefix(2)) }
                else if mark.points.count > 2 { mark.points[2] = p } else { mark.points.append(p) }
            } else {
                let to = even ? Shape.straight(mark.points[1 - handle], p) : p, was = mark.points[handle]
                mark.points[handle] = to
                if mark.points.count > 2 { mark.points[2] = CGPoint(x: mark.points[2].x + (to.x - was.x) / 2, y: mark.points[2].y + (to.y - was.y) / 2) }
            }
        case .box, .oval, .hide, .light:
            let far = corners(Shape.rect(mark.points[0], mark.points[1]))[(handle + 2) % 4]
            mark.points = [far, even ? Shape.even(far, p) : p]
        case .lens: mark.points[1] = p
        case .text:
            let room = Painter.room(mark), pad = Painter.pad(mark)
            guard room.width > 0, room.height > 0 else { return mark }
            let part = max((p.x - room.minX) / room.width, (p.y - room.minY) / room.height)
            mark.size = min(max(least, mark.size * part), least * 60)
            let now = Painter.pad(mark)                      // (its corner stays where it is)
            mark.points[0] = CGPoint(x: mark.points[0].x - pad.width + now.width, y: mark.points[0].y - pad.height + now.height)
        case .stamp: mark.size = min(max(least, 2 * max(p.x - mark.points[0].x, p.y - mark.points[0].y)), least * 60)
        case .number:
            mark.points = Shape.distance(p, mark.points[0]) < mark.size * 0.6 ? [mark.points[0]] : [mark.points[0], p]
        case .pen, .marker: break
        }
        return mark
    }

    func pick(_ id: Int?) {
        guard picked != id else { return }
        picked = id
        needsDisplay = true
        onPick?()
    }

    /// The topmost mark at a place, of `kinds`.
    private func hit(_ p: CGPoint, _ kinds: [Kind] = Kind.allCases) -> Mark? {
        let near = 6 / scale
        return paper.sheet.marks.last { kinds.contains($0.kind) && (isSeen?($0) ?? true) && Painter.hit($0, p, near: near, unit: measure.unit) }
    }

    // --- the hand

    /// Not outside of the picture, or its edge couldn't be marked well.
    private func inside(_ p: CGPoint) -> CGPoint { CGPoint(x: min(max(p.x, part.minX), part.maxX), y: min(max(p.y, part.minY), part.maxY)) }

    override func mouseDown(with event: NSEvent) { down(convert(event.locationInWindow, from: nil), clicks: event.clickCount, even: event.modifierFlags.contains(.shift)) }
    override func mouseDragged(with event: NSEvent) { drag(convert(event.locationInWindow, from: nil), even: event.modifierFlags.contains(.shift)) }
    override func mouseUp(with event: NSEvent) { up(convert(event.locationInWindow, from: nil)) }

    func down(_ at: CGPoint, clicks: Int = 1, even: Bool = false) {
        guard !isLocked else { return }
        onDown?()
        let wrote = typing != nil
        write(false)
        window?.makeFirstResponder(self)
        (start, moved, grab) = (at, false, nil)
        let p = onPaper(at)
        paper.begin()
        if tool == .crop { return grabCrop(at) }
        if let mark = paper.mark(picked) {
            if let n = handles(mark).lastIndex(where: { Shape.distance(onView($0), at) < 11 }) { grab = .handle(mark.id, n); return }
            if Painter.hit(mark, p, near: 6 / scale, unit: measure.unit) {
                if clicks == 2, mark.kind == .text { paper.end(); return type(mark.id) }
                grab = .move(mark.id, p)
                return
            }
        }
        guard case .draw(let kind) = tool else {
            let found = hit(p)
            pick(found?.id)
            if let found { grab = clicks == 2 && found.kind == .text ? nil : .move(found.id, p) }
            if clicks == 2, let found, found.kind == .text { paper.end(); type(found.id) }
            return
        }
        // (a click beside words that are being typed only ends them)
        if wrote, kind == .text { return }
        if kind.isInk {
            pick(nil)
            var mark = new(kind)
            mark.points = [inside(p)]
            grab = .new(paper.add(mark))
        } else if kind.isSpot {
            if let found = hit(p, [kind]) {
                pick(found.id)
                grab = .move(found.id, p)
                return
            }
            guard place.contains(at) else { pick(nil); return }
            var mark = new(kind)
            mark.points = [inside(p)]
            if kind == .text {
                mark.points[0].y -= mark.size * 0.6
                let id = paper.add(mark)
                return type(id)
            }
            mark.words = kind == .stamp ? stamp : ""
            let id = paper.add(mark)
            pick(id)
            grab = kind == .number ? .handle(id, 0) : .move(id, p)
        }
    }

    func new(_ kind: Kind) -> Mark {
        var mark = Mark(kind: kind, points: [])
        mark.tint = kind == .marker ? glow : tint
        mark.size = measure.size(kind, steps[kind] ?? 1)
        mark.style = styles[kind] ?? Tool.styles(kind).first?.style ?? .plain
        if let when = when?(kind) { (mark.from, mark.to, mark.holds) = (when.from, when.to, when.holds) }
        return mark
    }

    func drag(_ at: CGPoint, even: Bool = false) {
        guard !isLocked else { return }
        if !moved, Shape.distance(at, start) < 3 { return }
        let first = !moved
        moved = true
        let p = onPaper(at), least = 6 * measure.unit
        switch grab {
        case .new(let id):
            guard let mark = paper.mark(id) else { return }
            if mark.kind.isInk {
                paper.change(id) { mark in
                    if even { mark.points = [mark.points[0], Shape.straight(mark.points[0], inside(p))] } else { mark.points.append(inside(p)) }
                }
                waitStill()
            } else {
                let from = mark.points[0], to = !even ? inside(p) : mark.kind.isLine ? Shape.straight(from, p) : mark.kind == .lens ? p : Shape.even(from, p)
                paper.change(id) { $0.points[1] = to }
            }
        case .move(let id, let from):
            paper.change(id) { $0.points = $0.points.map { CGPoint(x: $0.x + p.x - from.x, y: $0.y + p.y - from.y) } }
            grab = .move(id, p)
        case .handle(let id, let n):
            guard let mark = paper.mark(id) else { return }
            let pulled = Board.pull(mark, n, to: mark.kind == .number ? inside(p) : p, even: even, snap: 6 / scale, least: least)
            paper.change(id) { $0 = pulled }
            if mark.kind.isArea { grab = .handle(id, Board.corners(Shape.rect(pulled.points[0], pulled.points[1])).firstIndex { Shape.distance($0, pulled.points[1]) < 0.01 } ?? n) }
        case .area, .corner, .slide: dragCrop(p)
        case nil:
            guard first, let kind = tool.kind, !kind.isInk, !kind.isSpot, tool != .crop, typing == nil else { return }
            var mark = new(kind)
            mark.points = [inside(onPaper(start)), inside(p)]
            let id = paper.add(mark)
            grab = .new(id)
            pick(id)
        }
        needsDisplay = true
    }

    func up(_ at: CGPoint) {
        still?.invalidate()
        let had = grab
        grab = nil
        if case .new(let id) = had, let mark = paper.mark(id), !mark.kind.isInk, Shape.distance(mark.points[0], mark.points[1]) * scale < 4 { pick(nil); paper.forget(); return }
        if !moved, had == nil, let kind = tool.kind, !kind.isSpot { pick(hit(onPaper(at))?.id) }
        if typing == nil { paper.end() }
        needsDisplay = true
    }

    /// A line that ends with the hand standing still becomes what was meant.
    private func waitStill() {
        still?.invalidate()
        still = Timer.scheduledTimer(withTimeInterval: 0.45, repeats: false) { [weak self] _ in MainActor.assumeIsolated { self?.straighten() } }
    }
    func straighten() {
        guard case .new(let id) = grab, let mark = paper.mark(id), let meant = Shape.meant(mark.points), mark.kind == .pen || meant.kind == .line else { return }
        paper.change(id) { new in
            new.points = meant.points
            if new.kind == .pen { new.kind = meant.kind }
        }
        grab = nil
        moved = true
        pick(mark.kind == .pen ? id : nil)
        NSHapticFeedbackManager.defaultPerformer.perform(.alignment, performanceTime: .now)
        needsDisplay = true
    }

    // --- the crop

    private func grabCrop(_ at: CGPoint) {
        let area = paper.sheet.crop ?? all
        if let n = Board.corners(area).firstIndex(where: { Shape.distance(onView($0), at) < 14 }) { grab = .corner(n); return }
        grab = paper.sheet.crop != nil && onView(area).contains(at) ? .slide(onPaper(at), area) : .area(inside(onPaper(at)))
    }
    private func dragCrop(_ p: CGPoint) {
        let area = paper.sheet.crop ?? all
        var next = area
        switch grab {
        case .area(let from): next = Shape.rect(from, inside(p))
        case .corner(let n):
            let far = Board.corners(area)[(n + 2) % 4], to = inside(p)
            next = Shape.rect(far, to)
            grab = .corner(Board.corners(next).firstIndex { Shape.distance($0, to) < 0.01 } ?? n)
        case .slide(let from, let was):
            next.origin = CGPoint(x: min(max(was.minX + p.x - from.x, 0), size.width - was.width), y: min(max(was.minY + p.y - from.y, 0), size.height - was.height))
        default: return
        }
        guard next.width >= 8, next.height >= 8 else { return }
        paper.change { $0.crop = next.integral == all ? nil : next }
    }

    // --- keys

    /// -> was it for this?
    func key(_ event: NSEvent) -> Bool {
        let held = event.modifierFlags.intersection([.command, .option, .control, .shift])
        guard typing == nil else { return false }
        switch event.keyCode {
        case 51, 117:
            guard held.isEmpty, let id = picked else { return false }
            paper.change { $0.marks.removeAll { $0.id == id } }
            return true
        case 123...126 where picked != nil && held.subtracting(.shift).isEmpty:
            let far = (held.contains(.shift) ? 10 : 1) / scale, by: [UInt16: CGPoint] = [123: CGPoint(x: -far, y: 0), 124: CGPoint(x: far, y: 0), 125: CGPoint(x: 0, y: far), 126: CGPoint(x: 0, y: -far)]
            guard let id = picked, let step = by[event.keyCode] else { return false }
            paper.change(id) { $0.points = $0.points.map { CGPoint(x: $0.x + step.x, y: $0.y + step.y) } }
            return true
        default: return false
        }
    }
    func twin() {
        guard var mark = paper.mark(picked) else { return }
        let by = 16 * measure.unit
        mark.points = mark.points.map { CGPoint(x: $0.x + by, y: $0.y + by) }
        pick(paper.add(mark))
    }

    // --- words

    func type(_ id: Int) {
        guard let mark = paper.mark(id) else { return }
        paper.begin()
        pick(id)
        typing = id
        let field = NSTextView(frame: .zero)
        field.string = mark.words
        field.delegate = self
        field.drawsBackground = false
        field.isRichText = false
        field.allowsUndo = true
        field.isAutomaticQuoteSubstitutionEnabled = false
        field.textContainerInset = .zero
        field.textContainer?.lineFragmentPadding = 0
        field.textContainer?.widthTracksTextView = false
        field.textContainer?.size = NSSize(width: 1e6, height: 1e6)
        field.isHorizontallyResizable = true
        field.setAccessibilityLabel("The words to put on the picture")
        addSubview(field)
        typed = field
        letters = UndoManager()
        placeText()
        window?.makeFirstResponder(field)
        field.selectAll(nil)
        needsDisplay = true
        onPick?()
    }

    private func placeText() {
        guard let field = typed, let mark = paper.mark(typing) else { return }
        var shown = mark
        shown.size = mark.size * scale
        let ink = Painter.ink(mark), color = NSColor(srgbRed: ink.r, green: ink.g, blue: ink.b, alpha: 1), font = Painter.font(shown)
        if field.font != font { field.font = font }
        if field.textColor != color { (field.textColor, field.insertionPointColor) = (color, color) }
        if mark.style == .label { field.shadow = nil } else {
            let edge = NSShadow()
            edge.shadowBlurRadius = 3
            edge.shadowColor = ink.isLight ? .black : .white
            field.shadow = edge
        }
        let room = Painter.room(mark), pad = Painter.pad(mark), at = onView(mark.points[0])
        field.frame = NSRect(x: at.x, y: at.y, width: (room.width - 2 * pad.width) * scale + 40, height: (room.height - 2 * pad.height) * scale + 4)
    }

    func textDidChange(_ notification: Notification) {
        guard let field = typed, let typing else { return }
        paper.change(typing) { $0.words = field.string }
        placeText()
        needsDisplay = true
    }
    func textView(_ view: NSTextView, doCommandBy command: Selector) -> Bool {
        let held = NSApp.currentEvent?.modifierFlags ?? []
        if command == #selector(insertNewline(_:)), held.isDisjoint(with: [.shift, .option]) { write(true); return true }
        if command == #selector(insertNewline(_:)) || command == #selector(insertNewlineIgnoringFieldEditor(_:)) || command == #selector(insertLineBreak(_:)) {
            view.insertText("\n", replacementRange: view.selectedRange())
            return true
        }
        if command == #selector(cancelOperation(_:)) { write(true); return true }
        return false
    }
    /// Only for these words: the picture has steps of its own.
    func undoManager(for view: NSTextView) -> UndoManager? { letters }
    func textDidEndEditing(_ notification: Notification) { write(false) }

    /// The words are done. `keeps`: the mark stays picked.
    func write(_ keeps: Bool) {
        guard let id = typing, let field = typed else { return }
        let words = field.string
        endTyping()
        if words.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { paper.change { $0.marks.removeAll { $0.id == id } } }
        else if paper.mark(id)?.words != words { paper.change(id) { $0.words = words } }
        paper.end()
        if !keeps || paper.mark(id) == nil { pick(nil) }
        needsDisplay = true
        onPick?()
    }
    private func endTyping() {
        let field = typed
        (typing, typed) = (nil, nil)
        if window?.firstResponder === field { window?.makeFirstResponder(self) }
        field?.delegate = nil
        field?.removeFromSuperview()
    }
    var isTyping: Bool { typing != nil }

    // --- closer

    override func magnify(with event: NSEvent) { closer(zoom * (1 + event.magnification), at: convert(event.locationInWindow, from: nil)) }
    override func scrollWheel(with event: NSEvent) {
        guard zoom > 1 else { return }
        push = CGPoint(x: push.x + event.scrollingDeltaX, y: push.y + event.scrollingDeltaY)
        hold()
    }
    func closer(_ next: CGFloat, at: CGPoint? = nil) {
        let at = at ?? CGPoint(x: bounds.midX, y: bounds.midY), p = onPaper(at)
        zoom = min(max(next, 1), 8)
        let now = onView(p)
        push = CGPoint(x: push.x + at.x - now.x, y: push.y + at.y - now.y)
        hold()
    }
    var closeness: CGFloat { zoom }
    private func hold() {
        if zoom <= 1 { push = .zero }
        let big = CGSize(width: part.width * scale, height: part.height * scale)
        let free = CGPoint(x: max(0, (big.width - bounds.width) / 2 + 20), y: max(0, (big.height - bounds.height) / 2 + 20))
        push = CGPoint(x: min(max(push.x, -free.x), free.x), y: min(max(push.y, -free.y), free.y))
        placeText()
        soon()
        needsDisplay = true
        window?.invalidateCursorRects(for: self)
    }

    override func resetCursorRects() { addCursorRect(place.intersection(bounds), cursor: tool == .pick ? .arrow : tool.kind == .text ? .iBeam : .crosshair) }
}
