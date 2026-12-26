// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// ⌥Tab: every window with its picture, the one used before already picked. The keys are Mint's (app.json); this only hears that
// they were pressed, takes the keyboard while it shows, and sees them let go.

import AppKit

@MainActor
final class Switcher: NSObject, NSWindowDelegate {
    private let panel = GlassPanel(keys: true, level: .screenSaver)
    private let grid = Grid()
    private let title = label("", size: 13, weight: .medium)
    private let pictures: Pictures
    private let recent: Recent
    private var all: [Window] = [], shown: [Window] = []
    private var picked = 0
    private var search = ""
    private var held: NSEvent.ModifierFlags = []      // the keys that keep it open ([]: it stays until one is picked)
    private var command = ""
    private var steps = 0                             // presses that came before the windows were known
    private var ask = 0
    private var opening = false
    private var timer: Timer?
    private var keys: Any?, clicks: Any?
    private var pointer = NSPoint.zero
    var which = Which(), size = "medium", stays = false

    init(_ pictures: Pictures, _ recent: Recent) {
        self.pictures = pictures
        self.recent = recent
        super.init()
        title.alignment = .center
        panel.glass.addSubview(grid)
        panel.glass.addSubview(title)
        panel.delegate = self
    }

    var isOpen: Bool { panel.isVisible || opening }

    private static func flags(_ keys: String) -> NSEvent.ModifierFlags {
        var flags: NSEvent.ModifierFlags = []
        for part in keys.split(separator: "+") {
            switch part {
            case "option", "opt", "alt": flags.insert(.option)
            case "cmd", "command": flags.insert(.command)
            case "ctrl", "control": flags.insert(.control)
            default: break                            // (⇧ goes backwards)
            }
        }
        return flags
    }

    private static var down: NSEvent.ModifierFlags {
        let now = CGEventSource.flagsState(.combinedSessionState)
        var flags: NSEvent.ModifierFlags = []
        if now.contains(.maskAlternate) { flags.insert(.option) }
        if now.contains(.maskCommand) { flags.insert(.command) }
        if now.contains(.maskControl) { flags.insert(.control) }
        return flags
    }

    // --- opening it

