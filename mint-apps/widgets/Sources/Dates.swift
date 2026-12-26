// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The cards that read the user's calendar: the month, what is next, birthdays. They only read, and only after a click on "Allow".

import AppKit

class DatedCard: Card {
    /// Without the calendar it has nothing to show.
    var useless: Bool { !sample && !Agenda.shared.allowed }
    override func look() { if !sample { Agenda.shared.check() } }

    /// What it reads of the calendars the user can leave out in its menu (nil: nothing to leave out).
    var which: Agenda.Which? { .events }
    /// The calendars this widget leaves out.
    private var without: Set<String> { Set(self["without"].split(separator: "\n").map(String.init)) }
    func fetch(from: Date, to: Date) -> [Event]? {
        let without = without
        return Agenda.shared.events(from: from, to: to, which ?? .events).map { all in all.filter { !without.contains($0.source) } }
    }
    override var ticks: (title: String, lines: [(name: String, on: Bool, act: @MainActor () -> Void)])? {
        which.map { which in ("Calendars", Agenda.shared.calendars.filter { which == .all || !$0.birthdays }.map { one in
            (one.name, !without.contains(one.id), { [weak self] in
                guard let self else { return }
                self["without"] = self.without.symmetricDifference([one.id]).sorted().joined(separator: "\n")
            })
        }) }
    }

    /// The same thing in two calendars (a holiday, an invitation) is one line, with the colours of both under its day.
    static func once(_ events: [Event]) -> [Event] {
        var kept: [String: Int] = [:], seen: [String: Int] = [:]           // (twice in one calendar, at one time: that is two)
        return events.filter { event in
            let key = "\(event.title)|\(event.start.timeIntervalSince1970)|\(event.end.timeIntervalSince1970)|\(event.allDay)"
            seen[key + "|" + event.source, default: 0] += 1
            guard kept[key] == nil || (!event.allDay && seen[key + "|" + event.source]! > kept[key]!) else { return false }
            kept[key, default: 0] += 1
            return true
        }
    }

    /// The events that touch `day`.
    static func on(_ day: Date, _ events: [Event]) -> [Event] {
        let start = Say.calendar.startOfDay(for: day), end = Say.midnight(day)
        return events.filter { $0.start < end && ($0.end > start || $0.start >= start) }
    }

    static func when(_ event: Event) -> String { event.allDay ? "All day" : Say.date(event.start, "jmm") }

    /// A click on an event: the Calendar app, at it.
    static func open(_ event: Event) {
        if let link = event.link, NSWorkspace.shared.open(link) { return }
        if let app = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.iCal") { NSWorkspace.shared.openApplication(at: app, configuration: .init()) }
    }

    /// "11:00 – 12:00", "All day"; with its day in front if that isn't today (`now` nil: the day stands above it).
    static func line(_ event: Event, _ now: Date?) -> String {
        let day = now.flatMap { Say.days(from: $0, to: event.start) > 0 ? AgendaCard.day(event.start, $0) + ", " : nil } ?? ""
        if event.allDay { return day + "All day" }
        // Over several days: with the day it ends.
        let long = event.end > Say.midnight(event.start), end = Say.date(event.end, long ? "EEEdjmm" : "jmm")
        return long && event.start < Say.calendar.startOfDay(for: now ?? Say.now) ? "to " + end : day + "\(when(event)) – \(end)"
    }

    /// The part of it that is on `day`: "11:00 – 12:00", "from 22:00", "All day", "to 15:00".
    static func span(_ event: Event, _ day: Date) -> String {
        let start = Say.calendar.startOfDay(for: day), end = Say.midnight(day)
        if event.allDay || (event.start <= start && event.end >= end) { return "All day" }
        if event.start < start { return "to " + Say.date(event.end, "jmm") }
        return event.end > end ? "from " + Say.date(event.start, "jmm") : "\(Say.date(event.start, "jmm")) – \(Say.date(event.end, "jmm"))"
    }

