// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A picture of the user's own, and a ball that knows everything.

import AppKit
import ImageIO

final class PhotoCard: Card {
    static var folder = FileManager.default.temporaryDirectory
    private var image: CGImage?, shown = ""

    private static func file(_ name: String) -> URL? { name.isEmpty || name.contains("/") ? nil : folder.appendingPathComponent(name) }

    static func read(_ url: URL, _ side: Int) -> CGImage? {
        guard let source = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
        return CGImageSourceCreateThumbnailAtIndex(source, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
                                                              kCGImageSourceThumbnailMaxPixelSize: side, kCGImageSourceShouldCacheImmediately: true] as CFDictionary)
    }

    /// Keeps a small copy, so that the picture may move or go. -> its name; nil: it is no picture.
    static func keep(_ url: URL) -> String? {
        guard let small = read(url, 1400) else { return nil }
        let name = "photo-\(UUID().uuidString).jpg"
        guard let file = file(name), let out = CGImageDestinationCreateWithURL(file as CFURL, "public.jpeg" as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(out, small, [kCGImageDestinationLossyCompressionQuality: 0.85] as CFDictionary)
        return CGImageDestinationFinalize(out) ? name : nil
    }

    static func forget(_ name: String) { if name.hasPrefix("photo-"), let file = file(name) { try? FileManager.default.removeItem(at: file) } }
    override func removed() { PhotoCard.forget(self["file"]) }

    override func draw(_ c: Canvas) {
        load()
        guard let image else {
            if sample { return hills(c) }
            return c.empty("photo.fill", self["file"].isEmpty ? "Your picture goes here" : "The picture is gone", button: "Choose") { [weak self] in self?.edit() }
        }
        let wide = CGFloat(image.width), high = CGFloat(image.height), by = max(c.size.width / wide, c.size.height / high)
        let box = CGRect(x: (c.size.width - wide * by) / 2, y: (c.size.height - high * by) / 2, width: wide * by, height: high * by)
        NSGraphicsContext.saveGraphicsState()
        frame(c).addClip()
        NSImage(cgImage: image, size: box.size).draw(in: box, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: [.interpolation: NSImageInterpolation.high.rawValue])
        NSGraphicsContext.restoreGraphicsState()
        c.say("Picture")
    }

    private func load() {
        let key = self["file"] + size.rawValue
        if key != shown { shown = key; image = PhotoCard.file(self["file"]).flatMap { PhotoCard.read($0, size == .small ? 520 : 1000) } }
    }

    override var bare: Bool { load(); return image != nil || sample }
    override func offers(_ option: Option) -> Bool { size != .medium || option.key != "shape" }
    private func frame(_ c: Canvas) -> NSBezierPath {
        guard size != .medium, let shape = Shape(rawValue: self["shape"]) else { return NSBezierPath(roundedRect: c.rect, xRadius: c.corner, yRadius: c.corner) }
        return shape.path(in: c.rect.insetBy(dx: 1, dy: 1))
    }

    /// For the window where widgets are chosen: a small landscape.
    private func hills(_ c: Canvas) {
        NSGraphicsContext.saveGraphicsState()
        frame(c).addClip()
        c.fill(NSBezierPath(rect: c.rect), c.palette.card)
        let w = c.size.width, h = c.size.height
        c.fill(Shape.sun.path(in: CGRect(x: w * 0.6, y: h * 0.16, width: h * 0.3, height: h * 0.3)), c.palette.accent)
        for (x, y, r, color) in [(0.2, 1.25, 0.75, c.palette.track), (0.85, 1.35, 0.72, c.palette.soft), (0.45, 1.6, 0.85, c.palette.accent.withAlphaComponent(0.55))] {
            c.fill(NSBezierPath(ovalIn: CGRect(x: w * x - w * r, y: h * y - h * r, width: w * r * 2, height: h * r * 2)), color)
        }
        NSGraphicsContext.restoreGraphicsState()
    }
}

final class BallCard: Card {
    static let answers = ["Yes, go for it", "Looks good to me", "Without a doubt", "Yes, but not today", "The odds like you", "Ask your mum first", "Sleep on it", "Try again after tea",
                          "Too foggy to say", "Maybe. Bring snacks", "I would wait a week", "Better not", "Not with those shoes", "My sources say no", "Very unlikely", "Only on a Tuesday"]
    private var answer = "", turned = 0.0, busy = false
    override var bare: Bool { true }

    private func shake() {
        guard !busy else { return }
        busy = true
        answer = ""
        animate(0.7) { [weak self] part in
            guard let self else { return }
            self.turned = part == 1 ? 0 : sin(part * .pi * 5) * (1 - part) * 0.35
            if part == 1 { self.busy = false; self.answer = BallCard.answers.randomElement() ?? "" }
        }
    }

    override func draw(_ c: Canvas) {
        let side = min(c.size.width, c.size.height), box = CGRect(x: 1, y: 1, width: side - 2, height: side - 2)
        c.fill(Shape.cookie12.path(in: box, turned: turned), c.palette.accent)
        let inner = CGRect(x: box.midX - side * 0.29, y: box.midY - side * 0.29, width: side * 0.58, height: side * 0.58)
        c.fill(Shape.circle.path(in: inner), c.palette.onAccent)
        let shown = sample ? "Yes, go for it" : answer
        if shown.isEmpty {
            c.text(busy ? "…" : "8", side * 0.34, .black, c.palette.accent, in: inner, align: .center, middle: true, silent: true)
            c.say("Think of a question, then click")
        } else {
            c.text(shown, side * 0.088, .heavy, c.palette.accent, in: inner.insetBy(dx: side * 0.05, dy: 0), align: .center, lines: 3, middle: true)
        }
        c.hit("ask", box, "Ask") { [weak self] in self?.shake() }
    }
}
