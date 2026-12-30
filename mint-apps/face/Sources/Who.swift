// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Whose face, and is it a real one: three small networks (Models/README.md says where they are from).
//
// The way a face is put in place for the network (five points moved onto fixed ones) follows Glance
// (https://github.com/jonnyoo/glance), Copyright (c) 2026 Jonathan Zhou, MIT.

import Accelerate
import AppKit
import CoreML
import CoreVideo
import os

/// A face as 512 numbers of length 1. Two of the same person point the same way; it is not a picture, and none is kept.
typealias Print = [Float]

func alike(_ a: Print, _ b: Print) -> Float {
    guard a.count == b.count else { return -1 }
    return a.isEmpty ? 0 : vDSP.dot(a, b)
}

func mean(_ prints: [Print]) -> Print {
    guard var sum = prints.first, !sum.isEmpty else { return [] }
    for one in prints.dropFirst() where one.count == sum.count { sum = vDSP.add(sum, one) }
    let length = vDSP.sumOfSquares(sum).squareRoot()
    return length > 1e-6 ? vDSP.divide(sum, length) : sum
}

/// Which files are there, and when each was last put there or changed: that can't be set by anyone but the system. Files that were swapped and
/// put back while nobody looked are not the same any more.
struct Marks: Equatable {
    private var each: [String: [Int64]] = [:]
    init(_ app: URL) {
        let inside = FileManager.default.enumerator(atPath: app.path)?.compactMap { ($0 as? String).map { "\(app.path)/\($0)" } } ?? []
        for path in [app.path] + inside {
            var about = stat()
            guard lstat(path, &about) == 0 else { each[path] = []; continue }
            each[path] = [Int64(about.st_dev), Int64(bitPattern: about.st_ino), Int64(about.st_ctimespec.tv_sec), Int64(about.st_ctimespec.tv_nsec)]
        }
    }
}

/// The app could also be moved away as a whole, with any folder it is in, or another disk be put over it. Mint writes in those folders all the
/// time, so how they look says nothing; but macOS tells when one is moved.
final class Above: @unchecked Sendable {
    private let events = kqueue(), folders: [Int32], lock = NSLock()
    private var moved = false

    /// `app` without links in its path (`whole`).
    init(_ app: URL) {
        var paths = [app.path]
        while let last = paths.last, last != "/", last.hasPrefix("/") { paths.append((last as NSString).deletingLastPathComponent) }
        folders = paths.map { Darwin.open($0, O_EVTONLY | O_CLOEXEC | O_NOFOLLOW_ANY) }
        var wanted = folders.map { kevent(ident: UInt(max($0, 0)), filter: Int16(EVFILT_VNODE), flags: UInt16(EV_ADD | EV_CLEAR), fflags: UInt32(NOTE_RENAME | NOTE_DELETE | NOTE_REVOKE), data: 0, udata: nil) }
        wanted.append(kevent(ident: 1, filter: Int16(EVFILT_FS), flags: UInt16(EV_ADD | EV_CLEAR), fflags: 0, data: 0, udata: nil))
        // (what we watch must be what has that name now)
        moved = folders.contains { $0 < 0 } || kevent(events, &wanted, Int32(wanted.count), nil, 0, nil) != 0 || !zip(paths, folders).allSatisfy { path, folder in
            var (named, held) = (stat(), stat())
            return lstat(path, &named) == 0 && fstat(folder, &held) == 0 && named.st_ino == held.st_ino && named.st_dev == held.st_dev
        }
    }

    deinit { for folder in folders where folder >= 0 { close(folder) }; close(events) }

    var isSame: Bool {
        lock.lock()
        defer { lock.unlock() }
        var event = kevent(), now = timespec()
        while !moved, kevent(events, nil, 0, &event, 1, &now) != 0 { moved = Int32(event.filter) != EVFILT_FS || event.fflags & UInt32(VQ_MOUNT | VQ_UNMOUNT) != 0 }
        return !moved
    }

    /// The same place without links on the way there.
    static func whole(_ url: URL) -> URL {
        guard let path = realpath(url.path, nil) else { return url }
        defer { free(path) }
        return URL(fileURLWithPath: String(cString: path))
    }
}

final class Who {
    static let side = 112
    /// Where the network was taught to expect the eyes, the nose and the corners of the mouth.
    static let places = [CGPoint(x: 38.2946, y: 51.6963), CGPoint(x: 73.5318, y: 51.5014), CGPoint(x: 56.0252, y: 71.7366),
                         CGPoint(x: 41.5493, y: 92.3655), CGPoint(x: 70.7299, y: 92.2041)]
    /// near and far: the real-face networks. One sees 2.7 times the face, the other 4 times.
    private struct Nets: @unchecked Sendable {
        let who: MLModel, near: MLModel, far: MLModel
        init(_ folder: URL, _ units: MLComputeUnits) throws {
            let how = MLModelConfiguration()
            how.computeUnits = units
            func load(_ name: String) throws -> MLModel { try MLModel(contentsOf: folder.appendingPathComponent("\(name).mlmodelc"), configuration: how) }
            (who, near, far) = (try load("who"), try load("real27"), try load("real40"))
        }
    }
    private let now: OSAllocatedUnfairLock<Nets>
    private var nets: Nets { now.withLock { $0 } }

