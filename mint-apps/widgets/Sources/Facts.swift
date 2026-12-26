// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What the cards know about this Mac: battery, disk, processor, internet use, calendar. Asked for when a card wants it.

import AppKit
import EventKit
import IOKit.ps

/// Dates and numbers in the user's own way of writing them.
@MainActor
enum Say {
    /// Stands still in pictures of the cards (Tests/).
    static var fixed: Date?
    static var now: Date { fixed ?? Date() }
    static var calendar: Calendar { Calendar.autoupdatingCurrent }
    private static var made: [String: DateFormatter] = [:]

    static func date(_ date: Date, _ template: String, zone: TimeZone? = nil) -> String {
        let key = "\(template)|\(zone?.identifier ?? "")"
        let format = made[key] ?? {
            let new = DateFormatter()
            new.locale = .autoupdatingCurrent
            new.timeZone = zone ?? .autoupdatingCurrent
            new.setLocalizedDateFormatFromTemplate(template)
            made[key] = new
            return new
        }()
        return format.string(from: date)
    }

    static func fahrenheit(_ unit: String) -> Bool { unit == "auto" ? UnitTemperature(forLocale: .autoupdatingCurrent) == .fahrenheit : unit == "f" }

    static func forget() { made = [:]; is24 = clockIs24() }
    static var is24 = clockIs24()
    private static func clockIs24() -> Bool {
        !(DateFormatter.dateFormat(fromTemplate: "j", options: 0, locale: .autoupdatingCurrent) ?? "HH").contains("a")
    }

    /// (hours, minutes) as a clock shows them: "09", "41", or "9", "41" with a 12-hour clock.
    /// `hours`: "12", "24", or as the Mac has it.
    static func clock(_ date: Date, zone: TimeZone? = nil, hours: String = "auto") -> (String, String) {
        let is24 = hours == "auto" ? is24 : hours == "24"
        var calendar = calendar
        if let zone { calendar.timeZone = zone }
        let part = calendar.dateComponents([.hour, .minute], from: date), hour = part.hour ?? 0
        return (is24 ? String(format: "%02d", hour) : String((hour + 11) % 12 + 1), String(format: "%02d", part.minute ?? 0))
    }

    /// "AM" or "PM" with a 12-hour clock.
    static func half(_ date: Date, zone: TimeZone, hours: String) -> String {
        guard hours == "auto" ? !is24 : hours == "12" else { return "" }
        var calendar = calendar
        calendar.timeZone = zone
        return calendar.component(.hour, from: date) < 12 ? calendar.amSymbol : calendar.pmSymbol
    }

    /// 280 GB, 9.8 GB, 1.5 TB: three digits are enough. `memory`: a GB is 1024 MB, as macOS counts memory.
    static func bytes(_ count: Int64, memory: Bool = false) -> String {
        let step = memory ? 1024.0 : 1000, units = ["MB", "GB", "TB"]
        var size = Double(max(0, count)) / step / step, unit = 0
        while size >= 999.5, unit < 2 { size /= step; unit += 1 }
        let digits = unit == 0 || size >= 99.95 ? 0 : 1, format = NumberFormatter()
        format.numberStyle = .decimal
        format.maximumFractionDigits = digits
        return "\(format.string(from: size as NSNumber) ?? "0") \(units[unit])"
    }

    static func days(from: Date, to: Date) -> Int {
        calendar.dateComponents([.day], from: calendar.startOfDay(for: from), to: calendar.startOfDay(for: to)).day ?? 0
    }

    static func number(_ value: Int) -> String { NumberFormatter.localizedString(from: value as NSNumber, number: .decimal) }

    static func span(minutes: Int) -> String {
        minutes < 60 ? "\(minutes) min" : minutes % 60 == 0 ? "\(minutes / 60) h" : "\(minutes / 60) h \(minutes % 60) min"
    }

