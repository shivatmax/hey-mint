// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// `python scripts/mint_apps.py test face`: no camera, no lock screen, nobody is asked for a finger, and no picture of a person.

import CoreGraphics
import CryptoKit
import Foundation
import LocalAuthentication

nonisolated(unsafe) var failed = 0, passed = 0
func check(_ right: Bool, _ words: String, line: Int = #line) {
    if right { passed += 1 } else { failed += 1; print("FAILED line \(line): \(words)") }
}

// --- people made of numbers

func someone(_ seed: UInt64, _ noise: Float = 0, _ turn: UInt64 = 0) -> Print {
    func numbers(_ seed: UInt64) -> Print {
        var state = seed &* 0x9E3779B97F4A7C15 | 1
        return (0..<512).map { _ in
            state ^= state << 13; state ^= state >> 7; state ^= state << 17
            return Float(state % 20001) / 10000 - 1
        }
    }
    func unit(_ p: Print) -> Print { let l = p.map { $0 * $0 }.reduce(0, +).squareRoot(); return p.map { $0 / l } }
    let own = unit(numbers(seed))
    guard noise > 0 else { return own }
    return unit(zip(own, unit(numbers(turn &+ 7777))).map { $0 + $1 * noise })
}

/// A face in a picture 1280 x 720. The eyes are 0.3 as high as they are wide when open.
func face(yaw: Double = 0, pitch: Double = 0, open: Double = 0.3, wide: CGFloat = 220, x: CGFloat = 640) -> Face {
    func eye(_ middle: CGFloat) -> [CGPoint] {
        let w = wide * 0.1, h = w * open, y: CGFloat = 330
        return [CGPoint(x: middle - w, y: y), CGPoint(x: middle - w / 2, y: y - h), CGPoint(x: middle + w / 2, y: y - h), CGPoint(x: middle + w, y: y),
                CGPoint(x: middle + w / 2, y: y + h), CGPoint(x: middle - w / 2, y: y + h)]
    }
    return Face(box: CGRect(x: x - wide / 2, y: 260, width: wide, height: wide), parts: [.leftEye: eye(x - wide * 0.21), .rightEye: eye(x + wide * 0.21)], yaw: yaw, pitch: pitch, size: CGSize(width: 1280, height: 720))
}

judgeTests()
courseTests()
rulesTests()
cameraTests()
typistTests()
safeTests()
halfTests()
keptTests()
forgetTests()
keeperTests()
aboveTests()
marksTests()
modelTests()
print(failed == 0 ? "Mint Face ID: \(passed) checks passed" : "\(failed) of \(passed + failed) checks failed")
exit(failed == 0 ? 0 : 1)
