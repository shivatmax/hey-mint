// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What was copied in the last minutes. In memory only.

import Foundation

/// One thing that was copied.
struct Thing {
    enum Kind: String { case text, link, colour, secret, picture, files }
    var id = 0
    var at = Date()
    var kind: Kind
    /// The same for two copies of the same thing.
    var key: Int
    var text = ""
    /// The clipboard's items as they were: kind of data, data.
    var items: [[(String, Data)]] = []
    var files: [String] = []
    /// A screenshot that was saved as a file: `files` has it, and it is pasted as a picture.
    var shot: UInt64?
    /// A picture's width and height.
    var size: [Int] = []
    /// The app it was copied in.
    var from = ""
    /// The thing that was copied within a minute before it.
    var after: Int?

    var weight: Int { items.reduce(0) { $0 + $1.reduce(0) { $0 + $1.1.count } } }
    var isText: Bool { [.text, .link, .colour, .secret].contains(kind) }
}

@MainActor
final class Shelf {
    /// The last one first.
    private(set) var things: [Thing] = []
    var keep: TimeInterval = 120
    nonisolated static let most = 24, heaviest = 96_000_000
    /// Dictation and other helpers borrow the clipboard for a paste and put back what was there, this quickly.
    nonisolated static let borrow: TimeInterval = 1.3, borrowAll: TimeInterval = 3
    /// Two things copied this soon after each other bring the drop.
    nonisolated static let soon: TimeInterval = 60
    private var count = 0
    private var trail: [(key: Int, at: Date, id: Int?, before: Thing?)] = []

    /// The clipboard changed. `thing`: what is on it now, if it is something to show. `putBack`: Mint borrowed the
    /// clipboard and this is what was on it before.
    func saw(_ key: Int, _ thing: Thing?, putBack: Bool = false, at now: Date = Date()) {
        if !putBack, let last = trail.last, now.timeIntervalSince(last.at) > Shelf.borrow { trail = [last] }
        if let last = trail.indices.last, trail[last].key == key {     // copied once more, or put back between two looks
            if var thing, !putBack, !isShot(thing, now) {
                thing.at = now
                trail[last].id = add(thing)
            }
            trail[last].at = now
            return
        }
        if let start = trail.lastIndex(where: { $0.key == key }), putBack || now.timeIntervalSince(trail[start + 1].at) < Shelf.borrowAll {
            // What was there is back: the ones between were not copied by the user.
            undo(from: start + 1)
            trail[start].at = now                                  // (and what was before that, for when it comes back too)
            return
        }
        // Put back, but not seen before: it was copied just before Mint borrowed the clipboard. The words Mint had there go.
        if putBack, let last = trail.indices.last, things.contains(where: { $0.id == trail[last].id && $0.isText && now.timeIntervalSince($0.at) < Shelf.borrow }) { undo(from: last) }
        guard var thing, !isShot(thing, now) else {
            trail.append((key, now, nil, nil))
            return
        }
        let before = things.first { $0.key == key }
        thing.at = now
        trail.append((key, now, add(thing), before))
    }

    /// The picture of a screenshot that is there already, as a file.
    private func isShot(_ thing: Thing, _ now: Date) -> Bool {
        things.contains { $0.shot != nil && !$0.size.isEmpty && $0.size == thing.size && Shelf.together($0.at, now) }
    }

    private func undo(from first: Int) {
        for step in trail[first...].reversed() {
            things.removeAll { $0.id == step.id }
            if let before = step.before { put(before) }
            for n in things.indices where step.id != nil && things[n].after == step.id {                 // (a screenshot, meanwhile)
                things[n].after = nil
                pair(n)
            }
        }
        trail.removeSubrange(first...)
    }

    /// What Mint Drops itself put on the clipboard.
    func start(from key: Int, at now: Date = Date()) { trail = [(key, now, nil, nil)] }

    /// A screenshot that was saved as a file. A picture that came by the clipboard at the same moment is the same one.
    func shot(_ thing: Thing) {
        var thing = thing
        thing.after = things.first { $0.shot != nil && $0.files == thing.files }?.after
        things.removeAll { $0.shot != nil && $0.files == thing.files }                  // (another one in its place)
        things.removeAll { $0.kind == .picture && $0.shot == nil && !$0.size.isEmpty && $0.size == thing.size && Shelf.together($0.at, thing.at) }
        add(thing)
    }

    /// A screenshot that was there got another name, or was saved again. One that is forgotten stays forgotten.
    func moved(_ thing: Thing) {
        guard let n = things.firstIndex(where: { $0.shot != nil && ($0.shot == thing.shot || $0.files == thing.files) }) else { return }
        (things[n].files, things[n].shot, things[n].size) = (thing.files, thing.shot, thing.size)
    }

    nonisolated private static func together(_ one: Date, _ other: Date) -> Bool { abs(one.timeIntervalSince(other)) < 4 }

    @discardableResult private func add(_ thing: Thing) -> Int {
        count += 1
        var thing = thing
        thing.id = count
        thing.after = thing.after ?? things.first { $0.key == thing.key }?.after              // copied again: still the second one
        things.removeAll { $0.key == thing.key }
        put(thing)
        if let n = things.firstIndex(where: { $0.id == count }) { pair(n); pair(n - 1) }
        var weight = things.reduce(0) { $0 + $1.weight }
        while things.count > 1, things.count > Shelf.most || weight > Shelf.heaviest { weight -= things.removeLast().weight }
        return count
    }

    /// Is this one the second of two that were copied within a minute?
    private func pair(_ n: Int) {
        guard things.indices.contains(n), things.indices.contains(n + 1), things[n].after == nil else { return }
        if things[n].at.timeIntervalSince(things[n + 1].at) <= Shelf.soon { things[n].after = things[n + 1].id }
    }

    private func put(_ thing: Thing) { things.insert(thing, at: things.firstIndex { $0.at <= thing.at } ?? things.count) }

    /// -> When the next one is to be forgotten.
    @discardableResult func forget(at now: Date = Date()) -> Date? {
        things.removeAll { now.timeIntervalSince($0.at) >= keep }
        for n in trail.indices where trail[n].before.map({ now.timeIntervalSince($0.at) >= keep }) == true { trail[n].before = nil }
        return things.last?.at.addingTimeInterval(keep)
    }

    /// The number on the drop; 0: no drop. One thing that is copied and pasted needs none. Two within a minute do, until the
    /// second one is forgotten.
    var due: Int { things.contains { $0.after != nil } ? things.count : 0 }

    func clear() {
        things = []
        for n in trail.indices { trail[n].before = nil }
    }
}
