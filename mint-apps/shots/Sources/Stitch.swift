// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A page that is longer than the screen: how far it moved between two pictures, and one long picture of them all.
//
// What scrolls is the same to the point, only somewhere else. So a picture is cut into cells, one row high and a sixteenth wide, and each gets a
// number for what is in it. A movement is proven when the cells that changed are all found again that far away, and no other movement explains as
// much. What stays in its place (bars at the top and the bottom, a side bar) and what lives by itself (a film) is told apart from the page by the same
// numbers. If something came late and pushed the rest down, the part above it tells how far the page went. If it can't be proven it is said, never guessed.

import CoreGraphics
import Foundation

/// One picture of the page: rows of BGRA, tightly packed.
struct Frame {
    static let strips = 16
    let wide: Int, high: Int
    let bytes: [UInt8]
    let cells: Cells

    init(wide: Int, high: Int, bytes: [UInt8]) {
        (self.wide, self.high, self.bytes) = (wide, high, bytes)
        cells = Cells(bytes, wide, high, rough: false)
    }
    /// The same with less sharp eyes: for pictures whose points are never quite the same.
    var rough: Cells { Cells(bytes, wide, high, rough: true) }

    struct Cells {
        let high: Int, strips: Int
        var what: [UInt64]                          // strip by strip, from top to bottom
        var tells: [Bool]                           // it differs from the one above it: an even stretch says nothing about how far it went

        init(_ bytes: [UInt8], _ wide: Int, _ high: Int, rough: Bool) {
            let strips = Cells.count(wide), row = wide * 4
            (self.high, self.strips) = (high, strips)
            var what = [UInt64](repeating: 0, count: strips * high), tells = [Bool](repeating: false, count: strips * high)
            bytes.withUnsafeBytes { all in
                what.withUnsafeMutableBufferPointer { to in
                    for s in 0..<strips {
                        let (from, end) = Cells.bytes(s, wide)
                        for y in 0..<high { to[s * high + y] = rough ? Cells.blurred(all.baseAddress! + y * row, from, end) : Cells.number(all.baseAddress! + y * row, from, end) }
                    }
                }
            }
            for s in 0..<strips { for y in 1..<max(1, high) where what[s * high + y] != what[s * high + y - 1] { tells[s * high + y] = true } }
            (self.what, self.tells) = (what, tells)
        }

        /// All but the scroll bar at the right edge.
        private static func used(_ wide: Int) -> Int { wide > 200 ? wide - min(32, max(16, wide / 24)) : wide }
        static func count(_ wide: Int) -> Int { max(1, min(Frame.strips, used(wide) / 8)) }
        /// Where a strip is in a row of so many points.
        static func bytes(_ s: Int, _ wide: Int) -> (from: Int, end: Int) { (s * used(wide) / count(wide) * 4, (s + 1) * used(wide) / count(wide) * 4) }

        private static func number(_ row: UnsafeRawPointer, _ from: Int, _ end: Int) -> UInt64 {
            var sum: UInt64 = 0x9E3779B97F4A7C15, at = from
            while at + 8 <= end {
                sum = (sum ^ row.loadUnaligned(fromByteOffset: at, as: UInt64.self)) &* 0xD6E8FEB86659FD93
                sum ^= sum >> 32
                at += 8
            }
            if at < end { sum = (sum ^ UInt64(row.loadUnaligned(fromByteOffset: at, as: UInt32.self))) &* 0xD6E8FEB86659FD93; sum ^= sum >> 32 }
            return sum
        }
        /// How bright its four parts are, in steps.
        private static func blurred(_ row: UnsafeRawPointer, _ from: Int, _ end: Int) -> UInt64 {
            var out: UInt64 = 1
            let points = (end - from) / 4
            for part in 0..<4 {
                let a = part * points / 4, b = max(a + 1, (part + 1) * points / 4)
                var sum = 0
                for n in a..<b {
                    let p = from + n * 4
                    sum += Int(row.load(fromByteOffset: p, as: UInt8.self)) + 2 * Int(row.load(fromByteOffset: p + 1, as: UInt8.self)) + Int(row.load(fromByteOffset: p + 2, as: UInt8.self))
                }
                out = out << 8 | UInt64((sum * 2 / ((b - a) * 4) + 5) / 12)
            }
            return out
        }
    }
}

