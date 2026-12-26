// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The panel beside the Dock (or under ⌘Tab's row) with the windows of one app.

import AppKit

@MainActor
final class DockPanel {
    private enum Place { case dock, row }
    private let panel = GlassPanel()
    private let grid = Grid()
    private let title = label("", size: 12.5, weight: .semibold)
    private let icon = NSImageView()
    private let pictures: Pictures
    private var spot: Spot?
    private var place = Place.dock
    private var coming: Place?                // asked for, its windows not known yet
    private var side = Dock.Side.bottom
    private var windows: [Window] = []
    private var ask = 0                       // the newest question; older answers are too late
    private var cards = 0                     // the cards that show; pictures for older ones are too late
    private var waiting: DispatchWorkItem?
    private var over: pid_t = 0               // the app in the Dock under the pointer
    private var due: Spot?
    private var next = false                  // a panel for it is due: its delay runs, or its windows are asked for
    private var watcher: Timer?
    private var clicks: Any?
    private var leftAt: Date?
    private var muted: pid_t = 0              // clicked in the Dock: not again until the pointer went elsewhere
    var which = Which(), size = "medium", delay = 0.25

    init(_ pictures: Pictures) {
        self.pictures = pictures
        icon.frame = NSRect(x: 0, y: 0, width: 18, height: 18)
        panel.glass.addSubview(grid)
        panel.glass.addSubview(title)
        panel.glass.addSubview(icon)
    }

    var isOpen: Bool { panel.isVisible }

    // --- when

