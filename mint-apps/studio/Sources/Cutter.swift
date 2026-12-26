// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Takes the background away: finds the people or the main thing in a picture with Apple's Vision, on this Mac, or removes one colour.

import AppKit
import CoreImage
import CoreImage.CIFilterBuiltins
import Vision

final class Cutter {
    private let context: CIContext
    private var sequence = VNSequenceRequestHandler(), last: (key: String, mask: CIImage)?, pool: CVPixelBufferPool?, poolSize = CGSize.zero
    init(_ context: CIContext) { self.context = context }

    /// The picture without its background (clear where it was). `key`: the same picture has the same key; nil: every one is new.
    func cut(_ image: CIImage, _ how: Cutout, key: String? = nil) -> CIImage {
        guard image.extent.width >= 1, image.extent.height >= 1, !image.extent.isInfinite else { return image }
        if how.what == "green" { return Self.unkeyed(image, Paint.color(how.key), how.near) }
        guard how.what == "person" || how.what == "thing" else { return image }
        let stamp = key.map { "\($0)|\(how.what)|\(how.fine)" }
        let mask: CIImage
        if let stamp, let last, last.key == stamp { mask = last.mask } else {
            guard let found = self.mask(image, how, still: key != nil) else { return how.what == "person" ? CIImage(color: .clear).cropped(to: image.extent) : image }
            mask = found
            last = stamp.map { ($0, found) }
        }
        return Self.masked(Self.clean(image, mask), mask)
    }

    private static func masked(_ image: CIImage, _ mask: CIImage) -> CIImage {
        let blend = CIFilter.blendWithMask()
        (blend.inputImage, blend.backgroundImage, blend.maskImage) = (image, CIImage(color: .clear).cropped(to: image.extent), mask)
        return blend.outputImage?.cropped(to: image.extent) ?? image
    }

    /// Along the edge the old background is mixed into the colours. They are taken from a little further inside instead.
    private static func clean(_ image: CIImage, _ mask: CIImage) -> CIImage {
        let most = max(image.extent.width, image.extent.height), wide = max(2, most / 350)
        let small = mask.clampedToExtent().applyingFilter("CIMorphologyMinimum", parameters: ["inputRadius": wide]).applyingGaussianBlur(sigma: wide / 2)
        let sure = CIFilter.colorControls()                                // (only what surely belongs to it)
        (sure.inputImage, sure.contrast, sure.brightness, sure.saturation) = (small.cropped(to: image.extent), 3, -0.9, 1)
        guard let inner = sure.outputImage.map(clamped) else { return image }
        let inside = masked(image, inner)
        let spread = inside.applyingGaussianBlur(sigma: wide * 1.5).unpremultiplyingAlpha().cropped(to: image.extent)
        return inside.composited(over: spread.settingAlphaOne(in: image.extent)).cropped(to: image.extent)
    }
    /// (more contrast takes a mask past black and white, and what is cut out would get brighter)
    private static func clamped(_ image: CIImage) -> CIImage { image.applyingFilter("CIColorClamp") }

    private func mask(_ image: CIImage, _ how: Cutout, still: Bool) -> CIImage? {
        // (it looks at a smaller copy: the networks shrink it anyway)
        let most = still ? 2048.0 : 1280.0, part = min(1, most / max(image.extent.width, image.extent.height))
        let size = CGSize(width: max(16, (image.extent.width * part).rounded()), height: max(16, (image.extent.height * part).rounded()))
        guard let buffer = buffer(size) else { return nil }
        let small = image.transformed(by: CGAffineTransform(translationX: -image.extent.minX, y: -image.extent.minY)
            .concatenating(CGAffineTransform(scaleX: size.width / image.extent.width, y: size.height / image.extent.height)), highQualityDownsample: true)
        context.render(small.composited(over: CIImage(color: .black)), to: buffer, bounds: CGRect(origin: .zero, size: size), colorSpace: Paint.space)
        let found: CVPixelBuffer
        if how.what == "person" {
            let ask = VNGeneratePersonSegmentationRequest()
            ask.qualityLevel = still || how.fine ? .accurate : .balanced
            ask.outputPixelFormat = kCVPixelFormatType_OneComponent8
            guard (try? sequence.perform([ask], on: buffer)) != nil, let mask = ask.results?.first?.pixelBuffer else { return nil }
            found = mask
        } else {
            let look = VNImageRequestHandler(cvPixelBuffer: buffer), ask = VNGenerateForegroundInstanceMaskRequest()
            guard (try? look.perform([ask])) != nil, let things = ask.results?.first, let mask = try? things.generateScaledMaskForImage(forInstances: things.allInstances, from: look) else { return nil }
            found = mask
        }
        let raw = CIImage(cvPixelBuffer: found, options: [.colorSpace: NSNull()])
        var mask = raw.transformed(by: CGAffineTransform(scaleX: size.width / raw.extent.width, y: size.height / raw.extent.height))
        // its edge follows the edges in the picture
        let fit = CIFilter(name: "CIGuidedFilter", parameters: ["inputImage": mask, "inputGuideImage": small, "inputRadius": still ? 6 : 4, "inputEpsilon": 0.0002])
        if let fine = fit?.outputImage { mask = fine.cropped(to: CGRect(origin: .zero, size: size)) }
        // and is a little tighter, so nothing of the old background shines along it
        let tight = CIFilter.colorControls()
        (tight.inputImage, tight.contrast, tight.brightness, tight.saturation) = (mask, 1.35, -0.03, 1)
        mask = Self.clamped(tight.outputImage ?? mask).transformed(by: CGAffineTransform(scaleX: image.extent.width / size.width, y: image.extent.height / size.height)
            .concatenating(CGAffineTransform(translationX: image.extent.minX, y: image.extent.minY)))
        guard still, let kept = context.createCGImage(mask, from: image.extent, format: .L8, colorSpace: nil) else { return mask }
        return CIImage(cgImage: kept, options: [.colorSpace: NSNull()]).transformed(by: CGAffineTransform(translationX: image.extent.minX, y: image.extent.minY))
    }