    func made() -> [Event] {
        let day = Say.calendar.startOfDay(for: Say.now)
        func one(_ title: String, _ hour: Double, _ long: Double, _ color: NSColor, day by: Int = 0) -> Event {
            let start = (Say.calendar.date(byAdding: .day, value: by, to: day) ?? day) + hour * 3600
            return Event(title: title, start: start, end: start + long * 3600, allDay: long >= 24, color: color)
        }
        return [one("Coffee with Alex", 11, 1, .systemOrange), one("Team lunch", 13, 1, .systemBlue), one("Swimming", 18.5, 1, .systemGreen),
                one("Dentist", 9.5, 0.5, .systemPink, day: 1), one("Book club", 19, 2, .systemPurple, day: 1), one("Weekend away", 0, 48, .systemTeal, day: 3)]
    }

    func ask(_ c: Canvas) {
        c.empty(kind.symbol, "Mint may read your calendar?", button: "Allow") { Agenda.shared.allow() }
    }

    /// Rows of (colour, title, when) from `y` on. `day`: only what is on that day, and what is over is pale. -> how many fitted.
    @discardableResult
    func rows(_ c: Canvas, _ events: [Event], in room: CGRect, high: CGFloat = 34, now: Date? = nil, day: Date? = nil) -> Int {
        let count = min(events.count, max(0, Int(room.height / high)))
        for (n, event) in events.prefix(count).enumerated() {
            let y = room.minY + CGFloat(n) * high
            let over = day != nil && event.end <= Say.now
            c.pill(CGRect(x: room.minX, y: y + 3, width: 4, height: high - 8), over ? event.color.withAlphaComponent(0.45) : event.color)
            c.text(event.title.isEmpty ? "Event" : event.title, 13, .bold, over ? c.palette.faint : nil, in: CGRect(x: room.minX + 12, y: y, width: room.width - 12, height: 17))
            c.text(day.map { DatedCard.span(event, $0) } ?? DatedCard.line(event, now), 11, .medium, c.palette.faint,
                   in: CGRect(x: room.minX + 12, y: y + 15.5, width: room.width - 12, height: 15))
            let name = event.title.isEmpty ? "Event" : event.title
            if !sample { c.hit("row\(n)-\(Int(room.minY))", CGRect(x: room.minX, y: y, width: room.width, height: high), "\(name), open in Calendar") { DatedCard.open(event) } }
        }
        return count
    }
}

final class MonthCard: DatedCard {
    // The month that is shown (nil: this one), the day whose events are under it (nil: today), its list on the whole card.
    private var shown: Date?, chosen: Date?, open = false, first = 0, was = Say.now, zone = NSTimeZone.default
    /// (for the checks)
    var at: String { "\(shown.map { "\($0)" } ?? "nil"), \(chosen.map { "\($0)" } ?? "nil")" }
    /// What it shows as an example (nil: `made`).
    var given: [Event]?

    override var which: Agenda.Which? { size == .small ? nil : .all }
    override var useless: Bool { false }           // (a month is worth something without events too)
    override func look() {
        super.look()
        if !Say.calendar.isDate(was, inSameDayAs: Say.now) || zone != NSTimeZone.default { (shown, chosen, open, first) = (nil, nil, false, 0) }      // a new day: back to it
        (was, zone) = (Say.now, NSTimeZone.default)
    }
    override func next(_ now: Date) -> Date? {
        if size != .small, !sample, !Agenda.shared.allowed { return min(now + 60, Say.midnight(now)) }     // (allowed meanwhile?)
        let today = size == .large ? fetched(this(now)) ?? [] : []
        return size == .small || sample ? MonthCard.next(today, now) : min(MonthCard.next(today, now), now + 1800)
    }
    /// What is over turns pale.
    static func next(_ events: [Event], _ now: Date) -> Date { (on(now, events).filter { !$0.allDay && $0.end > now }.map { $0.end + 1 } + [Say.midnight(now)]).min()! }

    /// The days of a month in weeks, with the end of the one before and the start of the next.
    static func weeks(_ month: Date, _ calendar: Calendar) -> [Date] {
        guard let all = calendar.dateInterval(of: .month, for: month) else { return [] }
        let before = (calendar.component(.weekday, from: all.start) - calendar.firstWeekday + 7) % 7
        let days = calendar.dateComponents([.day], from: all.start, to: all.end).day ?? 30
        return (0..<((before + days + 6) / 7 * 7)).compactMap { calendar.date(byAdding: .day, value: $0 - before, to: all.start) }
    }

