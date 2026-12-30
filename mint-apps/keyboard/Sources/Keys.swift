// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The keys: where each one sits, how wide it is, and what kind of key it is. Only places and kinds: no letter is looked at to make a sound.

import AppKit
import Carbon.HIToolbox

enum Kind: Int, CaseIterable {
    case letter, side, back, enter, space
    /// Bigger keys land lower and longer, and rattle on their wires.
    var pitch: Double { [1, 0.94, 0.88, 0.84, 0.68][rawValue] }
    var long: Double { [1, 1.06, 1.14, 1.2, 1.42][rawValue] }
    var wires: Double { [0, 0.2, 0.5, 0.6, 1][rawValue] }
    var loud: Double { [1, 1.02, 1.08, 1.12, 1.2][rawValue] }
}

/// A key on the drawn keyboard, in key widths from the top left.
struct Key: Equatable {
    let code: Int, x: Double, y: Double, wide: Double, high: Double, name: String
    var middle: CGPoint { CGPoint(x: x + wide / 2, y: y + high / 2) }
    var kind: Kind { Keys.kind(code) }
    /// Drawn in the second colour; and in the third.
    var isSide: Bool { y == 0 || ![.letter, .space].contains(kind) || Keys.arrows.contains(code) }
    var isAccent: Bool { code == 53 || kind == .enter }
}

enum Keys {
    static let wide = 15.0, high = 5.75

    static func kind(_ code: Int) -> Kind {
        switch code {
        case 49: return .space
        case 36, 76: return .enter
        case 51, 117: return .back
        case 48, 57, 56, 60, 59, 62, 58, 61, 55, 54, 63: return .side
        default: return .letter
        }
    }
    private static let names: [Int: String] = [53: "esc", 51: "delete", 48: "tab", 57: "caps", 36: "return", 56: "shift", 60: "shift", 63: "fn", 59: "control", 58: "option", 55: "command",
                                               54: "command", 61: "option", 123: "◀", 124: "▶", 125: "▼", 126: "▲", 49: "", 117: "del", 115: "home", 119: "end", 116: "pg up", 121: "pg dn"]
    static let arrows = [123, 124, 125, 126]
    static let functions = [122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111]

    /// A Mac's compact keyboard: the American shape, or the European one (a tall Return, one more key beside the left Shift).
    static func layout(european: Bool) -> [Key] {
        var all: [Key] = []
        func row(_ y: Double, _ keys: [(Int, Double)], high: Double = 1) {
            var x = 0.0
            for (code, wide) in keys { all.append(Key(code: code, x: x, y: y, wide: wide, high: high, name: names[code] ?? "")); x += wide }
        }
        row(0, [(53, 1.5)] + functions.map { ($0, 1) } + [(117, 1.5)], high: 0.75)
        row(0.75, [(european ? 10 : 50, 1)] + [18, 19, 20, 21, 23, 22, 26, 28, 25, 29, 27, 24].map { ($0, 1) } + [(51, 2)])
        row(1.75, [(48, 1.5)] + [12, 13, 14, 15, 17, 16, 32, 34, 31, 35, 33].map { ($0, 1) } + (european ? [(30, 1.25)] : [(30, 1), (42, 1.5)]))
        row(2.75, [(57, 1.75)] + [0, 1, 2, 3, 5, 4, 38, 40, 37, 41, 39].map { ($0, 1) } + (european ? [(42, 1)] : [(36, 2.25)]))
        if european { all.append(Key(code: 36, x: 13.75, y: 1.75, wide: 1.25, high: 2, name: names[36]!)) }
        row(3.75, (european ? [(56, 1.25), (50, 1)] : [(56, 2.25)]) + [6, 7, 8, 9, 11, 45, 46, 43, 47, 44].map { ($0, 1) } + [(60, 2.75)])
        row(4.75, [(63, 1), (59, 1), (58, 1.25), (55, 1.25), (49, 5), (54, 1.25), (61, 1.25)])
        for (code, x, y) in [(123, 12.0, 5.25), (126, 13, 4.75), (125, 13, 5.25), (124, 14, 5.25)] { all.append(Key(code: code, x: x, y: y, wide: 1, high: 0.5, name: names[code]!)) }
        return all
    }
    static var isEuropean: Bool { KBGetLayoutType(Int16(LMGetKbdType())) == UInt32(kKeyboardISO) }

