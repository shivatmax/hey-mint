// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The cards about the world outside: weather, this day in history, the moon.

import AppKit

final class WeatherCard: Card {
    private var city: City? { sample ? City(name: "Lisbon", region: "Portugal", lat: 38.7, lon: -9.1) : City.read(self["city"]) }

    override func look() {
        guard !sample, let city else { return }
        Forecast.shared.look(city) { [weak self] in self?.redraw(); self?.replan() }
    }

    override func next(_ now: Date) -> Date? {
        guard let city else { return nil }
        return now + (Forecast.shared.failed(city) ? Forecast.again + 5 : Forecast.every + 5)
    }

    static func made() -> Weather {
        // (in small steps with their types: in one expression it is too much for an older Swift to check)
        let hour: Date = Say.calendar.dateInterval(of: .hour, for: Say.now)?.start ?? Say.now, day: Date = Say.calendar.startOfDay(for: Say.now)
        let warm: [Double] = [21, 22, 23, 23, 22, 20, 18], codes: [Int] = [2, 1, 0, 0, 2, 3, 61]
        let week: [(high: Double, low: Double, code: Int)] = [(23, 14, 2), (24, 15, 0), (20, 13, 61), (19, 12, 3), (22, 12, 1), (23, 14, 0), (21, 13, 80)]
        var made = Weather(degrees: 21, feels: 22, wind: 11, code: 2, day: true, hours: [], days: [], zone: TimeZone.current.identifier, asked: Say.now)
        for n in warm.indices { made.hours.append(.init(at: hour + Double(n) * 3600, degrees: warm[n], code: codes[n], day: n < 6)) }
        for (n, one) in week.enumerated() { made.days.append(.init(at: day + Double(n) * 86400, high: one.high, low: one.low, code: one.code)) }
        return made
    }

    static func say(_ degrees: Double, _ unit: String) -> String { "\(Int((Say.fahrenheit(unit) ? degrees * 9 / 5 + 32 : degrees).rounded()))°" }
    private func say(_ degrees: Double) -> String { WeatherCard.say(degrees, self["unit"]) }

    private func sky(_ c: Canvas, _ code: Int, _ day: Bool, _ size: CGFloat, _ x: CGFloat, _ y: CGFloat, _ color: NSColor? = nil) {
        c.symbol(Weather.look(code, day: day).1, size, color ?? c.palette.accent, center: NSPoint(x: x, y: y))
    }

    override func draw(_ c: Canvas) {
        guard let city else { return c.empty("cloud.sun.fill", "Weather for which city?", button: "Choose") { [weak self] in self?.edit() } }
        guard let have = sample ? WeatherCard.made() : Forecast.shared.got[Forecast.shared.key(city)] else {
            return c.empty("cloud.fill", Forecast.shared.failed(city) ? "No answer yet. It tries again soon" : "Asking for the weather…")
        }
        let now = Say.now, zone = TimeZone(identifier: have.zone) ?? .autoupdatingCurrent, (words, _) = Weather.look(have.code, day: have.day)
        var there = Say.calendar
        there.timeZone = zone
        let days = have.days.filter { there.startOfDay(for: $0.at) >= there.startOfDay(for: now) }, today = days.first
        let wind = Measurement(value: have.wind, unit: UnitSpeed.kilometersPerHour).formatted(.measurement(width: .abbreviated, usage: .wind, numberFormatStyle: .number.precision(.fractionLength(0))))
        let range = self["line"] == "feels" ? "Feels like \(say(have.feels))" : self["line"] == "wind" ? "Wind \(wind)" : today.map { "↑\(say($0.high)) ↓\(say($0.low))" } ?? "", small = size == .small
        let old = !sample && now.timeIntervalSince(have.asked) > 3 * 3600
        c.fill(Shape.sun.path(in: CGRect(x: small ? c.size.width - 68 : 14, y: small ? 14 : 14, width: small ? 56 : 76, height: small ? 56 : 76)), c.palette.accent)
        sky(c, have.code, have.day, small ? 21 : 29, small ? c.size.width - 40 : 52, small ? 42 : 52, c.palette.onAccent)
        if small {
            c.text(say(have.degrees), 40, .black, c.palette.accent, in: CGRect(x: 15, y: 16, width: 78, height: 52), fit: true, middle: true)
            c.text(city.name, 15, .heavy, in: CGRect(x: 15, y: 90, width: c.size.width - 30, height: 20))
            c.text(words, 12.5, .semibold, in: CGRect(x: 15, y: 110, width: c.size.width - 30, height: 17))
            c.text(old ? "From \(Say.date(have.asked, "jmm"))" : range, 12.5, .semibold, c.palette.faint, in: CGRect(x: 15, y: 128, width: c.size.width - 30, height: 17))
            return
        }
        c.text(say(have.degrees), 46, .black, c.palette.accent, in: CGRect(x: 104, y: 20, width: 100, height: 62), fit: true, middle: true)
        let right = CGRect(x: 196, y: 20, width: c.size.width - 212, height: 20)
        c.text(city.name, 15, .heavy, in: right, align: .right)
        c.text(words, 12.5, .semibold, in: right.offsetBy(dx: 0, dy: 20), align: .right)
        c.text(old ? "From \(Say.date(have.asked, "jmm"))" : range, 12.5, .semibold, c.palette.faint, in: right.offsetBy(dx: 0, dy: 38), align: .right)
        let hours = have.hours.filter { $0.at > now - 3600 }.prefix(6), wide = (c.size.width - 28) / 6
        for (n, hour) in hours.enumerated() {
            let x = 14 + CGFloat(n) * wide, box = CGRect(x: x, y: 97, width: wide, height: 16)
            c.text(n == 0 ? "Now" : WeatherCard.hour(hour.at, zone), 11, .semibold, c.palette.faint, in: box, align: .center, fit: true, silent: true)
            sky(c, hour.code, hour.day, 14, x + wide / 2, 123, c.palette.ink)
            c.text(say(n == 0 ? have.degrees : hour.degrees), 12.5, .bold, in: box.offsetBy(dx: 0, dy: 38), align: .center, silent: true)
        }
        guard size == .large else { return }
        let list = days.dropFirst().prefix(5), low = list.map(\.low).min() ?? 0, high = list.map(\.high).max() ?? 1, span = max(1, high - low)
        for (n, day) in list.enumerated() {
            let y = 168 + CGFloat(n) * 33, line = CGRect(x: 20, y: y, width: 70, height: 28), from = CGFloat((day.low - low) / span), to = CGFloat((day.high - low) / span)
            c.text(Say.date(day.at, "EEE", zone: zone), 13, .bold, in: line, middle: true)
            sky(c, day.code, true, 14, 92, y + 14, c.palette.ink)
            c.text(say(day.low), 12.5, .semibold, c.palette.faint, in: CGRect(x: 112, y: y, width: 36, height: 28), align: .right, middle: true)
            let track = CGRect(x: 158, y: y + 11, width: 118, height: 6)
            c.pill(track, c.palette.track)
            c.pill(CGRect(x: track.minX + track.width * from, y: track.minY, width: max(6, track.width * (to - from)), height: 6), c.palette.accent)
            c.text(say(day.high), 12.5, .bold, in: CGRect(x: 284, y: y, width: 40, height: 28), align: .right, middle: true)
        }
    }