    /// A day as it is kept in the file: the same whatever the user's calendar and region are.
    static func key(_ date: Date) -> String {
        var plain = Calendar(identifier: .gregorian)
        plain.timeZone = .autoupdatingCurrent
        let part = plain.dateComponents([.year, .month, .day], from: date)
        return String(format: "%04d-%02d-%02d", part.year ?? 0, part.month ?? 0, part.day ?? 0)
    }

    static func day(_ key: String) -> Date? {
        let part = key.split(separator: "-").compactMap { Int($0) }
        guard part.count == 3 else { return nil }
        var plain = Calendar(identifier: .gregorian)
        plain.timeZone = .autoupdatingCurrent
        return plain.date(from: DateComponents(year: part[0], month: part[1], day: part[2]))
    }

    static func nextMinute(_ now: Date) -> Date { Date(timeIntervalSince1970: (now.timeIntervalSince1970 / 60).rounded(.down) * 60 + 60) }
    /// The end of this day. (Where the clocks change at midnight, a day begins at one o'clock.)
    static func midnight(_ now: Date, _ there: Calendar? = nil) -> Date { (there ?? calendar).dateInterval(of: .day, for: now)?.end ?? now + 86400 }
}

struct Battery: Equatable {
    var part = 0.0, charging = false, plugged = false, minutes: Int?

    /// nil: this Mac has none.
    static func now() -> Battery? {
        let info = IOPSCopyPowerSourcesInfo().takeRetainedValue()
        for source in IOPSCopyPowerSourcesList(info).takeRetainedValue() as [CFTypeRef] {
            guard let facts = IOPSGetPowerSourceDescription(info, source)?.takeUnretainedValue() as? [String: Any],
                  facts[kIOPSTypeKey] as? String == kIOPSInternalBatteryType,
                  let have = facts[kIOPSCurrentCapacityKey] as? Int, let most = facts[kIOPSMaxCapacityKey] as? Int, most > 0 else { continue }
            let charging = facts[kIOPSIsChargingKey] as? Bool ?? false
            let left = facts[charging ? kIOPSTimeToFullChargeKey : kIOPSTimeToEmptyKey] as? Int ?? -1
            return Battery(part: Double(have) / Double(most), charging: charging,
                           plugged: facts[kIOPSPowerSourceStateKey] as? String == kIOPSACPowerValue, minutes: left > 0 ? left : nil)
        }
        return nil
    }
}

struct Disk {
    let free: Int64, all: Int64

    static func now() -> Disk? {
        let keys: Set<URLResourceKey> = [.volumeAvailableCapacityForImportantUsageKey, .volumeTotalCapacityKey]
        guard let facts = try? URL(fileURLWithPath: "/").resourceValues(forKeys: keys),
              let free = facts.volumeAvailableCapacityForImportantUsage, let all = facts.volumeTotalCapacity, all > 0 else { return nil }
        return Disk(free: free, all: Int64(all))
    }
}

/// How busy the processor is and how much memory is in use, as Activity Monitor counts it.
@MainActor
final class Load {
    static let shared = Load()
    private(set) var busy: Double?                      // 0...1, between the last two looks
    private(set) var recent: [Double] = []
    private(set) var memory = 0.0, used: Int64 = 0
    let all = Int64(ProcessInfo.processInfo.physicalMemory)
    private var before: (busy: UInt64, all: UInt64)?
    private var at = Date.distantPast

