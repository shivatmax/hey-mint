// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Under a video: small pictures of it with both ends to cut, and a bar for each mark, to say when it shows.

import AppKit

@MainActor
final class Reel: NSView {
    static let high: CGFloat = 86
    private let paper: Paper, seconds: Double, last: Double
    var pictures: [CGImage] = [] { didSet { needsDisplay = true } }
    /// Where the video is, in its own time.
    var now = 0.0 { didSet { needsDisplay = true } }
    /// While it plays: where that is in the new video, which may stand still.
    var playing: Double? { didSet { needsDisplay = true } }
    var isLocked = false                                     // a video is being made of it
    var picked: Int? { didSet { needsDisplay = true } }
    var onSeek: ((Double, Bool) -> Void)?, onPick: ((Int?) -> Void)?

    private enum Grab { case head, from, to, bar(Int, Double), ends(Int), begins(Int) }
    private var grab: Grab?

    init(_ paper: Paper, seconds: Double, last: Double) {
        (self.paper, self.seconds, self.last) = (paper, seconds, last)
        super.init(frame: .zero)
        setAccessibilityElement(true)
        setAccessibilityRole(.slider)
        setAccessibilityLabel("Where the video is")
    }
    required init?(coder: NSCoder) { nil }
    override var isFlipped: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func accessibilityValue() -> Any? { "\(Times.words(now)) of \(Times.words(seconds))" }
    override func accessibilityPerformIncrement() -> Bool { onSeek?(min(last, now + 1), true); return true }
    override func accessibilityPerformDecrement() -> Bool { onSeek?(max(0, now - 1), true); return true }

    // --- where a time is. The whole video is shown, with the places where it stands still

    private var times: Times { Times(paper.sheet.marks, cut: 0...seconds) }
    private var trim: ClosedRange<Double> { paper.sheet.trim ?? 0...seconds }
    private var track: NSRect { NSRect(x: 10, y: 4, width: max(1, bounds.width - 20), height: 38) }
    private func x(_ made: Double, _ times: Times) -> CGFloat { track.minX + track.width * CGFloat(made / max(times.length, 0.001)) }
    private func made(_ x: CGFloat, _ times: Times) -> Double { Double((x - track.minX) / track.width) * times.length }

    private func bar(_ mark: Mark, _ row: Int, _ times: Times) -> NSRect? {
        guard let when = times.shows(mark) else { return nil }
        let from = x(when.lowerBound, times), to = x(when.upperBound, times)
        return NSRect(x: from, y: track.maxY + 7 + CGFloat(row) * 11, width: max(8, to - from), height: 8)
    }
    /// Each in the first row where there is room; three rows, then they share the last.
    private func bars(_ times: Times) -> [(mark: Mark, rect: NSRect)] {
        var ends = [CGFloat](repeating: -1, count: 3)
        return paper.sheet.marks.compactMap { mark in
            guard let rect = bar(mark, 0, times) else { return nil }
            let row = ends.firstIndex { $0 <= rect.minX } ?? 2
            ends[row] = max(ends[row], rect.maxX + 2)
            return bar(mark, row, times).map { (mark, $0) }
        }
    }

    override func draw(_ dirty: NSRect) {
        guard let context = NSGraphicsContext.current?.cgContext else { return }
        let times = times, track = track
        context.saveGState()
        context.addPath(Painter.soft(track, 7))
        context.clip()
        context.setFillColor(CGColor(gray: 1, alpha: 0.08))
        context.fill([track])
        if !pictures.isEmpty {
            let wide = track.width / CGFloat(pictures.count)
            for (n, picture) in pictures.enumerated() {
                let room = NSRect(x: track.minX + CGFloat(n) * wide, y: track.minY, width: wide, height: track.height)
                let times = max(room.width / CGFloat(picture.width), room.height / CGFloat(picture.height))
                let big = CGSize(width: CGFloat(picture.width) * times, height: CGFloat(picture.height) * times)
                context.saveGState()
                context.clip(to: [room])
                Painter.draw(picture, in: CGRect(x: room.midX - big.width / 2, y: room.midY - big.height / 2, width: big.width, height: big.height), context)
                context.restoreGState()
            }
        }
        let from = x(times.made(trim.lowerBound), times), to = x(times.made(trim.upperBound, after: trim.upperBound >= seconds), times)
        context.setFillColor(CGColor(gray: 0, alpha: 0.65))
        context.fill([NSRect(x: track.minX, y: track.minY, width: from - track.minX, height: track.height), NSRect(x: to, y: track.minY, width: track.maxX - to, height: track.height)])
        for hold in times.holds {                             // (where it stands still)
            let start = x(times.made(hold.at), times), end = x(times.made(hold.at) + hold.long, times)
            context.setFillColor(Look.green.withAlphaComponent(0.34).cgColor)
            context.fill([NSRect(x: start, y: track.minY, width: end - start, height: track.height)])
        }
        context.restoreGState()
        context.setStrokeColor(Look.green.cgColor)
        context.setLineWidth(2)
        context.addPath(Painter.soft(NSRect(x: from, y: track.minY, width: max(4, to - from), height: track.height), 7))
        context.strokePath()
        for (edge, inside) in [(from, CGFloat(1)), (to, CGFloat(-1))] {
            context.setFillColor(Look.green.cgColor)
            context.addPath(Painter.soft(NSRect(x: min(edge, edge + 7 * inside), y: track.minY, width: 7, height: track.height), 3))
            context.fillPath()
        }
        for (mark, rect) in bars(times) {
            let hides = mark.kind == .hide || mark.kind == .light || mark.kind == .stamp
            context.setFillColor(hides ? CGColor(gray: 0.65, alpha: 1) : mark.tint.color())
            context.addPath(Painter.soft(rect, 4))
            context.fillPath()
            context.setStrokeColor(mark.id == picked ? CGColor(gray: 1, alpha: 1) : CGColor(gray: 1, alpha: 0.25))
            context.setLineWidth(mark.id == picked ? 2 : 1)
            context.addPath(Painter.soft(rect, 4))
            context.strokePath()
        }
        let head = x(playing ?? times.made(now), times)
        context.setFillColor(CGColor(gray: 1, alpha: 1))
        context.addPath(Painter.soft(NSRect(x: head - 1.25, y: track.minY - 4, width: 2.5, height: track.height + 8), 1.2))
        context.fillPath()
    }

