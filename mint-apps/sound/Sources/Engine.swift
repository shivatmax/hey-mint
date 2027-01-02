// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The engine: looks who plays, and gives each app whose volume isn't its own a route (Route.swift). All of it on one queue of its own; the window gets
// pictures of how things are, and says what the user wants.
//
// An app at 100 % on the usual output is never touched: no delay, no purple dot, nothing in between. One that is quiet for a few seconds is let go of too,
// so that AirPods can move on to the phone.
//
// The boost makes everything that plays louder than the Mac's own volume allows. It is for a while: it ends on another output, so that headphones never get
// what was meant for the speakers, and after a long silence, so that the next sound isn't a shock.

import AudioToolbox
import CoreAudio
import Foundation

/// Does macOS still ask a route for sound? After a bad wake-up, for example, it may not, and a new route helps.
struct Turns {
    static let patience = 3.0
    private var count: UInt32 = 0, at: Double
    init(at now: Double) { at = now }
    /// Counted as long as the route runs, also while its app is paused: only a number that stands still means something.
    mutating func see(_ new: UInt32, at now: Double) { if new != count { (count, at) = (new, now) } }
    mutating func begin(at now: Double) { at = now }
    func stands(at now: Double) -> Bool { now - at >= Turns.patience }
}

/// Three tries for what may fail, a moment apart. Then none, until something is different: another output, a wake-up, the app plays anew.
struct Tries {
    static let most = 3, apart = 0.4
    private(set) var failed = 0
    private var last = -1.0e9
    var isOver: Bool { failed >= Tries.most }
    func may(at now: Double) -> Bool { !isOver && now - last >= Tries.apart * 0.9 }
    mutating func fail(at now: Double) { (failed, last) = (failed + 1, now) }
}

/// How things are, for the window.
struct Picture: Equatable {
    enum State: Equatable { case fine, asking, refused, several }
    /// Why the boost is over, when nobody switched it off.
    enum Ended: Equatable { case output, quiet, refused, several }
    var players: [Player] = [], devices: [Device] = [], output: Device?
    var level: Double?, muted = false                        // the output's own
    var boost = 1.0, ended: Ended?, allowed = false          // allowed: macOS lets Mint change volumes, for sure
    var state = State.fine, inCall: Set<String> = [], failed: Set<String> = [], routed: Set<String> = []
    var sites: [String: String] = [:], blind: Set<String> = []                 // browser -> the added website it plays; browsers that may not be asked
}

final class Engine: @unchecked Sendable {
    static let rest = 5.0, leave = 1.5, question = 90.0, silence = 600.0, sound: Float = 0.0005       // (sound: -66 dB, what counts as one)
    private let queue = DispatchQueue(label: "mint.sound", qos: .userInitiated)
    private let tell: @Sendable (Picture) -> Void, log: @Sendable (String) -> Void

    private var wants: [String: Want] = [:], calm: Float = 1, watched = false, moved = true
    private var picture = Picture(), told: Picture?
    private let programs = Programs()
    private var routes: [String: Lane] = [:], fails: [String: Tries] = [:], asking = Tries(), stale: Set<String> = [], calls = Calls()
    private var ears: [Ear] = [], programEars: [AudioObjectID: [Ear]] = [:], deviceEars: [Ear] = [], heardDevice = AudioObjectID.nothing
    private var pulse: DispatchSourceTimer?, beat = 0.0, soon = false
    private var permission: Permission?, allowed = false, askedAt = 0.0, held: Set<AudioObjectID> = []
    private var stopped = false, watchesSites = false
    private var boostOn = "", heardAt = 0.0, quietEnds = true, rooms: [AudioObjectID: Room] = [:]
    private lazy var browsers = Browsers(on: queue) { [weak self] in self?.look() }

    /// A route and what the engine remembers about it.
    private struct Lane {
        var route: Route
        var played: Double                                   // when the app last did
        var usualSince: Double?                              // back at 100 %: it goes in a moment
        var turns: Turns                                     // how often it was asked for sound
    }

    init(log: @escaping @Sendable (String) -> Void = { _ in }, tell: @escaping @Sendable (Picture) -> Void) { (self.log, self.tell) = (log, tell) }

    // --- from the main thread