/// How far the page moved between two pictures.
enum Moved: Equatable {
    case still                       // it didn't
    case by(Int, seam: Int)          // rows; more than 0: further down. `seam`: a row of the new picture that is surely in both
    case filled(from: Int)           // there was nothing on it, now there is, from this row on (above it is a bar)
    case lost                        // can't be said
}

enum Match {
    typealias Cells = Frame.Cells

    static func moved(from old: Frame, to new: Frame) -> Moved {
        guard old.wide == new.wide, old.high == new.high, old.high >= 48 else { return .lost }
        if old.bytes == new.bytes { return .still }
        let exact = look(old.cells, new.cells, (old, new), least: 8)
        // Nothing is as it was, anywhere: perhaps every point is a little different each time.
        if exact == .lost, !zip(old.cells.what, new.cells.what).contains(where: ==) { return look(old.rough, new.rough, (old, new), least: 40) }
        return exact
    }

    /// One movement, held against both pictures.
    private struct Try { var move = 0, good = 0, bad = 0, all = 0, kinds = 0, seam = 0 }

    private static func look(_ old: Cells, _ new: Cells, _ both: (Frame, Frame), least: Int) -> Moved {
        let high = old.high
        func stays(_ s: Int, _ y: Int) -> Bool { let n = s * high + y; return old.what[n] == new.what[n] && (y == 0 || old.what[n - 1] == new.what[n - 1]) }
        // The strips where the page is: where something changed, and not mostly beside what stayed. (A strip may be half side bar, half page.)
        var live: [Int] = [], mixed: [Int] = [], first = high, last = -1
        for s in 0..<old.strips {
            let mine = s * high..<(s + 1) * high
            guard let from = mine.first(where: { old.what[$0] != new.what[$0] }), let to = mine.last(where: { old.what[$0] != new.what[$0] }) else { continue }
            var (stay, go) = (0, 0)
            for n in from...min(to + 1, mine.upperBound - 1) where old.tells[n] || new.tells[n] { if stays(s, n - s * high) { stay += 1 } else { go += 1 } }
            if stay < go { live.append(s) } else { mixed.append(s) }
        }
        // (In a list where line after line is the same but for a number, most of what went looks as if it stayed.)
        if live.isEmpty { live = mixed }
        for s in live {
            let mine = s * high..<(s + 1) * high
            first = min(first, mine.first { old.what[$0] != new.what[$0] }! - s * high)
            last = max(last, mine.last { old.what[$0] != new.what[$0] }! - s * high)
        }
        if live.isEmpty { return .still }

        // Bars that stay, at the top and at the bottom: as far as there is something on them, in a third of the strips. (An empty edge of the page is no
        // bar, and neither is a side bar that reaches into one strip.)
        func told(_ rows: Range<Int>) -> [[Int]] { live.map { s in rows.filter { old.tells[s * high + $0] && stays(s, $0) } }.filter { !$0.isEmpty } }
        let over = told(0..<first), under = told(last + 1..<max(last + 1, high))
        let above = over.count * 3 >= live.count ? over.compactMap(\.last).max() : nil, below = under.count * 3 >= live.count ? under.compactMap(\.first).min() : nil
        let top = above.map { $0 + 1 } ?? 0, bottom = below.map { high - $0 } ?? 0
        // Where the page begins and ends between the bars. (A bar may go on a little without anything on it, and its edge is none of the page's.)
        let isPage = live.contains { old.tells[$0 * high + first] != new.tells[$0 * high + first] }
        let from = above == nil ? 0 : isPage ? first : first + 1, to = below == nil ? high : min(high - bottom, last + 2)

        // Nearly all of the width, or only a part of it, such as a film or a caret in a page that stands still.
        let used = (0..<old.strips).filter { s in (s * high..<(s + 1) * high).contains { old.tells[$0] || new.tells[$0] } }.count, isWide = live.count * 2 >= used
        // Most of the height stays: a film in a page that is there above it and below it, or a list under something big.
        let isLow = (top + bottom) * 2 > high

        // What was there and still is, against what changed.
        var stay = 0, goes = 0, comes = 0, begins = high, ends = 0
        for s in live {
            for y in from..<max(from, to) {
                let n = s * high + y, same = stays(s, y)
                if old.tells[n] { if same { stay += 1 } else { goes += 1 }; ends = max(ends, y) }
                if new.tells[n], !same { comes += 1; begins = min(begins, y) }
            }
        }
        if stay + goes == 0, (top + bottom) * 3 > high { return .still }                        // a picture that begins to come, in a page that is there
        if stay + goes == 0 { return comes > 0 && begins - top > (high - top - bottom) / 3 ? .filled(from: above == nil ? 0 : first) : .lost }

        // Movements that some of the cells speak for. What is there many times has no say.
        var votes: [Int: Int] = [:]
        for s in live {
            var places: [UInt64: [Int]] = [:]
            for y in max(1, from)..<max(1, from, to) where old.tells[s * high + y] { places[pair(old, s, y), default: []].append(y) }
            for y in max(1, from)..<max(1, from, to) where new.tells[s * high + y] {
                guard let there = places[pair(new, s, y)], there.count <= 24 else { continue }
                for one in there where one != y { votes[one - y, default: 0] += 1 }
            }
        }
        let tries = votes.sorted { ($0.value, -abs($0.key)) > ($1.value, -abs($1.key)) }.prefix(40).map { hold(old, new, $0.key, live, top, bottom, from..<max(from, to)) }
        if let split = split(old, new, tries.prefix(12).filter { $0.good >= least * 2 && $0.kinds >= least }, live, max(1, from)..<max(1, from, to), least) { return split }
        // If it can't be proven: a caret, a film, something that came late. Or all that was on it has gone up, and what is on it now has come from below:
        // then it went at least so far. (An empty stretch may be longer than that. Nothing was on it.)
        let most = tries.map(\.good).max() ?? 0
        var other: Moved = most >= 8 && most * 5 > goes + comes ? .lost : isInPlace(old, new, both, live, first...last, isWide: isWide, top, bottom, stay, goes, comes) ? .still : .lost
        let gone = max(ends + 1 - top, comes > 0 ? high - bottom - begins : 0)
        if !isWide, isLow { return other }                      // a small list that was scrolled in a page that stands still can't be made longer
        if stay == 0, goes > 0, !isLow, ends < (comes > 0 ? begins : high), gone * 8 <= high - top - bottom, isEmpty(old, new, live, ends + 1..<max(ends + 1, comes > 0 ? begins : to)) { other = .by(gone, seam: from) }
        guard let best = tries.max(by: { $0.good - $0.bad < $1.good - $1.bad }), best.good > 0 else { return other }
        // Little to go by, such as one edge: then nothing at all may speak against it, and it can't be far.
        let isSure = best.kinds >= (best.bad * 10 > best.good && best.bad * 110 > best.all ? max(24, least) : least) && best.good >= least * 3 / 2 && best.bad * 5 <= best.all * 2 && best.bad <= best.good * 4
        guard isSure || least < 20 && isWide && best.bad == 0 && abs(best.move) * 2 <= high - top - bottom && !tries.contains(where: { $0.move != best.move && $0.good * 10 >= best.good * 3 }) else { return other }
        if best.bad > 0, isDenied(old, new, both, best.move, live, top, bottom) { return .lost }
        // Another movement that explains it as well: rows that are all the same. Then nobody can say.
        for other in tries where other.move != best.move && other.good * 10 >= best.good * 3 {
            // (Far, there is little that both pictures show: rows that look alike are enough to be wrong then.)
            if abs(best.move) * 2 > high - top - bottom, other.good * 2 >= best.good { return .lost }
            // (A small step that is right everywhere, also about things that are there once, where a far one says nothing: that is no chance.)
            if best.bad == 0, lone(old, new, best.move, beyond: other.move, live, top, bottom) >= least * 3 { continue }
            let (here, there) = compare(old, new, best.move, other.move, live, top, bottom)
            if other.bad <= 3 + 4 * best.bad, here < 3 || there * 2 >= here { return .lost }
        }
        return .by(best.move, seam: best.seam)
    }