    /// Several cards may ask: one look every two seconds is enough for all.
    func look() {
        guard Date().timeIntervalSince(at) > 2 else { return }
        if Date().timeIntervalSince(at) > 60 { before = nil }           // (it was not on the screen: not a mean over hours)
        at = Date()
        var load = host_cpu_load_info(), size = mach_msg_type_number_t(MemoryLayout<host_cpu_load_info>.size / MemoryLayout<integer_t>.size)
        let host = mach_host_self()
        defer { mach_port_deallocate(mach_task_self_, host) }
        let ok = withUnsafeMutablePointer(to: &load) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(size)) { host_statistics(host, HOST_CPU_LOAD_INFO, $0, &size) }
        }
        if ok == KERN_SUCCESS {
            let (user, system, idle, nice) = load.cpu_ticks
            let work = UInt64(user) + UInt64(system) + UInt64(nice), all = work + UInt64(idle)
            if let before, all > before.all, work >= before.busy {
                let part = Double(work - before.busy) / Double(all - before.all)
                busy = part
                recent = Array((recent + [part]).suffix(40))
            }
            before = (work, all)
        }
        var pages = vm_statistics64(), count = mach_msg_type_number_t(MemoryLayout<vm_statistics64>.size / MemoryLayout<integer_t>.size)
        let read = withUnsafeMutablePointer(to: &pages) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { host_statistics64(host, HOST_VM_INFO64, $0, &count) }
        }
        if read == KERN_SUCCESS {
            let mine = Int64(pages.internal_page_count) - Int64(pages.purgeable_count)
            used = min(all, max(0, mine + Int64(pages.wire_count) + Int64(pages.compressor_page_count)) * Int64(vm_kernel_page_size))
            memory = Double(used) / Double(all)
        }
    }
}

/// What came and went over Wi-Fi and cable, a day at a time. macOS counts from the start of the Mac; the days are kept here.
@MainActor
final class Usage {
    struct Day: Codable, Equatable { var down: Int64 = 0, up: Int64 = 0 }
    private struct Kept: Codable {
        var days: [String: Day] = [:], last: [String: Day] = [:], boot = 0.0, awake = 0.0
    }
    private var kept = Kept()
    private let file: URL
    static var shared: Usage?

    init(_ folder: URL) {
        file = folder.appendingPathComponent("usage.json")
        if let raw = try? Data(contentsOf: file), let old = try? JSONDecoder().decode(Kept.self, from: raw) { kept = old }
    }

    var days: [String: Day] { kept.days }

    func look(_ now: Date = Date()) { count(Usage.counters(), boot: Usage.boot(), awake: ProcessInfo.processInfo.systemUptime, now) }

    /// `have`: the counters of each connection now. `awake`: seconds since the start of the Mac, without its sleep. After an
    /// hour in which nobody counted (Mint was off, no such widget was there) it starts anew: that hour may have been last week.
    func count(_ have: [String: Day], boot: Double, awake: Double, _ now: Date) {
        guard !have.isEmpty else { return }
        let again = abs(boot - kept.boot) > 90                          // (its clock is set a little now and then)
        let known = kept.boot != 0 && awake - (again ? 0 : kept.awake) < 3600
        let wide = (Array(have.values) + Array(kept.last.values)).contains { max($0.down, $0.up) >= 1 << 32 }
        func more(_ name: String, _ new: Int64, _ old: Int64) -> Int64 {
            if new >= old { return new - old }
            let over = new + (1 << 32) - old                            // some macOS versions may count to 4 GB and start again
            return name == "en0" && !wide && over < 1 << 31 ? over : new
        }
        var today = kept.days[Say.key(now)] ?? Day()
        if known {
            for (name, new) in have {
                let old = again ? Day() : kept.last[name] ?? Day()
                today.down += more(name, new.down, old.down)
                today.up += more(name, new.up, old.up)
            }
        }
        kept.days[Say.key(now)] = today
        for key in kept.days.keys.sorted().dropLast(62) { kept.days[key] = nil }
        kept.last = again ? have : kept.last.merging(have) { $1 }       // (one that is away for a moment is still known)
        (kept.boot, kept.awake) = (boot, awake)
        if let raw = try? JSONEncoder().encode(kept) { try? raw.write(to: file, options: .atomic) }
    }

    private static func boot() -> Double {
        var time = timeval(), size = MemoryLayout<timeval>.size
        return sysctlbyname("kern.boottime", &time, &size, nil, 0) == 0 ? Double(time.tv_sec) : 1
    }

