// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window's program: what it knows, and how it talks with the small one that plays.

import AppKit
import SwiftUI
import UniformTypeIdentifiers

/// Keys that are only played with don't make macOS beep, and ⌘Z takes back what was changed on the keyboard, or in the name while it is written.
final class Pane: NSWindow {
    var back: () -> Void = {}, canGoBack: () -> Bool = { false }
    private var isWriting: Bool { firstResponder is NSText }
    @objc func undo(_ sender: Any?) { if isWriting { firstResponder?.undoManager?.undo() } else { back() } }
    override func validateMenuItem(_ item: NSMenuItem) -> Bool {
        guard item.action == #selector(undo(_:)) else { return super.validateMenuItem(item) }
        return isWriting ? firstResponder?.undoManager?.canUndo == true : canGoBack()
    }
    override func noResponder(for event: Selector) { if event != #selector(keyDown(with:)) { super.noResponder(for: event) } }
}

@MainActor
final class Room: NSObject, ObservableObject, NSWindowDelegate, NSApplicationDelegate {
    enum Tab: String, CaseIterable { case shelf = "Keyboards", build = "Build", keys = "Keys" }

    @Published private(set) var state = State()
    @Published private(set) var quiet = ""
    @Published var tab = Tab.shelf { didSet { wrote(); drawing.letGo(); draw() } }
    @Published var chosen = 36 { didSet { draw() } }
    /// A key is down. Of its own, because it changes with each key and only two drawings look at it.
    let finger = Kept(false)
    var isDown: Bool { finger.it }
    @Published private(set) var trouble: String?
    @Published private(set) var isGood = false
    let folder: URL
    let drawing = BoardView()
    private(set) var window: NSWindow?
    private var hiding: DispatchWorkItem?, back: [State] = [], slid = 0.0, sliding: String?, turn = 0, gone: Set<String> = []
    /// What is said to the other program (the checks listen here).
    var say: ([String: Any]) -> Void = { Line.say($0) }

    init(_ folder: URL) {
        self.folder = folder
        super.init()
        drawing.pressed = { [weak self] code, down in self?.stopWriting(); self?.touched(down); self?.say(["key": code, "down": down]) }
        drawing.picked = { [weak self] code in if self?.tab == .keys { self?.chosen = code } }
    }

    nonisolated static func run(_ folder: URL) -> Never {
        MainActor.assumeIsolated {
            let application = NSApplication.shared, room = Room(folder)
            application.delegate = room
            room.menus()
            Line.listen({ room.heard($0) }, gone: { room.tidy(); exit(0) })
            application.run()
        }
        exit(0)
    }

    func heard(_ said: [String: Any]) {
        if let new = State(said: said["state"]) {
            turn = said["turn"] as? Int ?? turn
            if new.board != state.board { back = back.map { old in var old = old; if old.find(new.board) != nil { old.board = new.board }; return old } }        // (chosen by voice or a shortcut: ⌘Z leaves that)
            state = new
            draw()
            if window == nil { show() }
        }
        if let words = said["quiet"] as? String, words != quiet { quiet = words }
        if let code = said["key"] as? Int, let down = said["down"] as? Bool {
            drawing.press(code, down)
            touched(down)
            if code == 57, down { DispatchQueue.main.asyncAfter(deadline: .now() + 0.09) { [weak self] in self?.touched(false) } }                  // (Caps Lock doesn't say when it comes up)
        }
        if said["show"] as? Bool == true { show() }
    }

    private func touched(_ down: Bool) { if finger.it != down { finger.it = down } }
    /// A click anywhere ends the writing of a name, so that ⌘Z is for the keyboard again.
    private func stopWriting() { if let window, window.firstResponder is NSText { window.makeFirstResponder(nil) } }