    /// One day's events as they are listed: all day first, then by the clock; what is over comes last.
    static func list(_ day: Date, _ events: [Event], _ now: Date) -> [Event] {
        func place(_ event: Event) -> (Int, Int, Date) { (event.end <= now && Say.calendar.isDate(day, inSameDayAs: now) ? 1 : 0, event.allDay ? 0 : 1, event.start) }
        return once(on(day, events)).sorted { place($0) < place($1) }
    }

    /// The colours under a day: those of its calendars, three at most.
    static func dots(_ day: Date, _ events: [Event]) -> [NSColor] {
        var all: [NSColor] = []
        for event in on(day, events).sorted(by: { ($0.allDay ? 0 : 1, $0.start) < ($1.allDay ? 0 : 1, $1.start) }) where !all.contains(event.color) { all.append(event.color) }
        return Array(all.prefix(3))
    }

    /// "12:15 PM", "11 AM", "All day"; on its later days "to 3 PM".
    static func time(_ event: Event, _ day: Date) -> String {
        let start = Say.calendar.startOfDay(for: day), end = Say.midnight(day)
        if event.allDay || (event.start <= start && event.end >= end) { return "All day" }
        func short(_ date: Date) -> String { Say.date(date, !Say.is24 && Say.calendar.component(.minute, from: date) == 0 ? "j" : "jmm") }
        return event.start < start ? "to " + short(event.end) : short(event.start)
    }

    /// The weeks as the user wants them.
    private var calendar: Calendar {
        var calendar = Say.calendar
        if let first = Int(self["first"]) { calendar.firstWeekday = first }
        return calendar
    }
    override func offers(_ option: Option) -> Bool { size != .small || option.key == "mark" }

    private func this(_ now: Date) -> Date { Say.calendar.dateInterval(of: .month, for: now)?.start ?? now }
    private func fetched(_ month: Date) -> [Event]? {
        let days = MonthCard.weeks(month, calendar)
        guard let from = days.first, let to = days.last else { return [] }
        return sample ? given ?? made() : fetch(from: from, to: Say.midnight(to))
    }

    override func made() -> [Event] {
        let day = Say.calendar.startOfDay(for: Say.now), month = this(day)
        var all = super.made() + [Event(title: "Alex's birthday", start: day, end: Say.midnight(day), allDay: true, color: .systemGreen)]
        for n in 0..<31 {
            guard let date = Say.calendar.date(byAdding: .day, value: n, to: month), !Say.calendar.isDateInWeekend(date) else { continue }
            all.append(Event(title: "Plan the day", start: date + 9 * 3600, end: date + 9.5 * 3600, allDay: false, color: .systemTeal))
            if n % 9 == 4 { all.append(Event(title: "Piano", start: date + 17 * 3600, end: date + 18 * 3600, allDay: false, color: .systemPurple)) }
        }
        return all
    }

    /// `by` months on; 0: back to today. Another month begins with its first day.
    func go(_ by: Int) {
        let now = this(Say.now), to = Say.calendar.date(byAdding: .month, value: by, to: shown ?? now) ?? now
        shown = by == 0 || Say.calendar.isDate(to, equalTo: now, toGranularity: .month) ? nil : to
        (chosen, open, first) = (shown, false, 0)
        redraw()
    }
    private func pick(_ day: Date) { chosen = Say.calendar.isDate(day, inSameDayAs: Say.now) ? nil : day; first = 0; redraw() }
    private func whole(_ on: Bool) { open = on; first = 0; redraw() }
    override func scroll(_ by: Int) { if open { first += by; redraw() } }

    private func mark(_ c: Canvas) -> (NSColor, NSColor) { self["mark"] == "red" ? (NSColor(srgbRed: 0.93, green: 0.3, blue: 0.28, alpha: 1), .white) : (c.palette.accent, c.palette.onAccent) }