    /// The counters of the real connections (en0, en1, …), not of the virtual ones over them.
    private static func counters() -> [String: Day] {
        var name: [Int32] = [CTL_NET, PF_ROUTE, 0, 0, NET_RT_IFLIST2, 0], size = 0
        guard sysctl(&name, 6, nil, &size, nil, 0) == 0, size > 0 else { return [:] }
        var raw = [UInt8](repeating: 0, count: size)
        guard sysctl(&name, 6, &raw, &size, nil, 0) == 0 else { return [:] }
        var found: [String: Day] = [:]
        raw.withUnsafeBytes { bytes in
            var at = 0
            while at + MemoryLayout<if_msghdr>.size <= size {
                let head = bytes.loadUnaligned(fromByteOffset: at, as: if_msghdr.self)
                if head.ifm_msglen == 0 { break }
                if Int32(head.ifm_type) == RTM_IFINFO2, at + MemoryLayout<if_msghdr2>.size <= size {
                    let full = bytes.loadUnaligned(fromByteOffset: at, as: if_msghdr2.self)
                    var text = [CChar](repeating: 0, count: Int(IF_NAMESIZE))
                    if if_indextoname(UInt32(full.ifm_index), &text) != nil {
                        let name = String(cString: text)
                        if name.hasPrefix("en") {
                            found[name] = Day(down: Int64(clamping: full.ifm_data.ifi_ibytes), up: Int64(clamping: full.ifm_data.ifi_obytes))
                        }
                    }
                }
                at += Int(head.ifm_msglen)
            }
        }
        return found
    }
}

struct Event {
    let title: String, start: Date, end: Date, allDay: Bool, color: NSColor
    /// The calendar it is in, by its identifier.
    var source = ""
    /// Its name for the Calendar app; one of a series is found by its day too.
    var id = "", series = false

    /// The Calendar app at this event. (Not documented by Apple; other calendar apps use it, and an odd one just opens Calendar.)
    var link: URL? {
        guard !id.isEmpty, let name = id.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else { return nil }
        let format = DateFormatter()
        format.locale = Locale(identifier: "en_US_POSIX")
        format.calendar = Calendar(identifier: .gregorian)
        format.timeZone = allDay ? .autoupdatingCurrent : TimeZone(identifier: "UTC")
        format.dateFormat = "yyyyMMdd'T'HHmmss'Z'"
        return URL(string: "ical://ekevent/\(series ? format.string(from: start) + "/" : "")\(name)?method=show&options=more")
    }
}

/// The user's calendars, read only. Nothing is asked for until someone clicks "Allow".
@MainActor
final class Agenda {
    static let shared = Agenda()
    static let changed = Notification.Name("mint.widgets.calendar")
    nonisolated private static let queue = DispatchQueue(label: "mint.widgets.calendar", qos: .utility)
    nonisolated(unsafe) private static var store: EKEventStore?      // used on `queue`
    private var got: [String: [Event]] = [:]
    /// All calendars there are, for the menu: known once events were read.
    private(set) var calendars: [(id: String, name: String, birthdays: Bool)] = []
    /// Those with events, those with birthdays, or all.
    enum Which { case events, birthdays, all }
    private var asked: [String: Int] = [:], number = 0, old: Set<String> = []       // `old`: shown until the new answer is there
    private var read = Date.distantPast
    private var watching = false
    private lazy var was = allowed
    private var asking: EKEventStore?

    var allowed: Bool { EKEventStore.authorizationStatus(for: .event) == .fullAccess }

