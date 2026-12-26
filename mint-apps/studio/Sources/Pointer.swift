// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Where the pointer was during a recording. The recording itself has no pointer in it, so it can be drawn afterwards: bigger, smoother,
// or not at all. One line of JSON per event, written while it records, so a recording that broke off still has it.
// Of the keyboard it knows when something was typed, and shortcuts such as ⌘K. Never what was typed.

import Foundation

struct Pointer {
    struct Move: Equatable { var at, x, y: Double }                        // x, y: parts of what was recorded, from the top left
    struct Press { var at, x, y: Double; var up: Double; var isIn = true }      // isIn: inside what was recorded, not beside it
    struct Key { var at: Double; var words: String }            // words: "" for typing
    struct Look { var at: Double; var id: Int }
    struct Shape { var file: String; var wide, high, hotX, hotY: Double }           // in points
    struct Place { var at: Double; var inside: [Double]; var screen: [Double] }     // where the content is in the picture (0…1), and on the screen (points)

    var moves: [Move] = [], presses: [Press] = [], keys: [Key] = [], looks: [Look] = [], shapes: [Int: Shape] = [:], places: [Place] = []
    var late: [String: Double] = [:]                            // the files beside the picture, and how late they begin

    /// Lines: ["m",t,x,y] ["d",t,x,y] ["u",t] ["k",t,words] ["s",t,id,file,w,h,hx,hy] (a new shape) ["l",t,id] (it is used) ["p",t,ix,iy,iw,ih,sx,sy,sw,sh] ["b",t,file]
    init(_ text: String) {
        var raw: [(kind: String, at: Double, x: Double, y: Double)] = []
        for line in text.split(separator: "\n") {
            guard let row = try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [Any], row.count > 1, let kind = row[0] as? String, let at = (row[1] as? NSNumber)?.doubleValue else { continue }
            func number(_ n: Int) -> Double { n < row.count ? (row[n] as? NSNumber)?.doubleValue ?? 0 : 0 }
            switch kind {
            case "m", "d", "u": raw.append((kind, at, number(2), number(3)))
            case "k": keys.append(Key(at: at, words: row.count > 2 ? row[2] as? String ?? "" : ""))
            case "s" where row.count > 7: shapes[Int(number(2))] = Shape(file: row[3] as? String ?? "", wide: number(4), high: number(5), hotX: number(6), hotY: number(7))
            case "l": looks.append(Look(at: at, id: Int(number(2))))
            case "b": if row.count > 2, let file = row[2] as? String { late[file] = at }
            case "p" where row.count > 9: places.append(Place(at: at, inside: (2...5).map(number), screen: (6...9).map(number)))
            default: break
            }
        }
        // from points on the screen to parts of the picture: the window that was recorded may have moved
        var n = 0
        for one in raw.sorted(by: { $0.at < $1.at }) {
            while n + 1 < places.count, places[n + 1].at <= one.at { n += 1 }
            guard places.indices.contains(n), places[n].screen[2] > 0, places[n].screen[3] > 0 else { continue }
            let on = places[n].screen, fits = Self.fitted(places[n].inside)
            let partX = (one.x - on[0]) / on[2], partY = (one.y - on[1]) / on[3], isIn = partX >= 0 && partX <= 1 && partY >= 0 && partY <= 1
            let x = fits.minX + partX * fits.width, y = fits.minY + partY * fits.height
            switch one.kind {
            case "u": if let last = presses.indices.last, presses[last].up < 0 { presses[last].up = max(one.at, presses[last].at) }
            case "d":
                moves.append(Move(at: one.at, x: x, y: y))
                presses.append(Press(at: one.at, x: x, y: y, up: -1, isIn: isIn))
            default: moves.append(Move(at: one.at, x: x, y: y))
            }
        }
        for n in presses.indices where presses[n].up < 0 { presses[n].up = presses[n].at + 0.12 }
    }

    init() {}

    /// Where the content is shown in the whole picture (parts of it, from the top left). A window that got another shape while it was recorded
    /// keeps that shape: it is as large as fits, in the middle. (As all of it is seen of nearly all: a pixel of difference is none.)
    static func fitted(_ inside: [Double]) -> CGRect {
        guard inside.count == 4, inside[2] > 0, inside[3] > 0, abs(inside[2] / inside[3] - 1) > 0.012 else { return CGRect(x: 0, y: 0, width: 1, height: 1) }
        let part = 1 / max(inside[2], inside[3]), wide = inside[2] * part, high = inside[3] * part
        return CGRect(x: (1 - wide) / 2, y: (1 - high) / 2, width: wide, height: high)
    }

