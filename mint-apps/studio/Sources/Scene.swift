// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// How a project looks at a moment. One function draws it, for the window and for the finished video alike, so they can't differ.

import AppKit
import AVFoundation
import CoreImage
import CoreImage.CIFilterBuiltins

/// Sizes and places, in pixels of the finished picture. y goes down, as on the screen; only `Scene.draw` turns it around.
struct Plan {
    let canvas: CGSize, space: CGFloat

    static func ratio(_ shape: String) -> CGFloat? {
        let parts = shape.split(separator: ":").compactMap { Double($0) }
        return parts.count == 2 && parts[1] > 0 ? parts[0] / parts[1] : nil
    }

    /// What is used of some footage: turned and cropped.
    static func used(_ source: Source) -> CGSize {
        let side = source.turned % 2 == 1, w = side ? source.high : source.wide, h = side ? source.wide : source.high
        return CGSize(width: max(2, w * source.crop[2]), height: max(2, h * source.crop[3]))
    }

    /// Its own size, before it is made smaller or larger.
    static func natural(_ project: Project) -> CGSize {
        let shape = ratio(project.frame.shape)
        guard let first = project.clips.lazy.compactMap({ project.source($0.source) }).first(where: \.seen) else {
            let r = shape ?? 16.0 / 9
            return r >= 1 ? CGSize(width: 1080 * r, height: 1080) : CGSize(width: 1080, height: 1080 / r)
        }
        let picture = used(first), space = project.frame.fill && shape != nil ? 0 : min(picture.width, picture.height) * project.frame.space
        guard let shape else { return CGSize(width: picture.width + 2 * space, height: picture.height + 2 * space) }
        if project.frame.fill {
            return picture.width / picture.height > shape ? CGSize(width: picture.height * shape, height: picture.height) : CGSize(width: picture.width, height: picture.width / shape)
        }
        let w = picture.width + 2 * space, h = picture.height + 2 * space
        return w / h > shape ? CGSize(width: w, height: w / shape) : CGSize(width: h * shape, height: h)
    }

    /// `short`: how many pixels the shorter side has. nil: as many as the footage gives.
    static func size(_ project: Project, short: CGFloat? = nil, most: CGFloat = 7680) -> CGSize {
        let own = natural(project)
        var part = short.map { $0 / min(own.width, own.height) } ?? 1
        part = min(part, most / max(own.width, own.height))
        func even(_ v: CGFloat) -> CGFloat { max(16, (v * part / 2).rounded() * 2) }
        return CGSize(width: even(own.width), height: even(own.height))
    }

    init(_ project: Project, _ size: CGSize) {
        canvas = size
        let own = Self.natural(project), first = project.clips.lazy.compactMap { project.source($0.source) }.first(where: \.seen).map(Self.used) ?? own
        space = project.frame.fill && Self.ratio(project.frame.shape) != nil ? 0 : min(first.width, first.height) * project.frame.space * size.width / own.width
    }

    /// Where the picture is before any zoom.
    func card(_ source: Source, fill: Bool) -> CGRect {
        let picture = Self.used(source), room = CGRect(origin: .zero, size: canvas).insetBy(dx: space, dy: space)
        let part = fill ? max(room.width / picture.width, room.height / picture.height) : min(room.width / picture.width, room.height / picture.height)
        let size = CGSize(width: picture.width * part, height: picture.height * part)
        return CGRect(x: (canvas.width - size.width) / 2, y: (canvas.height - size.height) / 2, width: size.width, height: size.height)
    }

    /// Where it is when the camera is closer: what it looks at comes to the middle, as far as there is picture for that.
    func zoomed(_ card: CGRect, _ zoom: Double, _ x: Double, _ y: Double) -> CGRect {
        func place(_ whole: CGFloat, _ from: CGFloat, _ long: CGFloat, _ at: Double) -> CGFloat {
            let size = long * zoom, first = max(0, from), last = max(0, whole - from - long)
            let most = first, least = whole - last - size
            return least > most ? (whole - size) / 2 : min(most, max(least, whole / 2 - at * size))
        }
        return CGRect(x: place(canvas.width, card.minX, card.width, x), y: place(canvas.height, card.minY, card.height, y), width: card.width * zoom, height: card.height * zoom)
    }

    /// From a place in the footage as recorded to the place in the picture that is used of it (0…1 each).
    static func inside(_ source: Source, _ x: Double, _ y: Double) -> (Double, Double) {
        var (a, b) = (x, y)
        for _ in 0..<(source.turned % 4) { (a, b) = (1 - b, a) }
        a = (a - source.crop[0]) / max(0.001, source.crop[2])
        b = (b - source.crop[1]) / max(0.001, source.crop[3])
        return (source.mirror ? 1 - a : a, b)
    }

    /// A quarter to the right, as it is seen: with the part that was cropped. (The mirror comes last, so in one it is a quarter to the left.)
    static func turn(_ source: inout Source) {
        let c = source.crop
        source.turned = (source.turned + (source.mirror ? 3 : 1)) % 4
        source.crop = source.mirror ? [c[1], 1 - c[0] - c[2], c[3], c[2]] : [1 - c[1] - c[3], c[0], c[3], c[2]]
    }