    /// Everything the window changes goes through here.
    /// `slides`: which slider is being dragged, or which name written: that is one change to take back and not fifty.
    func edit(slides: String? = nil, byChance: Bool = false, writes: Bool = false, _ how: (inout State) -> Void) {
        if !writes { stopWriting(); wrote() }
        let before = state
        how(&state)
        // whatever somebody changes on a keyboard that chance made is theirs, and stays
        if !byChance, state.board == before.board, state.now.about == Self.chance, state.now != before.now || state.paint != before.paint { state.change { $0.about = "Built by you" } }
        guard state != before else { return }
        gone.formUnion(before.files.subtracting(state.files))
        var same = before
        (same.level, same.silent) = (state.level, state.silent)
        let now = ProcessInfo.processInfo.systemUptime
        if same != state, slides == nil || slides != sliding || !writes && now - slid > 0.8 { back = Array((back + [before]).suffix(50)) }
        (slid, sliding) = (now, slides)
        draw()
        tell()
    }
    private func tell() { say(["state": state.said, "turn": turn]) }
    /// One change back. How loud it is and whether it sounds stay as they are.
    func undo() {
        wrote()
        var found: State?
        while found == nil, var old = back.popLast() {
            (old.level, old.silent) = (state.level, state.silent)
            if old != state { found = old }
        }
        guard let old = found else { return }
        gone.formUnion(state.files.subtracting(old.files))
        state = old
        sliding = nil
        draw()
        tell()
        say(["demo": true])
    }
    /// The files that no keyboard and no key uses any more go when the window closes: until then they can come back.
    func tidy() {
        wrote()
        for file in gone.subtracting(state.files) { try? FileManager.default.removeItem(at: folder.appendingPathComponent(file)) }
        gone = []
    }
    func choose(_ id: String) {
        edit { $0.board = id; $0.silent = false }
        say(["demo": true])
    }
    func step(_ by: Int) {
        edit { $0.next(by: by); $0.silent = false }
        say(["demo": true])
    }
    func own(_ code: Int, slides: String? = nil, _ how: (inout Own) -> Void) {
        edit(slides: slides) { state in
            var one = state.keys["\(code)"] ?? Own()
            how(&one)
            state.keys["\(code)"] = one.isPlain ? nil : one
        }
    }
    /// The chosen key, once, so that a change is heard: by the program that plays, as soon as it has the new sound.
    func ring() { say(["ring": chosen]) }
    func draw() {
        drawing.show(state.paint, chosen: tab == .keys ? chosen : nil, special: Set(state.keys.keys.compactMap(Int.init)), dim: state.silent)
    }
    func complain(_ words: String, isGood: Bool = false) {
        hiding?.cancel()
        (trouble, self.isGood) = (words, isGood)
        let job = DispatchWorkItem { [weak self] in self?.trouble = nil }
        hiding = job
        DispatchQueue.main.asyncAfter(deadline: .now() + 7, execute: job)
    }

    // --- files

