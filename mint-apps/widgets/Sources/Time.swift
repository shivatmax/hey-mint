// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The cards about time: clock, other cities, countdown, days since, how far the year is.

import AppKit

/// A clock face: a soft shape and two hands with round ends.
@MainActor
func face(_ c: Canvas, _ rect: CGRect, _ date: Date, zone: TimeZone? = nil, radii: [Double], fill: NSColor, seconds: Bool = false, marks: Bool = false) {
    var calendar = Say.calendar
    if let zone { calendar.timeZone = zone }
    let part = calendar.dateComponents([.hour, .minute, .second], from: date), radius = rect.width / 2
    let minute = Double(part.minute ?? 0), hour = Double((part.hour ?? 0) % 12) + minute / 60
    c.fill(Shape.path(radii, in: rect), fill)
    func at(_ turn: Double, _ far: CGFloat) -> NSPoint {
        NSPoint(x: rect.midX + sin(turn * 2 * .pi) * far, y: rect.midY - cos(turn * 2 * .pi) * far)
    }
    if marks {
        for n in 0..<12 {
            let spot = at(Double(n) / 12, radius * 0.72), wide: CGFloat = n % 3 == 0 ? 5 : 3
            c.fill(NSBezierPath(ovalIn: CGRect(x: spot.x - wide / 2, y: spot.y - wide / 2, width: wide, height: wide)), c.palette.faint.withAlphaComponent(0.7))
        }
    }
    func hand(_ turn: Double, _ long: CGFloat, _ wide: CGFloat, _ color: NSColor) {
        let path = NSBezierPath()
        path.move(to: NSPoint(x: rect.midX, y: rect.midY))
        path.line(to: at(turn, long))
        path.lineCapStyle = .round
        c.line(path, color, wide)
    }
    hand(minute / 60, radius * 0.60, radius * 0.13, c.palette.accent.withAlphaComponent(c.palette.dark ? 0.62 : 0.5))
    hand(hour / 12, radius * 0.38, radius * 0.17, c.palette.accent)
    if seconds {
        let spot = at(Double(part.second ?? 0) / 60, radius * 0.72), wide = radius * 0.13
        c.fill(NSBezierPath(ovalIn: CGRect(x: spot.x - wide / 2, y: spot.y - wide / 2, width: wide, height: wide)), c.palette.ink)
    }
}

final class ClockCard: Card {
    static let looks = [("analog", "Hands"), ("stacked", "Big digits"), ("plain", "One line")]
    static let shapes = Shape.allCases.map { ($0.rawValue, $0.name) }
    private var from: [Double]?, part = 1.0

    private var shape: Shape { Shape(rawValue: self["shape"]) ?? .cookie9 }
    private var hands: Bool { self["look"] == "analog" }
    private var seconds: Bool { self["seconds"] == "on" }
    override var bare: Bool { hands && size != .medium }
    override func offers(_ option: Option) -> Bool {
        switch option.key {
        case "shape", "seconds": return hands
        case "hours": return !bare
        case "date": return !bare && (self["look"] != "stacked" || size != .small)
        default: return true
        }
    }

    override func next(_ now: Date) -> Date? {
        seconds && hands ? Date(timeIntervalSince1970: now.timeIntervalSince1970.rounded(.down) + 1.01) : Say.nextMinute(now)
    }

    private var radii: [Double] { from.map { Shape.between($0, shape.radii, part) } ?? shape.radii }

    /// A click gives it the next shape.
    private func turn() {
        from = radii
        part = 0
        let all = Shape.allCases
        self["shape"] = all[((all.firstIndex(of: shape) ?? 0) + 1) % all.count].rawValue
        save()
        animate(0.5) { [weak self] in
            self?.part = $0
            if $0 == 1 { self?.from = nil }
        }
    }

