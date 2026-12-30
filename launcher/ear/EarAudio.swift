// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// The microphone while Mint is not loaded: 16 kHz mono frames for the wake
// word, and the last few seconds kept for the hand-over.
//
// Plain where it can be (PlainMic), no voice processing: nothing else on the Mac
// is ducked or changed. Follows the microphone chosen in Settings (input_device), rebuilds
// when devices change, restarts if the tap stops delivering, and steps aside
// while a call or meeting app has the microphone (share_mic), as Mint does.

import AVFoundation
import CoreAudio
import Foundation

final class EarAudio {
    var onFrame: (([Float]) -> Void)?          // 1280 samples, int16 range, on `queue`
    var onLive: ((Data) -> Void)?              // every converted chunk (int16 LE), on `queue`
    let queue = DispatchQueue(label: "mint.ear.audio")

    private var engine: AVAudioEngine?         // with voice processing
    private var plain: PlainMic?               // without
    private var pending: [Float] = []
    private var ring: [Int16] = []
    private let ringLimit = 16000 * 3
    private var lastTap = Date()
    private var watchdog: Timer?
    private var retry: Timer?
    private var observer: NSObjectProtocol?
    private(set) var running = false
    private(set) var voiceProcessing = false
    private var inputRate: Double = 48000
    var inputUID = ""
    var echo = "auto"                          // settings.json echo_cancellation
    var bluetoothMic = false                   // settings.json bluetooth_mic (see listeningDevice)
    var lockNeedsProcessing = true             // Settings.lockNeedsProcessing: Mint's own rule while it waits
    /// Another app is playing sound (a video, music): the plain microphone even where the voice lock would want voice
    /// processing, which turns every other app's sound down (mint/app/session.py _media_step, Dec 2026).
    private(set) var media = false
    private var mediaSeen = Date.distantPast
    static let mediaQuiet: TimeInterval = 10   // seconds after the last sound before voice processing comes back
    /// Only waiting for the wake word: voice processing may be bypassed while the room is quiet (as Mint does,
    /// mint/voice/engine.py QUIET_FOR). False once the wake word fired: the request is heard processed.
    var idle = true

    // Quiet bypass state, on the tap's thread.
    private(set) var bypassed = false
    private var bypassChanged = Date.distantPast
    private var quietSince: Date?
    private var floorRaw: Float?
    private var floorProcessed: Float?
    static let quietFor: TimeInterval = 3.0
    static let bypassSettle: TimeInterval = 0.25
    static let soundMin: Float = 3e-4, soundTimes: Float = 3.0
    static let quietMin: Float = 9e-4, quietTimes: Float = 2.0, quietMax: Float = 3e-3

    /// The last 3 s of audio, int16 little-endian. Call on `queue`.
    func ringUnsafe() -> Data {
        ring.suffix(ringLimit).withUnsafeBufferPointer { Data(buffer: $0) }
    }

    private var testTimer: Timer?

