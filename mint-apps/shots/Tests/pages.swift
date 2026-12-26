// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit

/// A long page with words of all kinds, drawn once, from which pictures are cut as a screen would show them.
struct Page {
    let wide: Int, high: Int, bytes: [UInt8]

    init(wide: Int, high: Int, scale: CGFloat = 2, seed: UInt64 = 7, _ more: ((CGContext) -> Void)? = nil) {
        (self.wide, self.high) = (wide, high)
        var random = Dice(seed)
        let context = Bits.context(wide, high)!
        context.setFillColor(gray: 1, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: wide, height: high))
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: false)
        let words = ["tea", "garden", "window", "paper", "river", "letters", "about", "small", "yellow", "seven", "morning", "under", "table", "of", "the", "and", "walk", "stone"]
        var y = CGFloat(high) - 30 * scale
        while y > 0 {
            let line = (0..<Int.random(in: 4...11, using: &random)).map { _ in words.randomElement(using: &random)! }.joined(separator: " ")
            let big = Int.random(in: 0..<9, using: &random) == 0
            (line as NSString).draw(at: NSPoint(x: 20 * scale, y: y), withAttributes: [.font: NSFont.systemFont(ofSize: (big ? 22 : 13) * scale, weight: big ? .bold : .regular), .foregroundColor: NSColor(white: 0.15, alpha: 1)])
            y -= (big ? 36 : 20) * scale
        }
        more?(context)
        NSGraphicsContext.restoreGraphicsState()
        bytes = Array(UnsafeBufferPointer(start: context.data!.assumingMemoryBound(to: UInt8.self), count: wide * high * 4))
    }

    func cut(_ row: Int, _ rows: Int) -> [UInt8] { Array(bytes[row * wide * 4..<(row + rows) * wide * 4]) }
    func frame(_ row: Int, _ rows: Int, _ change: ((inout [UInt8]) -> Void)? = nil) -> Frame {
        var some = cut(row, rows)
        change?(&some)
        return Frame(wide: wide, high: rows, bytes: some)
    }
}

struct Dice: RandomNumberGenerator {
    private var state: UInt64
    init(_ seed: UInt64) { state = seed }
    mutating func next() -> UInt64 {
        state &+= 0x9E3779B97F4A7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9
        z = (z ^ (z >> 27)) &* 0x94D049BB133111EB
        return z ^ (z >> 31)
    }
}

private func paint(_ some: inout [UInt8], wide: Int, x: Range<Int>, y: Range<Int>, _ color: (Int, Int) -> (UInt8, UInt8, UInt8)) {
    for row in y { for column in x { let p = (row * wide + column) * 4; (some[p], some[p + 1], some[p + 2]) = color(column, row) } }
}
private func roll(_ roll: Roll) -> [UInt8] { Bits.bytes(roll.image()!)! }

