// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit

// --- fingers

/// A finger that goes from one place to another, as pictures 8 ms apart.
private struct Hand {
    var strokes: Strokes
    var now = 100.0, id = 1
    var events: [Strokes.Event] = []
    var last = (0.0, 0.0)

    init(slides: Set<Place> = Set(Place.edges), corners: Set<Place> = Set(Place.corners)) {
        strokes = Strokes()
        (strokes.slides, strokes.corners) = (slides, corners)
    }
    mutating func see(_ fingers: [Finger], typed: Bool = false, pressed: Bool = false) {
        now += 0.008
        events += strokes.see(fingers, at: now, typed: { typed }, pressed: { pressed })
    }
    mutating func go(_ from: (Double, Double), _ to: (Double, Double), seconds: Double = 0.3, wide: Double = 7, with other: (Double, Double)? = nil, typed: Bool = false, pressed: Bool = false, lift: Bool = true) {
        id += 1
        path(from, to, seconds, wide, other, typed, pressed)
        if lift { see([]) }
    }
    /// The same finger goes on from where it is.
    mutating func on(_ to: (Double, Double), typed: Bool = false, pressed: Bool = false) {
        path(last, to, 0.3, 7, nil, typed, pressed)
        see([])
    }
    private mutating func path(_ from: (Double, Double), _ to: (Double, Double), _ seconds: Double, _ wide: Double, _ other: (Double, Double)?, _ typed: Bool, _ pressed: Bool) {
        last = to
        let steps = max(2, Int(seconds / 0.008))
        for n in 0..<steps {
            let part = Double(n) / Double(steps - 1)
            var all = [Finger(id: id, x: from.0 + (to.0 - from.0) * part, y: from.1 + (to.1 - from.1) * part, wide: wide)]
            if let other { all.append(Finger(id: id + 500, x: other.0, y: other.1)) }
            see(all, typed: typed, pressed: pressed)
        }
    }
    mutating func tap(_ at: (Double, Double), seconds: Double = 0.07, pressed: Bool = false) { go(at, at, seconds: seconds, pressed: pressed) }
    mutating func rest(_ seconds: Double) { now += seconds }
    mutating func take() -> [Strokes.Event] { defer { events = [] }; return events }
}
private func began(_ all: [Strokes.Event]) -> [Place] { all.compactMap { if case .began(let place) = $0 { return place } else { return nil } } }
private func gone(_ all: [Strokes.Event]) -> Double { all.reversed().lazy.compactMap { if case .moved(_, let mm) = $0 { return mm } else { return nil } }.first ?? 0 }
private func twices(_ all: [Strokes.Event]) -> [Place] { all.compactMap { if case .twice(let place) = $0 { return place } else { return nil } } }

func strokeTests() {
    var hand = Hand()
    let ways: [(Place, (Double, Double), (Double, Double), Double)] = [
        (.right, (139, 20), (139, 70), 1), (.right, (139, 70), (139, 20), -1), (.left, (3, 20), (3, 70), 1),
        (.bottom, (30, 3), (110, 3), 1), (.top, (110, 82), (30, 82), -1)]
    for (place, from, to, sign) in ways {
        hand.go(from, to)
        let all = hand.take()
        check(began(all) == [place], "\(place): \(all.prefix(3))")
        check(gone(all) * sign > 40, "\(place) goes the right way: \(gone(all))")
        check(all.last == .ended(place), "\(place) ends")
    }
    // from end to end is the whole range
    hand.go((139, 4), (139, 81))
    var all = hand.take()
    check(gone(all) / hand.strokes.span(.right) >= 1, "bottom to top is everything: \(gone(all)) of \(hand.strokes.span(.right))")

    for (what, from, to) in [("in the middle", (70.0, 20.0), (70.0, 70.0)), ("across the edge", (139, 40), (60, 40)), ("into the edge", (100, 40), (139, 42)), ("aslant", (139, 20), (110, 55))] {
        hand.go(from, to)
        all = hand.take()
        check(began(all).isEmpty, "\(what) is only pointing: \(all.prefix(3))")
    }
    hand.go((139, 20), (139, 70), with: (80, 40))
    check(hand.take().isEmpty, "two fingers scroll")
    hand.go((139, 20), (139, 40), lift: false)
    hand.see([Finger(id: hand.id, x: 139, y: 41), Finger(id: 900, x: 70, y: 40)])
    all = hand.take()
    check(all.last == .ended(.right), "a second finger ends the slide")
    hand.see([Finger(id: hand.id, x: 139, y: 60)])
    hand.see([])
    check(hand.take().isEmpty, "and nothing begins until all are up")
    hand.go((139, 20), (139, 70), wide: 16)
    check(hand.take() == [.ignored(.right, .palm)], "a palm")
    hand.go((139, 20), (139, 70), typed: true)
    check(hand.take() == [.ignored(.right, .typing)], "right after typing")
    hand.go((139, 20), (139, 70), pressed: true)
    check(began(hand.take()).isEmpty, "pressed down: a drag")
    hand.go((70, 3), (70.5, 3), seconds: 0.9, lift: false)
    hand.see([Finger(id: hand.id, x: 100, y: 3)])
    hand.see([])
    check(began(hand.take()).isEmpty, "a thumb that rests is not a slide")
    var few = Hand(slides: [.right], corners: [])
    few.go((30, 3), (110, 3))
    few.tap((5, 80)); few.rest(0.05); few.tap((5, 80))
    check(few.take().isEmpty, "places that do nothing stay macOS's")
    few.go((139, 20), (139, 60), lift: false)
    _ = few.take()
    check(few.strokes.stop() == [.ended(.right)], "switched off in the middle: it ends")
    check(few.strokes.stop().isEmpty, "once")

    // first a rest, then the slide
    for (hold, waits) in [(0.3, 0.4), (0.5, 0.6), (1.0, 1.15)] {
        var calm = Hand()
        calm.strokes.hold = hold
        for (place, from, to, sign) in ways {
            calm.go(from, to)
            check(calm.take().filter { $0 != .landed(.topRight) }.isEmpty, "\(hold): a finger that moves at once on the \(place) edge does nothing")
            calm.go(from, (from.0 + (to.0 - from.0) * 0.012, from.1 + (to.1 - from.1) * 0.012), seconds: waits, lift: false)
            check(calm.take().filter { $0 != .landed(.topRight) } == [.ready(place)], "\(hold): rested on the \(place) edge")
            calm.on(to)
            let all = calm.take()
            check(began(all) == [place] && gone(all) * sign > 38 && all.last == .ended(place), "\(hold): then it slides: \(all.prefix(2))")
        }
        calm.go((139, 20), (139, 20.4), seconds: hold * 0.7, lift: false)
        calm.on((139, 70))
        check(calm.take().isEmpty, "\(hold): too short a rest")
        calm.go((139, 20), (139, 24), seconds: waits, lift: false)
        calm.on((139, 70))
        check(calm.take().isEmpty, "\(hold): creeping is no rest")
        calm.go((139, 20), (139, 20.2), seconds: waits, lift: false)
        calm.see([Finger(id: calm.id, x: 139, y: 20.2), Finger(id: 900, x: 70, y: 40)])
        calm.on((139, 70))
        check(calm.take() == [.ready(.right), .missed(.right)], "\(hold): a second finger comes: it scrolls")
        calm.go((139, 20), (139, 20.2), seconds: waits + 1.1, lift: false)
        calm.on((139, 70))
        check(calm.take() == [.ready(.right), .missed(.right)], "\(hold): a thumb that goes on lying there")
        calm.go((60, 3), (60, 3.2), seconds: waits + 1.1, lift: false)
        calm.on((110, 3))
        check(calm.take() == [.ready(.bottom), .missed(.bottom)], "\(hold): the same at the bottom, where thumbs lie")
        calm.go((139, 20), (139, 20.2), seconds: waits + 0.6, lift: false)
        calm.on((139, 70))
        check(began(calm.take()) == [.right], "\(hold): a longer rest may still slide")
        calm.go((139, 20), (139, 20.2), seconds: waits)
        check(calm.take() == [.ready(.right), .missed(.right)], "\(hold): rested and lifted: it is over")
        calm.go((139, 20), (139, 20.2), seconds: waits, lift: false)
        calm.rest(1.5)
        calm.go((60, 40), (60, 40))
        check(calm.take() == [.ready(.right), .missed(.right)], "\(hold): the trackpad said nothing when it was lifted")
        calm.go((139, 20), (139, 20.2), seconds: waits, lift: false)
        calm.on((100, 30))
        check(calm.take() == [.ready(.right), .missed(.right)], "\(hold): away from the edge: it points")
        calm.go((139, 20), (139, 20.2), seconds: waits, typed: true)
        check(calm.take() == [.ignored(.right, .typing)], "\(hold): the hand that types")
        calm.go((139, 20), (139, 20.2), seconds: waits, lift: false)
        calm.on((139, 70), typed: true)
        check(calm.take() == [.ready(.right), .ignored(.right, .typing)], "\(hold): typing began meanwhile")
        calm.go((139, 20), (139, 20.2), seconds: waits, pressed: true, lift: false)
        calm.on((139, 70), pressed: true)
        check(began(calm.take()).isEmpty, "\(hold): pressed down: a drag")
        calm.tap((136, 79)); calm.rest(0.12); calm.tap((136, 79))
        check(twices(calm.take()) == [.topRight], "\(hold): two taps in a corner are as they were")
    }

    // taps
    let corners: [(Place, (Double, Double))] = [(.topLeft, (6, 79)), (.topRight, (136, 79)), (.bottomLeft, (6, 6)), (.bottomRight, (136, 6))]
    for (place, at) in corners {
        hand.tap(at); hand.rest(0.12); hand.tap(at)
        let all = hand.take()
        check(twices(all) == [place] && all.first == .landed(place), "\(place) twice: \(all)")
        hand.rest(1)
    }
    hand.tap((6, 79)); hand.rest(0.6); hand.tap((6, 79))
    check(twices(hand.take()).isEmpty, "too slow is two single taps")
    hand.rest(1)
    hand.tap((6, 79)); hand.rest(0.1); hand.tap((136, 79))
    check(twices(hand.take()).isEmpty, "two corners are not one")
    hand.rest(1)
    hand.tap((6, 79)); hand.rest(0.1); hand.tap((70, 40)); hand.rest(0.1); hand.tap((6, 79))
    check(twices(hand.take()).isEmpty, "a tap elsewhere in between")
    hand.rest(1)
    for _ in 0..<3 { hand.tap((6, 79)); hand.rest(0.1) }
    check(twices(hand.take()).count == 1, "three taps are one time two")
    hand.rest(1)
    hand.tap((6, 79), seconds: 0.4); hand.rest(0.1); hand.tap((6, 79))
    check(twices(hand.take()).isEmpty, "a long touch is no tap")
    hand.rest(1)
    hand.tap((136, 6), pressed: true); hand.rest(0.1); hand.tap((136, 6), pressed: true)
    check(twices(hand.take()).isEmpty, "a double-click pressed down in the corner stays a double-click")
    hand.rest(1)
    hand.go((139, 80), (139, 20))
    check(began(hand.take()) == [.right], "a slide can begin in a corner")
}

