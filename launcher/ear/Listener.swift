// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// The listener: Mint Ear's microphone, wake word and hand-over, in a process
// of its own (`Mint --ear-helper`, started by the menu-bar parent).
//
// It runs only while Mint is unloaded, and exits once Mint's own microphone
// has taken over. A separate process because the ONNX Runtime and audio
// libraries keep their memory once loaded, even after their objects are
// released (measured: the Ear stayed at ~30 MB beside Mint instead of ~8 MB);
// an exited process gives all of it back.
//
// Talks to the parent over stdin/stdout, one line each:
//   parent -> helper   ARM <reason>        start a hand-over (console, settings, say)
//                      MINT <pid>          the Mint it started: the only process that may have the audio
//   helper -> parent   WAKE                the wake word fired; the hand-over is armed
//                      READY               Mint's orb and menu are up
//                      STOP                Mint's microphone runs; this process exits
// and to Mint over the Unix socket in Handoff.swift (see mint/app/ear.py).

import AVFoundation
import Foundation

final class Listener {
    let audio: EarAudio
    let handoff: Handoff
    var ort: Ort?                     // sessions refer back to it (unowned): keep it alive
    var detector: WakeDetector?
    var armed = false
    var steppedAside = false
    var freeSince: Date?
    var timers: [Timer] = []

    init() {
        audio = EarAudio()
        handoff = Handoff(path: Bundled.root + "/ear.sock", queue: audio.queue)
    }

    func say(_ line: String) {
        FileHandle.standardOutput.write(Data((line + "\n").utf8))
    }

    func run() {
        signal(SIGPIPE, SIG_IGN)
        watchStdin()                      // at once: which Mint may have the audio may be said while the models still load
        let prefs = Settings.read()
        do {
            try handoff.listen()
            try loadDetector(prefs: prefs)
        } catch {
            Log.write("[ear] listener could not start: \(error)")
            say("FAILED")
            exit(1)
        }
        handoff.onLine = { [weak self] line in
            DispatchQueue.main.async {
                guard let self else { return }
                if line == "READY" { self.say("READY") }
                if line == "STOP" { self.finish() }
            }
        }
        audio.onFrame = { [weak self] frame in self?.frame(frame) }
        audio.onLive = { [weak self] chunk in self?.handoff.push(chunk) }
        audio.inputUID = prefs["input_device"] as? String ?? ""
        audio.echo = prefs["echo_cancellation"] as? String ?? "auto"
        audio.bluetoothMic = prefs["bluetooth_mic"] as? Bool ?? false
        audio.lockNeedsProcessing = Settings.lockNeedsProcessing(prefs)
        audio.start()
        watchCalls()
        RunLoop.main.run()
    }

    func loadDetector(prefs: [String: Any]) throws {
        let site = try Settings.sitePackages()
        let capi = site + "/onnxruntime/capi"
        guard let dylib = try FileManager.default.contentsOfDirectory(atPath: capi)
            .first(where: { $0.hasPrefix("libonnxruntime") && $0.hasSuffix(".dylib") }) else {
            throw OrtError.load("no ONNX Runtime library")
        }
        let ort = try Ort(library: capi + "/" + dylib)
        self.ort = ort
        let models = try WakeModel.loadAll(root: Bundled.root, prefs: prefs, name: Settings.name(prefs))
        Log.write("[ear] wake: " + models.map { "\($0.phrase) (\(($0.path as NSString).lastPathComponent))" }
            .joined(separator: ", "))
        detector = WakeDetector(features: try WakeFeatures(ort: ort, models: site + "/openwakeword/resources/models"),
                                models: models)
    }

    var nearMiss: Float = 0
    var nearMissAt = Date.distantPast

    /// On the audio queue.
    func frame(_ samples: [Float]) {
        guard !armed, let detector else { return }
        do {
            let fired = try detector.heard(samples)
            // Something close to the wake word that did not fire: logged once per
            // phrase, so a missed "Hey Mint" can be told from one never heard.
            if !fired && detector.lastScore > 0.3 {
                nearMiss = max(nearMiss, detector.lastScore)
                nearMissAt = Date()
            } else if nearMiss > 0 && Date().timeIntervalSince(nearMissAt) > 1 {
                Log.write(String(format: "[ear] heard something like the wake word (score %.2f, needs %.2f)",
                                 nearMiss, detector.model.threshold))
                nearMiss = 0
            }
            if fired {
                armed = true
                audio.processNow()
                handoff.arm(reason: "wake", lag: detector.phraseEndLag, preroll: audio.ringUnsafe())
                say("WAKE")
            }
        } catch {
            Log.write("[ear] wake word error: \(error)")
        }
    }