    func rest(on spot: Spot?, side: Dock.Side) {
        waiting?.cancel()
        over = spot?.app.processIdentifier ?? 0
        guard let spot else {                              // (an open panel sees by itself that the pointer left)
            muted = 0
            if next { forget() }
            if !isOpen { hearClicks(false) }
            return
        }
        if over == muted { if next { forget() }; return }
        muted = 0
        hearClicks(true)                                   // a click before it is there means: not now
        self.side = side
        if isOpen, place == .dock, self.spot?.app.processIdentifier == spot.app.processIdentifier {
            leftAt = nil
            self.spot = spot
            if next { look(for: spot, .dock) }             // it was on a neighbour for a moment: that one's answer is not wanted
            return
        }
        forget()                                           // (nor that of an icon passed on the way here)
        next = true
        due = spot
        let job = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.open(spot, .dock) } }
        waiting = job
        DispatchQueue.main.asyncAfter(deadline: .now() + (isOpen ? 0.06 : delay), execute: job)
    }

    func row(on spot: Spot?) {
        guard let spot else {
            if coming == .row { forget() }                 // ⌘ was let go before its windows were known
            if isOpen, place == .row {
                let due = next ? due : nil                 // the pointer went on to an icon of the Dock meanwhile
                close()
                if let due { rest(on: due, side: side) }
            }
            return
        }
        waiting?.cancel()
        next = false
        open(spot, .row)
    }

    func close() {
        waiting?.cancel()
        forget()
        watcher?.invalidate(); watcher = nil
        hearClicks(false)
        guard isOpen else { return }
        panel.hide()
        cards += 1
        pictures.end()
        spot = nil
        windows = []
        grid.fill([], tall: 80, room: .zero) { _ in nil }
    }

    /// The answer that is on its way comes too late.
    private func forget() {
        ask += 1
        coming = nil
        next = false
    }

    private func open(_ spot: Spot, _ place: Place) {
        if place == .dock, !spot.frame.insetBy(dx: -6, dy: -40).contains(Screen.pointer) { return next = false }
        look(for: spot, place)
    }

    /// Its windows (of every copy of it that runs), then the panel.
    private func look(for spot: Spot, _ place: Place) {
        ask += 1
        coming = place
        next = next && place == .dock
        let now = ask, which = which
        let same = NSRunningApplication.runningApplications(withBundleIdentifier: spot.app.bundleIdentifier ?? "")
            .filter { $0.bundleURL == spot.app.bundleURL && !$0.isTerminated }
        let apps = same.isEmpty && !spot.app.isTerminated ? [spot.app] : same
        Windows.queue.async { [weak self] in
            let windows = Windows.of(apps, which)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.ask == now else { return }
                    windows.isEmpty ? self.close() : self.show(windows, spot, place)
                }
            }
        }
    }

    // --- what

    private func show(_ windows: [Window], _ spot: Spot, _ place: Place) {
        let first = !isOpen
        coming = nil
        next = false
        leftAt = nil
        self.spot = spot
        self.place = place
        self.windows = windows
        if first { pictures.begin() }
        let screen = Screen.with(CGPoint(x: spot.frame.midX, y: spot.frame.midY))
        let pad: CGFloat = 10, head: CGFloat = 26
        let upright = place == .dock && side != .bottom
        let below = max(100, screen.maxY - spot.frame.maxY - 60)
        let room = NSSize(width: upright ? min(420, screen.width * 0.4) : screen.width * 0.86,
                          height: upright ? screen.height * 0.8 : place == .row ? below - head - 2 * pad : screen.height * 0.5)
        cards += 1
        grid.fill(windows, tall: Grid.height(size), room: room) { pictures[$0] }
        for card in grid.cards { wire(card) }
        icon.image = spot.app.icon
        title.stringValue = spot.app.localizedName ?? ""
        let box = NSSize(width: max(grid.frame.width, 130) + 2 * pad, height: grid.frame.height + head + 2 * pad)
        icon.setFrameOrigin(NSPoint(x: pad + 6, y: box.height - pad - 19))
        title.frame = NSRect(x: pad + 30, y: box.height - pad - 19, width: box.width - 2 * pad - 36, height: 18)
        grid.setFrameOrigin(NSPoint(x: ((box.width - grid.frame.width) / 2).rounded(), y: pad))
        panel.show(Screen.flip(at(box, spot.frame, screen)))
        pictures.take(for: grid.cards) { [weak self, now = cards] in self?.cards == now }
        watch()
    }

    /// Beside the icon, whole on its screen.
    private func at(_ box: NSSize, _ icon: CGRect, _ screen: CGRect) -> CGRect {
        let gap: CGFloat = 10, edge: CGFloat = 8
        var x = icon.midX - box.width / 2, y = icon.midY - box.height / 2
        if place == .row { y = icon.maxY + 24 } else if side == .bottom { y = icon.minY - gap - box.height }
        else if side == .left { x = icon.maxX + gap } else { x = icon.minX - gap - box.width }
        x = min(max(x, screen.minX + edge), max(screen.minX + edge, screen.maxX - edge - box.width))
        y = min(max(y, screen.minY + edge), max(screen.minY + edge, screen.maxY - edge - box.height))
        return CGRect(x: x.rounded(), y: y.rounded(), width: box.width, height: box.height)
    }

    private func wire(_ card: Card) {
        let window = card.shows
        card.onClick = { [weak self] in
            let row = self?.place == .row
            self?.close()
            row ? DockPanel.goAfterCommand(window) : Windows.queue.async { Windows.go(to: window) }
        }
        card.onClose = { [weak self] in self?.change { Windows.close(window) } }
        card.onAway = { [weak self] in self?.change { Windows.putAway(window) } }
    }

    /// ⌘Tab goes to the app of its own row when ⌘ is let go: this window's turn is after that.
    private static func goAfterCommand(_ window: Window, _ tries: Int = 0) {
        let held = CGEventSource.flagsState(.combinedSessionState).contains(.maskCommand)
        if held, tries > 200 { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + (held ? 0.05 : 0.12)) {
            MainActor.assumeIsolated { held ? goAfterCommand(window, tries + 1) : Windows.queue.async { Windows.go(to: window) } }
        }
    }

    /// Close a window or put it away, then look again.
    private func change(_ act: @escaping () -> Bool) {
        guard let spot else { return }
        let place = place
        Windows.queue.async { [weak self] in
            _ = act()
            Thread.sleep(forTimeInterval: 0.35)            // (the window's own animation)
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.isOpen, self.place == place, !self.next,
                          self.spot?.app.processIdentifier == spot.app.processIdentifier else { return }
                    self.look(for: spot, place)
                }
            }
        }
    }

    // --- the pointer, while it is open

    private func watch() {
        guard watcher == nil else { return }
        leftAt = nil
        let timer = Timer(timeInterval: 0.08, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.look() } }
        timer.tolerance = 0.02
        RunLoop.main.add(timer, forMode: .common)
        watcher = timer
        hearClicks(true)
    }

    /// A click on the Dock or anywhere else, while a panel shows or is about to: it goes, until the pointer was elsewhere.
    private func hearClicks(_ on: Bool) {
        if !on {
            if let clicks { NSEvent.removeMonitor(clicks) }
            clicks = nil
        } else if clicks == nil {
            clicks = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown, .otherMouseDown]) { [weak self] _ in
                MainActor.assumeIsolated {
                    guard let self, !(self.isOpen && self.place == .row) else { return }
                    self.muted = self.over
                    self.close()
                }
            }
        }
    }

    /// It stays while the pointer is on the icon, on the panel, or on its way from one to the other.
    private func look() {
        if place == .row {                                 // (its end is told; this is in case that was missed)
            if !CGEventSource.flagsState(.combinedSessionState).contains(.maskCommand) { row(on: nil) }
            return
        }
        if next || coming == .row { leftAt = nil; return } // on its way to a neighbour: that one takes over, or closes this
        guard let spot else { return }
        let box = Screen.flip(panel.frame), at = Screen.pointer
        let icon = spot.frame
        let way: CGRect
        switch side {
        case .bottom: way = CGRect(x: icon.minX, y: box.maxY - 2, width: icon.width, height: max(0, icon.maxY - box.maxY) + 60)
        case .left: way = CGRect(x: icon.minX - 60, y: icon.minY, width: box.minX - icon.minX + 62, height: icon.height)
        case .right: way = CGRect(x: box.maxX - 2, y: icon.minY, width: icon.maxX - box.maxX + 62, height: icon.height)
        }
        if box.insetBy(dx: -6, dy: -6).contains(at) || way.contains(at) { leftAt = nil; return }
        if let leftAt { if Date().timeIntervalSince(leftAt) > 0.25 { close() } } else { leftAt = Date() }
    }
}
