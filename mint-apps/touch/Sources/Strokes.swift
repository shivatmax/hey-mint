// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What fingers on the trackpad mean: a slide along an edge, or two taps in a corner. Only numbers go in and out, so it can be checked
// without a trackpad (Tests/). Everything else a finger does stays macOS's: this only watches.
//
// The measures (a strip's width, how clear a slide has to be, how wide a palm is) began with those of Edgy by Gabriel Garavit and
// SlideSense, both MIT.

import Foundation

/// A finger, in millimetres from the trackpad's lower left corner.
struct Finger: Equatable {
    var id: Int
    var x: Double, y: Double
    var wide = 7.0                      // the short side of where it touches
    var long = 9.0
}

struct Strokes {
    enum Event: Equatable {
        case ready(Place)               // it has rested on an edge: a slide counts from here
        case missed(Place)              // and then it didn't slide
        case began(Place)               // a slide: from now on the pointer stands still
        case moved(Place, Double)       // millimetres since it began; up and right are more
        case ended(Place)
        case landed(Place)              // in a corner that listens: a click that follows may belong to two taps
        case tapped(Place)              // the first of two
        case twice(Place)
        case ignored(Place, Why)
    }
    enum Why: String { case palm, typing, pressed, fingers }

    var width = 142.0, height = 85.0    // of the trackpad
    var strip = 8.0
    var hold = 0.0                      // s a finger has to rest on an edge before a slide counts; 0: it counts at once
    var slides: Set<Place> = [], corners: Set<Place> = []
    static let corner = 15.0            // the side of a corner's square
    static let clear = 3.0              // so far along the edge, and it is a slide
    static let rest = 0.7               // longer than this without a move: a finger that only lies there
    static let wait = 1.0               // the same, for one that has rested as it should (short: thumbs lie on the lower edge)
    static let palm = 13.0, longPalm = 22.0
    static let tap = 0.25, still = 2.0, gap = 0.38

    private enum State {
        case empty
        case maybe(Finger, since: Double, last: Finger, edges: [Place], corner: Place?, pressed: Int)
        case rested(Finger, since: Double, edges: [Place], pressed: Int)            // from here it may slide
        case slide(Place, id: Int, from: Finger, last: Double)
        case other                      // not ours, until every finger is up
    }
    private var state = State.empty
    private var first: (place: Place, at: Double)?
    private var seen = 0.0              // when a finger was last on it

    /// A finger is on an edge or in a corner, and it isn't clear yet what it wants.
    var isOpen: Bool {
        switch state {
        case .maybe, .rested: return true
        default: return false
        }
    }

    /// The edges and the corner a finger lands in.
    func under(_ finger: Finger) -> (edges: [Place], corner: Place?) {
        let left = finger.x, right = width - finger.x, low = finger.y, high = height - finger.y
        var edges: [Place] = []
        if left <= strip { edges.append(.left) }
        if right <= strip { edges.append(.right) }
        if low <= strip { edges.append(.bottom) }
        if high <= strip { edges.append(.top) }
        var corner: Place?
        let near = Self.corner
        if left <= near { corner = high <= near ? .topLeft : low <= near ? .bottomLeft : nil }
        if right <= near { corner = high <= near ? .topRight : low <= near ? .bottomRight : nil }
        return (edges, corner)
    }

    /// `typed`: a key was pressed a moment ago. `pressed`: the trackpad is pressed down. Asked only when it matters.
    mutating func see(_ fingers: [Finger], at now: Double, typed: () -> Bool = { false }, pressed: () -> Bool = { false }) -> [Event] {
        defer { if !fingers.isEmpty { seen = now } }
        switch state {
        case .empty:
            guard let finger = fingers.first else { return [] }
            guard fingers.count == 1 else { state = .other; first = nil; return [] }
            return land(finger, now, typed)

        case .other:
            if fingers.isEmpty { state = .empty }
            return []

        case .maybe(let start, let since, let last, let edges, let corner, let was):
            guard let finger = fingers.first else {
                state = .empty
                return lift(start, last, since, corner, was >= 3, now)
            }
            guard fingers.count == 1, finger.id == start.id else { return drop(corner ?? edges[0], .fingers, tell: false) }
            if finger.wide > Self.palm || finger.long > Self.longPalm { return drop(corner ?? edges[0], .palm) }
            let press = was + (pressed() ? 1 : 0)       // (a tap's own click is there for one picture; a real press for many)
            if hold == 0 || edges.isEmpty {
                if let edge = along(edges, start, finger) { return slide(edge, finger, press) }
                if hypot(finger.x - start.x, finger.y - start.y) > 1.6 * Self.clear || now - since > Self.rest { state = .other; first = nil; return [] }
            } else {
                // moved before it had rested: it points, scrolls or only came past
                if hypot(finger.x - start.x, finger.y - start.y) > Self.still { state = .other; first = nil; return [] }
                if now - since >= hold {
                    if typed() { return drop(edges[0], .typing) }
                    if press >= 3 { return drop(edges[0], .pressed) }
                    state = .rested(finger, since: now, edges: edges, pressed: press)
                    first = nil
                    return [.ready(edges[0])]
                }
            }
            state = .maybe(start, since: since, last: finger, edges: edges, corner: corner, pressed: press)
            return []

        case .rested(let start, let since, let edges, let was):
            guard fingers.count == 1, let finger = fingers.first, finger.id == start.id else { state = fingers.isEmpty ? .empty : .other; return [.missed(edges[0])] }
            if finger.wide > Self.palm || finger.long > Self.longPalm { return drop(edges[0], .palm) }
            let press = was + (pressed() ? 1 : 0)
            if let edge = along(edges, start, finger) { return typed() ? drop(edge, .typing) : slide(edge, finger, press) }
            if hypot(finger.x - start.x, finger.y - start.y) > 1.6 * Self.clear || now - since > Self.wait { state = .other; return [.missed(edges[0])] }
            state = .rested(start, since: since, edges: edges, pressed: press)
            return []

        case .slide(let place, let id, let from, let last):
            guard fingers.count <= 1 else { state = .other; return [.ended(place)] }
            guard let finger = fingers.first, finger.id == id else { state = fingers.isEmpty ? .empty : .other; return [.ended(place)] }
            if pressed() { state = .other; return [.ended(place)] }
            let gone = place.upright ? finger.y - from.y : finger.x - from.x
            guard abs(gone - last) >= 0.15 else { return [] }
            state = .slide(place, id: id, from: from, last: gone)
            return [.moved(place, gone)]
        }
    }