    func start() {
        guard !running else { return }
        if let path = testSetting("MINT_EAR_TEST_AUDIO", packaged: Packaged.isPackaged) {
            startTest(path)           // tests: a 16 kHz int16 file instead of the microphone
            return
        }
        // Hear exactly as Mint does, or the voice lock does not know the voice:
        // the voiceprint was recorded through voice processing and Mint's own
        // 48 -> 16 kHz averaging, and through a plain tap and Apple's converter
        // the user's "Hey Mint" scored 0.45-0.49 against a 0.5 bar - rejected four
        // times in a row (27 Sep, 18:21). Same echo setting as Mint's:
        // auto = on with speakers, off with headphones. And Mint's own rule for
        // waiting (session._quiet_asleep_wanted, Dec 2026): voice processing only
        // when the voice lock needs it - else the plain mic (~25% of a core less).
        if lockNeedsProcessing && !media && EarAudio.wantsVoiceProcessing(echo) && EarAudio.othersPlaying() {
            media = true                           // a video already playing: start on the plain mic, not ducked
            mediaSeen = Date()
        }
        voiceProcessing = lockNeedsProcessing && !media && EarAudio.wantsVoiceProcessing(echo)
        bypassed = false
        quietSince = nil
        floorRaw = nil
        floorProcessed = nil
        guard voiceProcessing else {
            startPlain()
            return
        }
        // (Made only here: an engine's input takes hold of the default microphone, see PlainMic.)
        let engine = AVAudioEngine()
        let input = engine.inputNode
        _ = engine.outputNode                      // voice processing needs the output side too
        do {
            try input.setVoiceProcessingEnabled(true)
            input.voiceProcessingOtherAudioDuckingConfiguration =
                AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: false, duckingLevel: .min)
        } catch {
            Log.write("[ear] voice processing unavailable (\(error))")
            voiceProcessing = false
            startPlain()
            return
        }
        if let device = listeningDevice(), let unit = input.audioUnit {
            var id = device
            AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global,
                                 1, &id, UInt32(MemoryLayout<AudioDeviceID>.size))
        }
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0 else {
            Log.write("[ear] no usable microphone (\(format))")
            retryLater()
            return
        }
        inputRate = format.sampleRate
        input.installTap(onBus: 0, bufferSize: 4800, format: format) { [weak self] buffer, _ in
            guard let channel = buffer.floatChannelData?[0] else { return }
            self?.convert(UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
        }
        do {
            try engine.start()
        } catch {
            Log.write("[ear] microphone did not start: \(error)")
            input.removeTap(onBus: 0)
            retryLater()
            return
        }
        // As Mint does: undo the flat duck macOS puts on other apps' sound, now and once settled.
        EarAudio.unduck()
        DispatchQueue.main.asyncAfter(deadline: .now() + 1) { EarAudio.unduck() }
        self.engine = engine
        observer = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine,
                                                          queue: .main) { [weak self] _ in
            self?.restart("devices changed")
        }
        watch()
    }

    /// The microphone by itself, without voice processing.
    private func startPlain() {
        guard let device = listeningDevice() ?? EarAudio.defaultInput(),
              let mic = PlainMic(device: device, heard: { [weak self] in self?.convert($0) }) else {
            Log.write("[ear] no usable microphone")
            retryLater()
            return
        }
        inputRate = mic.rate
        if let problem = mic.start(onChange: { [weak self] in self?.restart("the default microphone changed") }) {
            Log.write("[ear] microphone: \(problem)")
            retryLater()
            return
        }
        plain = mic
        watch()
    }

    /// A microphone that would not open (a device coming or going): tried again, until stop().
    private func retryLater() {
        retry?.invalidate()
        retry = Timer.scheduledTimer(withTimeInterval: 30, repeats: false) { [weak self] _ in self?.start() }
        retry?.tolerance = 5
    }

    private func watch() {
        running = true
        lastTap = Date()
        let dog = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in
            guard let self, self.running else { return }
            if Date().timeIntervalSince(self.lastTap) > 3 { self.restart("no audio for 3 s"); return }
            self.mediaStep()
        }
        dog.tolerance = 0.5               // the system may batch this wake-up with others
        watchdog = dog
    }

    private func startTest(_ path: String) {
        guard let data = FileManager.default.contents(atPath: path) else { return }
        let samples = data.withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
        var offset = 0
        running = true
        testTimer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            guard let self else { return }
            let end = min(offset + 1600, samples.count)
            let chunk = offset < end ? Array(samples[offset..<end]) : [Int16](repeating: 0, count: 1600)
            offset = end
            self.lastTap = Date()
            self.queue.async { self.take(chunk) }
        }
    }

    func stop() {
        retry?.invalidate()
        retry = nil
        guard running else { return }
        testTimer?.invalidate()
        testTimer = nil
        watchdog?.invalidate()
        watchdog = nil
        if let observer { NotificationCenter.default.removeObserver(observer) }
        observer = nil
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
        plain?.stop()
        plain = nil
        running = false
        queue.sync { pending = [] }
    }

    /// Every 3 s (the watchdog): switch to the plain microphone while another app plays sound, and back to voice
    /// processing mediaQuiet after it stops - only where voice processing would be used at all.
    private func mediaStep() {
        guard idle else { return }             // the wake word fired: the request is being handed over, never cut it
        guard lockNeedsProcessing, EarAudio.wantsVoiceProcessing(echo) else {
            media = false
            return
        }
        let now = Date()
        if EarAudio.othersPlaying() { mediaSeen = now }
        let on = now.timeIntervalSince(mediaSeen) < EarAudio.mediaQuiet
        guard on != media else { return }
        media = on
        restart(on ? "another app is playing sound: the plain microphone" : "nothing else is playing")
    }

    /// Other apps playing sound now (kAudioProcessPropertyIsRunningOutput), Mint's own processes left out.
    static func othersPlaying() -> Bool {
        let system = AudioObjectID(kAudioObjectSystemObject)
        var list = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyProcessObjectList,
                                              mScope: kAudioObjectPropertyScopeGlobal,
                                              mElement: kAudioObjectPropertyElementMain)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(system, &list, 0, nil, &size) == noErr, size > 0 else { return false }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(system, &list, 0, nil, &size, &ids) == noErr else { return false }
        let me = getpid()
        for id in ids {
            var address = AudioObjectPropertyAddress(mSelector: kAudioProcessPropertyIsRunningOutput,
                                                     mScope: kAudioObjectPropertyScopeGlobal,
                                                     mElement: kAudioObjectPropertyElementMain)
            var running: UInt32 = 0
            var length = UInt32(MemoryLayout<UInt32>.size)
            guard AudioObjectGetPropertyData(id, &address, 0, nil, &length, &running) == noErr, running != 0 else { continue }
            address.mSelector = kAudioProcessPropertyPID
            var pid: pid_t = -1
            length = UInt32(MemoryLayout<pid_t>.size)
            guard AudioObjectGetPropertyData(id, &address, 0, nil, &length, &pid) == noErr, pid > 0, pid != me else { continue }
            if isMint(pid) { continue }
            return true
        }
        return false
    }

    static func isMint(_ pid: pid_t) -> Bool {
        var buffer = [CChar](repeating: 0, count: 4096)
        guard proc_pidpath(pid, &buffer, UInt32(buffer.count)) > 0 else { return false }
        let path = String(cString: buffer)
        return path.contains("/Hey Mint.app/") || path.contains("/Hey Mint/")
    }

    func restart(_ reason: String) {
        Log.write("[ear] microphone restart: \(reason)")
        stop()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { [weak self] in self?.start() }
    }

    /// Channel 0 to 16 kHz int16, the way mint/voice/engine.py does it (_resample):
    /// an integer ratio averages each group then decimates; otherwise linear
    /// interpolation.
    private func convert(_ source: UnsafeBufferPointer<Float>) {
        lastTap = Date()
        let frames = source.count
        guard frames > 0 else { return }
        if voiceProcessing {
            var energy: Float = 0
            for value in source { energy += value * value }
            quietBypass(level: (energy / Float(frames)).squareRoot(), now: lastTap)
        }
        let ratio = inputRate / 16000
        var out: [Int16]
        if abs(ratio - ratio.rounded()) < 1e-6 && ratio >= 2 {
            let step = Int(ratio.rounded())
            let count = frames / step
            out = [Int16](repeating: 0, count: count)
            for i in 0..<count {
                var sum: Float = 0
                for j in 0..<step { sum += source[i * step + j] }
                out[i] = EarAudio.pcm(sum / Float(step))
            }
        } else if abs(ratio - 1) < 1e-6 {
            out = source.map { EarAudio.pcm($0) }
        } else {
            let count = Int((Double(frames) / ratio).rounded(.up))
            out = [Int16](repeating: 0, count: count)
            for i in 0..<count {
                let position = Double(i) * ratio
                let low = min(Int(position), frames - 1), high = min(low + 1, frames - 1)
                let t = Float(position - Double(low))
                out[i] = EarAudio.pcm(source[low] * (1 - t) + source[high] * t)
            }
        }
        queue.async { [weak self] in self?.take(out) }
    }

    /// The voice-processing DSP bypassed after `quietFor` of quiet while only waiting for the wake word, back at
    /// the first buffer with sound (mint/voice/engine.py _quiet_bypass: the same numbers, measured 25% -> 4% of a core).
    private func quietBypass(level: Float, now: Date) {
        guard idle else {
            if bypassed { setBypass(false, now) }
            quietSince = nil
            return
        }
        if now.timeIntervalSince(bypassChanged) < EarAudio.bypassSettle { return }
        if bypassed {
            let start = floorRaw ?? floorProcessed ?? EarAudio.quietMin
            let floor = min(level, start * 1.005 + 1e-7)
            floorRaw = floor
            if level > max(EarAudio.soundMin, EarAudio.soundTimes * floor) { setBypass(false, now) }
            return
        }
        let start = floorProcessed ?? EarAudio.quietMin / EarAudio.quietTimes
        let floor = min(level, start * 1.005 + 1e-7)
        floorProcessed = floor
        if level < min(EarAudio.quietMax, max(EarAudio.quietMin, EarAudio.quietTimes * floor)) {
            if let since = quietSince {
                if now.timeIntervalSince(since) >= EarAudio.quietFor { setBypass(true, now) }
            } else {
                quietSince = now
            }
        } else {
            quietSince = nil
        }
    }

    private func setBypass(_ on: Bool, _ now: Date) {
        guard let input = engine?.inputNode, on != bypassed else { return }
        input.isVoiceProcessingBypassed = on
        bypassed = on
        bypassChanged = now
        quietSince = nil
        if on { floorRaw = nil }
    }

    /// The wake word fired: the request is heard through voice processing (from the next buffer, on the tap's
    /// thread - the only one that touches the bypass).
    func processNow() {
        idle = false
    }

    private static func pcm(_ value: Float) -> Int16 {
        Int16(max(-1, min(1, value)) * 32767)
    }

    // --- voice processing, as Mint sets it up ------------------------------------------

    static func wantsVoiceProcessing(_ echo: String) -> Bool {
        if echo == "on" { return true }
        if echo == "off" { return false }
        return !privateListening()
    }

    /// Headphones, AirPods, a headset (mint/audio_devices.is_private_listening).
    static func privateListening() -> Bool {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
                                                 mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var device = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &device) == noErr
        else { return false }
        var transport: UInt32 = 0
        size = UInt32(MemoryLayout<UInt32>.size)
        address.mSelector = kAudioDevicePropertyTransportType
        _ = AudioObjectGetPropertyData(device, &address, 0, nil, &size, &transport)
        if transport == kAudioDeviceTransportTypeBluetooth || transport == kAudioDeviceTransportTypeBluetoothLE { return true }
        var name: CFString = "" as CFString
        size = UInt32(MemoryLayout<CFString>.size)
        address.mSelector = kAudioObjectPropertyName
        _ = AudioObjectGetPropertyData(device, &address, 0, nil, &size, &name)
        let lowered = (name as String).lowercased()
        return ["headphone", "airpods", "headset", "earpods", "buds"].contains { lowered.contains($0) }
    }

    /// The private AudioDeviceDuck(device, 1.0, NULL, 0) Mint uses (audio_devices.unduck).
    static func unduck() {
        typealias Duck = @convention(c) (AudioDeviceID, Float32, UnsafeRawPointer?, Float32) -> OSStatus
        guard let symbol = dlsym(dlopen("/System/Library/Frameworks/CoreAudio.framework/CoreAudio", RTLD_NOW), "AudioDeviceDuck")
        else { return }
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDefaultOutputDevice,
                                                 mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var device = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &device) == noErr
        else { return }
        _ = unsafeBitCast(symbol, to: Duck.self)(device, 1.0, nil, 0)
    }

    private func take(_ samples: [Int16]) {
        ring.append(contentsOf: samples)
        if ring.count > ringLimit * 2 { ring.removeFirst(ring.count - ringLimit) }     // trimmed now and then, not every chunk
        onLive?(samples.withUnsafeBufferPointer { Data(buffer: $0) })
        pending.append(contentsOf: samples.map { Float($0) })
        var start = 0
        while pending.count - start >= frameSamples {
            onFrame?(Array(pending[start..<start + frameSamples]))
            start += frameSamples
        }
        if start > 0 { pending.removeFirst(start) }
    }

    /// The microphone to listen with, or nil for the system default: the one chosen in Settings; else, when the
    /// default is a Bluetooth headset's mic (AirPods...), the Mac's own - a headset mic held open switches the
    /// earbuds to call quality and everything they play sounds muddy (14 Oct). bluetooth_mic: theirs after all.
    func listeningDevice() -> AudioDeviceID? {
        if !inputUID.isEmpty, let chosen = EarAudio.device(uid: inputUID) { return chosen }
        guard !bluetoothMic, let fallback = EarAudio.defaultInput(), EarAudio.isBluetooth(fallback) else { return nil }
        if let own = EarAudio.builtInMic() {
            Log.write("[ear] default mic is Bluetooth: listening with the Mac's own microphone")
            return own
        }
        return nil
    }

    // --- CoreAudio -----------------------------------------------------------------

    private static func uint32(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector,
                               _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal) -> UInt32? {
        var address = AudioObjectPropertyAddress(mSelector: selector, mScope: scope,
                                                 mElement: kAudioObjectPropertyElementMain)
        var value = UInt32(0)
        var size = UInt32(MemoryLayout<UInt32>.size)
        return AudioObjectGetPropertyData(object, &address, 0, nil, &size, &value) == noErr ? value : nil
    }

    static func defaultInput() -> AudioDeviceID? {
        let id = uint32(AudioObjectID(kAudioObjectSystemObject), kAudioHardwarePropertyDefaultInputDevice)
        return id.flatMap { $0 != 0 ? AudioDeviceID($0) : nil }
    }

    static func isBluetooth(_ device: AudioDeviceID) -> Bool {
        let kind = uint32(device, kAudioDevicePropertyTransportType)
        return kind == kAudioDeviceTransportTypeBluetooth || kind == kAudioDeviceTransportTypeBluetoothLE
    }

    /// The Mac's built-in microphone (transport built-in, with input channels), if any.
    static func builtInMic() -> AudioDeviceID? {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
                                                 mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var size = UInt32(0)
        let system = AudioObjectID(kAudioObjectSystemObject)
        guard AudioObjectGetPropertyDataSize(system, &address, 0, nil, &size) == noErr, size > 0 else { return nil }
        var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
        guard AudioObjectGetPropertyData(system, &address, 0, nil, &size, &ids) == noErr else { return nil }
        for id in ids where uint32(id, kAudioDevicePropertyTransportType) == kAudioDeviceTransportTypeBuiltIn {
            var streams = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams,
                                                     mScope: kAudioDevicePropertyScopeInput,
                                                     mElement: kAudioObjectPropertyElementMain)
            var bytes = UInt32(0)
            if AudioObjectGetPropertyDataSize(id, &streams, 0, nil, &bytes) == noErr, bytes > 0 { return id }
        }
        return nil
    }

    static func device(uid: String) -> AudioDeviceID? {
        var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyTranslateUIDToDevice,
                                                 mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var cfUID = uid as CFString
        var device = AudioDeviceID(0)
        var size = UInt32(MemoryLayout<AudioDeviceID>.size)
        let status = withUnsafeMutablePointer(to: &cfUID) { pointer in
            AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address,
                                       UInt32(MemoryLayout<CFString>.size), pointer, &size, &device)
        }
        return status == noErr && device != 0 ? device : nil
    }

    /// Other processes capturing audio now (macOS 14+ process objects), with bundle ids.
    static func micUsers(excluding pids: Set<pid_t>) -> [(pid_t, String)] {
        func size(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32 {
            var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                                     mElement: kAudioObjectPropertyElementMain)
            var bytes: UInt32 = 0
            return AudioObjectGetPropertyDataSize(object, &address, 0, nil, &bytes) == noErr ? bytes : 0
        }
        func get<T>(_ object: AudioObjectID, _ selector: AudioObjectPropertySelector, _ value: inout T) -> Bool {
            var address = AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                                     mElement: kAudioObjectPropertyElementMain)
            var bytes = UInt32(MemoryLayout<T>.size)
            return AudioObjectGetPropertyData(object, &address, 0, nil, &bytes, &value) == noErr
        }
        let listSelector: AudioObjectPropertySelector = 0x70727323        // 'prs#'
        let count = Int(size(AudioObjectID(kAudioObjectSystemObject), listSelector)) / MemoryLayout<AudioObjectID>.size
        guard count > 0 else { return [] }
        var objects = [AudioObjectID](repeating: 0, count: count)
        var address = AudioObjectPropertyAddress(mSelector: listSelector, mScope: kAudioObjectPropertyScopeGlobal,
                                                 mElement: kAudioObjectPropertyElementMain)
        var bytes = UInt32(count * MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &bytes,
                                         &objects) == noErr else { return [] }
        var users: [(pid_t, String)] = []
        for object in objects {
            var inputRunning: UInt32 = 0
            guard get(object, 0x70697269, &inputRunning), inputRunning != 0 else { continue }   // 'piri'
            var pid: pid_t = -1
            _ = get(object, 0x70706964, &pid)                                                   // 'ppid'
            if pids.contains(pid) { continue }
            var bundle: CFString = "" as CFString
            _ = get(object, 0x70626964, &bundle)                                                // 'pbid'
            users.append((pid, bundle as String))
        }
        return users
    }
}

enum Log {
    static let path = testSetting("MINT_EAR_LOG", packaged: Packaged.isPackaged) ?? NSHomeDirectory() + "/Library/Logs/Mint/mint.log"
    private static let formatter: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "HH:mm:ss"
        return f
    }()

    static func write(_ text: String) {
        let line = "  \(formatter.string(from: Date())) \(text)\n"
        guard let data = line.data(using: .utf8) else { return }
        if let handle = FileHandle(forWritingAtPath: path) {
            handle.seekToEndOfFile()
            handle.write(data)
            try? handle.close()
        } else {
            try? FileManager.default.createDirectory(atPath: (path as NSString).deletingLastPathComponent,
                                                     withIntermediateDirectories: true)
            FileManager.default.createFile(atPath: path, contents: data)
        }
    }
}