    func addPack(_ urls: [URL]) {
        let packs = folder.appendingPathComponent("packs")
        for url in urls.prefix(5) {
            Task {
                let made = await Task.detached { () -> Result<Board, Error> in Result { try Pack.take(url, into: packs) } }.value
                switch made {
                case .success(let board):
                    edit { state in
                        var board = board
                        board.name = State.free(board.name, state.own.map(\.name))
                        state.own.insert(board, at: 0)
                        (state.board, state.silent) = (board.id, false)
                    }
                    tab = .shelf
                    say(["demo": true])
                case .failure(let error): complain((error as? Trouble)?.words ?? "That sound pack can't be read.")
                }
            }
        }
    }
    func pickPack() {
        let panel = NSOpenPanel()
        (panel.canChooseDirectories, panel.allowsMultipleSelection, panel.allowedContentTypes, panel.prompt) = (true, true, [.zip, .folder], "Add")
        panel.message = "A sound pack for keyboards: a .zip or a folder, such as those made for Mechvibes."
        if let window { panel.beginSheetModal(for: window) { [weak self] in if $0 == .OK { self?.addPack(panel.urls) } } }
    }
    func pickSound() {
        let panel = NSOpenPanel()
        (panel.allowedContentTypes, panel.prompt, panel.message) = ([.audio], "Use", "A short sound for this key. Its first four seconds are used.")
        if let window { panel.beginSheetModal(for: window) { [weak self] in if $0 == .OK, let url = panel.url { self?.useSound(url) } } }
    }
    func useSound(_ url: URL) {
        let sounds = folder.appendingPathComponent("sounds"), name = UUID().uuidString.prefix(8).lowercased() + "." + url.pathExtension.lowercased(), size = (try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0
        guard size < 60_000_000, Pack.sound(url, most: 0.2) != nil else { return complain(size < 60_000_000 ? "“\(url.lastPathComponent)” can't be played." : "“\(url.lastPathComponent)” is too big. A short sound is enough.") }
        do {
            try FileManager.default.createDirectory(at: sounds, withIntermediateDirectories: true)
            try FileManager.default.copyItem(at: url, to: sounds.appendingPathComponent(name))
        } catch { return complain("“\(url.lastPathComponent)” couldn't be copied.") }
        own(chosen) { $0.sound = "file:\(name)"; $0.title = String(url.deletingPathExtension().lastPathComponent.prefix(40)) }
        ring()
    }
    func remove(_ id: String) {
        wrote()
        guard let name = state.find(id)?.name else { return }
        edit { $0.remove(id) }
        complain("\(name) is gone. ⌘Z brings it back.", isGood: true)
    }
    /// One by chance. The last surprise, if nothing was changed on it, makes room for the next (unless a key sounds like it).
    func surprise() {
        wrote()
        let parts = Parts.any(), tone = Double(Int.random(in: -6...6)) / 10, look = Paint.all.randomElement()!.id
        if state.now.about == Self.chance, !state.keys.values.contains(where: { $0.board == state.board }) { edit(byChance: true) { state in state.looks[state.board] = nil; state.change { (board: inout Board) in (board.parts, board.tone, board.look) = (parts, tone, look) } }; say(["demo": true]) } else { build(parts, tone: tone, about: Self.chance) }
    }
    static let chance = "Put together by chance"
    /// The keyboard whose name is being written, what it was called before, and whether the field is empty now.
    private var writing: (id: String, before: String, isEmpty: Bool)?
    /// The name as it is written, letter by letter.
    func rename(_ words: String) {
        guard state.now.isOwn else { return }
        if writing?.id != state.board { wrote(); writing = (state.board, state.now.name, false) }
        let name = String(words.trimmingCharacters(in: .whitespacesAndNewlines).prefix(40))
        writing?.isEmpty = name.isEmpty
        if !name.isEmpty { call(state.board, name) }
    }
    private func call(_ id: String, _ name: String, isTheirs: Bool = false) {
        edit(slides: "name \(id)", byChance: true, writes: true) { state in
            guard let n = state.own.firstIndex(where: { $0.id == id }) else { return }
            state.own[n].name = name
            if isTheirs, state.own[n].about == Self.chance { state.own[n].about = "Built by you" }      // (a name makes it theirs, once it is written)
        }
    }
    /// The name is written: an empty field brings the old one back, and one that another keyboard has gets a number.
    func wrote() {
        guard let (id, before, isEmpty) = writing else { return }
        writing = nil
        if let now = state.find(id)?.name {
            if isEmpty || now == before { call(id, before) } else { call(id, State.free(now, state.own.filter { $0.id != id }.map(\.name)), isTheirs: true) }
        }
        sliding = nil
    }
    /// A new keyboard of your own, from good parts, or by chance.
    func build(_ parts: Parts = Parts(), tone: Double = 0, about: String = "Built by you") {
        edit { state in
            let board = Board(Board.fresh(), State.free(parts == Parts() ? "My keyboard" : "Surprise", state.own.map(\.name)), about, Paint.all.randomElement()!.id, parts, tone: tone)
            state.own.insert(board, at: 0)
            state.board = board.id
        }
        say(["demo": true])
    }
    /// Dropped on the window: a sound goes to the chosen key when keys are shown, everything else is a pack.
    func dropped(_ urls: [URL]) {
        if let sound = urls.first, Pack.kinds.contains(sound.pathExtension.lowercased()) {
            tab = .keys
            useSound(sound)
        } else { addPack(urls) }
    }

    // --- the window

    func show() {
        make()
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
    func make() {
        guard window == nil else { return }
        let size = CGSize(width: RoomView.size.width, height: RoomView.height(on: NSScreen.main?.visibleFrame.height))
        let made = Pane(contentRect: NSRect(origin: .zero, size: size), styleMask: [.titled, .closable, .miniaturizable, .fullSizeContentView], backing: .buffered, defer: true)
        made.title = "Mint Keyboard"
        made.titleVisibility = .hidden
        made.titlebarAppearsTransparent = true
        made.toolbar = NSToolbar()                              // (empty: it puts the three buttons in the middle of the bar)
        made.toolbarStyle = .unified
        made.titlebarSeparatorStyle = .none
        made.appearance = NSAppearance(named: .darkAqua)
        made.backgroundColor = NSColor(srgbRed: 0.072, green: 0.086, blue: 0.086, alpha: 1)
        made.isReleasedWhenClosed = false
        made.isMovableByWindowBackground = true
        made.delegate = self
        (made.back, made.canGoBack) = ({ [weak self] in self?.undo() }, { [weak self] in self?.back.isEmpty == false })
        let host = NSHostingView(rootView: RoomView(room: self, height: size.height).environment(\.colorScheme, .dark))
        host.safeAreaRegions = []
        host.sizingOptions = []
        made.contentView = host
        window = made
        NSApp.applicationIconImage = Self.icon
        draw()
        made.center()
    }
    func windowWillClose(_ notification: Notification) { NSApp.terminate(nil) }
    func applicationWillTerminate(_ notification: Notification) { tidy() }
    func windowDidResignKey(_ notification: Notification) { drawing.letGo(); touched(false) }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool { window?.makeKeyAndOrderFront(nil); return true }

    private func menus() {
        let bar = NSMenu()
        func menu(_ title: String, _ items: [(String, Selector, String)]) {
            let item = NSMenuItem(), menu = NSMenu(title: title)
            for (title, action, key) in items { menu.addItem(withTitle: title, action: action, keyEquivalent: key) }
            item.submenu = menu
            bar.addItem(item)
        }
        menu("Mint Keyboard", [("Hide Mint Keyboard", #selector(NSApplication.hide(_:)), "h"), ("Close Mint Keyboard", #selector(NSApplication.terminate(_:)), "q")])
        menu("Edit", [("Undo", #selector(Pane.undo(_:)), "z"), ("Cut", #selector(NSText.cut(_:)), "x"), ("Copy", #selector(NSText.copy(_:)), "c"), ("Paste", #selector(NSText.paste(_:)), "v"), ("Select All", #selector(NSText.selectAll(_:)), "a")])
        menu("Window", [("Close", #selector(NSWindow.performClose(_:)), "w"), ("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m")])
        NSApp.mainMenu = bar
    }

    /// A keycap with a wave on it, for the Dock while the window is open.
    static let icon: NSImage = NSImage(size: NSSize(width: 512, height: 512), flipped: true) { _ in
        let back = NSBezierPath(roundedRect: NSRect(x: 50, y: 50, width: 412, height: 412), xRadius: 92, yRadius: 92)
        NSGradient(starting: NSColor(srgbRed: 0.56, green: 0.49, blue: 0.95, alpha: 1), ending: NSColor(srgbRed: 0.33, green: 0.27, blue: 0.72, alpha: 1))?.draw(in: back, angle: 90)
        NSColor(srgbRed: 0.78, green: 0.75, blue: 0.93, alpha: 1).setFill()
        NSBezierPath(roundedRect: NSRect(x: 126, y: 130, width: 260, height: 262), xRadius: 50, yRadius: 50).fill()
        NSGradient(starting: .white, ending: NSColor(white: 0.93, alpha: 1))?.draw(in: NSBezierPath(roundedRect: NSRect(x: 148, y: 136, width: 216, height: 206), xRadius: 42, yRadius: 42), angle: 90)
        NSColor(srgbRed: 0.40, green: 0.33, blue: 0.80, alpha: 1).setFill()
        for (n, high) in [44.0, 96, 132, 76, 36].enumerated() { NSBezierPath(roundedRect: NSRect(x: 185 + Double(n) * 31, y: 239 - high / 2, width: 17, height: high), xRadius: 8.5, yRadius: 8.5).fill() }
        return true
    }
}