    /// `calm`: how much is left of the other apps' sound during a call (1: nothing changes).
    func start(_ wants: [String: Want], calm: Float, quietEnds: Bool = true) {
        queue.async { [self] in
            (self.wants, self.calm, self.quietEnds) = (wants, calm, quietEnds)
            listen()
            look()
        }
    }
    func set(_ key: String, _ want: Want?) {
        queue.async { [self] in
            wants[key] = want
            luck(key)
            if asking.isOver { asking = Tries() }
            look()
        }
    }
    func askBrowsers() { queue.async { [self] in browsers.ask() } }
    func set(calm: Float, quietEnds: Bool) { queue.async { [self] in (self.calm, self.quietEnds) = (calm, quietEnds); look() } }
    /// Everything louder than the Mac's own volume allows: 1 (off) to `Boost.most`.
    func boost(_ by: Double) {
        queue.async { [self] in
            let by = Boost.fit(by)
            if by > 1 {
                if picture.state == .refused { (allowed, picture.state) = (false, .fine) }         // (perhaps it is allowed by now)
                luck()
                (boostOn, heardAt) = (Device.current.flatMap(Device.init)?.uid ?? "", Self.clock)
            }
            (picture.boost, picture.ended) = (by, nil)
            send()                                           // (that it was asked for, also when it is refused right away)
            look()
        }
    }
    /// Goes on while the Mac sleeps.
    private static var clock: Double { Double(clock_gettime_nsec_np(CLOCK_MONOTONIC)) / 1e9 }
    /// The window is open: keep the output's own volume in the picture, and look a little more often.
    func watch(_ on: Bool) {
        queue.async { [self] in
            guard watched != on else { return }
            watched = on
            (heardDevice, moved) = (.nothing, true)
            if on, picture.state == .refused { allowed = false; picture.state = .fine; fails = [:] }       // (perhaps it is allowed by now)
            look()
        }
    }
    func volume(_ level: Double) { queue.async { [self] in Device.current.flatMap(Device.init)?.set(level); seeOutput(); send() } }
    func mute(_ on: Bool) { queue.async { [self] in Device.current.flatMap(Device.init)?.mute(on); seeOutput(); send() } }
    func use(_ device: Device) {
        queue.async { [self] in
            guard Device(device.id)?.uid == device.uid else { return look() }
            let old = Device.current
            let alerts = AudioObjectID.system.get(kAudioHardwarePropertyDefaultSystemOutputDevice, AudioObjectID.nothing)
            AudioObjectID.system.put(kAudioHardwarePropertyDefaultOutputDevice, device.id)
            if alerts == old { AudioObjectID.system.put(kAudioHardwarePropertyDefaultSystemOutputDevice, device.id) }   // (alerts went along so far)
            look()
        }
    }
    /// The Mac woke up: devices may be other ones now, though they look the same.
    func anew() { queue.asyncAfter(deadline: .now() + 1) { [self] in stale = Set(routes.keys); luck(); look() } }
    /// Ends when every app plays by itself again. Fades first, so that nothing jumps.
    func stop() {
        queue.sync {
            stopped = true
            pulse?.cancel()
            let loud = routes.values.filter { $0.route.runs && $0.route.mix.target > 0 && $0.route.mix.target != 1 }
            loud.forEach { $0.route.mix.go(to: 1, in: 0.12) }
            if !loud.isEmpty { Thread.sleep(forTimeInterval: 0.15) }
            routes.values.forEach { $0.route.end() }
            routes = [:]
            permission?.end()
            permission = nil
            held.forEach(Duck.letGo)
            (ears, deviceEars, programEars) = ([], [], [:])
        }
    }
    /// For the checks: everything asked so far is done.
    func wait() { queue.sync {} }

    // --- hearing about changes

