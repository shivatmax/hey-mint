// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The list of what listens on this Mac: one line for each server with all its ports, not one for each of its programs. And stopping one.

import AppKit
import Darwin
import Foundation

struct Service: Identifiable, Equatable {
    var program: Program, kind: Kind, title: String, words: String
    var doors: [Door], guests = 0, use = Use(), helpers = 0, threads = 0
    var folder = "", line = "", by = "", label: String?, why: String?, carries = false
    var id: String { program.id }
    var ports: [UInt16] { Array(Set(doors.map(\.port))).sorted() }
    /// Can others on the network connect, too?
    var isOpen: Bool { doors.contains(where: \.isOpen) }
    var app: String? { What.app(program.path) }
}

/// Looks again and again; what doesn't change is asked once. Used from one queue only.
final class Scanner: @unchecked Sendable {
    private struct Known { var line: String, path: String, words: [String], folder: String, kind: Kind }
    private var known: [String: Known] = [:], others: [(pid: pid_t, name: String, door: Door)] = [], labels: [pid_t: String] = [:], round = 0, silent = false

    func look() -> [Service] {
        let all = Mac.programs(), me = getuid(), above = Safe.above(all)
        if round % 5 == 0, !silent { others = Mac.others(); silent = others.isEmpty }
        if round % 8 == 0 { labels = Self.labels(Tool.run("/bin/launchctl", ["list"], seconds: 3).text) }
        if round % 8 == 0 { known = [:] }                       // (a program may have become another one, or have a new title)
        round += 1
        var doors: [pid_t: (listens: [Door], guests: Int)] = [:]
        for one in all.values where one.user == me {
            let found = Mac.doors(one.pid)
            if !found.listens.isEmpty { doors[one.pid] = found }
        }
        for one in others where doors[one.pid] == nil && all[one.pid].map({ $0.user != me }) == true { doors[one.pid] = ([], 0) }
        for one in others where all[one.pid].map({ $0.user != me }) == true && doors[one.pid]?.listens.contains(one.door) == false { doors[one.pid]?.listens.append(one.door) }

        let heads = Self.heads(all, doors.mapValues { Set($0.listens.map(\.port)) }, isApp: { [self] in let path = path($0); return What.app(path) != nil || Safe.isHost($0, path) },
                               same: { [self] one, two in let a = all[one].map { about($0).folder } ?? "", b = all[two].map { about($0).folder } ?? ""; return a == b && What.project(a) != nil })
        var below: [pid_t: [pid_t]] = [:]
        for one in all.values where one.pid > 1 { below[one.parent, default: []].append(one.pid) }
        var list: [Service] = [], seen: Set<String> = []
        for (head, members) in heads {
            guard var program = all[head] else { continue }
            let about = about(program)
            program.path = about.path
            seen.insert(program.id)
            var service = Service(program: program, kind: about.kind, title: "", words: "", doors: [])
            for pid in members { service.doors += (doors[pid]?.listens ?? []).filter { !service.doors.contains($0) }; service.guests += doors[pid]?.guests ?? 0 }
            service.doors.sort { ($0.port, $0.address) < ($1.port, $1.address) }
            (service.title, service.words) = Self.words(about.kind, name: program.name, words: about.words, folder: about.folder)
            (service.folder, service.line) = (about.folder, about.line)
            let family = Self.family(head, all, below, members, others: Set(heads.keys))
            for pid in family { service.use = service.use + (Mac.use(pid) ?? Use()) }
            (service.helpers, service.threads) = (family.count - 1, Mac.threads(head))
            service.label = labels[head]
            service.by = by(program, all, service.label)
            service.carries = Safe.carries(program.path, about.words)
            service.why = Safe.why(program, above: above) ?? (service.carries ? "It carries the ports of containers and virtual machines. Stop one of those instead." : nil)
            if about.kind.group == .system {
                service.title = program.pid == 1 ? "macOS" : program.name
                service.words = What.known[program.name] ?? service.ports.compactMap { What.doors[$0] }.first ?? "A part of macOS."
            }
            list.append(service)
        }
        known = known.filter { seen.contains($0.key) }
        return list
    }

