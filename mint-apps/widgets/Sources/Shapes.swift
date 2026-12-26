// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Soft shapes, in the manner of Google's Material 3: each is a radius for every direction, so any one can turn into any other.

import AppKit

enum Shape: String, CaseIterable {
    case circle, cookie4, cookie6, cookie9, cookie12, clover, flower, sun, gem, square

    var name: String {
        switch self {
        case .circle: return "Circle"
        case .cookie4: return "Cushion"
        case .cookie6: return "Cookie, 6 bumps"
        case .cookie9: return "Cookie, 9 bumps"
        case .cookie12: return "Cookie, 12 bumps"
        case .clover: return "Clover"
        case .flower: return "Flower"
        case .sun: return "Sun"
        case .gem: return "Gem"
        case .square: return "Soft square"
        }
    }

    static let steps = 180

    /// Radii all the way round, from straight up; the largest is 1.
    var radii: [Double] {
        let raw = (0..<Shape.steps).map { step -> Double in
            let turn = Double(step) / Double(Shape.steps) * 2 * .pi
            func bumps(_ count: Double, _ depth: Double) -> Double { 1 - depth * (1 - cos(count * turn)) / 2 }
            /// A polygon with soft corners (superformula).
            func corners(_ count: Double, _ round: Double, _ start: Double = 0) -> Double {
                let part = count * (turn + start) / 4
                return pow(pow(abs(cos(part)), round) + pow(abs(sin(part)), round), -1 / round)
            }
            switch self {
            case .circle: return 1
            case .cookie4: return bumps(4, 0.16)
            case .cookie6: return bumps(6, 0.13)
            case .cookie9: return bumps(9, 0.10)
            case .cookie12: return bumps(12, 0.085)
            case .clover: return 0.72 + 0.28 * pow(abs(cos(2 * turn)), 0.75)
            case .flower: return 0.80 + 0.20 * pow(abs(cos(4 * turn)), 0.8)
            case .sun: return bumps(8, 0.2)
            case .gem: return corners(6, 7)
            case .square: return corners(4, 4.6, .pi / 4)
            }
        }
        let most = raw.max() ?? 1
        return raw.map { $0 / most }
    }

    static func between(_ from: [Double], _ to: [Double], _ part: Double) -> [Double] {
        zip(from, to).map { $0 + ($1 - $0) * part }
    }

    static func path(_ radii: [Double], in rect: CGRect, turned: Double = 0) -> NSBezierPath {
        let path = NSBezierPath(), count = radii.count
        for (step, radius) in radii.enumerated() {
            let turn = Double(step) / Double(count) * 2 * .pi + turned
            let point = NSPoint(x: rect.midX + sin(turn) * radius * rect.width / 2, y: rect.midY - cos(turn) * radius * rect.height / 2)
            step == 0 ? path.move(to: point) : path.line(to: point)
        }
        path.close()
        path.lineJoinStyle = .round
        return path
    }

    func path(in rect: CGRect, turned: Double = 0) -> NSBezierPath { Shape.path(radii, in: rect, turned: turned) }
}

/// A line that waves over the part that is done and runs straight over the rest.
enum Wave {
    static func bar(from: NSPoint, length: CGFloat, height: CGFloat, wave: CGFloat = 22, phase: Double = 0) -> NSBezierPath {
        let path = NSBezierPath()
        path.lineCapStyle = .round
        path.lineJoinStyle = .round
        path.move(to: NSPoint(x: from.x, y: from.y + height * sin(phase)))
        for x in stride(from: CGFloat(1.5), through: max(1.5, length), by: 1.5) {
            let calm = min(1, x / 8, max(0, (length - x) / 8))         // (its ends lie on the line)
            path.line(to: NSPoint(x: from.x + x, y: from.y + height * calm * sin(Double(x / wave) * 2 * .pi + phase)))
        }
        return path
    }

    /// `part` of a ring, from the top, clockwise in a flipped view.
    static func ring(center: NSPoint, radius: CGFloat, part: Double, height: CGFloat, waves: Int = 12, phase: Double = 0) -> NSBezierPath {
        let path = NSBezierPath()
        path.lineCapStyle = .round
        path.lineJoinStyle = .round
        let end = max(0.002, min(1, part)) * 2 * .pi, steps = max(2, Int(end / (2 * .pi) * 240))
        for step in 0...steps {
            let turn = end * Double(step) / Double(steps)
            let far = Double(radius) + Double(height) * sin(Double(waves) * turn + phase)
            let point = NSPoint(x: Double(center.x) + sin(turn) * far, y: Double(center.y) - cos(turn) * far)
            step == 0 ? path.move(to: point) : path.line(to: point)
        }
        return path
    }
}
