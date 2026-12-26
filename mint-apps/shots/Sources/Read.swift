// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Reads the words in a picture, on this Mac, in a program of its own (this one, started with --job read): what macOS's reader needs of
// memory is given back when it ends.

import AppKit
import Vision

/// What was read. The boxes are in the picture's points, from its top left corner.
struct Reading {
    struct Hidden: Equatable { let kind: String, box: CGRect }
    var words = "", codes: [String] = [], hide: [Hidden] = []

    var json: Data {
        (try? JSONSerialization.data(withJSONObject: ["words": words, "codes": codes, "hide": hide.map { ["kind": $0.kind, "box": [$0.box.minX, $0.box.minY, $0.box.width, $0.box.height].map(Double.init)] as [String: Any] }])) ?? Data()
    }
    init() {}
    init(words: String, codes: [String]) { (self.words, self.codes) = (words, codes) }
    init?(_ data: Data) {
        guard let all = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let words = all["words"] as? String else { return nil }
        self.words = words
        codes = all["codes"] as? [String] ?? []
        hide = (all["hide"] as? [[String: Any]] ?? []).compactMap { one in
            guard let kind = one["kind"] as? String, let box = one["box"] as? [Double], box.count == 4 else { return nil }
            return Hidden(kind: kind, box: CGRect(x: box[0], y: box[1], width: box[2], height: box[3]))
        }
    }
}

enum Read {
    struct Line {
        let words: String, box: CGRect
        var sure: Float = 1                         // how sure the reader is of it, from 0 to 1
        let part: (Range<String.Index>) -> CGRect?

        /// Moved down by so much, in a picture that is so much smaller.
        func moved(_ down: CGFloat, _ size: CGFloat = 1) -> Line {
            func back(_ box: CGRect) -> CGRect { CGRect(x: box.minX / size, y: box.minY / size + down, width: box.width / size, height: box.height / size) }
            return Line(words: words, box: back(box), sure: sure) { part($0).map(back) }
        }
        /// The same place in the picture, whatever it says.
        func isOn(_ other: Line) -> Bool {
            let high = min(box.maxY, other.box.maxY) - max(box.minY, other.box.minY), wide = min(box.maxX, other.box.maxX) - max(box.minX, other.box.minX)
            return high * 2 > min(box.height, other.box.height) && wide * 5 > min(box.width, other.box.width)
        }
    }

    /// The whole job. nil: the reader doesn't work. A long page is read in pieces, or its small letters would be lost.
    static func all(_ image: CGImage, correct: Bool) async -> Reading? {
        var reading = Reading(), lines: [Line] = [], seen = Set<String>(), secrets: [Reading.Hidden] = [], more: [[Line]] = []
        let step = 1200, both = 200
        var top = 0
        while top < image.height {
            let end = min(image.height, top + step + both)
            guard let part = piece(image, top, end) else { break }
            let isLast = end == image.height
            let from = CGFloat(top == 0 ? 0 : top + both / 2), to = CGFloat(isLast ? image.height : top + step + both / 2)
            guard let found = await Read.lines(part, correct: correct) else { return nil }
            for line in found {
                let line = line.moved(CGFloat(top)), y = line.box.midY
                // At the line between two pieces either may have it, or both: once is enough, never is not.
                if y >= (top > 0 ? from - 8 : from), y < to, top == 0 || !lines.contains(where: { abs($0.box.midY - y) < 8 && line.isOn($0) }) { lines.append(line) }
            }
            if isLast { break }
            top += step
        }
        for (code, box) in allCodes(image) {
            if Private.isSecret(code: code) { secrets.append(.init(kind: "key", box: box)) }
            if seen.insert(code).inserted { reading.codes.append(code) }
        }
        // The reader leaves whole lines out now and then, more so in a big picture with small letters. So it looks again at smaller pieces, at another size, and
        // once more at what looks like a line and wasn't read by then. For what has to be hidden everything counts that any of them found.
        for (high, step, size) in [(300, 200, 1), (600, 450, 2)] as [(Int, Int, CGFloat)] {
            let found = await pieces(image, high, step, size, correct: false)
            more.append(found)
            lines += found.filter { one in one.sure >= (correct ? 0.5 : 0.3) && !lines.contains { one.isOn($0) } }
        }
        for rows in left(image, lines) {
            for (turned, size) in [(false, 1), (true, 1), (false, 2), (true, 2), (false, 1.5)] as [(Bool, CGFloat)] {
                guard let (alone, top) = framed(image, rows, turned: turned) else { break }
                let found = await pieces(alone, alone.height, alone.height, size, correct: false).map { $0.moved(CGFloat(top)) }
                more.append(found)
                lines += found.filter { one in one.sure >= (correct ? 0.5 : 0.3) && !lines.contains { one.isOn($0) } }
                if correct, !found.isEmpty { break }
            }
        }
        let rows = Read.rows(lines)
        reading.words = inOrder(lines.map { exact($0, more) }).map(Read.said).joined(separator: "\n")
        reading.hide = once(more.map(Read.rows).reduce(Read.hide(rows)) { $0 + Read.hide($1) } + secrets)
        return reading
    }