    private func watchStdin() {
        Thread.detachNewThread { [weak self] in
            while let line = readLine() {
                let parts = line.split(separator: " ")
                guard parts.count > 1, let self else { continue }
                if parts[0] == "MINT", let pid = pid_t(parts[1]) { self.handoff.expect(pid) }
                if parts[0] == "ARM" {
                    let reason = String(parts[1])
                    DispatchQueue.main.async {                    // (the main queue runs once run() has set everything up)
                        self.audio.queue.async {
                            guard !self.armed else { return }
                            self.armed = true
                            self.audio.processNow()
                            self.handoff.arm(reason: reason, lag: nil, preroll: Data())
                        }
                    }
                }
            }
            exit(0)                       // the parent is gone
        }
    }

    /// Mint's microphone has caught up: nothing more to do here.
    func finish() {
        audio.stop()
        say("STOP")
        exit(0)
    }

    var shareMic = true
    var shareMicApps: [String] = []
    var settingsWatch: FileWatcher?

    private func readCallPrefs() {
        let prefs = Settings.read()
        shareMic = prefs["share_mic"] as? Bool ?? true
        shareMicApps = (prefs["share_mic_apps"] as? [String] ?? []).map { $0.lowercased() }
    }

    /// A call or meeting has the microphone: step aside, as Mint does. The two settings it needs are read once and
    /// again only when settings.json changes (a kernel file watch), not on every look.
    private func watchCalls() {
        readCallPrefs()
        settingsWatch = FileWatcher(path: Bundled.root + "/settings.json") { [weak self] in self?.readCallPrefs() }
        let watch = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in
            guard let self, !self.armed, self.shareMic else { return }
            let extra = self.shareMicApps
            let parent = getppid()
            let calls = EarAudio.micUsers(excluding: [getpid(), parent]).filter { _, bundle in
                let b = bundle.lowercased()
                return !b.isEmpty && (callApps + extra).contains { b.hasPrefix($0) }
            }
            if !calls.isEmpty && !self.steppedAside {
                self.steppedAside = true
                self.freeSince = nil
                self.audio.stop()
                Log.write("[ear] \(calls.map { $0.1 }.joined(separator: ", ")) is using the microphone - stepping aside")
            } else if calls.isEmpty && self.steppedAside {
                if self.freeSince == nil { self.freeSince = Date() }
                if Date().timeIntervalSince(self.freeSince!) >= 3 {
                    self.steppedAside = false
                    self.audio.start()
                    Log.write("[ear] microphone free again - listening")
                }
            }
        }
        watch.tolerance = 1               // the system may batch this wake-up with others
        timers.append(watch)
    }
}

/// Calls `onChange` (main queue, a moment after the last change) when the file at `path` is written, replaced
/// (atomic save: rename over it) or deleted. Two kernel watches, no timer: one on the file, one on its
/// folder (which sees a new file arrive); both are set up again after each change. Replaces a 2 s stat loop.
final class FileWatcher {
    private let path: String
    private let onChange: () -> Void
    private var sources: [DispatchSourceFileSystemObject] = []
    private var pending: DispatchWorkItem?
    private var stopped = false

    init(path: String, onChange: @escaping () -> Void) {
        self.path = path
        self.onChange = onChange
        arm()
    }

    private func watch(_ target: String, _ mask: DispatchSource.FileSystemEvent) {
        let fd = open(target, O_EVTONLY)
        guard fd >= 0 else { return }
        let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: fd, eventMask: mask, queue: .main)
        source.setEventHandler { [weak self] in self?.changed() }
        source.setCancelHandler { close(fd) }
        source.resume()
        sources.append(source)
    }

    private func arm() {
        for source in sources { source.cancel() }
        sources = []
        guard !stopped else { return }
        watch(path, [.write, .extend, .delete, .rename, .attrib])
        watch((path as NSString).deletingLastPathComponent, [.write])
    }

    private func changed() {
        pending?.cancel()
        let work = DispatchWorkItem { [weak self] in
            guard let self, !self.stopped else { return }
            self.arm()                    // the file may be a new one now
            self.onChange()
        }
        pending = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3, execute: work)   // one change is often several events
    }

    func stop() {
        stopped = true
        pending?.cancel()
        for source in sources { source.cancel() }
        sources = []
    }
}

