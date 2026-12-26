// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Pictures that are drawn once and then laid over many frames: backgrounds, shadows, words, arrows. All in the colours videos use.

import AppKit
import CoreImage

enum Paint {
    static let space = CGColorSpace(name: CGColorSpace.itur_709) ?? CGColorSpaceCreateDeviceRGB()

    /// A picture drawn by hand; the origin is at the bottom left. Works on any thread.
    static func draw(_ wide: Int, _ high: Int, _ job: (CGContext) -> Void) -> CGImage? {
        guard wide > 0, high > 0, let context = CGContext(data: nil, width: wide, height: high, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                                                          bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue) else { return nil }
        context.interpolationQuality = .high
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: false)
        job(context)
        NSGraphicsContext.restoreGraphicsState()
        return context.makeImage()
    }

    static func image(_ made: CGImage?) -> CIImage { made.map { CIImage(cgImage: $0, options: [.colorSpace: NSNull()]) } ?? CIImage.empty() }

    static func color(_ hex: String) -> NSColor {
        let digits = hex.hasPrefix("#") ? String(hex.dropFirst()) : hex
        guard digits.count == 6, let n = UInt32(digits, radix: 16) else { return .white }
        return NSColor(srgbRed: CGFloat(n >> 16 & 255) / 255, green: CGFloat(n >> 8 & 255) / 255, blue: CGFloat(n & 255) / 255, alpha: 1)
    }

    static func hex(_ color: NSColor) -> String {
        guard let c = color.usingColorSpace(.sRGB) else { return "#FFFFFF" }
        func part(_ v: CGFloat) -> Int { Int((min(1, max(0, v)) * 255).rounded()) }
        return String(format: "#%02X%02X%02X", part(c.redComponent), part(c.greenComponent), part(c.blueComponent))
    }

    static func isLight(_ color: NSColor) -> Bool {
        guard let c = color.usingColorSpace(.sRGB) else { return true }
        return 0.299 * c.redComponent + 0.587 * c.greenComponent + 0.114 * c.blueComponent > 0.6
    }

    // --- backgrounds

    struct Wash { var name: String, words: String, base: String, blobs: [(String, Double, Double, Double)] }

    static let washes: [Wash] = [
        Wash(name: "mint", words: "Mint", base: "#0F9E77", blobs: [("#7CF0C8", 0.15, 0.9, 0.7), ("#0B5D63", 0.95, 0.1, 0.8), ("#35C7A0", 0.7, 0.75, 0.5)]),
        Wash(name: "dawn", words: "Dawn", base: "#F39A7B", blobs: [("#FFD9A0", 0.1, 0.15, 0.7), ("#D65C8D", 0.95, 0.9, 0.8), ("#FFB27A", 0.55, 0.4, 0.5)]),
        Wash(name: "sea", words: "Sea", base: "#2C7BE0", blobs: [("#8AD8FF", 0.1, 0.95, 0.7), ("#1B3C9C", 0.95, 0.1, 0.8), ("#46B4F0", 0.7, 0.8, 0.5)]),
        Wash(name: "grape", words: "Grape", base: "#7A4BD6", blobs: [("#D7A6FF", 0.1, 0.9, 0.65), ("#33258F", 0.95, 0.05, 0.85), ("#E36BB8", 0.85, 0.9, 0.5)]),
        Wash(name: "peach", words: "Peach", base: "#FBD3BF", blobs: [("#FFF1E0", 0.15, 0.9, 0.7), ("#F7A9A0", 0.9, 0.15, 0.7), ("#FFD5E5", 0.85, 0.9, 0.5)]),
        Wash(name: "sky", words: "Sky", base: "#BBD8F7", blobs: [("#FFFFFF", 0.2, 0.95, 0.6), ("#8FB4EE", 0.95, 0.1, 0.8), ("#DCE9FF", 0.6, 0.5, 0.4)]),
        Wash(name: "moss", words: "Moss", base: "#5C7F4F", blobs: [("#C9DB9A", 0.1, 0.9, 0.65), ("#27463C", 0.95, 0.1, 0.85), ("#87A867", 0.7, 0.8, 0.45)]),
        Wash(name: "sand", words: "Sand", base: "#E6D8C3", blobs: [("#FBF4E8", 0.15, 0.9, 0.7), ("#C9B08E", 0.95, 0.1, 0.75), ("#EFE2CF", 0.6, 0.6, 0.4)]),
        Wash(name: "candy", words: "Candy", base: "#FF7AB6", blobs: [("#FFD1A8", 0.1, 0.1, 0.7), ("#8C6BFF", 0.95, 0.95, 0.85), ("#FF9BD0", 0.4, 0.8, 0.5)]),
        Wash(name: "night", words: "Night", base: "#141A2E", blobs: [("#3E4C8C", 0.1, 0.95, 0.75), ("#0A0D18", 0.9, 0.1, 0.8), ("#4B2F73", 0.95, 0.85, 0.6)]),
        Wash(name: "ink", words: "Ink", base: "#17191B", blobs: [("#33393D", 0.15, 0.95, 0.75), ("#0C0D0E", 0.95, 0.1, 0.8)]),
        Wash(name: "paper", words: "Paper", base: "#F1F1EF", blobs: [("#FFFFFF", 0.2, 0.9, 0.7), ("#DEDEDA", 0.95, 0.1, 0.7)]),
    ]

    static func wash(_ name: String, _ wide: Int, _ high: Int) -> CGImage? {
        let wash = washes.first { $0.name == name } ?? washes[0]
        // (soft enough to be drawn small; a little noise keeps the video from showing steps)
        let small = min(1, 960 / Double(max(wide, high, 1))), w = max(2, Int(Double(wide) * small)), h = max(2, Int(Double(high) * small))
        return draw(w, h) { context in
            context.setFillColor(color(wash.base).cgColor)
            context.fill(CGRect(x: 0, y: 0, width: w, height: h))
            for (hex, x, y, reach) in wash.blobs {
                let tone = color(hex), steps: [CGFloat] = [0, 0.35, 0.7, 1], fade: [CGFloat] = [0.95, 0.62, 0.2, 0]
                guard let ramp = CGGradient(colorsSpace: space, colors: fade.map { tone.withAlphaComponent($0).cgColor } as CFArray, locations: steps) else { continue }
                let middle = CGPoint(x: Double(w) * x, y: Double(h) * y)
                context.drawRadialGradient(ramp, startCenter: middle, startRadius: 0, endCenter: middle, endRadius: Double(max(w, h)) * reach, options: [])
            }
            guard let bytes = context.data?.assumingMemoryBound(to: UInt8.self) else { return }
            var seed: UInt32 = 7
            for y in 0..<h {
                let row = bytes + y * context.bytesPerRow
                for x in 0..<w {
                    seed = seed &* 1664525 &+ 1013904223
                    let grain = Int(seed >> 30) - 1
                    for c in 0..<3 { row[x * 4 + c] = UInt8(min(255, max(0, Int(row[x * 4 + c]) + grain))) }
                }
            }
        }
    }

    // --- shapes

    /// The shadow of a rounded card, with nothing where the card is not. `reach`: how much larger the picture is on every side.
    static func shadow(_ size: CGSize, corner: CGFloat, strength: Double, reach: CGFloat) -> CGImage? {
        let small = min(1, 900 / max(size.width, size.height)), w = (size.width + 2 * reach) * small, h = (size.height + 2 * reach) * small
        return draw(Int(w.rounded()), Int(h.rounded())) { context in
            let card = CGRect(x: reach * small, y: reach * small, width: size.width * small, height: size.height * small)
            // (the card itself is drawn far away: only its shadow falls here)
            for (blur, down, dark) in [(reach * 0.9, reach * 0.28, 0.42), (reach * 0.25, reach * 0.06, 0.28)] {
                context.setShadow(offset: CGSize(width: w * 2, height: -down * small), blur: blur * small, color: NSColor.black.withAlphaComponent(dark * strength * 2).cgColor)
                context.setFillColor(.black)
                context.addPath(CGPath(roundedRect: card.offsetBy(dx: -w * 2, dy: 0), cornerWidth: min(corner * small, card.width / 2), cornerHeight: min(corner * small, card.height / 2), transform: nil))
                context.fillPath()
            }
        }
    }

    static func font(_ size: CGFloat, _ weight: NSFont.Weight, round: Bool = false) -> NSFont {
        let font = NSFont.systemFont(ofSize: size, weight: weight)
        return round ? font.fontDescriptor.withDesign(.rounded).flatMap { NSFont(descriptor: $0, size: size) } ?? font : font
    }

    /// Words, on several lines if they must. The picture is as large as they need.
    static func text(_ words: String, size: CGFloat, color: NSColor, style: String, most: CGFloat) -> CGImage? {
        let weight: NSFont.Weight = style == "big" ? .heavy : style == "card" ? .semibold : .bold
        let lines = NSMutableParagraphStyle()
        lines.alignment = .center
        lines.lineHeightMultiple = style == "big" ? 0.95 : 1.05
        var how: [NSAttributedString.Key: Any] = [.font: font(size, weight, round: style == "big"), .foregroundColor: color, .paragraphStyle: lines]
        if style == "big" { how[.kern] = -size * 0.015 }
        let text = NSAttributedString(string: words.isEmpty ? " " : words, attributes: how)
        let box = text.boundingRect(with: CGSize(width: most, height: 20000), options: [.usesLineFragmentOrigin, .usesFontLeading]).size
        let side = style == "card" ? CGSize(width: size * 0.7, height: size * 0.42) : CGSize(width: size * 0.45, height: size * 0.45)
        let w = ceil(box.width) + 2 * side.width, h = ceil(box.height) + 2 * side.height
        return draw(Int(w), Int(h)) { context in
            if style == "card" {
                let light = isLight(color)
                context.setFillColor((light ? NSColor(srgbRed: 0.07, green: 0.08, blue: 0.09, alpha: 0.86) : NSColor.white.withAlphaComponent(0.94)).cgColor)
                context.addPath(CGPath(roundedRect: CGRect(x: 0, y: 0, width: w, height: h), cornerWidth: min(size * 0.55, h / 2), cornerHeight: min(size * 0.55, h / 2), transform: nil))
                context.fillPath()
            } else {
                context.setShadow(offset: CGSize(width: 0, height: -size * 0.04), blur: size * 0.28, color: NSColor.black.withAlphaComponent(isLight(color) ? 0.55 : 0).cgColor)
            }
            text.draw(with: CGRect(x: side.width, y: side.height, width: ceil(box.width), height: ceil(box.height)), options: [.usesLineFragmentOrigin, .usesFontLeading])
        }
    }

    /// One line of captions; `lit` is the word being said.
    static func caption(_ words: [String], lit: Int?, style: Lines, size: CGFloat) -> CGImage? {
        let strong = style.style == "bold", text = NSMutableAttributedString(), face = font(size, strong ? .heavy : .semibold, round: strong)
        for (n, word) in words.enumerated() {
            let isLit = style.lit && n == lit
            let ink: NSColor = isLit ? color(style.color) : .white
            text.append(NSAttributedString(string: (n == 0 ? "" : " ") + (style.upper ? word.uppercased() : word), attributes: [.font: face, .foregroundColor: ink]))
        }
        let line = CTLineCreateWithAttributedString(text), wide = CGFloat(CTLineGetTypographicBounds(line, nil, nil, nil))
        let side = CGSize(width: size * 0.6, height: size * (style.style == "card" ? 0.34 : 0.4)), high = face.ascender - face.descender
        let w = ceil(wide) + 2 * side.width, h = ceil(high) + 2 * side.height
        return draw(Int(w), Int(h)) { context in
            if style.style == "card" {
                context.setFillColor(NSColor.black.withAlphaComponent(0.72).cgColor)
                context.addPath(CGPath(roundedRect: CGRect(x: 0, y: 0, width: w, height: h), cornerWidth: h * 0.3, cornerHeight: h * 0.3, transform: nil))
                context.fillPath()
            }
            let base = CGPoint(x: side.width, y: side.height - face.descender)
            if strong {                                 // an outline under the letters
                context.saveGState()
                context.setTextDrawingMode(.stroke)
                context.setLineWidth(size * 0.17)
                context.setLineJoin(.round)
                let under = NSMutableAttributedString(attributedString: text)
                under.addAttribute(.foregroundColor, value: NSColor.black, range: NSRange(location: 0, length: under.length))
                under.addAttribute(.strokeColor, value: NSColor.black, range: NSRange(location: 0, length: under.length))
                context.setStrokeColor(.black)
                context.textPosition = base
                CTLineDraw(CTLineCreateWithAttributedString(under), context)
                context.restoreGState()
            } else if style.style == "plain" {
                context.setShadow(offset: CGSize(width: 0, height: -size * 0.03), blur: size * 0.25, color: NSColor.black.withAlphaComponent(0.8).cgColor)
            }
            context.setTextDrawingMode(.fill)
            context.textPosition = base
            CTLineDraw(line, context)
        }
    }

    static func width(_ words: String, style: Lines, size: CGFloat) -> CGFloat {
        let strong = style.style == "bold"
        return NSAttributedString(string: style.upper ? words.uppercased() : words, attributes: [.font: font(size, strong ? .heavy : .semibold, round: strong)]).size().width
    }

    /// Keys that were pressed: ⌘ K
    static func keys(_ words: String, size: CGFloat) -> CGImage? {
        let caps = words.split(separator: " ").map { NSAttributedString(string: String($0), attributes: [.font: font(size, .semibold), .foregroundColor: NSColor.white]) }
        let high = size * 1.9, gap = size * 0.28, wide = caps.map { max(high, ceil($0.size().width) + size * 1.1) }
        return draw(Int(wide.reduce(0, +) + gap * CGFloat(max(0, caps.count - 1)) + 4), Int(high + 4)) { context in
            var x: CGFloat = 2
            for (cap, w) in zip(caps, wide) {
                let box = CGRect(x: x, y: 2, width: w, height: high), path = CGPath(roundedRect: box, cornerWidth: size * 0.45, cornerHeight: size * 0.45, transform: nil)
                context.addPath(path); context.setFillColor(NSColor(srgbRed: 0.09, green: 0.10, blue: 0.11, alpha: 0.88).cgColor); context.fillPath()
                context.addPath(path); context.setStrokeColor(NSColor.white.withAlphaComponent(0.22).cgColor); context.setLineWidth(max(1, size * 0.05)); context.strokePath()
                let own = cap.size()
                cap.draw(at: CGPoint(x: box.midX - own.width / 2, y: box.midY - own.height / 2))
                x += w + gap
            }
        }
    }

    /// An arrow from one point to another, both inside a picture of this size.
    static func arrow(_ size: CGSize, from: CGPoint, to: CGPoint, thick: CGFloat, color: NSColor) -> CGImage? {
        draw(Int(size.width), Int(size.height)) { context in
            let long = hypot(to.x - from.x, to.y - from.y)
            guard long > 1 else { return }
            let way = CGPoint(x: (to.x - from.x) / long, y: (to.y - from.y) / long), side = CGPoint(x: -way.y, y: way.x)
            let head = min(thick * 3.6, long * 0.6), neck = CGPoint(x: to.x - way.x * head * 0.82, y: to.y - way.y * head * 0.82), foot = CGPoint(x: to.x - way.x * head, y: to.y - way.y * head)
            func off(_ p: CGPoint, _ by: CGFloat) -> CGPoint { CGPoint(x: p.x + side.x * by, y: p.y + side.y * by) }
            let path = CGMutablePath()
            path.addLines(between: [off(from, thick * 0.22), off(neck, thick * 0.5), off(foot, head * 0.56), to, off(foot, -head * 0.56), off(neck, -thick * 0.5), off(from, -thick * 0.22)])
            path.closeSubpath()
            context.setShadow(offset: CGSize(width: 0, height: -thick * 0.2), blur: thick * 0.9, color: NSColor.black.withAlphaComponent(0.4).cgColor)
            context.beginTransparencyLayer(auxiliaryInfo: nil)
            context.setLineJoin(.round)
            context.setLineWidth(thick * 0.35)
            context.setFillColor(color.cgColor)
            context.setStrokeColor(color.cgColor)
            context.addPath(path)
            context.drawPath(using: .fillStroke)
            context.endTransparencyLayer()
        }
    }

    static func box(_ size: CGSize, inside: CGRect, thick: CGFloat, color: NSColor) -> CGImage? {
        draw(Int(size.width), Int(size.height)) { context in
            context.setShadow(offset: CGSize(width: 0, height: -thick * 0.3), blur: thick * 1.4, color: NSColor.black.withAlphaComponent(0.4).cgColor)
            context.setStrokeColor(color.cgColor)
            context.setLineWidth(thick)
            let round = min(thick * 2.2, inside.width / 2, inside.height / 2)
            context.addPath(CGPath(roundedRect: inside, cornerWidth: round, cornerHeight: round, transform: nil))
            context.strokePath()
        }
    }

    /// Mint Studio's own arrow, for recordings without the Mac's.
    static func pointer(_ high: CGFloat) -> CGImage? {
        draw(Int(high * 0.75), Int(high)) { context in
            let u = high / 24, path = CGMutablePath()
            path.addLines(between: [(3, 22), (3, 5), (7, 8.6), (9.7, 2.6), (12.4, 3.8), (9.8, 9.6), (15, 9.8)].map { CGPoint(x: $0.0 * u, y: $0.1 * u) })
            path.closeSubpath()
            context.setLineJoin(.round)
            context.addPath(path); context.setStrokeColor(.white); context.setLineWidth(2.4 * u); context.strokePath()
            context.addPath(path); context.setFillColor(.black); context.fillPath()
        }
    }
}