    /// The page stands where it stood, and something on it is another: a caret, a line that is lit up, a film, a picture that comes or gets clearer.
    private static func isInPlace(_ old: Cells, _ new: Cells, _ both: (Frame, Frame), _ live: [Int], _ rows: ClosedRange<Int>, isWide: Bool,
                                  _ top: Int, _ bottom: Int, _ stay: Int, _ goes: Int, _ comes: Int) -> Bool {
        let high = old.high
        // Beside most of the page, which stands, something came where nothing was.
        let calm = (0..<old.strips).filter { s in !live.contains(s) && rows.contains { old.tells[s * high + $0] } }.count
        if !isWide, goes * 20 <= comes, calm > live.count { return true }
        // Where nothing was, in a page that is there (and not only a side bar that reaches into one strip).
        let there = live.filter { s in rows.contains { old.tells[s * high + $0] && old.what[s * high + $0] == new.what[s * high + $0] } }.count
        if comes > 0, goes * 20 <= comes, stay >= 16, there * 3 >= live.count { return true }
        // (What touches the edge may be the page that comes in, or goes out.)
        let isInside = rows.lowerBound > top + 1 && rows.upperBound < high - bottom - 2
        if !isWide, isInside, rows.count * 2 <= high {
            // Beside something that stays: a caret, or a film. (Where one line went and another came somewhere else, the page moved.)
            func told(_ cells: Cells, _ y: Int) -> Bool { live.contains { cells.tells[$0 * high + y] && old.what[$0 * high + y] != new.what[$0 * high + y] } }
            let was = rows.filter { told(old, $0) }.count, both = rows.filter { told(old, $0) && told(new, $0) }.count
            if goes + comes <= 8 || both * 2 >= was { return true }
        }
        // One or two places, and little of it.
        var places = 0, many = 0, last = -100
        for y in rows where live.contains(where: { old.what[$0 * high + y] != new.what[$0 * high + y] }) {
            if y - last > 24 { places += 1 }
            (many, last) = (many + 1, y)
        }
        if places <= 2, isInside, many * 4 <= high, stay > goes + comes, there * 3 >= live.count { return true }
        return isAlike(both, live, rows, 0) { s, y in old.what[s * high + y] != new.what[s * high + y] }
    }