    /// And back.
    static func outside(_ source: Source, _ x: Double, _ y: Double) -> (Double, Double) {
        var a = (source.mirror ? 1 - x : x) * source.crop[2] + source.crop[0], b = y * source.crop[3] + source.crop[1]
        for _ in 0..<(source.turned % 4) { (a, b) = (b, 1 - a) }
        return (a, b)
    }
}

/// What is read from files, kept between one version of the project and the next.
final class Stuff {
    let folder: URL
    private let lock = NSRecursiveLock()
    private var pointers: [String: Pointer] = [:], ways: [String: Way] = [:], pictures: [String: CIImage] = [:], drawn: [String: CIImage] = [:], order: [String] = []
    private var gazes: [String: [Pointer.Move]] = [:], peaks: [String: [Float]] = [:]
    init(_ folder: URL) { self.folder = folder }

    func url(_ file: String) -> URL { file.hasPrefix("/") ? URL(fileURLWithPath: file) : folder.appendingPathComponent(file) }

    func pointer(_ source: Source) -> Pointer? {
        guard let file = source.pointer else { return nil }
        lock.lock(); defer { lock.unlock() }
        if let known = pointers[file] { return known }
        let read = Pointer((try? String(contentsOf: url(file), encoding: .utf8)) ?? "")
        pointers[file] = read
        return read
    }

    func way(_ source: Source, smooth: Double) -> Way? {
        guard let pointer = pointer(source) else { return nil }
        lock.lock(); defer { lock.unlock() }
        let key = "\(source.id)|\(Int(smooth * 100))"
        if let known = ways[key] { return known }
        if ways.count > 6 { ways = [:] }
        let made = Way(pointer, length: source.length, smooth: smooth)
        ways[key] = made
        return made
    }

    /// Where the faces are. It takes a while to find them, so they are kept beside the project. nil: nobody looked yet.
    func gaze(_ id: String) -> [Pointer.Move]? {
        lock.lock(); defer { lock.unlock() }
        if let known = gazes[id] { return known }
        guard let data = try? Data(contentsOf: faces(id)), let rows = try? JSONDecoder().decode([[Double]].self, from: data) else { return nil }
        let read = rows.filter { $0.count == 3 }.map { Pointer.Move(at: $0[0], x: $0[1], y: $0[2]) }
        gazes[id] = read
        return read
    }
    func set(gaze: [Pointer.Move], for id: String) {
        lock.lock(); defer { lock.unlock() }
        gazes[id] = gaze
        try? JSONEncoder().encode(gaze.map { [$0.at, $0.x, $0.y] }).write(to: faces(id), options: .atomic)
    }
    private func faces(_ id: String) -> URL { folder.appendingPathComponent("faces-\(id).json") }
    /// After the footage's id: how loud the Mac's own sound is, when a voice was recorded too.
    static let system = ".system"
    func peaks(_ id: String) -> [Float] { lock.lock(); defer { lock.unlock() }; return peaks[id] ?? [] }
    func set(peaks new: [Float], for id: String) { lock.lock(); peaks[id] = new; lock.unlock() }

    /// A picture from a file, the right way up, at most 8000 pixels long.
    func picture(_ file: String) -> CIImage? {
        lock.lock(); defer { lock.unlock() }
        if let known = pictures[file] { return known.extent.isEmpty ? nil : known }
        let made = Self.load(url(file), most: 8000)
        pictures[file] = made.map { Paint.image($0) } ?? CIImage.empty()
        return made == nil ? nil : pictures[file]
    }

    static func load(_ url: URL, most: Int) -> CGImage? {
        guard let from = CGImageSourceCreateWithURL(url as CFURL, nil),
              let raw = CGImageSourceCreateThumbnailAtIndex(from, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: most, kCGImageSourceShouldCacheImmediately: true] as CFDictionary) else { return nil }
        return Paint.draw(raw.width, raw.height) { $0.draw(raw, in: CGRect(x: 0, y: 0, width: raw.width, height: raw.height)) }
    }

    /// Something drawn once. The oldest go when there are many.
    func drawn(_ key: String, _ make: () -> CGImage?) -> CIImage {
        lock.lock(); defer { lock.unlock() }
        if let known = drawn[key] { return known }
        let made = Paint.image(make())
        drawn[key] = made
        order.append(key)
        if order.count > 90 { for old in order.prefix(30) { drawn[old] = nil }; order.removeFirst(30) }
        return made
    }
}

final class Scene {
    let project: Project, plan: Plan, camera: Camera, lines: [Line]
    private let stuff: Stuff, starts: [Double], ways: [String: Way], marks: [(Mark, [Stretch])], back: CIImage?

    /// A line of captions, in the time of the timeline.
    struct Line { var from, to: Double; var words: [Word] }