    override func draw(_ c: Canvas) {
        let now = Say.now, month = size == .large ? shown ?? this(now) : this(now)
        if size == .small { return today(c, CGRect(origin: .zero, size: c.size), now) }
        let have = fetched(month), events = have ?? []
        if size == .medium {
            today(c, CGRect(x: 0, y: 0, width: 150, height: c.size.height), now)
            return grid(c, month, events, now, in: CGRect(x: 158, y: 12, width: c.size.width - 172, height: c.size.height - 20))
        }
        let day = chosen ?? now, list = MonthCard.list(day, events, now)
        if open { return whole(c, day, list, now) }
        top(c, month, now)
        grid(c, month, events, now, in: CGRect(x: 10, y: 54, width: c.size.width - 20, height: 200))
        c.fill(NSBezierPath(rect: CGRect(x: 0, y: 257, width: c.size.width, height: c.size.height - 257)), c.palette.soft.withAlphaComponent(0.55))
        under(c, day, list, now, known: have != nil)
    }

    /// December 2026    ‹ (24) ›
    private func top(_ c: Canvas, _ month: Date, _ now: Date) {
        let name = Say.date(month, "MMMMy"), title = NSMutableAttributedString(string: name, attributes: [.font: Canvas.font(21, .heavy), .foregroundColor: c.palette.ink])
        if let year = name.range(of: String(Say.calendar.component(.year, from: month))) {
            title.addAttributes([.font: Canvas.font(21, .medium), .foregroundColor: c.palette.faint], range: NSRange(year, in: name))
        }
        let room = CGRect(x: 18, y: 16, width: c.size.width - 18 - 124, height: 28), wide = title.size().width
        if wide > room.width { title.enumerateAttribute(.font, in: NSRange(location: 0, length: title.length)) { font, range, _ in
            if let font = font as? NSFont { title.addAttribute(.font, value: font.withSize(21 * room.width / wide * 0.98), range: range) }
        } }
        title.draw(at: NSPoint(x: room.minX, y: room.midY - title.size().height / 2))
        c.say(name)
        let y: CGFloat = 16, side: CGFloat = 28, x = c.size.width - 16 - side
        func arrow(_ key: String, _ symbol: String, _ label: String, _ x: CGFloat, _ by: Int) {
            let box = CGRect(x: x, y: y, width: side, height: side)
            if c.hover == key || c.down == key { c.pill(box, c.shade(key, c.palette.soft)) }
            c.symbol(symbol, 15, c.palette.ink, center: NSPoint(x: box.midX, y: box.midY), weight: .semibold)
            c.hit(key, box.insetBy(dx: -3, dy: -5), label) { [weak self] in self?.go(by) }
        }
        arrow("before", "chevron.left", "Month before", x - 76, -1)
        arrow("after", "chevron.right", "Next month", x, 1)
        let box = CGRect(x: x - 38, y: y, width: side, height: side), (color, _) = mark(c)
        if c.hover == "today" || c.down == "today" { c.fill(Shape.cookie9.path(in: box), c.shade("today", c.palette.soft)) }
        c.line(Shape.cookie9.path(in: box.insetBy(dx: 2, dy: 2)), c.palette.faint, 1.6)
        c.text(String(Say.calendar.component(.day, from: now)), 11, .heavy, color, in: box, align: .center, middle: true, silent: true)
        c.hit("today", box.insetBy(dx: -4, dy: -5), "Back to today") { [weak self] in self?.go(0) }
    }