func clickTests() {
    var lost = Hand()
    lost.go((139, 20), (139, 50), lift: false)
    check(began(lost.take()) == [.right], "a slide")
    check(lost.strokes.wake(lost.now + 0.5).isEmpty, "a pause is not the end")
    check(lost.strokes.wake(lost.now + 1.5) == [.ended(.right)], "nobody said that it ended: it does when the next finger comes")

    var clicks = Clicks()
    func click(_ touching: Bool = false) -> [Clicks.Say] { [clicks.button(true, touching: touching), clicks.button(false, touching: touching)] }
    check(click() == [.pass, .pass], "nothing going on: every click goes through")
    clicks.landed()
    check(click() == [.keep, .keep], "a tap's click waits")
    check(clicks.end(), "no second tap: it is given back")
    check(!clicks.open && click() == [.pass, .pass], "and it is over")
    clicks.landed()
    _ = click()
    clicks.landed(); clicks.twice()
    check(click() == [.swallow, .swallow], "the second one never comes through")
    check(!clicks.end(), "two taps: nothing is given back")
    clicks.landed()
    check(click(true) == [.pass, .pass], "pressed down with the finger on it: a real click")
    check(!clicks.end(), "and nothing was held")
    clicks.landed()
    _ = clicks.button(true, touching: false)
    clicks.twice()
    check(clicks.button(false, touching: false) == .swallow, "down before, up after: both are dropped")

    clicks = Clicks()
    clicks.landed(); _ = click(); clicks.landed(); clicks.twice(); _ = click()
    check(!clicks.open && click() == [.pass, .pass], "both clicks of two taps came: a tap elsewhere right after clicks at once")
    clicks.landed(); _ = click(); clicks.landed(); clicks.twice()
    _ = clicks.button(true, touching: false)
    clicks.landed()
    check(clicks.button(false, touching: false) == .swallow, "a third tap comes: the second one's end is still dropped")
    check(click() == [.keep, .keep] && clicks.end(), "and the third is given back")
    check(Hold.keeps(touching: true, for: 5) && !Hold.keeps(touching: false, for: 1) && !Hold.keeps(touching: true, for: Hold.most + 1), "the pointer waits while a finger pauses, but not for ever")
}

/// macOS tells a listener that it was switched off, also when it did that itself.
@MainActor
func restTests() {
    var on = false, news = 0
    let hold = Hold(pretend: { on = $0; if !$0 { news += 1 } })
    func hear(_ kind: CGEventType = .tapDisabledByUserInput) -> Int {
        var heard = 0
        while news > 0, heard < 50 { news -= 1; heard += 1; _ = hold.saw(kind, CGEvent(source: nil)!) }
        return heard
    }
    hold.landed()
    check(on, "a finger in a corner: clicks are looked at")
    hold.other()
    check(!on && hear() == 1 && !on, "and then no more: told once that it is off, it stays at rest")
    hold.landed()
    (on, news) = (false, 1)
    check(hear(.tapDisabledByTimeout) == 1 && on, "macOS switched it off in the middle: on again")
    hold.landed(); hold.twice()
    hold.stop()
    check(!on && hear() == 1 && !on, "at rest after two taps, too")
}

