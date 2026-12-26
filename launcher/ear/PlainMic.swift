// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// The plain microphone, opened as one device and nothing else (mint/voice/plain_mic.py has the whole story).
//
// AVAudioEngine binds its input to the default microphone before another can be chosen. With earbuds connected that
// is the earbuds' own microphone, and macOS puts them in call mode (16 kHz mono): everything else played through them
// sounds thin until the engine is gone. An AudioQueue touches only the device it is given.

import AudioToolbox
import CoreAudio
import Foundation

final class PlainMic {
    let rate: Double
    private let uid: String
    private let heard: (UnsafeBufferPointer<Float>) -> Void
    private var queue: AudioQueueRef?
    /// What the running microphone does when another one becomes the default. One listener for good: Swift hands CoreAudio
    /// a new block each time, so one that was added can never be removed (it would start the microphone in a call).
    private static var onChange: (() -> Void)?
    private static weak var latest: PlainMic?           // whose `onChange` it is
    private static let watching: OSStatus = {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultInputDevice,
                                                 mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        return AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &address, .main) { _, _ in
            PlainMic.onChange?()
        }
    }()

    /// `heard`: a tenth of a second of mono samples, on the queue's own thread.
    init?(device: AudioDeviceID, heard: @escaping (UnsafeBufferPointer<Float>) -> Void) {
        var address = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyDeviceUID,
                                                 mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var name: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(device, &address, 0, nil, &size, &name) == noErr, let name else { return nil }
        uid = name.takeRetainedValue() as String
        address.mSelector = kAudioDevicePropertyNominalSampleRate
        var nominal = Double(0)
        size = UInt32(MemoryLayout<Double>.size)
        let status = AudioObjectGetPropertyData(device, &address, 0, nil, &size, &nominal)
        rate = status == noErr && nominal > 0 ? nominal : 48000
        self.heard = heard
    }

    deinit { stop() }

    /// Main thread only, as `stop()`. Start recording; `onChange` (main queue) when another microphone becomes the default. nil: running.
    func start(onChange: @escaping () -> Void) -> String? {
        var form = AudioStreamBasicDescription(mSampleRate: rate, mFormatID: kAudioFormatLinearPCM,
                                               mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked,
                                               mBytesPerPacket: 4, mFramesPerPacket: 1, mBytesPerFrame: 4,
                                               mChannelsPerFrame: 1, mBitsPerChannel: 32, mReserved: 0)
        var made: AudioQueueRef?
        var status = AudioQueueNewInput(&form, { user, queue, buffer, _, _, _ in
            guard let user else { return }
            let mic = Unmanaged<PlainMic>.fromOpaque(user).takeUnretainedValue()     // (stop() waits for this)
            let frames = Int(buffer.pointee.mAudioDataByteSize) / MemoryLayout<Float>.size
            if frames > 0 {
                mic.heard(UnsafeBufferPointer(start: buffer.pointee.mAudioData.assumingMemoryBound(to: Float.self),
                                              count: frames))
            }
            AudioQueueEnqueueBuffer(queue, buffer, 0, nil)
        }, Unmanaged.passUnretained(self).toOpaque(), nil, nil, 0, &made)
        guard status == noErr, let made else { return "it could not be opened (\(status))" }
        // The device before anything else: a queue without one would open the default microphone.
        var chosen = uid as CFString
        status = withUnsafePointer(to: &chosen) {
            AudioQueueSetProperty(made, kAudioQueueProperty_CurrentDevice, $0, UInt32(MemoryLayout<CFString>.size))
        }
        for _ in 0..<4 where status == noErr {
            var buffer: AudioQueueBufferRef?
            status = AudioQueueAllocateBuffer(made, UInt32(rate / 10) * 4, &buffer)
            if status == noErr, let buffer { status = AudioQueueEnqueueBuffer(made, buffer, 0, nil) }
        }
        if status == noErr { status = AudioQueueStart(made, nil) }
        guard status == noErr else {
            AudioQueueDispose(made, true)
            return "it could not be started (\(status))"
        }
        queue = made
        _ = PlainMic.watching
        PlainMic.onChange = onChange
        PlainMic.latest = self
        return nil
    }

    func stop() {
        guard let queue else { return }
        if PlainMic.latest === self { PlainMic.onChange = nil }      // (another may have taken over already)
        self.queue = nil
        AudioQueueStop(queue, true)
        AudioQueueDispose(queue, true)
    }
}
