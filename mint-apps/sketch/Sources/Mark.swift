// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What is drawn: marks, in the picture's own pixels, from its top left corner. Only numbers and words here, no screen and no files.

import Foundation
import CoreGraphics

struct Tint: Equatable {
    var r: CGFloat, g: CGFloat, b: CGFloat
    static let red = Tint(r: 1, g: 0.23, b: 0.27), yellow = Tint(r: 1, g: 0.80, b: 0.13), green = Tint(r: 0.13, g: 0.75, b: 0.47)
    static let blue = Tint(r: 0.16, g: 0.50, b: 1), black = Tint(r: 0.09, g: 0.10, b: 0.12), white = Tint(r: 1, g: 1, b: 1)
    static let all: [(name: String, tint: Tint)] = [("Red", red), ("Yellow", yellow), ("Green", green), ("Blue", blue), ("Black", black), ("White", white)]
    var isLight: Bool { 0.299 * r + 0.587 * g + 0.114 * b > 0.62 }
    /// What can be read on it.
    var over: Tint { isLight ? .black : .white }
    func color(_ alpha: CGFloat = 1) -> CGColor { CGColor(srgbRed: r, green: g, blue: b, alpha: alpha) }
}

enum Kind: String, CaseIterable {
    case pen, marker, arrow, line, box, oval, text, number, stamp, hide, light, lens
    /// Drawn from one corner to the other.
    var isArea: Bool { [.box, .oval, .hide, .light].contains(self) }
    /// From one end to the other, and it can be bent.
    var isLine: Bool { self == .arrow || self == .line }
    /// Put down with a click.
    var isSpot: Bool { [.text, .number, .stamp].contains(self) }
    var isInk: Bool { self == .pen || self == .marker }
}

/// How a mark looks, beyond its colour and size. Which ones a kind has: `Look.styles(of:)` in Pieces.swift.
enum Style: String {
    case plain, filled, rough, label, hand, blur, cover, round
}

struct Mark: Equatable {
    var id = 0
    var kind: Kind
    /// Ink: the way it went. Lines: both ends, and what it bends towards. Areas: two corners. Spots: where it is (a number: and what it points at).
    /// A lens: its middle and a point on its edge.
    var points: [CGPoint]
    var tint = Tint.red
    /// Of a line: how thick. Of words, numbers and stamps: how high.
    var size: CGFloat = 5
    var style = Style.plain
    var words = ""
    /// On a video: from when to when it shows, in seconds of the video as it was opened. `holds`: the video stands still at `from` while it shows.
    var from = 0.0, to = 0.0, holds = false

    var length: Double { max(0, to - from) }
}

/// All that can be undone.
struct Sheet: Equatable {
    var marks: [Mark] = []
    var crop: CGRect?
    /// Of a video: the part that is kept.
    var trim: ClosedRange<Double>?

    /// Numbers count in the order they were put down, also when one goes.
    mutating func count() {
        var n = 0
        for at in marks.indices where marks[at].kind == .number {
            n += 1
            marks[at].words = String(n)
        }
    }
}

enum Shape {
    static func distance(_ a: CGPoint, _ b: CGPoint) -> CGFloat { hypot(a.x - b.x, a.y - b.y) }
    static func between(_ a: CGPoint, _ b: CGPoint, _ part: CGFloat = 0.5) -> CGPoint { CGPoint(x: a.x + (b.x - a.x) * part, y: a.y + (b.y - a.y) * part) }
    static func rect(_ a: CGPoint, _ b: CGPoint) -> CGRect { CGRect(x: min(a.x, b.x), y: min(a.y, b.y), width: abs(a.x - b.x), height: abs(a.y - b.y)) }

    static func length(_ line: [CGPoint]) -> CGFloat {
        var all: CGFloat = 0
        for (a, b) in zip(line, line.dropFirst()) { all += distance(a, b) }
        return all
    }

    /// The beginning of a line, `most` long.
    static func start(_ line: [CGPoint], _ most: CGFloat) -> [CGPoint] {
        guard let first = line.first, most > 0 else { return [] }
        var out = [first], left = most
        for (a, b) in zip(line, line.dropFirst()) {
            let step = distance(a, b)
            if step >= left {
                if step > 0 { out.append(between(a, b, left / step)) }
                return out
            }
            left -= step
            out.append(b)
        }
        return out
    }

