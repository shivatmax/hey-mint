// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Where the faces are in a video, twice a second, so that a wide video can be cut to a tall one around them. Where, not who.

import AVFoundation
import Vision

enum Gaze {
    static func find(_ url: URL, _ source: Source, far: (Double) -> Void) async throws -> [Pointer.Move] {
        let make = AVAssetImageGenerator(asset: AVURLAsset(url: url)), step = max(0.5, source.length / 1200), count = max(1, Int(source.length / step))
        make.maximumSize = CGSize(width: 640, height: 640)
        make.appliesPreferredTrackTransform = true
        (make.requestedTimeToleranceBefore, make.requestedTimeToleranceAfter) = (CMTime(seconds: 0.2, preferredTimescale: 600), CMTime(seconds: 0.2, preferredTimescale: 600))
        var out: [Pointer.Move] = [], isRead = false
        for n in 0..<count {
            try Task.checkCancellation()
            let at = Double(n) * step
            if let image = try? await make.image(at: Movie.time(at)).image {
                isRead = true
                let ask = VNDetectFaceRectanglesRequest()
                try? VNImageRequestHandler(cgImage: image).perform([ask])
                // (the middle of all faces, the large ones count most)
                var sum = (x: 0.0, y: 0.0, all: 0.0)
                for face in ask.results ?? [] { let much = face.boundingBox.width * face.boundingBox.height; sum.x += face.boundingBox.midX * much; sum.y += (1 - face.boundingBox.midY) * much; sum.all += much }
                if sum.all > 0 { out.append(Pointer.Move(at: at, x: sum.x / sum.all, y: sum.y / sum.all)) }
            }
            far(Double(n + 1) / Double(count))
        }
        // (that nobody is in it is only known when it was seen)
        try Task.checkCancellation()
        guard isRead else { throw Trouble("“\(url.lastPathComponent)” can't be read, so no faces were looked for.") }
        return calm(out)
    }

    /// Small movements of a head are not followed.
    static func calm(_ looks: [Pointer.Move]) -> [Pointer.Move] {
        guard var last = looks.first else { return [] }
        last.at = 0
        var out = [last]
        for look in looks where hypot(look.x - last.x, look.y - last.y) > 0.06 { last = look; out.append(look) }
        return out
    }
}
