// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What is drawn on a picture, and the picture with all of it. Every place is in the picture's own points, from its top left corner.
// The shape of the arrow follows capcap (https://github.com/realskyrin/capcap), MIT License, Copyright (c) 2026 realskyrin.

import AppKit

struct Mark: Equatable, Codable {
    enum Kind: String, CaseIterable, Codable { case arrow, box, pen, marker, text, number, hide }
    let id: Int
    var kind: Kind
    var from = CGPoint.zero, to = CGPoint.zero      // where the drag began and ended; corners of a box
    var line: [CGPoint] = []                        // pen and marker
    var words = ""
    var color = 0, size = 1                         // of Ink.all, of Ink.sizes
    var dark = false                                // what is under a marker is dark

    var box: CGRect {
        if kind == .pen || kind == .marker, let first = line.first {
            return line.reduce(CGRect(origin: first, size: .zero)) { $0.union(CGRect(origin: $1, size: .zero)) }
        }
        return CGRect(x: min(from.x, to.x), y: min(from.y, to.y), width: abs(to.x - from.x), height: abs(to.y - from.y))
    }
    mutating func move(_ dx: CGFloat, _ dy: CGFloat) {
        func moved(_ p: CGPoint) -> CGPoint { CGPoint(x: p.x + dx, y: p.y + dy) }
        (from, to, line) = (moved(from), moved(to), line.map(moved))
    }
}

enum Ink {
    static let names = ["Red", "Orange", "Yellow", "Green", "Blue", "Black", "White"]
    private static let tones: [Int] = [0xFF3B30, 0xFF9500, 0xFFD60A, 0x2FBF71, 0x2F7DFF, 0x1C1C1E, 0xFFFFFF]
    static let all: [NSColor] = tones.map(tone)
    static func tone(_ n: Int) -> NSColor {
        let (red, green, blue) = (n >> 16, n >> 8 & 255, n & 255)
        return NSColor(srgbRed: CGFloat(red) / 255, green: CGFloat(green) / 255, blue: CGFloat(blue) / 255, alpha: 1)
    }
    static let sizes: [CGFloat] = [0.65, 1, 1.7]
}

/// The soft ground a picture can stand on.
enum Ground {
    static let names = ["None", "Mint", "Sky", "Peach", "Lilac", "Night", "Paper"]
    private static let tones: [(Int, Int)] = [(0, 0), (0xC9F3E2, 0x4FC7A4), (0xD5E9FF, 0x6FA8F5), (0xFFE3CF, 0xF79C86), (0xE9DDFF, 0x9E86EA), (0x3A4252, 0x141821), (0xF6F3EC, 0xE4DED1)]
    static let colors: [(NSColor, NSColor)] = tones.map { (Ink.tone($0.0), Ink.tone($0.1)) }
}

/// A picture's marks, its cut and its ground. A plain value, so that going back is putting the old one in its place.
struct Sheet: Equatable, Codable {
    var marks: [Mark] = []
    var cut: CGRect?
    var ground = 0
    var next = 1
    var isPlain: Bool { marks.isEmpty && cut == nil && ground == 0 }

    mutating func add(_ mark: Mark) { marks.append(mark); next = max(next, mark.id + 1) }
    /// Numbers count by themselves: the first one drawn is 1, and when one goes, or is cut away, the others close up.
    func number(_ id: Int) -> Int { (marks.filter { $0.kind == .number && (cut?.contains($0.from) ?? true) }.firstIndex { $0.id == id } ?? 0) + 1 }
}

/// Everything that depends on how fine the picture is: `unit` is one point of the screen it was taken on.
struct Painter {
    let image: CGImage, unit: CGFloat
    var whole: CGRect { CGRect(x: 0, y: 0, width: image.width, height: image.height) }

    func thick(_ mark: Mark) -> CGFloat { (mark.kind == .marker ? 18 : 4) * unit * Ink.sizes[mark.size] }
    func letters(_ mark: Mark) -> CGFloat { 20 * unit * Ink.sizes[mark.size] }
    func dot(_ mark: Mark) -> CGFloat { 30 * unit * Ink.sizes[mark.size] }

    // --- how big it all is

