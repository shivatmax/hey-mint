// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The picture in the middle of the window. What is on it can be taken and moved: marks, words, the camera, where a zoom goes, the crop.

import AppKit
import AVFoundation
import Combine
import SwiftUI

@MainActor
final class Stage: NSView {
    private let editor: Editor, screen = AVPlayerLayer(), still = CALayer(), over = CAShapeLayer(), knobs = CAShapeLayer(), dim = CAShapeLayer()
    private var bag: Set<AnyCancellable> = []
    private var grab: Grab?, from = CGPoint.zero, was = Project(), lock: CGFloat?
    /// The crop that is being made: parts of the footage as it is shown.
    private(set) var crop = CGRect(x: 0, y: 0, width: 1, height: 1)

    private enum Grab { case mark(String), corner(String, Int), bubble, bubbleSize, lines, aim(String), crop, cropEdge(Int) }

    init(_ editor: Editor) {
        self.editor = editor
        super.init(frame: .zero)
        wantsLayer = true
        layer?.addSublayer(screen)
        layer?.addSublayer(still)
        layer?.addSublayer(dim)
        layer?.addSublayer(over)
        layer?.addSublayer(knobs)
        screen.player = editor.player
        screen.videoGravity = .resizeAspect
        still.contentsGravity = .resize
        dim.fillRule = .evenOdd
        dim.fillColor = NSColor.black.withAlphaComponent(0.6).cgColor
        over.fillColor = nil
        over.strokeColor = Look.mint.cgColor
        over.lineWidth = 1.5
        knobs.fillColor = .white
        knobs.strokeColor = Look.mint.cgColor
        knobs.lineWidth = 1.5
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel("Preview")
        editor.objectWillChange.sink { [weak self] _ in DispatchQueue.main.async { MainActor.assumeIsolated { self?.needsLayout = true } } }.store(in: &bag)
        editor.head.objectWillChange.sink { [weak self] _ in DispatchQueue.main.async { MainActor.assumeIsolated { if self?.editor.pick != Pick.none, self?.editor.plays == false { self?.outline() } } } }.store(in: &bag)
        editor.$cropping.removeDuplicates().sink { [weak self] n in MainActor.assumeIsolated { self?.beginCrop(n) } }.store(in: &bag)
        registerForDraggedTypes([.fileURL])
    }
    required init?(coder: NSCoder) { nil }

    override var isFlipped: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    /// The finished frame inside the view.
    var frameBox: CGRect {
        let size: CGSize
        if let n = editor.cropping, editor.project.sources.indices.contains(n) {
            var source = editor.project.sources[n]
            source.crop = [0, 0, 1, 1]
            size = Plan.used(source)
        } else { size = Plan.natural(editor.project) }
        let room = bounds.insetBy(dx: 18, dy: 14), part = min(room.width / size.width, room.height / size.height)
        guard part > 0, part.isFinite else { return .zero }
        return CGRect(x: room.midX - size.width * part / 2, y: room.midY - size.height * part / 2, width: size.width * part, height: size.height * part)
    }

    override func layout() {
        super.layout()
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        let box = frameBox
        screen.frame = box
        still.frame = box
        still.contents = editor.picture
        still.isHidden = editor.picture == nil
        screen.isHidden = editor.cropping != nil || editor.project.isPicture
        for one in [over, knobs, dim] { one.frame = bounds }
        CATransaction.commit()
        let short = min(box.width, box.height) * (window?.backingScaleFactor ?? 2)
        if editor.cropping == nil, short > 100 { let to = min(1440, max(480, (short / 120).rounded(.up) * 120)); if to != editor.short { DispatchQueue.main.async { [editor] in MainActor.assumeIsolated { editor.short = to } } } }
        outline()
    }

    // --- what is picked

    private func mark(_ id: String) -> Mark? { editor.project.marks.first { $0.id == id } }

