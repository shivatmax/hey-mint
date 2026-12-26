// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Draws marks: on the screen, on the picture that is sent, and on each picture of a video. The context is as the picture is: one unit is
// one of its pixels, and down is down.

import AppKit

/// A mark at one moment. `drawn`: how much of its line is there. `alpha`: how much it can be seen.
struct Moment: Equatable {
    var mark: Mark, drawn: CGFloat = 1, alpha: CGFloat = 1
}

final class Painter {
    let size: CGSize
    let unit: CGFloat
    private var hidden: [String: CGImage] = [:]              // (of `base`)
    /// What is drawn on. Without one only the marks are drawn, on nothing.
    var base: CGImage? { didSet { if base !== oldValue { (hidden, quick) = ([:], nil) } } }
    /// The same picture, as big as it is shown: quicker to draw.
    var quick: CGImage?

    init(_ size: CGSize, _ base: CGImage? = nil) {
        (self.size, self.base) = (size, base)
        unit = Measure(size).unit
    }

    /// These show what is under them, changed.
    static func needsBase(_ marks: [Moment]) -> Bool { marks.contains { $0.mark.kind == .hide || $0.mark.kind == .lens } }

    /// `writing`: the mark whose words are being typed just now; the text field shows them.
    func paint(_ marks: [Moment], in context: CGContext, writing: Int? = nil) {
        let zoom = max(0.01, hypot(context.ctm.a, context.ctm.b))
        under(marks, context, quick ?? base)
        dim(marks.filter { $0.mark.kind == .light }, context)
        for moment in marks where moment.mark.kind == .lens { lens(moment, marks, context, zoom) }
        for moment in marks where ![.hide, .light, .lens].contains(moment.mark.kind) && moment.alpha > 0 {
            context.saveGState()
            context.setAlpha(moment.alpha)
            if moment.mark.kind != .marker {
                context.setShadow(offset: CGSize(width: 0, height: -0.6 * unit * zoom), blur: 3 * unit * zoom, color: CGColor(gray: 0, alpha: 0.32))
            }
            context.beginTransparencyLayer(auxiliaryInfo: nil)
            one(moment, context, writes: moment.mark.id != writing)
            context.endTransparencyLayer()
            context.restoreGState()
        }
    }

    // --- the picture, and what is hidden in it

    private func under(_ marks: [Moment], _ context: CGContext, _ picture: CGImage?) {
        if let picture { Painter.draw(picture, in: CGRect(origin: .zero, size: size), context) }
        for moment in marks where moment.mark.kind == .hide { hide(moment, context) }
    }

    static func draw(_ image: CGImage, in rect: CGRect, _ context: CGContext) {
        context.saveGState()
        context.translateBy(x: rect.minX, y: rect.maxY)
        context.scaleBy(x: 1, y: -1)
        context.draw(image, in: CGRect(origin: .zero, size: rect.size))
        context.restoreGState()
    }

    private func hide(_ moment: Moment, _ context: CGContext) {
        let mark = moment.mark
        let rect = Shape.rect(mark.points[0], mark.points[mark.points.count - 1]).intersection(CGRect(origin: .zero, size: size)).integral
        guard rect.width >= 1, rect.height >= 1, moment.alpha > 0 else { return }
        context.saveGState()                                 // (hidden is hidden: it never fades in)
        if mark.style == .cover || base == nil {
            context.setFillColor(Tint.black.color())
            context.fill([rect])
        } else if let soft = softened(rect) {
            context.clip(to: [rect])
            context.interpolationQuality = .high
            Painter.draw(soft, in: rect, context)
        }
        context.restoreGState()
    }

