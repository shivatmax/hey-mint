// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Learning somebody's taps: a few on each side of the screen, then a little while of everyday use, which are not taps.

import Foundation

struct Lesson {
    enum Step: Equatable { case tap(Place, Int), bumps, done }
    static let each = 8, seconds = 15.0, most = 24
    static let order: [Place] = [.frameLeft, .frameTop, .frameRight]

    private(set) var got: [Ear.Sample] = []
    private let old: [Ear.Sample]
    private var last = -10.0
    private var bumping = false, over = false
    private var ear: Ear?
    /// The last thing it heard in the everyday part was a tap on the frame. That is no bump.
    private(set) var tapped = false

    /// `old`: what it knows already, when more is added to it (taps on the lap, say, to those on a desk).
    init(adding old: [Ear.Sample] = []) { self.old = old }

    var step: Step {
        if over { return .done }
        for place in Self.order {
            let n = got.filter { $0.place == place }.count
            if n < Self.each { return .tap(place, n) }
        }
        return .bumps
    }

    /// `busy`: it came from typing, clicking or the trackpad. -> it counts
    mutating func hear(_ knock: Knocks.Knock, busy: Bool) -> Bool {
        switch step {
        case .tap(let place, _):
            guard !busy, knock.at - last > 0.35 else { last = max(last, knock.at); return false }
            last = knock.at
            got.append(Ear.Sample(place: place, shape: knock.shape, strength: knock.strength))
            return true
        case .bumps:
            guard bumping, got.filter({ $0.place == nil }).count < 60 else { return false }
            tapped = !busy && ear?.place(knock) != nil
            got.append(Ear.Sample(place: nil, shape: knock.shape, strength: knock.strength))        // (`Ear` leaves out the ones that were taps)
            return false
        case .done: return false
        }
    }
    mutating func bumps() { (bumping, tapped, ear) = (true, false, Ear(got)) }
    /// It could not feel anything meanwhile: this part from the start.
    mutating func again() { (bumping, tapped) = (false, false); got.removeAll { $0.place == nil } }
    mutating func finish() { over = true }
    var canUndo: Bool { !got.isEmpty && !bumping && !over }
    /// The last tap was not meant.
    mutating func undo() { if canUndo { got.removeLast() } }

    /// Old and new together, the newest of each kind first to stay.
    var all: [Ear.Sample] {
        var out: [Ear.Sample] = []
        for kind in Self.order.map(Optional.init) + [nil] {
            let mine = (old + got).filter { $0.place == kind }
            out += mine.suffix(kind == nil ? 60 : Self.most)
        }
        return out
    }
}

/// What it was taught, on this Mac.
enum Taught {
    static func read(_ file: URL) -> Ear? {
        guard let data = try? Data(contentsOf: file), let all = try? JSONDecoder().decode([Ear.Sample].self, from: data) else { return nil }
        return Ear(all)
    }
    static func write(_ samples: [Ear.Sample], _ file: URL) throws { try JSONEncoder().encode(samples).write(to: file, options: .atomic) }
}