    init(_ project: Project, _ stuff: Stuff, size: CGSize) {
        (self.project, self.stuff) = (project, stuff)
        let plan = Plan(project, size)
        self.plan = plan
        starts = project.starts
        var ways: [String: Way] = [:]
        for source in project.sources { ways[source.id] = stuff.way(source, smooth: project.hand.smooth) }
        self.ways = ways
        let gaze = Dictionary(uniqueKeysWithValues: project.sources.map { ($0.id, stuff.gaze($0.id) ?? []) }), fill = Self.fills(project)
        camera = Camera(project, ways: ways, gaze: gaze, view: { source in
            let card = plan.card(source, fill: fill)
            return (min(1, size.width / card.width), min(1, size.height / card.height))
        }, inside: Plan.inside)
        marks = project.marks.map { mark in (mark, project.times(from: mark.from, to: mark.to, in: mark.source)) }
        lines = project.lines.show ? Self.lines(project, wide: size.width * (size.width > size.height ? 0.72 : 0.86), size: Self.textSize(size) * project.lines.size) : []
        let kind = project.frame.back
        if kind.hasPrefix("wash:") {
            // (drawn once for about this shape, not again for every step of a slider)
            let name = String(kind.dropFirst(5)), shape = max(1, (size.width / size.height * 8).rounded()) / 8
            let small = stuff.drawn("\(kind)|\(shape)") { Paint.wash(name, shape >= 1 ? 960 : Int(960 * shape), shape >= 1 ? Int(960 / shape) : 960) }
            back = small.extent.isEmpty ? nil : small.transformed(by: CGAffineTransform(scaleX: size.width / small.extent.width, y: size.height / small.extent.height)).cropped(to: CGRect(origin: .zero, size: size))
        } else if kind.hasPrefix("color:") {
            let ink = Paint.color(String(kind.dropFirst(6)))
            back = stuff.drawn(kind) { Paint.draw(8, 8) { $0.setFillColor(ink.cgColor); $0.fill(CGRect(x: 0, y: 0, width: 8, height: 8)) } }.clampedToExtent().cropped(to: CGRect(origin: .zero, size: size))
        } else if kind.hasPrefix("file:"), let picture = stuff.picture(String(kind.dropFirst(5))) {
            back = Self.covering(picture, size)
        } else if kind == "clear" { back = nil } else { back = CIImage(color: .black).cropped(to: CGRect(origin: .zero, size: size)) }
    }

    static func fills(_ project: Project) -> Bool { project.frame.fill && Plan.ratio(project.frame.shape) != nil }
    static func textSize(_ size: CGSize) -> CGFloat { min(size.width * 0.06, size.height * 0.055) }

    static func covering(_ picture: CIImage, _ size: CGSize) -> CIImage {
        let part = max(size.width / picture.extent.width, size.height / picture.extent.height)
        let big = picture.transformed(by: CGAffineTransform(scaleX: part, y: part), highQualityDownsample: true)
        return big.transformed(by: CGAffineTransform(translationX: (size.width - big.extent.width) / 2 - big.extent.minX, y: (size.height - big.extent.height) / 2 - big.extent.minY)).cropped(to: CGRect(origin: .zero, size: size))
    }

    /// Words that are still in the video, put together to lines: a new one after a pause, a full stop, or when it is full.
    static func lines(_ project: Project, wide: CGFloat, size: CGFloat) -> [Line] {
        var out: [Line] = [], length: CGFloat = 0, at = 0.0
        let gap = Paint.width(" ", style: project.lines, size: size)
        for clip in project.clips {
            let words = clip.loud > 0 ? project.words[clip.source] ?? [] : []
            for word in words {
                let middle = (word.from + word.to) / 2
                guard middle >= clip.from, middle < clip.to else { continue }
                let own = Word(from: at + (max(word.from, clip.from) - clip.from) / clip.speed, to: at + (min(word.to, clip.to) - clip.from) / clip.speed, text: word.text)
                let long = Paint.width(word.text, style: project.lines, size: size)
                if let line = out.last, let before = line.words.last, own.from - before.to < 0.7, length + gap + long <= wide,
                   !(before.text.last.map { ".!?…।".contains($0) } ?? false && line.words.count > 1) {
                    out[out.count - 1].words.append(own)
                    out[out.count - 1].to = own.to
                    length += gap + long
                } else {
                    out.append(Line(from: own.from, to: own.to, words: [own]))
                    length = long
                }
            }
            at += clip.long
        }
        for n in out.indices { out[n].to = min(out[n].to + 0.35, n + 1 < out.count ? out[n + 1].from : .infinity) }
        return out
    }

    func spot(_ time: Double) -> (clip: Clip, source: Source, time: Double)? {
        guard let spot = project.spot(at: time), let source = project.source(project.clips[spot.clip].source) else { return nil }
        return (project.clips[spot.clip], source, spot.time)
    }

    /// Where the picture is now, in the finished frame (y down).
    func card(_ time: Double) -> (source: Source, card: CGRect, zoom: Double)? {
        guard let spot = spot(time), spot.source.seen else { return nil }
        let look = camera.at(time), rest = plan.card(spot.source, fill: Self.fills(project))
        return (spot.source, plan.zoomed(rest, look.zoom, look.x, look.y), look.zoom)
    }

    // --- one frame

