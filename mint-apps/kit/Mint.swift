// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The part every Mint app shares: it talks to Mint, so that an app only says what it does (mint-apps/README.md).
// Built into each app together with its own sources.

import AppKit

/// What an app implements. All of it is called on the main thread.
@MainActor
protocol MintApp: AnyObject {
    /// Once, when Mint has said hello: `mint.settings` is there.
    func start(_ mint: Mint)
    /// The user changed an option on the app's page.
    func changed(_ settings: Settings)
    /// A command of app.json: by its shortcut (`keys`, such as "option+tab"), or by voice (`keys` is empty).
    func run(_ command: String, keys: String)
    /// A command that `takes` words, by voice ("Spotify 30"). -> What it did, for the user ("FAILED: …" when it couldn't); nil: it doesn't know the command.
    func asked(_ command: String, words: String) -> String?
    /// Files were dragged to the notch and let go on the app's tile. `key` is the one of "files" in app.json that they fit.
    func open(_ files: [URL], as key: String)
    /// Mint's own voice got another volume, or was switched on or off as a whole (nil): only for an app that says `"voice": true`.
    func changed(voice: Voice?)
    /// Mint is about to end the app: put back what it changed.
    func stop()
}

extension MintApp {
    func changed(_ settings: Settings) {}
    func changed(voice: Voice?) {}
    func run(_ command: String, keys: String) {}
    func asked(_ command: String, words: String) -> String? { nil }
    func open(_ files: [URL], as key: String) {}
    func stop() {}
}

/// The options of app.json as the user has them.
struct Settings {
    fileprivate(set) var values: [String: Any] = [:]
    func on(_ key: String) -> Bool { values[key] as? Bool ?? false }
    func choice(_ key: String) -> String { values[key] as? String ?? "" }
    /// The apps of a list, as bundle identifiers.
    func apps(_ key: String) -> [String] { values[key] as? [String] ?? [] }
}

/// Mint's own voice: 0 to 1.5, 1 is as usual. Silent: its replies are only shown ("Spoken replies" in its settings).
struct Voice: Equatable {
    var level = 1.0, silent = false
    fileprivate init?(_ said: Any?) {
        guard let said = said as? [String: Any] else { return nil }
        (level, silent) = (said["level"] as? Double ?? 1, said["silent"] as? Bool ?? false)
    }
    init(level: Double = 1, silent: Bool = false) { (self.level, self.silent) = (level, silent) }
}

@MainActor
final class Mint {
    private(set) var settings = Settings()
    /// What the assistant is called.
    private(set) var name = "Mint"
    /// How loud Mint speaks. nil: its voice is switched off, or the app has no `"voice": true`.
    private(set) var voice: Voice?
    /// A folder of the app's own. It goes when the app is removed.
    private(set) var data = FileManager.default.temporaryDirectory
    private let app: MintApp
    private var started = false

    private init(_ app: MintApp) { self.app = app }

    /// The whole of an app's main.swift: `Mint.run { MyApp() }`. Never returns.
    nonisolated static func run(_ make: @MainActor () -> MintApp) -> Never {
        MainActor.assumeIsolated {
            let mint = Mint(make())
            let application = NSApplication.shared
            application.setActivationPolicy(.accessory)
            signal(SIGPIPE, SIG_IGN)
            Thread.detachNewThread { mint.listen() }
            application.run()
        }
        exit(0)
    }

    // --- to Mint

    /// Words for the app's page ("Watching the Dock"), and the permissions it misses now ("accessibility", "screen", "calendar", "camera").
    func status(_ text: String, needs: [String] = []) { say(["type": "status", "text": text, "needs": needs]) }
    /// Open the app's page in Mint's Settings.
    func openSettings() { say(["type": "settings"]) }
    /// Make Mint speak louder or quieter, or be silent.
    func speak(_ voice: Voice) {
        self.voice = voice
        say(["type": "voice", "voice": ["level": voice.level, "silent": voice.silent] as [String: Any]])
    }
    /// A line in Mint's log. Never what the user has on the screen: no titles, no text.
    nonisolated func log(_ text: String) { say(["type": "log", "text": text]) }

    nonisolated private func say(_ message: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(0x0A)
        line.withUnsafeBytes { _ = write(1, $0.baseAddress, $0.count) }
    }

    // --- from Mint

    /// Its own thread. When the input closes, Mint is gone and so is the app.
    nonisolated private func listen() {
        while let line = readLine() {
            guard let data = line.data(using: .utf8),
                  let message = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
            DispatchQueue.main.async { MainActor.assumeIsolated { self.heard(message) } }
        }
        DispatchQueue.main.async { MainActor.assumeIsolated { self.end() } }
        Thread.sleep(forTimeInterval: 1.0)          // (a main thread that hangs doesn't keep it alive)
        exit(0)
    }

    private func end() {
        if started { app.stop() }
        exit(0)
    }

    private func heard(_ message: [String: Any]) {
        if let values = message["settings"] as? [String: Any] { settings.values = values }
        switch message["type"] as? String {
        case "hello" where !started:
            name = message["name"] as? String ?? name
            voice = Voice(message["voice"])
            if let path = message["data"] as? String { data = URL(fileURLWithPath: path, isDirectory: true) }
            started = true
            app.start(self)
            say(["type": "ready"])
        case "settings" where started: app.changed(settings)
        case "voice" where started:
            voice = Voice(message["voice"])
            app.changed(voice: voice)
        case "do" where started && message["words"] is String:
            let answer = app.asked(message["command"] as? String ?? "", words: message["words"] as? String ?? "")
            say(["type": "answer", "ask": message["ask"] as? Int ?? 0, "text": answer ?? "FAILED: it can't do that."])
        case "do" where started: app.run(message["command"] as? String ?? "", keys: message["keys"] as? String ?? "")
        case "files" where started:
            let files = (message["files"] as? [String] ?? []).map { URL(fileURLWithPath: $0) }
            if !files.isEmpty { app.open(files, as: message["do"] as? String ?? "") }
        case "quit": end()
        default: break
        }
    }
}
