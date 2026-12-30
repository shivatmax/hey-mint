// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// When the keyboard keeps quiet: while somebody uses the microphone, and, if wanted, without headphones. Core Audio's objects in short words, as in Mint Sound.

import AppKit
import CoreAudio
import Foundation

extension AudioObjectID {
    static let system = AudioObjectID(kAudioObjectSystemObject), nothing = AudioObjectID(kAudioObjectUnknown)

    private static func address(_ what: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: what, mScope: scope, mElement: kAudioObjectPropertyElementMain)
    }

    func get<T>(_ what: AudioObjectPropertySelector, _ start: T, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> T? {
        var address = Self.address(what, scope), value = start, size = UInt32(MemoryLayout<T>.size)
        return withUnsafeMutablePointer(to: &value) { AudioObjectGetPropertyData(self, &address, 0, nil, &size, $0) } == noErr ? value : nil
    }
    func isOn(_ what: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> Bool { get(what, UInt32(0), scope) ?? 0 != 0 }

    /// A list of plain values: other objects, channel numbers.
    func list(_ what: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> [UInt32]? {
        var address = Self.address(what, scope), size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(self, &address, 0, nil, &size) == noErr else { return nil }
        var values = [UInt32](repeating: 0, count: Int(size) / MemoryLayout<UInt32>.size)
        guard !values.isEmpty else { return [] }
        guard AudioObjectGetPropertyData(self, &address, 0, nil, &size, &values) == noErr else { return nil }
        return Array(values.prefix(Int(size) / MemoryLayout<UInt32>.size))
    }

    func text(_ what: AudioObjectPropertySelector) -> String? {
        guard let value = get(what, nil as Unmanaged<CFString>?) ?? nil else { return nil }
        return value.takeRetainedValue() as String
    }

    func streams(_ scope: AudioObjectPropertyScope) -> Int { list(kAudioDevicePropertyStreams, scope)?.count ?? 0 }
}

/// Tells when something about an object changes, on `queue`, for as long as it is kept.
final class Ear {
    private let object: AudioObjectID, queue: DispatchQueue, block: AudioObjectPropertyListenerBlock
    private var address: AudioObjectPropertyAddress, listens = false

    init(_ object: AudioObjectID, _ what: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal,
         on queue: DispatchQueue, _ heard: @escaping () -> Void) {
        (self.object, self.queue, block) = (object, queue, { _, _ in heard() })
        address = AudioObjectPropertyAddress(mSelector: what, mScope: scope, mElement: kAudioObjectPropertyElementMain)
        listens = AudioObjectAddPropertyListenerBlock(object, &address, queue, block) == noErr
    }
    deinit { if listens { AudioObjectRemovePropertyListenerBlock(object, &address, queue, block) } }
}

/// Asks macOS only when something changed, on a queue of its own. `quiet` can be read from any thread.
final class Hush {
    /// Who uses the microphone, "" for nobody; and whether what plays is on somebody's ears.
    struct Seen: Equatable { var talker = "", phones = false }

    @_silgen_name("responsibility_get_pid_responsible_for_pid") private static func responsible(_ pid: pid_t) -> pid_t
    private let queue = DispatchQueue(label: "keyboard.hush", qos: .utility), changed: @MainActor (Seen) -> Void
    private var ears: [Ear] = [], inputs: [AudioObjectID: Ear] = [:], programs: [AudioObjectID: [Ear]] = [:], busy = false, looked = 0.0, seen = Seen(), kinds: [String: String] = [:], minds = false, asksAgain = true
    private let family: pid_t
    private static let ours = "io.github.shivatmax.heymint.app."

    init(_ changed: @escaping @MainActor (Seen) -> Void) {
        self.changed = changed
        family = Self.responsible(getpid())
        queue.async { [self] in
            ears = [Ear(.system, kAudioHardwarePropertyDevices, on: queue) { [weak self] in self?.devices() },
                    Ear(.system, kAudioHardwarePropertyDefaultOutputDevice, on: queue) { [weak self] in self?.look() },
                    Ear(.system, kAudioHardwarePropertyProcessObjectList, on: queue) { [weak self] in self?.listen(); self?.look() }]
            listen()
            devices()
        }
    }
    /// Whether headphones matter at all: only then it asks what plays.
    func minds(phones: Bool) { queue.async { [weak self] in if let self, minds != phones { minds = phones; look() } } }

    /// Every program tells when it begins or ends to play or to listen.
    private func listen() {
        let all = AudioObjectID.system.list(kAudioHardwarePropertyProcessObjectList) ?? []
        programs = programs.filter { all.contains($0.key) }
        for id in all where programs[id] == nil { programs[id] = [kAudioProcessPropertyIsRunning, kAudioProcessPropertyIsRunningInput].map { Ear(id, $0, on: queue) { [weak self] in if self?.busy == true { self?.look() } } } }
    }
    private func devices() {
        (kinds, asksAgain) = ([:], true)
        let all = (AudioObjectID.system.list(kAudioHardwarePropertyDevices) ?? []).filter { $0.streams(kAudioObjectPropertyScopeInput) > 0 }
        inputs = inputs.filter { all.contains($0.key) }
        for id in all where inputs[id] == nil { inputs[id] = Ear(id, kAudioDevicePropertyDeviceIsRunningSomewhere, on: queue) { [weak self] in self?.look() } }
        look()
    }

    private func look() {
        looked = ProcessInfo.processInfo.systemUptime
        busy = inputs.keys.contains { $0.isOn(kAudioDevicePropertyDeviceIsRunningSomewhere) }
        let now = Seen(talker: busy ? talker() : "", phones: minds && phones())
        if now != seen {
            seen = now
            let changed = changed
            DispatchQueue.main.async { MainActor.assumeIsolated { changed(now) } }
        }
    }
    /// A key was pressed. An app that plays already may begin to listen without news, while a microphone runs anyway (Mint waits for its
    /// name, say): then it looks again, once a second at most. So there is no clock, and nothing to do while nobody types.
    func glance() {
        queue.async { [weak self] in
            guard let self, busy, ProcessInfo.processInfo.systemUptime - looked > 1 else { return }
            look()
        }
    }

    private func talker() -> String {
        for id in AudioObjectID.system.list(kAudioHardwarePropertyProcessObjectList) ?? [] where id.isOn(kAudioProcessPropertyIsRunningInput) {
            guard let pid = id.get(kAudioProcessPropertyPID, pid_t(0)), pid > 0, pid != getpid() else { continue }
            let bundle = id.text(kAudioProcessPropertyBundleID) ?? "", owner = Self.responsible(pid)
            if Self.counts(bundle, isMints: owner == family) { return Self.name(pid, owner, isMints: owner == family) }
        }
        return ""
    }
    /// Mint waiting for its name isn't a talk, and neither is macOS waiting for Siri's. Mint Sound listens to other apps, which looks like a microphone.
    static func counts(_ bundle: String, isMints: Bool) -> Bool {
        let low = bundle.lowercased()
        if low.hasPrefix("com.apple.corespeech") || low == ours + "sound" || low == ours + "keyboard" { return false }
        return !isMints || (!low.isEmpty && !low.hasPrefix("org.python") && low != "io.github.shivatmax.heymint")
    }
    private static func name(_ pid: pid_t, _ owner: pid_t, isMints: Bool) -> String {
        if isMints { return "Mint" }
        return NSRunningApplication(processIdentifier: owner)?.localizedName ?? NSRunningApplication(processIdentifier: pid)?.localizedName ?? "An app"
    }

    private func phones() -> Bool {
        guard let id = AudioObjectID.system.get(kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID.nothing), id != .nothing else { return false }
        let name = id.text(kAudioObjectPropertyName) ?? "", transport = id.get(kAudioDevicePropertyTransportType, UInt32(0)) ?? 0
        return Self.areOnEars(name: name, transport: transport, hears: id.streams(kAudioObjectPropertyScopeInput) > 0, kind: Self.isBluetooth(transport) ? kind(name) : "")
    }
    private static func isBluetooth(_ transport: UInt32) -> Bool { transport == kAudioDeviceTransportTypeBluetooth || transport == kAudioDeviceTransportTypeBluetoothLE }
    /// "Headphones", "Headset", "Speaker": what macOS knows of a Bluetooth device, asked once for each (a quarter of a second). Core Audio doesn't say it.
    private func kind(_ name: String) -> String {
        if let kind = kinds[name] { return kind }
        let job = Process(), out = Pipe()
        (job.executableURL, job.arguments, job.standardOutput, job.standardError, job.standardInput) = (URL(fileURLWithPath: "/usr/sbin/system_profiler"), ["SPBluetoothDataType", "-json"], out, FileHandle.nullDevice, FileHandle.nullDevice)
        guard (try? job.run()) != nil else { return "" }
        let kind = Self.kind(name, in: out.fileHandleForReading.readDataToEndOfFile())
        job.waitUntilExit()
        kinds[name] = kind                                   // (also when it doesn't know: then once more a little later, as macOS may only just have met it, and again when the devices change)
        if kind.isEmpty, asksAgain {
            asksAgain = false
            queue.asyncAfter(deadline: .now() + 4) { [weak self] in self?.kinds[name] = nil; self?.look() }
        }
        return kind
    }
    static func kind(_ name: String, in said: Data) -> String {
        let all = (try? JSONSerialization.jsonObject(with: said) as? [String: Any])?["SPBluetoothDataType"] as? [[String: Any]] ?? []
        for part in all { for device in (part["device_connected"] as? [[String: Any]] ?? []) { if let one = device[name] as? [String: Any] { return one["device_minorType"] as? String ?? "" } } }
        return ""
    }
    /// Somebody who wants it only on the ears would rather miss a click than have it in the room: what isn't sure is no.
    static func areOnEars(name: String, transport: UInt32, hears: Bool, kind: String = "") -> Bool {
        let low = name.lowercased()
        if ["headphone", "headset", "earphone", "airpods", "earbuds", "earpods", "buds"].contains(where: low.contains) { return true }
        if ["speaker", "soundbar", "homepod", "boombox"].contains(where: low.contains) { return false }
        switch transport {
        case kAudioDeviceTransportTypeBluetooth, kAudioDeviceTransportTypeBluetoothLE: return ["headphone", "headset", "earbud", "hands"].contains(where: kind.lowercased().contains)
        case kAudioDeviceTransportTypeUSB: return hears      // a headset: it plays and listens
        default: return false
        }
    }
}