    static func hour(_ at: Date, _ zone: TimeZone) -> String { Say.date(at, "j", zone: zone) }
}

final class HistoryCard: Card {
    private var at = 0
    private var list: [Past] {
        sample ? [Past(year: 1968, text: "Apollo 8 enters orbit around the Moon: its crew are the first people to do so.", link: "")] : History.shared.got?.day == Say.key(Say.now) ? History.shared.got?.list ?? [] : []
    }

    override func look() { if !sample { History.shared.look(Say.now) { [weak self] in self?.redraw(); self?.replan() } } }
    override func next(_ now: Date) -> Date? { list.isEmpty ? now + Forecast.again + 5 : Say.midnight(now) }

    override func draw(_ c: Canvas) {
        let all = list, now = Say.now
        guard !all.isEmpty else {
            return c.empty("clock.arrow.circlepath", History.shared.failed ? "Wikipedia doesn't answer. It tries again soon" : "Asking Wikipedia…")
        }
        let one = all[at % all.count], room = c.head("clock.arrow.circlepath", Say.date(now, "dMMMM"), shape: .cookie12), large = size == .large
        if all.count > 1 {
            c.button("next", "chevron.right", "Another one", CGRect(x: c.size.width - 44, y: 14, width: 30, height: 30)) { [weak self] in self?.at += 1; self?.redraw() }
        }
        c.text(one.year < 0 ? "\(-one.year) BC" : String(one.year), large ? 64 : 34, .black, c.palette.accent, in: CGRect(x: room.minX, y: room.minY + (large ? 6 : -4), width: room.width, height: large ? 76 : 40), fit: true)
        let top = room.minY + (large ? 88 : 36)
        c.text(one.text, large ? 17 : 13, .semibold, in: CGRect(x: room.minX, y: top, width: room.width, height: room.maxY - top - (large ? 38 : -4)), lines: 0)
        let years = Say.calendar.component(.year, from: now) - one.year
        c.text("\(Say.number(years)) years ago", 12, .semibold, c.palette.faint, in: CGRect(x: large ? room.minX : room.midX, y: large ? room.maxY - 22 : room.minY + 8, width: large ? 160 : room.width / 2, height: 18), align: large ? .left : .right)
        if let url = URL(string: one.link), !one.link.isEmpty {
            if large {
                c.wordButton("read", "Read more", center: NSPoint(x: room.maxX - 50, y: room.maxY - 14), main: false) { NSWorkspace.shared.open(url) }
            } else {
                c.hit("read", CGRect(x: room.minX, y: top, width: room.width, height: room.maxY - top), "Read more on Wikipedia") { NSWorkspace.shared.open(url) }
            }
        }
    }
}

