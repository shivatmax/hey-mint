// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Everything that never was a keyboard: the typewriter, bubbles, notes that always fit together, drums; and the single sounds a key can have.

import Foundation

enum Tune {
    /// Heights that sound well together in any order (C, D, E, G, A), so typing makes something like music.
    private static let steps = [0, 2, 4, 7, 9]
    static func note(_ code: Int) -> Int {
        switch Keys.kind(code) {
        case .space: return -12
        case .enter: return 0
        case .back: return -5
        case .side: return -8
        case .letter:
            let place = Keys.place(code), degree = max(0, min(14, Int(place.x * 0.68) + Int((5 - place.y) * 1.6) - 1))
            return degree / 5 * 12 + steps[degree % 5]
        }
    }
    private static let roots = [-12, -5, 2, 9, 16, 23, 30]

    static func set(_ name: String, tone: Double) -> Sounds? {
        let lift = pow(2, 0.6 * tone)
        var dice = Dice(name.utf8.reduce(7) { $0 &* 31 &+ Int($1) })

        /// Notes at a few heights; the ones between are played a little faster or slower.
        func notes(_ long: Double, up: Bool = false, _ make: (inout Strip, Double, inout Dice) -> Void) -> Sounds {
            var groups = roots.map { root -> Sounds.Group in
                var strip = Strip(long)
                make(&strip, 261.63 * lift * pow(2, Double(root) / 12), &dice)
                return Sounds.Group([strip])
            }
            var chord = Strip(long)
            for half in [0, 4, 7, 12] { var one = Strip(long); make(&one, 261.63 * lift * pow(2, Double(half) / 12), &dice); for n in one.wave.indices { chord.wave[n] += one.wave[n] * 0.62 } }
            groups.append(Sounds.Group([chord]))
            return Sounds(groups: groups, main: 3) { code in
                if Keys.kind(code) == .enter { return Sounds.Pick(roots.count) }
                let note = Tune.note(code), near = roots.indices.min { abs(roots[$0] - note) < abs(roots[$1] - note) }!
                return Sounds.Pick(near, pow(2, Double(note - roots[near]) / 12), Keys.kind(code) == .side ? 0.55 : 1)
            }
        }
        func bars(_ partials: [(Double, Double, Double)], mallet: (low: Double, high: Double, amp: Double, ms: Double), attack: Double = 0.4) -> Sounds {
            notes(min(2.4, partials.map(\.2).max()! / 1000 * 4.5)) { strip, hz, dice in
                for (ratio, amp, ms) in partials { strip.tone(0, hz * ratio, amp: amp, ms: ms * pow(261.63 / hz, 0.35), attack: attack, phase: 0) }
                strip.noise(0, mallet.low, mallet.high, amp: mallet.amp, ms: mallet.ms, &dice)
            }
        }
        /// The same few sounds for every key, each key at a height of its own.
        func loose(_ downs: Int, _ ups: Int, spread: Double, _ make: (Bool, Int, inout Dice) -> Strip) -> Sounds {
            let low = (0..<2).map { _ in make(false, 1, &dice) }
            return Sounds(groups: [Sounds.Group((0..<downs).map { _ in make(false, 0, &dice) }, (0..<ups).map { _ in make(true, 0, &dice) }), Sounds.Group(low, ups > 0 ? [make(true, 1, &dice)] : [])]) { code in
                let kind = Keys.kind(code), own = Dice.fixed(code)
                return kind == .letter ? Sounds.Pick(0, pow(2, own * spread)) : Sounds.Pick(1, pow(2, own * spread * 0.3) * (kind == .space ? 0.8 : 1))
            }
        }

        switch name {
        case "marimba": return bars([(1, 1, 210), (3.93, 0.32, 55), (9.2, 0.1, 18)], mallet: (300, 2400, 0.25, 2.2), attack: 0.8)
        case "musicbox": return bars([(2, 1, 330), (4.01, 0.12, 200), (12.5, 0.2, 60), (10.6, 0.09, 40)], mallet: (3500, 9000, 0.09, 0.8))
        case "piano": return bars([(1, 1, 430), (2.002, 0.42, 300), (3.006, 0.16, 190), (4.02, 0.08, 120), (5.03, 0.035, 80)], mallet: (120, 700, 0.35, 7), attack: 5)
        case "glass": return bars([(2, 0.8, 300), (2.01, 0.4, 260), (4.7, 0.5, 130), (8.3, 0.28, 70)], mallet: (4000, 11_000, 0.16, 0.5))
        case "arcade":
            return notes(0.16) { strip, hz, _ in
                strip.beep(0, hz, to: hz, seconds: 0.045, amp: 0.3)
                strip.beep(0.045, hz * 1.5, to: hz * 1.5, seconds: 0.1, amp: 0.3)
            }
        case "bubbles":
            return loose(6, 3, spread: 0.75) { up, big, dice in
                var strip = Strip(0.16)
                let hz = (big == 1 ? 250 : 430) * lift * dice.about(0.12) * (up ? 1.7 : 1)
                strip.tone(0, hz, to: hz * 2.7, glide: up ? 9 : 16, amp: up ? 0.4 : 1, ms: up ? 11 : 20, attack: 1.4)
                strip.noise(0.001, 2000, 6000, amp: up ? 0.02 : 0.05, ms: 0.6, &dice)
                return strip
            }
        case "drops":
            return loose(7, 0, spread: 0.8) { _, big, dice in
                var strip = Strip(0.4)
                let hz = (big == 1 ? 520 : 880) * lift * dice.about(0.2)
                strip.noise(0, 1500, 7000, amp: 0.10, ms: 1.2, &dice)
                strip.tone(0.004, hz, to: hz * 1.75, glide: 34, amp: 1, ms: 28, attack: 2)
                strip.tone(dice.between(0.045, 0.085), hz * 1.9, to: hz * 2.7, glide: 22, amp: 0.32, ms: 16, attack: 1.5)
                return strip
            }
        case "wood":
            return loose(6, 2, spread: 0.5) { up, big, dice in
                var strip = Strip(0.2)
                let hz = (big == 1 ? 390 : 720) * lift * dice.about(0.03) * (up ? 1.3 : 1), amp = up ? 0.3 : 1.0
                strip.hit(0, push: 0.34, rough: 0.35, [Ring(hz: hz, amp: amp, ms: 17), Ring(hz: hz * 2.57, amp: amp * 0.5, ms: 7), Ring(hz: hz * 4.6, amp: amp * 0.25, ms: 3.2), Ring(hz: hz * 0.52, amp: amp * 0.3, ms: 10)], &dice)
                return strip
            }
        case "typewriter":
            var groups = [Sounds.Group((0..<7).map { _ in typebar(1, lift, &dice) }, (0..<3).map { _ in back(lift, &dice) }),
                          Sounds.Group((0..<3).map { _ in typebar(0.72, lift, &dice, strikes: false) }, [back(lift * 0.8, &dice)])]
            var carriage = Strip(1.5)
            for n in 0..<9 { carriage.hit(0.012 + Double(n) * 0.017 * dice.about(0.12), push: 0.14, rough: 0.6, [Ring(hz: 2900 * lift * dice.about(0.05), amp: 0.24, ms: 2.4), Ring(hz: 1300 * lift, amp: 0.2, ms: 3)], &dice) }
            carriage.hit(0.17, push: 0.5, rough: 0.5, [Ring(hz: 260 * lift, amp: 0.9, ms: 16), Ring(hz: 740 * lift, amp: 0.5, ms: 9), Ring(hz: 1900 * lift, amp: 0.3, ms: 5)], &dice)
            bell(&carriage, 0.0, 2093 * lift, 0.5)
            groups.append(Sounds.Group([carriage]))
            return Sounds(groups: groups) { code in
                switch Keys.kind(code) {
                case .enter: return Sounds.Pick(2)
                case .letter: return Sounds.Pick(0, 1 + Dice.fixed(code) * 0.05)
                default: return Sounds.Pick(1, 1 + Dice.fixed(code) * 0.04)
                }
            }
        case "drums":
            let kinds = ["kick", "snare", "hat", "tom", "clap", "crash"]
            return Sounds(groups: kinds.map { Sounds.Group([drum($0, lift, &dice)]) }, main: 1) { code in
                switch Keys.kind(code) {
                case .space: return Sounds.Pick(0)
                case .enter: return Sounds.Pick(5)
                case .back: return Sounds.Pick(4)
                case .side: return Sounds.Pick(2, 0.8, 0.7)
                case .letter:
                    let place = Keys.place(code)
                    switch Int(place.y + 0.25) {
                    case 0, 1: return Sounds.Pick(4, 1 + Dice.fixed(code) * 0.1)
                    case 2: return Sounds.Pick(3, 0.7 + place.x / 14)
                    case 3: return Sounds.Pick(place.x < 7.5 ? 1 : 0, 1 + Dice.fixed(code) * 0.06)
                    default: return Sounds.Pick(2, 1 + Dice.fixed(code) * 0.12)
                    }
                }
            }
        default: return nil
        }
    }

