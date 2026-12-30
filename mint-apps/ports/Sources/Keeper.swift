// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The part that is always there, and does nothing: it has the sign in the menu bar, and starts the other half (this program with
// --window) when somebody wants to see something. That one has the window, does the looking, and takes its memory with it when it ends.

import AppKit

@MainActor
final class Keeper: NSObject, MintApp {
    private var mint: Mint!, settings = Settings(), bar: NSStatusItem?
    private var window: Process?, to: FileHandle?, sent = 0, rest = Data()

    func start(_ mint: Mint) {
        (self.mint, settings) = (mint, mint.settings)
        sign()
        mint.status("Ready")
    }
    func changed(_ settings: Settings) {
        self.settings = settings
        sign()
        if window != nil { say(["type": "settings", "settings": values()]) }
    }
    func run(_ command: String, keys: String) { show(command) }
    /// "Mint, what is on port 3000": it shows. Stopping it is a click, never a word that may have been heard wrong.
    func asked(_ command: String, words: String) -> String? {
        guard command == "port" else { return nil }
        guard let port = Self.port(words) else { return "Tell me the number of the port, such as 3000." }
        show("port|\(port)")
        return "Here is what is on port \(port). Click Stop if you want to end it."
    }
    static func port(_ words: String) -> UInt16? {
        let plain = words.replacingOccurrences(of: #"(?<=\d)[, ](?=\d{3}\b)"#, with: "", options: .regularExpression)
        return plain.split { !$0.isNumber }.compactMap { UInt16($0) }.first { $0 > 0 }
    }
    func stop() {
        try? to?.close()
        let end = Date().addingTimeInterval(0.6)
        while window?.isRunning == true, Date() < end { usleep(20_000) }
    }

    private func sign() {
        guard settings.on("bar") else {
            if let bar { NSStatusBar.system.removeStatusItem(bar) }
            return bar = nil
        }
        guard bar == nil else { return }
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.autosaveName = "MintPorts"
        let image = NSImage(systemSymbolName: "server.rack", accessibilityDescription: "Mint Ports")?.withSymbolConfiguration(.init(pointSize: 13, weight: .medium))
        image?.isTemplate = true
        item.button?.image = image
        item.button?.toolTip = "Mint Ports: what is running on your Mac"
        item.button?.target = self
        item.button?.action = #selector(pressed)
        bar = item
    }
    @objc private func pressed() {
        guard let place = bar?.button?.window?.frame else { return show("open") }
        show("bar|\(Int(place.midX))|\(Int(place.minY))")
    }

    // --- the other half

    private func values() -> [String: Any] { ["theme": settings.choice("theme"), "look": settings.choice("look")] }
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
            guard let message = try? JSONSerialization.jsonObject(with: Data(line)) as? [String: Any], message["type"] as? String == "log" else { continue }
            let words = message["text"] as? String ?? ""
            if words.hasPrefix("bye "), let count = Int(words.dropFirst(4)) {
                if count == sent { try? to?.close(); (window, to) = (nil, nil) }          // (else a command is on its way to it: it stays)
            } else { mint.log(words) }
        }
    }
}