    /// How far a point is from a line.
    static func away(_ p: CGPoint, _ line: [CGPoint]) -> CGFloat {
        guard line.count > 1 else { return line.first.map { distance(p, $0) } ?? .infinity }
        var best = CGFloat.infinity
        for (a, b) in zip(line, line.dropFirst()) {
            let dx = b.x - a.x, dy = b.y - a.y, long = dx * dx + dy * dy
            let part = long == 0 ? 0 : min(1, max(0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / long))
            best = min(best, distance(p, CGPoint(x: a.x + part * dx, y: a.y + part * dy)))
        }
        return best
    }

    static func around(_ points: [CGPoint]) -> CGRect {
        guard let first = points.first else { return .null }
        return points.dropFirst().reduce(CGRect(origin: first, size: .zero)) { $0.union(CGRect(origin: $1, size: .zero)) }
    }

    /// Corners that a hand makes become bends.
    static func smooth(_ raw: [CGPoint], least: CGFloat) -> [CGPoint] {
        var points: [CGPoint] = []
        for p in raw where points.last.map({ distance($0, p) >= least }) ?? true { points.append(p) }
        if let last = raw.last, points.last != last { points.append(last) }
        guard points.count > 2 else { return points }
        var out = [points[0]]
        for n in 0..<(points.count - 1) {
            let a = points[max(n - 1, 0)], b = points[n], c = points[n + 1], d = points[min(n + 2, points.count - 1)]
            for step in 1...6 {
                let t = CGFloat(step) / 6
                out.append(CGPoint(x: bend(a.x, b.x, c.x, d.x, t), y: bend(a.y, b.y, c.y, d.y, t)))
            }
        }
        return out
    }
    private static func bend(_ a: CGFloat, _ b: CGFloat, _ c: CGFloat, _ d: CGFloat, _ t: CGFloat) -> CGFloat {
        let one = (c - a) * t
        let two = (2 * a - 5 * b + 4 * c - d) * t * t
        let three = (3 * b - a - 3 * c + d) * t * t * t
        return 0.5 * (2 * b + one + two + three)
    }

    /// From one end to the other; `through` is where the middle of it is.
    static func curve(_ a: CGPoint, _ b: CGPoint, through middle: CGPoint?) -> [CGPoint] {
        guard let middle else { return [a, b] }
        let pull = CGPoint(x: 2 * middle.x - (a.x + b.x) / 2, y: 2 * middle.y - (a.y + b.y) / 2)
        return (0...32).map { n in
            let t = CGFloat(n) / 32, s = 1 - t
            return CGPoint(x: s * s * a.x + 2 * s * t * pull.x + t * t * b.x, y: s * s * a.y + 2 * s * t * pull.y + t * t * b.y)
        }
    }

    static func box(_ r: CGRect) -> [CGPoint] {
        [r.origin, CGPoint(x: r.maxX, y: r.minY), CGPoint(x: r.maxX, y: r.maxY), CGPoint(x: r.minX, y: r.maxY), r.origin]
    }
    static func oval(_ r: CGRect, past: CGFloat = 0) -> [CGPoint] {
        (0...72).map { n in
            let turn = -CGFloat.pi / 2 + CGFloat(n) / 72 * (2 * .pi + past)
            return CGPoint(x: r.midX + r.width / 2 * cos(turn), y: r.midY + r.height / 2 * sin(turn))
        }
    }

