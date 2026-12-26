// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Who plays: the programs macOS's audio service knows, put together into the apps people know. A browser's sound comes from a helper, Safari's even
// from a program of macOS. Only that something plays is seen here, never what.
//
// The rules for whose sound it is are after Fader by pantafive and Smorza by rokoov (both MIT).

import AppKit
import CoreAudio

/// A program with a line to macOS's audio service.
struct Program: Equatable {
    let id: AudioObjectID, pid: pid_t, bundle: String
    var plays: Bool, listens: Bool
}

/// An app as people know it, with all its programs.
struct Player: Equatable {
    let key: String, name: String
    var pid: pid_t                                           // of two copies of an app: the one that plays
    var programs: [AudioObjectID] = [], plays = false, listens = false
    /// FaceTime's and WhatsApp's calls: macOS plays them itself, tied to its echo cancelling, so they keep their volume.
    var isMacsCall = false
}

/// What is known about a running program, for the rules below.
struct Who: Equatable { let pid: pid_t, bundle: String?, place: String?, name: String?, isApp: Bool }

enum Whose {
    static let macsCalls = "com.apple.avconferenced", faceTime = "com.apple.FaceTime"

    /// nil: not to be shown. `family`: the app Mint Sound belongs to (Mint), whose own voice is left alone.
    static func player(pid: pid_t, bundle: String, path: String, itself: Who?, owner: Who?, family: pid_t) -> Player? {
        if bundle == macsCalls { return Player(key: macsCalls, name: "FaceTime", pid: pid, isMacsCall: true) }
        if owner?.pid == family || pid == family { return nil }
        if let itself, itself.isApp, let key = itself.bundle { return Player(key: key, name: itself.name ?? key, pid: itself.pid) }
        let ofMac = path.hasPrefix("/System/") || path.hasPrefix("/usr/") && !path.hasPrefix("/usr/local/") || path.hasPrefix("/Library/Apple/") || path.contains("/var/db/")
        if let owner, owner.isApp, let key = owner.bundle, ofMac || owner.place.map({ path.hasPrefix($0 + "/") }) == true {
            return Player(key: key, name: owner.name ?? key, pid: owner.pid)
        }
        if ofMac || bundle.hasPrefix("com.apple.") { return nil }                       // (alerts, Siri: macOS has its own volume for those)
        if let itself, let key = itself.bundle { return Player(key: key, name: itself.name ?? key, pid: pid) }           // (one that lives in the menu bar)
        guard !path.isEmpty else { return nil }
        return Player(key: "file:" + path, name: (path as NSString).lastPathComponent, pid: pid)                      // (a player in the Terminal)
    }

    /// The same app twice, or an app and its helpers: one row.
    static func together(_ all: [(Player, Program)]) -> [Player] {
        var found: [String: Player] = [:]
        for (player, program) in all {
            var now = found[player.key] ?? player
            now.programs.append(program.id)
            if program.plays, !now.plays { now.pid = player.pid }
            now.plays = now.plays || program.plays
            now.listens = now.listens || program.listens
            found[player.key] = now
        }
        return found.values.map { var one = $0; one.programs.sort(); return one }.sorted { $0.key < $1.key }
    }
}

/// On the engine's queue.
final class Programs {
    @_silgen_name("responsibility_get_pid_responsible_for_pid") private static func responsible(_ pid: pid_t) -> pid_t
    private var known: [pid_t: (bundle: String, player: Player?, sure: Bool)] = [:]
    private let family: pid_t

    init() { family = Self.responsible(getpid()) }

    private static func who(_ pid: pid_t) -> Who? {
        guard let app = NSRunningApplication(processIdentifier: pid) else { return nil }
        return Who(pid: pid, bundle: app.bundleIdentifier, place: app.bundleURL?.resolvingSymlinksInPath().path, name: app.localizedName, isApp: app.activationPolicy == .regular)
    }
    private static func path(_ pid: pid_t) -> String {
        var room = [CChar](repeating: 0, count: Int(MAXPATHLEN) * 4)
        guard proc_pidpath(pid, &room, UInt32(room.count)) > 0 else { return "" }
        return URL(fileURLWithPath: String(cString: room)).resolvingSymlinksInPath().path
    }

    /// Everyone with a line to the audio service, but this program.
    func all() -> [Program]? {
        guard let ids = AudioObjectID.system.list(kAudioHardwarePropertyProcessObjectList) else { return nil }
        return ids.compactMap { id in
            guard let pid = id.get(kAudioProcessPropertyPID, pid_t(0)), pid > 0, pid != getpid() else { return nil }
            return Program(id: id, pid: pid, bundle: known[pid]?.bundle ?? id.text(kAudioProcessPropertyBundleID) ?? "",
                           plays: id.isOn(kAudioProcessPropertyIsRunningOutput), listens: id.isOn(kAudioProcessPropertyIsRunningInput))
        }
    }
    func players(_ programs: [Program]) -> [Player] {
        let alive = Set(programs.map(\.pid))
        known = known.filter { alive.contains($0.key) }
        return Whose.together(programs.compactMap { program in
            if known[program.pid]?.bundle != program.bundle || known[program.pid]?.sure == false {           // (an app that is just starting isn't one yet)
                let owner = Self.responsible(program.pid)
                let itself = Self.who(program.pid), above = owner > 0 && owner != program.pid ? Self.who(owner) : nil
                known[program.pid] = (program.bundle, Whose.player(pid: program.pid, bundle: program.bundle, path: Self.path(program.pid), itself: itself, owner: above, family: family),
                                      itself?.isApp == true || above?.isApp == true || above?.pid == family)
            }
            return known[program.pid]?.player.map { ($0, program) }
        })
    }
}

/// Which apps are in a call: they play and use the microphone. Many let go of the microphone while you are muted, so a call goes on as long as the app plays.
struct Calls {
    static let begins = 1.5, ends = 4.0, silent = 120.0      // s with both before it counts; without sound until it is over; without the microphone
    private struct One { var since: Double, played: Double, spoke: Double, on = false }
    private var all: [String: One] = [:]

    mutating func see(_ players: [Player], at now: Double) -> Set<String> {
        for player in players where player.plays && player.listens {
            var one = all[player.key] ?? One(since: now, played: now, spoke: now)
            if !one.on, now - one.spoke > Self.ends { one.since = now }          // (a short use of the microphone long ago)
            (one.played, one.spoke) = (now, now)
            if now - one.since >= Self.begins { one.on = true }
            all[player.key] = one
        }
        for player in players where player.plays && !player.listens { all[player.key]?.played = now }
        all = all.filter { now - $0.value.played < Self.ends && now - $0.value.spoke < Self.silent }
        return Set(all.filter(\.value.on).keys)
    }
    /// Something is about to change with time alone.
    var isWaiting: Bool { !all.isEmpty }
}