    // --- the hand

    override func mouseDown(with event: NSEvent) { down(convert(event.locationInWindow, from: nil)) }
    override func mouseDragged(with event: NSEvent) { drag(convert(event.locationInWindow, from: nil)) }
    override func mouseUp(with event: NSEvent) { up(convert(event.locationInWindow, from: nil)) }

    func down(_ p: NSPoint) {
        guard !isLocked else { return }
        let times = times
        paper.begin()
        if p.y > track.maxY + 3 {
            let near = bars(times).last { $0.rect.insetBy(dx: -4, dy: -2).contains(p) }
            onPick?(near?.mark.id)
            guard let near else { return }
            let edge = min(7, near.rect.width / 3)
            if p.x > near.rect.maxX - edge { grab = .ends(near.mark.id) }
            else if p.x < near.rect.minX + edge, !near.mark.holds { grab = .begins(near.mark.id) }
            else { grab = .bar(near.mark.id, times.video(made(p.x, times)).time - near.mark.from) }
            return
        }
        let from = x(times.made(trim.lowerBound), times), to = x(times.made(trim.upperBound, after: trim.upperBound >= seconds), times)
        if abs(p.x - from - 3) < 8 { grab = .from } else if abs(p.x - to + 3) < 8 { grab = .to } else {
            grab = .head
            drag(p)
        }
    }

    func drag(_ p: NSPoint) {
        guard !isLocked else { return }
        let times = times, here = min(max(made(p.x, times), 0), times.length), time = min(times.video(here).time, seconds)
        switch grab {
        case .head: onSeek?(min(time, last), false)
        case .from:
            let to = trim.upperBound, from = min(time, to - 0.2)
            cut(max(0, from), to)
            onSeek?(min(max(0, from), last), false)
        case .to:
            let from = trim.lowerBound, to = max(time, from + 0.2)
            cut(from, min(seconds, to))
            onSeek?(min(to, last), false)
        case .ends(let id):
            guard let mark = paper.mark(id) else { return }
            if mark.holds {                                   // (it makes the video longer, so its own length is no measure while it is pulled)
                let begins = times.made(mark.from), wide = Double(track.width), before = times.length - mark.length
                let part = Double(p.x - track.minX) / wide
                let long = part < 0.98 ? (part * before - begins) / (1 - part) : mark.length
                paper.change(id) { $0.to = $0.from + min(max(0.5, long), 30) }
            } else { paper.change(id) { $0.to = min(max($0.from + 0.2, time), seconds) } }
        case .begins(let id): paper.change(id) { $0.from = max(0, min(time, $0.to - 0.2)) }
        case .bar(let id, let off):
            guard let mark = paper.mark(id) else { return }
            let long = mark.length, from = min(max(0, time - off), mark.holds ? last : max(0, seconds - long))
            paper.change(id) { ($0.from, $0.to) = (from, from + long) }
        case nil: return
        }
        needsDisplay = true
    }

    private func cut(_ from: Double, _ to: Double) {
        guard to - from >= min(0.2, seconds) - 0.0001 else { return }
        paper.change { $0.trim = from <= 0.01 && to >= seconds - 0.01 ? nil : from...to }
    }

    func up(_ p: NSPoint) {
        if grab != nil { onSeek?(now, true) }
        grab = nil
        paper.end()
        needsDisplay = true
    }
}