    private static let secret = Int.random(in: 1...Int.max)
    /// So few colours are left of what was there that nothing can be read back from them, and those are not quite right either.
    private func softened(_ rect: CGRect) -> CGImage? {
        guard let base else { return nil }
        let key = "\(rect)"
        if let done = hidden[key] { return done }
        let cell = max(14 * unit, min(rect.width, rect.height) / 2.2)
        let wide = max(1, min(48, Int((rect.width / cell).rounded()))), high = max(1, min(48, Int((rect.height / cell).rounded())))
        let across = CGFloat(base.width) / size.width, down = CGFloat(base.height) / size.height
        let from = CGRect(x: rect.minX * across, y: rect.minY * down, width: rect.width * across, height: rect.height * down).integral
        guard var piece = base.cropping(to: from), let small = Painter.canvas(CGSize(width: wide, height: high)) else { return nil }
        // By halves, so that every pixel counts as much: in one step fine stripes would leave a pattern of their own.
        while piece.width > 2 * wide || piece.height > 2 * high {
            let half = CGSize(width: max(wide, (piece.width + 1) / 2), height: max(high, (piece.height + 1) / 2))
            guard let step = Painter.canvas(half) else { return nil }
            step.interpolationQuality = .low
            step.draw(piece, in: CGRect(origin: .zero, size: half))
            guard let made = step.makeImage() else { return nil }
            piece = made
        }
        small.interpolationQuality = .low
        small.draw(piece, in: CGRect(x: 0, y: 0, width: wide, height: high))
        if let raw = small.data {
            var dice = Shape.Dice(Painter.secret)            // (the same on every picture of a video, or it would flicker)
            for row in 0..<high {
                let line = raw.advanced(by: row * small.bytesPerRow).assumingMemoryBound(to: UInt8.self)
                for column in 0..<wide {
                    let by = Int(dice.roll() * 14)
                    for part in 0..<3 { line[column * 4 + part] = UInt8(clamping: Int(line[column * 4 + part]) + by) }
                    line[column * 4 + 3] = 255
                }
            }
        }
        let made = small.makeImage()
        if hidden.count > 60 { hidden = [:] }                // (one that is being pulled bigger leaves many)
        hidden[key] = made
        return made
    }

    /// A drawing board of its own, transparent.
    static func canvas(_ size: CGSize, space: CGColorSpace? = nil) -> CGContext? {
        let ours = space.flatMap { $0.model == .rgb && $0.supportsOutput ? $0 : nil } ?? CGColorSpace(name: CGColorSpace.sRGB)!
        let how = CGImageAlphaInfo.premultipliedLast.rawValue
        return CGContext(data: nil, width: max(1, Int(size.width)), height: max(1, Int(size.height)), bitsPerComponent: 8, bytesPerRow: 0, space: ours, bitmapInfo: how)
    }

    // --- light and lens

    /// All but the lit places goes darker.
    private func dim(_ lights: [Moment], _ context: CGContext) {
        guard let strongest = lights.map(\.alpha).max(), strongest > 0 else { return }
        context.saveGState()
        context.setAlpha(strongest)
        context.beginTransparencyLayer(auxiliaryInfo: nil)
        context.setFillColor(CGColor(gray: 0, alpha: 0.6))
        context.fill([CGRect(origin: .zero, size: size)])
        context.setBlendMode(.clear)
        for light in lights where light.alpha > 0 {
            let rect = Shape.rect(light.mark.points[0], light.mark.points[light.mark.points.count - 1])
            guard rect.width > 0, rect.height > 0 else { continue }
            context.addPath(light.mark.style == .round ? CGPath(ellipseIn: rect, transform: nil) : Painter.soft(rect, 10 * unit))
            context.fillPath()
        }
        context.endTransparencyLayer()
        context.restoreGState()
    }

    static func soft(_ rect: CGRect, _ corner: CGFloat) -> CGPath {
        let most = min(corner, rect.width / 2, rect.height / 2)
        return CGPath(roundedRect: rect, cornerWidth: max(0, most), cornerHeight: max(0, most), transform: nil)
    }

    static let lensPower: CGFloat = 2