    override func draw(_ c: Canvas) {
        let now = Say.now, (hour, minute) = Say.clock(now, hours: self["hours"]), dated = self["date"] == "on", day = Say.date(now, "EEEEdMMMM")
        let half = Say.half(now, zone: .autoupdatingCurrent, hours: self["hours"])
        c.say("\(hour):\(minute)" + (half.isEmpty ? "" : " " + half))
        if hands {
            let side = min(c.size.width, c.size.height), medium = size == .medium
            let room = medium ? CGRect(x: 14, y: 14, width: side - 28, height: side - 28) : c.rect.insetBy(dx: 1, dy: 1)
            face(c, room, now, radii: radii, fill: medium ? c.palette.soft : c.palette.card, seconds: seconds, marks: size == .large)
            c.hit("shape", room, "Change the shape") { [weak self] in self?.turn() }
            if medium {
                let rest = CGRect(x: side + 8, y: 0, width: c.size.width - side - 24, height: c.size.height)
                c.text("\(hour):\(minute)", 52, .heavy, c.palette.accent, in: CGRect(x: rest.minX, y: dated ? 38 : 52, width: rest.width, height: 60), fit: true, silent: true)
                guard dated else { return }
                c.text(Say.date(now, "EEEE"), 15, .bold, in: CGRect(x: rest.minX, y: 98, width: rest.width, height: 20), fit: true)
                c.text(Say.date(now, "dMMMM"), 13, .medium, c.palette.faint, in: CGRect(x: rest.minX, y: 117, width: rest.width, height: 18), fit: true)
            }
            return
        }
        if self["look"] == "stacked", size == .medium {           // side by side, each on its own piece
            let high: CGFloat = dated ? 104 : 128, wide = (c.size.width - 38) / 2
            for (n, words) in [hour, minute].enumerated() {
                let box = CGRect(x: 15 + CGFloat(n) * (wide + 8), y: 15, width: wide, height: high)
                c.pill(box, n == 0 ? c.palette.accent : c.palette.soft, corner: max(8, c.corner - 8))
                c.text(words, high * 0.86, .black, n == 0 ? c.palette.onAccent : c.palette.accent, in: box.insetBy(dx: 6, dy: 0), align: .center, fit: true, middle: true, silent: true)
            }
            if dated { c.text(day, 14, .semibold, in: CGRect(x: 16, y: 122, width: c.size.width - 32, height: 22), align: .center, fit: true, middle: true) }
            return
        }
        if self["look"] == "stacked" {
            let big = size == .large, high = c.size.height * (big ? 0.40 : 0.43), top = big ? c.size.height * 0.05 : c.size.height * 0.07
            let font = high * 1.08
            for (n, words) in [hour, minute].enumerated() {
                c.text(words, font, .black, n == 0 ? c.palette.accent : c.palette.accent.withAlphaComponent(0.55),
                       in: CGRect(x: 6, y: top + CGFloat(n) * high * 0.99, width: c.size.width - 12, height: high), align: .center, fit: true, middle: true, silent: true)
            }
            if big, dated { c.text(day, 15, .semibold, c.palette.ink, in: CGRect(x: 16, y: c.size.height - 44, width: c.size.width - 32, height: 22), align: .center, fit: true) }
            return
        }
        let small = size == .small, high: CGFloat = small ? 58 : size == .medium ? 96 : 120
        let y = (c.size.height - high) / 2 - (dated ? small ? 12 : 14 : 2)
        c.text("\(hour):\(minute)", high, .heavy, c.palette.accent, in: CGRect(x: 12, y: y, width: c.size.width - 24, height: high * 1.1), align: .center, fit: true, middle: true, silent: true)
        if dated { c.text(small ? Say.date(now, "EEEdMMM") : day, small ? 13 : 15, .semibold, in: CGRect(x: 12, y: y + high * 1.04, width: c.size.width - 24, height: 22), align: .center, fit: true) }
    }
}

final class WorldCard: Card {
    static let usual = "America/New_York,Europe/London,Asia/Tokyo"
    /// Kept as "Asia/Tokyo", or "Asia/Kolkata=Mumbai" with a name of its own.
    private var zones: [(name: String, zone: TimeZone)] {
        self["zones"].split(separator: ",").compactMap { kept in
            kept.split(separator: "=").first.flatMap { TimeZone(identifier: String($0)) }.map { (WorldCard.name(String(kept)), $0) }
        }
    }