    private static func typebar(_ pitch: Double, _ lift: Double, _ dice: inout Dice, strikes: Bool = true) -> Strip {
        var strip = Strip(0.3)
        let hz = pitch * lift * dice.about(0.04)
        strip.hit(0, push: 0.3, rough: 0.6, [Ring(hz: 1250 * hz, amp: 0.3, ms: 3.4), Ring(hz: 2600 * hz, amp: 0.22, ms: 2)], &dice)
        let at = 0.011 * dice.about(0.1)
        if strikes { strip.noise(at, 900 * hz, 6500 * hz, amp: 0.75, ms: 1.6, &dice) }
        strip.hit(at, push: 0.24, rough: 0.8, [Ring(hz: 190 * hz, amp: 0.85, ms: 13), Ring(hz: 430 * hz, amp: 0.6, ms: 9), Ring(hz: 930 * hz, amp: 0.5, ms: 6), Ring(hz: 1780 * hz, amp: 0.5, ms: 4.5),
                                               Ring(hz: 2950 * hz, amp: 0.4, ms: 5), Ring(hz: 4300 * hz, amp: 0.22, ms: 6)], &dice)
        strip.hit(at + 0.026 * dice.about(0.15), push: 0.3, rough: 0.7, [Ring(hz: 1500 * hz, amp: 0.13, ms: 4), Ring(hz: 3300 * hz, amp: 0.08, ms: 5)], &dice)
        return strip
    }
    private static func back(_ lift: Double, _ dice: inout Dice) -> Strip {
        var strip = Strip(0.12)
        strip.hit(0, push: 0.4, rough: 0.6, [Ring(hz: 860 * lift * dice.about(0.05), amp: 0.24, ms: 4), Ring(hz: 2100 * lift * dice.about(0.05), amp: 0.16, ms: 3.2)], &dice)
        return strip
    }
    private static func bell(_ strip: inout Strip, _ at: Double, _ hz: Double, _ amp: Double) {
        for (ratio, share, ms) in [(1, 1, 330), (1.004, 0.5, 300), (2.76, 0.36, 170), (5.4, 0.14, 70)] as [(Double, Double, Double)] { strip.tone(at, hz * ratio, amp: amp * share, ms: ms, attack: 0.3) }
    }
    private static func drum(_ kind: String, _ lift: Double, _ dice: inout Dice) -> Strip {
        var strip = Strip(kind == "crash" ? 1.6 : 0.45)
        switch kind {
        case "kick":
            strip.tone(0, 190 * lift, to: 48 * lift, glide: 22, amp: 1.5, ms: 90, attack: 0.6)
            strip.noise(0, 900, 4000, amp: 0.25, ms: 1.6, &dice)
        case "snare":
            strip.noise(0, 1300, 9000, amp: 0.75, ms: 48, &dice)
            strip.tone(0, 240 * lift, to: 180 * lift, glide: 10, amp: 0.7, ms: 34)
        case "hat": strip.noise(0, 7000 * lift, 16_000, amp: 0.9, ms: 17, &dice)
        case "tom": strip.tone(0, 230 * lift, to: 130 * lift, glide: 30, amp: 1.1, ms: 85, attack: 0.6)
        case "clap": for at in [0, 0.011, 0.021] { strip.noise(at, 900 * lift, 4200 * lift, amp: 0.7, ms: at > 0.02 ? 42 : 4, &dice) }
        default: strip.noise(0, 3500 * lift, 14_000, amp: 0.7, ms: 330, &dice)
        }
        return strip
    }

