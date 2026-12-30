// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The part that is always there, and does next to nothing: it remembers which app was in front when, notices when an app is thrown away,
// looks now and then whether the disk is nearly full, and starts the other half (this program with --window) when there is something to
// show. That one has the windows and does the work, and takes its memory with it when it ends.

import AppKit

@MainActor
final class Keeper: MintApp {
    private var mint: Mint!, settings = Settings()
    private var window: Process?, to: FileHandle?, sent = 0, rest = Data()
    private var used: [String: Double] = [:]
    private var gone: Gone?, low: NSBackgroundActivityScheduler?
    private var tokens: [NSObjectProtocol] = []

    func start(_ mint: Mint) {
        (self.mint, settings) = (mint, mint.settings)
        let now = Date().timeIntervalSince1970
        for app in NSWorkspace.shared.runningApplications { if let id = app.bundleIdentifier { used[id] = now } }     // (since when nobody knows: from now on)
        let centre = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.didActivateApplicationNotification, NSWorkspace.didDeactivateApplicationNotification, NSWorkspace.didLaunchApplicationNotification] {
            tokens.append(centre.addObserver(forName: name, object: nil, queue: .main) { [weak self] note in
                let id = (note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication)?.bundleIdentifier
                MainActor.assumeIsolated {
                    guard let self, let id else { return }
                    self.used[id] = Date().timeIntervalSince1970
                    if self.window != nil { self.say(["type": "settings", "settings": self.values()]) }                // (its list says how long ago)
                }
            })
        }
        apply()
        mint.status("Ready")
        let seen = mint.data.appendingPathComponent("seen")
        if !FileManager.default.fileExists(atPath: seen.path) {
            try? FileManager.default.createDirectory(at: mint.data, withIntermediateDirectories: true)
            FileManager.default.createFile(atPath: seen.path, contents: nil)
            show("open")
        }
    }
    func changed(_ settings: Settings) {
        self.settings = settings
        apply()
        if window != nil { say(["type": "settings", "settings": values()]) }
    }
    func run(_ command: String, keys: String) { show(command) }
    /// Apps that were dragged to the notch: what goes with them, to look at first.
    func open(_ files: [URL], as key: String) { show("uninstall|" + files.map(\.path).joined(separator: "\0")) }
    func stop() {
        try? to?.close()
        let end = Date().addingTimeInterval(0.8)                   // (it finishes the thing it is at, and writes that down)
        while window?.isRunning == true, Date() < end { usleep(20_000) }
    }

    private func apply() {
        if settings.on("gone"), gone == nil { gone = Gone { [weak self] bundle, name in self?.show("gone|\(bundle)|\(name)") } }
        if !settings.on("gone") { gone = nil }
        low?.invalidate()
        low = nil
        guard let least = Double(settings.choice("low")), least > 0 else { return }
        let look = NSBackgroundActivityScheduler(identifier: "io.github.shivatmax.mint.clean.room")
        (look.repeats, look.interval, look.tolerance, look.qualityOfService) = (true, 3600, 1800, .background)
        look.schedule { [weak self] done in
            let free = Disk.room()?.free ?? .max
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.room(free, least) } }
            done(.finished)
        }
        low = look
    }
    /// Once, until there is room again.
    private func room(_ free: Int64, _ least: Double) {
        let told = mint.data.appendingPathComponent("told").path, files = FileManager.default       // (also after a restart)
        if Double(free) > least * 1.3e9 { try? files.removeItem(atPath: told) }
        if Double(free) < least * 1e9, !files.fileExists(atPath: told), files.createFile(atPath: told, contents: nil) { show("low") }
    }

    // --- the other half

    private func values() -> [String: Any] {
        let times = (try? JSONSerialization.data(withJSONObject: used)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
        return ["theme": settings.choice("theme"), "look": settings.choice("look"), "after": settings.choice("after"), "idle": settings.choice("idle"), "keep": settings.apps("keep"), "used": times]
    }
    private func say(_ message: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(0x0A)
        try? to?.write(contentsOf: line)
    }

    func show(_ command: String) {
        if window?.isRunning != true { begin() }
        guard window != nil else { return mint.log("its window could not be started") }
        say(["type": "settings", "settings": values()])
        say(["type": "do", "command": command])
        sent += 1
    }
    private func begin() {
        guard let program = Bundle.main.executableURL else { return }
        let process = Process(), into = Pipe(), out = Pipe()
        process.executableURL = program
        process.arguments = ["--window"]
        (process.standardInput, process.standardOutput) = (into, out)
        (sent, rest) = (0, Data())
        out.fileHandleForReading.readabilityHandler = { [weak self, weak process] handle in
            let piece = handle.availableData
            if piece.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { MainActor.assumeIsolated {
                guard let self, let process, process === self.window else { return }
                if piece.isEmpty { (self.window, self.to) = (nil, nil) } else { self.heard(piece) }
            } }
        }
        guard (try? process.run()) != nil else { return }
        try? into.fileHandleForReading.close()
        (window, to) = (process, into.fileHandleForWriting)
        say(["type": "hello", "api": 1, "name": mint.name, "settings": values(), "data": mint.data.path])
    }
    private func heard(_ piece: Data) {
        rest.append(piece)
        while let end = rest.firstIndex(of: 0x0A) {
            let line = rest[rest.startIndex..<end]
            rest = Data(rest[rest.index(after: end)...])
            guard let message = try? JSONSerialization.jsonObject(with: Data(line)) as? [String: Any] else { continue }
            switch message["type"] as? String {
            case "settings": mint.openSettings()
            case "log":
                let words = message["text"] as? String ?? ""
                if words.hasPrefix("bye "), let count = Int(words.dropFirst(4)) {
                    if count == sent { try? to?.close(); (window, to) = (nil, nil) }          // (else a command is on its way to it: it stays)
                } else if words.hasPrefix("mine ") { gone?.expect(String(words.dropFirst(5))) } else { mint.log(words) }
            default: break
            }
        }
    }
}