    static func name(_ kept: String) -> String {
        if let own = kept.split(separator: "=").dropFirst().first { return String(own) }
        return (kept.split(separator: "/").last.map(String.init) ?? kept).replacingOccurrences(of: "_", with: " ")
    }

    /// "Tomorrow, +5 h", "−8 h", "Same time".
    static func apart(_ zone: TimeZone, _ now: Date) -> String {
        let by = zone.secondsFromGMT(for: now) - TimeZone.autoupdatingCurrent.secondsFromGMT(for: now)
        var there = Say.calendar
        there.timeZone = zone
        let here = Say.calendar.dateComponents([.year, .month, .day], from: now), away = there.dateComponents([.year, .month, .day], from: now)
        let day = here == away ? "" : by > 0 ? "Tomorrow, " : "Yesterday, "
        if by == 0 { return "Same time" }
        let hours = abs(by) / 3600, minutes = abs(by) / 60 % 60
        return day + (by > 0 ? "+" : "−") + (minutes == 0 ? "\(hours) h" : "\(hours):\(String(format: "%02d", minutes)) h")
    }

    override func next(_ now: Date) -> Date? { Say.nextMinute(now) }

    override func draw(_ c: Canvas) {
        let now = Say.now, zones = zones
        guard !zones.isEmpty else { return c.empty("globe", "Which cities?", button: "Choose") { [weak self] in self?.edit() } }
        if size == .medium {
            let shown = zones.prefix(4), wide = (c.size.width - 20) / CGFloat(shown.count)
            for (n, (name, zone)) in shown.enumerated() {
                let room = CGRect(x: 10 + CGFloat(n) * wide, y: 0, width: wide, height: c.size.height), side = min(78, wide - 10)
                face(c, CGRect(x: room.midX - side / 2, y: 20 + (78 - side) / 2, width: side, height: side), now, zone: zone,
                     radii: [Shape.cookie9, .cookie6, .cookie12, .cookie4][n].radii, fill: c.palette.soft)
                c.text(name, 12.5, .bold, in: CGRect(x: room.minX + 2, y: 104, width: wide - 4, height: 17), align: .center, fit: false)
                let (hour, minute) = Say.clock(now, zone: zone, hours: self["hours"]), half = Say.half(now, zone: zone, hours: self["hours"])
                c.text("\(hour):\(minute)" + (half.isEmpty ? "" : " " + half), 12, .semibold, c.palette.accent, in: CGRect(x: room.minX + 2, y: 120, width: wide - 4, height: 16), align: .center, fit: true)
                c.text(WorldCard.apart(zone, now), 10, .medium, c.palette.faint, in: CGRect(x: room.minX + 2, y: 135, width: wide - 4, height: 14), align: .center, fit: true)
            }
            return
        }
        let small = size == .small, shown = zones.prefix(small ? 3 : 6), high = (c.size.height - 22) / CGFloat(small ? 3 : max(4, shown.count))
        let top = (c.size.height - high * CGFloat(shown.count)) / 2
        for (n, (name, zone)) in shown.enumerated() {
            let y = top + CGFloat(n) * high, left: CGFloat = small ? 14 : 66
            if !small {
                let side = min(44, high - 6)
                face(c, CGRect(x: 14, y: y + (high - side) / 2, width: side, height: side), now, zone: zone, radii: Shape.cookie9.radii, fill: c.palette.soft)
            }
            let (hour, minute) = Say.clock(now, zone: zone, hours: self["hours"]), half = Say.half(now, zone: zone, hours: self["hours"]), room = small ? c.size.width - 28 : c.size.width - left - 16
            let wide: CGFloat = small ? 50 : 96
            c.text("\(hour):\(minute)", small ? 18 : 28, .heavy, c.palette.accent, in: CGRect(x: left + room - wide, y: y - (half.isEmpty ? 0 : small ? 5 : 8), width: wide, height: high), align: .right, fit: true, middle: true)
            if !half.isEmpty { c.text(half, small ? 9.5 : 12, .bold, c.palette.accent, in: CGRect(x: left + room - wide, y: y + high / 2 + (small ? 4 : 8), width: wide, height: 16), align: .right) }
            c.text(name, small ? 12 : 15, .bold, in: CGRect(x: left, y: y + high / 2 - (small ? 15 : 19), width: room - wide - 4, height: 18))
            c.text(WorldCard.apart(zone, now), small ? 9.5 : 12, .medium, c.palette.faint, in: CGRect(x: left, y: y + high / 2 + (small ? 0 : 1), width: room - wide - 4, height: 16), fit: small)
        }
    }
}

