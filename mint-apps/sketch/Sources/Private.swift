// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Reads the picture, on this Mac: what in it is private, and its words.

import Foundation
import CoreGraphics
import Vision

enum Private {
    /// Parts of a line that are nobody else's business.
    static func parts(_ line: String) -> [Range<String.Index>] {
        var found: [Range<String.Index>] = []
        for (rule, check) in rules {
            for match in rule.matches(in: line, range: NSRange(line.startIndex..., in: line)) {
                let which = match.numberOfRanges > 1 && match.range(at: 1).location != NSNotFound ? match.range(at: 1) : match.range
                guard let range = Range(which, in: line), check(String(line[range])) else { continue }
                // (two rules may each see a part of it: a password with an @ in it. All of it goes)
                let same = found.filter { $0.overlaps(range) }, all = same.reduce(range) { min($0.lowerBound, $1.lowerBound)..<max($0.upperBound, $1.upperBound) }
                found.removeAll { $0.overlaps(range) }
                found.append(all)
            }
        }
        return found
    }

    private static let rules: [(NSRegularExpression, (String) -> Bool)] = [
        // An address. (Reading a picture can put a space beside the @.)
        ("[A-Za-z0-9._%+\\-]+ ?@ ?[A-Za-z0-9\\-]+(?:\\.[A-Za-z0-9\\-]+)*\\.[A-Za-z]{2,}", { _ in true }),
        // What stands after "password:", "api key =" and the like.
        ("(?i)(?:password|passwort|passcode|passphrase|contraseña|mot de passe|secret|token|api[ _-]?key|access[ _-]?key|private[ _-]?key|otp|cvv|cvc|pin)\\s*[:=]\\s*(\\S.*)$", { _ in true }),
        // Keys that say what they are.
        ("\\b(?:sk|pk|rk)[-_][A-Za-z0-9_\\-]{12,}|\\bgh[pousr]_[A-Za-z0-9]{16,}|\\bgithub_pat_[A-Za-z0-9_]{16,}|\\bxox[a-z]-[A-Za-z0-9\\-]{10,}|\\bAKIA[A-Z0-9]{12,}|\\bAIza[A-Za-z0-9_\\-]{20,}|\\beyJ[A-Za-z0-9_\\-.]{20,}", { _ in true }),
        // Bank accounts.
        ("\\b[A-Z]{2}[0-9]{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\\b", { isAccount($0) }),
        // Cards.
        ("\\b(?:[0-9][ -]?){12,18}[0-9]\\b", { isCard($0) }),
        // Telephone numbers.
        ("(?<![\\w.])(?:\\+|00)[1-9][0-9 ().\\-]{6,18}[0-9](?![\\w])|(?<![\\w.])\\(?[0-9]{3}\\)?[ .\\-][0-9]{3}[ .\\-][0-9]{4}(?![\\w])|(?<![\\w.])[6-9][0-9]{4}[ \\-]?[0-9]{5}(?![\\w])", { isPhone($0) }),
        // Long rows of letters and digits that mean nothing to anyone.
        ("(?<![\\w/])[A-Za-z0-9_\\-+/=]{24,}(?![\\w])", { isRandom($0) }),
    ].map { (try! NSRegularExpression(pattern: $0.0), $0.1) }

    static func digits(_ words: String) -> [Int] { words.compactMap { $0.isASCII ? $0.wholeNumberValue : nil } }

    /// The last digit of a card's number says if the others are right.
    static func isCard(_ words: String) -> Bool {
        let digits = digits(words)
        guard (13...19).contains(digits.count), Set(digits).count > 1 else { return false }
        var sum = 0
        for (n, digit) in digits.reversed().enumerated() { sum += n % 2 == 0 ? digit : digit * 2 - (digit > 4 ? 9 : 0) }
        return sum % 10 == 0
    }
    static func isAccount(_ words: String) -> Bool {
        let plain = words.filter { $0 != " " }
        guard (15...34).contains(plain.count) else { return false }
        var rest = 0
        for letter in plain.dropFirst(4) + plain.prefix(4) {
            guard let value = letter.wholeNumberValue ?? letter.asciiValue.map({ Int($0) - 55 }), value >= 0, value < 36 else { return false }
            rest = (rest * (value > 9 ? 100 : 10) + value) % 97
        }
        return rest == 1
    }
    static func isPhone(_ words: String) -> Bool { (8...15).contains(digits(words).count) }
    static func isRandom(_ words: String) -> Bool {
        let digits = words.filter(\.isNumber).count, capitals = words.filter(\.isUppercase).count, small = words.filter(\.isLowercase).count
        guard words.filter({ $0 == "/" }).count < 3 else { return false }              // (a path)
        return digits >= 4 && capitals + small >= 4 && digits * 12 >= words.count
    }

    // --- in a picture

    private static func read(_ picture: CGImage) throws -> [VNRecognizedTextObservation] {
        let ask = VNRecognizeTextRequest()
        ask.recognitionLevel = .accurate
        ask.usesLanguageCorrection = false
        ask.automaticallyDetectsLanguage = true
        try VNImageRequestHandler(cgImage: picture).perform([ask])
        return ask.results ?? []
    }

    /// Where they are, in the picture's pixels.
    static func find(_ picture: CGImage) throws -> [CGRect] {
        let wide = CGFloat(picture.width), high = CGFloat(picture.height)
        var out: [CGRect] = []
        for line in try read(picture) {
            guard let best = line.topCandidates(1).first else { continue }
            for part in parts(best.string) {
                let box = ((try? best.boundingBox(for: part)) ?? nil)?.boundingBox ?? line.boundingBox
                let rect = CGRect(x: box.minX * wide, y: (1 - box.maxY) * high, width: box.width * wide, height: box.height * high)
                out.append(rect.insetBy(dx: -max(3, rect.height * 0.18), dy: -max(2, rect.height * 0.12)).intersection(CGRect(x: 0, y: 0, width: wide, height: high)))
            }
        }
        return out.filter { !$0.isNull && $0.width > 1 && $0.height > 1 }
    }

    static func faces(_ picture: CGImage) throws -> [CGRect] {
        let ask = VNDetectFaceRectanglesRequest(), wide = CGFloat(picture.width), high = CGFloat(picture.height)
        try VNImageRequestHandler(cgImage: picture).perform([ask])
        return (ask.results ?? []).map { face in
            let box = face.boundingBox
            let rect = CGRect(x: box.minX * wide, y: (1 - box.maxY) * high, width: box.width * wide, height: box.height * high)
            return rect.insetBy(dx: -rect.width * 0.12, dy: -rect.height * 0.18).intersection(CGRect(x: 0, y: 0, width: wide, height: high))
        }.filter { !$0.isNull && $0.width > 1 && $0.height > 1 }
    }

    static func words(_ picture: CGImage) throws -> String {
        try read(picture).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    }
}
