// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// When things are, on a video that stands still in places. Two clocks: the video as it was opened ("video"), and the one that is made
// ("made"), which begins where it was cut and is longer by every moment it stands still. Only numbers here.

import Foundation

struct Times: Equatable {
    struct Hold: Equatable { var at: Double, long: Double }
    let from: Double, to: Double
    let holds: [Hold]
    /// Two times that are closer than this are the same picture.
    static let near = 0.02

    /// `cut`: the part that is kept. Several marks that hold the video at the same picture hold it once, as long as the longest of them.
    init(_ marks: [Mark], cut: ClosedRange<Double>) {
        (from, to) = (cut.lowerBound, cut.upperBound)
        var found: [Hold] = []
        for mark in marks.filter({ $0.holds && $0.length > 0 }).sorted(by: { $0.from < $1.from }) where cut.contains(mark.from) {
            if let last = found.last, mark.from - last.at < Times.near { found[found.count - 1].long = max(last.long, mark.length) }
            else { found.append(Hold(at: mark.from, long: mark.length)) }
        }
        holds = found
    }

    var length: Double { to - from + holds.reduce(0) { $0 + $1.long } }

    /// Video -> made. At a moment where it stands still: when that begins, or (`after`) when it goes on.
    func made(_ time: Double, after: Bool = false) -> Double {
        let inside = min(max(time, from), to)
        var out = inside - from
        for hold in holds where after ? hold.at <= inside + 0.0005 : hold.at < inside - 0.0005 { out += hold.long }
        return out
    }

    /// Made -> video, and whether it stands still then.
    func video(_ made: Double) -> (time: Double, still: Bool) {
        var gone = 0.0
        for hold in holds {
            let begins = hold.at - from + gone
            if made < begins { break }
            if made < begins + hold.long { return (hold.at, true) }
            gone += hold.long
        }
        return (min(max(from + made - gone, from), to), false)
    }

    /// From when to when a mark is seen in the made video. nil: that part was cut off.
    func shows(_ mark: Mark) -> ClosedRange<Double>? {
        if mark.holds, mark.length > 0 {
            guard (from...to).contains(mark.from), let hold = holds.last(where: { $0.at <= mark.from + 0.0005 }) else { return nil }
            let begins = made(hold.at)
            return begins...(begins + mark.length)
        }
        guard mark.to > from, mark.from < to else { return nil }
        var begins = made(mark.from), ends = made(mark.to, after: mark.to >= to)
        if mark.kind == .hide { (begins, ends) = (max(0, begins - Times.spare), min(length, ends + Times.spare)) }
        return ends > begins ? begins...ends : nil
    }

    /// What is hidden is hidden a little sooner and longer: not one picture of the video may show it.
    static let spare = 0.07
    static let comes = 0.35, goes = 0.18

    /// What of the marks is seen at a time of the made video, and how far each is: lines draw themselves, the rest fades in.
    func moments(_ marks: [Mark], at now: Double, moves: Bool = true) -> [Moment] {
        marks.compactMap { mark in
            guard let when = shows(mark), now >= when.lowerBound - 0.0005, now < when.upperBound || when.upperBound >= length - 0.05 else { return nil }
            guard moves, mark.kind != .hide else { return Moment(mark: mark) }
            // A mark that is there from the first picture just is there.
            let long = when.upperBound - when.lowerBound, comes = when.lowerBound < 0.05 ? 0 : min(Times.comes, long / 3), goes = min(Times.goes, long / 4)
            let come = comes > 0 ? min(1, max(0.02, (now - when.lowerBound) / comes)) : 1
            let go = when.upperBound >= length - 0.05 ? 1 : min(1, max(0, (when.upperBound - now) / goes))
            let draws = mark.kind.isInk || mark.kind.isLine || (mark.kind.isArea && mark.style != .filled && mark.kind != .light)
            let soft = 1 - pow(1 - come, 3)
            return Moment(mark: mark, drawn: draws ? soft : 1, alpha: draws ? go : min(come, go))
        }
    }

    static func words(_ seconds: Double) -> String {
        let all = max(0, Int(seconds.rounded(.down)))
        return all >= 3600 ? String(format: "%d:%02d:%02d", all / 3600, all / 60 % 60, all % 60) : String(format: "%d:%02d", all / 60, all % 60)
    }
}