    /// Where the two aren't the same, is what was bright still the brighter part? In a film and in a picture that gets clearer it is. In other words or
    /// other numbers it is the other way round.
    private static func isAlike(_ both: (Frame, Frame), _ live: [Int], _ rows: ClosedRange<Int>, _ move: Int, _ differs: (Int, Int) -> Bool) -> Bool {
        var (n, a, b, aa, bb, ab) = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
        let wide = both.0.wide
        both.0.bytes.withUnsafeBytes { one in
            both.1.bytes.withUnsafeBytes { two in
                for s in live {
                    let (from, end) = Cells.bytes(s, wide)
                    for y in rows where differs(s, y) {
                        for x in stride(from: from, to: end, by: 12) {
                            let p = (y + move) * wide * 4 + x, q = y * wide * 4 + x
                            let u = Double(Int(one[p]) + Int(one[p + 1]) + Int(one[p + 2])), v = Double(Int(two[q]) + Int(two[q + 1]) + Int(two[q + 2]))
                            if u == v { continue }
                            (n, a, b, aa, bb, ab) = (n + 1, a + u, b + v, aa + u * u, bb + v * v, ab + u * v)
                        }
                    }
                }
            }
        }
        let (one, two) = (n * aa - a * a, n * bb - b * b)
        return n > 0 && one > 0 && two > 0 && (n * ab - a * b) / (one * two).squareRoot() > 0.6
    }