    /// The names of the days, and the days with their dots.
    private func grid(_ c: Canvas, _ month: Date, _ events: [Event], _ now: Date, in room: CGRect) {
        let calendar = calendar, days = MonthCard.weeks(month, calendar), large = size == .large, wide = room.width / 7, head: CGFloat = large ? 24 : 14
        let names = large ? calendar.shortStandaloneWeekdaySymbols : calendar.veryShortStandaloneWeekdaySymbols
        for n in 0..<7 {
            c.text(names[(n + calendar.firstWeekday - 1) % 7].uppercased(), large ? 10.5 : 9.5, .bold, c.palette.faint,
                   in: CGRect(x: room.minX + CGFloat(n) * wide, y: room.minY, width: wide, height: large ? 17 : 14), align: .center, fit: true, middle: true, silent: true)
        }
        if large { c.fill(NSBezierPath(rect: CGRect(x: room.minX, y: room.minY + 19, width: room.width, height: 1)), c.palette.track) }
        let high = (room.height - head) / CGFloat(max(1, days.count / 7)), dot: CGFloat = self["dots"] == "off" ? 0 : large ? 5 : 3, side = min(wide, high - dot - (large ? 3 : 1), 28)
        let (color, onColor) = mark(c)
        for (n, day) in days.enumerated() {
            let box = CGRect(x: room.minX + CGFloat(n % 7) * wide, y: room.minY + head + CGFloat(n / 7) * high, width: wide, height: high)
            let here = calendar.isDate(day, equalTo: month, toGranularity: .month), isToday = calendar.isDate(day, inSameDayAs: now), key = "day\(n)"
            let round = CGRect(x: box.midX - side / 2, y: box.minY, width: side, height: side), picked = chosen.map { calendar.isDate(day, inSameDayAs: $0) } ?? false
            if isToday { c.fill(Shape.cookie9.path(in: round.insetBy(dx: large ? -0.5 : -1.5, dy: large ? -0.5 : -1.5)), color) } else if large, picked { c.fill(Shape.cookie9.path(in: round), c.palette.track) } else if large, c.hover == key { c.pill(round, c.palette.soft) }
            c.text(String(calendar.component(.day, from: day)), large ? min(16, side * 0.64) : 10.5, .bold,
                   isToday ? onColor : here ? c.palette.ink : c.palette.faint.withAlphaComponent(0.5), in: round.insetBy(dx: -4, dy: 0), align: .center, middle: true, silent: true)
            let dots = dot == 0 ? [] : MonthCard.dots(day, events), step = dot + (large ? 2 : 1), left = box.midX - (CGFloat(dots.count) * step - (step - dot)) / 2
            for (n, color) in dots.enumerated() {
                c.fill(NSBezierPath(ovalIn: CGRect(x: left + CGFloat(n) * step, y: round.maxY + (large ? 2 : 0.5), width: dot, height: dot)), here ? color : color.withAlphaComponent(0.4))
            }
            if large {
                let count = DatedCard.once(DatedCard.on(day, events)).count
                c.hit(key, box, Say.date(day, "EEEEdMMMM") + (isToday ? ", today" : "") + (count == 0 ? "" : count == 1 ? ", 1 event" : ", \(count) events")) { [weak self] in self?.pick(day) }
            }
        }
    }

    /// The events of the day: up to three in full, or four in two columns and how many more there are.
    private func under(_ c: Canvas, _ day: Date, _ list: [Event], _ now: Date, known: Bool) {
        let room = CGRect(x: 14, y: 262, width: c.size.width - 28, height: c.size.height - 262 - 8)
        if !sample, !Agenda.shared.allowed {
            return c.wordButton("allow", "Show my events", center: NSPoint(x: room.midX, y: room.midY), main: false) { Agenda.shared.allow() }
        }
        c.say(Say.calendar.isDate(day, inSameDayAs: now) ? "Today" : Say.date(day, "EEEEdMMMM"))
        guard known else { return }
        if list.isEmpty {
            let name = Say.calendar.isDate(day, inSameDayAs: now) ? "today" : "on " + Say.date(day, "EEEEdMMM")
            c.text("Nothing \(name)", 13, .semibold, c.palette.faint, in: room, align: .center, fit: true, middle: true)
            return
        }
        let two = list.count > 3, high: CGFloat = 24, wide = two ? room.width / 2 : room.width, more = list.count - 4
        let top = room.minY + (more > 0 ? 0 : (room.height - high * CGFloat(two ? 2 : list.count)) / 2)
        for (n, event) in list.prefix(two ? 4 : 3).enumerated() {
            let column = two ? n % 2 : 0, line = two ? n / 2 : n
            let box = CGRect(x: room.minX + CGFloat(column) * wide, y: top + CGFloat(line) * high, width: wide, height: high)
            row(c, "event\(n)", event, day, now, box.insetBy(dx: two ? 0 : 2, dy: 0))
            if line > 0, column == 0 { c.fill(NSBezierPath(rect: CGRect(x: room.minX, y: box.minY - 0.5, width: room.width, height: 1)), c.palette.track) }
        }
        if two { c.fill(NSBezierPath(rect: CGRect(x: room.midX - 0.5, y: top + 3, width: 1, height: high * 2 - 6)), c.palette.track) }
        if more > 0 {
            let words = more == 1 ? "+1 event" : "+\(more) events", box = CGRect(x: room.midX - 40, y: room.maxY - 21, width: 80, height: 21)
            c.pill(box, c.shade("more", c.palette.track), corner: c.down == "more" ? 7 : nil)
            c.text(words, 11.5, .bold, in: box, align: .center, middle: true, silent: true)
            c.hit("more", box.insetBy(dx: -6, dy: -2), "\(words), show all") { [weak self] in self?.whole(true) }
        }
    }