    /// Read in pieces that lap over each other.
    private static func pieces(_ image: CGImage, _ high: Int, _ step: Int, _ size: CGFloat, correct: Bool) async -> [Line] {
        var lines: [Line] = [], top = 0
        while top < image.height {
            let end = min(image.height, top + high)
            if let part = piece(image, top, end, size) {
                for line in (await Read.lines(part, correct: correct) ?? []).map({ $0.moved(CGFloat(top), size) }) {
                    // (cut through at the edge of the piece: the next one has it whole)
                    let edge = max(3, line.box.height * 0.3)
                    if line.box.minY < CGFloat(top) + edge && top > 0 || line.box.maxY > CGFloat(end) - edge && end < image.height { continue }
                    if !lines.contains(where: { $0.words == line.words && line.isOn($0) }) { lines.append(line) }
                }
            }
            if end == image.height { break }
            top += step
        }
        return lines
    }

    /// Rows that look like a line of words, and nothing was read there: many edges from left to right, as high as letters are.
    static func left(_ image: CGImage, _ lines: [Line]) -> [Range<Int>] {
        guard let bytes = Bits.bytes(image) else { return [] }
        let wide = image.width, high = image.height
        var covered = [[Range<Int>]](repeating: [], count: high)
        for line in lines { for y in max(0, Int(line.box.minY) - 3)..<max(0, Int(line.box.minY) - 3, min(high, Int(line.box.maxY) + 3)) { covered[y].append(Int(line.box.minX) - 8..<Int(line.box.maxX) + 8) } }
        var out: [Range<Int>] = [], from: Int?, last = 0
        func end() { if let start = from, (7...80).contains(last + 1 - start) { out.append(start..<last + 1) }; from = nil }
        bytes.withUnsafeBufferPointer { all in
            for y in 0..<high {
                var edges = 0, x = 2
                while x < wide, edges < 10 {
                    if let over = covered[y].first(where: { $0.contains(x) }) { x = over.upperBound + 2; continue }
                    let p = (y * wide + x) * 4 + 1
                    if abs(Int(all[p]) - Int(all[p - 8])) > 50 { edges += 1 }
                    x += 1
                }
                if edges >= 10 { if from == nil { from = y }; last = y } else if from != nil, y - last > 2 { end() }
            }
        }
        end()
        return Array(out.prefix(60))
    }
    /// A line by itself, with room above it and under it in the colour that is round it, and where that picture begins in the whole one.
    /// `turned`: light for dark. The reader knows some letters only the one way.
    private static func framed(_ image: CGImage, _ rows: Range<Int>, turned: Bool) -> (CGImage, Int)? {
        let top = max(0, rows.lowerBound - 3), end = min(image.height, rows.upperBound + 3), around = rows.count * 2
        guard let line = image.cropping(to: CGRect(x: 0, y: top, width: image.width, height: end - top)), var bytes = Bits.bytes(line) else { return nil }
        if turned { for p in bytes.indices where p % 4 != 3 { bytes[p] = 255 - bytes[p] } }
        let edge = [UInt8](bytes[0..<4]), empty = [UInt8]((0..<around * line.width).flatMap { _ in edge })
        return Bits.image(empty + bytes + empty, wide: line.width, high: line.height + around * 2).map { ($0, top - around) }
    }
    /// Some rows of it, in memory of their own (what is only cut out brings the whole long page along), and at another size.
    private static func piece(_ image: CGImage, _ top: Int, _ end: Int, _ size: CGFloat = 1) -> CGImage? {
        autoreleasepool {
            let high = CGFloat(end - top) * size, wide = CGFloat(image.width) * size
            guard let part = image.cropping(to: CGRect(x: 0, y: top, width: image.width, height: end - top)), let context = Bits.context(Int(wide), Int(high)) else { return nil }
            context.interpolationQuality = .high
            context.draw(part, in: CGRect(x: 0, y: 0, width: Int(wide), height: Int(high)))
            return context.makeImage()
        }
    }