    /// The events of these days (nil: not known yet; `changed` is posted when they are).
    func events(from: Date, to: Date, _ which: Which = .events) -> [Event]? {
        guard allowed else { return nil }
        let key = "\(Say.key(from))|\(Say.key(to))|\(which)"
        if let have = got[key], !old.contains(key) { return have }
        guard let turn = ask(key) else { return got[key] }
        watch()
        Agenda.queue.async {
            let store = Agenda.store ?? EKEventStore()
            Agenda.store = store
            let there = store.calendars(for: .event), all = there.filter { which == .all || ($0.type == .birthday) == (which == .birthdays) }
            let found = all.isEmpty ? [] : store.events(matching: store.predicateForEvents(withStart: from, end: to, calendars: all))
            // (what was called off, or what the user said no to, isn't on)
            let events = found.filter { event in event.status != .canceled && !(event.attendees ?? []).contains { $0.isCurrentUser && $0.participantStatus == .declined } }
                .sorted { $0.startDate < $1.startDate }.map {
                    Event(title: $0.title ?? "", start: $0.startDate, end: $0.endDate, allDay: $0.isAllDay, color: $0.calendar?.color ?? .systemRed,
                          source: $0.calendar?.calendarIdentifier ?? "", id: $0.calendarItemIdentifier, series: $0.hasRecurrenceRules || $0.isDetached)
                }
            let titles = Dictionary(grouping: there, by: \.title)            // (two "Holidays": with their accounts)
            let names = there.map { (id: $0.calendarIdentifier, name: (titles[$0.title]?.count ?? 0) > 1 ? "\($0.title) (\($0.source?.title ?? "?"))" : $0.title, birthdays: $0.type == .birthday) }.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard self.take(key, turn, events) else { return }
                    self.calendars = names
                    NotificationCenter.default.post(name: Agenda.changed, object: nil)
                }
            }
        }
        return got[key]
    }

    /// -> the number of this question, or nil while the same one is on its way.
    func ask(_ key: String) -> Int? {
        guard asked[key] == nil else { return nil }
        number += 1
        asked[key] = number
        return number
    }
    /// false: something changed since that question, and there is a newer one or will be.
    func take(_ key: String, _ turn: Int, _ events: [Event]) -> Bool {
        guard asked[key] == turn else { return false }
        asked[key] = nil
        if got.count > 16 { (got, old) = ([:], []) }
        old.remove(key)
        got[key] = events
        return true
    }

    private func watch() {
        guard !watching else { return }
        watching = true
        NotificationCenter.default.addObserver(forName: .EKEventStoreChanged, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.renew() }
        }
    }

    /// Something changed: what is known stays on the cards until it is read anew, so that nothing blinks.
    func renew() {
        old = Set(got.keys)
        asked = [:]
        read = Date()
        NotificationCenter.default.post(name: Agenda.changed, object: nil)
    }

    /// Another time zone, or another answer to "may Mint read it": all from the start.
    func forget() {
        (got, old, asked) = ([:], [], [:])
        read = Date()
        Agenda.queue.async { Agenda.store = nil }
        NotificationCenter.default.post(name: Agenda.changed, object: nil)
    }

    /// Allowed or not any more since the last time: in Mint's Settings or macOS's own, which tell nobody.
    func check() {
        // Now and then: accounts elsewhere are asked for news, and all is read once more, should macOS have said nothing.
        if allowed, watching, Date().timeIntervalSince(read) > 900 {
            Agenda.queue.async { Agenda.store?.refreshSourcesIfNecessary() }
            renew()
        }
        guard allowed != was else { return }
        was = allowed
        forget()
    }

    func allow() {
        let status = EKEventStore.authorizationStatus(for: .event)
        if status == .fullAccess { return forget() }
        guard status == .notDetermined || status == .writeOnly else {
            if let pane = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Calendars") {
                NSWorkspace.shared.open(pane)
            }
            return
        }
        NSApp.activate(ignoringOtherApps: true)        // (macOS shows its box only for the app in front)
        let store = EKEventStore()
        asking = store                                 // (kept until the answer is there)
        store.requestFullAccessToEvents { _, _ in
            DispatchQueue.main.async { MainActor.assumeIsolated { self.asking = nil; self.was = self.allowed; self.forget() } }
        }
    }
}