    /// The middle of it, twice as big. What is hidden stays hidden in it.
    private func lens(_ moment: Moment, _ marks: [Moment], _ context: CGContext, _ zoom: CGFloat) {
        let mark = moment.mark, middle = mark.points[0], far = Shape.distance(middle, mark.points[mark.points.count - 1])
        guard far > 1, moment.alpha > 0 else { return }
        let round = CGRect(x: middle.x - far, y: middle.y - far, width: 2 * far, height: 2 * far)
        context.saveGState()
        context.setAlpha(moment.alpha)
        context.setShadow(offset: CGSize(width: 0, height: -2 * unit * zoom), blur: 10 * unit * zoom, color: CGColor(gray: 0, alpha: 0.45))
        context.beginTransparencyLayer(auxiliaryInfo: nil)
        context.setFillColor(CGColor(gray: 0.1, alpha: 1))
        context.fillEllipse(in: round)
        context.saveGState()
        context.addEllipse(in: round)
        context.clip()
        context.translateBy(x: middle.x, y: middle.y)
        context.scaleBy(x: Painter.lensPower, y: Painter.lensPower)
        context.translateBy(x: -middle.x, y: -middle.y)
        under(marks, context, base)
        context.restoreGState()
        context.setStrokeColor(mark.tint.color())
        context.setLineWidth(mark.size)
        context.strokeEllipse(in: round.insetBy(dx: mark.size / 2, dy: mark.size / 2))
        context.endTransparencyLayer()
        context.restoreGState()
    }

    // --- the rest

    private func one(_ moment: Moment, _ context: CGContext, writes: Bool) {
        let mark = moment.mark, color = mark.tint.color(mark.kind == .marker ? 0.42 : 1)
        context.setLineCap(.round)
        context.setLineJoin(.round)
        context.setStrokeColor(color)
        context.setFillColor(color)
        context.setLineWidth(mark.size)
        switch mark.kind {
        case .pen, .marker, .line: stroke(Painter.lines(mark, unit), moment.drawn, context)
        case .arrow: arrow(moment, context)
        case .box, .oval:
            if mark.style == .filled {
                let rect = Shape.rect(mark.points[0], mark.points[mark.points.count - 1])
                context.addPath(mark.kind == .oval ? CGPath(ellipseIn: rect, transform: nil) : Painter.soft(rect, 4 * unit))
                context.fillPath()
            } else { stroke(Painter.lines(mark, unit), moment.drawn, context) }
        case .text: text(mark, context, writes: writes)
        case .number: number(mark, context)
        case .stamp:
            let words = NSAttributedString(string: mark.words, attributes: [.font: NSFont.systemFont(ofSize: mark.size)]), big = words.size()
            Painter.write(words, at: CGPoint(x: mark.points[0].x - big.width / 2, y: mark.points[0].y - big.height / 2), context)
        default: break
        }
    }

    /// The lines of a mark, as they go over the picture.
    static func lines(_ mark: Mark, _ unit: CGFloat) -> [[CGPoint]] {
        let first = mark.points[0], last = mark.points[mark.points.count - 1]
        var lines: [[CGPoint]]
        switch mark.kind {
        case .pen, .marker: return [Shape.smooth(mark.points, least: 2 * unit)]
        case .arrow, .line: lines = [Shape.curve(first, mark.points[1], through: mark.points.count > 2 ? mark.points[2] : nil)]
        case .box:
            let corners = Shape.box(Shape.rect(first, last))
            lines = mark.style == .rough ? zip(corners, corners.dropFirst()).map { [$0, $1] } : [corners]
        case .oval: lines = [Shape.oval(Shape.rect(first, last), past: mark.style == .rough ? 0.35 : 0)]
        default: return []
        }
        guard mark.style == .rough else { return lines }
        let far = max(1.2 * unit, mark.size * 0.5)
        var twice: [[CGPoint]] = []
        for (n, line) in lines.enumerated() {
            twice.append(Shape.rough(line, seed: mark.id * 31 + n, by: far))
            if mark.kind != .arrow { twice.append(Shape.rough(line, seed: mark.id * 57 + n + 7, by: far)) }
        }
        return twice
    }

    private func stroke(_ lines: [[CGPoint]], _ part: CGFloat, _ context: CGContext) {
        var left = lines.reduce(0) { $0 + Shape.length($1) } * part
        for line in lines {
            if part >= 1 {
                if line.count == 1 || Shape.length(line) == 0 { dot(line[0], context); continue }
                context.addLines(between: line)
            } else {
                guard left > 0 else { break }
                context.addLines(between: Shape.start(line, left))
                left -= Shape.length(line)
            }
        }
        context.strokePath()
    }