    /// `main`, `person`: the frames of the footage and of the camera for this time, as they are in their files.
    func draw(_ time: Double, main: CIImage?, person: CIImage? = nil, cutter: Cutter, personCutter: Cutter? = nil) -> CIImage {
        let size = plan.canvas, whole = CGRect(origin: .zero, size: size)
        var out = back ?? CIImage(color: .clear).cropped(to: whole)
        guard let (clip, source, moment) = spot(time) else { return out }
        guard source.seen, let (_, card, zoom) = card(time) else { return words(time, over: sound(time, source, moment, over: out)).cropped(to: whole) }
        let raw = source.isPicture ? stuff.picture(source.file) : main
        if let raw, !raw.extent.isEmpty {
            let picture = used(raw, source, moment)
            if project.frame.back == "blur" { out = blurred(picture, size).composited(over: out) }
            out = put(picture, source, card, zoom, time, moment, over: out)
        }
        _ = clip
        if let pointer = hand(source, moment, card, zoom, whole) { out = pointer.composited(over: out) }
        if let person, project.bubble.show, source.camera != nil { out = bubble(person, zoom, cutter: personCutter ?? cutter).composited(over: out) }
        if project.hand.keys, let keys = keys(source, moment) { out = keys.composited(over: out) }
        for (mark, times) in marks where !mark.sticks { if let seen = Self.seen(times, time, soft: !project.isPicture) { out = float(mark, seen, over: out) } }
        return words(time, over: out).cropped(to: whole)

        func put(_ picture: CIImage, _ source: Source, _ card: CGRect, _ zoom: Double, _ time: Double, _ moment: Double, over under: CIImage) -> CIImage {
            var picture = picture, out = under
            if !project.tone.isPlain { picture = Self.toned(picture, project.tone) }
            let isCut = project.cutout.what != "none"
            if isCut { picture = cutter.cut(picture, project.cutout, key: source.isPicture ? "\(source.file)|\(source.crop)|\(source.turned)|\(source.mirror)|\(project.tone)" : nil) }
            let box = flip(card), own = picture.extent
            var laid = picture.transformed(by: CGAffineTransform(translationX: -own.minX, y: -own.minY).concatenating(CGAffineTransform(scaleX: box.width / own.width, y: box.height / own.height))
                .concatenating(CGAffineTransform(translationX: box.minX, y: box.minY)), highQualityDownsample: box.width < own.width * 0.75)
            for (mark, times) in marks where mark.sticks { if let seen = Self.seen(times, time, soft: mark.kind != "hide" && !project.isPicture) { laid = stick(mark, seen, laid, source, box) } }
            let rest = plan.card(source, fill: Self.fills(project)), corner = isCut ? 0 : project.frame.corner * min(rest.width, rest.height) * 0.14
            let isInside = rest.minX > 1 || rest.minY > 1
            if corner > 0.5 {
                let mask = CIFilter.roundedRectangleGenerator()
                (mask.extent, mask.radius, mask.color) = (box, Float(corner * zoom), .white)
                let blend = CIFilter.blendWithMask()
                (blend.inputImage, blend.backgroundImage, blend.maskImage) = (laid, CIImage(color: .clear).cropped(to: box), mask.outputImage)
                laid = blend.outputImage?.cropped(to: box) ?? laid
            }
            if isInside, !isCut, project.frame.shadow > 0.01, project.frame.back != "none" {
                let reach = min(size.width, size.height) * 0.075
                let made = stuff.drawn("shadow|\(rest.size)|\(corner)|\(project.frame.shadow)") { Paint.shadow(rest.size, corner: corner, strength: project.frame.shadow, reach: reach) }
                if !made.extent.isEmpty {
                    let part = (rest.width + 2 * reach) * zoom / made.extent.width
                    out = made.transformed(by: CGAffineTransform(scaleX: part, y: part).concatenating(CGAffineTransform(translationX: box.minX - reach * zoom, y: box.minY - reach * zoom))).composited(over: out)
                }
            }
            return laid.composited(over: out)
        }
    }

    private func flip(_ box: CGRect) -> CGRect { CGRect(x: box.minX, y: plan.canvas.height - box.maxY, width: box.width, height: box.height) }

    /// The footage turned, without what isn't its content, cropped and mirrored; its corner is at 0, 0.
    private func used(_ raw: CIImage, _ source: Source, _ moment: Double) -> CIImage {
        var image = raw
        if !source.isPicture, source.turn != [1, 0, 0, 1, 0, 0] { image = Self.turned(image, source.turn) }
        if let inside = stuff.pointer(source)?.place(at: moment)?.inside, inside.count == 4, inside[2] > 0, inside[3] > 0, inside != [0, 0, 1, 1] {
            let all = image.extent
            image = image.cropped(to: CGRect(x: all.minX + inside[0] * all.width, y: all.minY + (1 - inside[1] - inside[3]) * all.height, width: inside[2] * all.width, height: inside[3] * all.height).integral)
            let fits = Pointer.fitted(inside)
            if fits.width < 1 || fits.height < 1 {
                let to = CGRect(x: all.minX + fits.minX * all.width, y: all.minY + fits.minY * all.height, width: fits.width * all.width, height: fits.height * all.height), own = image.extent
                image = image.transformed(by: CGAffineTransform(translationX: -own.minX, y: -own.minY).concatenating(CGAffineTransform(scaleX: to.width / own.width, y: to.height / own.height)).concatenating(CGAffineTransform(translationX: to.minX, y: to.minY)))
                    .composited(over: CIImage(color: CIColor(red: 0.09, green: 0.1, blue: 0.1)).cropped(to: all)).cropped(to: all)
            }
        }
        for _ in 0..<(source.turned % 4) { image = image.oriented(.right) }
        if source.crop != [0, 0, 1, 1] {
            let all = image.extent
            image = image.cropped(to: CGRect(x: all.minX + source.crop[0] * all.width, y: all.minY + (1 - source.crop[1] - source.crop[3]) * all.height, width: source.crop[2] * all.width, height: source.crop[3] * all.height))
        }
        if source.mirror { image = image.oriented(.upMirrored) }
        return image.transformed(by: CGAffineTransform(translationX: -image.extent.minX, y: -image.extent.minY))
    }

