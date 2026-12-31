// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A small network, worked out here with Accelerate: its file (Models/plain.py makes it) is read once into our own memory and has to have the
// sum that is written in this program. That is all it needs: it is ready in a few milliseconds on every Mac, the first time too.

import Accelerate
import CoreVideo
import CryptoKit
import Foundation

final class Net: @unchecked Sendable {                      // (nothing changes after init)
    private struct Plan: Decodable {
        struct Step: Decodable {
            let `do`: String, from: [Int], shape: [Int]     // from: the steps before it, counted from 1; 0 is the picture. shape: channels, height, width
            var kernel: Int?, stride: Int?, pad: [Int]?, bits: Int?, at: Int?, low: Float?, high: Float?
        }
        let side: Int, order: String, scale: Float, shift: Float, steps: [Step]
    }
    private struct Shape {
        let channels: Int, height: Int, width: Int
        init(_ s: [Int]) { (channels, height, width) = (s[0], s[1], s[2]) }
        var plane: Int { height * width }
        var all: Int { channels * plane }
    }
    /// top, bottom, left, right
    private struct Sweep { let size: Int, stride: Int, pad: [Int]; var isPoint: Bool { size == 1 && stride == 1 && pad == [0, 0, 0, 0] } }
    private enum Work {
        case conv(Sweep, kernel: [Float], add: [Float])     // every channel that goes in counts for every one that comes out
        case deep(Sweep, kernel: [Float], add: [Float])     // each channel for itself
        case prelu([Float]), clip(Float, Float), sigmoid, add, mul, scale, join, mean, softmax, unit
    }
    private struct Step { let work: Work, from: [Int], shape: Shape }
    enum Wrong: Error { case file }

    let side: Int
    private let blueFirst: Bool, scale: Float, shift: Float
    private let steps: [Step], shapes: [Shape]              // shapes and places: of the picture, then of what each step gives
    private let places: [Int], room: Int                    // where in the memory of one run they are, and how much that is

    /// `sum`: the SHA-256 of the file, in hex.
    init(_ file: URL, sum: String) throws {
        let data = try Data(contentsOf: file)               // (a copy: a file that is only mapped could still change)
        guard SHA256.hash(data: data).map({ String(format: "%02x", $0) }).joined() == sum, let end = data.firstIndex(of: 0x0A) else { throw Wrong.file }
        let plan = try JSONDecoder().decode(Plan.self, from: data[..<end]), start = end + 1
        (side, blueFirst, scale, shift) = (plan.side, plan.order == "BGR", plan.scale, plan.shift)

        func numbers(_ at: Int, _ count: Int) -> [Float] {
            precondition(at >= 0 && count >= 0 && start + at + count * 4 <= data.count)
            var out = [Float](repeating: 0, count: count)
            out.withUnsafeMutableBytes { _ = data.copyBytes(to: $0, from: (start + at)..<(start + at + count * 4)) }
            return out
        }
        /// (count / channels) numbers for each channel that comes out, then what is added to each.
        func weights(_ step: Plan.Step, _ count: Int) -> (kernel: [Float], add: [Float]) {
            let channels = step.shape[0], at = step.at!
            if step.bits == 32 { return (numbers(at, count), numbers(at + count * 4, channels)) }
            let after = at + (count + 3) / 4 * 4, each = count / channels
            precondition(at >= 0 && start + after <= data.count)
            let factors = numbers(after, channels)
            var kernel = [Float](repeating: 0, count: count)
            data.withUnsafeBytes { bytes in
                let small = bytes.baseAddress!.advanced(by: start + at).assumingMemoryBound(to: Int8.self)
                kernel.withUnsafeMutableBufferPointer { big in
                    vDSP_vflt8(small, 1, big.baseAddress!, 1, vDSP_Length(count))
                    for c in 0..<channels { var f = factors[c]; vDSP_vsmul(big.baseAddress! + c * each, 1, &f, big.baseAddress! + c * each, 1, vDSP_Length(each)) }
                }
            }
            return (kernel, numbers(after + channels * 4, channels))
        }
        var shapes = [Shape([3, plan.side, plan.side])], steps: [Step] = []
        for step in plan.steps {
            let shape = Shape(step.shape), before = shapes[step.from[0]], work: Work
            switch step.do {
            case "conv", "deep":
                let sweep = Sweep(size: step.kernel!, stride: step.stride!, pad: step.pad!), square = sweep.size * sweep.size
                precondition((sweep.stride == 1 || sweep.stride == 2) && shape.height == (before.height + sweep.pad[0] + sweep.pad[1] - sweep.size) / sweep.stride + 1
                             && shape.width == (before.width + sweep.pad[2] + sweep.pad[3] - sweep.size) / sweep.stride + 1)
                let deep = step.do == "deep", (kernel, add) = weights(step, shape.channels * square * (deep ? 1 : before.channels))
                work = deep ? .deep(sweep, kernel: kernel, add: add) : .conv(sweep, kernel: kernel, add: add)
            case "prelu": work = .prelu(numbers(step.at!, shape.channels))
            case "clip": work = .clip(step.low!, step.high!)
            case "sigmoid": work = .sigmoid
            case "add": work = .add
            case "mul": work = .mul
            case "scale": work = .scale
            case "join": work = .join
            case "mean": work = .mean
            case "softmax": work = .softmax
            case "unit": work = .unit
            default: throw Wrong.file
            }
            steps.append(Step(work: work, from: step.from, shape: shape))
            shapes.append(shape)
        }
        (self.steps, self.shapes) = (steps, shapes)
        (places, room) = Self.arrange(shapes, steps)
    }