func pageTests() {
    let wide = 900, tall = 700
    let page = Page(wide: wide, high: 5200)

    // The page as it is, down in steps of all sizes, comes out as it was.
    for steps in [[60, 140, 220, 35, 300, 410, 9, 1, 120, 240, 330, 70, 3, 380], Array(repeating: 180, count: 20), Array(repeating: 37, count: 60)] {
        let made = Roll(wide: wide)!
        var at = 0
        check(made.add(page.frame(0, tall)) == .grew, "the first picture is the start")
        for step in steps {
            at += step
            let did = made.add(page.frame(at, tall))
            check(did == .grew, "\(step) rows further is understood (\(did))")
        }
        check(made.high == at + tall, "as long as the page that was seen: \(made.high), not \(at + tall)")
        check(roll(made) == page.cut(0, at + tall), "every point is as on the page")
    }

    // Down, up, down again: nothing twice, nothing lost.
    do {
        let made = Roll(wide: wide)!
        for at in [0, 200, 420, 300, 120, 0, 150, 400, 650, 900] { _ = made.add(page.frame(at, tall)) }
        check(made.high == 900 + tall && roll(made) == page.cut(0, 900 + tall), "scrolling back changes nothing")
        check(made.add(page.frame(900, tall)) == .same, "the same picture again is the same")
    }

    // Too fast: said, not guessed. And back a little, it goes on.
    do {
        let made = Roll(wide: wide)!
        _ = made.add(page.frame(0, tall))
        check(made.add(page.frame(1500, tall)) == .lost, "a jump past what was seen can't be joined")
        check(made.high == tall, "and nothing is added then")
        check(made.add(page.frame(420, tall)) == .grew && roll(made) == page.cut(0, 420 + tall), "scrolled back a little, it goes on")
    }

    // A bar at the top and one at the bottom that stay.
    do {
        let head = 80, foot = 64
        func bars(_ some: inout [UInt8]) {
            paint(&some, wide: wide, x: 0..<wide, y: 0..<head) { x, y in (x / 40 + y / 20) % 3 == 0 && y > 20 && y < 60 ? (250, 250, 250) : (90, 60, 40) }
            paint(&some, wide: wide, x: 0..<wide, y: tall - foot..<tall) { x, y in (x / 30) % 4 == 0 && y > tall - 44 && y < tall - 20 ? (20, 20, 20) : (225, 230, 240) }
        }
        let made = Roll(wide: wide)!
        var at = 0
        _ = made.add(page.frame(0, tall, bars))
        for step in [120, 90, 260, 200, 310, 40, 150] {
            at += step
            check(made.add(page.frame(at, tall, bars)) == .grew, "understood under two bars (\(step))")
        }
        var wanted = page.cut(0, at + tall)
        var first = page.cut(0, tall), last = page.cut(at, tall)
        bars(&first)
        bars(&last)
        wanted.replaceSubrange(0..<head * wide * 4, with: first[0..<head * wide * 4])
        wanted.replaceSubrange((at + tall - foot) * wide * 4..<(at + tall) * wide * 4, with: last[(tall - foot) * wide * 4..<tall * wide * 4])
        check(roll(made) == wanted, "the bar at the top once, the one at the bottom once, the page whole between them")
    }

    // A side bar that stays, a film that plays, a caret that blinks.
    do {
        var tick = 0
        func life(_ some: inout [UInt8]) {
            tick += 1
            let now = tick
            paint(&some, wide: wide, x: 640..<860, y: 0..<tall) { x, y in (x / 16 + y / 12) % 4 == 0 ? (60, 60, 60) : (240, 240, 240) }
            paint(&some, wide: wide, x: 40..<200, y: 300..<380) { x, y in (UInt8((x * 7 + now * 31) & 255), UInt8((y * 5 + now * 17) & 255), 120) }
            if now % 2 == 0 { paint(&some, wide: wide, x: 420..<423, y: 500..<530) { _, _ in (0, 0, 0) } }
        }
        let made = Roll(wide: wide)!
        _ = made.add(page.frame(0, tall, life))
        var at = 0
        for step in [80, 120, 60, 200, 150] { at += step; check(made.add(page.frame(at, tall, life)) == .grew, "understood beside a side bar and a film (\(step))") }
        check(made.high == at + tall, "and as long as it should be")
        let before = made.high
        for _ in 0..<4 { _ = made.add(page.frame(at, tall, life)) }
        check(made.high == before, "a film in a page that stands still adds nothing")
    }

    // Few lines on it, beside a side bar that stays: it may say that it is lost, but never lose rows without a word.
    do {
        var whole = 0, all = 0, silent = 0
        for (gap, step) in [(60, 10), (60, 70), (100, 10), (100, 40), (100, 90), (150, 10), (150, 30), (150, 60), (150, 100), (220, 20), (220, 80)] {
            let sparse = Page(wide: wide, high: 2600) { context in
                context.setFillColor(gray: 1, alpha: 1)
                context.fill(CGRect(x: 0, y: 0, width: wide, height: 2600))
                var dice = Dice(UInt64(gap))
                for n in 0..<2600 / gap { ("Line \(Int.random(in: 100...999, using: &dice)) of a page with little on it" as NSString).draw(at: NSPoint(x: 330 + Int.random(in: 0...90, using: &dice), y: n * gap + 12), withAttributes: [.font: NSFont.systemFont(ofSize: 24), .foregroundColor: NSColor.black]) }
            }
            func side(_ some: inout [UInt8]) { paint(&some, wide: wide, x: 0..<220, y: 0..<tall) { x, y in (x / 9 + y / 7) % 5 == 0 && y % 40 < 22 ? (60, 60, 60) : (240, 240, 240) } }
            let made = Roll(wide: wide)!
            _ = made.add(sparse.frame(0, tall, side))
            var at = 0, did = Roll.Step.same
            while at < 1500 { at += step; did = made.add(sparse.frame(at, tall, side)) }
            all += 1
            if made.high == at + tall { whole += 1 } else if did != .lost { silent += 1; print("  (lines \(gap) apart, steps of \(step): \(made.high) rows, not \(at + tall))") }
        }
        check(silent == 0, "rows were lost without a word, \(silent) of \(all) times")
        check(whole >= all - 2, "understood \(whole) of \(all) times")
    }

    // The same under a bar at the top and one at the bottom that stay.
    do {
        var whole = 0, all = 0, silent = 0
        for (seed, step) in [(1, 10), (1, 30), (1, 80), (2, 20), (2, 60), (3, 10), (3, 45), (3, 80), (4, 25), (4, 70), (5, 15), (5, 50)] {
            let (tall, high) = (1400, 4600)
            let sparse = Page(wide: 800, high: high) { context in
                context.setFillColor(gray: 1, alpha: 1)
                context.fill(CGRect(x: 0, y: 0, width: 800, height: high))
                var dice = Dice(UInt64(seed)), y = 60
                while y < high - 60 {
                    ("Part \(Int.random(in: 100...999, using: &dice)) of a page with much room" as NSString).draw(at: NSPoint(x: 60, y: y), withAttributes: [.font: NSFont.systemFont(ofSize: CGFloat(Int.random(in: 26...40, using: &dice))), .foregroundColor: NSColor.black])
                    y += Int.random(in: 250...520, using: &dice)
                }
            }
            func bars(_ some: inout [UInt8]) {
                paint(&some, wide: 800, x: 0..<800, y: 0..<128) { x, y in (x / 40 + y / 20) % 3 == 0 && y > 30 && y < 90 ? (250, 250, 250) : (90, 60, 40) }
                paint(&some, wide: 800, x: 0..<800, y: tall - 80..<tall) { x, y in (x / 30) % 4 == 0 && y > tall - 60 && y < tall - 20 ? (20, 20, 20) : (225, 230, 240) }
            }
            let made = Roll(wide: 800)!
            _ = made.add(sparse.frame(0, tall, bars))
            var at = 0, did = Roll.Step.same
            while at + step + tall <= high { at += step; did = made.add(sparse.frame(at, tall, bars)) }
            all += 1
            let inside = 128 * 800 * 4..<(at + tall - 80) * 800 * 4
            if made.high == at + tall, roll(made)[inside] == sparse.cut(0, at + tall)[inside] { whole += 1 } else if did != .lost { silent += 1; print("  (page \(seed), steps of \(step): \(made.high) rows, not \(at + tall))") }
        }
        check(silent == 0, "under two bars rows were lost without a word, \(silent) of \(all) times")
        check(whole >= all - 2, "under two bars it understood \(whole) of \(all) times")
    }

    // Lost stays lost until it is understood again: the picture that follows doesn't take the warning away.
    do {
        let gap = Page(wide: wide, high: 5000) { context in context.setFillColor(gray: 1, alpha: 1); context.fill(CGRect(x: 0, y: 600, width: wide, height: 2600)) }
        let made = Roll(wide: wide)!
        var did = Roll.Step.same
        for at in [0, 300, 900, 1700, 4200, 2300, 2300, 2400] { did = made.add(gap.frame(at, tall)) }
        check(did == .lost, "an empty place after a jump is no place that is known")
    }

    // Rows that are all the same: it says that it can't tell.
    do {
        let table = Page(wide: wide, high: 4000) { context in
            context.setFillColor(gray: 1, alpha: 1)
            context.fill(CGRect(x: 0, y: 0, width: wide, height: 4000))
            for n in 0..<100 { ("Alex    12 Oak Street    paid    100" as NSString).draw(at: NSPoint(x: 30, y: n * 40), withAttributes: [.font: NSFont.systemFont(ofSize: 24), .foregroundColor: NSColor.black]) }
        }
        let made = Roll(wide: wide)!
        _ = made.add(table.frame(0, tall))
        check(made.add(table.frame(130, tall)) == .lost, "rows that are all alike are not guessed")
    }

    // An empty stretch, and content that is drawn late.
    do {
        let gap = Page(wide: wide, high: 4000) { context in
            context.setFillColor(gray: 1, alpha: 1)
            context.fill(CGRect(x: 0, y: 2400, width: wide, height: 500))
        }
        let made = Roll(wide: wide)!
        _ = made.add(gap.frame(0, tall))
        var at = 0
        for step in Array(repeating: 110, count: 20) { at += step; _ = made.add(gap.frame(at, tall)) }
        check(made.high == at + tall && roll(made) == gap.cut(0, at + tall), "an empty stretch is as long as it was")

        let late = Roll(wide: wide)!
        _ = late.add(page.frame(0, tall))
        _ = late.add(page.frame(250, tall) { some in paint(&some, wide: wide, x: 0..<wide, y: 520..<tall) { _, _ in (238, 238, 238) } })
        _ = late.add(page.frame(250, tall))
        _ = late.add(page.frame(480, tall))
        check(roll(late) == page.cut(0, 480 + tall), "what was drawn late is there in the end")
    }

    // Pictures that share nothing are never joined, whatever they look like.
    do {
        var dice = Dice(99), wrong = 0, right = 0, seenBoth = 0
        for n in 0..<40 {
            let other = Page(wide: wide, high: 1500, seed: UInt64(100 + n))
            let from = Int.random(in: 0...800, using: &dice)
            if case .by = Match.moved(from: page.frame(from, tall), to: other.frame(Int.random(in: 0...800, using: &dice), tall)) { wrong += 1 }
            let step = Int.random(in: 1...520, using: &dice)
            seenBoth += 1
            if case .by(step, _) = Match.moved(from: other.frame(100, tall), to: other.frame(100 + step, tall)) { right += 1 }
        }
        check(wrong == 0, "\(wrong) of 40 pairs that share nothing were joined")
        check(right == seenBoth, "\(right) of \(seenBoth) steps of all sizes were understood")
    }

    // Its end: no longer than it may be.
    do {
        let made = Roll(wide: wide, rows: 1000)!
        _ = made.add(page.frame(0, tall))
        check(made.add(page.frame(200, tall)) == .grew && made.add(page.frame(420, tall)) == .full && made.high == 1000, "it ends where it is full")
        check(Roll(wide: 5120)!.most * 5120 * 4 <= Roll.mostBytes, "never more than so many bytes")
        check(made.add(Page(wide: 300, high: 700).frame(0, tall)) == .lost, "a picture of another width is refused")
    }

    // Cards that look alike, two of them with the same headings: far away it would fit as well, but not all of it
    do {
        let names = ["Keys", "Teams", "Billing", "Members", "Teams", "Billing", "Themes", "Storage", "Alerts", "Usage"]
        let cards = Page(wide: 1800, high: 2400) { c in
            c.setFillColor(gray: 0.97, alpha: 1)
            c.fill(CGRect(x: 0, y: 0, width: 1800, height: 2400))
            for (n, name) in names.enumerated() {
                let y = 2400 - 40 - n * 240, card = CGRect(x: 100, y: y - 200, width: 1600, height: 200)
                c.setFillColor(gray: 1, alpha: 1)
                c.fill(card)
                c.setStrokeColor(gray: 0.8, alpha: 1)
                c.stroke(card, width: 2)
                for (words, down, size) in [(name, 66, 34), ("Change", 132, 24)] { (words as NSString).draw(at: NSPoint(x: 140, y: y - down), withAttributes: [.font: NSFont.systemFont(ofSize: CGFloat(size), weight: .bold), .foregroundColor: NSColor.black]) }
            }
        }
        for step in [40, 90, 150, 220] {
            let moved = Match.moved(from: cards.frame(0, 1400), to: cards.frame(step, 1400))
            if case .by(step, _) = moved { check(true, "") } else { check(false, "cards, \(step) rows: \(moved)") }
        }
    }
    // Empty stripes beside a side bar that stays: nothing says how far
    do {
        let empty = Page(wide: 900, high: 1600) { c in for n in 0..<40 { c.setFillColor(gray: n % 2 == 0 ? 1 : 0.965, alpha: 1); c.fill(CGRect(x: 0, y: 1600 - (n + 1) * 41, width: 900, height: 41)) } }
        func bar(_ some: inout [UInt8]) { for y in 0..<700 { for x in 0..<180 { let v: UInt8 = (x / 24 + y / 14) % 4 == 0 && y % 60 > 14 && y % 60 < 46 ? 40 : 215; for c in 0..<3 { some[(y * 900 + x) * 4 + c] = v } } } }
        var wrong: [String] = []
        for from in stride(from: 0, to: 120, by: 11) {
            for step in [20, 31, 33, 40] { if case .by(let rows, _) = Match.moved(from: empty.frame(from, 700, bar), to: empty.frame(from + step, 700, bar)), rows != step { wrong.append("\(from): \(rows) for \(step)") } }
        }
        check(wrong.isEmpty, "empty stripes: \(wrong)")
    }
    // A quick look at the time it takes, on a picture as wide and high as a screen.
    do {
        let big = Page(wide: 2880, high: 3000)
        let a = big.frame(0, 1700), b = big.frame(300, 1700), began = Date()
        let c = Frame(wide: 2880, high: 1700, bytes: big.cut(300, 1700))
        let made = Date().timeIntervalSince(began)
        let moved = Match.moved(from: a, to: b)
        let took = Date().timeIntervalSince(began)
        if case .by(300, _) = moved { check(true, "") } else { check(false, "300 rows on a big picture: \(moved)") }
        check(c.high == 1700, "")
        if ProcessInfo.processInfo.environment["SHOTS_TIME"] != nil { print("a frame \(Int(made * 1000)) ms, a match \(Int((took - made) * 1000)) ms") }
    }
}

