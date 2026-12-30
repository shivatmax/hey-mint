// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// From the parts of a keyboard to its sound: which things ring, how hard they are hit, and what happens on the way down and up.

import Foundation

/// What the parts come to, in numbers. All heights in Hz, all lengths in ms.
struct Knock {
    var push = 0.27, rough = 0.5                                  // how long the plastic touches: short is hard and bright
    var caps = (low: 1500.0, high: 3300.0, amp: 0.85, ms: 1.9)
    var plate = (low: 430.0, high: 1250.0, amp: 1.0, ms: 5.2)
    var body = (low: 190.0, high: 430.0, amp: 0.62, ms: 8.5)
    var thud = (hz: 112.0, amp: 0.3, ms: 10.0)
    var snap = (hz: 4200.0, amp: 0.0, ms: 1.6), snapAt = 0.0     // the click of a clicky switch
    var bump = 0.0, scratch = 0.0, rattle = 0.5
    var pings: [Ring] = []                                       // springs and bare metal really ring
    var dull = 14_000.0, loud = 1.0
    var up = (amp: 0.42, bright: 1.22)                           // the way back

    init(_ parts: Parts, tone: Double = 0) {
        let foam = parts.foam, dry = 1 - parts.oil
        switch parts.caps {
        case .thick: break
        case .thin: (push, caps) = (0.15, (2300, 5400, 1.25, 1.5))
        case .ceramic: (push, caps) = (0.14, (2000, 4600, 1.15, 3.0))
        case .soft: (push, caps) = (0.6, (1000, 2300, 0.6, 2.2))
        }
        switch parts.plate {
        case .plastic: break
        case .glass: plate = (580, 1750, 1.0, 4.6)
        case .aluminium: plate = (880, 2700, 1.05, 4.8)
        case .brass: plate = (680, 2200, 1.1, 7.0)
        }
        switch parts.body {
        case .plastic: break
        case .aluminium: (body, thud) = ((230, 600, 0.55, 7.5), (122, 0.3, 9))
        case .wood: (body, thud) = ((170, 460, 0.95, 7.5), (104, 0.36, 10))
        case .acrylic: (body, thud) = ((270, 720, 0.7, 8.5), (128, 0.22, 9))
        }
        // foam swallows what the plate and the case ring after, most of all the high part
        (plate.ms, plate.amp) = (plate.ms * (1.6 - 0.85 * foam), plate.amp * (1.2 - 0.5 * foam))
        (body.ms, body.amp) = (body.ms * (1.85 - 1.05 * foam), body.amp * (1.25 - 0.4 * foam))
        caps.amp *= 1.15 - 0.45 * foam
        dull = 15_500 - 7000 * foam
        let bare = pow(1 - foam, 2)
        if parts.body == .aluminium { pings += [Ring(hz: 1130, amp: 0.055 * bare, ms: 46), Ring(hz: 1870, amp: 0.04 * bare, ms: 38), Ring(hz: 2960, amp: 0.022 * bare, ms: 26)] }
        if parts.plate == .brass { pings.append(Ring(hz: 2240, amp: 0.03 * bare, ms: 34)) }
        // oil takes the scratch and the singing of the springs away
        (scratch, rattle, rough) = (0.05 * dry, 0.18 + 0.7 * dry, 0.3 + 0.5 * dry)
        pings += [Ring(hz: 3380, amp: 0.02 * dry, ms: 42), Ring(hz: 3410, amp: 0.014 * dry, ms: 36)]
        switch parts.key {
        case .linear: break
        case .tactile: bump = 0.7
        case .clicky: (snap, snapAt, up.amp) = ((4100, 1.7, 1.5), 0.0042, 0.5)
        case .silent:
            (push, rough, loud, up) = (push * 3.0, rough * 0.4, 0.34, (0.3, 1.05))
            (caps.amp, dull, scratch) = (caps.amp * 0.4, min(dull, 3000), scratch * 0.6)
            pings = []
        case .spring:
            (snap, snapAt, bump, up.amp) = ((2700, 1.5, 2.4), 0.0032, 0.4, 0.55)
            pings += [Ring(hz: 1520, amp: 0.05, ms: 95), Ring(hz: 2310, amp: 0.045, ms: 80), Ring(hz: 3650, amp: 0.02, ms: 52)]
        case .dome:
            (push, rough) = (push * (parts.caps == .thin ? 1.7 : 2.6), rough * 0.6)
            (caps.amp, plate.amp, thud.amp, loud, up) = (caps.amp * 0.7, plate.amp * 0.75, thud.amp * 1.1, 0.8, (0.34, 1.35))
            dull = min(dull, 6500)
        }
        let lift = pow(2, 0.62 * tone)
        (caps.low, caps.high, plate.low, plate.high) = (caps.low * lift, caps.high * lift, plate.low * lift, plate.high * lift)
        (body.low, body.high, thud.hz, snap.hz) = (body.low * lift, body.high * lift, thud.hz * pow(lift, 0.7), snap.hz * pow(lift, 0.6))
        (push, dull) = (push / pow(lift, 0.9), dull * pow(lift, 0.9))
        for n in pings.indices { pings[n].hz *= pow(lift, 0.4) }
    }