    func place(at time: Double) -> Place? { places.last { $0.at <= time + 1e-6 } ?? places.first }

    /// Which shape it had.
    func look(at time: Double) -> Int? {
        var low = 0, high = looks.count
        while low < high { let mid = (low + high) / 2; if looks[mid].at <= time { low = mid + 1 } else { high = mid } }
        return low > 0 ? looks[low - 1].id : looks.first?.id
    }
}

/// The pointer's way, smoothed, 60 times a second.
struct Way {
    static let rate = 60.0
    private(set) var x: [Float] = [], y: [Float] = [], used: [Float] = []       // used: s since it last moved or clicked
    let presses: [Pointer.Press]

    init(_ pointer: Pointer, length: Double, smooth: Double) {
        presses = pointer.presses
        guard let first = pointer.moves.first, length > 0 else { return }
        let count = Int(length * Self.rate) + 2
        var rawX = [Double](repeating: first.x, count: count), rawY = [Double](repeating: first.y, count: count), n = 0
        used = [Float](repeating: 0, count: count)
        var moved = first.at
        for i in 0..<count {
            let at = Double(i) / Self.rate
            while n + 1 < pointer.moves.count, pointer.moves[n + 1].at <= at {
                n += 1
                let a = pointer.moves[n - 1], b = pointer.moves[n]
                if abs(a.x - b.x) + abs(a.y - b.y) > 0.0008 { moved = b.at }
            }
            let a = pointer.moves[n]
            if n + 1 < pointer.moves.count, at > a.at {
                let b = pointer.moves[n + 1], gap = b.at - a.at
                // (after a rest the next event is far away: it stood still until just before)
                let part = gap > 0.1 ? max(0, (at - (b.at - 0.03)) / 0.03) : gap > 0 ? (at - a.at) / gap : 0
                (rawX[i], rawY[i]) = (a.x + (b.x - a.x) * part, a.y + (b.y - a.y) * part)
            } else { (rawX[i], rawY[i]) = (a.x, a.y) }
            used[i] = Float(max(0, at - moved))
        }
        for press in presses {
            let first = max(0, Int(press.at * Self.rate))
            guard first < count else { continue }                   // (the pointer's log may go on a little longer than the picture)
            for i in first..<min(count, first + Int(20 * Self.rate)) {
                let since = Float(max(0, Double(i) / Self.rate - press.up))
                if used[i] <= since { break }
                used[i] = since
            }
        }
        x = rawX.map { Float($0) }
        y = rawY.map { Float($0) }
        guard smooth > 0.01 else { return }
        // A moving average with a soft edge, three times. It reaches less far near a click, so the pointer is where it clicked, when it clicked.
        let most = 0.02 + 0.13 * smooth
        var reach = [Double](repeating: most, count: count)
        for press in presses {
            let from = max(0, Int((press.at - most * 3) * Self.rate)), to = min(count - 1, Int((press.up + most * 3) * Self.rate))
            guard from <= to else { continue }
            for i in from...to {
                let at = Double(i) / Self.rate, off = at < press.at ? press.at - at : at > press.up ? at - press.up : 0
                reach[i] = min(reach[i], off * 0.4)
            }
        }
        var (nowX, nowY) = (rawX, rawY)
        for _ in 0..<3 {
            var sumX = [0.0], sumY = [0.0]
            sumX.reserveCapacity(count + 1); sumY.reserveCapacity(count + 1)
            for i in 0..<count { sumX.append(sumX[i] + nowX[i]); sumY.append(sumY[i] + nowY[i]) }
            func mean(_ sum: [Double], _ now: [Double], _ i: Int, _ wide: Double) -> Double {
                let whole = min(Int(wide), i, count - 1 - i), rest = min(1, wide - Double(whole))
                var total = sum[i + whole + 1] - sum[i - whole], weight = Double(2 * whole + 1)
                if rest > 0, i - whole - 1 >= 0, i + whole + 1 < count { total += rest * (now[i - whole - 1] + now[i + whole + 1]); weight += 2 * rest }
                return total / weight
            }
            var outX = nowX, outY = nowY
            for i in 0..<count { let wide = reach[i] * Self.rate; outX[i] = mean(sumX, nowX, i, wide); outY[i] = mean(sumY, nowY, i, wide) }
            (nowX, nowY) = (outX, outY)
        }
        x = nowX.map { Float($0) }
        y = nowY.map { Float($0) }
    }