    /// The part of the picture that is kept.
    func kept(_ sheet: Sheet) -> CGRect {
        guard let cut = sheet.cut?.intersection(whole).integral, cut.width >= 1, cut.height >= 1 else { return whole }
        return cut
    }
    /// The room round it, when it stands on a ground.
    func margin(_ sheet: Sheet) -> CGFloat {
        guard sheet.ground > 0 else { return 0 }
        let kept = kept(sheet)
        return (min(max(min(kept.width, kept.height) * 0.08, 28 * unit), 90 * unit)).rounded()
    }
    func size(_ sheet: Sheet) -> CGSize {
        let kept = kept(sheet), margin = margin(sheet)
        return CGSize(width: kept.width + 2 * margin, height: kept.height + 2 * margin)
    }

    // --- drawing, in a context whose y goes down and whose points are the picture's

    /// The picture as it will be, its top left corner at 0, 0. `only`: the part that is needed.
    func draw(_ sheet: Sheet, in context: CGContext, only: CGRect? = nil, without: Int? = nil) {
        let kept = kept(sheet), margin = margin(sheet), place = CGRect(x: margin, y: margin, width: kept.width, height: kept.height)
        context.saveGState()
        if sheet.ground > 0 {
            let all = CGRect(origin: .zero, size: size(sheet)), (light, deep) = Ground.colors[min(sheet.ground, Ground.colors.count - 1)]
            context.saveGState()
            context.clip(to: all)
            if let wash = CGGradient(colorsSpace: Bits.space, colors: [light.cgColor, deep.cgColor] as CFArray, locations: [0, 1]) {
                context.drawLinearGradient(wash, start: .zero, end: CGPoint(x: all.maxX, y: all.maxY), options: [])
            }
            context.restoreGState()
            let round = CGPath(roundedRect: place, cornerWidth: min(12 * unit, place.width / 2), cornerHeight: min(12 * unit, place.height / 2), transform: nil)
            context.saveGState()                                             // (its shadow falls down, whichever way y goes: this is not turned with the context)
            context.setShadow(offset: CGSize(width: 0, height: -6 * unit), blur: 22 * unit, color: CGColor(gray: 0, alpha: 0.38))
            context.addPath(round)
            context.setFillColor(gray: 1, alpha: 1)
            context.fillPath()
            context.restoreGState()
            context.addPath(round)
            context.clip()
        }
        context.clip(to: place)
        context.translateBy(x: margin - kept.minX, y: margin - kept.minY)
        let seen = (only?.offsetBy(dx: kept.minX - margin, dy: kept.minY - margin) ?? kept).intersection(kept)
        picture(in: context, seen)
        marks(sheet, in: context, without: without)
        context.restoreGState()
    }

    /// Only the rows and columns that are seen: a long page is far more than fits on a screen.
    func picture(in context: CGContext, _ part: CGRect) {
        let part = part.insetBy(dx: -1, dy: -1).integral.intersection(whole)
        guard part.width > 0, part.height > 0, let piece = part == whole ? image : image.cropping(to: part) else { return }
        context.saveGState()
        context.translateBy(x: part.minX, y: part.maxY)
        context.scaleBy(x: 1, y: -1)
        context.interpolationQuality = abs(context.ctm.a) < 0.99 ? .medium : .none
        context.draw(piece, in: CGRect(origin: .zero, size: part.size))
        context.restoreGState()
    }

    func marks(_ sheet: Sheet, in context: CGContext, without: Int? = nil) {
        // What is hidden comes first, so that an arrow over it is seen.
        for mark in sheet.marks where mark.kind == .hide && mark.id != without { draw(mark, 0, in: context) }
        for mark in sheet.marks where mark.kind != .hide && mark.id != without { draw(mark, mark.kind == .number ? sheet.number(mark.id) : 0, in: context) }
    }