    /// Each result gets a place that is free from the step that makes it to the last one that needs it: most of them share a little memory.
    private static func arrange(_ shapes: [Shape], _ steps: [Step]) -> ([Int], Int) {
        var last = Array(shapes.indices), places: [Int] = [], room = 0
        for (n, step) in steps.enumerated() { for one in step.from { last[one] = n + 1 } }
        last[last.count - 1] = shapes.count
        for n in shapes.indices {
            let taken = (0..<n).filter { last[$0] >= n }.map { (places[$0], places[$0] + size(shapes[$0])) }.sorted { $0.0 < $1.0 }
            var at = 0
            for (from, to) in taken where from < at + size(shapes[n]) { at = max(at, to) }
            places.append(at)
            room = max(room, at + size(shapes[n]))
        }
        return (places, room)
    }
    private static func size(_ shape: Shape) -> Int { (shape.all + 31) / 32 * 32 }

    /// What it says about a picture (32BGRA, side x side). From any thread, also from several at once.
    func says(_ picture: CVPixelBuffer) -> [Float]? {
        guard CVPixelBufferGetPixelFormatType(picture) == kCVPixelFormatType_32BGRA, CVPixelBufferGetWidth(picture) == side, CVPixelBufferGetHeight(picture) == side,
              CVPixelBufferLockBaseAddress(picture, .readOnly) == kCVReturnSuccess else { return nil }
        defer { CVPixelBufferUnlockBaseAddress(picture, .readOnly) }
        guard let base = CVPixelBufferGetBaseAddress(picture)?.assumingMemoryBound(to: UInt8.self) else { return nil }
        let memory = UnsafeMutablePointer<Float>.allocate(capacity: room)
        defer { memory.deallocate() }
        let row = CVPixelBufferGetBytesPerRow(picture)
        var (by, plus) = (scale, shift)
        for c in 0..<3 {
            let from = base + (blueFirst ? c : 2 - c), to = memory + places[0] + c * side * side
            for y in 0..<side { vDSP_vfltu8(from + y * row, 4, to + y * side, 1, vDSP_Length(side)) }
            vDSP_vsmsa(to, 1, &by, &plus, to, 1, vDSP_Length(side * side))
        }
        for (n, step) in steps.enumerated() {
            run(step, step.from.map { (UnsafePointer(memory + places[$0]), shapes[$0]) }, memory + places[n + 1])
        }
        let answer = Array(UnsafeBufferPointer(start: memory + places[steps.count], count: shapes[steps.count].all))
        return answer.allSatisfy(\.isFinite) ? answer : nil
    }