    /// Programs of one server: a worker below the one that started it, if both listen and they belong together. -> head: all of them
    static func heads(_ all: [pid_t: Program], _ ports: [pid_t: Set<UInt16>], isApp: (pid_t) -> Bool, same: (pid_t, pid_t) -> Bool = { _, _ in false }) -> [pid_t: Set<pid_t>] {
        var heads: [pid_t: Set<pid_t>] = [:]
        for pid in ports.keys {
            var head = pid, here = pid, seen: Set<pid_t> = [pid]
            while let one = all[here], one.parent > 1, seen.insert(one.parent).inserted {
                here = one.parent
                guard let theirs = ports[here], let up = all[here], let own = all[pid], up.user == own.user else { continue }
                if !theirs.isDisjoint(with: ports[pid] ?? []) || !isApp(here) && (up.group == own.group || same(here, pid)) { head = here }
            }
            heads[head, default: []].insert(pid)
        }
        // (a head may itself be below another head)
        for (head, members) in heads { for (other, others) in heads where other != head && others.contains(head) && heads[head] != nil && heads[other] != nil { heads[other] = others.union(members); heads[head] = nil } }
        return heads
    }
    /// It and everything it started that belongs to it: not what somebody runs from a terminal inside of it.
    /// (PostgreSQL gives each of its workers a group of its own, but they have its name. What has a line of its own isn't counted here.)
    static func family(_ head: pid_t, _ all: [pid_t: Program], _ below: [pid_t: [pid_t]], _ members: Set<pid_t>, others: Set<pid_t> = []) -> Set<pid_t> {
        var family = members.union([head]), next = Array(family)
        while let one = next.popLast() {
            for child in below[one] ?? [] where !others.contains(child) && (all[child]?.group == all[head]?.group || all[child]?.short == all[head]?.short && all[head]?.short.isEmpty == false) && all[child]?.user == all[head]?.user && family.insert(child).inserted { next.append(child) }
        }
        return family
    }
    static func words(_ kind: Kind, name: String, words: [String], folder: String) -> (String, String) {
        let project = What.project(folder), engine = What.plain(name)
        switch kind.group {
        case .apps: return (kind.title, name == kind.title ? "App" : name)
        case .data: return (kind.title, project ?? name)
        case .system: return (kind.title, "")
        case .yours:
            let extra = engine == kind.title.lowercased() ? nil : engine
            return (project ?? kind.title, [project == nil ? nil : kind.title, extra].compactMap { $0 }.joined(separator: " · "))
        }
    }
    static func labels(_ text: String) -> [pid_t: String] {
        var all: [pid_t: String] = [:]
        for line in text.split(separator: "\n") {
            let parts = line.split(separator: "\t")
            if parts.count == 3, let pid = pid_t(parts[0]), !parts[2].hasPrefix("application."), !parts[2].hasPrefix("com.apple.") { all[pid] = String(parts[2]) }
        }
        return all
    }

    private func path(_ pid: pid_t) -> String { Mac.path(pid) }
    private func about(_ one: Program) -> Known {
        if let old = known[one.id] { return old }
        let path = path(one.pid), mine = one.user == getuid(), words = mine ? Mac.words(one.pid) : []
        let new = Known(line: What.line(words), path: path, words: words, folder: mine ? Mac.folder(one.pid) : "", kind: What.kind(path: path, name: path.isEmpty ? one.short : (path as NSString).lastPathComponent, words: words))
        known[one.id] = new
        return new
    }
    /// Who started it, as far as it is known.
    private func by(_ one: Program, _ all: [pid_t: Program], _ label: String?) -> String {
        if label != nil { return "macOS, when you log in" }
        if one.user != getuid() || Safe.isSystem(one.path) { return "macOS" }
        if What.app(one.path) != nil { return "" }
        var here = one, seen: Set<pid_t> = [one.pid], tool = ""
        while here.parent > 1, seen.insert(here.parent).inserted, let up = all[here.parent] {
            here = up
            let path = path(up.pid)
            if let app = What.app(path) { return tool.isEmpty ? What.appName(app) : "\(tool), in \(What.appName(app))" }
            let name = path.isEmpty ? up.short : (path as NSString).lastPathComponent
            if path.contains("/claude/versions/") { tool = "claude" } else if ["tmux", "screen", "claude", "codex"].contains(name.lowercased()) { tool = name }
        }
        return tool.isEmpty ? "Something that has ended since" : tool
    }
}

/// How stopping went.
enum Ending: Equatable {
    case gone
    case partly(name: String, ports: [UInt16])          // it ended, but one that was there before still has some of its ports
    case stays                                          // it was asked, and still runs
    case back(name: String, by: Program?)               // something started it again
    case refused(String)
}