    /// As a video's file says it must be turned. (Its y goes down, Core Image's up.)
    static func turned(_ image: CIImage, _ turn: [Double]) -> CIImage {
        guard turn.count == 6 else { return image }
        let made = image.transformed(by: CGAffineTransform(a: turn[0], b: -turn[1], c: -turn[2], d: turn[3], tx: 0, ty: 0))
        return made.transformed(by: CGAffineTransform(translationX: -made.extent.minX, y: -made.extent.minY))
    }

    private func blurred(_ picture: CIImage, _ size: CGSize) -> CIImage {
        let small = CGSize(width: (size.width / 24).rounded(.up), height: (size.height / 24).rounded(.up))
        let tiny = Self.covering(picture, CGSize(width: small.width + 4, height: small.height + 4)).transformed(by: CGAffineTransform(translationX: -2, y: -2)).cropped(to: CGRect(origin: .zero, size: small)).clampedToExtent().applyingGaussianBlur(sigma: min(small.width, small.height) * 0.07).cropped(to: CGRect(origin: .zero, size: small))
        return tiny.transformed(by: CGAffineTransform(scaleX: 24, y: 24)).applyingFilter("CIColorControls", parameters: ["inputBrightness": -0.08, "inputSaturation": 1.1]).cropped(to: CGRect(origin: .zero, size: size))
    }

    static func toned(_ image: CIImage, _ tone: Tone) -> CIImage {
        var out = image
        if tone.light != 0 { out = out.applyingFilter("CIGammaAdjust", parameters: ["inputPower": pow(2, -tone.light)]) }
        if tone.contrast != 0 || tone.color != 0 { out = out.applyingFilter("CIColorControls", parameters: ["inputContrast": 1 + tone.contrast * 0.4, "inputSaturation": 1 + tone.color, "inputBrightness": 0]) }
        if tone.warm != 0 {
            out = out.applyingFilter("CIColorMatrix", parameters: ["inputRVector": CIVector(x: 1 + tone.warm * 0.14, y: 0, z: 0, w: 0), "inputGVector": CIVector(x: 0, y: 1 + tone.warm * 0.02, z: 0, w: 0), "inputBVector": CIVector(x: 0, y: 0, z: 1 - tone.warm * 0.16, w: 0)])
        }
        if tone.sharp > 0 { out = out.applyingFilter("CISharpenLuminance", parameters: ["inputSharpness": tone.sharp * 1.2]) }
        return out.applyingFilter("CIColorClamp").cropped(to: image.extent)
    }

    // --- what is put on it

    /// How visible something is that is seen in these times (0…1), or nil. `soft`: it comes and goes gently.
    static func seen(_ times: [Stretch], _ time: Double, soft: Bool = true) -> Double? {
        guard let now = times.first(where: { time >= $0.lowerBound && time < $0.upperBound }) else { return nil }
        guard soft else { return 1 }
        let edge = min(0.22, (now.upperBound - now.lowerBound) / 3), part = min(1, min(time - now.lowerBound, now.upperBound - time) / max(edge, 0.001) + 0.02)
        return part * part * (3 - 2 * part)
    }

    private static func faded(_ image: CIImage, _ much: Double) -> CIImage {
        much > 0.995 ? image : image.applyingFilter("CIColorMatrix", parameters: ["inputRVector": CIVector(x: much, y: 0, z: 0, w: 0), "inputGVector": CIVector(x: 0, y: much, z: 0, w: 0), "inputBVector": CIVector(x: 0, y: 0, z: much, w: 0), "inputAVector": CIVector(x: 0, y: 0, z: 0, w: much)])
    }