    private func dot(_ p: CGPoint, _ context: CGContext) {
        context.move(to: p)
        context.addLine(to: CGPoint(x: p.x + 0.01, y: p.y))
    }

    private func arrow(_ moment: Moment, _ context: CGContext) {
        let mark = moment.mark
        guard let whole = Painter.lines(mark, unit).first else { return }
        let line = moment.drawn >= 1 ? whole : Shape.start(whole, Shape.length(whole) * moment.drawn), long = Shape.length(line)
        guard line.count > 1, long > 0, let tip = line.last else { return }
        let head = min(max(mark.size * 4, 12 * unit), long * 0.6)
        let shaft = Shape.start(line, long - head * 0.8)
        let back = Shape.start(line, long - head).last ?? line[0]
        let turn = atan2(tip.y - back.y, tip.x - back.x), spread = CGFloat(0.5)
        func corner(_ side: CGFloat, _ far: CGFloat) -> CGPoint { CGPoint(x: tip.x - far * cos(turn + side), y: tip.y - far * sin(turn + side)) }
        if mark.style == .rough {
            context.addLines(between: line)
            for side in [spread, -spread] {
                context.addLines(between: Shape.rough([corner(side, head * 1.1), tip], seed: mark.id + (side > 0 ? 3 : 5), by: mark.size * 0.3))
            }
            context.strokePath()
            return
        }
        if shaft.count > 1 {
            context.addLines(between: shaft)
            context.strokePath()
        }
        context.setLineWidth(mark.size * 0.6)
        context.addLines(between: [tip, corner(spread, head), corner(0, head * 0.78), corner(-spread, head)])
        context.closePath()
        context.drawPath(using: .fillStroke)
    }

    // --- words

    static func font(_ mark: Mark) -> NSFont {
        if mark.style == .hand, let hand = NSFont(name: "Noteworthy-Bold", size: mark.size) { return hand }
        let plain = NSFont.systemFont(ofSize: mark.size, weight: .bold)
        return plain.fontDescriptor.withDesign(.rounded).flatMap { NSFont(descriptor: $0, size: mark.size) } ?? plain
    }
    static func ink(_ mark: Mark) -> Tint { mark.style == .label ? mark.tint.over : mark.tint }
    static func pad(_ mark: Mark) -> CGSize { mark.style == .label ? CGSize(width: mark.size * 0.5, height: mark.size * 0.25) : .zero }
    static func shown(_ mark: Mark) -> NSAttributedString {
        NSAttributedString(string: mark.words, attributes: [.font: font(mark), .foregroundColor: NSColor(cgColor: ink(mark).color()) ?? .white])
    }

    /// Where the words are, with what is behind them. `points[0]` is the corner of the words themselves.
    static func room(_ mark: Mark) -> CGRect {
        let words = mark.words.isEmpty || mark.words.hasSuffix("\n") ? mark.words + " " : mark.words
        let big = NSAttributedString(string: words, attributes: [.font: font(mark)]).size(), pad = pad(mark)
        return CGRect(x: mark.points[0].x, y: mark.points[0].y, width: ceil(big.width), height: ceil(big.height)).insetBy(dx: -pad.width, dy: -pad.height)
    }

    static func write(_ words: NSAttributedString, at point: CGPoint, _ context: CGContext) {
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
        words.draw(at: point)
        NSGraphicsContext.restoreGraphicsState()
    }

    private func text(_ mark: Mark, _ context: CGContext, writes: Bool) {
        if mark.style == .label {
            context.addPath(Painter.soft(Painter.room(mark), mark.size * 0.4))
            context.fillPath()
        }
        guard writes, !mark.words.isEmpty else { return }
        let words = Painter.shown(mark)
        if mark.style != .label {                            // (an edge, so that it can be read on anything)
            let edge = NSMutableAttributedString(attributedString: words), all = NSRange(location: 0, length: words.length)
            let color = NSColor(cgColor: mark.tint.over.color()) ?? .black
            edge.addAttributes([.strokeColor: color, .foregroundColor: color, .strokeWidth: 16.0], range: all)
            Painter.write(edge, at: mark.points[0], context)
        }
        Painter.write(words, at: mark.points[0], context)
    }

