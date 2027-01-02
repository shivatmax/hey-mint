// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One app's way to one device. macOS lets a program listen to another one and silences that one meanwhile (a "tap"); a private device puts what is
// heard on the real one again, at the volume the user chose. macOS takes both away when Mint Sound ends, however it ends, and the app plays as before.
//
// After Smorza by rokoov (MIT): how the tap, the private device and its streams are put together, and the microphone of a headset left alone.

import CoreAudio
import Foundation

final class Route {
    /// Every private device's name begins like this, so that the list of outputs leaves them out.
    static let mark = "mint.sound."

    let device: AudioObjectID, rate: Double, mix: Mix
    private(set) var objects: [AudioObjectID], runs = false
    private let id = UUID()
    private var tap = AudioObjectID.nothing, box = AudioObjectID.nothing, proc: AudioDeviceIOProcID?, hushed = false

    /// `hush`: silent from this moment on; for an app that isn't playing, so that its first sound isn't loud. Without it the app goes on as it
    /// is until `start`, so that there is no gap.
    init(_ objects: [AudioObjectID], to device: AudioObjectID, from start: Float, gain: Float, hush: Bool, in room: Room? = nil) throws {
        guard let uid = device.text(kAudioDevicePropertyDeviceUID) else { throw Trouble(what: "the output is gone", status: 0) }
        (self.device, self.objects) = (device, objects)
        rate = device.get(kAudioDevicePropertyNominalSampleRate, Float64(48_000)) ?? 48_000
        var tap = AudioObjectID.nothing, box = AudioObjectID.nothing, proc: AudioDeviceIOProcID?, made: Mix?
        do {
            try Trouble.check(AudioHardwareCreateProcessTap(Self.about(objects, id, hush), &tap), "tap")
            let parts: [String: Any] = [
                kAudioAggregateDeviceNameKey: "Mint Sound", kAudioAggregateDeviceUIDKey: Self.mark + UUID().uuidString,
                kAudioAggregateDeviceMainSubDeviceKey: uid, kAudioAggregateDeviceIsPrivateKey: true, kAudioAggregateDeviceIsStackedKey: false,
                kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: uid]],
                kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: id.uuidString, kAudioSubTapDriftCompensationKey: true]]]
            try Trouble.check(AudioHardwareCreateAggregateDevice(parts as CFDictionary, &box), "private device")
            let ins = box.streams(kAudioObjectPropertyScopeInput)
            guard ins > 0, box.list(kAudioAggregateDevicePropertySubTapList)?.isEmpty == false, box.streams(kAudioObjectPropertyScopeOutput) > 0 else {
                throw Trouble(what: "streams", status: 0)
            }
            let pair = device.list(kAudioDevicePropertyPreferredChannelsForStereo, kAudioObjectPropertyScopeOutput) ?? []
            let mix = Mix(tapAt: ins - 1, pair: pair.count == 2 && pair[0] > 0 && pair[1] > 0 ? (Int(pair[0]) - 1, Int(pair[1]) - 1) : (0, 1), rate: rate, from: start, to: gain, in: room)
            (self.mix, made) = (mix, mix)
            // (no queue: it runs right on the audio thread)
            try Trouble.check(AudioDeviceCreateIOProcIDWithBlock(&proc, box, nil) { _, input, _, output, _ in mix.render(input, output) }, "callback")
            if let proc { Self.leaveAlone(ins - 1, of: box, proc) }
        } catch {
            if let proc { AudioDeviceDestroyIOProcID(box, proc) }
            made?.leave()
            if box != .nothing { AudioHardwareDestroyAggregateDevice(box) }
            if tap != .nothing { AudioHardwareDestroyProcessTap(tap) }
            throw error
        }
        (self.tap, self.box, self.proc, hushed) = (tap, box, proc, hush)
    }
    deinit { end() }

    private static func about(_ objects: [AudioObjectID], _ id: UUID, _ hush: Bool) -> CATapDescription {
        let about = CATapDescription(stereoMixdownOfProcesses: objects)
        (about.uuid, about.name, about.isPrivate, about.muteBehavior) = (id, "Mint Sound", true, hush ? .muted : .mutedWhenTapped)
        return about
    }
    private func tell(_ objects: [AudioObjectID], hush: Bool) throws {
        try Trouble.check(tap.put(kAudioTapPropertyDescription, Self.about(objects, id, hush)), "change the tap")
        (self.objects, hushed) = (objects, hush)
    }

    /// The app has other programs now: a browser with a new tab that plays.
    func hear(_ objects: [AudioObjectID]) throws { if objects != self.objects { try tell(objects, hush: hushed) } }

    func start() throws {
        guard !runs, let proc else { return }
        try Trouble.check(AudioDeviceStart(box, proc), "start")
        runs = true
        if !hushed { try? tell(objects, hush: true) }        // (now it may stop and start without the app being heard at its own volume)
    }
    /// The app is quiet: let go of the device (AirPods can move on to the phone), but keep the app silent for when it begins again.
    func stop() {
        guard runs, let proc else { return }
        if !hushed { try? tell(objects, hush: true) }
        AudioDeviceStop(box, proc)
        runs = false
        mix.rest()
    }
    /// The app plays by itself again.
    func end() {
        if let proc {
            if runs { AudioDeviceStop(box, proc) }
            AudioDeviceDestroyIOProcID(box, proc)
        }
        if box != .nothing { AudioHardwareDestroyAggregateDevice(box) }
        if tap != .nothing { AudioHardwareDestroyProcessTap(tap) }
        forget()
        mix.leave()
    }
    /// macOS's audio service started anew: what it knew is gone, and its numbers may already mean something else.
    func forget() { (proc, box, tap, runs) = (nil, .nothing, .nothing, false) }

    var isAlive: Bool { box != .nothing && box.isOn(kAudioDevicePropertyDeviceIsAlive) }

    /// The device's own inputs, such as a headset's microphone, come before the tap. Left on, macOS would open that microphone and headphones would
    /// drop to the quality of a call.
    static func leaveAlone(_ count: Int, of box: AudioObjectID, _ proc: @escaping AudioDeviceIOProcID) {
        guard count > 0, let flags = MemoryLayout<AudioHardwareIOProcStreamUsage>.offset(of: \.mStreamIsOn) else { return }
        let size = flags + (count + 1) * 4
        let room = UnsafeMutableRawPointer.allocate(byteCount: size, alignment: MemoryLayout<AudioHardwareIOProcStreamUsage>.alignment)
        defer { room.deallocate() }
        let usage = room.bindMemory(to: AudioHardwareIOProcStreamUsage.self, capacity: 1)
        usage.pointee.mIOProc = unsafeBitCast(proc, to: UnsafeMutableRawPointer.self)
        usage.pointee.mNumberStreams = UInt32(count + 1)
        for n in 0...count { (room + flags + n * 4).storeBytes(of: n < count ? 0 : 1, as: UInt32.self) }
        var address = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyIOProcStreamUsage, mScope: kAudioObjectPropertyScopeInput, mElement: kAudioObjectPropertyElementMain)
        AudioObjectSetPropertyData(box, &address, 0, nil, UInt32(size), room)
    }
}