    /// Where a mark is in the view.
    private func box(_ mark: Mark) -> CGRect? {
        let frame = frameBox, scene = editor.scene, part = frame.width / scene.plan.canvas.width
        var place: CGRect
        if mark.sticks {
            guard let (source, card, _) = scene.card(editor.head.time), source.id == mark.source else { return nil }
            place = scene.markBox(mark, source, card)
        } else {
            let size = scene.floating(mark).extent.size
            let w = mark.kind == "image" ? mark.w * scene.plan.canvas.width : size.width, h = mark.kind == "image" ? w * size.height / max(1, size.width) : size.height
            place = CGRect(x: mark.x * scene.plan.canvas.width - w / 2, y: mark.y * scene.plan.canvas.height - h / 2, width: w, height: h)
        }
        return CGRect(x: frame.minX + place.origin.x * part, y: frame.minY + place.origin.y * part, width: place.size.width * part, height: place.size.height * part)
    }

    private func isShown(_ mark: Mark) -> Bool { editor.project.times(from: mark.from, to: mark.to, in: mark.source).contains { editor.head.time >= $0.lowerBound - 0.001 && editor.head.time <= $0.upperBound } }

    private var bubbleBox: CGRect? {
        guard editor.project.bubble.show, let spot = editor.scene.spot(editor.head.time), spot.source.camera != nil else { return nil }
        let frame = frameBox, scene = editor.scene, part = frame.width / scene.plan.canvas.width, box = scene.bubbleBox(scene.camera.at(editor.head.time).zoom)
        return CGRect(x: frame.minX + box.minX * part, y: frame.minY + box.minY * part, width: box.width * part, height: box.height * part)
    }

    private var linesBox: CGRect? {
        guard editor.project.lines.show, editor.scene.lines.contains(where: { editor.head.time >= $0.from && editor.head.time < $0.to }) else { return nil }
        let frame = frameBox, high = Scene.textSize(frame.size) * editor.project.lines.size * 2
        return CGRect(x: frame.minX + frame.width * 0.08, y: min(frame.maxY - high, frame.minY + editor.project.lines.y * frame.height - high / 2), width: frame.width * 0.84, height: high)
    }

    /// Where a zoom that doesn't follow looks at.
    private func aim(_ zoom: Zoom) -> CGPoint? {
        guard !zoom.follow, let (source, card, _) = editor.scene.card(editor.head.time), source.id == zoom.source else { return nil }
        let at = Plan.inside(source, zoom.x, zoom.y), frame = frameBox, part = frame.width / editor.scene.plan.canvas.width
        return CGPoint(x: frame.minX + (card.minX + at.0 * card.width) * part, y: frame.minY + (card.minY + at.1 * card.height) * part)
    }

    private static func corners(_ box: CGRect) -> [CGPoint] { let b = box.standardized; return [CGPoint(x: b.minX, y: b.minY), CGPoint(x: b.maxX, y: b.minY), CGPoint(x: b.maxX, y: b.maxY), CGPoint(x: b.minX, y: b.maxY)] }

    private func ends(_ mark: Mark, _ box: CGRect) -> [CGPoint] {
        mark.kind == "arrow" ? [box.origin, CGPoint(x: box.origin.x + box.size.width, y: box.origin.y + box.size.height)] : mark.kind == "text" ? [CGPoint(x: box.maxX, y: box.maxY)] : Self.corners(box)
    }

