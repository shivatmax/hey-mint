// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The timeline under the picture: the clips with their sound, the zooms, and what was added. Everything on it can be dragged.

import AppKit
import Combine
import SwiftUI

@MainActor
final class Timeline: NSView {
    static let ruler: CGFloat = 22, tall: CGFloat = 54, row: CGFloat = 24, gap: CGFloat = 6, edge: CGFloat = 16
    private let editor: Editor, needle = CALayer(), knob = CAShapeLayer()
    private var bag: Set<AnyCancellable> = []
    private var scale: CGFloat = 0, left: CGFloat = 0              // points for a second; how far it is scrolled. 0: all of it fits
    private var held: CGFloat?                                      // while something is dragged the scale stays, so what is dragged stays under the pointer
    private var grab: Grab?, from = CGPoint.zero, was = Project(), slot: Int?, hint: String?

    private enum Grab: Equatable { case head, clip(Int), clipEdge(Int, Bool), item(Item, Int) }          // 0: all of it, -1: its beginning, 1: its end
    private enum Item: Equatable { case zoom(String), mark(String) }

    init(_ editor: Editor) {
        self.editor = editor
        super.init(frame: .zero)
        wantsLayer = true
        layerContentsRedrawPolicy = .onSetNeedsDisplay
        needle.backgroundColor = NSColor.white.cgColor
        needle.zPosition = 5
        knob.fillColor = NSColor.white.cgColor
        knob.zPosition = 6
        knob.path = CGPath(roundedRect: CGRect(x: -5, y: 3, width: 11, height: 15), cornerWidth: 4, cornerHeight: 4, transform: nil)
        layer?.addSublayer(needle)
        layer?.addSublayer(knob)
        editor.objectWillChange.sink { [weak self] _ in DispatchQueue.main.async { MainActor.assumeIsolated { self?.needsDisplay = true; self?.place() } } }.store(in: &bag)
        editor.head.objectWillChange.sink { [weak self] _ in DispatchQueue.main.async { MainActor.assumeIsolated { self?.place(); self?.chase() } } }.store(in: &bag)
        setAccessibilityElement(true)
        setAccessibilityRole(.slider)
        setAccessibilityLabel("Timeline")
    }
    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func accessibilityValue() -> Any? { Clock.words(editor.head.time, tenths: true) }

    private var fits: CGFloat { max(0.5, (bounds.width - 2 * Self.edge) / max(0.2, editor.project.long)) }
    private var each: CGFloat { held ?? (scale == 0 ? fits : max(scale, fits)) }
    private var widest: CGFloat { max(0, editor.project.long * each - (bounds.width - 2 * Self.edge)) }
    private func x(_ time: Double) -> CGFloat { Self.edge + time * each - left }
    private func time(_ x: CGFloat) -> Double { Double((x - Self.edge + left) / each) }

    /// Closer or further; the playhead stays where it is.
    func zoom(_ by: CGFloat, at spot: CGFloat? = nil) {
        guard held == nil else { return }
        let at = spot ?? x(editor.head.time), moment = time(at), new = min(400, each * by)
        scale = new <= fits * 1.01 ? 0 : new
        left = min(widest, max(0, moment * each + Self.edge - at))
        needsDisplay = true
        place()
    }

    override func layout() { super.layout(); left = min(widest, max(0, left)); needsDisplay = true; place() }

