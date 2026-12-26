// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The cards about this Mac: battery, storage, internet use, processor and memory.

import AppKit

@MainActor
private func settings(_ pane: String) { if let url = URL(string: "x-apple.systempreferences:" + pane) { NSWorkspace.shared.open(url) } }

final class BatteryCard: Card {
    override func next(_ now: Date) -> Date? { now + 600 }          // (macOS says when it changes)

    override func draw(_ c: Canvas) {
        guard let have = sample ? Battery(part: 0.78, charging: false, plugged: false, minutes: 325) : Battery.now() else {
            return c.empty("powerplug.fill", "This Mac has no battery")
        }
        let percent = "\(Int((have.part * 100).rounded()))%", low = have.part <= 0.2 && !have.plugged, symbol = have.plugged ? "bolt.fill" : low ? "battery.25percent" : "battery.100percent"
        let words = have.charging ? have.minutes.map { "Full in \(Say.span(minutes: $0))" } ?? "Charging" : have.plugged ? "Plugged in" : have.minutes.map { "\(Say.span(minutes: $0)) left" } ?? "On battery"
        if size == .small {
            c.ring(have.part, center: NSPoint(x: c.size.width / 2, y: 72), radius: 48, thick: 9)
            c.symbol(symbol, 13, c.palette.faint, center: NSPoint(x: c.size.width / 2, y: 52))
            c.text(percent, 24, .black, c.palette.accent, in: CGRect(x: 34, y: 56, width: c.size.width - 68, height: 42), align: .center, fit: true, middle: true)
            c.text(words, 12, .bold, in: CGRect(x: 8, y: 133, width: c.size.width - 16, height: 18), align: .center, fit: true)
        } else {
            c.head(symbol, "Battery", shape: .cookie4, note: low ? "Low" : "")
            c.text(percent, 44, .black, c.palette.accent, in: CGRect(x: 16, y: 52, width: 150, height: 54), fit: true, middle: true)
            c.text(words, 13, .semibold, c.palette.faint, in: CGRect(x: 160, y: 58, width: c.size.width - 176, height: 46), align: .right, middle: true)
            c.bar(have.part, in: CGRect(x: 18, y: 124, width: c.size.width - 36, height: 10))
        }
        c.hit("open", c.rect.insetBy(dx: 0, dy: 16), "Open battery settings") { settings("com.apple.Battery-Settings.extension") }
    }
}

final class StorageCard: Card {
    private var disk: Disk?
    override func look() { disk = sample ? Disk(free: 214_000_000_000, all: 494_000_000_000) : Disk.now() }
    override func next(_ now: Date) -> Date? { now + 900 }

    override func draw(_ c: Canvas) {
        if disk == nil { look() }
        guard let disk else { return c.empty("internaldrive.fill", "macOS doesn't say how full it is") }
        let part = 1 - Double(disk.free) / Double(disk.all), free = Say.bytes(disk.free)
        if size == .small {
            c.head("internaldrive.fill", "Storage", shape: .cookie6)
            c.text(free, 28, .black, c.palette.accent, in: CGRect(x: 16, y: 58, width: c.size.width - 32, height: 36), fit: true)
            c.text("free of \(Say.bytes(disk.all))", 12, .semibold, c.palette.faint, in: CGRect(x: 16, y: 92, width: c.size.width - 32, height: 17), fit: true)
            c.bar(part, in: CGRect(x: 18, y: 126, width: c.size.width - 36, height: 10))
        } else {
            c.head("internaldrive.fill", "Storage", shape: .cookie6, note: "\(Int(part * 100))% full")
            c.text(free, 38, .black, c.palette.accent, in: CGRect(x: 16, y: 54, width: 190, height: 50), fit: true, middle: true)
            c.text("free of \(Say.bytes(disk.all))", 13, .semibold, c.palette.faint, in: CGRect(x: 200, y: 58, width: c.size.width - 216, height: 46), align: .right, middle: true)
            c.bar(part, in: CGRect(x: 18, y: 124, width: c.size.width - 36, height: 10))
        }
        c.hit("open", c.rect.insetBy(dx: 0, dy: 16), "Open storage settings") { settings("com.apple.settings.Storage") }
    }
}

final class InternetCard: Card {
    static let spans = [("day", "Today"), ("week", "Seven days"), ("month", "Thirty days")]
    /// All of the last days together, as chosen.
    private func sum(_ kept: [String: Usage.Day], _ now: Date) -> Usage.Day {
        (0..<(self["span"] == "month" ? 30 : self["span"] == "week" ? 7 : 1)).reduce(into: Usage.Day()) { all, back in
            guard let day = Say.calendar.date(byAdding: .day, value: -back, to: now).flatMap({ kept[Say.key($0)] }) else { return }
            all.down += day.down; all.up += day.up
        }
    }
    override func look() { if !sample { Usage.shared?.look() } }
    override func next(_ now: Date) -> Date? { min(now + 300, Say.midnight(now) - 1 > now ? Say.midnight(now) - 1 : Say.midnight(now) + 1) }