enum Settings {
    static func read() -> [String: Any] {
        guard let data = FileManager.default.contents(atPath: Bundled.root + "/settings.json"),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
        return object
    }

    /// "Notch and chat" (settings "assistant_on"): off, Mint itself never loads. A file that can't be read right now says nothing: on.
    static func talk() -> Bool { read()["assistant_on"] as? Bool ?? true }

    /// "Voice" (settings "voice_on"): off, nothing listens for the wake word; the notch and the chat stay.
    static func voice(_ prefs: [String: Any]) -> Bool { prefs["voice_on"] as? Bool ?? true }

    /// May anything listen for the wake word: voice is on, and its microphone too.
    static func hears(_ prefs: [String: Any]) -> Bool { voice(prefs) && (prefs["mic"] as? Bool ?? true) }

    static func stamp() -> Date? {
        (try? FileManager.default.attributesOfItem(atPath: Bundled.root + "/settings.json"))?[.modificationDate] as? Date
    }

    /// mint/app/session.py _quiet_asleep_wanted: waiting for the wake word, Mint listens on the plain microphone
    /// unless the voice lock is on with only the voiceprint recorded through voice processing (voiceprint.json
    /// without voiceprint-plain.json), or the user turned quiet_while_waiting off.
    /// Mint writes its own verdict when it unloads (ear/waiting.json, mint/app/ear.py write_waiting): used while it is
    /// newer than settings.json. Without it, the same rule from the files (a voiceprint unreadable for Mint counts
    /// as there - voice processing, the safe side for the voice lock).
    static func lockNeedsProcessing(_ prefs: [String: Any]) -> Bool {
        let verdict = Bundled.root + "/ear/waiting.json"
        if let data = FileManager.default.contents(atPath: verdict),
           let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
           let needed = object["lock_needs_processing"] as? Bool,
           let written = (try? FileManager.default.attributesOfItem(atPath: verdict))?[.modificationDate] as? Date,
           written >= (stamp() ?? .distantPast),
           !["/voiceprint.json", "/voiceprint-plain.json"].contains(where: {
               ((try? FileManager.default.attributesOfItem(atPath: Bundled.root + $0))?[.modificationDate] as? Date
                ?? .distantPast) > written }) {      // a voice trained or forgotten since: the files decide
            return needed
        }
        if (prefs["quiet_while_waiting"] as? Bool) == false { return true }
        let files = FileManager.default
        return (prefs["voice_lock"] as? Bool ?? true)
            && files.fileExists(atPath: Bundled.root + "/voiceprint.json")
            && !files.fileExists(atPath: Bundled.root + "/voiceprint-plain.json")
    }

    static func name(_ prefs: [String: Any]) -> String {
        let value = (prefs["assistant_name"] as? String ?? "").trimmingCharacters(in: .whitespaces)
        return value.isEmpty ? "Mint" : String(value.prefix(30))
    }

    static func sitePackages() throws -> String {
        let lib = Bundled.root + "/.venv/lib"
        guard let python = try FileManager.default.contentsOfDirectory(atPath: lib).first(where: { $0.hasPrefix("python3") }) else {
            throw OrtError.load("no Python environment")
        }
        return lib + "/" + python + "/site-packages"
    }
}

// Same list as mint/app/session.py CALL_APPS.
let callApps = [
    "us.zoom", "com.microsoft.teams", "com.apple.facetime", "com.apple.avconferenced", "com.cisco.webex",
    "cisco-systems.spark", "com.tinyspeck.slackmacgap", "com.google.chrome", "com.apple.safari",
    "com.apple.webkit", "org.mozilla.firefox", "com.brave.browser", "company.thebrowser.browser",
    "com.microsoft.edgemac", "com.operasoftware.opera", "net.whatsapp.whatsapp", "desktop.whatsapp",
    "com.hnc.discord", "com.skype.skype", "ru.keepcoder.telegram", "com.loom.desktop",
    "com.obsproject.obs-studio", "com.apple.quicktimeplayerx", "com.apple.voicememos",
    "com.logmein.gotomeeting", "com.ringcentral",
]