    private func outline() {
        let line = CGMutablePath(), dots = CGMutablePath()
        func dot(_ p: CGPoint) { dots.addEllipse(in: CGRect(x: p.x - 5, y: p.y - 5, width: 10, height: 10)) }
        dim.path = nil
        if editor.cropping != nil {
            let box = cropBox, cut = CGMutablePath()
            cut.addRect(frameBox)
            cut.addRect(box)
            dim.path = cut
            line.addRect(box)
            for n in 1...2 {
                line.move(to: CGPoint(x: box.minX + box.width * CGFloat(n) / 3, y: box.minY)); line.addLine(to: CGPoint(x: box.minX + box.width * CGFloat(n) / 3, y: box.maxY))
                line.move(to: CGPoint(x: box.minX, y: box.minY + box.height * CGFloat(n) / 3)); line.addLine(to: CGPoint(x: box.maxX, y: box.minY + box.height * CGFloat(n) / 3))
            }
            Self.corners(box).forEach(dot)
        } else if !editor.plays {
            switch editor.pick {
            case .mark(let id):
                guard let mark = mark(id), isShown(mark), let box = box(mark) else { break }
                if mark.kind != "arrow" { line.addRoundedRect(in: box.standardized.insetBy(dx: -3, dy: -3), cornerWidth: 5, cornerHeight: 5) }
                ends(mark, box).forEach(dot)
            case .bubble: if let box = bubbleBox { line.addRoundedRect(in: box.insetBy(dx: -3, dy: -3), cornerWidth: 5, cornerHeight: 5); dot(CGPoint(x: box.maxX + 3, y: box.maxY + 3)) }
            case .lines: if let box = linesBox { line.addRoundedRect(in: box, cornerWidth: 5, cornerHeight: 5) }
            case .zoom(let id):
                if let zoom = editor.project.zooms.first(where: { $0.id == id }), let p = aim(zoom) { line.addEllipse(in: CGRect(x: p.x - 22, y: p.y - 22, width: 44, height: 44)); dot(p) }
            default: break
            }
        }
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        (over.path, knobs.path) = (line, dots)
        CATransaction.commit()
    }

    // --- cropping

    private var cropBox: CGRect { let f = frameBox; return CGRect(x: f.minX + crop.minX * f.width, y: f.minY + crop.minY * f.height, width: crop.width * f.width, height: crop.height * f.height) }

    private func beginCrop(_ n: Int?) {
        lock = nil
        guard let n, editor.project.sources.indices.contains(n) else { return }
        let source = editor.project.sources[n], c = source.crop
        // (what is shown is mirrored already)
        crop = CGRect(x: source.mirror ? 1 - c[0] - c[2] : c[0], y: c[1], width: c[2], height: c[3])
    }

    /// A shape for the crop: width by height, or nil for any.
    func shape(_ ratio: CGFloat?) {
        lock = ratio
        guard let ratio else { return }
        let f = frameBox, own = f.width / f.height, wide = min(1, ratio / own), high = min(1, own / ratio)
        crop = CGRect(x: min(1 - wide, max(0, crop.midX - wide / 2)), y: min(1 - high, max(0, crop.midY - high / 2)), width: wide, height: high)
        outline()
    }
    func whole() { lock = nil; crop = CGRect(x: 0, y: 0, width: 1, height: 1); outline() }

    func applyCrop() {
        guard let n = editor.cropping else { return }
        let c = crop
        editor.crop(false)
        editor.change("") { project in
            guard project.sources.indices.contains(n) else { return }
            project.sources[n].crop = [project.sources[n].mirror ? 1 - c.minX - c.width : c.minX, c.minY, c.width, c.height].map { (Double($0) * 10000).rounded() / 10000 }
        }
    }

    private func dragCrop(_ p: CGPoint) {
        let f = frameBox, d = CGPoint(x: (p.x - from.x) / f.width, y: (p.y - from.y) / f.height), old = cropWas
        switch grab {
        case .crop: crop.origin = CGPoint(x: min(1 - old.width, max(0, old.minX + d.x)), y: min(1 - old.height, max(0, old.minY + d.y)))
        case .cropEdge(let n):
            let left = n == 0 || n == 3, top = n < 2
            var x0 = old.minX, x1 = old.maxX, y0 = old.minY, y1 = old.maxY
            if left { x0 = min(x1 - 0.04, max(0, x0 + d.x)) } else { x1 = max(x0 + 0.04, min(1, x1 + d.x)) }
            if top { y0 = min(y1 - 0.04, max(0, y0 + d.y)) } else { y1 = max(y0 + 0.04, min(1, y1 + d.y)) }
            if let lock {
                let own = f.width / f.height, high = (x1 - x0) * own / lock, room = top ? y1 : 1 - y0, h = min(high, room), w = h * lock / own
                if left { x0 = x1 - w } else { x1 = x0 + w }
                if top { y0 = y1 - h } else { y1 = y0 + h }
            }
            crop = CGRect(x: x0, y: y0, width: x1 - x0, height: y1 - y0)
        default: break
        }
        outline()
    }
    private var cropWas = CGRect.zero

