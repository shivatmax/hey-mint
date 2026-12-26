// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Volume, screen brightness and keyboard light, from 0 to 1. The last two have no public way: macOS's own frameworks are looked up while
// running, and what isn't there says so.
//
// After TocaPad by GuruHat (MIT, volume and brightness) and Edgy by Gabriel Garavit (MIT, keyboard light).

import AppKit
import AudioToolbox
import CoreAudio

@MainActor
protocol Level { func get() -> Double?; func set(_ value: Double) }        // nil: this Mac, screen or speaker can't

@MainActor
struct Volume: Level {
    private var device: AudioObjectID? {
        var id = AudioObjectID(0), size = UInt32(MemoryLayout<AudioObjectID>.size)
        var what = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        return AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &what, 0, nil, &size, &id) == noErr && id != 0 ? id : nil
    }
    private func address(_ what: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(mSelector: what, mScope: kAudioDevicePropertyScopeOutput, mElement: kAudioObjectPropertyElementMain)
    }
    private func can(_ device: AudioObjectID, _ what: inout AudioObjectPropertyAddress) -> Bool {
        var yes: DarwinBoolean = false
        return AudioObjectHasProperty(device, &what) && AudioObjectIsPropertySettable(device, &what, &yes) == noErr && yes.boolValue
    }

    func get() -> Double? {
        var what = address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume), value: Float32 = 0, size = UInt32(MemoryLayout<Float32>.size)
        guard let device, can(device, &what), AudioObjectGetPropertyData(device, &what, 0, nil, &size, &value) == noErr else { return nil }
        return Double(value)
    }
    func set(_ level: Double) {
        guard let device else { return }
        var what = address(kAudioHardwareServiceDeviceProperty_VirtualMainVolume), value = Float32(min(max(level, 0), 1))
        AudioObjectSetPropertyData(device, &what, 0, nil, UInt32(MemoryLayout<Float32>.size), &value)
        if value > 0, muted == true { mute(false) }                         // as the volume keys do
    }
    var muted: Bool? {
        var what = address(kAudioDevicePropertyMute), value: UInt32 = 0, size = UInt32(MemoryLayout<UInt32>.size)
        guard let device, can(device, &what), AudioObjectGetPropertyData(device, &what, 0, nil, &size, &value) == noErr else { return nil }
        return value != 0
    }
    func mute(_ on: Bool) {
        var what = address(kAudioDevicePropertyMute), value: UInt32 = on ? 1 : 0
        if let device { AudioObjectSetPropertyData(device, &what, 0, nil, UInt32(MemoryLayout<UInt32>.size), &value) }
    }
}

/// Of the screen the pointer is on when it can be dimmed, else of the Mac's own.
@MainActor
struct Brightness: Level {
    private static let library = dlopen("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices", RTLD_NOW)
    private static func find<T>(_ name: String, _ type: T.Type) -> T? { library.flatMap { dlsym($0, name) }.map { unsafeBitCast($0, to: type) } }
    private static let read = find("DisplayServicesGetBrightness", (@convention(c) (CGDirectDisplayID, UnsafeMutablePointer<Float>) -> Int32).self)
    private static let write = find("DisplayServicesSetBrightness", (@convention(c) (CGDirectDisplayID, Float) -> Int32).self)
    private static let can = find("DisplayServicesCanChangeBrightness", (@convention(c) (CGDirectDisplayID) -> Bool).self)

    private var screen: CGDirectDisplayID? {
        let under = NSScreen.screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) }
        let all = ([under] + NSScreen.screens).compactMap { $0?.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? CGDirectDisplayID }
        let good = all.filter { Self.can?($0) ?? (CGDisplayIsBuiltin($0) != 0) }
        return good.first == all.first ? good.first : good.first { CGDisplayIsBuiltin($0) != 0 } ?? good.first
    }
    func get() -> Double? {
        var value: Float = 0
        guard Self.write != nil, let screen, let read = Self.read, read(screen, &value) == 0 else { return nil }
        return Double(value)
    }
    func set(_ level: Double) { if let screen { _ = Self.write?(screen, Float(min(max(level, 0), 1))) } }
}

@MainActor
struct KeyLight: Level {
    private typealias Ids = @convention(c) (AnyObject, Selector) -> Unmanaged<NSArray>?
    private typealias Get = @convention(c) (AnyObject, Selector, UInt64) -> Float
    private typealias Put = @convention(c) (AnyObject, Selector, Float, UInt64) -> Bool
    private static let getting = NSSelectorFromString("brightnessForKeyboard:"), putting = NSSelectorFromString("setBrightness:forKeyboard:")
    private static let found: (object: NSObject, id: UInt64)? = {
        guard Bundle(path: "/System/Library/PrivateFrameworks/CoreBrightness.framework")?.load() == true,
              let kind = NSClassFromString("KeyboardBrightnessClient") as? NSObject.Type else { return nil }
        let ids = NSSelectorFromString("copyKeyboardBacklightIDs")
        guard [ids, getting, putting].allSatisfy({ kind.instancesRespond(to: $0) }) else { return nil }
        let object = kind.init()
        let all = unsafeBitCast(object.method(for: ids), to: Ids.self)(object, ids)?.takeRetainedValue() as? [NSNumber]
        return all?.first.map { (object, $0.uint64Value) }
    }()
    func get() -> Double? { Self.found.map { Double(unsafeBitCast($0.object.method(for: Self.getting), to: Get.self)($0.object, Self.getting, $0.id)) } }
    func set(_ level: Double) {
        guard let (object, id) = Self.found else { return }
        _ = unsafeBitCast(object.method(for: Self.putting), to: Put.self)(object, Self.putting, Float(min(max(level, 0), 1)), id)
    }
}
