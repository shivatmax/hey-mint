// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A volume for a website. A browser makes one sound of all its tabs, and macOS can only change that one. So while an added website is what a browser plays,
// the browser has that website's volume; afterwards it has its own again.
//
// Which tab plays, no browser tells. `Choice` works it out from what is known: the addresses of the tabs, which one is in front, and whether the
// microphone is in use. The addresses are looked at only while a browser plays and a website was added; nothing of them is kept.

import AppKit

struct Site: Equatable {
    let key: String, name: String, hosts: [String], logo: String
    var calls = false                                        // people talk there
}

enum Sites {
    static let mark = "site:"
    static let known = [
        Site(key: "site:meet.google.com", name: "Google Meet", hosts: ["meet.google.com"], logo: "googlemeet", calls: true),
        Site(key: "site:youtube.com", name: "YouTube", hosts: ["youtube.com"], logo: "youtube"),
        Site(key: "site:open.spotify.com", name: "Spotify on the web", hosts: ["open.spotify.com"], logo: "spotify"),
        Site(key: "site:zoom.us", name: "Zoom on the web", hosts: ["zoom.us"], logo: "zoom", calls: true),
        Site(key: "site:teams.microsoft.com", name: "Teams on the web", hosts: ["teams.microsoft.com", "teams.live.com", "teams.cloud.microsoft"], logo: "microsoftteams", calls: true),
        Site(key: "site:app.slack.com", name: "Slack on the web", hosts: ["app.slack.com"], logo: "slack", calls: true),
        Site(key: "site:discord.com", name: "Discord on the web", hosts: ["discord.com"], logo: "discord", calls: true),
        Site(key: "site:web.whatsapp.com", name: "WhatsApp on the web", hosts: ["web.whatsapp.com"], logo: "whatsapp", calls: true)]

    static func isSite(_ key: String) -> Bool { key.hasPrefix(mark) }
    static func named(_ key: String) -> Site {
        let host = String(key.dropFirst(mark.count))
        return known.first { $0.key == key } ?? Site(key: key, name: host, hosts: [host], logo: "")
    }

    /// "https://www.Example.com/watch?v=1", "example.com" -> "example.com". nil: no address.
    static func host(_ words: String) -> String? {
        var text = words.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !text.isEmpty, !text.contains(where: \.isWhitespace) else { return nil }
        if !text.contains("://") { text = "https://" + text }
        guard let url = URL(string: text), ["http", "https"].contains(url.scheme), var host = url.host, host.contains("."), !host.hasSuffix("."), !host.hasPrefix(".") else { return nil }
        for part in ["www.", "m."] where host.hasPrefix(part) && host.dropFirst(part.count).contains(".") { host = String(host.dropFirst(part.count)) }
        return host
    }
    /// The key for what somebody typed: one of the known, or one of its own.
    static func key(typed words: String) -> String? {
        guard let host = host(words) else { return nil }
        return known.first { $0.hosts.contains(host) }?.key ?? mark + host
    }
    /// Which of the added websites an address belongs to: the one that says it most exactly ("music.example.com" before "example.com").
    static func of(_ host: String, among keys: [String]) -> String? {
        var best: (key: String, long: Int)?
        for key in keys {
            for part in named(key).hosts where host == part || host.hasSuffix("." + part) {
                if part.count > best?.long ?? 0 { best = (key, part.count) }
            }
        }
        return best?.key
    }
}

/// What the tabs of a browser are: hosts only.
struct Tabs: Equatable {
    var open: Set<String> = [], front = ""
}

/// Which added website a browser plays.
struct Choice {
    /// s without sound after which a website in the background is forgotten, if another page is in front than before. (Else it was only paused.)
    static let rest = 60.0
    private(set) var now: String?
    private var played = -1.0e9, before = ""

    /// The sound is back after a pause: most likely the same website, until the browser has answered. (One that was made silent isn't loud first.)
    func goesOn(_ keys: [String], at time: Double) -> String? { now.flatMap { keys.contains($0) && time - played <= Choice.rest ? $0 : nil } }