    /// (dot) Title        12:15 PM
    private func row(_ c: Canvas, _ key: String, _ event: Event, _ day: Date, _ now: Date, _ box: CGRect) {
        let over = event.end <= now, name = event.title.isEmpty ? "Event" : event.title, time = MonthCard.time(event, day)
        if c.hover == key { c.pill(box.insetBy(dx: 1, dy: 1.5), c.palette.track.withAlphaComponent(0.6), corner: 8) }
        c.fill(NSBezierPath(ovalIn: CGRect(x: box.minX + 5, y: box.midY - 4.5, width: 9, height: 9)), over ? event.color.withAlphaComponent(0.45) : event.color)
        let words = CGRect(x: box.minX + 19, y: box.minY, width: box.width - 19 - 5, height: box.height)
        let taken = c.text(time, 11, .semibold, c.palette.faint, in: words, align: .right, middle: true, silent: true)
        c.text(name, 12.5, .bold, over ? c.palette.faint : c.palette.ink, in: CGRect(x: words.minX, y: words.minY, width: words.width - taken.width - 5, height: words.height), middle: true)
        c.say(time)
        c.hit(key, box, "\(name), \(time), open in Calendar") { DatedCard.open(event) }
    }

    /// All the events of a day on the whole card.
    private func whole(_ c: Canvas, _ day: Date, _ list: [Event], _ now: Date) {
        c.button("back", "chevron.left", "Back to the month", CGRect(x: 14, y: 16, width: 28, height: 28)) { [weak self] in self?.whole(false) }
        let room = CGRect(x: 18, y: 56, width: c.size.width - 40, height: c.size.height - 66), high: CGFloat = 34, count = Int(room.height / high)
        let long = list.count > count, side: CGFloat = 28, x = c.size.width - 14 - side
        c.text(Say.date(day, "EEEEdMMMM"), 17, .heavy, in: CGRect(x: 52, y: 16, width: (long ? x - side - 14 : c.size.width - 14) - 52, height: 28), fit: true, middle: true)
        if list.isEmpty { c.text("Nothing planned", 13, .semibold, c.palette.faint, in: room) }
        first = min(max(0, first), max(0, list.count - count))
        rows(c, Array(list.dropFirst(first)), in: room, day: day)
        if long {
            for (key, symbol, words, x, by) in [("up", "chevron.up", "Further up", x - side - 6, -count), ("down", "chevron.down", "Further down", x, count)] {
                c.button(key, symbol, words, CGRect(x: x, y: 16, width: side, height: side)) { [weak self] in self?.scroll(by) }
            }
            let long = room.height * CGFloat(count) / CGFloat(list.count)
            c.pill(CGRect(x: c.size.width - 9, y: room.minY + (room.height - long) * CGFloat(first) / CGFloat(list.count - count), width: 3, height: long), c.palette.track)
        }
    }

    private func today(_ c: Canvas, _ room: CGRect, _ now: Date) {
        let side: CGFloat = 96, box = CGRect(x: room.midX - side / 2, y: 36, width: side, height: side), (color, onColor) = mark(c)
        c.text(Say.date(now, "EEEE"), 14, .bold, in: CGRect(x: room.minX + 10, y: 14, width: room.width - 20, height: 20), align: .center, fit: true)
        c.fill(Shape.cookie9.path(in: box), color)
        c.text(String(Say.calendar.component(.day, from: now)), 46, .black, onColor, in: box, align: .center, middle: true)
        c.text(Say.date(now, "MMMM"), 13, .semibold, c.palette.faint, in: CGRect(x: room.minX + 10, y: 136, width: room.width - 20, height: 18), align: .center, fit: true)
    }
}