    private func number(_ mark: Mark, _ context: CGContext) {
        let middle = mark.points[0], half = mark.size / 2
        let round = CGRect(x: middle.x - half, y: middle.y - half, width: mark.size, height: mark.size)
        if mark.points.count > 1, Shape.distance(middle, mark.points[1]) > half * 1.15 {
            let tip = mark.points[1], turn = atan2(tip.y - middle.y, tip.x - middle.x), wide = CGFloat.pi / 2.6
            func side(_ by: CGFloat) -> CGPoint { CGPoint(x: middle.x + half * 0.94 * cos(turn + by), y: middle.y + half * 0.94 * sin(turn + by)) }
            context.addLines(between: [side(wide), tip, side(-wide)])
            context.closePath()
            context.fillPath()
        }
        context.fillEllipse(in: round)
        let small = NSFont.systemFont(ofSize: mark.size * (mark.words.count > 2 ? 0.4 : 0.56), weight: .heavy)
        let font = small.fontDescriptor.withDesign(.rounded).flatMap { NSFont(descriptor: $0, size: small.pointSize) } ?? small
        let words = NSAttributedString(string: mark.words, attributes: [.font: font, .foregroundColor: NSColor(cgColor: mark.tint.over.color()) ?? .white])
        let big = words.size()
        Painter.write(words, at: CGPoint(x: middle.x - big.width / 2, y: middle.y - big.height / 2), context)
    }

    // --- where a mark is

    /// How far around it is.
    static func bounds(_ mark: Mark, _ unit: CGFloat) -> CGRect {
        switch mark.kind {
        case .text: return room(mark)
        case .number, .stamp:
            let half = mark.size / 2
            return CGRect(x: mark.points[0].x - half, y: mark.points[0].y - half, width: mark.size, height: mark.size)
        case .lens:
            let far = Shape.distance(mark.points[0], mark.points[mark.points.count - 1])
            return CGRect(x: mark.points[0].x - far, y: mark.points[0].y - far, width: 2 * far, height: 2 * far)
        case .hide, .light: return Shape.rect(mark.points[0], mark.points[mark.points.count - 1])
        default: return Shape.around(lines(mark, unit).flatMap { $0 }).insetBy(dx: -mark.size / 2, dy: -mark.size / 2)
        }
    }

    /// Is a point on it? `near`: how far beside it still counts.
    static func hit(_ mark: Mark, _ p: CGPoint, near: CGFloat, unit: CGFloat) -> Bool {
        switch mark.kind {
        case .text, .hide, .light: return bounds(mark, unit).insetBy(dx: -near / 2, dy: -near / 2).contains(p)
        case .number, .stamp: return Shape.distance(p, mark.points[0]) <= mark.size / 2 + near / 2
        case .lens: return Shape.distance(p, mark.points[0]) <= Shape.distance(mark.points[0], mark.points[mark.points.count - 1]) + near / 2
        case .box where mark.style == .filled: return bounds(mark, unit).contains(p)
        case .oval where mark.style == .filled:
            let room = bounds(mark, unit)
            guard room.width > 0, room.height > 0 else { return false }
            return pow((p.x - room.midX) / (room.width / 2), 2) + pow((p.y - room.midY) / (room.height / 2), 2) <= 1
        default: return lines(mark, unit).contains { Shape.away(p, $0) <= mark.size / 2 + near }
        }
    }

    // --- all of it, to send

    /// The picture with what is drawn on it. `crop` in its own pixels.
    static func finish(_ base: CGImage, _ sheet: Sheet) -> CGImage? {
        let size = CGSize(width: base.width, height: base.height), all = CGRect(origin: .zero, size: size)
        let part = (sheet.crop ?? all).integral.intersection(all)
        guard part.width >= 1, part.height >= 1, let context = canvas(part.size, space: base.colorSpace) else { return nil }
        context.interpolationQuality = .high
        context.translateBy(x: -part.minX, y: part.height + part.minY)
        context.scaleBy(x: 1, y: -1)
        Painter(size, base).paint(sheet.marks.map { Moment(mark: $0) }, in: context)
        return context.makeImage()
    }
}