    mutating func see(_ tabs: Tabs, _ keys: [String], microphone: Bool, at time: Double) -> String? {
        let open = Set(tabs.open.compactMap { Sites.of($0, among: keys) }), front = Sites.of(tabs.front, among: keys)
        let calls = open.filter { Sites.named($0).calls }.sorted()
        if microphone, !calls.isEmpty {
            now = front.flatMap { calls.contains($0) ? $0 : nil } ?? now.flatMap { calls.contains($0) ? $0 : nil } ?? calls[0]
        } else if let front {
            now = front                                      // what one looks at
        } else if let old = now, !open.contains(old) || time - played > Choice.rest && tabs.front != before {
            now = nil                                        // (else it goes on in the background)
        }
        (played, before) = (time, tabs.front)
        return now
    }
}

/// Asks the browsers for their tabs, on a queue of its own: a busy browser may take a second to answer.
final class Browsers: @unchecked Sendable {
    /// Those that can say which tabs they have, with their word for a tab and for the one in front.
    static let known: [String: (tab: String, front: String, url: String)] = [
        "com.google.Chrome": ("CrTb", "acTa", "URL "), "com.brave.Browser": ("CrTb", "acTa", "URL "), "com.microsoft.edgemac": ("CrTb", "acTa", "URL "),
        "com.apple.Safari": ("bTab", "cTab", "pURL")]
    static let every = 2.0, quiet = 4.0                      // s between two looks; without sound until the website is over

    private let queue = DispatchQueue(label: "mint.sound.tabs", qos: .userInitiated), home: DispatchQueue, changed: () -> Void
    private var looked: [String: Double] = [:], played: [String: Double] = [:], busy: Set<String> = [], asked: Set<String> = []
    private var choices: [String: Choice] = [:]
    /// Browser -> the website it plays. And the browsers macOS doesn't let Mint ask.
    private(set) var plays: [String: String] = [:], blind: Set<String> = []

    /// Everything here is on `home`, the engine's queue, but the question itself. `changed`: another website plays.
    init(on home: DispatchQueue, changed: @escaping () -> Void) { (self.home, self.changed) = (home, changed) }

    /// -> it wants to be called again soon.
    func see(_ players: [Player], _ keys: [String], at now: Double) -> Bool {
        guard !keys.isEmpty else { (plays, choices, looked, played, asked, blind) = ([:], [:], [:], [:], [], []); return false }
        var again = false
        for player in players where Browsers.known[player.key] != nil {
            if player.plays { played[player.key] = now }
            guard now - played[player.key, default: -1e9] < Browsers.quiet else { plays[player.key] = nil; continue }
            again = true
            if player.plays, plays[player.key] == nil, !blind.contains(player.key), let old = choices[player.key]?.goesOn(keys, at: now) { plays[player.key] = old }
            guard player.plays, !busy.contains(player.key), now - looked[player.key, default: -1e9] >= Browsers.every else { continue }
            looked[player.key] = now
            look(player, keys)
        }
        let here = Set(players.map(\.key))
        plays = plays.filter { here.contains($0.key) }
        return again
    }

    /// A website was just added: macOS asks now whether Mint may see the tabs, and not later out of the blue.
    func ask() {
        for key in Browsers.known.keys.sorted() {
            guard let pid = NSRunningApplication.runningApplications(withBundleIdentifier: key).first?.processIdentifier, pid > 0 else { continue }
            queue.async { [weak self] in
                let answer = Browsers.read(key, pid, asking: true)
                self?.home.async {
                    self?.asked.insert(key)
                    if case .no = answer { self?.blind.insert(key) } else { self?.blind.remove(key) }
                    self?.changed()
                }
            }
        }
    }

    private func look(_ player: Player, _ keys: [String]) {
        let key = player.key, pid = player.pid, first = !asked.contains(key), microphone = player.listens
        busy.insert(key)
        queue.async { [weak self] in
            var answer = Browsers.read(key, pid, asking: false)
            if case .mustAsk = answer, first { answer = Browsers.read(key, pid, asking: true) }      // (once: macOS asks the user whether Mint may)
            self?.home.async { self?.heard(key, answer, keys, microphone) }
        }
    }
    private func heard(_ key: String, _ answer: Answer, _ keys: [String], _ microphone: Bool) {
        busy.remove(key)
        asked.insert(key)
        let old = (plays, blind)
        switch answer {
        case .tabs(let tabs):
            blind.remove(key)
            plays[key] = choices[key, default: Choice()].see(tabs, keys, microphone: microphone, at: ProcessInfo.processInfo.systemUptime)
        case .no, .mustAsk: blind.insert(key); plays[key] = nil
        case .nothing: break                                 // (busy: it goes on as it was)
        }
        if old != (plays, blind) { changed() }
    }