/// Where the moon is on its way from new (0°) over full (180°) to new. Good to about half a degree: an hour.
enum Moon {
    static func turn(_ date: Date) -> Double {
        let t = (date.timeIntervalSince1970 / 86400 + 2440587.5 - 2451545) / 36525, one = Double.pi / 180
        let d = 297.8501921 + 445267.1114034 * t, sun = (357.5291092 + 35999.0502909 * t) * one, moon = (134.9633964 + 477198.8675055 * t) * one
        let far = d * one
        let turn = d + 6.289 * sin(moon) - 2.1 * sin(sun) + 1.274 * sin(2 * far - moon) + 0.658 * sin(2 * far) + 0.214 * sin(2 * moon) + 0.11 * sin(far)
        return (turn.truncatingRemainder(dividingBy: 360) + 360).truncatingRemainder(dividingBy: 360)
    }

    /// When it next comes to `turn` (0: new moon, 180: full moon).
    static func next(_ goal: Double, after: Date) -> Date {
        func ahead(_ date: Date) -> Double { (goal - turn(date) + 720).truncatingRemainder(dividingBy: 360) }
        var date = after + 3600
        for _ in 0..<12 {
            let left = ahead(date)
            if left < 0.01 || left > 359.99 { break }
            date += (left > 300 && date > after + 86400 ? left - 360 : left) / 12.1907 * 86400
        }
        return date
    }

    static func name(_ turn: Double) -> String {
        switch turn {
        case ..<6, 354...: return "New moon"
        case ..<84: return "Waxing crescent"
        case ..<96: return "First quarter"
        case ..<174: return "Waxing moon"
        case ..<186: return "Full moon"
        case ..<264: return "Waning moon"
        case ..<276: return "Last quarter"
        default: return "Waning crescent"
        }
    }

    static func light(_ turn: Double) -> Double { (1 - cos(turn * .pi / 180)) / 2 }
}

final class MoonCard: Card {
    override func next(_ now: Date) -> Date? { min(now + 3 * 3600, Say.midnight(now)) }

    override func draw(_ c: Canvas) {
        let now = Say.now, turn = Moon.turn(now), small = size == .small, side: CGFloat = small ? 92 : 124
        let sky = CGRect(x: small ? c.size.width / 2 - side / 2 : 20, y: small ? 15 : 20, width: side, height: side)
        let box = sky.insetBy(dx: side * 0.07, dy: side * 0.07), radius = box.width / 2
        c.fill(NSBezierPath(ovalIn: sky), c.palette.dark ? c.palette.soft : c.palette.accent)
        // The lit part: half a circle on one side, half an ellipse for the edge of the shadow.
        let right = (turn < 180) != (self["from"] == "south"), edge = cos(turn * .pi / 180), lit = NSBezierPath()
        for step in 0...60 {
            let up = Double(step) / 60 * .pi, x = sin(up) * radius, y = -cos(up) * radius
            let point = NSPoint(x: box.midX + (right ? x : -x), y: box.midY + y)
            step == 0 ? lit.move(to: point) : lit.line(to: point)
        }
        for step in stride(from: 60, through: 0, by: -1) {
            let up = Double(step) / 60 * .pi, x = sin(up) * radius * edge, y = -cos(up) * radius
            lit.line(to: NSPoint(x: box.midX + (right ? x : -x), y: box.midY + y))
        }
        lit.close()
        c.fill(lit, c.palette.dark ? c.palette.ink : c.palette.onAccent)
        for (x, y, wide) in [(0.32, 0.3, 0.16), (0.6, 0.55, 0.22), (0.36, 0.68, 0.1), (0.66, 0.24, 0.09)] {
            c.fill(NSBezierPath(ovalIn: CGRect(x: box.minX + box.width * x, y: box.minY + box.width * y, width: box.width * wide, height: box.width * wide)), c.palette.accent.withAlphaComponent(0.16))
        }
        let name = Moon.name(turn), light = "\(Int((Moon.light(turn) * 100).rounded()))% lit"
        if small {
            c.text(name, 14, .heavy, in: CGRect(x: 8, y: 113, width: c.size.width - 16, height: 19), align: .center, fit: true)
            c.text(light, 12, .semibold, c.palette.faint, in: CGRect(x: 8, y: 132, width: c.size.width - 16, height: 17), align: .center)
            return
        }
        let x = sky.maxX + 20, wide = c.size.width - x - 16
        c.text(name, 19, .heavy, in: CGRect(x: x, y: 26, width: wide, height: 26), fit: true)
        c.text(light, 13, .semibold, c.palette.accent, in: CGRect(x: x, y: 51, width: wide, height: 18))
        for (n, (words, goal)) in [("Full moon", 180.0), ("New moon", 0.0)].enumerated() {
            let y = 86 + CGFloat(n) * 28, date = Moon.next(goal, after: now)
            c.text(words, 12.5, .semibold, c.palette.faint, in: CGRect(x: x, y: y, width: 74, height: 18))
            c.text(Say.date(date, "EEEdMMM"), 12.5, .bold, in: CGRect(x: x + 68, y: y, width: wide - 68, height: 18), align: .right, fit: true)
        }
    }
}