    /// Each place once: what was found twice is one, as big as both.
    static func once(_ all: [Reading.Hidden]) -> [Reading.Hidden] {
        var out: [Reading.Hidden] = []
        for one in all {
            let near = out.firstIndex { there in
                let both = there.box.intersection(one.box)
                return !both.isNull && both.width > 4 && both.height * 2 > min(there.box.height, one.box.height)
            }
            if let near { out[near] = .init(kind: out[near].kind, box: out[near].box.union(one.box)) } else { out.append(one) }
        }
        return out
    }

    /// A row as text: what stands far apart gets a wider gap.
    static func said(_ row: [Line]) -> String {
        row.indices.map { n in (n == 0 ? "" : row[n].box.minX - row[n - 1].box.maxX > row[n].box.height ? "  " : " ") + row[n].words }.joined()
    }

    /// Lines that stand beside each other are one row, from left to right; the rows go down.
    static func rows(_ lines: [Line]) -> [[Line]] {
        var rows: [[Line]] = []
        for line in lines.sorted(by: { $0.box.midY < $1.box.midY }) {
            if let last = rows.last?.last, abs(last.box.midY - line.box.midY) < min(last.box.height, line.box.height) * 0.5 { rows[rows.count - 1].append(line) } else { rows.append([line]) }
        }
        return rows.map { $0.sorted { $0.box.minX < $1.box.minX } }
    }

    /// The same, but the columns of a text are read one after the other: a gap goes on for some rows, and on both sides of it sentences run on from line to line.
    /// All else (tables, lists, chats, code with its comments) belongs together row by row.
    static func inOrder(_ lines: [Line]) -> [[Line]] {
        let rows = rows(lines)
        var out: [[Line]] = [], y = 0
        while y < rows.count {
            guard let (end, gap) = columns(rows, y) else { out.append(rows[y]); y += 1; continue }
            let both = rows[y..<end].flatMap { $0 }
            out += inOrder(both.filter { $0.box.midX < gap }) + inOrder(both.filter { $0.box.midX >= gap })
            y = end
        }
        return out
    }
    private static func columns(_ rows: [[Line]], _ start: Int) -> (end: Int, gap: CGFloat)? {
        let first = (rows[start] + (start + 1 < rows.count ? rows[start + 1] : [])).sorted { $0.box.minX < $1.box.minX }
        for n in 1..<max(1, first.count) {
            var from = first[..<n].map(\.box.maxX).max()!, to = first[n].box.minX, end = start, sides: ([Line], [Line]) = ([], []), both = 0
            let least = first[n].box.height * 0.8
            guard to - from >= least else { continue }
            while end < rows.count {
                let middle = (from + to) / 2, a = rows[end].filter { $0.box.midX < middle }, b = rows[end].filter { $0.box.midX >= middle }
                let (left, right) = (max(from, a.map(\.box.maxX).max() ?? from), min(to, b.map(\.box.minX).min() ?? to))
                guard right - left >= least else { break }
                (from, to) = (left, right)
                (sides.0, sides.1) = (sides.0 + a, sides.1 + b)
                // (The lines of the two needn't be level: then the rows have the one and the other by turns.)
                let next = end + 1 < rows.count ? rows[end + 1].map { $0.box.midX < middle } : []
                if !a.isEmpty && !b.isEmpty || a.isEmpty && next.contains(true) || b.isEmpty && next.contains(false) { both += 1 }
                end += 1
            }
            if both * 2 > end - start, runs(sides.0), runs(sides.1) { return (end, (from + to) / 2) }
        }
        return nil
    }
    /// The lines of a text that is as wide as its column: most are about as long as the longest, and many go on in the next one.
    private static func runs(_ lines: [Line]) -> Bool {
        guard lines.count >= 3, let widest = lines.map(\.box.width).max() else { return false }
        // (Many scripts have no capitals, and some no gaps between words.)
        func isPlain(_ one: Character?) -> Bool { one.map { $0.isLetter && !$0.isUppercase && !$0.isLowercase } ?? false }
        let full = lines.filter { $0.box.width > widest * 0.7 && ($0.words.contains(" ") ? $0.words.count >= 18 : $0.words.count >= 10 && isPlain($0.words.first)) }.count
        let on = zip(lines, lines.dropFirst()).filter { one, next in
            let isNear = next.box.minY - one.box.maxY < one.box.height * 1.2, first = next.words.first
            return isNear && !".!?:;。！？।".contains(one.words.last ?? ".") && (first?.isLowercase == true || isPlain(first))
        }.count
        guard full * 10 >= lines.count * 6, on * 10 >= (lines.count - 1) * 4 else { return false }
        // (Without capitals the cells of a table look the same, but a text has commas and full stops, and fills its lines but for the last ones. Thai and
        // its neighbours have none.)
        guard lines.filter({ isPlain($0.words.first) }).count * 2 > lines.count else { return true }
        let isHeaded = lines.count > 4 && lines[0].box.width <= widest * 0.8, body = lines.dropFirst(isHeaded ? 1 : 0).dropLast()
        let open = body.filter { !".!?。！？।".contains($0.words.last ?? ".") }
        guard open.filter({ $0.box.width > widest * 0.8 }).count * 4 >= open.count * 3 else { return false }
        return lines.contains { $0.words.contains { "、。，．！？।،۔,.".contains($0) || $0.unicodeScalars.first.map { (0xE00...0xEFF).contains($0.value) || (0x1000...0x109F).contains($0.value) || (0x1780...0x17FF).contains($0.value) } == true } }
    }