    private func listen() {
        func ear(_ what: AudioObjectPropertySelector, _ heard: @escaping () -> Void) -> Ear { Ear(.system, what, on: queue, heard) }
        ears = [ear(kAudioHardwarePropertyProcessObjectList) { [weak self] in self?.lookSoon() }, ear(kAudioHardwarePropertyDefaultOutputDevice) { [weak self] in self?.look() },
                ear(kAudioHardwarePropertyDevices) { [weak self] in self?.moved = true; self?.lookSoon() }, ear(kAudioHardwarePropertyServiceRestarted) { [weak self] in self?.reborn() }]
    }
    private func reborn() {
        log("macOS's audio service started anew")
        routes.values.forEach { $0.route.forget() }
        permission?.forget()
        (routes, permission, programEars, held, heardDevice, moved, rooms) = ([:], nil, [:], [], .nothing, true, [:])
        luck()
        listen()
        look()
        queue.asyncAfter(deadline: .now() + 1) { [weak self] in self?.moved = true; self?.look() }         // (its devices come a moment later)
    }
    /// Something is different: what failed may work now.
    private func luck(_ key: String? = nil) {
        guard let key else { (fails, picture.failed, asking) = ([:], [], Tries()); return }
        fails[key] = nil
        picture.failed.remove(key)
    }
    /// Such news comes a dozen at a time. The first is looked at at once when a volume is waiting for its app: that must not be loud first.
    private func lookSoon() {
        guard !soon else { return }
        soon = true
        if !wants.isEmpty || picture.boost > 1 { look() }
        queue.asyncAfter(deadline: .now() + 0.05) { [weak self] in self?.soon = false; self?.look() }
    }