    // --- the question, as an Apple event right to that program

    enum Answer { case tabs(Tabs), no, mustAsk, nothing }

    /// `pid`: that one copy of the browser. (Coding agents often have one of their own beside the user's.)
    static func read(_ bundle: String, _ pid: pid_t, asking: Bool) -> Answer {
        guard let words = known[bundle] else { return .nothing }
        let windows = all("cwin", in: .null())
        let addresses = ask(pid, property(words.url, of: all(words.tab, in: windows)), asking: asking)
        if addresses.error == -1743 { return .no }
        if addresses.error == -1744 { return .mustAsk }
        guard let found = addresses.value else { return .nothing }
        let front = ask(pid, property(words.url, of: property(words.front, of: windows)), asking: false).value.map(texts) ?? []         // (windows come front first)
        return .tabs(Tabs(open: Set(texts(found).compactMap(Sites.host)), front: front.first.flatMap(Sites.host) ?? ""))
    }

    private static func code(_ text: String) -> OSType { text.utf8.reduce(0) { $0 << 8 | OSType($1) } }
    private static func object(_ want: String, _ form: String, _ which: NSAppleEventDescriptor, in place: NSAppleEventDescriptor) -> NSAppleEventDescriptor {
        let record = NSAppleEventDescriptor.record()
        record.setDescriptor(NSAppleEventDescriptor(typeCode: code(want)), forKeyword: code("want"))
        record.setDescriptor(NSAppleEventDescriptor(enumCode: code(form)), forKeyword: code("form"))
        record.setDescriptor(which, forKeyword: code("seld"))
        record.setDescriptor(place, forKeyword: code("from"))
        return record.coerce(toDescriptorType: code("obj ")) ?? .null()
    }
    private static func all(_ want: String, in place: NSAppleEventDescriptor) -> NSAppleEventDescriptor {
        var every = code("all ")
        let which = NSAppleEventDescriptor(descriptorType: code("abso"), data: Data(bytes: &every, count: 4)) ?? .null()
        return object(want, "indx", which, in: place)
    }
    private static func property(_ name: String, of place: NSAppleEventDescriptor) -> NSAppleEventDescriptor {
        object("prop", "prop", NSAppleEventDescriptor(typeCode: code(name)), in: place)
    }
    private static func ask(_ pid: pid_t, _ what: NSAppleEventDescriptor, asking: Bool) -> (value: NSAppleEventDescriptor?, error: Int) {
        let event = NSAppleEventDescriptor(eventClass: code("core"), eventID: code("getd"), targetDescriptor: NSAppleEventDescriptor(processIdentifier: pid),
                                           returnID: -1, transactionID: 0)
        event.setParam(what, forKeyword: code("----"))
        let options = asking ? 0x3 | 0x10 : 0x3 | 0x10 | 0x20000             // wait for the answer, never bring it forward; and don't make macOS ask the user
        do {
            let reply = try event.sendEvent(options: NSAppleEventDescriptor.SendOptions(rawValue: UInt(options)), timeout: asking ? 90 : 1.5)
            if let failed = reply.paramDescriptor(forKeyword: code("errn"))?.int32Value, failed != 0 { return (nil, Int(failed)) }
            return (reply.paramDescriptor(forKeyword: code("----")), 0)
        } catch { return (nil, (error as NSError).code) }
    }
    private static func texts(_ value: NSAppleEventDescriptor) -> [String] {
        guard value.descriptorType == code("list") else { return value.stringValue.map { [$0] } ?? [] }
        guard value.numberOfItems > 0 else { return [] }
        return (1...value.numberOfItems).flatMap { n in value.atIndex(n).map(texts) ?? [] }
    }
}