    override func draw(_ c: Canvas) {
        let now = Say.now, kept = Usage.shared?.days ?? [:]
        let week = (0..<7).reversed().compactMap { Say.calendar.date(byAdding: .day, value: -$0, to: now) }.enumerated().map { n, day in
            (day, sample ? Usage.Day(down: [2, 5, 3, 7, 4, 9, 6][n] * 700_000_000, up: 400_000_000) : kept[Say.key(day)] ?? Usage.Day())
        }
        guard let last = week.last?.1 else { return }
        let today = sample ? last : sum(kept, now), span = InternetCard.spans.first { $0.0 == self["span"] }?.1 ?? "Today"
        c.head("arrow.up.arrow.down", size == .small ? "Internet" : "Internet use", shape: .clover, note: span)
        let all = Say.bytes(today.down + today.up)
        if size == .small {
            c.text(all, 28, .black, c.palette.accent, in: CGRect(x: 16, y: 54, width: c.size.width - 32, height: 36), fit: true)
            c.text(span.lowercased(), 12, .semibold, c.palette.faint, in: CGRect(x: 16, y: 88, width: 130, height: 17))
            for (n, (symbol, count, label)) in [("arrow.down", today.down, "Down"), ("arrow.up", today.up, "Up")].enumerated() {
                let y = 112 + CGFloat(n) * 19
                c.symbol(symbol, 10, c.palette.accent, center: NSPoint(x: 22, y: y + 8), weight: .heavy)
                c.say(label)
                c.text(Say.bytes(count), 12.5, .bold, in: CGRect(x: 34, y: y, width: c.size.width - 50, height: 17))
            }
            return
        }
        c.text(all, 32, .black, c.palette.accent, in: CGRect(x: 16, y: 54, width: 140, height: 42), fit: true)
        c.symbol("arrow.down", 10, c.palette.accent, center: NSPoint(x: 22, y: 111), weight: .heavy)
        c.text("\(Say.bytes(today.down)) down", 12, .semibold, c.palette.faint, in: CGRect(x: 34, y: 102, width: 120, height: 17))
        c.symbol("arrow.up", 10, c.palette.accent, center: NSPoint(x: 22, y: 130), weight: .heavy)
        c.text("\(Say.bytes(today.up)) up", 12, .semibold, c.palette.faint, in: CGRect(x: 34, y: 121, width: 120, height: 17))
        let most = max(1, week.map { $0.1.down + $0.1.up }.max() ?? 1), wide: CGFloat = 23, left = c.size.width - 16 - wide * 7
        for (n, (day, use)) in week.enumerated() {
            let part = CGFloat(use.down + use.up) / CGFloat(most), high = max(10, 66 * part), x = left + CGFloat(n) * wide
            c.pill(CGRect(x: x + 4, y: 128 - high, width: wide - 8, height: high), n == 6 ? c.palette.accent : c.palette.track)
            c.text(Say.date(day, "EEEEE"), 10.5, .bold, c.palette.faint, in: CGRect(x: x, y: 132, width: wide, height: 15), align: .center, silent: true)
        }
    }
}

final class LoadCard: Card {
    override func look() { if !sample { Load.shared.look() } }
    override func next(_ now: Date) -> Date? { now + (Load.shared.busy == nil ? 2.1 : 5) }

    override func draw(_ c: Canvas) {
        let load = Load.shared, busy = sample ? 0.23 : load.busy ?? 0, memory = sample ? 0.61 : load.memory
        let used = sample ? "9.8 GB" : Say.bytes(load.used, memory: true)
        let rows = [("cpu", "Processor", busy, "\(Int((busy * 100).rounded()))%"), ("memorychip", "Memory", memory, size == .small ? "\(Int((memory * 100).rounded()))%" : used)]
        if size == .small {
            for (n, (symbol, title, part, words)) in rows.enumerated() {
                let y = 16 + CGFloat(n) * 68
                c.badge(symbol, at: NSPoint(x: 14, y: y), side: 30, shape: n == 0 ? .cookie9 : .cookie4)
                c.text(title, 11.5, .semibold, c.palette.faint, in: CGRect(x: 52, y: y - 2, width: c.size.width - 62, height: 16), fit: true)
                c.text(words, 18, .black, c.palette.accent, in: CGRect(x: 52, y: y + 11, width: c.size.width - 62, height: 24), fit: true)
                c.bar(part, in: CGRect(x: 18, y: y + 42, width: c.size.width - 36, height: 8), wave: false)
            }
        } else {
            for (n, (symbol, title, part, words)) in rows.enumerated() {
                let x = CGFloat(n) * c.size.width / 2, middle = NSPoint(x: x + 56, y: 82)
                c.ring(part, center: middle, radius: 34, thick: 8, wave: false)
                c.symbol(symbol, 22, c.palette.accent, center: middle)
                c.text(title, 12, .semibold, c.palette.faint, in: CGRect(x: x + 100, y: 62, width: 64, height: 17), fit: true)
                c.text(words, 19, .black, c.palette.ink, in: CGRect(x: x + 100, y: 78, width: 64, height: 26), fit: true)
            }
        }
        c.hit("open", c.rect.insetBy(dx: 0, dy: 16), "Open Activity Monitor") {
            if let app = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.ActivityMonitor") { NSWorkspace.shared.openApplication(at: app, configuration: .init()) }
        }
    }
}