// --- what it does

private let safari = Deed.Browser(id: "com.apple.Safari", name: "Safari"), gone = Deed.Browser(id: "com.example.gone", name: "Gone")

@MainActor
func planTests() {
    var plan = Plan()
    check(plan.glide(.right) == .volume && plan.glide(.bottom) == .brightness && plan.glide(.left) == .nothing, "to begin with")
    check(plan.slides == [.right, .bottom] && plan.corners == [.topRight] && plan.wantsKnocks, "what listens")
    for place in Place.frame { plan.set(place, .twice, .nothing) }
    check(!plan.wantsKnocks, "no taps wanted: the sensor stays off")
    plan.set(.frameLeft, .once, Deed(.app))
    check(!plan.wantsKnocks && !plan.does(.frameLeft), "an app that isn't chosen yet does nothing")
    plan.set(.frameLeft, .once, Deed(.app, "/Applications/Safari.app", name: "Safari"))
    check(plan.wantsKnocks && plan.taps(.once) == [.frameLeft] && plan.taps(.twice).isEmpty && plan.deed(.frameLeft, .once).words == "Safari", "chosen")
    let file = FileManager.default.temporaryDirectory.appendingPathComponent("touch-\(UUID().uuidString).json")
    defer { try? FileManager.default.removeItem(at: file) }
    try? plan.write(file)
    check(Plan.read(file) == plan, "read as written")
    try? Data(#"{"glides":{"right":"warp"},"deeds":{"topLeft.twice":{"kind":"fly","value":"x"},"topRight.twice":{"kind":"mute"}}}"#.utf8).write(to: file)
    let newer = Plan.read(file)
    check(newer.glide(.right) == .nothing && !newer.deed(.topLeft, .twice).isReady && newer.deed(.topRight, .twice).kind == .mute, "what a newer version knows does nothing here, the rest stays")
    try? newer.write(file)
    check((try? String(contentsOf: file, encoding: .utf8))?.contains("\"fly\"") == true, "and is still there when something else is changed")
    try? Data(#"{"glides":{"right":5,"left":"volume"},"deeds":{"topLeft.twice":{"kind":"page","value":5},"topRight.twice":{"kind":"page","value":"example.com"}}}"#.utf8).write(to: file)
    let odd = Plan.read(file)
    check(odd.glide(.left) == .volume && odd.deed(.topRight, .twice).value == "example.com" && !odd.deed(.topLeft, .twice).isReady, "one thing that makes no sense doesn't take the others with it")
    try? Data(#"{"deeds":{"topLeft.twice":{"kind":"mute"}}}"#.utf8).write(to: file)
    check(Plan.read(file).deed(.topLeft, .twice).kind == .mute && Plan.read(file).glide(.right) == .volume, "a part is missing: as at the start, the rest stays")
    try? Data("oh".utf8).write(to: file)
    let aside = file.appendingPathExtension("broken")
    defer { try? FileManager.default.removeItem(at: aside) }
    check(Plan.read(file) == Plan() && (try? Data(contentsOf: aside)) == Data("oh".utf8), "a broken file: as at the start, and it is put aside")

    for (typed, wanted) in [("example.com", "https://example.com"), (" https://example.com/a?b=1 ", "https://example.com/a?b=1"), ("http://localhost:3000", "http://localhost:3000")] {
        check(Deed.address(typed)?.absoluteString == wanted, "\(typed): \(String(describing: Deed.address(typed)))")
    }
    for typed in ["", "hello", "javascript://x.y", "file:///etc/passwd", "ssh://example.com", "two words.com", "x-apple.systempreferences:com.apple"] { check(Deed.address(typed) == nil, "not a page: \(typed)") }
    check(Pages.start(URL(string: "https://example.com/")!) == "https://example.com", "how its tab begins")
    check(Pages.script("com.google.Chrome")?.contains("active tab index") == true && Pages.script("com.apple.Safari")?.contains("current tab") == true && Pages.script("org.mozilla.firefox") == nil, "browsers with tabs that can be asked")
    let list = Pages.browsers()
    check(list.contains(safari) && Set(list.map(\.id)).count == list.count, "the browsers here: \(list.map(\.name))")
    check(!list.contains { ["com.googlecode.iterm2", "com.google.chrome.for.testing"].contains($0.id) }, "and nothing else")
    for place in ["/home/.Trash/Safari.app", "/home/Library/Caches/tool/Chrome.app", "/home/.cache/tool/Chrome.app", "/home/site/node_modules/tool/Chrome.app"] { check(Pages.hidden(URL(fileURLWithPath: place)), "not one of yours: \(place)") }
    check(!Pages.hidden(URL(fileURLWithPath: "/Applications/Brave Browser.app")) && !Pages.hidden(URL(fileURLWithPath: "/home/Applications/Firefox.app")), "yours")
    check(Pages.finds(safari) && !Pages.finds(Deed.Browser(id: "org.mozilla.firefox", name: "Firefox")), "which can be asked for their tabs")
    var said = ""
    Doing.run(Deed(.page, "example.com", name: "example.com", browser: gone)) { said = $0 }
    check(said == "Gone isn't on this Mac any more", "only in a browser that is gone: it opens in no other one, and says so")
    let page = Deed(.page, "example.com", name: "example.com", browser: safari)
    check(page.words == "example.com in Safari" && Deed(.page, "example.com", name: "example.com").words == "example.com" && page.isReady, "in words")
    plan.set(.topLeft, .twice, page)
    try? plan.write(file)
    check(Plan.read(file).deed(.topLeft, .twice) == page, "the browser is kept")
    try? Data(#"{"deeds":{"topLeft.twice":{"kind":"page","value":"example.com","name":"example.com"}}}"#.utf8).write(to: file)
    check(Plan.read(file).deed(.topLeft, .twice) == Deed(.page, "example.com", name: "example.com"), "one from before: the usual browser")
    for odd in [#"{"id":5}"#, #""com.brave.Browser""#, "{}", "[]"] {
        try? Data(#"{"deeds":{"topLeft.twice":{"kind":"page","value":"example.com","name":"example.com","browser":\#(odd)}}}"#.utf8).write(to: file)
        let read = Plan.read(file).deed(.topLeft, .twice)
        check(read.value == "example.com" && read.browser.map { Pages.place($0) == nil } == true, "a browser that can't be read, \(odd): the page stays, and doesn't open in another one: \(read)")
    }
    try? Data(#"{"deeds":{"topLeft.twice":{"kind":"page","value":"example.com","browser":null},"topRight.twice":{"kind":"page","value":"example.com","browser":{"id":"com.apple.Safari"}}}}"#.utf8).write(to: file)
    check(Plan.read(file).deed(.topLeft, .twice).browser == nil && Plan.read(file).deed(.topRight, .twice).browser?.id == safari.id, "none, and one without a name")

    check(Keys("19:1179648")?.value == "19:1179648" && Keys("999:0") == nil && Keys("x") == nil && Keys("") == nil, "keys")
    check(Keys("19:\(UInt.max)").map { NSEvent.ModifierFlags(rawValue: $0.flags) } == [.control, .option, .shift, .command, .function], "only real modifiers")
    for kind in Deed.Kind.allCases { check(NSImage(systemSymbolName: kind.symbol, accessibilityDescription: nil) != nil, "a sign for \(kind)") }
    for glide in Glide.allCases { check(NSImage(systemSymbolName: glide.symbol, accessibilityDescription: nil) != nil, "a sign for \(glide)") }
}

// --- knocks, on a MacBook made of numbers: a lid that swings, a base that rocks, each with its own rhythm

private struct Dice {
    var state: UInt64
    init(_ seed: UInt64) { state = seed &* 0x9E3779B97F4A7C15 | 1 }
    mutating func one() -> Double { state ^= state << 13; state ^= state >> 7; state ^= state << 17; return Double(state % 1_000_003) / 1_000_003 }
    mutating func about(_ middle: Double, _ spread: Double) -> Double { middle + (one() + one() + one() - 1.5) * 1.15 * spread }
}

private struct Mac {
    var dice: Dice
    var now = 50.0
    var pace = 1.0                  // how fast it swings: on a lap, a desk, held another way
    init(_ seed: UInt64) { dice = Dice(seed) }

    /// How the Mac answers: for each axis a push and the rhythm it dies away in.
    private mutating func answer(turn: Move, push: Move, strength: Double, at: Double, _ time: Double) -> (Move, Move) {
        let t = (time - at) * pace
        guard t >= 0 else { return (.zero, .zero) }
        let rise = min(1, t / 0.004)
        let turning = Move(sin(2 * .pi * 24 * t + 0.6), sin(2 * .pi * 37 * t + 0.6), sin(2 * .pi * 30 * t + 0.6)) * exp(-t * 26)
        let pushing = Move(sin(2 * .pi * 95 * t + 0.4), sin(2 * .pi * 70 * t + 0.4), sin(2 * .pi * 120 * t + 0.4)) * exp(-t * 48)
        return (turn * turning * strength * rise, push * pushing * strength * rise * 0.02)
    }
    /// `events`: when, how it turns, how it pushes, how strong.
    mutating func play(_ events: [(Double, Move, Move, Double)], seconds: Double, noise: Double = 1) -> [Reading] {
        var out: [Reading] = []
        let start = now
        while now < start + seconds {
            now += 0.00125
            var turn = Move(dice.about(0, 0.1), dice.about(0, 0.1), dice.about(0, 0.1)) * noise, push = Move(dice.about(0, 0.0005), dice.about(0, 0.0005), dice.about(-1, 0.0005))
            for (at, turns, pushes, strength) in events {
                let (a, b) = answer(turn: turns, push: pushes, strength: strength, at: start + at, now)
                turn += a; push += b
            }
            out.append(Reading(at: now, turn: true, v: turn))
            out.append(Reading(at: now + 0.0003, turn: false, v: push))
        }
        return out
    }
    mutating func tap(_ place: Place, at: Double = 0.2, strong: Double? = nil) -> (Double, Move, Move, Double) {
        let side = place == .frameLeft ? 1.0 : place == .frameRight ? -1.0 : 0.0
        let turn = Move(dice.about(side == 0 ? 1 : 0.65, 0.12), dice.about(side * 0.55, 0.16), dice.about(side * 0.4, 0.14))
        let push = Move(dice.about(-side * 0.5, 0.2), dice.about(0.8, 0.2), dice.about(side == 0 ? 0.9 : 0.5, 0.2))
        return (at, turn, push, strong ?? dice.about(9, 5))
    }
    /// A cup put down, a hand on the palm rest: it pushes more than it turns, and another way.
    mutating func bump(at: Double = 0.2) -> (Double, Move, Move, Double) {
        (at, Move(dice.about(-0.5, 0.3), dice.about(0, 0.5), dice.about(0, 0.2)), Move(dice.about(0, 0.5), dice.about(0, 0.5), dice.about(3, 0.8)), dice.about(8, 4))
    }
}

private func hear(_ mac: inout Mac, _ knocks: inout Knocks, _ events: [(Double, Move, Move, Double)], seconds: Double = 0.9) -> [Knocks.Knock] {
    mac.play(events, seconds: seconds).compactMap { knocks.feel($0) }
}

func knockTests() {
    var mac = Mac(7), knocks = Knocks()
    check(hear(&mac, &knocks, [], seconds: 4).isEmpty, "a Mac that nobody touches")
    check(mac.play([], seconds: 2, noise: 3).compactMap { knocks.feel($0) }.isEmpty, "nor one that hums")
    knocks.clear()
    _ = hear(&mac, &knocks, [])
    var lesson = Lesson()
    check(lesson.step == .tap(.frameLeft, 0), "it begins at the left")
    for place in Lesson.order {
        for n in 0..<Lesson.each {
            check(lesson.step == .tap(place, n), "\(place) \(n): \(lesson.step)")
            mac.pace = mac.dice.about(1, 0.04)      // no two taps swing quite alike
            let heard = hear(&mac, &knocks, [mac.tap(place, at: mac.dice.about(0.2, 0.03))])
            check(heard.count == 1, "one tap is one knock: \(heard.count)")
            for one in heard { check(lesson.hear(one, busy: false), "it counts") }
        }
    }
    check(lesson.step == .bumps, "then everyday things")
    let early = hear(&mac, &knocks, [mac.bump()])
    early.forEach { _ = lesson.hear($0, busy: false) }
    check(!lesson.all.contains { $0.place == nil }, "not before it was started")
    mac.pace = 1
    lesson.bumps()
    for _ in 0..<14 { for one in hear(&mac, &knocks, [mac.bump(at: mac.dice.about(0.2, 0.03))]) { _ = lesson.hear(one, busy: true) } }
    lesson.finish()
    check(lesson.step == .done, "done")
    guard let ear = Ear(lesson.all) else { return check(false, "it was taught") }
    let score = ear.score()
    check(score.values.allSatisfy { $0.of == Lesson.each && $0.right >= Lesson.each - 2 }, "it tells its own taps apart: \(score)")

    var right = 0, wrong = 0, fooled = 0, twice = 0, otherTwice = 0
    let tries = 60
    for n in 0..<tries {
        let place = Place.frame[n % 3]
        for one in hear(&mac, &knocks, [mac.tap(place, at: mac.dice.about(0.2, 0.03))]) { let got = ear.place(one); if got == place { right += 1 } else if got != nil { wrong += 1 } }
        for one in hear(&mac, &knocks, [mac.bump()]) where ear.place(one) != nil { fooled += 1 }
        var pairs = Pairs()
        let strong = mac.dice.about(9, 3)
        for one in hear(&mac, &knocks, [mac.tap(place, at: 0.2, strong: strong), mac.tap(place, at: 0.2 + mac.dice.about(0.24, 0.08), strong: strong)], seconds: 1.2) {
            for (got, way) in pairs.hear(one, ear, once: [], twice: Set(Place.frame)) { if got == place, way == .twice { twice += 1 } else { otherTwice += 1 } }
        }
    }
    print("  knocks: \(right) of \(tries) right, \(wrong) wrong, \(fooled) bumps taken for taps; twice \(twice) of \(tries), \(otherTwice) wrong")
    check(right >= tries * 9 / 10 && wrong <= 1, "single taps")
    check(fooled == 0, "bumps are not taps")
    check(twice >= tries * 9 / 10 && otherTwice <= 1, "two taps")

    // who taps the frame while everyday things are learned doesn't unlearn the taps
    var mixed = lesson.all
    for n in 0..<12 { for one in hear(&mac, &knocks, [mac.tap(Place.frame[n % 3])]) { mixed.append(Ear.Sample(place: nil, shape: one.shape, strength: one.strength)) } }
    guard let muddled = Ear(mixed) else { return check(false, "it was taught") }
    var still = 0, stray = 0
    for n in 0..<30 {
        for one in hear(&mac, &knocks, [mac.tap(Place.frame[n % 3])]) where muddled.place(one) == Place.frame[n % 3] { still += 1 }
        for one in hear(&mac, &knocks, [mac.bump()]) where muddled.place(one) != nil { stray += 1 }
    }
    check(still >= 27 && stray == 0, "taps among the bumps: \(still) of 30 still right, \(stray) bumps taken for taps")
    var told = Lesson()
    for one in lesson.all { if let place = one.place { _ = told.hear(Knocks.Knock(at: Double(told.all.count), strength: one.strength, shape: one.shape), busy: false); check(told.all.last?.place == place, "\(place)") } }
    told.bumps()
    for one in hear(&mac, &knocks, [mac.tap(.frameTop, strong: 9)]) { _ = told.hear(one, busy: false) }
    check(told.tapped && Ear(told.all)?.place(hear(&mac, &knocks, [mac.tap(.frameTop, strong: 9)])[0]) == .frameTop, "a tap on the frame is told, and hides no tap")
    for one in hear(&mac, &knocks, [mac.bump()]) { _ = told.hear(one, busy: false) }
    check(!told.tapped && told.all.filter { $0.place == nil }.count == 2, "a bump is not")
    for one in hear(&mac, &knocks, [mac.tap(.frameTop, strong: 9)]) { _ = told.hear(one, busy: false) }
    told.again()
    check(!told.tapped, "nor is anything before it begins again")

    // in use the Mac stands otherwise, and the lid swings back between two taps
    var moved = 0, wild = 0
    for pace in [0.95, 1.05] {
        mac.pace = pace
        for n in 0..<30 {
            let place = Place.frame[n % 3], at = mac.dice.about(0.19, 0.045), swing = mac.tap(place, at: 0.2 + 0.1)
            var pairs = Pairs()
            for one in hear(&mac, &knocks, [mac.tap(place, at: 0.2, strong: 12), (swing.0, swing.1 * -1, swing.2 * -0.5, 5), mac.tap(place, at: 0.2 + at, strong: 11)], seconds: 1.2) {
                for (got, way) in pairs.hear(one, ear, once: [], twice: Set(Place.frame)) { if got == place, way == .twice { moved += 1 } else { wild += 1 } }
            }
        }
    }
    mac.pace = 1
    print("  otherwise: \(moved) of 60 pairs, \(wild) wrong")
    check(moved >= 48 && wild <= 1, "two taps on a Mac that stands otherwise")

    // one tap is not two because the lid swings back, or a hand comes down right after it
    var back = 0, hand = 0, chance = 0
    for n in 0..<60 {
        let place = Place.frame[n % 3], tap = mac.tap(place, strong: 12), after = mac.tap(place, at: 0.2 + mac.dice.about(0.17, 0.06))
        var pairs = Pairs()
        for one in hear(&mac, &knocks, [tap, (after.0, after.1 * -1, after.2 * -1, 7)], seconds: 1.2) { back += pairs.hear(one, ear, once: [], twice: Set(Place.frame)).count }
        pairs.clear()
        for one in hear(&mac, &knocks, [mac.tap(place, strong: 10), { ($0.0, $0.1, $0.2, 8) }(mac.bump(at: 0.2 + mac.dice.about(0.2, 0.07)))], seconds: 1.2) { hand += pairs.hear(one, ear, once: [], twice: Set(Place.frame)).count }
        let any = (0.2, Move(mac.dice.about(0, 1), mac.dice.about(0, 1), mac.dice.about(0, 1)), Move(mac.dice.about(0, 1), mac.dice.about(0, 1), mac.dice.about(0, 2)), 9.0)
        for one in hear(&mac, &knocks, [any]) where ear.place(one) != nil { chance += 1 }
    }
    print("  one tap: \(back) of 60 with a swing back and \(hand) with a hand taken for two; \(chance) of 60 chance movements taken for a tap")
    check(back <= 1 && hand <= 2, "one tap is not two")
    check(chance <= 3, "nor is any movement a tap")
    // something weak and strange between two taps doesn't take the place of the second one
    let kind = lesson.all.filter { $0.place == .frameRight }, strange = hear(&mac, &knocks, [mac.bump()])[0].shape
    var between = Pairs()
    check(between.hear(Knocks.Knock(at: 1, strength: 12, shape: kind[0].shape), ear, once: [], twice: [.frameRight]).isEmpty, "the first")
    check(between.hear(Knocks.Knock(at: 1.11, strength: 4.5, shape: strange), ear, once: [], twice: [.frameRight]).isEmpty, "the lid")
    check(between.hear(Knocks.Knock(at: 1.22, strength: 12, shape: kind[1].shape), ear, once: [], twice: [.frameRight]).first?.1 == .twice, "the second")
    // one that is only somewhat like a tap is its second right after it, not half a second later
    let away = zip(kind[1].shape, strange).map { $0 * 0.6 + $1 * 0.4 }
    for (gap, two) in [(0.2, true), (0.5, false)] {
        between.clear()
        let second = Knocks.Knock(at: 1 + gap, strength: 9, shape: away)
        check(ear.place(second) == nil, "not clear by itself")
        _ = between.hear(Knocks.Knock(at: 1, strength: 12, shape: kind[0].shape), ear, once: [], twice: [.frameRight])
        check(between.hear(second, ear, once: [], twice: [.frameRight]).isEmpty != two, "after \(gap) s")
    }
    // two taps of which the second is not sure are not one tap
    between.clear()
    _ = between.hear(Knocks.Knock(at: 1, strength: 12, shape: kind[0].shape), ear, once: [.frameRight], twice: [.frameRight])
    _ = between.hear(Knocks.Knock(at: 1.45, strength: 9, shape: away), ear, once: [.frameRight], twice: [.frameRight])
    check(between.wait(3, ear, once: [.frameRight]) == nil, "two taps are not one")
    // a tap somewhere else, right after another, begins anew
    between.clear()
    let top = lesson.all.filter { $0.place == .frameTop }
    _ = between.hear(Knocks.Knock(at: 1, strength: 12, shape: kind[0].shape), ear, once: [.frameTop], twice: [.frameRight])
    _ = between.hear(Knocks.Knock(at: 1.2, strength: 8, shape: strange), ear, once: [.frameTop], twice: [.frameRight])
    check(between.hear(Knocks.Knock(at: 1.4, strength: 12, shape: top[0].shape), ear, once: [.frameTop], twice: [.frameRight]).first?.0 == .frameTop, "a tap somewhere else")
    // two that sound like two places, as fast as two taps: not sure, so nothing
    between.clear()
    _ = between.hear(Knocks.Knock(at: 1, strength: 12, shape: kind[0].shape), ear, once: [.frameTop, .frameRight], twice: [.frameRight])
    check(between.hear(Knocks.Knock(at: 1.2, strength: 12, shape: top[0].shape), ear, once: [.frameTop, .frameRight], twice: [.frameRight]).isEmpty, "two places at once")
    check(between.wait(3, ear, once: [.frameTop, .frameRight]) == nil, "and nothing later")
    // but the second of them can be the first of two
    between.clear()
    _ = between.hear(Knocks.Knock(at: 1, strength: 12, shape: top[0].shape), ear, once: [.frameRight], twice: [.frameTop, .frameRight])
    _ = between.hear(Knocks.Knock(at: 1.22, strength: 12, shape: kind[0].shape), ear, once: [.frameRight], twice: [.frameTop, .frameRight])
    let both = between.hear(Knocks.Knock(at: 1.44, strength: 12, shape: kind[1].shape), ear, once: [.frameRight], twice: [.frameTop, .frameRight])
    check(both.count == 1 && both[0] == (.frameRight, .twice), "two taps after one somewhere else")
    // where only one tap does something, a knock just before it doesn't swallow it
    between.clear()
    _ = between.hear(Knocks.Knock(at: 1, strength: 9, shape: away), ear, once: [.frameRight], twice: [.frameTop])
    check(between.hear(Knocks.Knock(at: 1.2, strength: 12, shape: kind[0].shape), ear, once: [.frameRight], twice: [.frameTop]).first?.1 == .once, "one tap after a knock")
    // a hard one and a soft one, both clear, are two
    between.clear()
    _ = between.hear(Knocks.Knock(at: 1, strength: 30, shape: kind[0].shape), ear, once: [], twice: [.frameRight])
    check(between.hear(Knocks.Knock(at: 1.2, strength: 5, shape: kind[1].shape), ear, once: [], twice: [.frameRight]).first?.1 == .twice, "a hard one and a soft one")

    // an everyday movement much like a tap, shown to it again and again, is a habit and no tap; and the taps are still taps
    for share in [0.5, 0.65, 0.75] {
        var habit = lesson.all, taken = 0, before = 0, real = 0
        func like(_ mac: inout Mac) -> (Double, Move, Move, Double) {
            func mix(_ a: Double, _ b: Double) -> Double { mac.dice.about(a * share + b * (1 - share), 0.08) }
            return (0.2, Move(mix(1, -0.5), mix(0, 0), mix(0, 0)), Move(mix(0, 0), mix(0.8, 0), mix(0.9, 3)), 9)
        }
        for _ in 0..<14 { for one in hear(&mac, &knocks, [like(&mac)]) { habit.append(Ear.Sample(place: nil, shape: one.shape, strength: one.strength)) } }
        guard let used = Ear(habit) else { return check(false, "it was taught") }
        for n in 0..<30 {
            for one in hear(&mac, &knocks, [like(&mac)]) { if used.place(one) != nil { taken += 1 }; if ear.place(one) != nil { before += 1 } }
            for one in hear(&mac, &knocks, [mac.tap(Place.frame[n % 3])]) where used.place(one) == Place.frame[n % 3] { real += 1 }
        }
        print("  a habit \(share) like a tap: taken for one \(before) of 30 times, once it was shown \(taken); taps \(real) of 30")
        check(taken <= 3 && real >= 25, "a habit like a tap")
    }

    // one tap, with something else for two
    var pairs = Pairs()
    let one = hear(&mac, &knocks, [mac.tap(.frameTop, strong: 9)])
    check(one.count == 1 && pairs.hear(one[0], ear, once: [.frameTop], twice: [.frameTop]).isEmpty, "it waits for a second one")
    check(pairs.wait(one[0].at + 0.3, ear, once: [.frameTop]) == nil, "still waiting")
    check(pairs.wait(one[0].at + 0.8, ear, once: [.frameTop]).map { $0.0 == .frameTop && $0.1 == .once } == true, "then it was one")
    check(pairs.wait(one[0].at + 0.9, ear, once: [.frameTop]) == nil, "once")
    check(pairs.hear(one[0], ear, once: [.frameTop], twice: []).map(\.1) == [.once], "nothing to wait for: at once")
    pairs.clear()
    let bump = hear(&mac, &knocks, [mac.bump()])[0]
    var three = [bump, one[0], one[0]]
    for (n, at) in [0, 0.4, 0.65].enumerated() { three[n].at = 500 + at }
    check(ear.place(bump) == nil && three.flatMap { pairs.hear($0, ear, once: [], twice: [.frameTop]) }.map(\.1) == [.twice], "a bump just before doesn't spoil two taps")
    pairs.clear()
    check(three.prefix(2).flatMap { pairs.hear($0, ear, once: [.frameTop], twice: []) }.map(\.1) == [.once], "nor makes one tap wait")
    pairs.clear()
    var slow = one[0], many = 0
    for n in 0..<4 { slow.at = one[0].at + 0.62 * Double(n); many += pairs.hear(slow, ear, once: [.frameTop], twice: [.frameTop]).filter { $0.1 == .once }.count }
    if pairs.wait(slow.at + 0.8, ear, once: [.frameTop]) != nil { many += 1 }
    check(many == 4, "four slow taps are four: \(many)")
    pairs.clear()
    let sides = [hear(&mac, &knocks, [mac.tap(.frameLeft, strong: 9)])[0], hear(&mac, &knocks, [mac.tap(.frameRight, strong: 9)])[0]]
    var second = sides[1]
    second.at = sides[0].at + 0.25
    _ = pairs.hear(sides[0], ear, once: [], twice: Set(Place.frame))
    check(pairs.hear(second, ear, once: [], twice: Set(Place.frame)).isEmpty, "left and right are not two taps of one place")

    // slow and soft moves
    var carried: [Reading] = []
    for n in 0..<3000 { let t = Double(n) * 0.00125; carried.append(Reading(at: mac.now + 1 + t, turn: true, v: Move(20 * sin(4 * t), 8 * sin(3 * t), 0))); carried.append(Reading(at: mac.now + 1 + t, turn: false, v: Move(0.1 * sin(4 * t), 0, -1))) }
    var fresh = Knocks()
    check(carried.compactMap { fresh.feel($0) }.isEmpty, "carried around: no knock")
    var soft = one[0]
    soft.strength = ear.least * 0.5
    check(ear.place(soft) == nil, "softer than any it was taught")

    // what is kept
    let file = FileManager.default.temporaryDirectory.appendingPathComponent("taps-\(UUID().uuidString).json")
    defer { try? FileManager.default.removeItem(at: file) }
    try? Taught.write(lesson.all, file)
    check(Taught.read(file)?.samples == lesson.all, "read as written")
    try? Data("[]".utf8).write(to: file)
    check(Taught.read(file) == nil, "nothing taught")
    check(Ear(lesson.all.filter { $0.place != .frameTop }) == nil, "one side was left out")
    var odd = lesson.all
    odd[3].shape.removeLast()
    check(Ear(odd) == nil, "a broken file")
    let same = Ear(lesson.all.map { Ear.Sample(place: $0.place, shape: lesson.all[0].shape, strength: 5) })
    check(same.map { $0.place(one[0]) == nil } ?? true, "all alike: it says nothing rather than guess")
    var more = Lesson(adding: lesson.all)
    check(more.step == .tap(.frameLeft, 0) && more.all.count == lesson.all.count, "more is added to what it knows")
    check(more.hear(one[0], busy: true) == false && more.step == .tap(.frameLeft, 0), "a click is not a tap")
    _ = more.hear(Knocks.Knock(at: one[0].at + 1, strength: 5, shape: one[0].shape), busy: false)
    more.undo()
    check(more.step == .tap(.frameLeft, 0), "taken back")
    var whole = Lesson(), at = 0.0
    func next() { at += 1; _ = whole.hear(Knocks.Knock(at: at, strength: 5, shape: one[0].shape), busy: false) }
    check(!whole.canUndo, "nothing to take back")
    for _ in 0..<Lesson.each { next() }
    check(whole.step == .tap(.frameTop, 0) && whole.canUndo, "the last one of a side can be taken back too")
    whole.undo()
    check(whole.step == .tap(.frameLeft, Lesson.each - 1), "and is asked for again")
    while whole.step != .bumps { next() }
    check(whole.canUndo, "also at the end")
    whole.bumps()
    check(!whole.canUndo, "but not from what comes after")
    _ = whole.hear(Knocks.Knock(at: at + 1, strength: bump.strength, shape: bump.shape), busy: false)
    check(whole.all.contains { $0.place == nil }, "a bump")
    whole.again()
    check(whole.canUndo && whole.step == .bumps && !whole.all.contains { $0.place == nil }, "from the start again: the taps stay, the bumps go")
}

@MainActor
func windowTests() {
    let drawing = Drawing(Pad.Sheet(width: 142, height: 85)) { _ in }
    let spots = drawing.subviews
    check(spots.count == Place.allCases.count, "every place can be clicked")
    for (n, a) in spots.enumerated() { for b in spots[(n + 1)...] { check(!a.frame.intersects(b.frame), "none lies over another") } }
    check(spots.allSatisfy { drawing.bounds.contains($0.frame) }, "all are inside")
    drawing.show(Plan(), chosen: .right, asleep: [])
    check(spots.allSatisfy { !($0.accessibilityLabel() ?? "").isEmpty }, "each has a name for VoiceOver")
    check(Drawing.words(Plan(), .right) == "Volume" && Drawing.words(Plan(), .topLeft) == "Nothing" && Drawing.words(Plan(), .topRight) == "two taps: Sound off or on", "and says what it does")

    check(Touch.sign(.volume, 0.4, muted: true) == "speaker.slash.fill" && Touch.sign(.volume, 0, muted: false) == "speaker.slash.fill"
        && Touch.sign(.volume, 0.4, muted: false) == Glide.volume.symbol && Touch.sign(.brightness, 0, muted: true) == Glide.brightness.symbol, "a speaker that is silenced is crossed out")
    check(Touch.speaksAgain(.volume, 1, up: true) && !Touch.speaksAgain(.volume, 1, up: false) && !Touch.speaksAgain(.volume, 0.5, up: true) && !Touch.speaksAgain(.brightness, 1, up: true),
          "silenced at full volume: sliding up brings the sound back")
    check(Window.howTo(rests: true, tick: true, pill: false).contains("feel the tick") && !Window.howTo(rests: true, tick: false, pill: true).contains("tick")
        && !Window.howTo(rests: true, tick: false, pill: false).contains("screen") && !Window.howTo(rests: false, tick: true, pill: true).contains("Rest"), "it says what tells you when to slide")
    check(Pill().panel.level.rawValue > NSWindow.Level.statusBar.rawValue + 5, "Mint's notch, two above the menu bar, doesn't cover the level")

    // the window itself, never on the screen
    let app = Touch()
    app.pretend = ["pad", "knocks", "sensor"]
    let window = app.window
    window.prepare()
    defer { window.windowWillClose(Notification(name: NSWindow.willCloseNotification)) }
    func all(_ view: NSView) -> [NSView] { [view] + view.subviews.flatMap(all) }
    func find<T: NSView>(_ kind: T.Type) -> [T] { window.content.map { all($0).compactMap { $0 as? T } } ?? [] }
    func button(_ title: String) -> NSButton? { find(NSButton.self).first { $0.accessibilityLabel() == title } }
    func write(_ words: String) {
        guard let field = find(NSTextField.self).first(where: \.isEditable), field.window?.makeFirstResponder(field) == true, let editor = field.currentEditor() else { return check(false, "a field to write in") }
        editor.string = words
        editor.selectedRange = NSRange(location: words.utf16.count, length: 0)
    }

    app.set(.topLeft, .twice, Deed(.page))
    window.choose(.topLeft)
    write("example.com")
    window.choose(.bottomLeft)
    check(app.plan.deed(.topLeft, .twice) == Deed(.page, "example.com", name: "example.com"), "an address stays when another place is clicked")
    check(app.plan.deed(.bottomLeft, .twice) == .nothing, "and goes nowhere else")
    window.choose(.topLeft)
    write("example.com/ab")
    window.refresh()
    check(app.plan.deed(.topLeft, .twice).value == "example.com/ab", "and when the card is drawn anew")
    let field = find(NSTextField.self).first { $0.isEditable }
    check(field?.currentEditor()?.selectedRange == NSRange(location: 14, length: 0), "typing goes on where it was")
    app.set(.topLeft, .twice, Deed(.mute))
    window.refresh()
    check(app.plan.deed(.topLeft, .twice).kind == .mute, "what it does now is not written over by an old address")

    // the edit keys, with a clipboard of its own kind: only what they select is looked at
    app.set(.topLeft, .twice, Deed(.page, "example.com", name: "example.com"))
    window.refresh()
    write("example.org")
    func press(_ key: String) -> Bool {
        let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: .command, timestamp: 0, windowNumber: 0, context: nil, characters: key, charactersIgnoringModifiers: key, isARepeat: false, keyCode: 0)
        return event.map { find(NSTextField.self).first?.window?.performKeyEquivalent(with: $0) ?? false } ?? false
    }
    check(press("a") && find(NSTextField.self).first { $0.isEditable }?.currentEditor()?.selectedRange.length == 11, "⌘A works without a menu bar")

    write("gogle")
    window.refresh()
    check(!app.plan.does(.topLeft) && app.plan.corners.contains(.topLeft) == false && app.plan.deed(.topLeft, .twice).value == "gogle", "no address: it stays to be put right, and does nothing")
    write("example.net")
    if let typed = find(NSTextField.self).first(where: \.isEditable) { window.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: typed)) }
    check(app.plan.deed(.topLeft, .twice).value == "example.net" && app.plan.does(.topLeft), "it can be tried while the cursor is still in it")
    write("")
    if let typed = find(NSTextField.self).first(where: \.isEditable) { window.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: typed)) }
    check(!app.plan.does(.topLeft), "emptied: nothing")

    // a page in one browser only
    app.set(.topLeft, .twice, Deed(.page, "example.net", name: "example.net"))
    window.refresh()
    func browsers() -> NSPopUpButton? { find(NSPopUpButton.self).first { $0.identifier?.rawValue == "browser.twice" } }
    func choose(_ id: String) {
        guard let button = browsers(), let item = button.itemArray.first(where: { $0.representedObject as? String == id }) else { return check(false, "\(id) can be chosen") }
        button.select(item)
        _ = button.sendAction(button.action, to: button.target)
    }
    check(browsers()?.selectedItem?.representedObject as? String == "", "at first the browser macOS uses")
    write("example.net/a")
    choose("com.apple.Safari")
    check(app.plan.deed(.topLeft, .twice) == Deed(.page, "example.net/a", name: "example.net", browser: safari), "Safari, and what was being typed stays: \(app.plan.deed(.topLeft, .twice))")
    check(browsers()?.selectedItem?.representedObject as? String == safari.id && browsers()?.selectedItem?.image != nil, "it shows")
    write("example.org")
    window.refresh()
    check(app.plan.deed(.topLeft, .twice) == Deed(.page, "example.org", name: "example.org", browser: safari), "another address: the browser stays")
    choose("")
    check(app.plan.deed(.topLeft, .twice).browser == nil, "and back")
    app.set(.topLeft, .twice, Deed(.page, "example.org", name: "example.org", browser: gone))
    window.refresh()
    func reads(_ words: String) -> Bool { find(NSTextField.self).contains { $0.stringValue.contains(words) } }
    check(browsers()?.selectedItem?.title == "Gone (removed)" && reads("isn't on this Mac any more") && !reads("comes to the front") && !reads("in a new tab"), "a browser that was removed: it is seen, and said")
    choose("com.apple.Safari")
    check(reads("comes to the front") && !reads("isn't on this Mac"), "another one: all is well")
    let late = NSMenuItem(title: "Only in Gone", action: nil, keyEquivalent: "")
    late.representedObject = gone.id
    browsers()?.menu?.addItem(late)
    choose(gone.id)
    check(app.plan.deed(.topLeft, .twice).browser != nil, "removed while the menu was there: it doesn't become the usual one")

    // teaching
    window.choose(.frameTop)
    for _ in 0..<2 {
        window.teach(more: false)
        var at = 0.0
        while let step = app.lesson?.step, step != .bumps { at += 1; app.knocked(Knocks.Knock(at: at, strength: 5, shape: [Double](repeating: 0.1, count: 8)), busy: false) }
        check(button("Start") != nil, "it can be started")
        window.bumps()
        check(button("Start") == nil && button("Stop") != nil, "it counts down")
        button("Stop")?.performClick(nil)
        check(app.lesson == nil, "stopped")
    }
    window.teach(more: false)
    var at = 0.0
    while let step = app.lesson?.step, step != .bumps { at += 1; app.knocked(Knocks.Knock(at: at, strength: 5, shape: [Double](repeating: 0.1, count: 8)), busy: false) }
    window.bumps()
    app.pretend = ["pad", "knocks"]                             // nothing is felt any more
    RunLoop.main.run(until: Date().addingTimeInterval(1.3))
    check(app.lesson != nil && button("Start") != nil, "nothing was heard: it is not taken for done")
    app.pretend = ["pad", "knocks", "sensor"]
    button("Stop")?.performClick(nil)

    // keys
    for way in [Way.once, .twice] { app.set(.frameTop, way, Deed(.keys, "19:1179648", name: "⌘⇧2")) }
    app.learn(Ear((0..<24).map { n in Ear.Sample(place: Place.frame[n % 3], shape: (0..<8).map { Double(($0 * 7 + n * 13) % 11) / 11 }, strength: 5) }))
    window.refresh()
    let records = find(NSButton.self).filter { $0.accessibilityLabel()?.hasPrefix("Record") == true }
    check(records.count == 2 && Set(records.compactMap(\.identifier)).count == 2 && Set(records.compactMap { $0.accessibilityLabel() }).count == 2, "each button says for which tap it is")
    records.first?.performClick(nil)
    check(window.records, "keys are recorded")
    window.teach(more: true)
    check(!window.records, "not while it is taught")
    button("Stop")?.performClick(nil)

    // the longest there is
    for way in [Way.once, .twice] { app.set(.frameTop, way, Deed(.page, "not a page", name: "not a page")) }
    let shapes = (0..<24).map { n in Ear.Sample(place: Place.frame[n % 3], shape: (0..<8).map { Double(($0 * 7 + n * 13) % 11) / 11 }, strength: 5) }
    for on in [["pad", "knocks"], ["pad"]] as [Set<String>] {
        app.pretend = on
        app.learn(Ear(shapes))
        window.choose(.frameTop)
        window.refresh()
        check(app.score.map { Double($0.right) < 0.8 * Double($0.of) } == true, "a bad score: \(String(describing: app.score))")
        check(window.depth.is > 200 && window.depth.is <= window.depth.may - 8, "all of it is on the card: \(window.depth)")
    }
    check(find(NSPopUpButton.self).count == 4 && Set(find(NSPopUpButton.self).compactMap { $0.accessibilityLabel() }).count == 4, "each menu says what it is for")

    // shortcuts
    app.set(.frameTop, .once, .nothing)
    app.set(.frameTop, .twice, Deed(.shortcut))
    func says(_ words: String) -> Bool { find(NSTextField.self).contains { $0.stringValue.contains(words) } }
    window.found(nil)
    check(says("can't be read") && !says("There are no shortcuts"), "macOS didn't say")
    window.found([])
    check(says("There are no shortcuts"), "none yet")
    window.found(["Water the plants"])
    check(find(NSPopUpButton.self).contains { $0.itemTitles.contains("Water the plants") }, "there it is")
}
