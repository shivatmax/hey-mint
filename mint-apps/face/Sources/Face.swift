// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One picture: where the face is, and how it turns. Apple's Vision finds it; nothing leaves the Mac.

import AppKit
import CoreVideo
import Vision

enum Part: Int, CaseIterable { case leftEye, rightEye, leftBrow, rightBrow, nose, crest, middle, lips }

struct Face {
    var box: CGRect                         // pixels, from the top left
    var parts: [Part: [CGPoint]] = [:]      // the same
    var yaw = 0.0, pitch = 0.0, roll = 0.0  // degrees
    var size = CGSize.zero                  // of the picture

    /// How wide the face is, of the picture's height.
    var share: Double { Double(box.width / max(size.height, 1)) }

    /// Between the eyes: the ruler for everything measured on a face.
    var ruler: CGFloat? {
        guard let eyes else { return nil }
        let gap = hypot(eyes.1.x - eyes.0.x, eyes.1.y - eyes.0.y)
        return gap > 1 ? gap : nil
    }

    /// As they are in the picture, the left one first. (Vision names them as the person would.)
    var eyes: (CGPoint, CGPoint)? {
        guard let a = parts[.leftEye]?.middle, let b = parts[.rightEye]?.middle else { return nil }
        return a.x <= b.x ? (a, b) : (b, a)
    }

    /// Eyes, nose, corners of the mouth: what the network wants in fixed places.
    var five: [CGPoint]? {
        guard let eyes, let nose = parts[.nose]?.middle, let lips = parts[.lips],
              let left = lips.min(by: { $0.x < $1.x }), let right = lips.max(by: { $0.x < $1.x }) else { return nil }
        return [eyes.0, eyes.1, nose, left, right]
    }

    /// How far open the eyes are: height over width, the mean of both. A blink halves it, and only counts when both do.
    var open: Double? {
        let each = [Part.leftEye, .rightEye].compactMap { Self.open(parts[$0] ?? []) }
        return each.count == 2 && abs(each[0] - each[1]) < 0.6 * max(each[0], each[1]) ? (each[0] + each[1]) / 2 : nil
    }

    /// Along the eye's own axis, so that a tilted head changes nothing.
    private static func open(_ points: [CGPoint]) -> Double? {
        guard points.count >= 5 else { return nil }
        var far = (points[0], points[0], CGFloat(0))
        for a in points { for b in points where hypot(b.x - a.x, b.y - a.y) > far.2 { far = (a, b, hypot(b.x - a.x, b.y - a.y)) } }
        guard far.2 > 2 else { return nil }
        let x = (far.1.x - far.0.x) / far.2, y = (far.1.y - far.0.y) / far.2
        let across = points.map { (p: CGPoint) -> CGFloat in (p.y - far.0.y) * x - (p.x - far.0.x) * y }
        return Double((across.max()! - across.min()!) / far.2)
    }

    /// Cut off by the edge of the picture.
    var cut: Bool {
        let slack = box.width * 0.06
        return box.minX < -slack || box.minY < -slack || box.maxX > size.width + slack || box.maxY > size.height + slack
    }
}

extension Array where Element == CGPoint {
    var middle: CGPoint? {
        isEmpty ? nil : CGPoint(x: map(\.x).reduce(0, +) / CGFloat(count), y: map(\.y).reduce(0, +) / CGFloat(count))
    }
}

final class Finder {
    private let sequence = VNSequenceRequestHandler()

    /// The faces of a picture, the largest first.
    func faces(in picture: CGImage) -> [Face] { read { try sequence.perform([$0], on: picture) } }
    func faces(in buffer: CVPixelBuffer) -> [Face] { read { try sequence.perform([$0], on: buffer) } }

    private func read(_ perform: (VNRequest) throws -> Void) -> [Face] {
        let places = VNDetectFaceRectanglesRequest()                // (its angles are fine; those of the landmarks come in steps)
        places.revision = VNDetectFaceRectanglesRequestRevision3
        guard (try? perform(places)) != nil, let found = places.results, !found.isEmpty else { return [] }
        let marks = VNDetectFaceLandmarksRequest()
        marks.revision = VNDetectFaceLandmarksRequestRevision3
        marks.constellation = .constellation76Points
        marks.inputFaceObservations = Array(found.sorted { $0.boundingBox.width > $1.boundingBox.width }.prefix(3))
        guard (try? perform(marks)) != nil else { return [] }
        return (marks.results ?? []).map { Self.face($0) }.sorted { $0.box.width > $1.box.width }
    }

    /// In a picture of size 1 x 1; `scaled` makes pixels of it.
    private static func face(_ seen: VNFaceObservation) -> Face {
        let box = seen.boundingBox
        var face = Face(box: CGRect(x: box.minX, y: 1 - box.maxY, width: box.width, height: box.height))
        let turn = 180 / Double.pi
        face.yaw = (seen.yaw?.doubleValue ?? 0) * turn
        face.pitch = (seen.pitch?.doubleValue ?? 0) * turn
        face.roll = (seen.roll?.doubleValue ?? 0) * turn
        guard let marks = seen.landmarks else { return face }
        let regions: [(Part, VNFaceLandmarkRegion2D?)] = [
            (.leftEye, marks.leftEye), (.rightEye, marks.rightEye), (.leftBrow, marks.leftEyebrow), (.rightBrow, marks.rightEyebrow),
            (.nose, marks.nose), (.crest, marks.noseCrest), (.middle, marks.medianLine), (.lips, marks.outerLips)]
        for (part, region) in regions {
            guard let region else { continue }
            face.parts[part] = region.normalizedPoints.map {
                CGPoint(x: box.minX + $0.x * box.width, y: 1 - (box.minY + $0.y * box.height))
            }
        }
        return face
    }
}

extension Face {
    func scaled(to size: CGSize) -> Face {
        var out = self
        out.size = size
        out.box = CGRect(x: box.minX * size.width, y: box.minY * size.height, width: box.width * size.width, height: box.height * size.height)
        out.parts = parts.mapValues { $0.map { CGPoint(x: $0.x * size.width, y: $0.y * size.height) } }
        return out
    }
}