    /// The edge it has clearly gone along.
    private func along(_ edges: [Place], _ from: Finger, _ to: Finger) -> Place? {
        edges.first { edge in
            let (dx, dy) = (abs(to.x - from.x), abs(to.y - from.y)), (gone, across) = edge.upright ? (dy, dx) : (dx, dy)
            return gone >= Self.clear && gone >= 2.5 * across
        }
    }
    private mutating func slide(_ edge: Place, _ finger: Finger, _ press: Int) -> [Event] {
        if press >= 3 { return drop(edge, .pressed) }
        state = .slide(edge, id: finger.id, from: finger, last: 0)
        first = nil
        return [.began(edge)]
    }

    private mutating func land(_ finger: Finger, _ now: Double, _ typed: () -> Bool) -> [Event] {
        let (all, near) = under(finger)
        let edges = all.filter(slides.contains), corner = near.flatMap { corners.contains($0) ? $0 : nil }
        guard let place = corner ?? edges.first else { state = .other; first = nil; return [] }
        if finger.wide > Self.palm || finger.long > Self.longPalm { return drop(place, .palm) }
        if typed() { return drop(place, .typing) }
        state = .maybe(finger, since: now, last: finger, edges: edges, corner: corner, pressed: 0)
        if let first, first.place != corner || now - first.at > Self.gap { self.first = nil }
        return corner.map { [.landed($0)] } ?? []
    }

    private mutating func lift(_ start: Finger, _ last: Finger, _ since: Double, _ corner: Place?, _ pressed: Bool, _ now: Double) -> [Event] {
        guard let corner, !pressed, now - since <= Self.tap, hypot(last.x - start.x, last.y - start.y) <= Self.still else { first = nil; return [] }
        if first != nil {
            first = nil
            return [.twice(corner)]
        }
        first = (corner, now)
        return [.tapped(corner)]
    }

    private mutating func drop(_ place: Place, _ why: Why, tell: Bool = true) -> [Event] {
        state = .other
        first = nil
        return tell ? [.ignored(place, why)] : []
    }

    /// Nothing is under way any more (the Mac was locked, the app was switched off). -> a slide that ends with it
    mutating func stop() -> [Event] {
        defer { state = .other; first = nil }
        if case .slide(let place, _, _, _) = state { return [.ended(place)] }
        return []
    }
    /// A trackpad that says nothing when the last finger goes: the next touch starts anew.
    /// -> what ended meanwhile
    mutating func wake(_ now: Double) -> [Event] {
        guard now - seen > 1 else { return [] }
        defer { state = .empty }
        if case .slide(let place, _, _, _) = state { return [.ended(place)] }
        if case .rested(_, _, let edges, _) = state { return [.missed(edges[0])] }
        return []
    }

    /// How far along a slide the whole range is: most of the edge, so that one move from end to end does it.
    func span(_ place: Place) -> Double { max(30, (place.upright ? height : width) * 0.75) }
}

/// Clicks of taps in a corner (macOS makes one of every tap, when "Tap to click" is on). Two taps in a corner that does something must not
/// also click what is under the pointer; a single tap still clicks, a moment later.
struct Clicks {
    enum Say: Equatable { case pass, keep, swallow }
    private(set) var open = false
    private(set) var dropped = false
    private var holding = false, late = false, kept = 0, downs = 0

    /// A finger landed in a corner that listens.
    mutating func landed() {
        if dropped { let owed = holding; self = Clicks(); late = owed }       // right after two taps: anew, but for what those two still owe
        open = true
    }

    /// The button goes down (`true`) or up, with a finger on a trackpad or without. `keep`: hold it back, it may have to be given back.
    mutating func button(_ down: Bool, touching: Bool) -> Say {
        guard open else { return .pass }
        if down {
            guard !touching else { return .pass }           // pressed with a finger on it: a real click
            holding = true
            downs += 1
            if dropped { return .swallow }
            kept += 1
            return .keep
        }
        if late { late = false; return .swallow }
        guard holding else { return .pass }
        holding = false
        guard dropped else { return .keep }
        if downs > 1 { self = Clicks() }                    // both clicks of the two taps came: the next one is macOS's
        return .swallow
    }

    /// It was two taps: what was held back is dropped, and so is what still comes.
    mutating func twice() { dropped = true }
    /// No second tap came. -> give back what was held
    mutating func end() -> Bool {
        defer { self = Clicks() }
        return open && !dropped && kept > 0
    }
}