    /// Many resonances between two heights, no two at the same distance: a plate or a case, not a bell.
    private static func band(_ band: (low: Double, high: Double, amp: Double, ms: Double), _ many: Int, _ pitch: Double, _ long: Double, _ amp: Double, _ dice: inout Dice) -> [Ring] {
        (0..<many).map { n in
            let where_ = (Double(n) + 0.5 + dice.swing() * 0.4) / Double(many)
            let hill = 0.55 + 0.45 * sin(.pi * min(1, where_ * 1.25 + 0.12))
            return Ring(hz: band.low * pow(band.high / band.low, where_) * pitch, amp: band.amp * amp * hill * dice.about(0.22) / sqrt(Double(many)) * (dice.next() < 0.5 ? -1 : 1) * 1.8,
                        ms: band.ms * long * (1.25 - 0.55 * where_) * dice.about(0.15))
        }
    }

    private func land(_ strip: inout Strip, _ at: Double, _ kind: Kind, _ amp: Double, bright: Double, thump: Double, long: Double, _ dice: inout Dice) {
        let pitch = kind.pitch * bright * dice.about(0.02), last = kind.long * long
        var rings = Self.band(body, 7, pitch, last, amp, &dice) + Self.band(plate, 10, pitch, last, amp, &dice) + Self.band(caps, 9, pitch, last, amp, &dice)
        rings += pings.map { Ring(hz: $0.hz * dice.about(0.012), amp: $0.amp * amp * dice.about(0.35), ms: $0.ms) }
        strip.hit(at, push: push / bright * dice.about(0.08), rough: rough, rings, &dice)
        strip.noise(at, 1400 * pitch, 7500 * bright, amp: 0.34 * amp * min(1.6, 0.25 / push), ms: 0.6, &dice)
        let deep = thud.hz * (0.4 + 0.6 * pitch)
        if thump > 0 { strip.tone(at, deep * 1.9, to: deep, glide: 3, amp: thud.amp * amp * thump * dice.about(0.08), ms: thud.ms * last, attack: 0.9) }
        guard kind.wires > 0 else { return }
        // the other end of a long key lands a moment later, and its wire shakes
        strip.hit(at + dice.between(0.0012, 0.0034), push: push * 1.1, rough: rough, Self.band(plate, 6, pitch * 0.97, last, amp * 0.5 * kind.wires, &dice), &dice)
        for _ in 0..<3 {
            let hz = dice.between(1900, 3500)
            strip.hit(at + dice.between(0.004, 0.017), push: 0.18, rough: 0.6, [Ring(hz: hz, amp: 0.3 * rattle * kind.wires * amp, ms: 2.4), Ring(hz: hz * 1.47, amp: 0.16 * rattle * kind.wires * amp, ms: 1.6)], &dice)
        }
    }

    /// One press or release. The sound begins at once: what a real key does before it lands takes a few thousandths of a second at most.
    func strip(_ kind: Kind, up isUp: Bool, _ dice: inout Dice) -> Strip {
        var strip = Strip(kind == .space ? 0.42 : 0.34)
        var at = 0.0002
        if isUp {
            if snap.amp > 0 { click(&strip, at, 0.45, 0.93, &dice); at += 0.0018 }
            land(&strip, at, kind, up.amp, bright: up.bright, thump: 0.35, long: 0.7, &dice)
        } else {
            strip.noise(0, 500, 2200, amp: 0.09, ms: 0.9, &dice)                                     // the finger on the key
            if scratch > 0.001 { strip.noise(0, 1800, 5200, amp: scratch * 2.4, ms: 5, swell: true, &dice) }
            if bump > 0 {
                strip.hit(at, push: 0.7, rough: 0.4, [Ring(hz: 980 * dice.about(0.05), amp: bump * 0.5, ms: 2.6), Ring(hz: 1730 * dice.about(0.05), amp: bump * 0.35, ms: 1.8), Ring(hz: 430, amp: bump * 0.35, ms: 3.4)], &dice)
                at += snap.amp > 0 ? 0 : 0.0034 * dice.about(0.15)
            }
            if snap.amp > 0 { click(&strip, at, 1, 1, &dice); at += snapAt * dice.about(0.12) }
            land(&strip, at, kind, 1, bright: 1, thump: 1, long: 1, &dice)
        }
        strip.filter(.high, 45)
        strip.filter(.low, dull)
        return strip
    }

    private func click(_ strip: inout Strip, _ at: Double, _ amp: Double, _ pitch: Double, _ dice: inout Dice) {
        let hz = snap.hz * pitch * dice.about(0.03), amp = snap.amp * amp
        func rings(_ share: Double) -> [Ring] {
            [(0.62, 0.5, 1.5), (0.81, 0.6, 1.2), (1, 1, 1), (1.24, 0.7, 0.8), (1.6, 0.4, 0.6)].map { Ring(hz: hz * $0.0, amp: amp * $0.1 * share, ms: snap.ms * $0.2) }
        }
        strip.hit(at, push: 0.1, rough: 0.7, rings(0.8), &dice)
        strip.noise(at, hz * 0.7, hz * 2, amp: amp * 0.3, ms: 0.35, &dice)
        strip.hit(at + 0.0011, push: 0.12, rough: 0.7, rings(0.4), &dice)                            // the jacket strikes twice
    }
}