    /// With its words put right, "Tr0ub4dor" may have become "Troubador": where another look saw letters and numbers in one word, that is taken.
    private static func exact(_ line: Line, _ looks: [[Line]]) -> Line {
        let words = line.words.split(separator: " ", omittingEmptySubsequences: false)
        func isCode(_ word: Substring) -> Bool { word.contains(where: \.isNumber) && word.contains(where: \.isLetter) }
        for other in looks.joined() where other.words != line.words && other.isOn(line) {
            let theirs = other.words.split(separator: " ", omittingEmptySubsequences: false)
            guard theirs.count == words.count, abs(other.words.count - line.words.count) <= 2 else { continue }
            let new = zip(words, theirs).map { isCode($1) && $0.count == $1.count && !isCode($0) ? $1 : $0 }
            if new != words { return Line(words: new.joined(separator: " "), box: line.box, sure: line.sure) { _ in nil } }
        }
        return line
    }

    /// What is private in all of them. A key goes over many lines, and the reader takes some of its letters for others: so all from its first line to
    /// its last is hidden, whatever it says there. If the last isn't in the picture: as long as there are long words without a gap.
    static func hide(_ rows: [[Line]]) -> [Reading.Hidden] {
        var hidden: [Reading.Hidden] = [], y = 0
        let words = rows.map { $0.map(\.words).joined(separator: " ") }
        func has(_ y: Int, _ what: String) -> Bool { words[y].range(of: what + "[A-Z ]*PRIVATE\\s*KEY", options: [.regularExpression, .caseInsensitive]) != nil }
        while y < rows.count {
            guard has(y, "BEGIN") else {
                hidden += Read.hidden(rows[y])
                // A key that was too long for its line goes on in the next ones.
                var runs = Private.runsOn(words[y]), before = rows[y]
                y += 1
                while runs, y < rows.count, let first = before.last, let next = rows[y].first, next.box.minY - first.box.maxY < first.box.height, next.box.maxX <= first.box.maxX + first.box.height, Private.isRest(words[y]) {
                    hidden += rows[y].map { Reading.Hidden(kind: "key", box: box($0.words.startIndex..<$0.words.endIndex, $0)) }
                    runs = rows[y].count == 1
                    before = rows[y]
                    y += 1
                }
                continue
            }
            var last = y
            if !has(y, "END") {
                if let end = (y + 1..<min(rows.count, y + Read.mostRows)).first(where: { has($0, "END") }) { last = end } else {
                    var misses = 0
                    for next in y + 1..<max(y + 1, min(rows.count, y + Read.mostRows)) {
                        let parts = words[next].split(separator: " "), isLong = parts.contains { $0.count >= 16 }
                        misses = isLong ? 0 : misses + 1
                        if misses > 2 { break }
                        if isLong || parts.count == 1 && parts[0].count >= 4 { last = next }
                    }
                }
            }
            for row in rows[y...last] { hidden += row.map { Reading.Hidden(kind: "key", box: box($0.words.startIndex..<$0.words.endIndex, $0)) } }
            // The reader leaves a line out now and then, and those of a key must not be seen either: what is between two others is hidden as wide as all of them.
            let all = rows[y...last].joined().map(\.box), (left, right) = (all.map(\.minX).min()!, all.map(\.maxX).max()!)
            for (one, next) in zip(rows[y...last], rows[y...last].dropFirst()) {
                let from = one.map(\.box.maxY).max()!, to = next.map(\.box.minY).min()!
                if to - from > one[0].box.height * 0.8 { hidden.append(.init(kind: "key", box: CGRect(x: left - 4, y: from - 2, width: right - left + 8, height: to - from + 4))) }
            }
            y = last + 1
        }
        return hidden
    }
    private static let mostRows = 120