    /// A timer only while there is something that changes without news: a route that plays or waits for its app, a call, the open window, the question for permission.
    private func keepTime() {
        let every = permission != nil ? 0.1 : watched || watchesSites || calls.isWaiting || routes.values.contains { $0.route.runs || $0.usualSince != nil } ? 1.0 : routes.isEmpty && picture.boost == 1 ? 0 : 10.0
        guard every != beat else { return }
        beat = every
        pulse?.cancel()
        pulse = nil
        guard every > 0 else { return }
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + every, repeating: every, leeway: .milliseconds(Int(every * 300)))
        timer.setEventHandler { [weak self] in self?.look() }
        timer.resume()
        pulse = timer
    }

    // --- looking

    private func look() {
        guard !stopped else { return }
        let now = ProcessInfo.processInfo.systemUptime
        seeOutput()
        if let all = programs.all() {
            for program in all where programEars[program.id] == nil {
                programEars[program.id] = [kAudioProcessPropertyIsRunning, kAudioProcessPropertyIsRunningOutput, kAudioProcessPropertyIsRunningInput].map {
                    Ear(program.id, $0, on: queue) { [weak self] in self?.look() }
                }
            }
            let here = Set(all.map(\.id))
            programEars = programEars.filter { here.contains($0.key) }
            let played = Set(picture.players.filter(\.plays).map(\.key))
            picture.players = programs.players(all)
            for player in picture.players where player.plays && !played.contains(player.key) && picture.failed.contains(player.key) { luck(player.key) }
        }
        picture.inCall = calls.see(picture.players, at: now)
        watchesSites = browsers.see(picture.players, wants.keys.filter(Sites.isSite), at: now)
        (picture.sites, picture.blind) = (browsers.plays, browsers.blind)
        endBoost()
        ask(now)
        if picture.state == .refused { unboost(.refused) }
        route(now)
        (picture.routed, picture.allowed) = (Set(routes.keys), allowed)
        send()
        keepTime()
    }
    /// It isn't for ever, and not for other ears.
    private func endBoost() {
        guard picture.boost > 1, let output = picture.output else { return }
        if let why = Self.ended(on: output, since: boostOn, quiet: Self.clock - heardAt, quietEnds) { return unboost(why) }
        if routes.values.contains(where: { $0.route.device == output.id && $0.route.runs && $0.route.mix.peak() > Self.sound && $0.route.mix.target > 0 }) { heardAt = Self.clock }
    }
    /// Only what plays on the output it was asked for on: an app that was sent to the headphones stays as it is.
    static func boost(_ by: Double, on device: Device, usual: Device) -> Float { device.id == usual.id ? Float(by) : 1 }
    /// `since`: the output it was asked for on. `quiet`: for how long nothing could be heard.
    static func ended(on output: Device, since: String, quiet: Double, _ quietEnds: Bool) -> Picture.Ended? {
        output.isSeveral ? .several : output.uid != since ? .output : quietEnds && quiet > silence ? .quiet : nil
    }
    private func unboost(_ why: Picture.Ended) { if picture.boost > 1 { (picture.boost, picture.ended) = (1, why) } }

    private func seeOutput() {
        let id = Device.current
        if id != picture.output?.id || watched { picture.output = id.flatMap(Device.init) }
        if moved { (moved, picture.devices) = (false, Device.all()) }
        (picture.level, picture.muted) = watched ? (picture.output?.level, picture.output?.isMuted ?? false) : (nil, false)
        guard id ?? .nothing != heardDevice else { return }
        heardDevice = id ?? .nothing
        luck()
        guard let id else { return deviceEars = [] }
        deviceEars = [Ear(id, kAudioDevicePropertyNominalSampleRate, on: queue) { [weak self] in self?.lookSoon() }]
        if watched {
            deviceEars += [kAudioHardwareServiceDeviceProperty_VirtualMainVolume, kAudioDevicePropertyMute].map {
                Ear(id, $0, kAudioObjectPropertyScopeOutput, on: queue) { [weak self] in self?.seeOutput(); self?.send() }
            }
        }
    }
    private func send() {
        guard picture != told else { return }
        told = picture
        tell(picture)
    }

    /// Before the first route: is Mint allowed to hear other apps?
    private func ask(_ now: Double) {
        guard !allowed, picture.state != .refused else { return }
        guard picture.boost > 1 || !needed().isEmpty, let output = picture.output, !output.isSeveral else {          // (a boost: known at once, also when nothing plays yet)
            if permission != nil { permission?.end(); (permission, picture.state) = (nil, .fine) }
            return
        }
        if permission == nil {
            if Permission.isRefused { return picture.state = .refused }
            guard asking.may(at: now) else { return }
            do { (permission, askedAt) = (try Permission(on: output.id), now) } catch {
                asking.fail(at: now)
                queue.asyncAfter(deadline: .now() + Tries.apart) { [weak self] in self?.look() }
                return log("can't ask for permission: \(error)")
            }
        }
        if permission?.isGiven == true {
            (allowed, picture.state) = (true, .fine)
        } else if Permission.isRefused || now - askedAt > Self.question {
            picture.state = .refused
        } else {
            if now - askedAt > 1 { picture.state = .asking }
            return
        }
        permission?.end()
        permission = nil
    }

    // --- routes

    /// What each app that runs should have now: how loud, on which device. Only those that need something.
    private func needed() -> [String: (player: Player, gain: Float, device: Device, calmed: Bool)] {
        guard let output = picture.output else { return [:] }
        var all: [String: (Player, Float, Device, Bool)] = [:]
        let quiet = calm < 1 && !picture.inCall.isEmpty
        for player in picture.players where !player.isMacsCall {
            let want = wants[picture.sites[player.key] ?? player.key] ?? Want(), calmed = quiet && !picture.inCall.contains(player.key)
            let device = want.output.isEmpty ? output : picture.devices.first { $0.uid == want.output } ?? output          // (unplugged: the usual one until it is back)
            let gain = want.gain * (calmed ? calm : 1) * Self.boost(picture.boost, on: device, usual: output)
            let boosted = picture.boost > 1 && device.id == output.id          // (also at 50 % of 400 %, which is 100 %: the engine must hear that it plays)
            guard gain != 1 || boosted || device.id != output.id else { continue }
            if Self.isReached(want, plays: player.plays, routed: routes[player.key] != nil) { all[player.key] = (player, gain, device, calmed) }
        }
        return all
    }

    /// An app that is silent is only touched when it has a volume of its own, so that its first sound is right. A boost or a call can wait until it plays.
    static func isReached(_ want: Want, plays: Bool, routed: Bool) -> Bool { !want.isUsual || plays || routed }

    private func route(_ now: Double) {
        let need = needed()
        if picture.state == .several || picture.state == .fine {
            picture.state = need.values.contains { $0.device.isSeveral } ? .several : .fine
        }
        let playing = Dictionary(picture.players.map { ($0.key, $0) }, uniquingKeysWith: { one, _ in one })
        for (key, lane) in routes {
            guard let player = playing[key], !stopped else { end(key); continue }
            let elsewhere = lane.route.device != picture.output?.id              // (the Mac plays on something else now: there at once, and not a moment later)
            if need[key] == nil, elsewhere || !lane.route.runs || now - (lane.usualSince ?? now) >= Self.leave { end(key); continue }
            if need[key] == nil {                            // back to its own volume: fade there, wait a moment (the slider may go on), then let go
                if lane.usualSince == nil { routes[key]?.usualSince = now }
                if lane.route.mix.target != 1 { lane.route.mix.go(to: 1, in: picture.inCall.isEmpty && lane.route.mix.target < 1 ? Mix.slowly : Mix.soon) }
                if player.plays { routes[key]?.played = now }
            }
        }
        guard allowed else { return }
        for (key, (player, gain, device, calmed)) in need where fails[key, default: Tries()].may(at: now) && !device.isSeveral {
            routes[key]?.usualSince = nil
            if let runs = routes[key]?.route.runs, runs, let count = routes[key]?.route.mix.count { routes[key]?.turns.see(count, at: now) }
            if let lane = routes[key], !stale.contains(key), lane.route.device == device.id, lane.route.isAlive, !lane.route.runs || !lane.turns.stands(at: now),
               lane.route.rate == device.id.get(kAudioDevicePropertyNominalSampleRate, lane.route.rate) {
                do { try lane.route.hear(player.programs) } catch { log("\(error)"); build(key, player, gain, device); continue }
                if lane.route.mix.target != gain { lane.route.mix.go(to: gain, in: calmed ? Mix.slowly : Mix.soon) }
            } else {
                build(key, player, gain, device, slowly: calmed)
            }
            run(key, player, now)
        }
        for key in routes.keys where need[key]?.device.isSeveral == true { end(key) }
        hush()
    }
    /// The new one first, then the old one goes: the app is never loud in between.
    private func build(_ key: String, _ player: Player, _ gain: Float, _ device: Device, slowly: Bool = false) {
        let old = routes[key]?.route, room = rooms[device.id] ?? Room()
        rooms[device.id] = room
        do {
            let fresh = try Route(player.programs, to: device.id, from: old == nil && player.plays ? 1 : 0, gain: gain, hush: old != nil || !player.plays, in: room)
            if slowly { fresh.mix.go(to: gain, in: Mix.slowly) }
            let now = ProcessInfo.processInfo.systemUptime
            routes[key] = Lane(route: fresh, played: now, turns: Turns(at: now))
            if player.plays { try fresh.start() }
            luck(key)
            stale.remove(key)
            if let old {
                old.mix.alone()                              // (the same sound twice for a moment: no reason to turn it down)
                old.mix.go(to: 0)
                queue.asyncAfter(deadline: .now() + 0.12) { old.end() }
            }
        } catch {
            failed(key, error)
            if let old, fails[key]?.isOver != true { routes[key]?.route = old } else { end(key) }
        }
    }
    private func failed(_ key: String, _ error: Error) {
        fails[key, default: Tries()].fail(at: ProcessInfo.processInfo.systemUptime)
        log("a route failed (\(fails[key]?.failed ?? 0)): \(error)")
        if fails[key]?.isOver == true { picture.failed.insert(key) }
        queue.asyncAfter(deadline: .now() + Tries.apart) { [weak self] in self?.look() }
    }
    /// Its sound flows only while the app plays, and is looked after.
    private func run(_ key: String, _ player: Player, _ now: Double) {
        guard var lane = routes[key] else { return }
        if player.plays {
            lane.played = now
            if !lane.route.runs {
                do { try lane.route.start() } catch { failed(key, error); if fails[key]?.isOver == true { end(key) }; return }
                lane.turns.begin(at: now)
            }
        } else if lane.route.runs, now - lane.played > Self.rest {
            lane.route.stop()
        }
        if !lane.route.runs { lane.route.mix.rest() }        // (its last sound may have come after it was stopped)
        routes[key] = lane
    }
    private func end(_ key: String) { stale.remove(key); routes.removeValue(forKey: key)?.route.end() }

    /// The call's own quieting would come on top.
    private func hush() {
        let now = Set(routes.values.map(\.route.device))
        for id in now where !held.contains(id) { Duck.hold(id) }
        for id in held where !now.contains(id) { Duck.letGo(id) }
        held = now
    }
}