    // --- the mouse

    override func mouseDown(with event: NSEvent) {
        window?.makeFirstResponder(self)
        let p = convert(event.locationInWindow, from: nil)
        (from, was, grab, cropWas) = (p, editor.project, nil, crop)
        func near(_ q: CGPoint, _ far: CGFloat = 12) -> Bool { hypot(p.x - q.x, p.y - q.y) < far }
        if editor.cropping != nil {
            if let n = Self.corners(cropBox).firstIndex(where: { near($0, 16) }) { grab = .cropEdge(n) } else if cropBox.contains(p) { grab = .crop }
            return
        }
        if editor.plays { return editor.pause() }
        switch editor.pick {
        case .mark(let id): if let mark = mark(id), isShown(mark), let box = box(mark), let n = ends(mark, box).firstIndex(where: { near($0) }) { grab = .corner(id, n); return }
        case .bubble: if let box = bubbleBox, near(CGPoint(x: box.maxX + 3, y: box.maxY + 3)) { grab = .bubbleSize; return }
        case .zoom(let id): if let zoom = editor.project.zooms.first(where: { $0.id == id }), let at = aim(zoom), near(at, 24) { grab = .aim(id); return }
        default: break
        }
        for mark in editor.project.marks.reversed() where isShown(mark) {
            guard let box = box(mark) else { continue }
            let hit = mark.kind == "arrow" ? Self.far(p, box) < 12 : box.standardized.insetBy(dx: -4, dy: -4).contains(p)
            if hit { editor.pick = .mark(mark.id); grab = .mark(mark.id); if event.clickCount == 2, mark.kind == "text" { editor.typing = true }; return }
        }
        if let box = bubbleBox, box.contains(p) { editor.pick = .bubble; grab = .bubble; return }
        if let box = linesBox, box.contains(p) { editor.pick = .lines; grab = .lines; return }
        editor.pick = .none
        if event.clickCount == 1, frameBox.contains(p), !editor.project.isPicture { editor.toggle() }
    }

    /// How far a point is from the line an arrow makes.
    private static func far(_ p: CGPoint, _ box: CGRect) -> CGFloat {
        let a = box.origin, d = CGPoint(x: box.size.width, y: box.size.height), long = d.x * d.x + d.y * d.y
        let t = long > 0 ? min(1, max(0, ((p.x - a.x) * d.x + (p.y - a.y) * d.y) / long)) : 0
        return hypot(p.x - a.x - t * d.x, p.y - a.y - t * d.y)
    }