    /// The processor is ready at once. The Neural Engine is four times as fast, but macOS has to prepare a network for it the first time, and
    /// again whenever it forgot it: that can take many seconds. So it takes over when it can.
    /// `right` is asked after each time they were read, and they must be the files that were there before.
    init(_ folder: URL, app: URL? = nil, right: @escaping () -> Bool = { true }) throws {
        let above = app.map(Above.init), marks = Marks(app ?? folder), look = { above?.isSame != false && Marks(app ?? folder) == marks }
        isSame = look
        let now = OSAllocatedUnfairLock(initialState: try Nets(folder, .cpuOnly))
        self.now = now
        guard right(), look() else { throw CocoaError(.fileReadCorruptFile) }
        DispatchQueue.global(qos: .userInitiated).async {
            if let quick = try? Nets(folder, .cpuAndNeuralEngine), right(), look() { now.withLock { $0 = quick } }
        }
    }

    /// Still those that were checked? (macOS reads parts of a network only when it needs them.)
    let isSame: () -> Bool

    func print(of face: Face, in picture: CGImage) -> Print? {
        guard let five = face.five, let move = Self.move(five, onto: Self.places) else { return nil }
        // the face and its mirror image: together they say more than either
        let both = [false, true].compactMap { mirrored -> Print? in
            guard let patch = Self.patch(Self.side, { context in
                if mirrored { context.concatenate(CGAffineTransform(a: -1, b: 0, c: 0, d: 1, tx: CGFloat(Self.side), ty: 0)) }
                context.concatenate(move)
                Self.draw(picture, in: context)
            }) else { return nil }
            return Self.ask(nets.who, patch, "face")
        }
        return both.count == 2 ? mean(both) : nil
    }

    /// 0 (a picture or a screen) to 1 (a person): the mean of both networks.
    func real(_ face: Face, in picture: CGImage) -> Float? {
        let two = two(face, in: picture)
        return two.count == 2 ? (two[0] + two[1]) / 2 : nil
    }

    func two(_ face: Face, in picture: CGImage) -> [Float] {
        [(nets.near, 2.7), (nets.far, 4.0)].compactMap { network, scale -> Float? in
            let cut = Self.around(face.box, scale, CGSize(width: picture.width, height: picture.height))
            guard cut.width >= 16, let patch = Self.patch(80, { context in
                context.scaleBy(x: 80 / cut.width, y: 80 / cut.height)
                context.translateBy(x: -cut.minX, y: -cut.minY)
                Self.draw(picture, in: context)
            }) else { return nil }
            let says = Self.ask(network, patch, "real")
            return says?.count == 3 ? says?[1] : nil
        }
    }

    // --- pictures

    /// The box around a face, `scale` times as big, moved so that it stays inside the picture: as these networks were taught.
    static func around(_ box: CGRect, _ scale: CGFloat, _ size: CGSize) -> CGRect {
        let grow = min((size.height - 1) / box.height, (size.width - 1) / box.width, scale)
        let w = box.width * grow, h = box.height * grow
        let x = min(max(box.midX - w / 2, 0), size.width - 1 - w), y = min(max(box.midY - h / 2, 0), size.height - 1 - h)
        return CGRect(x: x.rounded(.down), y: y.rounded(.down), width: w.rounded(.down) + 1, height: h.rounded(.down) + 1)
    }

    /// The turn, size and shift that bring `from` closest to `to` (least squares).
    static func move(_ from: [CGPoint], onto to: [CGPoint]) -> CGAffineTransform? {
        guard from.count == to.count, let a = from.middle, let b = to.middle else { return nil }
        var along: CGFloat = 0, across: CGFloat = 0, all: CGFloat = 0
        for (p, q) in zip(from, to) {
            let x = p.x - a.x, y = p.y - a.y, u = q.x - b.x, v = q.y - b.y
            along += x * u + y * v
            across += x * v - y * u
            all += x * x + y * y
        }
        guard all > 1e-6 else { return nil }
        let c = along / all, s = across / all
        guard c * c + s * s > 1e-9 else { return nil }
        return CGAffineTransform(a: c, b: s, c: -s, d: c, tx: b.x - c * a.x + s * a.y, ty: b.y - s * a.x - c * a.y)
    }

    /// In a context whose y goes down, as in `patch`.
    private static func draw(_ picture: CGImage, in context: CGContext) {
        let h = CGFloat(picture.height)
        context.translateBy(x: 0, y: h)
        context.scaleBy(x: 1, y: -1)
        context.draw(picture, in: CGRect(x: 0, y: 0, width: CGFloat(picture.width), height: h))
    }

    /// A small square picture for a network; `paint` draws with y going down.
    static func patch(_ side: Int, _ paint: (CGContext) -> Void) -> CVPixelBuffer? {
        var made: CVPixelBuffer?
        CVPixelBufferCreate(nil, side, side, kCVPixelFormatType_32BGRA, [kCVPixelBufferIOSurfacePropertiesKey: [:]] as CFDictionary, &made)
        guard let buffer = made else { return nil }
        CVPixelBufferLockBaseAddress(buffer, [])
        defer { CVPixelBufferUnlockBaseAddress(buffer, []) }
        guard let base = CVPixelBufferGetBaseAddress(buffer) else { return nil }
        memset(base, 0, CVPixelBufferGetBytesPerRow(buffer) * side)
        guard let context = CGContext(data: base, width: side, height: side, bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(buffer),
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue) else { return nil }
        context.interpolationQuality = .high
        context.translateBy(x: 0, y: CGFloat(side))
        context.scaleBy(x: 1, y: -1)
        paint(context)
        return buffer
    }

    private static func ask(_ network: MLModel, _ patch: CVPixelBuffer, _ answer: String) -> [Float]? {
        guard let input = try? MLDictionaryFeatureProvider(dictionary: ["image": MLFeatureValue(pixelBuffer: patch)]),
              let out = try? network.prediction(from: input).featureValue(for: answer)?.multiArrayValue else { return nil }
        let numbers = (0..<out.count).map { out[$0].floatValue }
        return numbers.allSatisfy(\.isFinite) ? numbers : nil
    }
}