    var isEmpty: Bool { x.isEmpty }

    func at(_ time: Double) -> (x: Double, y: Double) {
        guard !x.isEmpty else { return (0.5, 0.5) }
        let i = min(max(0, time * Self.rate), Double(x.count - 1)), n = Int(i), m = min(n + 1, x.count - 1), part = Float(i - Double(n))
        return (Double(x[n] + (x[m] - x[n]) * part), Double(y[n] + (y[m] - y[n]) * part))
    }

    func rest(_ time: Double) -> Double { used.isEmpty ? 0 : Double(used[min(used.count - 1, max(0, Int(time * Self.rate)))]) }

    /// The click at this moment, or the last one, and how long ago it was.
    func press(_ time: Double) -> (press: Pointer.Press, since: Double)? {
        var low = 0, high = presses.count
        while low < high { let mid = (low + high) / 2; if presses[mid].at <= time { low = mid + 1 } else { high = mid } }
        return low > 0 ? (presses[low - 1], time - presses[low - 1].at) : nil
    }
}

/// Zooms made from what was done: each group of clicks, or a time of typing, gets one.
enum AutoZoom {
    static let before = 0.45, after = 1.6, together = 2.6, least = 1.2

    static func zooms(_ pointer: Pointer, source: String, length: Double, scale: Double = 1.8) -> [Zoom] {
        struct Doing { var at, x, y: Double }
        var doing = pointer.presses.filter(\.isIn).map { Doing(at: $0.at, x: $0.x, y: $0.y) }
        // typing happens where the last click was
        for key in pointer.keys where key.words.isEmpty {
            if let last = pointer.presses.last(where: { $0.at <= key.at }), last.isIn, key.at - last.at < 30 { doing.append(Doing(at: key.at, x: last.x, y: last.y)) }
        }
        doing.sort { $0.at < $1.at }
        var groups: [[Doing]] = []
        for one in doing {
            if let last = groups.last?.last, one.at - last.at <= together { groups[groups.count - 1].append(one) } else { groups.append([one]) }
        }
        var out: [Zoom] = []
        for group in groups {
            guard let first = group.first, let last = group.last else { continue }
            let xs = group.map(\.x), ys = group.map(\.y), wide = max(xs.max()! - xs.min()!, ys.max()! - ys.min()!)
            // clicks all over the screen: less zoom, or none
            let fits = min(scale, 0.8 / max(wide, 0.01))
            guard fits >= 1.25 else { continue }
            var zoom = Zoom(source: source, from: max(0, first.at - before), to: min(length, last.at + after), scale: (fits * 20).rounded() / 20, auto: true)
            (zoom.x, zoom.y) = ((xs.min()! + xs.max()!) / 2, (ys.min()! + ys.max()!) / 2)
            if zoom.to - zoom.from < least { zoom.to = min(length, zoom.from + least) }
            guard zoom.to - zoom.from >= 0.8 else { continue }
            // a short way out and in again only makes dizzy
            if let before = out.last, zoom.from - before.to < 1.4 {
                out[out.count - 1].to = zoom.to
                out[out.count - 1].scale = min(before.scale, zoom.scale)
            } else { out.append(zoom) }
        }
        return out
    }

    /// Times in which nothing happens: no pointer, no keys. For recordings of the screen.
    static func still(_ pointer: Pointer, length: Double, least: Double = 1.5) -> [Stretch] {
        var busy = pointer.presses.map(\.at) + pointer.keys.map(\.at), last: Pointer.Move?
        for move in pointer.moves {
            if let was = last, abs(was.x - move.x) + abs(was.y - move.y) < 0.004 { continue }
            busy.append(move.at)
            last = move
        }
        var out: [Stretch] = [], from = 0.0
        for at in busy.sorted() + [length] {
            if at - from >= least { out.append((from == 0 ? 0 : from + 0.3)...max(from + 0.3, at == length ? at : at - 0.3)) }
            from = max(from, at)
        }
        return out
    }
}

