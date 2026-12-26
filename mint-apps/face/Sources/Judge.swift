// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Decides from one picture after the other: is it someone we know, and are they really there? No camera and no network in here,
// so that Tests/ can put any story to it. The numbers were measured (Models/README.md): change them only with a new measurement.

import Foundation

/// Someone who may open this Mac.
struct Person: Codable, Equatable {
    var id: String
    var name: String
    var prints: [Print]                     // from several sides; "Another look" adds more
    var made = Date()

    static let most = 96                    // prints; the first course is always kept
    mutating func learn(_ more: [Print]) {
        prints += more
        if prints.count > Self.most { prints = Array(prints.prefix(12) + prints.suffix(Self.most - 12)) }
    }

    /// Half how close it is to the nearest look, half to the middle of all of them.
    func alike(_ print: Print) -> Float {
        guard !prints.isEmpty, !print.isEmpty else { return -1 }
        return ((prints.map { likeness($0, print) }.max() ?? -1) + likeness(mean(prints), print)) / 2
    }
}
private func likeness(_ a: Print, _ b: Print) -> Float { alike(a, b) }

/// What one picture says.
struct Glimpse {
    var at: Double                          // seconds
    var face: Face?
    var print: Print?
    var near: Float?, far: Float?           // what the two real-face networks say
}

enum Verdict: Equatable {
    case nobody                             // no face, or one that is too far away or turned away
    case looking                            // a face; not sure yet
    case blink                              // it is someone we know: waiting for their eyes
    case yes(String)                        // the person's id
    case stranger
    case flat                               // someone we know, but on paper or on a screen
}

struct Judge {
    // Whose face (LFW: no stranger of 583,535 came above 0.48; 99.9 % of the owners' tries are above 0.60)
    static let known: Float = 0.60          // the mean of the last `enough` pictures
    static let perhaps: Float = 0.42        // each single picture
    static let enough = 4
    // A real one (the attack videos in Models/README.md)
    static let realEnough: Float = 0.80     // each network, over the last `realFrames`; and the lower one with a blink
    static let realSure: Float = 0.93       // the same, when no blink is asked for
    static let realFrames = 10
    static let realLast: Float = 0.60       // the very pictures that say who it is
    static let unreal: Float = 0.45         // both together, over `flatFrames`
    static let flatFrames = 24
    static let strangerFrames = 12          // of the last twice as many
    // Eyes
    static let dip = 0.62                   // of how open they were just before
    static let back = 0.82
    static let blinkLasts = 0.45            // s, at most
    static let blinkCounts = 4.0            // s, for so long after it
    static let eyesApart: CGFloat = 40      // pixels: closer together, an eyelid is only noise
    // Where the face has to be
    static let share = 0.13                 // its width, of the picture's height
    static let turned = 28.0                // degrees away from the camera, at most
    static let gap = 0.4                    // s without it: we start anew

    let people: [Person]
    let wantsBlink: Bool

    private struct Step { var at: Double; var middle: CGPoint; var width: CGFloat; var alike: [Float]; var print: Print; var near: Float; var far: Float; var open: Double?; var yaw: Double; var pitch: Double }
    private var steps: [Step] = []
    private var odd: [Bool] = []            // the last pictures: was it someone else?
    private var strange: Int { odd.filter { $0 }.count }
    private var unknown = 0, wasKnown = 0       // the whole look: a likeness that mostly is not enough is not the owner's
    private var isStranger: Bool { unknown >= Self.strangerFrames * 2 && unknown * 3 > wasKnown * 2 }       // more than two in five. In long bad stretches the owner can come to this too: it costs one try
    private var blinkedAt: Double?
    private(set) var best: Float = -1       // the highest likeness so far, for "Try it"
    private(set) var real: Float = 0        // the last mean of both networks

    init(people: [Person], wantsBlink: Bool) {
        self.people = people.filter { !$0.prints.isEmpty }
        self.wantsBlink = wantsBlink
    }