    /// What is private in a row. "Password:" and what is beside it may be two lines for the reader, and a card number four: so the row is looked at as one.
    static func hidden(_ row: [Line]) -> [Reading.Hidden] {
        var whole = "", starts: [Int] = []
        for (n, line) in row.enumerated() {
            if n > 0 { whole += Private.isLabel(row[n - 1].words) && Private.isMeant(line.words) ? ": " : " " }
            starts.append(whole.count); whole += line.words
        }
        var found: [Reading.Hidden] = []
        for one in Private.find(whole) {
            let from = whole.distance(from: whole.startIndex, to: one.range.lowerBound), to = whole.distance(from: whole.startIndex, to: one.range.upperBound)
            for (line, start) in zip(row, starts) where from < start + line.words.count && to > start {
                let a = max(0, from - start), b = min(line.words.count, to - start)
                let range = line.words.index(line.words.startIndex, offsetBy: a)..<line.words.index(line.words.startIndex, offsetBy: b)
                found.append(.init(kind: one.kind, box: box(range, line)))
            }
        }
        return found
    }

    /// The place of a part of a line. The reader's own, joined with where the letters should be by their widths: rather too much than too little.
    static func box(_ range: Range<String.Index>, _ line: Line) -> CGRect {
        let words = line.words, font = [NSAttributedString.Key.font: NSFont.systemFont(ofSize: 20)]
        func wide(_ text: Substring) -> CGFloat { (String(text) as NSString).size(withAttributes: font).width }
        let all = max(1, wide(words[...])), a = wide(words[..<range.lowerBound]) / all, b = wide(words[..<range.upperBound]) / all
        var box = CGRect(x: line.box.minX + a * line.box.width, y: line.box.minY, width: (b - a) * line.box.width, height: line.box.height)
        if let theirs = line.part(range), theirs.width > 1 { box = box.union(theirs) }
        if range.lowerBound == words.startIndex, range.upperBound == words.endIndex { box = box.union(line.box) }
        let more = max(4, line.box.height * 0.2)
        return box.insetBy(dx: -more, dy: -more * 0.7)
    }

    /// As the reader gave it, but with Latin letters where it took Cyrillic ones that look the same ("API key" becomes that, now and then).
    private static func line(_ theirs: String, _ box: CGRect, _ sure: Float, _ part: @escaping (Range<String.Index>) -> CGRect?) -> Line {
        let words = latin(theirs)
        guard words != theirs else { return Line(words: theirs, box: box, sure: sure, part: part) }
        func there(_ at: String.Index) -> String.Index { theirs.index(theirs.startIndex, offsetBy: words.distance(from: words.startIndex, to: at)) }
        return Line(words: words, box: box, sure: sure) { part(there($0.lowerBound)..<there($0.upperBound)) }
    }
    /// Only in a line with Latin letters, and none that is surely Cyrillic; and there in words that have both, are in capitals, or have letters that hardly any language writes. As many letters as before.
    static func latin(_ words: String) -> String {
        func isCyrillic(_ one: Character) -> Bool { one.unicodeScalars.first.map { (0x400...0x52F).contains($0.value) } ?? false }
        let odd = words.filter(isCyrillic)
        guard !odd.isEmpty, odd.allSatisfy({ same[$0] != nil }), words.contains(where: { $0.isASCII && $0.isLetter }) else { return words }
        return words.split(separator: " ", omittingEmptySubsequences: false).map { word in
            let isMixed = word.contains { $0.isASCII && $0.isLetter }, isShort = word.filter(isCyrillic).count > 1 && word.allSatisfy { !$0.isLowercase }
            let new = String(word.map { same[$0] ?? $0 })
            return isMixed || isShort || word.contains(where: { "ѕЅԁһ".contains($0) }) ? new : String(word)
        }.joined(separator: " ")
    }
    private static let same: [Character: Character] = Dictionary(uniqueKeysWithValues: zip("АВЕЅІЈКМНОРСТХУаеѕіјорсхуԁһ", "ABESIJKMHOPCTXYaesijopcxydh"))