    private func run(_ step: Step, _ given: [(UnsafePointer<Float>, Shape)], _ out: UnsafeMutablePointer<Float>) {
        let shape = step.shape, (x, before) = given[0], plane = vDSP_Length(shape.plane), all = vDSP_Length(shape.all)
        switch step.work {
        case let .conv(sweep, kernel, add):
            if sweep.isPoint { Self.multiply(kernel, x, before.channels, shape, out) } else {
                let rows = before.channels * sweep.size * sweep.size
                let spread = UnsafeMutablePointer<Float>.allocate(capacity: rows * shape.plane)
                defer { spread.deallocate() }
                Self.spread(x, before, sweep, shape, spread)
                Self.multiply(kernel, spread, rows, shape, out)
            }
            for c in 0..<shape.channels { var b = add[c]; vDSP_vsadd(out + c * shape.plane, 1, &b, out + c * shape.plane, 1, plane) }
        case let .deep(sweep, kernel, add):
            Self.deep(x, before, sweep, kernel, add, shape, out)
        case let .prelu(slopes):            // slope * x + (1 - slope) * max(x, 0)
            var zero: Float = 0
            for c in 0..<shape.channels {
                var slope = slopes[c], rest = 1 - slopes[c]
                let from = x + c * shape.plane, to = out + c * shape.plane
                vDSP_vthr(from, 1, &zero, to, 1, plane)
                vDSP_vsmsma(from, 1, &slope, to, 1, &rest, to, 1, plane)
            }
        case .clip(var low, var high): vDSP_vclip(x, 1, &low, &high, out, 1, all)
        case .sigmoid: for n in 0..<shape.all { out[n] = 1 / (1 + exp(-x[n])) }
        case .add: vDSP_vadd(x, 1, given[1].0, 1, out, 1, all)
        case .mul: vDSP_vmul(x, 1, given[1].0, 1, out, 1, all)
        case .scale: for c in 0..<shape.channels { vDSP_vsmul(x + c * shape.plane, 1, given[1].0 + c, out + c * shape.plane, 1, plane) }
        case .join:
            var at = 0
            for (one, its) in given { memcpy(out + at, one, its.all * 4); at += its.all }
        case .mean: for c in 0..<shape.channels { vDSP_meanv(x + c * before.plane, 1, out + c, vDSP_Length(before.plane)) }
        case .softmax:
            let most = (0..<shape.all).map { x[$0] }.max() ?? 0, each = (0..<shape.all).map { exp(x[$0] - most) }, sum = each.reduce(0, +)
            for n in 0..<shape.all { out[n] = each[n] / sum }
        case .unit:
            var length: Float = 0
            vDSP_svesq(x, 1, &length, all)
            length = max(length.squareRoot(), 1e-7)
            vDSP_vsdiv(x, 1, &length, out, 1, all)
        }
    }

    /// kernel (channels out x rows) times x (rows x plane)
    private static func multiply(_ kernel: [Float], _ x: UnsafePointer<Float>, _ rows: Int, _ shape: Shape, _ out: UnsafeMutablePointer<Float>) {
        vDSP_mmul(kernel, 1, x, 1, out, 1, vDSP_Length(shape.channels), vDSP_Length(shape.plane), vDSP_Length(rows))
    }

    /// What each place of the kernel sees, as one row for each channel and place.
    private static func spread(_ x: UnsafePointer<Float>, _ before: Shape, _ sweep: Sweep, _ shape: Shape, _ out: UnsafeMutablePointer<Float>) {
        memset(out, 0, before.channels * sweep.size * sweep.size * shape.plane * 4)
        var to = out
        for c in 0..<before.channels { for v in 0..<sweep.size { for u in 0..<sweep.size {
            let right = u - sweep.pad[2], first = right < 0 ? (-right + sweep.stride - 1) / sweep.stride : 0          // the first and last one that are inside
            let last = min((before.width - 1 - right) / sweep.stride, shape.width - 1)
            for y in 0..<shape.height {
                let from = y * sweep.stride + v - sweep.pad[0]
                guard from >= 0, from < before.height, right < before.width, last >= first else { continue }
                var one: Float = 1
                vDSP_vsmul(x + c * before.plane + from * before.width + first * sweep.stride + right, sweep.stride, &one, to + y * shape.width + first, 1, vDSP_Length(last - first + 1))
            }
            to += shape.plane
        } } }
    }