/// What real windows do besides scrolling. A page that comes out whole is right, one of which it says that it is lost is honest; anything else is neither.
func oddTests() {
    let wide = 900, tall = 700, page = Page(wide: wide, high: 5200)
    enum End { case whole, lost, wrong }
    func walk(_ places: [Int], _ frame: (Int) -> [UInt8], size: (Int, Int) = (900, 700), wanted: () -> [UInt8]) -> (End, [Roll.Step]) {
        let made = Roll(wide: size.0)!, steps = places.enumerated().map { n, _ in made.add(Frame(wide: size.0, high: size.1, bytes: frame(n))) }
        let want = wanted(), got = roll(made)
        return (got == want ? .whole : steps.last == .lost ? .lost : .wrong, steps)
    }
    func rows(_ wide: Int, _ high: Int, _ each: Int, _ line: @escaping (Int) -> [(Int, String)], grid: Bool = false) -> Page {
        Page(wide: wide, high: high) { context in
            context.setFillColor(gray: 1, alpha: 1)
            context.fill(CGRect(x: 0, y: 0, width: wide, height: high))
            for n in 0..<high / each {
                for (x, words) in line(n) { (words as NSString).draw(at: NSPoint(x: x, y: high - (n + 1) * each + 6), withAttributes: [.font: NSFont.systemFont(ofSize: 20), .foregroundColor: NSColor.black]) }
                if grid { context.setFillColor(gray: 0.8, alpha: 1); context.fill(CGRect(x: 0, y: high - (n + 1) * each, width: wide, height: 1)) }
            }
            if grid { for x in stride(from: 0, to: wide, by: 110) { context.setFillColor(gray: 0.8, alpha: 1); context.fill(CGRect(x: x, y: 0, width: 1, height: high)) } }
        }
    }

    // A preview that stays, over more than half of it, and a list under it that scrolls
    do {
        let above = Page(wide: wide, high: 400, seed: 3).cut(0, 400), places = (0...8).map { $0 * 70 }
        let (end, steps) = walk(places, { above + page.cut(places[$0], 300) }) { above + page.cut(0, 560 + 300) }
        check(end == .whole, "a list under something big that stays: \(end) \(steps)")
        let far = walk([0, 900], { above + page.cut([0, 900][$0], 300) }) { above + page.cut(0, 1200) }
        check(far.0 == .lost, "and a jump in it is said: \(far)")
    }
    // Rows that are alike, but for a little
    do {
        let sheet = rows(wide, 2600, 30, { $0 % 8 == 3 ? [(10, "\($0 * 37 % 1000)"), (230, "Acme \($0)")] : [] }, grid: true), places = (0...20).map { $0 * 60 }
        let one = walk(places, { sheet.cut(places[$0], tall) }) { sheet.cut(0, 1200 + tall) }
        check(one.0 != .wrong, "a sheet with little in it: \(one)")
        let dots = rows(1600, 5000, 40, { [(40, "Alex    12 Oak Street    paid    100"), (900, [2, 3, 5, 8, 13, 21, 34, 55, 70, 90, 104].contains($0) ? "•" : "")] })
        for step in [80, 480, 640, 800] {
            let places = (0...4).map { $0 * step }, two = walk(places, { dots.cut(places[$0], 960) }, size: (1600, 960)) { dots.cut(0, step * 4 + 960) }
            check(two.0 != .wrong, "a list with a dot here and there, steps of \(step): \(two)")
        }
        var dice = Dice(4)
        let sums = (0..<200).map { _ in "\(Int.random(in: 100...999, using: &dice))" }, table = rows(1600, 6000, 40, { [(40, "Alex    12 Oak Street    paid"), (1510, sums[$0])] })
        for step in [40, 130, 400] {
            let places = (0...6).map { $0 * step }, three = walk(places, { table.cut(places[$0], 1000) }, size: (1600, 1000)) { table.cut(0, step * 6 + 1000) }
            check(three.0 == .whole, "a table where only the sums at its right edge differ, steps of \(step): \(three)")
        }
    }
    // Tables and logs whose lines differ in a number only: two pictures that share nothing are never joined, however alike they look
    do {
        var dice = Dice(11), wrong: [String] = [], good = 0, all = 0
        for kind in 0..<3 {
            for each in [24, 28, 32, 40] {
                let numbers = (0..<120).map { _ in Int.random(in: 100...999, using: &dice) }
                let table = rows(wide, each * 120, each, { n in
                    [[(20, "12:\(10 + n / 60):\(10 + n % 60) INFO worker request done status=200 bytes=\(numbers[n])")], [(20, "\(n)"), (120, "Acme"), (420, "paid"), (620, "100")],
                     [(20, "2026-12-\(10 + n / 6)"), (220, "Card payment, Acme store"), (720, "\(numbers[n]).00")]][kind]
                })
                for from in stride(from: 0, to: table.high - tall - 701, by: 97) {
                    for far in [701, 780, 1000, 1300] where from + far + tall <= table.high {
                        if case .by(let by, _) = Match.moved(from: table.frame(from, tall), to: table.frame(from + far, tall)) { wrong.append("\(kind) \(each) \(from)+\(far): \(by)") }
                    }
                    for step in [30, 90, 200] { all += 1; if case .by(step, _) = Match.moved(from: table.frame(from, tall), to: table.frame(from + step, tall)) { good += 1 } }
                }
                let places = [0, 100, 200, 950, 1040, 1130, 1220], one = walk(places, { table.cut(places[$0], tall) }) { table.cut(0, 1220 + tall) }
                check(one.0 != .wrong, "a flick in a table (\(kind), \(each)): \(one)")
            }
        }
        check(wrong.isEmpty, "\(wrong.count) pairs of a table that share nothing were joined: \(wrong.prefix(4))")
        check(good == all, "\(good) of \(all) steps in tables were understood")
        // A bar at the top that shrinks over it
        let sheet = rows(wide, 3000, 40, { [(20, "\($0)"), (120, "Acme"), (420, "paid"), (620, "100")] })
        for step in [60, 65] {
            let made = Roll(wide: wide)!, places = (0...16).map { $0 * step }
            let steps = places.map { at in made.add(sheet.frame(at, tall) { some in paint(&some, wide: wide, x: 0..<wide, y: 0..<max(70, 160 - at)) { x, y in x % 90 < 40 && y > 20 && y < 50 ? (250, 250, 250) : (90, 60, 40) } }) }
            check(steps.last == .lost || made.high == places.last! + tall, "a bar that shrinks over a table, steps of \(step): \(made.high) \(steps)")
        }
    }
    // Little on it, and a jump over some of it
    do {
        let sparse = Page(wide: wide, high: 3000) { context in
            context.setFillColor(gray: 1, alpha: 1)
            context.fill(CGRect(x: 0, y: 0, width: wide, height: 3000))
            for (n, y) in [80, 780, 1500].enumerated() { ("A line of its own, number \(n)" as NSString).draw(at: NSPoint(x: 60, y: 3000 - y - 30), withAttributes: [.font: NSFont.systemFont(ofSize: 26), .foregroundColor: NSColor.black]) }
        }
        for to in [950, 1100, 1300] { let made = Roll(wide: wide)!; _ = made.add(sparse.frame(0, tall)); check(made.add(sparse.frame(to, tall)) == .lost, "a jump over a line in much room, to \(to)") }
    }
    // A picture beside the words that comes when the page stands, also one that is only half in view
    for at in [300, 380, 450] {
        func beside(_ row: Int, _ came: Bool) -> [UInt8] {
            var some = page.cut(row, tall)
            for y in max(0, 600 - row)..<min(tall, 950 - row) { for x in 580..<880 { let p = (y * wide + x) * 4, v = came ? UInt8((x * 7 + (y + row) * 13) % 200) : 235; (some[p], some[p + 1], some[p + 2]) = (v, v, came ? 90 : v) } }
            return some
        }
        let made = Roll(wide: wide)!, places = [0, 100, 200, at, at, at + 100, at + 200, at + 300]
        let steps = places.enumerated().map { n, row in made.add(Frame(wide: wide, high: tall, bytes: beside(row, n > 3))) }
        var wanted = page.cut(0, at + 300 + tall)
        for y in 600..<950 { for x in 580..<880 { let p = (y * wide + x) * 4, v = UInt8((x * 7 + y * 13) % 200); (wanted[p], wanted[p + 1], wanted[p + 2]) = (v, v, 90) } }
        check(!steps.contains(.lost) && roll(made) == wanted, "a picture beside the words that comes late, at \(at): \(steps)")
    }
    // A picture that comes late and pushes down what is under it
    for (size, at) in [(80, 360), (100, 200), (120, 440), (200, 300), (60, 600)] {
        let picture = Page(wide: wide, high: size, seed: 5) { context in for n in 0..<90 { context.setFillColor(gray: CGFloat(n * 37 % 90) / 90, alpha: 1); context.fill(CGRect(x: n * 10, y: 0, width: 10, height: size - n % 7 * 5)) } }.cut(0, size)
        let after = page.cut(0, at + 100) + picture + page.cut(at + 100, 3000), row = wide * 4
        let places = [0, 100, 230, 360, 490, 620, 750, 880]
        let (end, steps) = walk(places, { $0 < 2 ? page.cut(places[$0], tall) : Array(after[places[$0] * row..<(places[$0] + tall) * row]) }) { Array(after[0..<(880 + tall) * row]) }
        check(end == .whole, "a picture of \(size) rows that comes late at \(at): \(end) \(steps)")
    }
    // Late, and higher up than where two pictures are joined
    do {
        let places = [0, 100, 200, 300], hole = 380..<520                     // rows of the page
        let (end, steps) = walk(places, { n in
            var some = page.cut(places[n], tall)
            if n < 2 { paint(&some, wide: wide, x: 0..<wide, y: hole.lowerBound - places[n]..<hole.upperBound - places[n]) { _, _ in (255, 255, 255) } }
            return some
        }) { page.cut(0, 1000) }
        check(end == .whole, "what came late while it scrolled: \(end) \(steps)")
    }
    // Up and down in a chat beside a list that stays
    do {
        let list = Page(wide: 260, high: tall, seed: 9), places = [0, 200, 400, 600, 500, 400, 300, 380, 600, 700]
        func beside(_ row: Int, _ rows: Int) -> [UInt8] {
            var some = page.cut(row, rows)
            for y in 0..<min(rows, tall) { some.replaceSubrange(y * wide * 4..<(y * wide + 260) * 4, with: list.bytes[y * 260 * 4..<(y + 1) * 260 * 4]) }
            return some
        }
        let made = Roll(wide: wide)!, steps = places.map { made.add(Frame(wide: wide, high: tall, bytes: beside($0, tall))) }
        check(!steps.contains(.lost) && made.high == 1400, "up in a chat, beside a list: \(steps)")
    }
    // The page stands still: something in it changes
    do {
        func still(_ change: @escaping (Int, inout [UInt8]) -> Void) -> [Roll.Step] {
            let made = Roll(wide: wide)!
            return (0..<6).map { n in made.add(page.frame(300, tall) { change(n, &$0) }) }
        }
        let caret = still { n, some in paint(&some, wide: wide, x: 860..<863, y: 100 + n * 40..<124 + n * 40) { _, _ in (0, 0, 0) } }
        check(caret.dropFirst().allSatisfy { $0 == .same }, "a caret that goes from line to line: \(caret)")
        let light = still { n, some in for y in 100 + n * 40..<140 + n * 40 { for p in stride(from: y * wide * 4, to: (y + 1) * wide * 4, by: 4) { for c in 0..<3 { some[p + c] = UInt8(max(0, Int(some[p + c]) - 20)) } } } }
        check(light.dropFirst().allSatisfy { $0 == .same }, "a line that is lit up under the pointer: \(light)")
        let picture = Page(wide: wide, high: 360, seed: 21)
        let fade = still { n, some in for p in 200 * wide * 4..<560 * wide * 4 where p % 4 < 3 { some[p] = UInt8(255 - (255 - Int(picture.bytes[p - 200 * wide * 4])) * n / 5) } }
        check(fade.dropFirst().allSatisfy { $0 == .same }, "a picture that fades in: \(fade)")
        let film = still { n, some in paint(&some, wide: wide, x: 0..<wide, y: 150..<500) { x, y in let v = UInt8(max(0, min(255, 128 + 100 * sin(Double(x + n * 6) / 70) * cos(Double(y - n * 4) / 50)))); return (v, v, v) } }
        check(film.dropFirst().allSatisfy { $0 == .same }, "a film as wide as the page: \(film)")
    }
    // As long as it may be: what still fits is in it
    do {
        let made = Roll(wide: wide, rows: 1000)!
        _ = [0, 200].map { made.add(page.frame($0, tall)) }
        check(made.add(page.frame(420, tall)) == .full && made.high == 1000 && roll(made) == page.cut(0, 1000), "full to the last row: \(made.high)")
        check(made.add(page.frame(500, tall)) == .full, "and then it stays full")
    }
}