    private static let places: [Int: CGPoint] = {
        var out = Dictionary(layout(european: true).map { ($0.code, $0.middle) }, uniquingKeysWith: { $1 })
        for key in layout(european: false) { out[key.code] = key.middle }
        out[10] = out[50]
        out[62] = CGPoint(x: 11.5, y: 5.25)
        for (n, row) in [[71, 81, 75, 67], [89, 91, 92, 78], [86, 87, 88, 69], [83, 84, 85, 76], [82, 82, 65, 76]].enumerated() {        // the block of numbers, right of all this
            for (m, code) in row.enumerated() { out[code] = CGPoint(x: 15.8 + Double(m), y: 0.75 + Double(n) + 0.5) }
        }
        for (code, x, y) in [(114, 14.6, 1.2), (115, 15.0, 1.2), (116, 15.4, 1.2), (119, 15.0, 2.2), (121, 15.4, 2.2), (105, 14.2, 0.3), (107, 14.6, 0.3), (113, 15.0, 0.3), (106, 15.4, 0.3), (64, 15.8, 0.3), (79, 16.4, 0.3), (80, 17, 0.3), (90, 17.6, 0.3)] {
            out[code] = CGPoint(x: x, y: y)
        }
        return out
    }()
    /// Where a key is, also one that isn't drawn.
    static func place(_ code: Int) -> CGPoint { places[code] ?? CGPoint(x: 7.5, y: 2.5) }
    /// -1 at the far left to 1 at the far right.
    static func side(_ code: Int) -> Double { min(1, max(-1, (place(code).x - 7.5) / 7.5)) }

    /// The brightness, volume and other keys of the top row come as news of their own: which key that is.
    static func top(_ special: Int) -> Int? {
        [3: 122, 2: 120, 160: 99, 177: 118, 176: 96, 178: 97, 18: 98, 20: 98, 16: 100, 17: 101, 19: 101, 7: 109, 1: 103, 0: 111][special]
    }

    /// What is written on the keys now, in the keyboard language that is chosen.
    static func letters() -> [Int: String] {
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue(), let raw = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData) else { return [:] }
        let data = Unmanaged<CFData>.fromOpaque(raw).takeUnretainedValue() as Data
        let languages = TISGetInputSourceProperty(source, kTISPropertyInputSourceLanguages).map { Unmanaged<CFArray>.fromOpaque($0).takeUnretainedValue() as? [String] ?? [] } ?? []
        let locale = Locale(identifier: languages.first ?? "en")                     // (a Turkish i becomes İ)
        var out: [Int: String] = [:]
        data.withUnsafeBytes { bytes in
            guard let layout = bytes.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return }
            for code in 0...50 where ![36, 48, 49].contains(code) {
                var dead: UInt32 = 0, count = 0, room = [UniChar](repeating: 0, count: 4)
                guard UCKeyTranslate(layout, UInt16(code), UInt16(kUCKeyActionDisplay), 0, UInt32(LMGetKbdType()), OptionBits(kUCKeyTranslateNoDeadKeysMask), &dead, 4, &count, &room) == noErr, count > 0 else { continue }
                let text = String(utf16CodeUnits: room, count: count)
                if !text.trimmingCharacters(in: .controlCharacters.union(.whitespaces)).isEmpty { out[code] = text == "ß" ? text : text.uppercased(with: locale) }
            }
        }
        for (n, code) in functions.enumerated() { out[code] = "F\(n + 1)" }
        return out
    }
}