    /// In a log or a table line after line is the same but for a number. Then a wrong movement finds most of every line again, and in each something that
    /// is another. (A film beside the words does that too, but what is in it is nearly what it was.)
    private static func isDenied(_ old: Cells, _ new: Cells, _ both: (Frame, Frame), _ move: Int, _ live: [Int], _ top: Int, _ bottom: Int) -> Bool {
        let high = old.high, from = top + max(0, -move), to = high - bottom - max(0, move)
        let wide = both.0.wide
        func differs(_ s: Int, _ y: Int) -> Bool {
            let n = s * high + y
            guard old.what[n + move] != new.what[n], old.what[n] != new.what[n], old.tells[n + move], new.tells[n] else { return false }
            // (a side bar may reach into the strip: what stayed in its place denies nothing)
            let (from, end) = Cells.bytes(s, wide), row = y * wide * 4, there = (y + move) * wide * 4
            return stride(from: from + 1, to: end, by: 4).contains { x in both.1.bytes[row + x] != both.0.bytes[there + x] && both.1.bytes[row + x] != both.0.bytes[row + x] }
        }
        guard to > from else { return false }
        // Line by line: rows one under the other in which something was found again.
        var lines = 0, denied = 0, last = -10, isBad = false
        for y in from..<to {
            guard live.contains(where: { let n = $0 * high + y; return new.tells[n] && old.what[n + move] == new.what[n] && old.what[n] != new.what[n] }) else { continue }
            if y - last > 3 { (lines, denied, isBad) = (lines + 1, denied + (isBad ? 1 : 0), false) }
            last = y
            if !isBad { isBad = live.contains { differs($0, y) } }
        }
        denied += isBad ? 1 : 0
        // (Something that changes in one place is no reason: here it is most of the lines.)
        guard denied >= 2, denied * 5 >= lines * 3 else { return false }
        return !isAlike(both, live, from...to - 1, move, differs)
    }

    /// Something came late and pushed down what is under it: what is above it went one way, what is under it another. Then the page moved as far as what
    /// is above did, and all from there on is new.
    private static func split(_ old: Cells, _ new: Cells, _ tries: [Try], _ live: [Int], _ page: Range<Int>, _ least: Int) -> Moved? {
        guard tries.count > 1, page.count > 24 else { return nil }
        let high = old.high, first = page.lowerBound
        // For every row how many edges are found again there, and how many aren't; summed up from the top.
        let sums = tries.map { one -> (good: [Int], bad: [Int]) in
            var good = [0], bad = [0]
            for y in page {
                var (g, b) = (0, 0)
                if page.contains(y + one.move) {
                    for s in live where new.tells[s * high + y] { if old.what[s * high + y + one.move] == new.what[s * high + y] { g += 1 } else { b += 1 } }
                }
                good.append(good.last! + g)
                bad.append(bad.last! + b)
            }
            return (good, bad)
        }
        func fails(_ n: Int, _ part: Range<Int>) -> Bool {
            let good = sums[n].good[part.upperBound] - sums[n].good[part.lowerBound], bad = sums[n].bad[part.upperBound] - sums[n].bad[part.lowerBound]
            return bad >= least * 2 && bad >= good * 2
        }
        func holds(_ n: Int, _ part: Range<Int>) -> Bool {
            let good = sums[n].good[part.upperBound] - sums[n].good[part.lowerBound], bad = sums[n].bad[part.upperBound] - sums[n].bad[part.lowerBound]
            return good >= least * 2 && bad * 6 <= good
        }
        // One movement that explains nearly all it could: then nothing came between.
        if sums.contains(where: { $0.bad.last! * 12 <= $0.good.last! && $0.good.last! >= least * 2 }) { return nil }
        let ends = 0...page.count
        for (u, upper) in tries.enumerated() {
            let head = 0..<ends.max { sums[u].good[$0] - sums[u].bad[$0] < sums[u].good[$1] - sums[u].bad[$1] }!
            guard holds(u, head) else { continue }
            for (l, lower) in tries.enumerated() where lower.move < upper.move {
                let foot = ends.max { sums[l].bad[$0] - sums[l].good[$0] < sums[l].bad[$1] - sums[l].good[$1] }!..<page.count
                guard foot.lowerBound >= head.upperBound, holds(l, foot), fails(u, foot), fails(l, head) else { continue }
                // One that explains both, or as good as: then nothing came between them.
                func good(_ n: Int, _ part: Range<Int>) -> Int { sums[n].good[part.upperBound] - sums[n].good[part.lowerBound] }
                if tries.indices.contains(where: { $0 != u && $0 != l && (good($0, head) + good($0, foot)) * 3 >= (good(u, head) + good(l, foot)) * 2 }) { continue }
                let middle = sums[u].good[head.upperBound] / 2, row = head.first { sums[u].good[$0 + 1] > middle } ?? 0
                return .by(upper.move, seam: first + row)
            }
        }
        return nil
    }