    private func place() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let at = x(editor.head.time)
        needle.frame = CGRect(x: at - 0.75, y: 14, width: 1.5, height: max(0, bounds.height - 16))
        knob.position = CGPoint(x: at - 0.5, y: 0)
        CATransaction.commit()
    }

    /// While it plays the playhead stays in view.
    private func chase() {
        guard editor.plays, scale > 0 else { return }
        let at = x(editor.head.time)
        if at > bounds.width - 40 || at < 0 { left = min(widest, max(0, left + at - 60)); needsDisplay = true; place() }
    }

    // --- where things are

    private var clipsTop: CGFloat { Self.ruler + 2 }
    private var zoomsTop: CGFloat { clipsTop + Self.tall + Self.gap }
    private var hasZooms: Bool { !editor.project.isSound && !editor.project.isPicture }
    private var marksTop: CGFloat { zoomsTop + (hasZooms ? Self.row + Self.gap : 0) }

    /// Marks that are there at the same time are under each other.
    private var lanes: [[(Mark, Stretch)]] {
        var out: [[(Mark, Stretch)]] = []
        for mark in editor.project.marks {
            let times = editor.project.times(from: mark.from, to: mark.to, in: mark.source)
            guard let first = times.first, let last = times.last else { continue }
            let all = first.lowerBound...last.upperBound
            if let n = out.firstIndex(where: { $0.allSatisfy { $0.1.upperBound <= all.lowerBound + 0.001 || $0.1.lowerBound >= all.upperBound - 0.001 } }) { out[n] += times.map { (mark, $0) } } else { out.append(times.map { (mark, $0) }) }
        }
        return out
    }
    /// All of them have a bar: when there are many, each is lower.
    static func step(_ lanes: Int) -> CGFloat { lanes <= 3 ? row + 4 : max(5, 3 * (row + 4) / CGFloat(lanes)) }
    private func bar(_ times: Stretch, lane n: Int, of all: Int) -> CGRect {
        let step = Self.step(all), box = bar(times, marksTop + CGFloat(n) * step)
        return CGRect(x: box.minX, y: box.minY, width: box.width, height: min(Self.row, step - (all <= 3 ? 4 : 1.5)))
    }
    static func height(_ project: Project) -> CGFloat {
        let zooms = !project.isSound && !project.isPicture
        return ruler + 2 + tall + gap + (zooms ? row + gap : 0) + (row + 4) * CGFloat(max(1, min(3, lanesCount(project)))) + 8
    }
    private static func lanesCount(_ project: Project) -> Int {
        var ends: [Double] = []
        for all in project.marks.compactMap({ mark -> Stretch? in let t = project.times(from: mark.from, to: mark.to, in: mark.source); return t.first.map { $0.lowerBound...t.last!.upperBound } }).sorted(by: { $0.lowerBound < $1.lowerBound }) {
            if let n = ends.firstIndex(where: { $0 <= all.lowerBound + 0.001 }) { ends[n] = all.upperBound } else { ends.append(all.upperBound) }
        }
        return ends.count
    }

    private func clipBox(_ n: Int) -> CGRect { let a = editor.project.starts[n], b = a + editor.project.clips[n].long; return CGRect(x: x(a) + 1, y: clipsTop, width: max(2, x(b) - x(a) - 2), height: Self.tall) }
    private func bar(_ times: Stretch, _ y: CGFloat) -> CGRect { CGRect(x: x(times.lowerBound) + 1, y: y, width: max(6, x(times.upperBound) - x(times.lowerBound) - 2), height: Self.row) }

    // --- drawing

    override func draw(_ dirty: NSRect) {
        guard let context = NSGraphicsContext.current?.cgContext, !editor.project.clips.isEmpty else { return }
        rule()
        for n in editor.project.clips.indices { let box = clipBox(n); if box.maxX > 0, box.minX < bounds.width { clip(n, box, context) } }
        if hasZooms {
            let all = CGRect(x: x(0), y: zoomsTop, width: editor.project.long * each, height: Self.row)
            NSColor.white.withAlphaComponent(0.035).setFill()
            NSBezierPath(roundedRect: all, xRadius: 7, yRadius: 7).fill()
            if editor.project.zooms.isEmpty { words("Click here to zoom in", all.offsetBy(dx: max(0, -all.minX) + 4, dy: 0), Look.soft.withAlphaComponent(0.45)) }
            for zoom in editor.project.zooms { for times in editor.project.times(from: zoom.from, to: zoom.to, in: zoom.source) { item(bar(times, zoomsTop), "plus.magnifyingglass", String(format: "%.1f×", zoom.scale), Look.zoom, picked: editor.pick == .zoom(zoom.id)) } }
        }
        let lanes = lanes
        for (n, lane) in lanes.enumerated() { for (mark, times) in lane { item(bar(times, lane: n, of: lanes.count), Self.symbol(mark.kind), mark.kind == "text" ? mark.text : Self.name(mark.kind), Look.mark, picked: editor.pick == .mark(mark.id)) } }
        if let slot {
            let starts = editor.project.starts + [editor.project.long], at = x(starts[min(slot, starts.count - 1)])
            Look.mint.setFill()
            NSBezierPath(roundedRect: CGRect(x: at - 2, y: clipsTop - 2, width: 4, height: Self.tall + 4), xRadius: 2, yRadius: 2).fill()
        }
        if let hint, grab != nil {
            let text = NSAttributedString(string: hint, attributes: [.font: NSFont.monospacedDigitSystemFont(ofSize: 11, weight: .medium), .foregroundColor: NSColor.white]), size = text.size()
            let at = min(bounds.width - size.width - 12, max(4, convert(window?.mouseLocationOutsideOfEventStream ?? .zero, from: nil).x - size.width / 2))
            NSColor.black.withAlphaComponent(0.85).setFill()
            NSBezierPath(roundedRect: CGRect(x: at - 6, y: 2, width: size.width + 12, height: size.height + 4), xRadius: 6, yRadius: 6).fill()
            text.draw(at: CGPoint(x: at, y: 4))
        }
    }

    static func symbol(_ kind: String) -> String { ["text": "textformat", "arrow": "arrow.up.right", "box": "rectangle", "light": "lightbulb.max", "hide": "eye.slash", "image": "photo"][kind] ?? "circle" }
    static func name(_ kind: String) -> String { ["text": "Text", "arrow": "Arrow", "box": "Box", "light": "Spotlight", "hide": "Hidden", "image": "Picture"][kind] ?? "" }

    private func rule() {
        let steps: [Double] = [0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800], step = steps.first { CGFloat($0) * each >= 64 } ?? 3600
        var at = (max(0, time(0)) / step).rounded(.down) * step
        while at <= editor.project.long + 0.001, x(at) < bounds.width {
            NSColor.white.withAlphaComponent(0.18).setFill()
            CGRect(x: x(at), y: 15, width: 1, height: 5).fill()
            NSAttributedString(string: Clock.words(at, tenths: step < 1), attributes: [.font: NSFont.monospacedDigitSystemFont(ofSize: 9.5, weight: .regular), .foregroundColor: Look.soft.withAlphaComponent(0.6)]).draw(at: CGPoint(x: x(at) + 4, y: 6))
            at += step
        }
    }

    private func words(_ text: String, _ box: CGRect, _ color: NSColor) {
        guard box.width > 26 else { return }
        let how = NSMutableParagraphStyle()
        how.lineBreakMode = .byTruncatingTail
        NSAttributedString(string: text, attributes: [.font: NSFont.systemFont(ofSize: 11, weight: .medium), .foregroundColor: color, .paragraphStyle: how]).draw(in: CGRect(x: box.minX + 6, y: box.midY - 7, width: box.width - 12, height: 15))
    }

    private func item(_ box: CGRect, _ symbol: String, _ text: String, _ color: NSColor, picked: Bool) {
        guard box.maxX > 0, box.minX < bounds.width else { return }
        let path = NSBezierPath(roundedRect: box, xRadius: min(7, box.height / 2), yRadius: min(7, box.height / 2))
        color.withAlphaComponent(picked ? 0.95 : 0.55).setFill()
        path.fill()
        if picked { NSColor.white.setStroke(); path.lineWidth = 1.5; path.stroke() }
        guard box.height > 14 else { return }
        var room = box
        if box.width > 24, let sign = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 10, weight: .semibold).applying(.init(paletteColors: [.white]))) {
            sign.draw(in: CGRect(x: box.minX + 7, y: box.midY - sign.size.height / 2, width: sign.size.width, height: sign.size.height), from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
            room = CGRect(x: box.minX + 5 + sign.size.width, y: box.minY, width: box.width - sign.size.width - 5, height: box.height)
        }
        words(text, room, .white)
    }

    private func clip(_ n: Int, _ box: CGRect, _ context: CGContext) {
        let clip = editor.project.clips[n], picked = editor.pick == .clip(clip.id)
        guard let source = editor.project.source(clip.source) else { return }
        let shape = NSBezierPath(roundedRect: box, xRadius: 9, yRadius: 9)
        NSGraphicsContext.saveGraphicsState()
        shape.addClip()
        NSColor(srgbRed: 0.13, green: 0.20, blue: 0.19, alpha: 1).setFill()
        box.fill()
        // small pictures along it
        let films = editor.films[source.id] ?? []
        if let first = films.first {
            let wide = max(24, Self.tall * CGFloat(first.width) / CGFloat(first.height))
            var at = box.minX
            while at < min(box.maxX, bounds.width) {
                if at + wide > 0 {
                    let moment = clip.from + Double((at + wide / 2 - box.minX) / each) * clip.speed, image = films[min(films.count - 1, max(0, Int(moment / max(0.01, source.length) * Double(films.count))))]
                    context.saveGState()
                    context.translateBy(x: at, y: box.maxY)
                    context.scaleBy(x: 1, y: -1)
                    context.draw(image, in: CGRect(x: 0, y: 0, width: wide, height: box.height))
                    context.restoreGState()
                }
                at += wide
            }
            NSColor.black.withAlphaComponent(0.36).setFill()
            box.fill(using: .sourceOver)
        }
        // its sound
        let peaks = editor.stuff.peaks(source.id)
        if !peaks.isEmpty {
            let high: CGFloat = films.isEmpty ? box.height * 0.8 : 22, base = films.isEmpty ? box.midY + high / 2 : box.maxY - 3, bars = NSBezierPath()
            var at = max(box.minX, (0 / 3).rounded(.down) * 3)
            while at < min(box.maxX, bounds.width) {
                let a = Int((clip.from + Double((at - box.minX) / each) * clip.speed) * Peaks.rate), b = max(a + 1, Int((clip.from + Double((at + 3 - box.minX) / each) * clip.speed) * Peaks.rate))
                if a >= 0, a < peaks.count {
                    var most: Float = 0
                    for i in stride(from: a, to: min(b, peaks.count), by: max(1, (b - a) / 24)) { most = max(most, peaks[i]) }
                    let tall = max(1, CGFloat(pow(most, 0.7)) * high)
                    bars.appendRect(films.isEmpty ? CGRect(x: at, y: base - high / 2 - tall / 2, width: 2, height: tall) : CGRect(x: at, y: base - tall, width: 2, height: tall))
                }
                at += 3
            }
            (clip.loud > 0 ? Look.mint.withAlphaComponent(0.9) : NSColor.white.withAlphaComponent(0.25)).setFill()
            bars.fill()
        }
        NSGraphicsContext.restoreGraphicsState()
        if clip.speed != 1 || clip.loud == 0, box.width > 30 {
            let text = NSAttributedString(string: [clip.speed != 1 ? Self.speed(clip.speed) : "", clip.loud == 0 ? "silent" : ""].filter { !$0.isEmpty }.joined(separator: " · "), attributes: [.font: NSFont.systemFont(ofSize: 10, weight: .semibold), .foregroundColor: NSColor.white]), size = text.size()
            if size.width + 14 < box.width {
                NSColor.black.withAlphaComponent(0.6).setFill()
                NSBezierPath(roundedRect: CGRect(x: box.minX + 5, y: box.minY + 5, width: size.width + 10, height: 15), xRadius: 7, yRadius: 7).fill()
                text.draw(at: CGPoint(x: box.minX + 10, y: box.minY + 6))
            }
        }
        (picked ? Look.mint : NSColor.white.withAlphaComponent(0.14)).setStroke()
        shape.lineWidth = picked ? 2 : 1
        shape.stroke()
        if picked, box.width > 26 {
            Look.mint.setFill()
            for at in [box.minX + 3, box.maxX - 6] { NSBezierPath(roundedRect: CGRect(x: at, y: box.midY - 9, width: 3, height: 18), xRadius: 1.5, yRadius: 1.5).fill() }
        }
    }
    static func speed(_ v: Double) -> String { v == v.rounded() ? "\(Int(v))×" : String(format: "%g×", (v * 100).rounded() / 100) }

    // --- the mouse

    private func item(at p: CGPoint) -> (Item, Int)? {
        func part(_ box: CGRect) -> Int { box.width < 18 ? 0 : p.x < box.minX + 7 ? -1 : p.x > box.maxX - 7 ? 1 : 0 }
        if hasZooms, p.y >= zoomsTop, p.y < zoomsTop + Self.row {
            for zoom in editor.project.zooms.reversed() { for times in editor.project.times(from: zoom.from, to: zoom.to, in: zoom.source) { let box = bar(times, zoomsTop); if box.insetBy(dx: -2, dy: 0).contains(p) { return (.zoom(zoom.id), part(box)) } } }
        }
        let lanes = lanes
        for (n, lane) in lanes.enumerated() { for (mark, times) in lane.reversed() { let box = bar(times, lane: n, of: lanes.count); if box.insetBy(dx: -2, dy: 0).contains(p) { return (.mark(mark.id), part(box)) } } }
        return nil
    }

    private func clip(at p: CGPoint) -> (Int, Int)? {
        guard p.y >= clipsTop, p.y < clipsTop + Self.tall, let n = editor.project.clips.indices.first(where: { clipBox($0).insetBy(dx: -1, dy: 0).contains(p) }) else { return nil }
        let box = clipBox(n)
        return (n, box.width < 26 ? 0 : p.x < box.minX + 9 ? -1 : p.x > box.maxX - 9 ? 1 : 0)
    }

    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        let p = convert(event.locationInWindow, from: nil)
        (from, was, slot, held) = (p, editor.project, nil, each)
        if p.y < Self.ruler { editor.pause(); grab = .head; editor.go(time(p.x)); return }
        if let (item, part) = item(at: p) {
            switch item { case .zoom(let id): editor.pick = .zoom(id); case .mark(let id): editor.pick = .mark(id) }
            grab = .item(item, part)
            // (what was picked is shown)
            if let times = times(item), !times.contains(where: { editor.head.time >= $0.lowerBound && editor.head.time < $0.upperBound }), let first = times.first { editor.pause(); editor.go(min(first.upperBound - 0.05, first.lowerBound + 0.6)) }
            return
        }
        if let (n, part) = clip(at: p) {
            editor.pick = .clip(editor.project.clips[n].id)
            grab = part == 0 ? .clip(n) : .clipEdge(n, part < 0)
            if part == 0 { editor.pause(); editor.go(time(p.x)) }
            return
        }
        if hasZooms, p.y >= zoomsTop, p.y < zoomsTop + Self.row, time(p.x) >= 0, time(p.x) < editor.project.long { editor.pause(); editor.addZoom(at: time(p.x)); editor.go(time(p.x) + 0.6); return }
        editor.pick = .none
        editor.pause()
        grab = .head
        editor.go(time(p.x))
    }

    private func times(_ item: Item) -> [Stretch]? {
        switch item {
        case .zoom(let id): return editor.project.zooms.first { $0.id == id }.map { editor.project.times(from: $0.from, to: $0.to, in: $0.source) }
        case .mark(let id): return editor.project.marks.first { $0.id == id }.map { editor.project.times(from: $0.from, to: $0.to, in: $0.source) }
        }
    }

    /// Near the playhead or an end of something, it goes there exactly.
    private func snapped(_ time: Double) -> Double {
        let near = Double(6 / each)
        return ([editor.head.time] + editor.project.starts).min { abs($0 - time) < abs($1 - time) }.flatMap { abs($0 - time) < near ? $0 : nil } ?? time
    }

    override func mouseDragged(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil), by = Double((p.x - from.x) / each)
        guard let grab, abs(p.x - from.x) > 2 || hint != nil || grab == .head else { return }
        switch grab {
        case .head: editor.go(time(p.x))
        case .clip(let n):
            guard was.clips.count > 1, was.clips.indices.contains(n) else { return editor.go(time(p.x)) }
            let at = time(p.x), starts = was.starts
            slot = was.clips.indices.first { at < starts[$0] + was.clips[$0].long / 2 } ?? was.clips.count
            needsDisplay = true
        case .clipEdge(let n, let first):
            guard was.clips.indices.contains(n) else { return }
            let clip = was.clips[n]
            // (only this: something else may have got ready in the meantime)
            editor.change("trim-\(clip.id)-\(first)") { project in
                guard let n = project.clips.firstIndex(where: { $0.id == clip.id }) else { return }
                (project.clips[n].from, project.clips[n].to) = (clip.from, clip.to)
                if first { project.trim(n, from: clip.from + by * clip.speed) } else { project.trim(n, to: clip.to + by * clip.speed) }
            }
            guard let n = editor.project.clips.firstIndex(where: { $0.id == clip.id }) else { return }
            hint = Clock.words(editor.project.clips[n].long, tenths: true)
            // the picture shows the new end
            let start = editor.project.starts[n]
            editor.go(first ? start : start + editor.project.clips[n].long - 0.02)
        case .item(let item, let part): drag(item, part, by)
        }
    }

    private func drag(_ item: Item, _ part: Int, _ by: Double) {
        /// The new beginning and end, in the footage. They are found by way of the timeline, as there may be cuts in between.
        func moved(_ from: Double, _ to: Double, _ source: String) -> (Double, Double)? {
            guard let footage = was.source(source), let first = was.times(from: from, to: to, in: source).first, let last = was.times(from: from, to: to, in: source).last else { return nil }
            let long = footage.isPicture ? 3600 : footage.length
            func moment(_ time: Double) -> Double? { was.spot(at: min(was.long, max(0, time))).flatMap { was.clips[$0.clip].source == source ? $0.time : nil } }
            switch part {
            case -1: return moment(snapped(first.lowerBound + by)).map { (min($0, to - 0.2), to) }
            case 1: return moment(snapped(last.upperBound + by)).map { (from, max($0, from + 0.2)) }
            default:
                guard let start = moment(first.lowerBound + by) else { return nil }
                let a = min(max(0, start), max(0, long - (to - from)))
                return (a, a + to - from)
            }
        }
        switch item {
        case .zoom(let id):
            guard let old = was.zooms.first(where: { $0.id == id }), let (a, b) = moved(old.from, old.to, old.source) else { return }
            // zooms never lie over each other
            let others = was.zooms.filter { $0.id != id && $0.source == old.source }, low = others.filter { $0.to <= old.from + 0.001 }.map(\.to).max() ?? 0, high = others.filter { $0.from >= old.to - 0.001 }.map(\.from).min() ?? .infinity
            var (from, to) = (a, b)
            if part == 0 { let long = b - a; from = min(max(low, a), high - long); to = from + long; if from < low { return } } else { from = max(low, a); to = min(high, b) }
            editor.change("zoom-\(id)") { project in if let n = project.zooms.firstIndex(where: { $0.id == id }) { (project.zooms[n].from, project.zooms[n].to, project.zooms[n].auto) = (from, to, false) } }
            hint = Clock.words(to - from, tenths: true)
        case .mark(let id):
            guard let old = was.marks.first(where: { $0.id == id }), let (from, to) = moved(old.from, old.to, old.source) else { return }
            editor.change("mark-\(id)") { project in if let n = project.marks.firstIndex(where: { $0.id == id }) { (project.marks[n].from, project.marks[n].to) = (from, to) } }
            hint = Clock.words(to - from, tenths: true)
        }
    }

    override func mouseUp(with event: NSEvent) {
        if case .clip(let n) = grab, let slot, slot != n, slot != n + 1, was.clips.map(\.id) == editor.project.clips.map(\.id) { editor.change("") { $0.move(n, to: slot) } }
        (grab, slot, hint, held) = (nil, nil, nil, nil)
        left = min(widest, max(0, left))
        needsDisplay = true
        place()
    }

    override func scrollWheel(with event: NSEvent) {
        if event.modifierFlags.contains(.command) { return zoom(1 + event.scrollingDeltaY * 0.01, at: convert(event.locationInWindow, from: nil).x) }
        guard scale > 0, held == nil else { return super.scrollWheel(with: event) }
        let by = abs(event.scrollingDeltaX) > abs(event.scrollingDeltaY) ? event.scrollingDeltaX : event.scrollingDeltaY
        left = min(widest, max(0, left - by * (event.hasPreciseScrollingDeltas ? 1 : 12)))
        needsDisplay = true
        place()
    }
    override func magnify(with event: NSEvent) { zoom(1 + event.magnification, at: convert(event.locationInWindow, from: nil).x) }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseMoved, .activeInKeyWindow, .inVisibleRect], owner: self))
    }
    override func mouseMoved(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil), edge = item(at: p).map { $0.1 != 0 } ?? clip(at: p).map { $0.1 != 0 } ?? false
        (edge ? NSCursor.resizeLeftRight : .arrow).set()
    }
}

struct TimelineView: NSViewRepresentable {
    let line: Timeline
    func makeNSView(context: Context) -> Timeline { line }
    func updateNSView(_ view: Timeline, context: Context) {}
}

@MainActor
extension Look {
    static let zoom = NSColor(srgbRed: 0.36, green: 0.52, blue: 0.95, alpha: 1), mark = NSColor(srgbRed: 0.88, green: 0.52, blue: 0.30, alpha: 1)
}