    /// As by hand: it wanders a little, always the same way for the same `seed`.
    static func rough(_ line: [CGPoint], seed: Int, by far: CGFloat) -> [CGPoint] {
        let long = length(line)
        guard long > far * 4 else { return line }
        var dice = Dice(seed)
        let count = max(3, min(24, Int(long / (far * 22)) + 2))
        let off = (0...count).map { _ in CGPoint(x: dice.roll() * far, y: dice.roll() * far) }
        var out: [CGPoint] = [], gone: CGFloat = 0, before = line[0]
        let step = max(1, long / 160)
        for (a, b) in zip(line, line.dropFirst()) {
            let parts = max(1, Int((distance(a, b) / step).rounded(.up)))
            for n in 0..<parts {
                let p = between(a, b, CGFloat(n) / CGFloat(parts))
                gone += distance(before, p)
                before = p
                out.append(moved(p, off, gone / long))
            }
        }
        out.append(moved(line[line.count - 1], off, 1))
        return out
    }
    private static func moved(_ p: CGPoint, _ off: [CGPoint], _ part: CGFloat) -> CGPoint {
        let at = min(max(part, 0), 1) * CGFloat(off.count - 1), n = min(Int(at), off.count - 2)
        let t = at - CGFloat(n), soft = t * t * (3 - 2 * t)
        let by = between(off[n], off[n + 1], soft)
        return CGPoint(x: p.x + by.x, y: p.y + by.y)
    }

    /// -1 to 1, the same row for the same seed.
    struct Dice {
        private var state: UInt64
        init(_ seed: Int) { state = (UInt64(bitPattern: Int64(seed)) &* 0x9E37_79B9_7F4A_7C15 &+ 0xD1B5_4A32_D192_ED03) | 1 }
        mutating func roll() -> CGFloat {
            state ^= state << 13
            state ^= state >> 7
            state ^= state << 17
            return CGFloat(state % 20001) / 10000 - 1
        }
    }

    /// What a hand meant to draw: a straight line, an oval or a box. nil: something else.
    static func meant(_ ink: [CGPoint]) -> (kind: Kind, points: [CGPoint])? {
        guard ink.count > 3, let a = ink.first, let b = ink.last else { return nil }
        let long = length(ink), room = around(ink)
        guard long > 0, max(room.width, room.height) > 0 else { return nil }
        if distance(a, b) / long > 0.92 { return (.line, [a, b]) }
        guard distance(a, b) < 0.22 * long, min(room.width, room.height) > 0.12 * max(room.width, room.height) else { return nil }
        var twice: CGFloat = 0
        for (p, q) in zip(ink, Array(ink.dropFirst()) + [a]) { twice += p.x * q.y - q.x * p.y }
        let full = abs(twice) / 2 / (room.width * room.height)
        guard full > 0.62 else { return nil }                     // (a triangle, a star, a scribble)
        let corners = [room.origin, CGPoint(x: room.maxX, y: room.maxY)]
        return (full > 0.87 ? .box : .oval, corners)
    }

    /// `b` moved so that it goes straight, or at 45 degrees, from `a`.
    static func straight(_ a: CGPoint, _ b: CGPoint) -> CGPoint {
        let turn = (atan2(b.y - a.y, b.x - a.x) / (.pi / 4)).rounded() * (.pi / 4), far = distance(a, b)
        return CGPoint(x: a.x + cos(turn) * far, y: a.y + sin(turn) * far)
    }
    /// `b` moved so that both sides are as long.
    static func even(_ a: CGPoint, _ b: CGPoint) -> CGPoint {
        let side = max(abs(b.x - a.x), abs(b.y - a.y))
        return CGPoint(x: a.x + (b.x < a.x ? -side : side), y: a.y + (b.y < a.y ? -side : side))
    }
}

/// How big things are drawn on a picture of this size, so that they can be read when it is looked at as a whole.
struct Measure {
    let unit: CGFloat
    init(_ size: CGSize) {
        let least = min(size.width, size.height)
        unit = max(1, min((size.width * size.height).squareRoot() / 900, least / 350))
    }
    static let steps: [CGFloat] = [0.6, 1, 1.8]
    func size(_ kind: Kind, _ step: Int) -> CGFloat {
        let times = Measure.steps[min(max(step, 0), 2)]
        switch kind {
        case .marker: return 20 * unit * times
        case .text: return 22 * unit * times
        case .number: return 30 * unit * times
        case .stamp: return 46 * unit * times
        default: return 4.5 * unit * times
        }
    }
    /// The step that is nearest to a size, for the buttons.
    func step(_ mark: Mark) -> Int {
        (0...2).min { abs(size(mark.kind, $0) - mark.size) < abs(size(mark.kind, $1) - mark.size) } ?? 1
    }
}