    private static func lines(_ image: CGImage, correct: Bool) async -> [Line]? {
        let size = CGSize(width: image.width, height: image.height)
        if #available(macOS 15.0, *) {
            // (the older request fails on macOS 27 from the second time on: TRex found that out)
            var request = RecognizeTextRequest()
            request.recognitionLevel = .accurate
            request.usesLanguageCorrection = correct
            request.automaticallyDetectsLanguage = true
            for _ in 0..<2 {
                guard let found = try? await request.perform(on: image) else { continue }
                return found.compactMap { one in
                    guard let best = one.topCandidates(1).first else { return nil }
                    return line(best.string, one.boundingBox.toImageCoordinates(size, origin: .upperLeft), best.confidence) { best.boundingBox(for: $0)?.boundingBox.toImageCoordinates(size, origin: .upperLeft) }
                }
            }
            return nil
        }
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.usesLanguageCorrection = correct
        request.automaticallyDetectsLanguage = true
        guard (try? VNImageRequestHandler(cgImage: image).perform([request])) != nil else { return nil }
        func place(_ box: CGRect) -> CGRect { CGRect(x: box.minX * size.width, y: (1 - box.maxY) * size.height, width: box.width * size.width, height: box.height * size.height) }
        return (request.results ?? []).compactMap { one in
            guard let best = one.topCandidates(1).first else { return nil }
            return line(best.string, place(one.boundingBox), best.confidence) { (try? best.boundingBox(for: $0)).flatMap { $0 }.map { place($0.boundingBox) } }
        }
    }

    /// The codes in it, each once. The pieces are half over each other, so that one of them has every code whole; a very big one is found in the whole picture.
    private static func allCodes(_ image: CGImage) -> [(String, CGRect)] {
        let high = 2600
        guard image.height > high else { return codes(image) }
        var found: [(String, CGRect)] = []
        func add(_ more: [(String, CGRect)], _ top: Int) {
            for (code, box) in more {
                let box = box.offsetBy(dx: 0, dy: CGFloat(top))
                if !found.contains(where: { $0.0 == code && $0.1.contains(CGPoint(x: box.midX, y: box.midY)) }) { found.append((code, box)) }
            }
        }
        for top in stride(from: 0, to: image.height - high / 2, by: high / 2) {
            if let part = piece(image, top, min(image.height, top + high)) { add(codes(part), top) }
        }
        // (A big one is still clear when it is smaller.)
        let small = min(1, 4000 / CGFloat(image.height))
        if let all = piece(image, 0, image.height, small) { add(codes(all).map { ($0.0, CGRect(x: $0.1.minX / small, y: $0.1.minY / small, width: $0.1.width / small, height: $0.1.height / small)) }, 0) }
        return found.sorted { $0.1.midY < $1.1.midY }
    }

    private static func codes(_ image: CGImage) -> [(String, CGRect)] {
        autoreleasepool {
            let request = VNDetectBarcodesRequest(), (wide, high) = (CGFloat(image.width), CGFloat(image.height))
            request.symbologies = [.qr]
            try? VNImageRequestHandler(cgImage: image).perform([request])
            return (request.results ?? []).compactMap { one in
                guard let words = one.payloadStringValue else { return nil }
                let box = one.boundingBox
                return (words, CGRect(x: box.minX * wide, y: (1 - box.maxY) * high, width: box.width * wide, height: box.height * high).insetBy(dx: -6, dy: -6))
            }
        }
    }
}