/// How the camera moves over the picture, in the time of the timeline: soft at every zoom, and at every cut.
struct Camera {
    static let rate = 60.0
    private(set) var zoom: [Float] = [], x: [Float] = [], y: [Float] = []

    /// How much of the footage's picture is in view at zoom 1, for shapes the picture doesn't fit in (Frame.fill). 1, 1: all of it.
    init(_ project: Project, ways: [String: Way], gaze: [String: [Pointer.Move]] = [:], view: (Source) -> (Double, Double), inside: (Source, Double, Double) -> (Double, Double)) {
        let long = project.long
        guard long > 0, !project.isPicture || !project.zooms.isEmpty else { return }
        let count = Int(long * Self.rate) + 2, step = 1 / Self.rate, pull = project.pace == "slow" ? 3.4 : project.pace == "quick" ? 7.5 : 5.0
        var bySource: [String: [Zoom]] = [:]
        for zoom in project.zooms { bySource[zoom.source, default: []].append(zoom) }
        zoom.reserveCapacity(count); x.reserveCapacity(count); y.reserveCapacity(count)
        var z = (now: 0.0, fast: 0.0), px = (now: 0.5, fast: 0.0), py = (now: 0.5, fast: 0.0), aim = (0.5, 0.5), was: String?
        var starts = project.starts, clip = 0
        starts.append(long)
        func spring(_ value: inout (now: Double, fast: Double), to: Double, _ pull: Double) {
            let a = value.now - to, b = value.fast + pull * a, fall = exp(-pull * step)
            value.now = to + (a + b * step) * fall
            value.fast = (value.fast - pull * b * step) * fall
        }
        for i in 0..<count {
            let at = min(Double(i) * step, long)
            while clip + 1 < project.clips.count, at >= starts[clip + 1] { clip += 1 }
            let piece = project.clips[clip], time = piece.from + (at - starts[clip]) * piece.speed
            guard let source = project.source(piece.source) else { zoom.append(1); x.append(0.5); y.append(0.5); continue }
            let new = was != source.id
            let on = bySource[source.id]?.last { time >= $0.from && time < $0.to }
            let scale = on?.scale ?? 1, part = view(source)
            let (wide, high) = (part.0 / scale, part.1 / scale)
            var to = aim
            if on != nil || part.0 < 0.999 || part.1 < 0.999 {
                if let on, !on.follow || ways[source.id]?.isEmpty != false { to = inside(source, on.x, on.y) }
                else if let way = ways[source.id], !way.isEmpty {
                    // it follows only when the pointer leaves the middle of what is in view
                    let spot = way.at(time), here = inside(source, spot.x, spot.y)
                    if on != nil, z.now < 0.05 || new { to = here } else {
                        let (roomX, roomY) = (wide * 0.22, high * 0.22)
                        to = (min(max(aim.0, here.0 - roomX), here.0 + roomX), min(max(aim.1, here.1 - roomY), here.1 + roomY))
                    }
                } else if let looks = gaze[source.id], !looks.isEmpty {
                    let next = looks.firstIndex { $0.at > time } ?? looks.count, look = looks[max(0, next - 1)]
                    to = inside(source, look.x, look.y)
                } else { to = (0.5, 0.5) }
            }
            aim = (min(max(to.0, wide / 2), 1 - wide / 2), min(max(to.1, high / 2), 1 - high / 2))
            if new {
                (z, px, py) = ((log(scale), 0), (aim.0, 0), (aim.1, 0))
                was = source.id
            }
            spring(&z, to: log(scale), pull)
            // when it begins to zoom it goes straight for the place, not from the middle
            spring(&px, to: aim.0, z.now < 0.02 && on != nil ? 60 : pull * 0.9)
            spring(&py, to: aim.1, z.now < 0.02 && on != nil ? 60 : pull * 0.9)
            zoom.append(Float(exp(z.now))); x.append(Float(px.now)); y.append(Float(py.now))
        }
    }

    init() {}

    func at(_ time: Double) -> (zoom: Double, x: Double, y: Double) {
        guard !zoom.isEmpty else { return (1, 0.5, 0.5) }
        let i = min(max(0, time * Self.rate), Double(zoom.count - 1)), n = Int(i), m = min(n + 1, zoom.count - 1), part = Float(i - Double(n))
        func between(_ list: [Float]) -> Double { Double(list[n] + (list[m] - list[n]) * part) }
        return (between(zoom), between(x), between(y))
    }
}