    private static func deep(_ x: UnsafePointer<Float>, _ before: Shape, _ sweep: Sweep, _ kernel: [Float], _ add: [Float], _ shape: Shape, _ out: UnsafeMutablePointer<Float>) {
        let size = sweep.size, square = size * size
        kernel.withUnsafeBufferPointer { kernel in
            if shape.plane == 1, before.height == size, before.width == size, sweep.pad == [0, 0, 0, 0] {           // the kernel is as big as the picture
                for c in 0..<shape.channels { vDSP_dotpr(x + c * square, 1, kernel.baseAddress! + c * square, 1, out + c, vDSP_Length(square)); out[c] += add[c] }
                return
            }
            // the channel with zeros around it; eight places at a time, so a little is read and written past each end: `more` is room for that
            let high = before.height + sweep.pad[0] + sweep.pad[1], wide = before.width + sweep.pad[2] + sweep.pad[3], more = 32
            let framed = UnsafeMutablePointer<Float>.allocate(capacity: high * wide + more), line = UnsafeMutablePointer<Float>.allocate(capacity: shape.width + more)
            defer { framed.deallocate(); line.deallocate() }
            memset(framed, 0, (high * wide + more) * 4)
            let (top, left) = (sweep.pad[0], sweep.pad[2])
            withUnsafeTemporaryAllocation(of: SIMD8<Float>.self, capacity: square) { its in
                for c in 0..<shape.channels {
                    for y in 0..<before.height { memcpy(framed + (y + top) * wide + left, x + c * before.plane + y * before.width, before.width * 4) }
                    for n in 0..<square { its[n] = SIMD8(repeating: kernel[c * square + n]) }
                    for y in 0..<shape.height {
                        let from = UnsafeRawPointer(framed + y * sweep.stride * wide)
                        if sweep.stride == 1 {
                            slide(from, wide * 4, size, its.baseAddress!, add[c], line, shape.width, 32) { $0.loadUnaligned(as: SIMD8<Float>.self) }
                        } else {
                            slide(from, wide * 4, size, its.baseAddress!, add[c], line, shape.width, 64) { $0.loadUnaligned(as: SIMD16<Float>.self).evenHalf }
                        }
                        memcpy(out + c * shape.plane + y * shape.width, line, shape.width * 4)
                    }
                }
            }
        }
    }

    /// One line of what comes out, eight places at a time. `down`: bytes from one row to the next, `on`: from eight places to the next eight.
    @inline(__always)
    private static func slide(_ from: UnsafeRawPointer, _ down: Int, _ size: Int, _ its: UnsafePointer<SIMD8<Float>>, _ add: Float, _ out: UnsafeMutablePointer<Float>, _ width: Int, _ on: Int,
                              _ eight: (UnsafeRawPointer) -> SIMD8<Float>) {
        let plus = SIMD8(repeating: add)
        if size == 3 {                  // nearly all of them: each row by itself, so that the processor can do the three side by side
            let (k0, k1, k2, k3, k4, k5, k6, k7, k8) = (its[0], its[1], its[2], its[3], its[4], its[5], its[6], its[7], its[8])
            for n in 0..<(width + 7) / 8 {
                let one = from + n * on, two = one + down, three = two + down
                var (a, b, c) = (eight(one) * k0, eight(two) * k3, eight(three) * k6)
                a.addProduct(k1, eight(one + 4)); b.addProduct(k4, eight(two + 4)); c.addProduct(k7, eight(three + 4))
                a.addProduct(k2, eight(one + 8)); b.addProduct(k5, eight(two + 8)); c.addProduct(k8, eight(three + 8))
                UnsafeMutableRawPointer(out + n * 8).storeBytes(of: a + b + (c + plus), as: SIMD8<Float>.self)
            }
        } else {
            for n in 0..<(width + 7) / 8 {
                var sum = plus
                for v in 0..<size { for u in 0..<size { sum.addProduct(its[v * size + u], eight(from + n * on + v * down + u * 4)) } }
                UnsafeMutableRawPointer(out + n * 8).storeBytes(of: sum, as: SIMD8<Float>.self)
            }
        }
    }
}