    mutating func see(_ glimpse: Glimpse) -> Verdict {
        guard let face = glimpse.face, face.share >= Self.share, !face.cut, abs(face.yaw) <= Self.turned, abs(face.pitch) <= Self.turned,
              let print = glimpse.print, let near = glimpse.near, let far = glimpse.far else {
            if let last = steps.last, glimpse.at - last.at > Self.gap { startAnew() }
            return steps.isEmpty ? .nobody : .looking
        }
        let middle = CGPoint(x: face.box.midX, y: face.box.midY)
        if let last = steps.last,
           glimpse.at - last.at > Self.gap || glimpse.at < last.at || hypot(middle.x - last.middle.x, middle.y - last.middle.y) > last.width * 0.5
            || abs(face.box.width - last.width) > last.width * 0.35 { startAnew() }        // another face, or a picture held up in between
        let likeness = people.map { $0.alike(print) }
        let top = likeness.max() ?? -1
        best = max(best, top)
        guard top >= Self.perhaps else {                    // one picture of someone else, and nothing seen before it counts
            steps = []
            blinkedAt = nil
            wasOdd(true)
            return strange >= Self.strangerFrames || isStranger ? .stranger : .looking
        }
        steps.append(Step(at: glimpse.at, middle: middle, width: face.box.width, alike: likeness, print: print, near: near, far: far,
                          open: (face.ruler ?? 0) >= Self.eyesApart ? face.open : nil, yaw: face.yaw, pitch: face.pitch))
        if steps.count > 90 { steps.removeFirst(steps.count - 90) }
        if blinked, glimpse.at - (blinkedAt ?? -1e9) > 2 * Self.blinkLasts { blinkedAt = glimpse.at }        // (one blink is seen in several pictures)

        let lately = steps.suffix(Self.realFrames)
        let nearly = lately.map(\.near).reduce(0, +) / Float(lately.count), farther = lately.map(\.far).reduce(0, +) / Float(lately.count)
        real = (nearly + farther) / 2
        let long = steps.suffix(Self.flatFrames)
        if long.count == Self.flatFrames, long.map({ $0.near + $0.far }).reduce(0, +) / Float(2 * long.count) < Self.unreal { return .flat }

        guard steps.count >= Self.enough else { return .looking }
        let joined = mean(steps.suffix(Self.enough).map(\.print))
        guard let (person, sure) = people.map({ ($0, $0.alike(joined)) }).max(by: { $0.1 < $1.1 }), sure >= Self.known else {
            unknown += 1
            return isStranger ? .stranger : .looking
        }
        wasOdd(false)
        guard steps.count >= Self.realFrames else { return .looking }
        let level = min(nearly, farther)
        if !wantsBlink { return level >= Self.realSure ? .yes(person.id) : .looking }
        guard level >= Self.realEnough else { return .looking }
        guard let blinkedAt, glimpse.at - blinkedAt <= Self.blinkCounts else { return .blink }
        // real all the way from the blink to now, not for one good moment
        let since = steps.filter { $0.at >= blinkedAt - Self.blinkLasts }
        guard Self.level(since) >= Self.realEnough, Self.level(steps.suffix(Self.enough)) >= Self.realLast else { return .blink }
        // and the eyes were this person's: not those of someone who looks a little like them and then holds up a picture
        let eyes = since.filter { $0.at <= blinkedAt }.map(\.print)
        return !eyes.isEmpty && person.alike(mean(eyes)) >= Self.known ? .yes(person.id) : .blink
    }

    /// The lower one of what both networks say.
    private static func level<T: Collection>(_ some: T) -> Float where T.Element == Step {
        min(some.map(\.near).reduce(0, +), some.map(\.far).reduce(0, +)) / Float(max(some.count, 1))
    }

    private mutating func startAnew() {
        steps = []
        blinkedAt = nil
        odd = []
        (unknown, wasKnown) = (0, 0)
    }

    private mutating func wasOdd(_ it: Bool) {
        odd = odd.suffix(Self.strangerFrames * 2 - 1) + [it]
        if it { unknown += 1 } else { wasKnown += 1 }
    }

    /// The eyes were open, closed for a moment, and are open again: the picture just seen is the first one after it.
    private var blinked: Bool {
        guard let last = steps.last, let now = last.open else { return false }
        let near = steps.suffix(40).filter { last.at - $0.at <= 1.2 }
        guard near.count >= 8, let shut = near.dropLast().filter({ last.at - $0.at <= Self.blinkLasts }).min(by: { ($0.open ?? 9) < ($1.open ?? 9) }),
              let low = shut.open else { return false }
        let before = near.filter { shut.at - $0.at > 0.08 }
        let wide = before.compactMap(\.open).sorted()
        guard wide.count >= 4 else { return false }
        let usual = wide[wide.count / 2]
        // eyes that only jitter: what is usual must hold in most pictures before it
        let steady = wide.filter { abs($0 - usual) < usual * 0.2 }.count * 10 >= wide.count * 7
        // a head that moves changes the shape of the eyes too
        let still = near.allSatisfy { abs($0.yaw - last.yaw) < 9 && abs($0.pitch - last.pitch) < 9 }
        return usual > 0.12 && steady && still && low < usual * Self.dip && now > usual * Self.back
    }
}