final class AgendaCard: DatedCard {
    private var ahead: Int { Int(self["ahead"]) ?? 14 }
    private var events: [Event] {
        let now = Say.now, all = sample ? made() : fetch(from: Say.calendar.startOfDay(for: now), to: Say.calendar.date(byAdding: .day, value: 14, to: Say.midnight(now)) ?? now) ?? []
        return AgendaCard.chosen(DatedCard.once(all), now, ahead: ahead, whole: self["whole"] == "on")
    }

    /// The next `ahead` days (1 = only today), with what takes whole days or without.
    static func chosen(_ events: [Event], _ now: Date, ahead: Int, whole: Bool) -> [Event] {
        let end = Say.calendar.date(byAdding: .day, value: ahead, to: Say.calendar.startOfDay(for: now)) ?? now
        return order(events, now).filter { $0.start < end && (whole || !$0.allDay) }
    }

    /// Day by day; on one day, what has a time first. What began earlier belongs to today.
    static func order(_ events: [Event], _ now: Date) -> [Event] {
        func place(_ event: Event) -> (Int, Int, Date) { (max(0, Say.days(from: now, to: event.start)), event.allDay ? 1 : 0, event.start) }
        return events.filter { $0.end > now }.sorted { place($0) < place($1) }
    }

    override func next(_ now: Date) -> Date? {
        useless ? now + 20 : AgendaCard.next(events, now, size)
    }

    static func next(_ events: [Event], _ now: Date, _ size: Size) -> Date {
        var all = events.flatMap { [$0.start, $0.end] }.filter { $0 > now }.map { $0 + 1 } + [Say.midnight(now), now + 900]
        // The small one says "In 12 min": each minute of the last hour, and when that hour begins.
        if size == .small, let one = on(now, events).first, !one.allDay, one.start > now {
            let left = one.start.timeIntervalSince(now)
            all.append(now + (left < 3600 ? left.truncatingRemainder(dividingBy: 60) : left - 3600) + 1)
        }
        return all.min()!
    }

    override func draw(_ c: Canvas) {
        if useless { return ask(c) }
        let now = Say.now, all = events, today = DatedCard.on(now, all)
        if size == .small {
            let room = c.head("calendar", Say.date(now, "EEEd"), shape: .cookie6)
            guard let one = today.first ?? all.first else { return c.text("Nothing planned", 14, .bold, c.palette.faint, in: room, lines: 2).ignore() }
            let soon = Int(one.start.timeIntervalSince(now) / 60)
            let when = Say.days(from: now, to: one.start) > 0 ? AgendaCard.day(one.start, now) : one.allDay ? "Today" : soon <= 0 ? "Now" : soon < 60 ? "In \(soon) min" : "Next"
            c.text(when, 12, .bold, c.palette.accent, in: room)
            c.text(one.title.isEmpty ? "Event" : one.title, 16, .heavy, in: CGRect(x: room.minX, y: room.minY + 17, width: room.width, height: 42), lines: 2)
            c.text(one.start < Say.calendar.startOfDay(for: now) ? DatedCard.line(one, now) : DatedCard.when(one), 12, .semibold, c.palette.faint, in: CGRect(x: room.minX, y: room.maxY - 18, width: room.width, height: 16))
            return
        }
        var room = c.head("calendar", Say.date(now, "EEEEdMMMM"), shape: .cookie6, note: today.isEmpty ? "" : "\(today.count) today")
        if all.isEmpty { c.text(ahead == 1 ? "Nothing more today" : "Nothing planned for \(ahead) days", 14, .semibold, c.palette.faint, in: room); return }
        if size == .medium { rows(c, today.isEmpty ? Array(all.prefix(2)) : today, in: CGRect(x: room.minX, y: room.minY, width: room.width, height: room.height + 4), high: 38, now: now); return }
        for day in 0..<14 {
            guard let date = Say.calendar.date(byAdding: .day, value: day, to: now) else { break }
            let list = DatedCard.on(date, all).filter { day == 0 || Say.calendar.isDate($0.start, inSameDayAs: date) }
            if list.isEmpty { continue }
            if room.height < 52 { break }
            c.text(day == 0 ? "Today" : AgendaCard.day(date, now), 12, .bold, c.palette.accent, in: room)
            room = CGRect(x: room.minX, y: room.minY + 20, width: room.width, height: room.height - 20)
            let shown = CGFloat(rows(c, list, in: room)) * 34 + 6
            room = CGRect(x: room.minX, y: room.minY + shown, width: room.width, height: room.height - shown)
        }
    }

