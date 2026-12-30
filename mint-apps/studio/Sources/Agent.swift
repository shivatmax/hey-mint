// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What Mint sees of the studio: it waits for a command, and starts the studio for it.

import AppKit

@MainActor
final class Agent: MintApp {
    private var mint: Mint?, studio: Other?, settings = Settings(), waiting: [[String: Any]] = [], isLeaving = false, needs: [String] = []

    func start(_ mint: Mint) {
        self.mint = mint
        settings = mint.settings
        mint.status("Ready")
    }

    func changed(_ settings: Settings) { self.settings = settings; studio?.say(["options": options]) }

    private var options: [String: Any] {
        ["count": Double(settings.choice("count")) ?? 3, "rate": Double(settings.choice("rate")) ?? 60, "zoom": settings.on("zoom"), "clean": settings.on("clean"), "hide": settings.on("hide")]
    }

    func run(_ command: String, keys: String) {
        if command == "stop" || command == "pause", studio == nil { return }
        if command == "picked" { return Finder.selected { [weak self] files, refused in self?.tell(["do": "open", "files": files, "refused": refused]) } }
        tell(["do": command])
    }

    /// Dragged to the notch: one project with all of them.
    func open(_ files: [URL], as key: String) { tell(["do": "open", "files": files.map(\.path)]) }

    private func tell(_ message: [String: Any]) {
        if let studio { if isLeaving { waiting.append(message) } else { studio.say(message) }; return }
        isLeaving = false
        studio = Other(["--studio"], heard: { [weak self] said in
            if let words = said["status"] as? String { self?.needs = said["needs"] as? [String] ?? []; self?.mint?.status(words, needs: self?.needs ?? []) }
            if let words = said["log"] as? String { self?.mint?.log(words) }
            if said["settings"] != nil { self?.mint?.openSettings() }
            if said["leaving"] != nil { self?.isLeaving = true }
            if let late = said["late"] as? [String: Any] { self?.waiting.append(late) }
        }, ended: { [weak self] in
            guard let self else { return }
            self.studio = nil
            self.mint?.status("Ready", needs: self.needs)
            let left = self.waiting
            self.waiting = []
            for message in left { self.tell(message) }          // (asked for while the last one was ending)
        })
        guard let studio else { mint?.log("the studio could not be started"); return }
        studio.say(["options": options, "folder": mint?.data.path ?? ""])
        studio.say(message)
    }

    func stop() { studio?.hangUp() }            // (it finishes a recording and saves before it ends)
}