    private func draw(_ mark: Mark, _ number: Int, in context: CGContext) {
        let color = Ink.all[mark.color].cgColor, thick = thick(mark)
        context.saveGState()
        defer { context.restoreGState() }
        context.setLineCap(.round)
        context.setLineJoin(.round)
        func lift() { context.setShadow(offset: CGSize(width: 0, height: -unit), blur: 3 * unit, color: CGColor(gray: 0, alpha: 0.35)) }
        switch mark.kind {
        case .arrow:
            lift()
            context.addPath(Painter.arrow(mark.from, mark.to, thick))
            context.setFillColor(color)
            context.fillPath()
        case .box:
            lift()
            context.addPath(CGPath(roundedRect: mark.box, cornerWidth: min(6 * unit, mark.box.width / 2), cornerHeight: min(6 * unit, mark.box.height / 2), transform: nil))
            context.setStrokeColor(color)
            context.setLineWidth(thick)
            context.strokePath()
        case .pen:
            lift()
            context.addPath(Painter.path(mark.line))
            context.setStrokeColor(color)
            context.setLineWidth(thick)
            context.strokePath()
        case .marker:
            // On light ground it takes away, on dark it adds: the words under it can be read either way.
            context.setBlendMode(mark.dark ? .screen : .multiply)
            context.setAlpha(mark.dark ? 0.45 : mark.color >= 5 ? 0.25 : 0.55)
            context.addPath(Painter.path(mark.line))
            context.setStrokeColor(color)
            context.setLineWidth(thick)
            context.setLineCap(.butt)
            context.strokePath()
        case .text:
            write(mark.words, at: mark.from, Painter.text(letters(mark), Ink.all[mark.color], unit), context)
        case .number:
            let round = dot(mark), place = CGRect(x: mark.from.x - round / 2, y: mark.from.y - round / 2, width: round, height: round)
            context.saveGState()
            lift()
            context.setFillColor(color)
            context.fillEllipse(in: place)
            context.restoreGState()
            context.setStrokeColor(CGColor(gray: Painter.isLight(mark.color) ? 0.1 : 1, alpha: 0.9))
            context.setLineWidth(1.5 * unit)
            context.strokeEllipse(in: place.insetBy(dx: 1.2 * unit, dy: 1.2 * unit))
            let style: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: round * (number > 9 ? 0.44 : 0.54), weight: .bold), .foregroundColor: Painter.isLight(mark.color) ? NSColor.black : NSColor.white]
            let size = ("\(number)" as NSString).size(withAttributes: style)
            write("\(number)", at: CGPoint(x: mark.from.x - size.width / 2, y: mark.from.y - size.height / 2), style, context)
        case .hide:
            tiles(mark, in: context)
        }
    }

    private func write(_ words: String, at place: CGPoint, _ style: [NSAttributedString.Key: Any], _ context: CGContext) {
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
        (words as NSString).draw(at: place, withAttributes: style)
        NSGraphicsContext.restoreGraphicsState()
    }

    static func isLight(_ color: Int) -> Bool { color == 2 || color == 6 }
    static func text(_ size: CGFloat, _ color: NSColor, _ unit: CGFloat) -> [NSAttributedString.Key: Any] {
        let glow = NSShadow()                                                // readable on anything
        glow.shadowColor = (color.brightnessComponent < 0.5 ? NSColor.white : NSColor.black).withAlphaComponent(0.55)
        glow.shadowBlurRadius = 3 * unit
        return [.font: NSFont.systemFont(ofSize: size, weight: .semibold), .foregroundColor: color, .shadow: glow]
    }
    func size(of words: String, _ mark: Mark) -> CGSize { (words as NSString).size(withAttributes: Painter.text(letters(mark), Ink.all[mark.color], unit)) }

    /// Words that would run out of the picture go to the left, and if that isn't enough, onto more lines. What fits stays as it is.
    func fitted(_ mark: Mark, in kept: CGRect) -> Mark {
        var mark = mark
        let room = max(letters(mark) * 2, kept.width - letters(mark) * 0.5)
        if size(of: mark.words, mark).width > room {
            mark.words = mark.words.components(separatedBy: "\n").map { line in
                var rows = [""]
                for word in line.components(separatedBy: " ") {
                    let last = rows[rows.count - 1], longer = last.isEmpty ? word : last + " " + word
                    if size(of: longer, mark).width <= room { rows[rows.count - 1] = longer; continue }
                    if !last.isEmpty { rows.append("") }
                    for letter in word {                                             // (a word that is wider than the picture is broken)
                        if size(of: rows[rows.count - 1] + String(letter), mark).width > room, !rows[rows.count - 1].isEmpty { rows.append("") }
                        rows[rows.count - 1].append(letter)
                    }
                }
                return rows.joined(separator: "\n")
            }.joined(separator: "\n")
        }
        let whole = size(of: mark.words, mark)                               // (not named size: an older Swift then takes the ones above for it)
        mark.from = CGPoint(x: max(kept.minX, min(mark.from.x, kept.maxX - whole.width)), y: max(kept.minY, min(mark.from.y, kept.maxY - whole.height)))
        return mark
    }

    static func path(_ line: [CGPoint]) -> CGPath {
        let path = CGMutablePath()
        guard let first = line.first else { return path }
        path.move(to: first)
        if line.count == 1 { path.addLine(to: CGPoint(x: first.x + 0.01, y: first.y)) }
        for n in 1..<max(1, line.count) {                                    // through the middles, so that it is round where the hand was not
            let a = line[n - 1], b = line[n]
            n == line.count - 1 ? path.addLine(to: b) : path.addQuadCurve(to: CGPoint(x: (a.x + b.x) / 2, y: (a.y + b.y) / 2), control: a)
        }
        return path
    }

    static func arrow(_ from: CGPoint, _ to: CGPoint, _ thick: CGFloat) -> CGPath {
        let path = CGMutablePath(), long = hypot(to.x - from.x, to.y - from.y)
        guard long > 0.5 else { return path }
        let (ux, uy) = ((to.x - from.x) / long, (to.y - from.y) / long)
        var head = thick * 5.2, half = thick * 2.6, neck = thick * 0.95, tail = thick * 0.3
        if long < head * 1.3 { let k = long / (head * 1.3); (head, half, neck, tail) = (head * k, half * k, neck * k, tail * k) }
        func at(_ along: CGFloat, _ side: CGFloat) -> CGPoint { CGPoint(x: from.x + ux * along - uy * side, y: from.y + uy * along + ux * side) }
        path.addLines(between: [at(long, 0), at(long - head, half), at(long - head * 0.84, neck), at(0, tail), at(0, -tail), at(long - head * 0.84, -neck), at(long - head, -half)])
        path.closeSubpath()
        return path
    }

    /// Tiles of made-up tones round the usual colour of that place. It looks like a coarse picture, and nothing of what was there is in it:
    /// no two pictures of different words give different tiles, but for that one colour.
    private func tiles(_ mark: Mark, in context: CGContext) {
        let box = mark.box.integral.intersection(whole)
        guard box.width >= 1, box.height >= 1 else { return }
        let (red, green, blue) = usual(box), side = max(6 * unit, min(14 * unit, (box.height / 3).rounded(.up))).rounded()
        var dice = UInt64(truncatingIfNeeded: mark.id) &* 0x9E3779B97F4A7C15 &+ 0x1234567
        context.clip(to: box)
        context.setShouldAntialias(false)
        let dark = red * 0.3 + green * 0.59 + blue * 0.11 < 0.5
        var y = box.minY
        while y < box.maxY {
            var x = box.minX
            while x < box.maxX {
                dice ^= dice << 13; dice ^= dice >> 7; dice ^= dice << 17
                let way = CGFloat(dice % 1000) / 1000 * 0.30 * (dark ? 1 : -1)
                func tone(_ c: CGFloat) -> CGFloat { min(1, max(0, c + way)) }
                context.setFillColor(CGColor(srgbRed: tone(red), green: tone(green), blue: tone(blue), alpha: 1))
                context.fill(CGRect(x: x, y: y, width: side, height: side))
                x += side
            }
            y += side
        }
    }

    /// The colour round the place, from its edge: never from the words in the middle.
    private func usual(_ box: CGRect) -> (CGFloat, CGFloat, CGFloat) {
        let ring = box.insetBy(dx: -3 * unit, dy: -3 * unit).integral.intersection(whole)
        guard ring.width >= 1, ring.height >= 1, let piece = image.cropping(to: ring), let small = Bits.context(min(64, Int(ring.width)), min(64, Int(ring.height))) else { return (0.5, 0.5, 0.5) }
        small.interpolationQuality = .none
        small.draw(piece, in: CGRect(x: 0, y: 0, width: small.width, height: small.height))
        guard let data = small.data?.assumingMemoryBound(to: UInt8.self) else { return (0.5, 0.5, 0.5) }
        var tones: [[UInt8]] = [[], [], []]
        for x in 0..<small.width { for y in [0, small.height - 1] { let p = (y * small.width + x) * 4; for c in 0..<3 { tones[c].append(data[p + 2 - c]) } } }
        func middle(_ all: [UInt8]) -> CGFloat { all.isEmpty ? 0.5 : (CGFloat(all.sorted()[all.count / 2]) / 255 * 16).rounded() / 16 }
        return (middle(tones[0]), middle(tones[1]), middle(tones[2]))
    }

    /// Is it dark there?
    func isDark(_ box: CGRect) -> Bool {
        let place = box.insetBy(dx: -2, dy: -2).integral.intersection(whole)
        guard place.width >= 1, place.height >= 1, let piece = image.cropping(to: place), let small = Bits.context(24, 24) else { return false }
        small.draw(piece, in: CGRect(x: 0, y: 0, width: 24, height: 24))
        guard let data = small.data?.assumingMemoryBound(to: UInt8.self) else { return false }
        var sum = 0
        for n in 0..<24 * 24 { sum += Int(data[n * 4]) * 11 + Int(data[n * 4 + 1]) * 59 + Int(data[n * 4 + 2]) * 30 }
        return sum / (24 * 24 * 100) < 110
    }

    // --- the result, and what is where

    func result(_ sheet: Sheet) -> CGImage? {
        if sheet.isPlain { return image }
        let size = size(sheet)
        guard let context = Bits.context(Int(size.width), Int(size.height)) else { return nil }
        context.translateBy(x: 0, y: size.height)
        context.scaleBy(x: 1, y: -1)
        draw(sheet, in: context)
        return context.makeImage()
    }

    /// The mark at a place, the topmost first. `near`: how far beside it still counts.
    func mark(at place: CGPoint, _ sheet: Sheet, near: CGFloat) -> Mark? {
        sheet.marks.filter { $0.kind != .hide }.reversed().first { hits($0, place, near) } ?? sheet.marks.reversed().first { $0.kind == .hide && $0.box.insetBy(dx: -near / 2, dy: -near / 2).contains(place) }
    }
    func bounds(_ mark: Mark) -> CGRect {
        switch mark.kind {
        case .text: return CGRect(origin: mark.from, size: size(of: mark.words, mark))
        case .number: return CGRect(x: mark.from.x - dot(mark) / 2, y: mark.from.y - dot(mark) / 2, width: dot(mark), height: dot(mark))
        case .pen, .marker: return mark.box.insetBy(dx: -thick(mark) / 2, dy: -thick(mark) / 2)
        default: return mark.box
        }
    }
    private func hits(_ mark: Mark, _ p: CGPoint, _ near: CGFloat) -> Bool {
        switch mark.kind {
        case .text, .number, .hide: return bounds(mark).insetBy(dx: -near / 2, dy: -near / 2).contains(p)
        case .box: return mark.box.insetBy(dx: -near, dy: -near).contains(p) && !(mark.box.width > 3 * near && mark.box.height > 3 * near && mark.box.insetBy(dx: near, dy: near).contains(p))
        case .arrow: return Painter.far(p, mark.from, mark.to) <= near + thick(mark)
        case .pen, .marker:
            guard mark.line.count > 1 else { return mark.line.first.map { hypot($0.x - p.x, $0.y - p.y) <= near + thick(mark) } ?? false }
            return zip(mark.line, mark.line.dropFirst()).contains { Painter.far(p, $0, $1) <= near + thick(mark) / 2 }
        }
    }
    static func far(_ p: CGPoint, _ a: CGPoint, _ b: CGPoint) -> CGFloat {
        let (dx, dy) = (b.x - a.x, b.y - a.y), long = dx * dx + dy * dy
        let t = long == 0 ? 0 : max(0, min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / long))
        return hypot(p.x - a.x - t * dx, p.y - a.y - t * dy)
    }
}