    static func day(_ date: Date, _ now: Date) -> String { Say.days(from: now, to: date) == 1 ? "Tomorrow" : Say.date(date, "EEEEdMMM") }
}

final class BirthdayCard: DatedCard {
    override var which: Agenda.Which? { nil }
    private var events: [Event] {
        let now = Say.now
        if sample {
            return [("Alex", 0), ("Sam", 9), ("Jo", 26), ("Robin", 41), ("Kim", 58), ("Max", 73)].compactMap { name, day in
                Say.calendar.date(byAdding: .day, value: day, to: now).map { Event(title: name, start: $0, end: $0, allDay: true, color: .systemPink) }
            }
        }
        let start = Say.calendar.startOfDay(for: now)
        return Agenda.shared.events(from: start, to: Say.calendar.date(byAdding: .year, value: 1, to: start) ?? start, .birthdays) ?? []
    }

    override func next(_ now: Date) -> Date? { useless ? now + 20 : Say.midnight(now) }

    static func when(_ date: Date, _ now: Date) -> String {
        let days = Say.days(from: now, to: date)
        return days <= 0 ? "Today!" : days == 1 ? "Tomorrow" : "In \(days) days"
    }

    override func draw(_ c: Canvas) {
        if useless { return ask(c) }
        let now = Say.now, all = events
        guard let first = all.first else { return c.empty("birthday.cake.fill", "No birthdays in your contacts yet") }
        if size == .small {
            c.fill(Shape.flower.path(in: CGRect(x: c.size.width / 2 - 38, y: 16, width: 76, height: 76)), c.palette.accent)
            c.symbol("birthday.cake.fill", 28, c.palette.onAccent, center: NSPoint(x: c.size.width / 2, y: 53))
            c.text(first.title, 14, .heavy, in: CGRect(x: 12, y: 98, width: c.size.width - 24, height: 20), align: .center)
            c.text(BirthdayCard.when(first.start, now), 12.5, .bold, c.palette.accent, in: CGRect(x: 12, y: 117, width: c.size.width - 24, height: 17), align: .center)
            c.text(Say.date(first.start, "dMMMM"), 11.5, .medium, c.palette.faint, in: CGRect(x: 12, y: 133, width: c.size.width - 24, height: 16), align: .center)
            return
        }
        let room = c.head("birthday.cake.fill", "Birthdays", shape: .flower), high: CGFloat = size == .medium ? 32 : 46
        for (n, one) in all.prefix(Int((room.height + 6) / high)).enumerated() {
            let y = room.minY + CGFloat(n) * high, soon = Say.days(from: now, to: one.start) <= 1
            let side = high - 8, box = CGRect(x: room.minX, y: y, width: side, height: side)
            c.fill(Shape.cookie12.path(in: box), soon ? c.palette.accent : c.palette.soft)
            c.text(String(one.title.prefix(1)).uppercased(), side * 0.42, .heavy, soon ? c.palette.onAccent : c.palette.ink, in: box, align: .center, middle: true, silent: true)
            c.text(one.title, 14, .bold, in: CGRect(x: box.maxX + 10, y: y, width: room.width - side - 130, height: side), middle: true)
            c.text(soon ? BirthdayCard.when(one.start, now) : Say.date(one.start, "dMMM") + " · " + BirthdayCard.when(one.start, now).lowercased(), 12, .semibold, soon ? c.palette.accent : c.palette.faint,
                   in: CGRect(x: room.maxX - 130, y: y, width: 130, height: side), align: .right, middle: true)
        }
    }
}

extension CGSize { func ignore() {} }