    /// The same emptiness in both.
    private static func isEmpty(_ old: Cells, _ new: Cells, _ live: [Int], _ rows: Range<Int>) -> Bool {
        !rows.isEmpty && live.allSatisfy { s in rows.allSatisfy { old.what[s * old.high + $0] == new.what[s * old.high + $0] } }
    }

    /// An edge: what is in a cell, and in the one above it.
    private static func pair(_ cells: Cells, _ s: Int, _ y: Int) -> UInt64 { cells.what[s * cells.high + y] &* 31 ^ cells.what[s * cells.high + y - 1] }

    private static func hold(_ old: Cells, _ new: Cells, _ move: Int, _ live: [Int], _ top: Int, _ bottom: Int, _ page: Range<Int>) -> Try {
        let high = old.high, from = top + max(0, -move), to = high - bottom - max(0, move)
        var out = Try(move: move), kinds = Set<UInt64>(), rows = [Int](repeating: 0, count: high)
        guard to - from >= max(24, (high - top - bottom) / 8) else { return out }
        for s in live {
            var good = 0, bad = 0, still = 0
            for y in from..<to {
                let a = old.what[s * high + y + move], b = new.what[s * high + y], stays = old.what[s * high + y] == b
                if a == b {
                    guard y > from, new.tells[s * high + y], !(stays && old.what[s * high + y - 1] == new.what[s * high + y - 1]) else { continue }
                    good += 1
                    rows[y] += 1
                    if kinds.count < 64 { kinds.insert(pair(new, s, y)) }
                } else if !page.contains(y + move), old.what[s * high + y + move] == new.what[s * high + y + move] { continue } else if !stays { bad += 1 } else if page.contains(y) { still += 1 }
            }
            // A strip where nothing went that far is beside the page. In one that did, what should have gone and stayed speaks against it.
            out.good += good
            out.bad += bad + (good > 0 ? still : 0)
            out.all += to - from
        }
        out.kinds = kinds.count
        // The seam: a row in the middle of what both show that was found again. All below it is written anew, so a bar at the bottom of the old picture goes.
        let middle = (from + to) / 2, found = (from..<to).filter { rows[$0] > 0 }
        guard !found.isEmpty else { return out }
        out.seam = found.min { abs($0 - middle) < abs($1 - middle) }!
        // Something came late above it, where nothing was: then from there on.
        func isNew(_ y: Int) -> Bool {
            live.contains { s in new.tells[s * high + y] && old.what[s * high + y + move] != new.what[s * high + y] } && !live.contains { s in old.tells[s * high + y + move] }
        }
        if let late = (found[0]..<out.seam).first(where: isNew), let above = found.last(where: { $0 < late }) { out.seam = above }
        return out
    }

    /// The edges that were there once, and are where one movement has them, in the rows of which the other can say nothing.
    private static func lone(_ old: Cells, _ new: Cells, _ one: Int, beyond two: Int, _ live: [Int], _ top: Int, _ bottom: Int) -> Int {
        func rows(_ move: Int) -> Range<Int> { let from = top + max(0, -move) + 1; return from..<max(from, old.high - bottom - max(0, move)) }
        let mine = rows(one), theirs = rows(two)
        var found = 0
        for s in live {
            var times: [UInt64: Int] = [:]
            for y in 1..<old.high where old.tells[s * old.high + y] { times[pair(old, s, y), default: 0] += 1 }
            for y in mine where !theirs.contains(y) && new.tells[s * old.high + y] {
                let edge = pair(new, s, y)
                if times[edge] == 1, edge == pair(old, s, y + one) { found += 1 }
            }
        }
        return found
    }

    /// Where both could be: the edges that only the one explains, and those that only the other does.
    private static func compare(_ old: Cells, _ new: Cells, _ one: Int, _ two: Int, _ live: [Int], _ top: Int, _ bottom: Int) -> (Int, Int) {
        let high = old.high, from = top + max(0, -one, -two), to = high - bottom - max(0, one, two)
        var (here, there) = (0, 0)
        guard to > from else { return (0, 0) }
        for s in live {
            for y in from..<to {
                let n = s * high + y
                if old.what[n] == new.what[n] { continue }                      // beside the page, perhaps
                let b = new.what[n], a = old.what[s * high + y + one] == b, c = old.what[s * high + y + two] == b
                if a && !c { here += 1 } else if c && !a { there += 1 }
            }
        }
        return (here, there)
    }
}