    override func mouseDragged(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil), frame = frameBox
        guard let grab, frame.width > 0 else { return }
        switch grab {
        case .crop, .cropEdge: return dragCrop(p)
        default: break
        }
        let dx = (p.x - from.x) / frame.width, dy = (p.y - from.y) / frame.height
        func snapped(_ v: Double) -> Double { abs(v - 0.5) < 0.012 ? 0.5 : v }
        func keep(_ v: Double) -> Double { min(1, max(0, v)) }
        /// The same distance, in parts of the footage.
        func inFootage(_ mark: Mark) -> (Double, Double)? {
            guard let (source, card, _) = editor.scene.card(editor.head.time) else { return nil }
            let part = editor.scene.plan.canvas.width / frame.width
            let a = Plan.outside(source, 0, 0), b = Plan.outside(source, (p.x - from.x) * part / card.width, (p.y - from.y) * part / card.height)
            return (b.0 - a.0, b.1 - a.1)
        }
        switch grab {
        case .mark(let id):
            guard let old = was.marks.first(where: { $0.id == id }) else { return }
            let by = old.sticks ? inFootage(old) ?? (0, 0) : (Double(dx), Double(dy))
            editor.change("mark-\(id)") { project in
                guard let n = project.marks.firstIndex(where: { $0.id == id }) else { return }
                (project.marks[n].x, project.marks[n].y) = old.sticks ? (keep(old.x + by.0), keep(old.y + by.1)) : (snapped(keep(old.x + by.0)), snapped(keep(old.y + by.1)))
            }
        case .corner(let id, let n):
            guard let old = was.marks.first(where: { $0.id == id }) else { return }
            if !old.sticks {
                guard let box = box(old) else { return }
                let middle = CGPoint(x: frame.minX + old.x * frame.width, y: frame.minY + old.y * frame.height)
                let grown = max(0.15, hypot(p.x - middle.x, p.y - middle.y) / max(8, hypot(from.x - middle.x, from.y - middle.y)))
                _ = box
                return editor.change("mark-\(id)") { project in
                    guard let m = project.marks.firstIndex(where: { $0.id == id }) else { return }
                    if old.kind == "image" { project.marks[m].w = min(1.5, max(0.02, old.w * grown)) } else { project.marks[m].size = min(6, max(0.3, old.size * grown)) }
                }
            }
            guard let by = inFootage(old), let source = was.source(old.source) else { return }
            var (x0, y0, x1, y1) = (old.x - old.w / 2, old.y - old.h / 2, old.x + old.w / 2, old.y + old.h / 2)
            if old.kind == "arrow" { if n == 0 { x0 += by.0; y0 += by.1 } else { x1 += by.0; y1 += by.1 } } else {
                // which corner of the footage it is, when that is turned or mirrored
                let mid = Plan.inside(source, old.x, old.y), here = [(-1.0, -1.0), (1, -1), (1, 1), (-1, 1)][n], corner = Plan.outside(source, mid.0 + here.0 * 0.01, mid.1 + here.1 * 0.01)
                if corner.0 < old.x { x0 = min(x1 - 0.01, x0 + by.0) } else { x1 = max(x0 + 0.01, x1 + by.0) }
                if corner.1 < old.y { y0 = min(y1 - 0.01, y0 + by.1) } else { y1 = max(y0 + 0.01, y1 + by.1) }
            }
            editor.change("mark-\(id)") { project in
                guard let m = project.marks.firstIndex(where: { $0.id == id }) else { return }
                (project.marks[m].x, project.marks[m].y, project.marks[m].w, project.marks[m].h) = ((x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0)
            }
        case .bubble: editor.change("bubble") { ($0.bubble.x, $0.bubble.y) = (keep(self.was.bubble.x + dx), keep(self.was.bubble.y + dy)) }
        case .bubbleSize: editor.change("bubble") { $0.bubble.size = min(0.8, max(0.08, self.was.bubble.size + Double(max(dx * frame.width, dy * frame.height) * 1.2 / min(frame.width, frame.height)))) }
        case .lines: editor.change("lines") { $0.lines.y = min(0.95, max(0.06, self.was.lines.y + dy)) }
        case .aim(let id):
            guard let old = was.zooms.first(where: { $0.id == id }), let by = inFootage(Mark()) else { return }
            editor.change("zoom-\(id)") { project in
                guard let n = project.zooms.firstIndex(where: { $0.id == id }) else { return }
                (project.zooms[n].x, project.zooms[n].y) = (keep(old.x + by.0), keep(old.y + by.1))
            }
        default: break
        }
    }

    override func mouseUp(with event: NSEvent) { grab = nil }

    // --- files that are dropped on it

    private func files(_ info: NSDraggingInfo) -> [URL] { info.draggingPasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? [] }
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { files(sender).isEmpty || editor.cropping != nil || !editor.takesFiles ? [] : .copy }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let files = files(sender)
        guard !files.isEmpty, editor.cropping == nil, editor.takesFiles else { return false }
        DispatchQueue.main.async { [editor] in MainActor.assumeIsolated { editor.add(files) } }
        return true
    }
}

struct StageView: NSViewRepresentable {
    let stage: Stage
    func makeNSView(context: Context) -> Stage { stage }
    func updateNSView(_ view: Stage, context: Context) {}
}
