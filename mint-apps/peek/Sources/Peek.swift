// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Peek: the windows of an app as pictures over the Dock, ⌥Tab through all windows, and pictures while ⌘Tab shows.

import AppKit
import ApplicationServices

@MainActor
final class Peek: MintApp {
    private var mint: Mint?
    private let dock = Dock()
    private let pictures = Pictures()
    private let recent = Recent()
    private lazy var panel = DockPanel(pictures)
    private lazy var switcher = Switcher(pictures, recent)
    private var settings = Settings()

    func start(_ mint: Mint) {
        self.mint = mint
        AXUIElementSetMessagingTimeout(AXUIElementCreateSystemWide(), 1)      // an app that hangs is not waited for (macOS: 6 s)
        dock.onHover = { [weak self] spot in
            guard let self, self.settings.on("dock"), !self.switcher.isOpen else { return }
            self.panel.rest(on: spot, side: self.dock.side)
        }
        dock.onCommandTab = { [weak self] spot in self?.panel.row(on: spot) }
        // macOS says when a permission of this kind changed (for any app): look then, not on a timer.
        DistributedNotificationCenter.default().addObserver(forName: .init("com.apple.accessibility.api"), object: nil, queue: .main) { [weak self] _ in
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { self?.ready() } }
        }
        recent.onLeave = { [weak self] id in
            guard let self, self.remembers, CGPreflightScreenCaptureAccess() else { return }
            self.pictures.remember(id)
        }
        changed(mint.settings)
    }

    func changed(_ settings: Settings) {
        self.settings = settings
        let which = Which(minimized: settings.on("minimized"), spaces: settings.on("spaces"))
        panel.which = which
        panel.size = settings.choice("size")
        panel.delay = (Double(settings.choice("delay")) ?? 250) / 1000
        switcher.which = which
        switcher.size = settings.choice("size")
        switcher.stays = settings.choice("release") == "stay"
        if !remembers { pictures.forget() }
        ready()
    }

    /// Windows macOS has no picture of are shown: one is kept from when they were left.
    private var remembers: Bool { settings.on("minimized") || settings.on("spaces") }

    /// What is on and allowed runs; Mint is told what isn't allowed.
    private func ready() {
        let trusted = AXIsProcessTrusted(), sees = CGPreflightScreenCaptureAccess()
        if trusted, settings.on("dock") || settings.on("cmdtab") {
            dock.watch()
            dock.watchesCommandTab = settings.on("cmdtab")
        } else {
            dock.stop()
        }
        if !settings.on("dock") { panel.close() }
        mint?.status(trusted ? sees ? "" : "Shows icons, and only this desktop's windows, until it may see the screen" : "Waits for Accessibility",
                     needs: (trusted ? [] : ["accessibility"]) + (sees ? [] : ["screen"]))
    }

    func run(_ command: String, keys: String) {
        guard AXIsProcessTrusted() else { mint?.openSettings(); return }
        ready()
        panel.close()
        switcher.press(command, keys: keys)
    }

    func stop() { dock.stop() }
}