/// Pages of all kinds (words, flat blocks, stripes, rows that are alike, empty stretches, pictures), under bars or beside one, and hands of all kinds:
/// even, wild, up and down. When it says that it is lost the page is scrolled back, as a person would. It may give up. It may never be wrong, or lose
/// rows without a word.
func walkTests() {
    let wide = 600, tall = 600, walks = 24
    func page(_ seed: UInt64) -> Page {
        var dice = Dice(seed)
        let high = Int.random(in: 2000...3400, using: &dice), words = ["tea", "garden", "window", "paper", "river", "small", "yellow", "seven", "table", "stone"]
        return Page(wide: wide, high: high) { context in
            func fill(_ gray: CGFloat, _ x: Int, _ y: Int, _ wide: Int, _ tall: Int) { context.setFillColor(gray: gray, alpha: 1); context.fill(CGRect(x: x, y: high - y - tall, width: wide, height: tall)) }
            func say(_ words: String, _ size: Int, _ y: Int) { (words as NSString).draw(at: NSPoint(x: 40, y: high - y - size - 8), withAttributes: [.font: NSFont.systemFont(ofSize: CGFloat(size)), .foregroundColor: NSColor.black]) }
            func line() -> String { (0..<Int.random(in: 2...5, using: &dice)).map { _ in words.randomElement(using: &dice)! }.joined(separator: " ") + " \(Int.random(in: 10...999, using: &dice))" }
            fill(1, 0, 0, wide, high)
            var y = 30
            while y < high - 60 {
                switch Int.random(in: 0..<9, using: &dice) {
                case 0, 1, 2: for _ in 0..<Int.random(in: 3...12, using: &dice) { say(line(), 24, y); y += 38 }
                case 3: for _ in 0..<Int.random(in: 1...4, using: &dice) { say(line(), 30, y); y += Int.random(in: 120...400, using: &dice) }
                case 4:
                    let block = Int.random(in: 100...900, using: &dice)
                    fill(CGFloat.random(in: 0.7...0.97, using: &dice), 60, y, 400, block)
                    y += block + 30
                case 5:
                    let written = Int.random(in: 0..<4, using: &dice) > 0, count = Int.random(in: 5...24, using: &dice), each = Int.random(in: 20...60, using: &dice), tone = CGFloat.random(in: 0.8...0.985, using: &dice)
                    for n in 0..<count { if n % 2 == 0 { fill(tone, 0, y + n * each, wide, each) }; if written { say(line(), 12, y + n * each) } }
                    y += count * each + 20
                case 6: y += Int.random(in: 100...800, using: &dice)
                case 7:
                    let block = Int.random(in: 120...500, using: &dice)
                    for n in 0..<40 { fill(CGFloat.random(in: 0...1, using: &dice), 60 + n * 10, y, 10, Int.random(in: 20...block, using: &dice)) }
                    y += block + 30
                default: for n in 0..<Int.random(in: 4...16, using: &dice) { say("Alex    12 Oak Street    paid    \(Bool.random(using: &dice) ? 100 : 100 + n)", 24, y); y += 40 }
                }
            }
        }
    }
    /// The rows between the bars, each once if the same comes again and again: how long an empty stretch is can't always be seen.
    func rows(_ bytes: [UInt8], _ high: Int, _ from: Int) -> [Int] {
        var out: [Int] = []
        bytes.withUnsafeBytes { all in
            for y in 70..<high - 60 {
                var number = Hasher()
                number.combine(bytes: UnsafeRawBufferPointer(rebasing: all[(y * wide + from) * 4..<(y + 1) * wide * 4]))
                let row = number.finalize()
                if row != out.last { out.append(row) }
            }
        }
        return out
    }
    var (whole, lost, short, wrong) = (0, 0, [UInt64](), [UInt64]())
    for seed in 1...UInt64(walks) {
        let page = page(seed), made = Roll(wide: wide)!
        var dice = Dice(seed &* 77)
        let bars = Int.random(in: 0..<4, using: &dice), hand = Int.random(in: 0..<5, using: &dice), even = [3, 10, 20, 60, 110, 180].randomElement(using: &dice)!, side = bars == 3 ? 160 : 0
        func dress(_ some: inout [UInt8]) {
            func bar(_ x: Range<Int>, _ y: Range<Int>) { paint(&some, wide: wide, x: x, y: y) { x, y in (x / 24 + y / 14) % 4 == 0 && y % 60 > 14 && y % 60 < 46 ? (40, 40, 40) : (215, 215, 215) } }
            if bars == 1 || bars == 2 { bar(0..<wide, 0..<70) }
            if bars == 2 { bar(0..<wide, tall - 60..<tall) }
            if bars == 3 { bar(0..<side, 0..<tall) }
        }
        var did = made.add(page.frame(0, tall, dress)), (at, known, far, calm, back, steps) = (0, 0, 0, 1.0, 0, 0)
        while at + tall < page.high, steps < 300, back <= 20 {
            let step = [even, even, Int.random(in: 1...400, using: &dice), Int.random(in: 1...40, using: &dice), Int.random(in: -120...240, using: &dice)][hand]
            let go = did == .lost ? known - at - (back > 3 ? 60 : 0) : max(1, Int(Double(step) * calm))
            if did == .lost { back += 1; calm = max(0.1, calm * 0.7) }
            at = min(max(0, at + go), page.high - tall)
            steps += 1
            did = made.add(page.frame(at, tall, dress))
            if did != .lost { known = at; far = max(far, at) }
        }
        let got = rows(roll(made), made.high, side), there = rows(page.cut(0, far + tall), far + tall, side)
        if got == there, did != .lost { whole += 1 } else if got.count > there.count + 1 || !zip(got, there).allSatisfy(==) { wrong.append(seed) } else if did == .lost { lost += 1 } else { short.append(seed) }
    }
    check(wrong.isEmpty, "long pages joined wrong: \(wrong)")
    check(short.isEmpty, "rows lost without a word: \(short)")
    check(whole * 2 >= walks, "\(whole) of \(walks) hard pages came out whole, \(lost) said that they are lost")
}