    /// The shortcut was pressed (again: the next window), or it was asked for by voice.
    func press(_ command: String, keys: String) {
        if isOpen, command == self.command { opening ? (steps += 1) : step(1); return }
        if isOpen { close() }
        self.command = command
        held = stays ? [] : Switcher.flags(keys)
        steps = keys.isEmpty ? 0 : 1
        opening = true
        search = ""
        ask += 1
        let now = ask, which = which
        let front = NSWorkspace.shared.frontmostApplication
        let apps = command == "switch_app" ? [front].compactMap { $0 } : Windows.apps()
        Windows.queue.async { [weak self] in
            let windows = Windows.of(apps, which)
            let first = windows.first { $0.visible && $0.app.processIdentifier == front?.processIdentifier }?.id ?? 0
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.ask == now else { return }
                    self.recent.note(first)
                    let sorted = self.recent.sort(windows)
                    // With no window of its own in front (the desktop, one that is put away), the first is already the one to go to.
                    if self.steps > 0, sorted.first?.id != first { self.steps -= 1 }
                    self.arrived(sorted)
                }
            }
        }
    }

    private func arrived(_ windows: [Window]) {
        opening = false
        all = windows
        shown = windows
        guard !windows.isEmpty else { return }
        picked = steps % windows.count
        if !held.isEmpty, Switcher.down.isDisjoint(with: held) { return go() }      // a quick press: straight there
        pictures.begin()
        draw()
        panel.makeKey()
        self.keys = NSEvent.addLocalMonitorForEvents(matching: [.keyDown, .flagsChanged]) { [weak self] event in
            MainActor.assumeIsolated { self?.key(event) ?? false } ? nil : event
        }
        clicks = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in
            MainActor.assumeIsolated { self?.close() }                 // (a click elsewhere, also when it never got the keyboard)
        }
        guard !held.isEmpty else { return }
        let timer = Timer(timeInterval: 0.05, repeats: true) { [weak self] _ in      // (letting go is not always told)
            MainActor.assumeIsolated { self?.letGo() }
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    func close() {
        ask += 1
        opening = false
        timer?.invalidate(); timer = nil
        if let keys { NSEvent.removeMonitor(keys) }
        keys = nil
        if let clicks { NSEvent.removeMonitor(clicks) }
        clicks = nil
        guard panel.isVisible else { return }
        panel.hide()
        pictures.end()
        all = []; shown = []
        grid.fill([], tall: 80, room: .zero) { _ in nil }
    }

    private func letGo() {
        if panel.isVisible, !held.isEmpty, Switcher.down.isDisjoint(with: held) { go() }
    }

    private func go() {
        let window = shown.indices.contains(picked) ? shown[picked] : nil
        close()
        guard let window else { return }
        recent.note(window.id)
        Windows.queue.async { Windows.go(to: window) }
    }

    // --- what it shows

    private func draw() {
        pointer = NSEvent.mouseLocation              // (cards are made anew under it: only a move picks one)
        let screen = Screen.with(Screen.pointer)
        let pad: CGFloat = 14, foot: CGFloat = 28
        grid.fill(shown, tall: Grid.height(size), room: NSSize(width: screen.width * 0.82, height: screen.height * 0.74)) { pictures[$0] }
        for (n, card) in grid.cards.enumerated() {
            let window = card.shows
            card.onClick = { [weak self] in self?.picked = n; self?.go() }
            card.onEnter = { [weak self] in           // (not the card that happened to open under a pointer at rest)
                guard let self, NSEvent.mouseLocation != self.pointer else { return }
                self.pick(n)
            }
            card.onClose = { [weak self] in self?.change(window) { Windows.close(window) } }
            card.onAway = { [weak self] in self?.change(window) { Windows.putAway(window) } }
        }
        let box = CGSize(width: max(grid.frame.width, 260) + 2 * pad, height: max(grid.frame.height, 60) + foot + 2 * pad)
        grid.setFrameOrigin(NSPoint(x: ((box.width - grid.frame.width) / 2).rounded(), y: foot + pad))
        title.frame = NSRect(x: pad, y: pad - 4, width: box.width - 2 * pad, height: 18)
        panel.show(Screen.flip(CGRect(x: (screen.midX - box.width / 2).rounded(), y: (screen.midY - box.height / 2).rounded(),
                                      width: box.width, height: box.height)))
        pick(min(picked, max(0, grid.cards.count - 1)))
        pictures.take(for: grid.cards) { [weak self, now = ask] in self?.ask == now }
    }

    private func pick(_ n: Int) {
        picked = n
        for (k, card) in grid.cards.enumerated() { card.picked = k == n }
        let window = grid.cards.indices.contains(n) ? grid.cards[n].shows : nil
        let words = window.map { window in
            let app = window.app.localizedName ?? ""
            return window.title.isEmpty || window.title == app ? app : "\(app)  ·  \(window.title)"
        }
        title.stringValue = search.isEmpty ? words ?? "" : "“\(search)”  \(words ?? "No window with that name")"
        title.textColor = search.isEmpty ? Look.soft : Look.mint
    }

    private func step(_ by: Int) {
        let count = grid.cards.count
        if count > 0 { pick(((picked + by) % count + count) % count) }
    }

    /// Close a window or put it away: its card goes, or it is drawn again.
    private func change(_ window: Window, _ act: @escaping () -> Bool) {
        let now = ask, which = which, apps = [window.app]
        Windows.queue.async { [weak self] in
            _ = act()
            Thread.sleep(forTimeInterval: 0.35)
            let left = Dictionary(Windows.of(apps, which).map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.ask == now else { return }
                    self.all = self.all.compactMap { $0.app.processIdentifier == window.app.processIdentifier ? left[$0.id] : $0 }
                    self.all.isEmpty ? self.close() : self.filter()
                }
            }
        }
    }

    private func filter() {
        let words = search.lowercased().split(separator: " ")
        shown = all.filter { window in
            let name = "\(window.app.localizedName ?? "") \(window.title)".lowercased()
            return words.allSatisfy { name.contains($0) }
        }
        draw()
    }

    // --- the keyboard, while it shows

    /// -> it was for this panel.
    private func key(_ event: NSEvent) -> Bool {
        if event.type == .flagsChanged { letGo(); return true }
        switch event.keyCode {
        case 53: close()
        case 36, 76: go()
        case 48, 50: step(event.modifierFlags.contains(.shift) ? -1 : 1)
        case 123: step(-1)
        case 124: step(1)
        case 125: pick(grid.beside(picked, down: true))
        case 126: pick(grid.beside(picked, down: false))
        case 51:
            guard !search.isEmpty else { return true }
            search.removeLast()
            picked = 0
            filter()
        default:
            guard let typed = event.characters(byApplyingModifiers: event.modifierFlags.intersection(.shift)),
                  typed.unicodeScalars.allSatisfy({ $0.value >= 32 && !(0xF700...0xF8FF).contains($0.value) }), !typed.isEmpty,
                  search.count < 40 else { return true }
            search += typed
            picked = 0
            filter()
        }
        return true
    }

    /// A click somewhere else.
    func windowDidResignKey(_ notification: Notification) { if panel.isVisible { close() } }
}

/// Which windows were used last. Noted when an app comes to the front and when it leaves it; no list is asked for on a timer.
@MainActor
final class Recent: NSObject {
    private var ids: [CGWindowID] = []
    /// The user went from this window to another app.
    var onLeave: ((CGWindowID) -> Void)?

    override init() {
        super.init()
        let center = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.didActivateApplicationNotification, NSWorkspace.didDeactivateApplicationNotification] {
            center.addObserver(self, selector: #selector(changed), name: name, object: nil)
        }
    }

    @objc private func changed(_ note: Notification) {
        guard let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication else { return }
        let came = note.name == NSWorkspace.didActivateApplicationNotification, pid = app.processIdentifier
        let now = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
        Windows.queue.async { [weak self] in
            let id = Windows.front(of: pid), front = came || now == pid ? id : Windows.front(of: now)
            DispatchQueue.main.async { 
                MainActor.assumeIsolated {
                    self?.note(id, front: front)
                    if !came { self?.onLeave?(id) }
                }
            }
        }
    }

    /// This window is in use, or was until a moment ago: then `front` is the one that is now. (macOS tells of the app that is
    /// left and the one that comes in either order: right after `front` if that is noted already, else first until it is.)
    func note(_ id: CGWindowID, front: CGWindowID = 0) {
        guard id != 0 else { return }
        ids.removeAll { $0 == id }
        ids.insert(id, at: front != 0 && front != id && ids.first == front ? 1 : 0)
        if ids.count > 200 { ids.removeLast(ids.count - 200) }
    }

    /// The ones used last first; the others keep their order after them.
    func sort(_ windows: [Window]) -> [Window] {
        let place = Dictionary(ids.enumerated().map { ($1, $0) }, uniquingKeysWith: { first, _ in first })
        return windows.enumerated().sorted {
            (place[$0.element.id] ?? 1000, $0.offset) < (place[$1.element.id] ?? 1000, $1.offset)
        }.map(\.element)
    }
}