enum Stopper {
    /// Asks it to end, as Ctrl-C and ⌘Q do, and looks whether it did. Everything is checked anew: the list may be old.
    static func stop(_ one: Service, force: Bool = false, wait: Double = 4) -> Ending {
        let all = Mac.programs(), ports = Set(one.ports)
        guard var now = all[one.program.pid], now.start == one.program.start else { return holder(ports, all) { _ in true } ?? .gone }
        now.path = Mac.path(now.pid)
        if let why = Safe.why(now, above: Safe.above(all)) { return .refused(why) }
        if Safe.carries(now.path, Mac.words(now.pid)) { return .refused("It carries the ports of containers and virtual machines.") }
        guard now.path == one.program.path else { return .refused("It has changed since. Look again.") }
        var isQuit = false
        if force { kill(now.pid, SIGKILL) } else if let app = one.app, let running = instance(of: app, with: now.pid, all) {
            isQuit = true
            guard running.terminate() else { return .refused("\(What.appName(app)) doesn't answer.") }
        } else if let label = one.label {
            // (macOS would start it again at once: it has to let go of it)
            let out = Tool.run("/bin/launchctl", ["bootout", "gui/\(getuid())/\(label)"], seconds: 12)
            if out.code != 0, runs(now) { kill(now.pid, SIGTERM) }
        } else if kill(now.pid, SIGTERM) != 0, errno != ESRCH { return .refused("macOS doesn't allow it.") }
        let end = Date().addingTimeInterval(force ? 2 : wait)
        while runs(now) { if Date() > end { return .stays }; usleep(60_000) }
        guard !ports.isEmpty else { return .gone }
        if isQuit {                                                             // (an app doesn't come back by itself, but a part of it may still be there)
            let late = Date().addingTimeInterval(1.6)
            while let left = holder(ports, Mac.programs(), { $0.pid != one.program.pid && all[$0.pid]?.start == $0.start }) { if Date() > late { return left }; usleep(200_000) }
            return .gone
        }
        // is something there again? (nodemon, pm2 and the like)
        let again = Date().addingTimeInterval(1.6), late = Date().addingTimeInterval(wait)
        var left: Ending?
        while Date() < again || left != nil && Date() < late {                  // (what it started may need a moment longer)
            usleep(200_000)
            let now = Mac.programs()
            left = holder(ports, now) { $0.pid != one.program.pid && all[$0.pid]?.start == $0.start }
            for new in now.values where new.user == getuid() && new.start > one.program.start && all[new.pid]?.start != new.start {
                guard !ports.isDisjoint(with: Set(Mac.doors(new.pid).listens.map(\.port))) else { continue }
                return .back(name: What.plain(new.name), by: keeper(new, now, before: all))
            }
        }
        return left ?? .gone
    }
    /// Who has one of these ports now.
    private static func holder(_ ports: Set<UInt16>, _ all: [pid_t: Program], _ fits: (Program) -> Bool) -> Ending? {
        for var one in all.values where one.user == getuid() && fits(one) {
            let still = ports.intersection(Mac.doors(one.pid).listens.map(\.port))
            guard !still.isEmpty else { continue }
            one.path = Mac.path(one.pid)
            return .partly(name: What.plain(one.name), ports: still.sorted())
        }
        return nil
    }
    static func instances(of app: String) -> [NSRunningApplication] { NSWorkspace.shared.runningApplications.filter { $0.bundleURL?.path == app } }
    /// The open copy of an app that this program is or belongs to: a second Chrome with its own profile isn't the everyday one. nil: it is a program by itself, and ends without the app.
    static func instance(of app: String, with pid: pid_t, _ all: [pid_t: Program]) -> NSRunningApplication? {
        let open = instances(of: app), one = nearest(open.map(\.processIdentifier), to: pid, all)
        return open.first { $0.processIdentifier == one }
    }
    static func nearest(_ open: [pid_t], to pid: pid_t, _ all: [pid_t: Program]) -> pid_t? {
        var here = pid, seen: Set<pid_t> = []
        while here > 1, seen.insert(here).inserted {
            if open.contains(here) { return here }
            here = all[here]?.parent ?? 0
        }
        return nil
    }
    private static func runs(_ one: Program) -> Bool { Mac.program(one.pid)?.start == one.start }

    /// The program that keeps starting it: above it, there before, and no shell, terminal or app.
    private static func keeper(_ new: Program, _ all: [pid_t: Program], before: [pid_t: Program]) -> Program? {
        guard new.parent > 1, var up = all[new.parent], before[up.pid]?.start == up.start else { return nil }
        up.path = Mac.path(up.pid)
        if Safe.isHost(up.pid, up.path) || What.app(up.path) != nil { return nil }
        return Safe.why(up, above: Safe.above(all)) == nil ? up : nil
    }
    static func stop(keeper: Program, ports: Set<UInt16>, force: Bool = false, wait: Double = 4) -> Ending {
        let about = Kind(title: keeper.name, symbol: "", group: .yours)
        return stop(Service(program: keeper, kind: about, title: keeper.name, words: "", doors: ports.map { Door(port: $0, address: "*") }), force: force, wait: wait)
    }
}