func privateTests() {
    func found(_ line: String) -> [String] { Private.find(line).map { "\($0.kind):\(line[$0.range])" } }
    check(found("Write to alex@example.com or sam.lee+news@mail.example.org.") == ["mail:alex@example.com", "mail:sam.lee+news@mail.example.org"], "\(found("Write to alex@example.com or sam.lee+news@mail.example.org."))")
    check(found("Card 4242 4242 4242 4242 exp 12/28") == ["card:4242 4242 4242 4242"], "a card, not its date: \(found("Card 4242 4242 4242 4242 exp 12/28"))")
    check(found("Order 1234 5678 9012 3456").allSatisfy { !$0.hasPrefix("card") }, "a number that is no card")
    check(found("IBAN DE89 3704 0044 0532 0130 00") == ["bank:DE89 3704 0044 0532 0130 00"], "\(found("IBAN DE89 3704 0044 0532 0130 00"))")
    check(found("Password: hunter2!") == ["key:hunter2!"], "\(found("Password: hunter2!"))")
    check(found("api_key=\"abcd1234efgh\"") == ["key:abcd1234efgh"], "\(found("api_key=\"abcd1234efgh\""))")
    let made = "sk-" + "test" + String(repeating: "a1B2", count: 6)
    check(found("export OPENAI=\(made)") == ["key:\(made)"], "a key by how it begins")
    check(found("postgres://alex:s3cret@db.example.com/app").contains("key:s3cret"), "the password in an address")
    check(found("Authorization: Bearer abcdef123456").contains("key:abcdef123456"), "\(found("Authorization: Bearer abcdef123456"))")
    check(found("Call +1 (555) 010-9999 today") == ["phone:+1 (555) 010-9999"], "\(found("Call +1 (555) 010-9999 today"))")
    check(found("4111 1111 1111 1111 12/27") == ["card:4111 1111 1111 1111"] && found("4111111111111111 123") == ["card:4111111111111111"] && found("John Doe,4111111111111111") == ["card:4111111111111111"], "a card with more numbers beside it: \(found("4111 1111 1111 1111 12/27")) \(found("4111111111111111 123")) \(found("John Doe,4111111111111111"))")
    check(found("\"password\": \"hunter2 and more\", \"user\": \"alex\"") == ["key:hunter2 and more"], "\(found("\"password\": \"hunter2 and more\", \"user\": \"alex\""))")
    check(found("\"client_secret\":\"a1b2c3d4\"") == ["key:a1b2c3d4"] && found("password: Tr0ub4dor,and;3 ok") == ["key:Tr0ub4dor,and;3 ok"], "\(found("password: Tr0ub4dor,and;3 ok"))")
    check(found("Recovery phrase: apple river stone tea") == ["key:apple river stone tea"], "\(found("Recovery phrase: apple river stone tea"))")
    check(found("müller@firma.example") == ["mail:müller@firma.example"], "\(found("müller@firma.example"))")
    check(found("Password: o'Brien2024") == ["key:o'Brien2024"] && found("pwd=ab\"cdEfgh9") == ["key:ab\"cdEfgh9"] && found("DB_PASSWORD=Xy7$'kLm9#qq") == ["key:Xy7$'kLm9#qq"] && found("password: 'a b c d', x") == ["key:a b c d"], "passwords with quotes in them: \(found("Password: o'Brien2024")) \(found("DB_PASSWORD=Xy7$'kLm9#qq"))")
    check(found("SE45 5000 0000 0583 9825 7466 SWIFT") == ["bank:SE45 5000 0000 0583 9825 7466"] && found("SA03 8000 0000 6080 1016 7519 SAR") == ["bank:SA03 8000 0000 6080 1016 7519"] && found("BE68 5390 0754 7034 EUR") == ["bank:BE68 5390 0754 7034"], "a bank account with a word after it: \(found("BE68 5390 0754 7034 EUR"))")
    check(found("Card no.4111 1111 1111 1111") == ["card:4111 1111 1111 1111"] && found("No.4111111111111111") == ["card:4111111111111111"], "\(found("Card no.4111 1111 1111 1111"))")
    // How passwords and keys are written down
    for (line, secret) in [("password: \"correct horse battery\".", "correct horse battery"), ("<input password=\"my long secret\"/>", "my long secret"), ("It is password: \"blue river stone\"!", "blue river stone"),
                           ("<a password='tea and stone'>", "tea and stone"), ("password: \"blue \"river\" stone\" then", "blue \"river\" stone"), ("Password: \"blue river sto", "blue river sto"),
                           ("Your password is: hunter2", "hunter2"), ("password: correct horse", "correct horse"), ("Password: my dog", "my dog"), ("Password: hunter2 for the guests", "hunter2"),
                           ("SECRET_KEY_BASE=a1b2c3d4e5", "a1b2c3d4e5"), ("DB_PASS=Xy7kLm9", "Xy7kLm9"), ("pass=Xy7kLm9", "Xy7kLm9"), ("Authorization: Basic YWxleDpodW50ZXIy", "YWxleDpodW50ZXIy"),
                           ("curl -H \"Authorization: Basic YWxleDpodW50ZXIy\" x", "YWxleDpodW50ZXIy"), ("hook " + "whsec" + "_a1B2c3D4e5F6", "whsec" + "_a1B2c3D4e5F6"), ("Password: hunter2 Username: alex", "hunter2")] {
        check(found(line) == ["key:" + secret], "“\(line)”: \(found(line))")
    }
    let made2 = "T0" + "A1B2/B0C3D4/x9Y8z7W6v5"
    for (line, secret) in [("MYSQL_PWD=Xy7kLm9", "Xy7kLm9"), ("DB_PWD=Xy7kLm9", "Xy7kLm9"), ("APP_KEY=base64:q8Zk9xwUuTq1=", "base64:q8Zk9xwUuTq1="), ("ENCRYPTION_KEY=a1b2c3d4e5f6", "a1b2c3d4e5f6"),
                           ("PRIVATE_KEY=0xa1b2c3d4", "0xa1b2c3d4"), ("\"privateKey\": \"q8Zk9xwU\"", "q8Zk9xwU"), ("AccountKey=q8Zk9xwUuTq1==;", "q8Zk9xwUuTq1==;"),
                           ("tool --password hunter2xyz --all", "hunter2xyz"), ("gh auth login --with-token a1b2c3d4e5", "a1b2c3d4e5"), ("tool --api-key=\"a1b2c3d4\"", "a1b2c3d4"), ("curl -u admin:Sup3rS3cret https://example.com", "Sup3rS3cret"),
                           ("sshpass -p 'Sup3rS3cret' ssh alex@host", "Sup3rS3cret"), ("mysql -u root -pSup3rS3cret app", "Sup3rS3cret"), ("redis://:S3cretPw99@localhost:6379/0", "S3cretPw99"),
                           ("https://hooks.slack.com/services/" + made2, "hooks.slack.com/services/" + made2),
                           // as the reader takes them down
                           ("\"client_secre¿‚: \"tY7uI9oP0a$¿", "tY7uI9oP0a$¿"), ("\"client_secr¿¿ : \"tY7uI90P0¿", "tY7uI90P0¿"), ("\"toke n\": \"a1b2c3d4e5f 6\"", "a1b2c3d4e5f 6"), ("\"apiKey‚¿¿ \"9fJ2kLmN\"", "9fJ2kLmN"), ("\"password\".\"Zx81-spectrum\"", "Zx81-spectrum"), ("key \(made.dropLast(8))·x9 Wx9kL2mN then", "\(made.dropLast(8))·x9 Wx9kL2mN"),
                           ("Authorization: Bearer eyJhbGciOiJI.eyJzdWIi OiIxMjM0NTY3.q8Zk", "eyJhbGciOiJI.eyJzdWIi OiIxMjM0NTY3.q8Zk"),
                           // in other languages
                           ("Passwort: Sommer24", "Sommer24"), ("Mot de passe : Ete2024", "Ete2024"), ("Contraseña: Verano24", "Verano24"), ("Senha: Verao24", "Verao24"), ("Пароль: Leto2024", "Leto2024"),
                           ("密码：xia2024", "xia2024"), ("パスワード: natsu24", "natsu24"), ("पासवर्ड: garmi24", "garmi24"), ("Password：hunter2", "hunter2")] {
        check(found(line) == ["key:" + secret], "“\(line)”: \(found(line))")
    }
    let bot = "7123456789:" + "AAH" + String(repeating: "x9Kq", count: 8)
    for (line, secret) in [("api_key: str = \"9fJ2kd83Lqpz7x\"", "9fJ2kd83Lqpz7x"), ("const password: string = 'hunter22xy';", "hunter22xy"), ("let password: String = \"Sup3rS3cretPw\"", "Sup3rS3cretPw"), ("token: Optional[str] = \"a1b2c3d4\"", "a1b2c3d4"),
                           ("Set-Cookie: sessionid=8a7b6c5d4e; Path=/", "sessionid=8a7b6c5d4e; Path=/"), ("Cookie: session=a1b2c3d4; csrftoken=x9y8", "session=a1b2c3d4; csrftoken=x9y8"), ("id " + "ASIA" + "Q8ZK9XWUUTQ1LMNO", "ASIA" + "Q8ZK9XWUUTQ1LMNO"),
                           ("SG" + ".q8Zk9xwUuTq1LmNo.q8Zk9xwUuTq1LmNoPqRs", "SG" + ".q8Zk9xwUuTq1LmNo.q8Zk9xwUuTq1LmNoPqRs"), ("shp" + "at_a1b2c3d4e5f6a1b2c3d4", "shp" + "at_a1b2c3d4e5f6a1b2c3d4"), (bot, bot),
                           ("&X-Amz-Signature=a1b2c3d4e5f6a7b8&x=1", "a1b2c3d4e5f6a7b8"), ("REDIS_AUTH=Xy7kLm9", "Xy7kLm9"), ("docker login -u alex -p Sup3rS3cret", "Sup3rS3cret"),
                           ("k = os.getenv(\"API_KEY\", \"abc123def456\")", "abc123def456"), ("const k = process.env.API_KEY || \"abc123def456\"", "abc123def456"), ("| Password | hunter22 |", "hunter22"), ("wifi password - hunter22", "hunter22")] {
        check(found(line) == ["key:" + secret], "“\(line)”: \(found(line))")
    }
    for plain in ["API key: see the docs", "Reset your password: click the link below", "const token = getToken();", "1 234 567 890", "Cookie: we use them", "password: string;", "api_key: str"] {
        check(found(plain).isEmpty, "nothing private in “\(plain)”: \(found(plain))")
    }
    check(found("600 123 456") == ["phone:600 123 456"], "a phone number is one still")
    for mail in ["kurt@müller-bau.de", "info@bücher.de", "rené@société.fr", "alex @ example.com", "alex@example .com"] { check(found("To " + mail + " today") == ["mail:" + mail], "“\(mail)”: \(found("To " + mail + " today"))") }
    do {
        func isQuick(_ most: Double, _ words: String, _ work: () -> Void) {                    // the processor's time: other work on this Mac doesn't count
            let began = clock()
            work()
            let took = Double(clock() - began) / Double(CLOCKS_PER_SEC)
            check(took < most, "\(words) took \(took) s")
        }
        isQuick(1, "forty rows of a table") {
            for n in 0..<40 {
                let row = (0..<40).map { String(10 + ($0 * 7 + n) % 90) }.joined(separator: " ")
                check(found(row).allSatisfy { !$0.hasPrefix("phone") }, "no phone number in a row of a table: \(found(row))")
            }
        }
        for from in 0..<40 {
            let left = String(repeating: "1 0 ", count: from), right = String(repeating: " 1 0", count: 40 - from)
            for phone in ["+34 600 123 456", "6001234567"] {
                check(found(left + phone + right).contains { $0.contains(phone.replacingOccurrences(of: "+", with: "")) }, "\(phone) after \(from) in a row of digits: \(found(left + phone + right))")
            }
        }
        isQuick(6, "five very long lines") {
            for piece in ["a", "a.a.", "1 1 1 ", "q8Zk+/9x", "password: "] { _ = Private.find(String(String(repeating: piece, count: 20_000 / piece.count + 1).prefix(20_000))) }
        }
        let far = String(repeating: "word ", count: 500) + "password: hunter2 " + String(repeating: "word ", count: 500) + made + String(repeating: "aB3", count: 600)
        let keys = found(far)
        check(keys.count == 2 && keys.first?.hasPrefix("key:hunter2") == true && keys.last?.count == made.count + 1804, "both are found in a very long line, whole: \(keys.map(\.count))")
    }
    for plain in ["Thanks @john. See you", "Let's meet @ 5pm. Bring tea", "icon@2x.png", "timestamp 1735200000", "token = await getToken()", "PWD=/opt/work", "\"password\",\"email\",\"name\"", "npm install --save-dev tool", "ls -u name", "the key to it"] {
        check(found(plain).isEmpty, "nothing private in “\(plain)”: \(found(plain))")
    }
    for plain in ["apiKey: process.env.API_KEY", "token: TokenType,", "max_token: 4096", "token_count = 4096", "password_length: 12", "10 000 000", "1920 x 1080 2560 1440", "Password: Minimum 8 characters",
                  "Password: At least 8 characters", "Password must be at least 8 characters", "PASS: test_login", "Your password is about to expire", "Your password is too short", "api_key: ${API_KEY}", "The pin is on the map"] {
        check(found(plain).isEmpty, "nothing private in “\(plain)”: \(found(plain))")
    }
    check(Private.isSecret(code: "otpauth://totp/Acme:alex?secret=JBSWY3DPEHPK3PXP") && Private.isSecret(code: "WIFI:T:WPA;S:Acme;P:secret;;") && !Private.isSecret(code: "https://example.com"), "codes that open something")
    // A key over many lines
    func line(_ words: String, _ y: Int) -> [Read.Line] { [Read.Line(words: words, box: CGRect(x: 10, y: y, width: 300, height: 20)) { _ in nil }] }
    let key = [line("Notes", 0), line("-----BEGIN RSA PRIVATE KEY-----", 30), line("MIIEowIBAAKCAQEA7bq", 60), line("q8Zk+/9xwUuTq1", 90), line("-----END RSA PRIVATE KEY-----", 120), line("More notes", 150)]
    check(Set(Read.hide(key).map { Int($0.box.midY) }) == [40, 70, 100, 130], "all of its lines: \(Read.hide(key).map { Int($0.box.midY) })")
    check(Set(Read.hide(Array(key[0...2]) + [key[5]]).map { Int($0.box.midY) }) == [40, 70], "also when its end isn't in the picture")
    let gaps = [line("-----BEGIN PRIVATE KEY-----", 0), line("MIIEvQIBADANBgkqhkiG9w0BAQEFAASC", 30), line("BKcwggSjAgEAAoIBAQC7VJTUt9Us8cKj", 120), line("-----END PRIVATE KEY-----", 150), line("after it", 300)]
    for y in stride(from: 10, through: 160, by: 30) { check(Read.hide(gaps).contains { $0.box.minY <= CGFloat(y) && $0.box.maxY >= CGFloat(y) && $0.box.width > 200 }, "lines of a key that weren't read are hidden too: \(y)") }
    check(!Read.hide(gaps).contains { $0.box.maxY > 200 }, "and nothing after it")
    // A key that goes on in the next line, a label and what is beside it
    let on = [line("OPENAI_API_KEY=" + made + "Qw8rTy7u", 0), line("Io9pAs8dFg7hJk6l", 30), line("Zx5cVb4n", 60), line("MODEL=small", 90), line("done", 120)]
    check(Set(Read.hide(on).map { Int($0.box.midY) }) == [10, 40, 70], "a key over three lines: \(Read.hide(on).map { Int($0.box.midY) })")
    let short = [line("api_key=" + made, 0), line("Then restart", 30), line("version2", 60)]
    check(Set(Read.hide(short).map { Int($0.box.midY) }) == [10], "what comes after a key and isn't one: \(Read.hide(short).map { Int($0.box.midY) })")
    func at(_ words: String, _ x: Int, _ y: Int) -> Read.Line { Read.Line(words: words, box: CGRect(x: x, y: y, width: words.count * 10, height: 20)) { _ in nil } }
    check(Read.hide([[at("Password", 10, 0), at("hunter22", 300, 0)]]).map { Int($0.box.minX) / 100 } == [2], "a label and what is beside it: \(Read.hide([[at("Password", 10, 0), at("hunter22", 300, 0)]]))")
    for (left, right) in [("Forgot password", "Create account"), ("Password", "Billing"), ("Change password", "Privacy settings"), ("API key", "Webhooks"), ("Personal access token", "Expires Friday"), ("Password", "Two-factor"), ("Access token", "JavaScript"), ("API key", "12/26/2026"), ("password", "string"), ("password", "required")] {
        check(Read.hide([[at(left, 10, 0), at(right, 400, 0)]]).isEmpty, "nothing private in “\(left)” and “\(right)” beside it: \(Read.hide([[at(left, 10, 0), at(right, 400, 0)]]))")
    }
    for (left, right) in [("PIN", "4821"), ("Password", "correct_horse"), ("API key", "9fJ2kd83Lqpz7x"), ("Password", "QwErTyUiOp"), ("Password", "sunshine"), ("API key", "abcdefghijklmnop"), ("CVV", "123")] {
        check(Read.hide([[at(left, 10, 0), at(right, 400, 0)]]).count == 1, "“\(right)” beside “\(left)” is private")
    }
    // Two columns are read one after the other, a table from left to right
    let columns = (0..<4).flatMap { [at("the city council met on day \($0)", 10, $0 * 30), at("in other news, the library \($0)", 500, $0 * 30 + ($0 % 2) * 3)] }
    let news = Read.inOrder([at("Head line over both of the columns of this page, very long indeed and more", 10, -40)] + columns).map { $0.map(\.words).joined() }
    check(news.count == 9 && news[1].hasSuffix("day 0") && news[4].hasSuffix("day 3") && news[5].hasSuffix("library 0"), "two columns: \(news)")
    // …also when their lines aren't level, or in a script without capitals or gaps
    let left = ["the council met on Tuesday to talk", "about the new bridge over the river", "which has been closed since spring", "and will open again when the work"]
    let right = ["in other news, the library has more", "books than ever before, and people", "come from all over the county to see", "what is new there, most of them with"]
    let japanese = (["市議会は火曜日、新しい橋について話", "し合いました川の上の橋は春から閉鎖", "されていますが両側の工事が終わり次", "第また開通する予定だと伝えられてい"], ["図書館には、これまでより多くの本が", "り県内の各地から人々が新しいものを", "見に訪れていますその多くは子どもた", "ちや友人と一緒に来ているということ"])
    func set(_ words: String, _ x: Int, _ y: Int) -> Read.Line {                       // as wide as it is drawn
        let wide = (words as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: 16)]).width
        return Read.Line(words: words, box: CGRect(x: CGFloat(x), y: CGFloat(y), width: wide, height: 20)) { _ in nil }
    }
    // (with a new paragraph and a short last line; and one that has no commas at all)
    let paragraphs = (["市議会は火曜日、新しい橋について話", "し合いました。", "川の上の橋は春から閉鎖されています", "が、両側の工事が終わり次第また開通", "する予定です。"], ["図書館には、これまでより多くの本が", "あり、県内の各地から人々が新しいも", "のを見に訪れています。", "その多くは子どもたちや友人と一緒に", "来ています。"])
    let korean = (["시의회는 화요일에 모여, 강 위에 놓인", "새 다리에 대해 이야기했습니다. 봄부터", "닫혀 있는 다리는 양쪽 공사가 끝나면", "다시 열릴 예정이라고 전해졌습니다"], ["도서관에는 그 어느 때보다 많은 책이", "있으며, 도 곳곳에서 사람들이 새로운", "것을 보러 찾아옵니다 대부분은 아이나", "친구들과 함께 오는 사람들이라고 합니다"])
    let headed = ["新桥工程时间表公布", "市议会星期二开会，讨论河上新桥的事", "情。旧桥从春天起就关闭了，两岸的工", "程结束以后，新桥会重新开放给所有的", "行人和车辆使用，时间还没有最后决定"]
    let beside = ["道，市政府回应说下个月之前会公布研", "究的结果，图书馆的书也比以前更多了", "各地的人都来看那里有什么新的东西，", "大多数人带着孩子和朋友一起来，周末", "的时候人最多，所以最好早一点到那里"]
    let thai = (["สภาเมืองประชุมกันเมื่อวันอังคาร", "เรื่องสะพานใหม่ข้ามแม่น้ำที่ปิด", "มาตั้งแต่ฤดูใบไม้ผลิและจะเปิด", "อีกครั้งเมื่องานทั้งสองฝั่งเสร็จ"], ["ห้องสมุดมีหนังสือมากกว่าที่เคย", "และผู้คนมาจากทั่วทั้งจังหวัดเพื่อ", "ดูสิ่งใหม่ที่นั่นส่วนใหญ่มากับ", "ลูกหลานและเพื่อนของพวกเขา"])
    for (one, other, lower) in [(left, right, 0), (left, right, 14), (left, right, -11), (japanese.0, japanese.1, 0), (paragraphs.0, paragraphs.1, 0), (korean.0, korean.1, 0), (thai.0, thai.1, 0), (headed, beside, 0)] {
        let read = Read.inOrder(one.indices.flatMap { [set(one[$0], 10, 100 + $0 * 30), set(other[$0], 600, 100 + $0 * 30 + lower)] }).map { $0.map(\.words).joined(separator: " | ") }
        check(read == one + other, "columns, \(lower) lower: \(read)")
    }
    for (one, other) in [(["通知メールの受信設定", "表示する言語の選択", "保存先フォルダの指定", "自動更新の時間帯"], ["重要なお知らせだけを受け取る", "日本語とほかの三つから選ぶ", "書類の中に新しく作って入れる", "夜の間に行うように決めておく"]),
                         (["หูฟังไร้สายตัดเสียงรบกวน", "ลำโพงพกพากันน้ำ", "สายชาร์จแบบถัก", "ขาตั้งโทรศัพท์"], ["ราคาหนึ่งพันสองร้อยบาท", "ราคาเก้าร้อยบาท", "ราคาสองร้อยห้าสิบบาท", "ราคาร้อยบาทถ้วน"]),
                         (["版本 2.0 的全部新功能", "自动保存所有的文件", "夜间模式，按时间开关", "支持更多的语言和地区"], ["全部重新设计，更快也更简单", "每隔五分钟，不用再动手", "可以自己选择时间", "包括十二种新的语言，还会增加"])] {
        let read = Read.inOrder((0..<4).flatMap { [set(one[$0], 10, $0 * 34), set(other[$0], 500, $0 * 34)] })
        check(read.count == 4 && read.allSatisfy { $0.count == 2 }, "a table without capitals stays one: \(read.count)")
    }
    let quick = ["hey are you coming to the thing", "yes i think so around eight maybe", "ok i will bring some food then", "sounds good what do you need me", "just bring yourself and the dog", "haha ok he will love that very much"]
    let quickly = Read.inOrder(quick.enumerated().map { at($1, $0 % 2 == 0 ? 30 : 500, $0 * 50) }).map { $0.map(\.words).joined() }
    check(quickly == quick, "a chat without capitals: \(quickly)")
    let cells = Read.inOrder((0..<4).flatMap { [at("Alex \($0)", 10, $0 * 30), at("paid \($0)", 300, $0 * 30)] })
    check(cells.count == 4 && cells[0].count == 2, "a table stays one")
    check(Read.latin("АРІ key: 9fJ2") == "API key: 9fJ2" && Read.latin("Раѕѕ: hunter22") == "Pass: hunter22" && Read.latin("Run the саѕе now") == "Run the case now" && Read.latin("АРІ key").count == 7, "letters that only look Latin become so")
    for words in ["Москва and London", "СОН", "iPhone с 5G", "sugar — сахар", "chaos (хаос)", "Plan а", "Tea at seven", "мир, peace"] { check(Read.latin(words) == words, "“\(words)” stays as it is") }
    // What belongs together stays so: who said what and when, an option and what it does, code and its comment
    let chat = [("Are we still on for Friday then?", 30), ("Yes, at seven, I have booked it", 700), ("Which place did you pick this time?", 30), ("the small one near the station", 700), ("Great, I will bring Sam too", 30), ("perfect, see you both there", 700)]
    let talk = Read.inOrder(chat.enumerated().map { at($1.0, $1.1, $0 * 60) }).map { $0.map(\.words).joined() }
    check(talk == chat.map(\.0), "a chat stays in its order: \(talk)")
    for (left, right) in [(["--output-directory PATH", "--include-hidden FILES", "--maximum-size BYTES", "--follow-links ALWAYS"], ["where the finished files are put", "also take what begins with a dot", "leave out what is bigger than this", "go where a link points to as well"]),
                          (["let total = prices.reduce(0, +)", "let tax = total * rate / 100", "let due = total + tax - paid", "print(formatter.string(due))"], ["// everything in the basket", "// what the state wants of it", "// still to be paid by them", "// as money of the country"]),
                          (["total = sum(prices.values())", "tax = total * rate / 100 + fee", "due = total + tax - paid_before", "show(formatter.string(due))"], ["# everything in the basket", "# what the state wants of it", "# still to be paid by them", "# as money of the country"])] {
        let read = Read.inOrder(zip(left, right).enumerated().flatMap { [at($1.0, 10, $0 * 30), at($1.1, 500, $0 * 30)] })
        check(read.count == 4 && read.allSatisfy { $0.count == 2 }, "row by row: \(read.map { $0.map(\.words).joined(separator: " | ") })")
    }
    // Letters that were misread, numbers of lines, a list beside it
    let odd = [line("-----BEGIN PRIVATE KEY-----", 0), line("2 MIIEØwIBAAKCAQEA7bq", 30), line("notes.txt  q8Zk+/9xwХuTqа1", 60), line("a b", 90), line("-----END PRIVATE KEY-----", 120), line("After it", 150)]
    check(Set(Read.hide(odd).map { Int($0.box.midY) }) == [10, 40, 70, 100, 130], "whatever the reader made of it: \(Read.hide(odd).map { Int($0.box.midY) })")
    let prose = [line("It starts with BEGIN PRIVATE KEY and then", 0), line("come the letters of the key", 30), line("which nobody should see", 60), line("so take care of it", 90)]
    check(Set(Read.hide(prose).map { Int($0.box.midY) }) == [10], "a text about keys isn't one: \(Read.hide(prose).map { Int($0.box.midY) })")
    for plain in ["Password required", "Forgot password?", "2026-12-26 14:03:05", "Version 12.4.1003", "Total: 1,234,567.89", "Password: ••••••••", "Meeting at 10:30, room 204", "12/26/2026", "The secret is out", "Token: required", ""] {
        check(found(plain).isEmpty, "nothing private in “\(plain)”: \(found(plain))")
    }
}