    // --- one sound for one key

    static let effects: [(id: String, name: String, symbol: String)] = [
        ("bell", "Bell", "bell.fill"), ("ding", "Ding", "sparkle"), ("coin", "Coin", "centsign.circle.fill"), ("pop", "Pop", "bubble.fill"), ("drop", "Drop", "drop.fill"),
        ("knock", "Knock", "door.left.hand.closed"), ("kick", "Kick", "circle.circle.fill"), ("snare", "Snare", "cylinder.fill"), ("clap", "Clap", "hands.clap.fill"),
        ("laser", "Laser", "bolt.fill"), ("jump", "Jump", "arrow.up.forward"), ("swoosh", "Swoosh", "wind"),
    ]
    static func effect(_ id: String) -> Strip? {
        var dice = Dice(id.utf8.reduce(11) { $0 &* 31 &+ Int($1) }), strip = Strip(1.5)
        switch id {
        case "bell": bell(&strip, 0, 1568, 0.8)
        case "ding": bell(&strip, 0, 2637, 0.6)
        case "coin": strip.beep(0, 988, to: 988, seconds: 0.07, amp: 0.35); strip.beep(0.07, 1319, to: 1319, seconds: 0.42, amp: 0.35)
        case "pop": strip.tone(0, 420, to: 1250, glide: 14, amp: 1, ms: 18, attack: 1.2)
        case "drop": strip.tone(0, 760, to: 1500, glide: 36, amp: 1, ms: 32, attack: 2); strip.tone(0.07, 1500, to: 2100, glide: 20, amp: 0.3, ms: 16, attack: 1.5)
        case "knock": for at in [0, 0.13] { strip.hit(at, push: 0.7, rough: 0.4, [Ring(hz: 170, amp: 1, ms: 24), Ring(hz: 390, amp: 0.7, ms: 14), Ring(hz: 880, amp: 0.35, ms: 7)], &dice) }
        case "kick", "snare", "clap": strip = drum(id, 1, &dice)
        case "laser": strip.beep(0, 2400, to: 180, seconds: 0.2, amp: 0.4)
        case "jump": strip.beep(0, 300, to: 1100, seconds: 0.18, amp: 0.4)
        case "swoosh": strip.noise(0, 500, 5200, amp: 1, ms: 210, swell: true, &dice)
        default: return nil
        }
        return strip
    }
    /// The click of a mouse button.
    static func mouse(up: Bool, _ dice: inout Dice) -> Strip {
        var strip = Strip(0.06)
        let hz = (up ? 1.16 : 1) * dice.about(0.03), amp = up ? 0.5 : 1.0
        strip.hit(0, push: 0.16, rough: 0.6, [Ring(hz: 900 * hz, amp: amp * 0.35, ms: 4.5), Ring(hz: 2100 * hz, amp: amp * 0.5, ms: 3), Ring(hz: 3500 * hz, amp: amp * 0.5, ms: 1.8), Ring(hz: 5200 * hz, amp: amp * 0.35, ms: 1.3)], &dice)
        return strip
    }
}

extension Dice {
    /// What makes this key a little different from the others: -1 to 1, always the same.
    static func fixed(_ code: Int) -> Double { var dice = Dice(code &* 7919 &+ 3); return dice.swing() }
}