    /// A mark on the picture: it moves and grows with it. `box`: where the picture is (y up).
    private func stick(_ mark: Mark, _ seen: Double, _ picture: CIImage, _ source: Source, _ box: CGRect) -> CIImage {
        let place = markBox(mark, source, CGRect(x: box.minX, y: plan.canvas.height - box.maxY, width: box.width, height: box.height)), area = flip(place).standardized
        switch mark.kind {
        case "hide":
            let part = area.intersection(box)
            guard part.width >= 1, part.height >= 1 else { return picture }
            if mark.style == "fill" { return CIImage(color: CIColor(color: Paint.color(mark.color)) ?? .black).cropped(to: part).composited(over: picture) }
            let grain = max(6, min(plan.canvas.width, plan.canvas.height) * 0.022 * max(1, box.width / plan.canvas.width))
            let seen = picture.cropped(to: part).clampedToExtent()
            // (blocks first: a blur alone could be undone)
            let blocks = seen.applyingFilter("CIPixellate", parameters: ["inputCenter": CIVector(x: part.minX, y: part.minY), "inputScale": grain])
            return (mark.style == "blocks" ? blocks : blocks.clampedToExtent().applyingGaussianBlur(sigma: grain * 0.8)).cropped(to: part).composited(over: picture)
        case "light":
            let dark = CIImage(color: CIColor(red: 0, green: 0, blue: 0, alpha: 0.55 * seen)).cropped(to: box), soft = min(plan.canvas.width, plan.canvas.height) * 0.015
            let hole = CIFilter.roundedRectangleGenerator()
            (hole.extent, hole.radius, hole.color) = (area, Float(soft), .white)
            guard let shape = hole.outputImage else { return picture }
            let out = CIFilter.sourceOutCompositing()
            (out.inputImage, out.backgroundImage) = (dark, shape.composited(over: CIImage(color: .clear).cropped(to: box)))
            return (out.outputImage ?? dark).cropped(to: box).composited(over: picture)
        default:
            // drawn at the size it has without a zoom, times two, so it stays sharp in one
            let rest = plan.card(source, fill: Self.fills(project)), small = markBox(mark, source, rest), thick = min(plan.canvas.width, plan.canvas.height) * 0.011 * mark.size
            let room = thick * 5, frame = small.standardized.insetBy(dx: -room, dy: -room), sharp = 2.0, ink = Paint.color(mark.color)
            let made = stuff.drawn("\(mark.kind)|\(small)|\(thick)|\(mark.color)") {
                let size = CGSize(width: frame.width * sharp, height: frame.height * sharp)
                func at(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: (x - frame.minX) * sharp, y: (frame.maxY - y) * sharp) }
                if mark.kind == "arrow" { return Paint.arrow(size, from: at(small.origin.x, small.origin.y), to: at(small.origin.x + small.size.width, small.origin.y + small.size.height), thick: thick * sharp, color: ink) }
                let inside = small.standardized
                return Paint.box(size, inside: CGRect(x: (inside.minX - frame.minX) * sharp, y: (frame.maxY - inside.maxY) * sharp, width: inside.width * sharp, height: inside.height * sharp), thick: thick * sharp, color: ink)
            }
            guard !made.extent.isEmpty else { return picture }
            let grown = box.width / rest.width, part = grown * frame.width / made.extent.width
            let to = CGPoint(x: box.minX + (frame.minX - rest.minX) * grown, y: box.minY + (rest.maxY - frame.maxY) * grown)
            return Self.faded(made.transformed(by: CGAffineTransform(scaleX: part, y: part).concatenating(CGAffineTransform(translationX: to.x, y: to.y))), seen).composited(over: picture).cropped(to: box)
        }
    }

    /// Where a mark is in the finished frame (y down). An arrow's box may have a size below zero: it points that way.
    func markBox(_ mark: Mark, _ source: Source?, _ card: CGRect) -> CGRect {
        guard mark.sticks, let source else {
            let w = mark.w * plan.canvas.width, h = mark.h * plan.canvas.height
            return CGRect(x: mark.x * plan.canvas.width - w / 2, y: mark.y * plan.canvas.height - h / 2, width: w, height: h)
        }
        func at(_ x: Double, _ y: Double) -> CGPoint { let p = Plan.inside(source, x, y); return CGPoint(x: card.minX + p.0 * card.width, y: card.minY + p.1 * card.height) }
        let a = at(mark.x - mark.w / 2, mark.y - mark.h / 2), b = at(mark.x + mark.w / 2, mark.y + mark.h / 2)
        let raw = CGRect(origin: a, size: CGSize(width: b.x - a.x, height: b.y - a.y))
        return mark.kind == "arrow" ? raw : raw.standardized
    }

    /// How large a text or a picture on the frame is.
    func floating(_ mark: Mark) -> CIImage {
        let size = plan.canvas
        if mark.kind == "image" { return stuff.picture(mark.file) ?? CIImage.empty() }
        let high = Self.textSize(size) * (mark.style == "big" ? 1.9 : 1.05) * mark.size
        return stuff.drawn("text|\(mark.text)|\(mark.style)|\(mark.color)|\(Int(high * 10))|\(Int(size.width))") { Paint.text(mark.text, size: high, color: Paint.color(mark.color), style: mark.style, most: size.width * 0.86) }
    }

    private func float(_ mark: Mark, _ seen: Double, over under: CIImage) -> CIImage {
        let made = floating(mark), size = plan.canvas
        guard !made.extent.isEmpty else { return under }
        let part = mark.kind == "image" ? mark.w * size.width / made.extent.width : 1, rise = mark.kind == "text" ? (1 - seen) * Self.textSize(size) * 0.35 : 0
        let at = CGPoint(x: mark.x * size.width - made.extent.width * part / 2, y: (1 - mark.y) * size.height - made.extent.height * part / 2 - rise)
        return Self.faded(made.transformed(by: CGAffineTransform(scaleX: part, y: part).concatenating(CGAffineTransform(translationX: at.x.rounded(), y: part == 1 ? at.y.rounded() : at.y)), highQualityDownsample: part < 0.75), seen).composited(over: under)
    }

    private func words(_ time: Double, over under: CIImage) -> CIImage {
        guard let n = lines.firstIndex(where: { time >= $0.from && time < $0.to }) else { return under }
        let line = lines[n], style = project.lines, size = plan.canvas, high = Self.textSize(size) * style.size
        let lit = style.lit ? line.words.lastIndex { $0.from <= time + 0.02 } ?? 0 : nil
        let text = line.words.map(\.text)
        let made = stuff.drawn("line|\(text.joined(separator: " "))|\(lit ?? -1)|\(style)|\(Int(high * 10))") { Paint.caption(text, lit: lit, style: style, size: high) }
        guard !made.extent.isEmpty else { return under }
        let part = min(1, size.width * 0.94 / made.extent.width)
        let at = CGPoint(x: (size.width - made.extent.width * part) / 2, y: min(size.height - made.extent.height * part, max(0, (1 - style.y) * size.height - made.extent.height * part / 2)))
        return made.transformed(by: CGAffineTransform(scaleX: part, y: part).concatenating(CGAffineTransform(translationX: at.x.rounded(), y: at.y.rounded()))).composited(over: under)
    }

    private func keys(_ source: Source, _ moment: Double) -> CIImage? {
        guard let pointer = stuff.pointer(source), let key = pointer.keys.last(where: { !$0.words.isEmpty && $0.at <= moment && moment - $0.at < 1.3 }) else { return nil }
        let size = plan.canvas, high = Self.textSize(size) * 0.8, made = stuff.drawn("keys|\(key.words)|\(Int(high * 10))") { Paint.keys(key.words, size: high) }
        guard !made.extent.isEmpty else { return nil }
        let since = moment - key.at, seen = min(1, since / 0.08 + 0.2, (1.3 - since) / 0.25), up = project.lines.show ? 0.2 : 0.07
        return Self.faded(made.transformed(by: CGAffineTransform(translationX: ((size.width - made.extent.width) / 2).rounded(), y: (size.height * up).rounded())), max(0, seen))
    }

    // --- the pointer

    private func hand(_ source: Source, _ moment: Double, _ card: CGRect, _ zoom: Double, _ whole: CGRect) -> CIImage? {
        guard project.hand.show, let way = ways[source.id], !way.isEmpty, let pointer = stuff.pointer(source) else { return nil }
        let at = way.at(moment), spot = Plan.inside(source, at.x, at.y)
        // (beside a window that got narrower there is nothing it could point at)
        if let place = pointer.place(at: moment), !Pointer.fitted(place.inside).insetBy(dx: -0.03, dy: -0.03).contains(CGPoint(x: at.x, y: at.y)) { return nil }
        guard spot.0 > -0.03, spot.0 < 1.03, spot.1 > -0.03, spot.1 < 1.03 else { return nil }
        let seen = project.hand.rests ? min(1, max(0, 1 - (way.rest(moment) - 1.8) / 0.35)) : 1
        guard seen > 0.01 else { return nil }
        let point = CGPoint(x: card.minX + spot.0 * card.width, y: card.minY + spot.1 * card.height)
        let across = source.turned % 2 == 1 ? source.crop[3] : source.crop[2]
        let perPoint = card.width / max(1, (source.points > 0 ? source.points : source.wide / 2) * across)            // pixels per point of the screen
        var press = 1.0, ring: CIImage?
        if let (last, since) = way.press(moment) {
            if project.hand.click != "none" {
                let down = min(1, since / 0.07), up = moment > last.up ? min(1, (moment - last.up) / 0.16) : 0
                press = 1 - 0.16 * down * (1 - up)
            }
            if project.hand.click == "ring", since < 0.5 {
                let part = since / 0.5, soft = 1 - pow(1 - part, 3), wide = perPoint * (14 + 30 * soft) * max(1, project.hand.size * 0.7)
                let made = stuff.drawn("ring") { Paint.draw(256, 256) { context in
                    context.setFillColor(NSColor(srgbRed: 0.24, green: 0.86, blue: 0.66, alpha: 0.28).cgColor)
                    context.fillEllipse(in: CGRect(x: 10, y: 10, width: 236, height: 236))
                    context.setStrokeColor(NSColor(srgbRed: 0.24, green: 0.86, blue: 0.66, alpha: 1).cgColor)
                    context.setLineWidth(14)
                    context.strokeEllipse(in: CGRect(x: 10, y: 10, width: 236, height: 236))
                } }
                let where_ = Plan.inside(source, last.x, last.y), middle = CGPoint(x: card.minX + where_.0 * card.width, y: card.minY + where_.1 * card.height)
                ring = Self.faded(made.transformed(by: CGAffineTransform(scaleX: wide / 256, y: wide / 256).concatenating(CGAffineTransform(translationX: middle.x - wide / 2, y: whole.height - middle.y - wide / 2))), (1 - part) * 0.9)
            }
        }
        var image = CIImage.empty(), high = 24.0, hot = CGPoint(x: 3.0 / 18, y: 2.0 / 24)
        if let id = pointer.look(at: moment), let shape = pointer.shapes[id], let own = stuff.picture(shape.file), shape.wide > 0, shape.high > 0 {
            (image, high, hot) = (own, shape.high, CGPoint(x: shape.hotX / shape.wide, y: shape.hotY / shape.high))
        } else { image = stuff.drawn("arrow") { Paint.pointer(192) } }
        guard !image.extent.isEmpty else { return ring }
        let part = high * perPoint * project.hand.size * press / image.extent.height, w = image.extent.width * part, h = image.extent.height * part
        let made = image.transformed(by: CGAffineTransform(scaleX: part, y: part).concatenating(CGAffineTransform(translationX: point.x - hot.x * w, y: whole.height - point.y - (1 - hot.y) * h)), highQualityDownsample: part < 0.75)
        let pointerNow = Self.faded(made, seen)
        return ring.map { pointerNow.composited(over: $0) } ?? pointerNow
    }

    // --- the camera's picture

    /// Where the person is, in the finished frame (y down).
    func bubbleBox(_ zoom: Double) -> CGRect {
        let bubble = project.bubble, size = plan.canvas, less = bubble.shy ? 1 - 0.32 * min(1, max(0, (zoom - 1) / 0.6)) : 1
        let high = min(size.width, size.height) * bubble.size * less, wide = bubble.form == "wide" ? high * 16 / 9 : high
        // (it shrinks towards the side it is nearer to)
        let full = min(size.width, size.height) * bubble.size, fullWide = bubble.form == "wide" ? full * 16 / 9 : full
        let x = bubble.x * size.width + (bubble.x > 0.5 ? 1 : -1) * (fullWide - wide) / 2 * (abs(bubble.x - 0.5) > 0.1 ? 1 : 0)
        let y = bubble.y * size.height + (bubble.y > 0.5 ? 1 : -1) * (full - high) / 2 * (abs(bubble.y - 0.5) > 0.1 ? 1 : 0)
        let edge = min(size.width, size.height) * 0.03
        func keep(_ from: CGFloat, _ long: CGFloat, _ all: CGFloat) -> CGFloat { long + 2 * edge > all ? (all - long) / 2 : min(all - long - edge, max(edge, from)) }
        return CGRect(x: keep(x - wide / 2, wide, size.width), y: keep(y - high / 2, high, size.height), width: wide, height: high)
    }

    private func bubble(_ raw: CIImage, _ zoom: Double, cutter: Cutter) -> CIImage {
        let bubble = project.bubble, box = flip(bubbleBox(zoom)), shape = box.width / box.height
        var person = raw
        let all = person.extent, w = min(all.width, all.height * shape), h = w / shape
        person = person.cropped(to: CGRect(x: all.midX - w / 2, y: all.midY - h / 2, width: w, height: h).integral)
        if bubble.mirror { person = person.oriented(.upMirrored) }
        if bubble.cut { person = cutter.cut(person, Cutout(what: "person")) }
        let own = person.extent
        let laid = person.transformed(by: CGAffineTransform(translationX: -own.minX, y: -own.minY).concatenating(CGAffineTransform(scaleX: box.width / own.width, y: box.height / own.height))
            .concatenating(CGAffineTransform(translationX: box.minX, y: box.minY)), highQualityDownsample: box.width < own.width * 0.75)
        if bubble.cut { return laid }
        let mask = CIFilter.roundedRectangleGenerator(), corner = bubble.form == "round" ? box.width / 2 : box.height * 0.16
        (mask.extent, mask.radius, mask.color) = (box, Float(corner), .white)
        let blend = CIFilter.blendWithMask()
        (blend.inputImage, blend.backgroundImage, blend.maskImage) = (laid, CIImage(color: .clear).cropped(to: box), mask.outputImage)
        let full = bubbleBox(1).size, reach = full.height * 0.16, round = bubble.form == "round" ? full.width / 2 : full.height * 0.16
        let shade = stuff.drawn("bubble|\(bubble.form)|\(full)") { Paint.shadow(full, corner: round, strength: 0.5, reach: reach) }
        let part = box.width / full.width, grown = (full.width + 2 * reach) * part / max(1, shade.extent.width)
        let under = shade.transformed(by: CGAffineTransform(scaleX: grown, y: grown).concatenating(CGAffineTransform(translationX: box.minX - reach * part, y: box.minY - reach * part)))
        return (blend.outputImage?.cropped(to: box) ?? laid).composited(over: under)
    }

    // --- sound alone

    /// Bars that move with the sound, for a video made of a sound.
    private func sound(_ time: Double, _ source: Source, _ moment: Double, over under: CIImage) -> CIImage {
        let peaks = stuff.peaks(source.id), size = plan.canvas, count = 48, wide = size.width * 0.62, step = wide / Double(count), high = size.height * 0.3
        let ink = project.frame.back.hasPrefix("color:") && Paint.isLight(Paint.color(String(project.frame.back.dropFirst(6)))) || ["wash:paper", "wash:sand", "wash:sky", "wash:peach"].contains(project.frame.back) ? NSColor(white: 0.1, alpha: 0.85) : NSColor.white.withAlphaComponent(0.92)
        let made = Paint.draw(Int(wide / 2), Int(high / 2)) { context in
            context.scaleBy(x: 0.5, y: 0.5)
            context.setFillColor(ink.cgColor)
            for n in 0..<count {
                let at = moment + (Double(n) - Double(count) / 2) * 0.06, i = Int(at * Peaks.rate)
                let loud = peaks.indices.contains(i) ? Double(peaks[max(0, i - 1)...min(peaks.count - 1, i + 1)].max() ?? 0) : 0
                let tall = max(step * 0.5, high * min(1, pow(loud, 0.7)) * (1 - 0.5 * abs(Double(n) / Double(count) - 0.5)))
                let bar = CGRect(x: Double(n) * step + step * 0.25, y: (high - tall) / 2, width: step * 0.5, height: tall)
                context.addPath(CGPath(roundedRect: bar, cornerWidth: step * 0.25, cornerHeight: min(step * 0.25, tall / 2), transform: nil))
            }
            context.fillPath()
        }
        let bars = Paint.image(made)
        guard !bars.extent.isEmpty else { return under }
        return bars.transformed(by: CGAffineTransform(scaleX: wide / bars.extent.width, y: high / bars.extent.height).concatenating(CGAffineTransform(translationX: (size.width - wide) / 2, y: (size.height - high) / 2))).composited(over: under)
    }
}