/// The long picture. Its rows are in a file without a name, so that a very long one doesn't fill the memory.
final class Roll {
    enum Step: Equatable { case grew, same, lost, full }
    static let mostRows = 30_000, mostBytes = 320_000_000
    let wide: Int, most: Int
    private(set) var high = 0
    private(set) var place = 0                      // the row of the roll at the top of the last picture that was understood
    private var last: Frame?, isLost = false        // since then nothing was understood
    private(set) var isFull = false
    private let base: UnsafeMutableRawPointer, room: Int

    init?(wide: Int, rows: Int = Roll.mostRows) {
        guard wide > 0 else { return nil }
        most = min(rows, Roll.mostBytes / (wide * 4))
        room = most * wide * 4
        self.wide = wide
        var name = Array((NSTemporaryDirectory() + "mint-shots-XXXXXX").utf8CString)
        let file = mkstemp(&name)
        guard file >= 0 else { return nil }
        unlink(name)
        defer { close(file) }
        guard ftruncate(file, off_t(room)) == 0, let made = mmap(nil, room, PROT_READ | PROT_WRITE, MAP_SHARED, file, 0), made != MAP_FAILED else { return nil }
        base = made
    }
    deinit { munmap(base, room) }

    func add(_ frame: Frame) -> Step {
        guard frame.wide == wide else { return .lost }
        guard !isFull else { return .full }
        guard let old = last else {
            write(frame, from: 0, at: 0)
            (high, last, isFull) = (min(frame.high, most), frame, frame.high > most)
            return isFull ? .full : .grew
        }
        let moved = Match.moved(from: old, to: frame)
        // Once lost, only a movement that is proven leads back, or the very picture that was understood, if there is something on it.
        if isLost, moved != .lost, !isMove(moved) { guard frame.bytes == old.bytes, frame.cells.tells.contains(true) else { return .lost } }
        isLost = moved == .lost
        switch moved {
        case .lost: return .lost
        case .still:
            // Something was still being drawn, perhaps: the newest picture is the better one, where the roll ends with it.
            // (Not at its top, once it has gone down: a bar may be there.)
            if place + frame.high == high, let first = change(old, frame) {
                let from = place == 0 ? first : max(first, min(frame.high * 2 / 5, max(frame.high / 5, first)))
                write(frame, from: from, at: place + from)
                if from > first { fill(frame, over: old, first..<from) }
            }
            last = frame
            return .same
        case .filled(let from):
            // After an empty stretch as high as the picture nobody can say how long it was. Nothing was on it, so nothing is lost if it gets shorter.
            guard place + frame.high == high else { isLost = true; return .lost }
            write(frame, from: from, at: place + from)
            last = frame
            return .same
        case .by(let move, let seam):
            let next = place + move
            guard next >= 0, fits(frame, next) else { isLost = true; return .lost }         // above where it began, or not what is there
            let end = next + frame.high
            (place, last) = (next, frame)
            guard end > high else { return .same }                   // scrolled up, or down again to what is there
            write(frame, from: seam, at: next + seam)
            (high, isFull) = (min(end, most), end > most)
            return isFull ? .full : .grew
        }
    }

    private func isMove(_ moved: Moved) -> Bool { if case .by = moved { return true }; return false }

    /// The first row where the two aren't the same.
    private func change(_ old: Frame, _ new: Frame) -> Int? {
        (0..<new.high).first { y in (0..<new.cells.strips).contains { old.cells.what[$0 * new.high + y] != new.cells.what[$0 * new.high + y] } }
    }