/// Notices that an app was thrown away: macOS says when something changes in the Applications folders.
@MainActor
final class Gone {
    private var watches: [DispatchSourceFileSystemObject] = [], here: [String: (id: String, name: String)] = [:], expected: [String: Date] = [:]
    private var pending: DispatchWorkItem?
    private let folders: [String], wait: Double, known: (String) -> URL?, found: (String, String) -> Void

    init(folders: [String] = ["/Applications", NSHomeDirectory() + "/Applications"], wait: Double = 20,
         known: @escaping (String) -> URL? = { NSWorkspace.shared.urlForApplication(withBundleIdentifier: $0) }, found: @escaping (String, String) -> Void) {
        (self.folders, self.wait, self.known, self.found) = (folders, wait, known, found)
        here = look()
        for folder in folders {
            let file = open(folder, O_EVTONLY)
            guard file >= 0 else { continue }
            let watch = DispatchSource.makeFileSystemObjectSource(fileDescriptor: file, eventMask: .write, queue: .main)
            watch.setEventHandler { [weak self] in MainActor.assumeIsolated { self?.changed() } }
            watch.setCancelHandler { close(file) }
            watch.resume()
            watches.append(watch)
        }
    }
    deinit { watches.forEach { $0.cancel() } }

    /// Mint Clean takes this one away itself.
    func expect(_ id: String) { expected[id] = Date() }

    private func look() -> [String: (id: String, name: String)] {
        var all: [String: (id: String, name: String)] = [:]
        for folder in folders {
            for name in (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? [] where name.hasSuffix(".app") {
                let path = folder + "/" + name
                if let old = here[path] { all[path] = old; continue }
                autoreleasepool {
                    if let id = NSDictionary(contentsOfFile: path + "/Contents/Info.plist")?["CFBundleIdentifier"] as? String, !id.hasPrefix("com.apple.") { all[path] = (id, String(name.dropLast(4))) }
                }
            }
        }
        return all
    }
    private func changed() {
        pending?.cancel()                                          // (an update takes the old one away and puts the new one there: wait until it is quiet)
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.check() } }
        pending = work
        DispatchQueue.main.asyncAfter(deadline: .now() + wait, execute: work)
    }
    func check() {
        let was = here
        here = look()
        let ids = Set(here.values.map(\.id))
        for (_, app) in was.filter({ here[$0.key] == nil && !ids.contains($0.value.id) }).sorted(by: { $0.key < $1.key }) {
            if let when = expected.removeValue(forKey: app.id), Date().timeIntervalSince(when) < 600 { continue }
            if let other = known(app.id)?.path, !other.contains("/.Trash"), FileManager.default.fileExists(atPath: other) { continue }       // (it only moved)
            found(app.id, app.name)
        }
    }
}