/// Days until something, or days since.
final class DaysCard: Card {
    private var since: Bool { kind.key == "since" }

    /// The day that counts. A yearly one: the next time it comes round (29 February: the 28th when there is none).
    static func next(_ day: Date, yearly: Bool, _ now: Date) -> Date {
        guard yearly, Say.days(from: now, to: day) < 0 else { return day }
        let years = Say.calendar.dateComponents([.year], from: day, to: now).year ?? 0
        for more in max(0, years)...(max(0, years) + 2) {
            if let there = Say.calendar.date(byAdding: .year, value: more, to: day), Say.days(from: now, to: there) >= 0 { return there }
        }
        return day
    }

    override func next(_ now: Date) -> Date? { Say.midnight(now) }

    override func draw(_ c: Canvas) {
        let now = Say.now
        guard let kept = Say.day(self["date"]) else {
            return c.empty(kind.symbol, since ? "Since which day?" : "Until which day?", button: "Choose") { [weak self] in self?.edit() }
        }
        let day = since ? kept : DaysCard.next(kept, yearly: self["yearly"] == "on", now), count = Say.days(from: now, to: day)
        let title = self["title"].isEmpty ? Say.date(day, "dMMMMy") : self["title"], shown = abs(count)
        let words = shown == 1 ? "day" : "days", after = count == 0 ? "" : since == (count < 0) ? (since ? "since then" : "to go") : since ? "to go" : "ago"
        let number = count == 0 ? "Today" : Say.number(shown)
        if size == .small {
            c.fill(Shape.sun.path(in: CGRect(x: c.size.width - 58, y: -20, width: 78, height: 78), turned: 0.2), c.palette.soft)
            c.symbol(kind.symbol, 14, c.palette.accent, center: NSPoint(x: c.size.width - 25, y: 23), weight: .bold)
            c.text(number, count == 0 ? 38 : 60, .black, c.palette.accent, in: CGRect(x: 14, y: 40, width: c.size.width - 28, height: 66), fit: true, middle: true)
            c.text(count == 0 ? "It is the day" : "\(words) \(after)", 12, .semibold, c.palette.faint, in: CGRect(x: 15, y: 102, width: c.size.width - 30, height: 16))
            c.text(title, 14, .bold, in: CGRect(x: 15, y: 121, width: c.size.width - 30, height: 20))
            return
        }
        c.fill(Shape.sun.path(in: CGRect(x: 16, y: 16, width: 132, height: 132)), c.palette.accent)
        c.text(number, count == 0 ? 26 : 50, .black, c.palette.onAccent, in: CGRect(x: 34, y: 42, width: 96, height: 60), align: .center, fit: true, middle: true)
        if count != 0 { c.text(words, 13, .bold, c.palette.onAccent, in: CGRect(x: 34, y: 98, width: 96, height: 18), align: .center) }
        let rest = CGRect(x: 166, y: 0, width: c.size.width - 182, height: c.size.height)
        c.text(title, 19, .heavy, in: CGRect(x: rest.minX, y: 34, width: rest.width, height: 50), lines: 2)
        c.text(Say.date(day, "EEEdMMMy"), 12.5, .semibold, c.palette.faint, in: CGRect(x: rest.minX, y: 92, width: rest.width, height: 18), fit: true)
        c.text(count == 0 ? "It is the day" : DaysCard.long(shown, after), 12.5, .semibold, c.palette.accent, in: CGRect(x: rest.minX, y: 110, width: rest.width, height: 18), fit: true)
    }

