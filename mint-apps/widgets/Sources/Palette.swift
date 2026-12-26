// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The colours. One hue, from the wallpaper or chosen, gives every card its tones (in OKLCH: steps of lightness that look even).

import AppKit
import ImageIO

/// A hue (degrees) and how strong it is.
struct Hue: Equatable {
    var degrees: Double, strength: Double
    static let named: [(key: String, name: String, hue: Hue)] = [
        ("mint", "Mint", Hue(degrees: 168, strength: 1)), ("blue", "Blue", Hue(degrees: 252, strength: 1)),
        ("violet", "Violet", Hue(degrees: 298, strength: 1)), ("rose", "Rose", Hue(degrees: 5, strength: 1)), ("red", "Red", Hue(degrees: 25, strength: 1.45)),
        ("orange", "Orange", Hue(degrees: 55, strength: 1)), ("yellow", "Yellow", Hue(degrees: 92, strength: 1)),
        ("green", "Green", Hue(degrees: 140, strength: 1)), ("grey", "Grey", Hue(degrees: 250, strength: 0.08))]
    static func of(_ key: String) -> Hue? { named.first { $0.key == key }?.hue }
    func turned(_ by: Double) -> Hue { Hue(degrees: degrees + by, strength: strength) }
}

/// The colours of one card.
struct Palette: Equatable {
    let card, ink, faint, accent, onAccent, soft, track: NSColor
    let dark: Bool

    init(_ hue: Hue, dark: Bool, plain: Bool = false, accent own: Hue? = nil) {
        func tone(_ light: Double, _ chroma: Double) -> NSColor { oklch(light, chroma * hue.strength, hue.degrees) }
        // A strong hue (red) is a little darker, or it would be pink.
        func mark(_ light: Double, _ chroma: Double) -> NSColor { oklch((own ?? hue).strength > 1 ? light - (dark ? 0.12 : -0.05) : light, chroma * (own ?? hue).strength, (own ?? hue).degrees) }
        self.dark = dark
        if dark {
            card = plain ? tone(0.25, 0.018) : tone(0.33, 0.062)
            ink = tone(0.95, 0.025)
            faint = tone(0.78, 0.045)
            accent = mark(0.82, 0.125)
            onAccent = mark(0.25, 0.06)
            soft = plain ? tone(0.33, 0.03) : tone(0.43, 0.085)
            track = plain ? tone(0.36, 0.03) : tone(0.45, 0.06)
        } else {
            card = plain ? tone(0.97, 0.012) : tone(0.91, 0.062)
            ink = tone(0.25, 0.05)
            faint = tone(0.45, 0.06)
            accent = mark(0.50, 0.135)
            onAccent = mark(0.985, 0.012)
            soft = plain ? tone(0.92, 0.035) : tone(0.83, 0.095)
            track = plain ? tone(0.89, 0.03) : tone(0.82, 0.06)
        }
    }
}

/// The nearest colour a screen has: strength gives way first, lightness and hue stay.
func oklch(_ light: Double, _ chroma: Double, _ degrees: Double) -> NSColor {
    var c = chroma
    for _ in 0..<24 {
        let (r, g, b) = linear(light, c, degrees)
        if min(r, g, b) >= -0.0005, max(r, g, b) <= 1.0005 { break }
        c *= 0.92
    }
    let (r, g, b) = linear(light, c, degrees)
    func curve(_ x: Double) -> CGFloat {
        let x = min(1, max(0, x))
        return x <= 0.0031308 ? 12.92 * x : 1.055 * pow(x, 1 / 2.4) - 0.055
    }
    return NSColor(srgbRed: curve(r), green: curve(g), blue: curve(b), alpha: 1)
}

private func linear(_ light: Double, _ chroma: Double, _ degrees: Double) -> (Double, Double, Double) {
    let a = chroma * cos(degrees * .pi / 180), b = chroma * sin(degrees * .pi / 180)
    let l = pow(light + 0.3963377774 * a + 0.2158037573 * b, 3)
    let m = pow(light - 0.1055613458 * a - 0.0638541728 * b, 3)
    let s = pow(light - 0.0894841775 * a - 1.2914855480 * b, 3)
    return (4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s)
}

/// (strength, hue) of a colour given in sRGB, 0...1.
func chromaAndHue(_ r: Double, _ g: Double, _ b: Double) -> (Double, Double) {
    func line(_ x: Double) -> Double { x <= 0.04045 ? x / 12.92 : pow((x + 0.055) / 1.055, 2.4) }
    let (r, g, b) = (line(r), line(g), line(b))
    let l = cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    let m = cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    let s = cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    let a = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s
    let c = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s
    let turn = atan2(c, a) * 180 / .pi
    return (hypot(a, c), turn < 0 ? turn + 360 : turn)
}

enum Wallpaper {
    /// The hue most of the colour in a picture has; a picture without colour gives a weak one. nil: it can't be read.
    static func hue(of file: URL) -> Hue? {
        guard let source = CGImageSourceCreateWithURL(file as CFURL, [kCGImageSourceShouldCache: false] as CFDictionary),
              let image = CGImageSourceCreateThumbnailAtIndex(source, 0, [
                kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: 64] as CFDictionary)
        else { return nil }
        return hue(of: image)
    }

    static func hue(of image: CGImage) -> Hue? {
        let side = 40
        var bytes = [UInt8](repeating: 0, count: side * side * 4)
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let context = CGContext(data: &bytes, width: side, height: side, bitsPerComponent: 8, bytesPerRow: side * 4,
                                      space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        context.draw(image, in: CGRect(x: 0, y: 0, width: side, height: side))
        var bins = [Double](repeating: 0, count: 36), all = 0.0
        for n in stride(from: 0, to: bytes.count, by: 4) {
            let (chroma, hue) = chromaAndHue(Double(bytes[n]) / 255, Double(bytes[n + 1]) / 255, Double(bytes[n + 2]) / 255)
            all += chroma
            if chroma > 0.02 { bins[Int(hue / 10) % 36] += chroma }
        }
        let round: [Double] = (0..<36).map { (n: Int) -> Double in       // (typed: too much for an older Swift otherwise)
            let left: Double = bins[(n + 35) % 36] * 0.6, right: Double = bins[(n + 1) % 36] * 0.6
            return left + bins[n] + right
        }
        let best = round.indices.max { round[$0] < round[$1] } ?? 0
        let mean = all / Double(side * side)
        return Hue(degrees: Double(best) * 10 + 5, strength: mean < 0.012 ? 0.1 : min(1, 0.55 + mean * 7))
    }

    /// The picture behind the desktop, unless it lies in a folder macOS asks about: no box for a colour.
    @MainActor static func file(on screen: NSScreen?) -> URL? {
        guard let screen, let file = NSWorkspace.shared.desktopImageURL(for: screen) else { return nil }
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let asks = ["Desktop", "Documents", "Downloads", "Library/Mobile Documents"].map { "\(home)/\($0)/" }
        let path = file.resolvingSymlinksInPath().path
        return asks.contains { path.hasPrefix($0) } || path.hasPrefix("/Volumes/") ? nil : file
    }
}