    private func buffer(_ size: CGSize) -> CVPixelBuffer? {
        if pool == nil || poolSize != size {
            let how = [kCVPixelBufferWidthKey: Int(size.width), kCVPixelBufferHeightKey: Int(size.height), kCVPixelBufferPixelFormatTypeKey: kCVPixelFormatType_32BGRA,
                       kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary] as CFDictionary
            (pool, poolSize) = (nil, size)
            CVPixelBufferPoolCreate(nil, nil, how, &pool)
            sequence = VNSequenceRequestHandler()
        }
        var made: CVPixelBuffer?
        if let pool { CVPixelBufferPoolCreatePixelBuffer(nil, pool, &made) }
        return made
    }

    // --- one colour goes

    private static var cubes: [String: Data] = [:]
    private static let lock = NSLock()

    static func unkeyed(_ image: CIImage, _ color: NSColor, _ near: Double) -> CIImage {
        guard let c = color.usingColorSpace(.sRGB) else { return image }
        let n = 32, name = "\(Paint.hex(color))|\(Int(near * 100))"
        lock.lock()
        defer { lock.unlock() }
        if cubes[name] == nil {
            func tone(_ r: Double, _ g: Double, _ b: Double) -> (Double, Double) { (-0.169 * r - 0.331 * g + 0.5 * b, 0.5 * r - 0.419 * g - 0.081 * b) }
            let key = tone(c.redComponent, c.greenComponent, c.blueComponent), strong = max(0.05, hypot(key.0, key.1)), way = (key.0 / strong, key.1 / strong)
            var table = [Float](repeating: 0, count: n * n * n * 4), at = 0
            for b in 0..<n { for g in 0..<n { for r in 0..<n {
                var rgb = [Double(r), Double(g), Double(b)].map { $0 / Double(n - 1) }
                let own = tone(rgb[0], rgb[1], rgb[2])
                // how far it goes the way of the colour, less what it goes sideways
                let along = own.0 * way.0 + own.1 * way.1, off = abs(own.0 * way.1 - own.1 * way.0), much = (along - off * 0.8) / strong
                let edge = 0.62 - near * 0.55, alpha = 1 - min(1, max(0, (much - edge) / 0.22))
                // what is left of its shine goes too
                let spill = max(0, along - off) * 0.9
                if spill > 0 { rgb[0] -= spill * 1.402 * way.1; rgb[1] += spill * (0.344 * way.0 + 0.714 * way.1); rgb[2] -= spill * 1.772 * way.0 }
                for c in 0..<3 { table[at + c] = Float(min(1, max(0, rgb[c])) * alpha) }
                table[at + 3] = Float(alpha)
                at += 4
            } } }
            if cubes.count > 12 { cubes = [:] }
            cubes[name] = table.withUnsafeBufferPointer { Data(buffer: $0) }
        }
        let cube = CIFilter.colorCube()
        (cube.inputImage, cube.cubeDimension, cube.cubeData) = (image, Float(n), cubes[name]!)
        return cube.outputImage ?? image
    }
}
