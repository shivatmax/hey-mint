// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Core Audio's objects (devices, programs, streams) in short words. Every call here goes to macOS's audio service and may wait for it:
// so all of it runs on the engine's own queue, never on the main thread.

import AudioToolbox
import CoreAudio
import Foundation

struct Trouble: Error {
    let what: String, status: OSStatus
    static func check(_ status: OSStatus, _ what: String) throws { if status != noErr { throw Trouble(what: what, status: status) } }
}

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

    @discardableResult
    func put<T>(_ what: AudioObjectPropertySelector, _ value: T, _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> OSStatus {
        var address = Self.address(what, scope), value = value
        return withUnsafeMutablePointer(to: &value) { AudioObjectSetPropertyData(self, &address, 0, nil, UInt32(MemoryLayout<T>.size), $0) }
    }

    func can(_ what: AudioObjectPropertySelector, _ scope: AudioObjectPropertyScope) -> Bool {
        var address = Self.address(what, scope), yes: DarwinBoolean = false
        return AudioObjectHasProperty(self, &address) && AudioObjectIsPropertySettable(self, &address, &yes) == noErr && yes.boolValue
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

/// Something that plays: the Mac's speakers, headphones, a screen.
struct Device: Equatable {
    let id: AudioObjectID, uid: String, name: String, transport: UInt32

    static var current: AudioObjectID? {
        AudioObjectID.system.get(kAudioHardwarePropertyDefaultOutputDevice, AudioObjectID.nothing).flatMap { $0 == .nothing ? nil : $0 }
    }
    init?(_ id: AudioObjectID) {
        guard let uid = id.text(kAudioDevicePropertyDeviceUID), id.streams(kAudioObjectPropertyScopeOutput) > 0 else { return nil }
        (self.id, self.uid) = (id, uid)
        name = id.text(kAudioObjectPropertyName) ?? "Speakers"
        transport = id.get(kAudioDevicePropertyTransportType, UInt32(0)) ?? 0
    }
    init(id: AudioObjectID, uid: String, name: String, transport: UInt32) { (self.id, self.uid, self.name, self.transport) = (id, uid, name, transport) }

    /// What the user can choose: not the hidden ones, and none that a program made for itself.
    static func all() -> [Device] {
        (AudioObjectID.system.list(kAudioHardwarePropertyDevices) ?? []).filter { !$0.isOn(kAudioDevicePropertyIsHidden) }
            .compactMap(Device.init).filter { !$0.uid.hasPrefix(Route.mark) && $0.id.isOn(kAudioDevicePropertyDeviceCanBeDefaultDevice, kAudioObjectPropertyScopeOutput) }
    }
    /// Several outputs made into one in Audio MIDI Setup. macOS can't put such a one inside another, which is what a route is.
    var isSeveral: Bool { transport == kAudioDeviceTransportTypeAggregate }

    var symbol: String {
        let low = name.lowercased()
        if low.contains("airpods max") { return "airpods.max" }
        if low.contains("airpods pro") { return "airpods.pro" }
        if low.contains("airpods") { return "airpods" }
        switch transport {
        case kAudioDeviceTransportTypeBuiltIn: return low.contains("headphone") ? "headphones" : "laptopcomputer"
        case kAudioDeviceTransportTypeBluetooth, kAudioDeviceTransportTypeBluetoothLE: return "headphones"
        case kAudioDeviceTransportTypeHDMI, kAudioDeviceTransportTypeDisplayPort, kAudioDeviceTransportTypeThunderbolt: return "display"
        case kAudioDeviceTransportTypeAirPlay: return "airplayaudio"
        case kAudioDeviceTransportTypeAggregate: return "hifispeaker.2"
        default: return "hifispeaker"
        }
    }

    // --- its own volume, 0 to 1 (nil: it has none, such as most screens)
    private static let volume = kAudioHardwareServiceDeviceProperty_VirtualMainVolume, output = kAudioObjectPropertyScopeOutput
    var level: Double? { id.can(Self.volume, Self.output) ? id.get(Self.volume, Float32(0), Self.output).map(Double.init) : nil }
    var isMuted: Bool { id.isOn(kAudioDevicePropertyMute, Self.output) }
    func set(_ level: Double) {
        id.put(Self.volume, Float32(min(max(level, 0), 1)), Self.output)
        if level > 0, isMuted { mute(false) }                // as the volume keys do
    }
    func mute(_ on: Bool) { if id.can(kAudioDevicePropertyMute, Self.output) { id.put(kAudioDevicePropertyMute, UInt32(on ? 1 : 0), Self.output) } }
}