/// May Mint hear other apps? A tap that isn't allowed is no error, it just hears silence, and the app would be silent with it. So before the first app is
/// touched: play something far too quiet to hear, and listen for it. The first time, this is also what makes macOS ask the user.
///
/// After Smorza's CaptureCheck (MIT).
final class Permission {
    private static let quiet: Float = 0.00001                // -100 dB, and it doesn't swing: nothing to hear
    private let device: AudioObjectID, heard = UnsafeMutablePointer<UInt32>.allocate(capacity: 1)
    private var plays: AudioDeviceIOProcID?, listens: AudioDeviceIOProcID?, tap = AudioObjectID.nothing, box = AudioObjectID.nothing
    var isGiven: Bool { heard[0] != 0 }

    init(on device: AudioObjectID) throws {
        self.device = device
        heard.initialize(to: 0)
        let level = Self.quiet, heard = heard
        do {
            try Trouble.check(AudioDeviceCreateIOProcIDWithBlock(&plays, device, nil) { _, _, _, output, _ in
                for buffer in UnsafeMutableAudioBufferListPointer(output) {
                    guard let data = buffer.mData?.assumingMemoryBound(to: Float.self) else { continue }
                    for n in 0..<Int(buffer.mDataByteSize) / 4 { data[n] = level }
                }
            }, "check")
            try Trouble.check(AudioDeviceStart(device, plays), "check")
            var pid = getpid(), me = AudioObjectID.nothing, size = UInt32(4)
            var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyTranslatePIDToProcessObject, mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
            try Trouble.check(AudioObjectGetPropertyData(.system, &address, 4, &pid, &size, &me), "check")
            guard me != .nothing, let uid = device.text(kAudioDevicePropertyDeviceUID) else { throw Trouble(what: "check", status: 0) }
            let about = CATapDescription(stereoMixdownOfProcesses: [me])
            (about.name, about.isPrivate, about.muteBehavior) = ("Mint Sound", true, .unmuted)
            try Trouble.check(AudioHardwareCreateProcessTap(about, &tap), "check")
            let parts: [String: Any] = [
                kAudioAggregateDeviceNameKey: "Mint Sound", kAudioAggregateDeviceUIDKey: Route.mark + UUID().uuidString,
                kAudioAggregateDeviceMainSubDeviceKey: uid, kAudioAggregateDeviceIsPrivateKey: true, kAudioAggregateDeviceIsStackedKey: false,
                kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: uid]],
                kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: about.uuid.uuidString, kAudioSubTapDriftCompensationKey: true]]]
            try Trouble.check(AudioHardwareCreateAggregateDevice(parts as CFDictionary, &box), "check")
            let at = box.streams(kAudioObjectPropertyScopeInput) - 1
            guard at >= 0 else { throw Trouble(what: "check", status: 0) }
            try Trouble.check(AudioDeviceCreateIOProcIDWithBlock(&listens, box, nil) { _, input, _, output, _ in
                let all = UnsafeMutableAudioBufferListPointer(UnsafeMutablePointer(mutating: input))
                if at < all.count, let data = all[at].mData?.assumingMemoryBound(to: Float.self) {
                    for n in 0..<Int(all[at].mDataByteSize) / 4 where data[n] != 0 { heard[0] = 1; break }
                }
                for buffer in UnsafeMutableAudioBufferListPointer(output) { if let data = buffer.mData { memset(data, 0, Int(buffer.mDataByteSize)) } }
            }, "check")
            if let listens { Route.leaveAlone(at, of: box, listens) }
            try Trouble.check(AudioDeviceStart(box, listens), "check")
        } catch {
            end()
            throw error
        }
    }
    deinit { end(); heard.deallocate() }
    func end() {
        if let listens { AudioDeviceStop(box, listens); AudioDeviceDestroyIOProcID(box, listens) }
        if box != .nothing { AudioHardwareDestroyAggregateDevice(box) }
        if tap != .nothing { AudioHardwareDestroyProcessTap(tap) }
        if let plays { AudioDeviceStop(device, plays); AudioDeviceDestroyIOProcID(device, plays) }
        forget()
    }
    func forget() { (plays, listens, box, tap) = (nil, nil, .nothing, .nothing) }

    /// Did the user say no? (Not asked yet, or yes: nil says neither; macOS doesn't tell reliably.)
    static var isRefused: Bool {
        typealias Ask = @convention(c) (CFString, CFDictionary?) -> Int
        guard let library = dlopen("/System/Library/PrivateFrameworks/TCC.framework/TCC", RTLD_NOW), let ask = dlsym(library, "TCCAccessPreflight") else { return false }
        return unsafeBitCast(ask, to: Ask.self)("kTCCServiceAudioCapture" as CFString, nil) == 1
    }
}

/// During a call macOS turns every other program down, also the one that plays for the others: Mint Sound. A program that asks for that itself is left alone, so
/// this asks for a hundredth of a decibel. Found out by Charlie Baker for FineTune (pull request 482); written anew here.
enum Duck {
    private typealias Call = @convention(c) (AudioObjectID, Float32, UnsafePointer<AudioTimeStamp>?, Float32) -> OSStatus
    private static let call = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "AudioDeviceDuck").map { unsafeBitCast($0, to: Call.self) }
    static func hold(_ device: AudioObjectID) { _ = call?(device, 0.999, nil, 0) }
    static func letGo(_ device: AudioObjectID) { _ = call?(device, 1, nil, 0) }
}