    /// 45 -> "6 weeks, 3 days to go".
    static func long(_ days: Int, _ after: String) -> String {
        func some(_ count: Int, _ one: String) -> String { "\(Say.number(count)) \(one)\(count == 1 ? "" : "s")" }
        if days >= 730 { return "about \(some(days / 365, "year")) \(after)" }
        guard days >= 14 else { return "\(some(days, "day")) \(after)" }
        return some(days / 7, "week") + (days % 7 == 0 ? "" : ", \(some(days % 7, "day"))") + " \(after)"
    }
}

final class YearCard: Card {
    static let spans = [("year", "The year"), ("month", "The month"), ("week", "The week"), ("day", "The day")]
    private static let parts: [String: Calendar.Component] = ["month": .month, "week": .weekOfYear, "day": .day]
    private var span: Calendar.Component { YearCard.parts[self["span"]] ?? .year }

    override func next(_ now: Date) -> Date? { self["span"] == "day" ? now + 600 : min(now + 3600, Say.midnight(now)) }

    override func draw(_ c: Canvas) {
        let now = Say.now
        guard let all = Say.calendar.dateInterval(of: span, for: now) else { return }
        let part = now.timeIntervalSince(all.start) / all.duration, percent = "\(Int(part * 100))%"
        let title = span == .year ? Say.date(now, "y") : span == .month ? Say.date(now, "MMMM") : span == .day ? Say.date(now, "EEEE") : "This week"
        let days = max(0, Say.days(from: now, to: all.end) - 1), hours = max(0, Int(all.end.timeIntervalSince(now) / 3600))
        let left = span == .day ? "\(hours) h left" : days == 0 ? "The last day" : "\(days) \(days == 1 ? "day" : "days") left"
        if size == .small {
            c.ring(part, center: NSPoint(x: c.size.width / 2, y: 72), radius: 48, thick: 9)
            c.text(percent, 24, .black, c.palette.accent, in: CGRect(x: 30, y: 46, width: c.size.width - 60, height: 52), align: .center, fit: true, middle: true)
            c.text("\(title) · \(left)", 12, .bold, in: CGRect(x: 8, y: 133, width: c.size.width - 16, height: 18), align: .center, fit: true)
            return
        }
        let inside = c.inside
        c.text(percent, 44, .black, c.palette.accent, in: CGRect(x: inside.minX, y: 14, width: 150, height: 50), fit: true)
        c.text(title, 15, .bold, in: CGRect(x: inside.midX, y: 22, width: inside.width / 2, height: 20), align: .right)
        c.text(left, 12.5, .semibold, c.palette.faint, in: CGRect(x: inside.midX, y: 41, width: inside.width / 2, height: 18), align: .right)
        guard span == .year || span == .month else {
            c.bar(part, in: CGRect(x: inside.minX, y: 96, width: inside.width, height: 12))
            return
        }
        // One dot for every day.
        let count = Say.calendar.dateComponents([.day], from: all.start, to: all.end).day ?? 365, today = Say.days(from: all.start, to: now)
        let columns = span == .year ? 37 : 16, rows = (count + columns - 1) / columns
        let step = min(inside.width / CGFloat(columns), 80 / CGFloat(rows)), dot = step * (span == .year ? 0.66 : 0.74)
        let start = CGPoint(x: inside.minX + (inside.width - step * CGFloat(columns)) / 2, y: 68 + (80 - step * CGFloat(rows)) / 2)
        for n in 0..<count {
            let box = CGRect(x: start.x + CGFloat(n % columns) * step + (step - dot) / 2, y: start.y + CGFloat(n / columns) * step + (step - dot) / 2, width: dot, height: dot)
            if n == today { c.fill(Shape.sun.path(in: box.insetBy(dx: -dot * 0.35, dy: -dot * 0.35)), c.palette.ink) } else {
                c.fill(NSBezierPath(ovalIn: box), n < today ? c.palette.accent : c.palette.track)
            }
        }
    }
}