    /// Is it what the roll has at this place? Rows that look alike may have led to the wrong one. (What stays where it is, bars and lists beside the page, isn't asked.)
    private func fits(_ frame: Frame, _ at: Int) -> Bool {
        guard at < place, let last else { return true }
        var (good, bad, stays) = (0, 0, 0)
        frame.bytes.withUnsafeBytes { bytes in
            for s in 0..<frame.cells.strips {
                let (from, end) = Frame.Cells.bytes(s, wide)
                for y in stride(from: 0, to: min(frame.high, high - at), by: 3) where frame.cells.tells[s * frame.high + y] {
                    if last.cells.what[s * frame.high + y] == frame.cells.what[s * frame.high + y] { stays += 1; continue }
                    if memcmp(bytes.baseAddress! + y * wide * 4 + from, base + (at + y) * wide * 4 + from, end - from) == 0 { good += 1 } else { bad += 1 }
                }
            }
        }
        return good >= bad || good + stays == 0                      // (nothing is ever quite the same: then this can't say)
    }

    /// What came where nothing was, and only that.
    private func fill(_ frame: Frame, over old: Frame, _ rows: Range<Int>) {
        let high = frame.high
        for s in 0..<frame.cells.strips where !rows.contains(where: { old.cells.tells[s * high + $0] && old.cells.what[s * high + $0] != frame.cells.what[s * high + $0] }) {
            let (from, end) = Frame.Cells.bytes(s, wide)
            for y in rows where old.cells.what[s * high + y] != frame.cells.what[s * high + y] && place + y < most {
                _ = frame.bytes.withUnsafeBytes { memcpy(base + ((place + y) * wide) * 4 + from, $0.baseAddress! + y * wide * 4 + from, end - from) }
            }
        }
    }

    private func write(_ frame: Frame, from row: Int, at: Int) {
        let rows = min(frame.high - row, most - at)
        guard rows > 0 else { return }
        _ = frame.bytes.withUnsafeBytes { memcpy(base + at * wide * 4, $0.baseAddress! + row * wide * 4, rows * wide * 4) }
    }

    /// The picture as it is now. It reads from the roll itself, without a copy, and keeps it alive.
    func image(rows: Range<Int>? = nil) -> CGImage? {
        let rows = rows ?? 0..<high
        guard rows.count > 0, rows.upperBound <= high, let space = CGColorSpace(name: CGColorSpace.sRGB),
              let provider = CGDataProvider(dataInfo: Unmanaged.passRetained(self).toOpaque(), data: base + rows.lowerBound * wide * 4, size: rows.count * wide * 4,
                                            releaseData: { info, _, _ in Unmanaged<Roll>.fromOpaque(info!).release() }) else { return nil }
        return CGImage(width: wide, height: rows.count, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: wide * 4, space: space, bitmapInfo: Bits.info, provider: provider,
                       decode: nil, shouldInterpolate: true, intent: .defaultIntent)
    }
}

/// Pictures as plain bytes: BGRA, sRGB, no gaps between the rows.
enum Bits {
    static let info = CGBitmapInfo(rawValue: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
    static var space: CGColorSpace { CGColorSpace(name: CGColorSpace.sRGB)! }

    static func context(_ wide: Int, _ high: Int) -> CGContext? {
        guard wide > 0, high > 0 else { return nil }
        return CGContext(data: nil, width: wide, height: high, bitsPerComponent: 8, bytesPerRow: wide * 4, space: space, bitmapInfo: info.rawValue)
    }

    static func bytes(_ image: CGImage) -> [UInt8]? {
        var out = [UInt8](repeating: 0, count: image.width * image.height * 4)
        let done = out.withUnsafeMutableBytes { to -> Bool in
            guard let context = CGContext(data: to.baseAddress, width: image.width, height: image.height, bitsPerComponent: 8, bytesPerRow: image.width * 4, space: space, bitmapInfo: info.rawValue) else { return false }
            context.interpolationQuality = .none
            context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
            return true
        }
        return done ? out : nil
    }

    static func image(_ bytes: [UInt8], wide: Int, high: Int) -> CGImage? {
        guard bytes.count >= wide * high * 4, wide > 0, high > 0, let provider = CGDataProvider(data: Data(bytes) as CFData) else { return nil }
        return CGImage(width: wide, height: high, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: wide * 4, space: space, bitmapInfo: info, provider: provider, decode: nil, shouldInterpolate: true, intent: .defaultIntent)
    }
}
