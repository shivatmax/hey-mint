// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Learning a face: a few pictures from the front, then one from each side while the head goes round. No camera and no window in
// here, so that Tests/ can walk through it.

import Foundation

struct Course {
    enum Say: Equatable { case comeIntoView, closer, onlyYou, straight, round, someoneElse, notReal, done }

    static let fronts = 4, sides = 8, sidesEnough = 6
    static let patience = 14.0                  // s going round, after which `sidesEnough` will do
    static let same: Float = 0.45               // to the front pictures: the one who turns is the one who began

    private(set) var front: [Print] = []
    private(set) var side: [Int: Print] = [:]
    private var real: [Float] = []
    private var last = -1.0, roundSince: Double?
    private var strange = 0

    var prints: [Print] { front + side.keys.sorted().compactMap { side[$0] } }
    var progress: Double { (Double(front.count) / Double(Self.fronts)) * 0.2 + Double(side.count) / Double(Self.sides) * 0.8 }

    /// 0 is to the right as one sees oneself in the mirror, then clockwise; nil: not turned enough, or too far.
    static func direction(_ face: Face) -> Int? {
        let x = -face.yaw / 13, y = face.pitch / 9                  // (yaw goes up towards the right of the picture; a mirror swaps it)
        guard hypot(x, y) >= 1, abs(face.yaw) <= 38, abs(face.pitch) <= 32 else { return nil }
        let turn = atan2(y, x) / (2 * .pi) * Double(sides)
        return (Int(turn.rounded()) + sides) % sides
    }

    mutating func see(_ glimpse: Glimpse, faces: Int) -> Say {
        guard let face = glimpse.face, faces > 0 else { return .comeIntoView }
        if faces > 1 { return .onlyYou }
        guard face.share >= 0.2 else { return .closer }
        guard !face.cut, let print = glimpse.print, let near = glimpse.near, let far = glimpse.far else { return .comeIntoView }
        if front.count < Self.fronts {
            guard abs(face.yaw) < 9, abs(face.pitch) < 11 else { return .straight }
            guard glimpse.at - last >= 0.2 else { return .straight }
            if !front.isEmpty, alike(mean(front), print) < 0.55 { front = [] }      // it was a blur, or someone else sat down
            front.append(print)
            real.append((near + far) / 2)
            last = glimpse.at
            if front.count < Self.fronts { return .straight }
            if real.suffix(Self.fronts).reduce(0, +) / Float(Self.fronts) < 0.35 {      // a picture of someone, or light that makes it look like one
                (front, real) = ([], [])
                return .notReal
            }
            roundSince = glimpse.at
            return .round
        }
        guard alike(mean(front), print) >= Self.same else {
            strange += 1
            return strange > 20 ? .someoneElse : .round
        }
        strange = 0
        if let way = Self.direction(face), side[way] == nil { side[way] = print }
        if side.count == Self.sides || (side.count >= Self.sidesEnough && glimpse.at - (roundSince ?? glimpse.at) > Self.patience) { return .done }
        return .round
    }
}
