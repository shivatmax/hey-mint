// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window: a MacBook to click on, what the chosen place does beside it, and below it what your fingers do right now.

import AppKit
import UniformTypeIdentifiers

/// ⌘X ⌘C ⌘V ⌘A ⌘Z and ⌘W, which come from a menu bar that this app doesn't have.
private final class Pane: NSWindow {
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        let held = event.modifierFlags.intersection([.command, .shift, .option, .control]), key = event.charactersIgnoringModifiers?.lowercased() ?? ""
        if held == .command, key == "w" { performClose(nil); return true }
        if firstResponder is NSText {
            if held == [.command, .shift], key == "z", NSApp.sendAction(Selector(("redo:")), to: nil, from: self) { return true }
            let edits: [String: Selector] = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)),
                                             "a": #selector(NSText.selectAll(_:)), "z": Selector(("undo:"))]
            if held == .command, let edit = edits[key] {
                if NSApp.sendAction(edit, to: firstResponder, from: self) || NSApp.sendAction(edit, to: nil, from: self) { return true }
            }
        }
        return super.performKeyEquivalent(with: event)
    }
}
private final class Page: NSView { override var isFlipped: Bool { true } }

/// A soft button, as wide as its words, that knows what to do.
private final class Soft: NSButton {
    private var job: (() -> Void)?, main = false
    static func make(_ title: String, main: Bool = false, for what: String = "", _ job: @escaping () -> Void) -> Soft {
        let button = Soft(title: "", target: nil, action: #selector(go))
        (button.target, button.job, button.main) = (button, job, main)
        button.isBordered = false
        button.wantsLayer = true
        button.layer?.cornerRadius = 14
        button.setAccessibilityLabel(what.isEmpty ? title : "\(title), \(what)")
        button.identifier = NSUserInterfaceItemIdentifier(title + what)
        let color = main ? NSColor(srgbRed: 0.02, green: 0.13, blue: 0.09, alpha: 1) : Look.ink
        button.attributedTitle = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 12.5, weight: .medium), .foregroundColor: color])
        button.setFrameSize(NSSize(width: ceil(button.attributedTitle.size().width) + 28, height: 28))
        button.addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect], owner: button))
        button.paint(false)
        return button
    }
    private func paint(_ over: Bool) {
        layer?.backgroundColor = (main ? Look.mint.withAlphaComponent(over ? 1 : 0.88) : NSColor.white.withAlphaComponent(over ? 0.18 : 0.10)).cgColor
    }
    override func mouseEntered(with event: NSEvent) { paint(true) }
    override func mouseExited(with event: NSEvent) { paint(false) }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 14, yRadius: 14).fill() }
    @objc private func go() { job?() }
}

@MainActor
final class Window: NSObject, NSWindowDelegate, NSTextFieldDelegate {
    private static let wide: CGFloat = 836, high: CGFloat = 616, side = NSRect(x: 516, y: 62, width: 296, height: 474)
    private unowned let app: Touch
    private var window: NSWindow?
    private var drawing: Drawing?
    private let page = Page()
    private var card = Page(), y: CGFloat = 0
    private var place = Place.right
    private var live = label("", size: 13, color: Look.soft)
    private var recording: (place: Place, way: Way)?, monitor: Any?
    private var typing: [NSTextField: (place: Place, way: Way, hint: NSTextField)] = [:]
    private var shortcuts: [String]?, asking = false, unsaid = false
    private var listed: [Deed.Browser] = []         // the browsers in the menus
    private var bumpTimer: Timer?, left = 0
    private var filling = false

    init(_ app: Touch) { self.app = app }
    var isOpen: Bool { window != nil }
    var records: Bool { recording != nil }
    var content: NSView? { window?.contentView }

    func show() {
        prepare()
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
    /// All of it, but not on the screen yet.
    func prepare() {
        if window == nil {
            let made = Pane(contentRect: NSRect(x: 0, y: 0, width: Self.wide, height: Self.high), styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: true)
            made.title = "Mint Touch"
            made.titleVisibility = .hidden
            made.titlebarAppearsTransparent = true
            made.appearance = NSAppearance(named: .darkAqua)
            made.backgroundColor = NSColor(srgbRed: 0.075, green: 0.09, blue: 0.09, alpha: 1)
            made.isReleasedWhenClosed = false
            made.isMovableByWindowBackground = true
            made.autorecalculatesKeyViewLoop = true
            made.delegate = self
            shortcuts = nil
            window = made
            app.settle()                            // (now it knows the trackpad's size)
            build()
            made.contentView = page
            made.center()
        }
        refresh()
    }

    func windowWillClose(_ notification: Notification) {
        record(nil)
        window?.makeFirstResponder(nil)             // (a page that is being typed is finished)
        noBumps()
        page.subviews.forEach { $0.removeFromSuperview() }
        (window, drawing) = (nil, nil)
        typing = [:]
        app.trying = false
        app.leaveLesson()
    }
    /// Back from Apple's Shortcuts, perhaps with a new one.
    func windowDidBecomeKey(_ notification: Notification) { if shortcuts != nil { ask() } }
    func windowDidResignKey(_ notification: Notification) { if recording != nil { record(nil); refresh() } }

    func choose(_ place: Place) {
        guard app.lesson == nil else { return }
        record(nil)
        self.place = place
        refresh()
    }

    private func build() {
        page.frame = NSRect(x: 0, y: 0, width: Self.wide, height: Self.high)
        let title = label("Mint Touch", size: 20, weight: .semibold), line = label("Click a place, choose what it does, and try it right here.", size: 13, color: Look.soft)
        title.sizeToFit()
        title.setFrameOrigin(NSPoint(x: 80, y: 17))
        line.frame = NSRect(x: 80 + title.frame.width + 14, y: 23, width: 420, height: 18)
        let drawing = Drawing(app.sheet) { [weak self] in self?.choose($0) }
        drawing.setFrameOrigin(NSPoint(x: 28, y: 87))
        self.drawing = drawing
        live = label("", size: 13, color: Look.soft)
        live.frame = NSRect(x: 30, y: 566, width: 500, height: 18)
        let only = NSButton(checkboxWithTitle: "Only show it, do nothing", target: self, action: #selector(only(_:)))
        only.state = app.trying ? .on : .off
        only.sizeToFit()
        only.setFrameOrigin(NSPoint(x: Self.wide - 26 - only.frame.width, y: 564))
        [title, line, drawing, live, only].forEach(page.addSubview)
    }
    @objc private func only(_ box: NSButton) { app.trying = box.state == .on }

    // --- live

    func touches(_ fingers: [Finger], _ sheet: Pad.Sheet) { drawing?.fingers(fingers, sheet) }
    func happened(_ words: String, at place: Place? = nil) {
        guard isOpen, app.lesson == nil else { return }
        live.stringValue = words
        live.textColor = Look.ink
        if let place { drawing?.light(place) }
    }
    private func hint() -> String {
        if let lesson = app.lesson { return lesson.tapped ? "That was a tap on the frame. Leave the frame alone for now." : "" }
        if !app.trusted { return "Mint needs Accessibility: its page in Settings shows the way." }
        if !app.padIsOn { return "The trackpad is switched off on Mint Touch's page in Settings." }
        return app.hasPad ? Self.howTo(rests: app.rests, tick: app.ticks, pill: app.shows) : "No trackpad found."
    }
    nonisolated static func howTo(rests: Bool, tick: Bool, pill: Bool) -> String {
        guard rests else { return "Slide a finger along an edge of your trackpad to try it." }
        return "Rest a finger on an edge of your trackpad" + (tick ? ", feel the tick, then slide." : pill ? " until the screen says so, then slide." : " for a moment, then slide.")
    }

    // --- the card at the side

    func refresh() {
        guard isOpen, !filling else { return }
        filling = true
        defer { filling = false }
        for (field, spot) in typing where field.currentEditor() != nil { typed(field, spot.place, spot.way) }        // what is being typed stays
        let marked = (window?.firstResponder as? NSTextView)?.selectedRange()
        let focus = ((window?.firstResponder as? NSTextView)?.delegate as? NSView ?? window?.firstResponder as? NSView)?.identifier
        typing = [:]
        card.removeFromSuperview()
        card = Page(frame: Self.side)
        card.wantsLayer = true
        card.layer?.cornerRadius = 18
        card.layer?.cornerCurve = .continuous
        card.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.05).cgColor
        y = 18
        if let lesson = app.lesson { teaching(lesson) } else { chosen() }
        page.addSubview(card)
        live.stringValue = hint()
        live.textColor = Look.soft
        light()
        if let focus, let same = Self.find(focus, in: card) {
            window?.makeFirstResponder(same)
            if let marked, let field = same as? NSTextField, NSMaxRange(marked) <= field.stringValue.utf16.count { field.currentEditor()?.selectedRange = marked }
        }
    }
    /// The drawing as things are now.
    private func light() {
        let asleep = Set(Place.allCases.filter { $0.isFrame ? app.ear == nil || !app.knocksAreOn || !app.hasSensor : !app.padIsOn })
        var lit = place
        if case .tap(let now, _)? = app.lesson?.step { lit = now }
        drawing?.show(app.plan, chosen: lit, asleep: asleep)
    }
    private static func find(_ id: NSUserInterfaceItemIdentifier, in view: NSView) -> NSView? {
        view.identifier == id ? view : view.subviews.lazy.compactMap { find(id, in: $0) }.first
    }

    /// How far down the card goes, and how far it may.
    var depth: (is: CGFloat, may: CGFloat) { (card.subviews.map(\.frame.maxY).max() ?? 0, card.frame.height) }

    private var inner: CGFloat { Self.side.width - 36 }
    private func text(_ words: String, size: CGFloat = 13, weight: NSFont.Weight = .regular, color: NSColor = Look.soft, after: CGFloat = 12) {
        let line = label(words, size: size, weight: weight, color: color)
        line.maximumNumberOfLines = 0
        line.lineBreakMode = .byWordWrapping
        line.preferredMaxLayoutWidth = inner
        line.frame = NSRect(x: 18, y: y, width: inner, height: ceil(line.sizeThatFits(NSSize(width: inner, height: 2000)).height))
        card.addSubview(line)
        y += line.frame.height + after
    }
    private func buttons(_ all: [NSButton]) {
        var x: CGFloat = 18
        for button in all {
            if x > 18, x + button.frame.width > 20 + inner { x = 18; y += 34 }
            button.setFrameOrigin(NSPoint(x: x, y: y))
            card.addSubview(button)
            x += button.frame.width + 7
        }
        y += 28 + 14
    }

    private func chosen() {
        text(place.name, size: 17, weight: .semibold, color: Look.ink, after: 4)
        if place.isEdge {
            text((app.rests ? "Rest a finger on this edge for a moment, then slide " : "Put a finger on this edge and slide ") + (place.upright ? "up or down." : "left or right."), after: 16)
            text(Way.slide.name, size: 12, weight: .semibold, after: 6)
            glides()
            text(place == .bottom ? "Only a slide that begins on the edge counts. A thumb that goes on lying there does nothing." : "Only a slide that begins on the edge counts. Pointing and scrolling stay as they are.", size: 12)
            return
        }
        if place.isCorner {
            text("Tap this corner twice, lightly, without pressing down.", after: 16)
            row(.twice)
            text("A single tap here still clicks, a moment later than usual.", size: 12)
            return
        }
        guard app.hasSensor else { return text("This Mac has no motion sensor, so it can't feel taps on its screen. MacBooks with an M2 or later have one.") }
        let off = app.ear != nil && !app.knocksAreOn
        text(off ? "Switched off on Mint Touch's page in Settings." : app.ear == nil ? "Tap the frame lightly with a fingertip, beside the picture. Never press on the screen itself." : "Tap the frame lightly, beside the picture.", after: 14)
        guard let score = app.score, app.ear != nil else {
            text("Your Mac feels these taps with its motion sensor. It has to learn yours first: eight on each side, about a minute.", after: 14)
            return buttons([Soft.make("Teach it my taps", main: true) { [weak self] in self?.teach(more: false) }])
        }
        row(.twice)
        row(.once)
        let share = Double(score.right) / Double(max(1, score.of))
        text("Tells \(score.right) of \(score.of) of your taps apart." + (share < 0.8 ? " They feel alike: tap further out, and start over." : ""), size: 12, color: share < 0.8 ? .systemOrange : Look.soft, after: 10)
        buttons([Soft.make("Add taps") { [weak self] in self?.teach(more: true) }, Soft.make("Start over") { [weak self] in self?.teach(more: false) },
                 Soft.make("Forget") { [weak self] in self?.app.forgetTaps(); self?.refresh() }])
    }

    private func menu(_ id: String, _ words: String, _ selected: String, _ sections: [[(key: String, title: String, symbol: String)]], _ action: Selector) {
        let button = NSPopUpButton(frame: NSRect(x: 15, y: y, width: inner + 6, height: 28))
        button.identifier = NSUserInterfaceItemIdentifier(id)
        button.setAccessibilityLabel("\(place.name), \(words)")
        for (n, section) in sections.enumerated() {
            if n > 0 { button.menu?.addItem(.separator()) }
            for one in section {
                let item = NSMenuItem(title: one.title, action: nil, keyEquivalent: "")
                item.representedObject = one.key
                item.image = NSImage(systemSymbolName: one.symbol, accessibilityDescription: nil)
                button.menu?.addItem(item)
                if one.key == selected { button.select(item) }
            }
        }
        (button.target, button.action) = (self, action)
        card.addSubview(button)
        y += 28 + 10
    }

    private func glides() {
        let all = Glide.allCases.filter { $0 != .nothing }.map { (key: $0.rawValue, title: $0.title(upright: place.upright), symbol: $0.symbol) }
        menu("slide", "slide", app.plan.glide(place).rawValue, [[(key: "nothing", title: "Nothing", symbol: "minus")], all], #selector(glide(_:)))
    }
    @objc private func glide(_ button: NSPopUpButton) {
        guard let word = button.selectedItem?.representedObject as? String, let glide = Glide(rawValue: word) else { return }
        app.set(place, glide)
        refresh()
    }

    private func row(_ way: Way) {
        let deed = app.plan.deed(place, way)
        text(way.name, size: 12, weight: .semibold, after: 6)
        func item(_ kind: Deed.Kind) -> (key: String, title: String, symbol: String) { (kind.rawValue, kind.title, kind.symbol) }
        menu(way.rawValue, way.name.lowercased(), deed.kind.rawValue, [[item(.nothing)], Deed.Kind.asks.map(item), Deed.Kind.plain.map(item)], way == .once ? #selector(onceChosen(_:)) : #selector(twiceChosen(_:)))
        switch deed.kind {
        case .app, .file: which(deed.name.isEmpty ? "Not chosen yet" : deed.name, "Choose", way) { [weak self] in self?.pick(way, deed.kind) }
        case .keys:
            let now = recording.map { $0.place == place && $0.way == way } ?? false
            which(now ? "Press the keys now" : deed.name.isEmpty ? "No keys yet" : deed.name, now ? "Cancel" : "Record", way) { [weak self] in
                guard let self else { return }
                self.record(now ? nil : (self.place, way))
                self.refresh()
            }
        case .page:
            let field = NSTextField(string: deed.value)
            field.placeholderString = "example.com"
            field.identifier = NSUserInterfaceItemIdentifier("page.\(way.rawValue)")
            field.setAccessibilityLabel("\(place.name), \(way.name.lowercased()), web address")
            field.frame = NSRect(x: 18, y: y, width: inner, height: 24)
            field.delegate = self
            card.addSubview(field)
            y += 24 + 5
            chooseBrowser(way, deed)
            text("That is not a web address.", size: 11.5)
            guard let hint = card.subviews.last as? NSTextField else { break }
            typing[field] = (place, way, hint)
            say(field, hint)
        case .shortcut: chooseShortcut(way, deed)
        default: break
        }
        y += 6
    }
    private func which(_ words: String, _ button: String, _ way: Way, _ job: @escaping () -> Void) {
        let push = Soft.make(button, for: way.name.lowercased(), job), line = label(words, size: 13)
        push.setFrameOrigin(NSPoint(x: 18 + inner - push.frame.width, y: y))
        line.frame = NSRect(x: 20, y: y + 5, width: inner - push.frame.width - 12, height: 18)
        line.toolTip = words
        card.addSubview(line)
        card.addSubview(push)
        y += 28 + 8
    }

    @objc private func onceChosen(_ button: NSPopUpButton) { kind(button, .once) }
    @objc private func twiceChosen(_ button: NSPopUpButton) { kind(button, .twice) }
    private func kind(_ button: NSPopUpButton, _ way: Way) {
        guard let word = button.selectedItem?.representedObject as? String, let kind = Deed.Kind(rawValue: word) else { return }
        record(nil)
        if kind != app.plan.deed(place, way).kind { app.set(place, way, Deed(kind)) }
        if kind == .keys { record((place, way)) }
        refresh()
        if kind == .app || kind == .file, !app.plan.deed(place, way).isReady { pick(way, kind) }
        if kind == .page, let field = typing.keys.first(where: { typing[$0]?.way == way }) { window?.makeFirstResponder(field) }
    }

    private func pick(_ way: Way, _ kind: Deed.Kind) {
        guard let window else { return }
        let panel = NSOpenPanel(), place = place
        panel.canChooseDirectories = kind == .file
        if kind == .app {
            panel.directoryURL = URL(fileURLWithPath: "/Applications")
            panel.allowedContentTypes = [.applicationBundle]
        }
        panel.prompt = "Choose"
        panel.beginSheetModal(for: window) { [weak self] answer in
            guard answer == .OK, let url = panel.url, let self else { return }
            var name = FileManager.default.displayName(atPath: url.path)
            if kind == .app, name.hasSuffix(".app") { name.removeLast(4) }
            self.app.set(place, way, Deed(kind, url.path, name: name))
            self.refresh()
        }
    }

    private func chooseBrowser(_ way: Way, _ deed: Deed) {
        var all = Pages.browsers()
        if let one = deed.browser, !all.contains(where: { $0.id == one.id }) { all.append(one) }         // (gone, or none that is known: it stays to be seen)
        listed = all
        let usual = Pages.usual.map { "Usual browser (\($0.name))" } ?? "Usual browser"
        menu("browser.\(way.rawValue)", "\(way.name.lowercased()), which browser", deed.browser?.id ?? "", [[(key: "", title: usual, symbol: "globe")], all.map { (key: $0.id, title: "Only in \($0.name)", symbol: "globe") }], way == .once ? #selector(onceBrowser(_:)) : #selector(twiceBrowser(_:)))
        y -= 4
        guard let button = card.subviews.last as? NSPopUpButton else { return }
        for item in button.itemArray {
            guard let id = item.representedObject as? String, let one = all.first(where: { $0.id == id }) else { continue }
            if let place = Pages.place(one) {
                let icon = NSWorkspace.shared.icon(forFile: place.path)
                icon.size = NSSize(width: 16, height: 16)
                item.image = icon
            } else { item.title = "\(one.name) (removed)" }
        }
    }
    @objc private func onceBrowser(_ button: NSPopUpButton) { browser(button, .once) }
    @objc private func twiceBrowser(_ button: NSPopUpButton) { browser(button, .twice) }
    private func browser(_ button: NSPopUpButton, _ way: Way) {
        guard let id = button.selectedItem?.representedObject as? String else { return }
        for (field, spot) in typing { typed(field, spot.place, spot.way) }              // (the address may still be being typed)
        var deed = app.plan.deed(place, way)
        guard deed.kind == .page, id != deed.browser?.id ?? "" else { return }
        // (removed since the menu was made: it is chosen all the same, and shows as removed; it never becomes the usual one)
        deed.browser = id.isEmpty ? nil : listed.first { $0.id == id } ?? Deed.Browser(id: id, name: button.selectedItem?.title ?? id)
        app.set(place, way, deed)
        refresh()
    }

    private func chooseShortcut(_ way: Way, _ deed: Deed) {
        guard let shortcuts else {
            text("Looking for your shortcuts", size: 12)
            return ask()
        }
        if unsaid, deed.value.isEmpty { return text("Your shortcuts can't be read just now. Close this window and open it again.", size: 12) }
        guard !shortcuts.isEmpty || !deed.value.isEmpty else { return text("There are no shortcuts yet. Make one in Apple's Shortcuts app.", size: 12) }
        var all = shortcuts
        if !deed.value.isEmpty, !all.contains(deed.value) { all.insert(deed.value, at: 0) }
        var first: [(key: String, title: String, symbol: String)] = []
        if deed.value.isEmpty { first = [(key: "", title: "Choose one", symbol: "questionmark")] }
        menu("shortcut.\(way.rawValue)", "\(way.name.lowercased()), which shortcut", deed.value, [first + all.map { (key: $0, title: $0, symbol: "square.2.layers.3d.fill") }], way == .once ? #selector(onceShortcut(_:)) : #selector(twiceShortcut(_:)))
    }
    private func ask() {
        guard !asking else { return }
        asking = true
        Task { [weak self] in
            let all = await Doing.shortcuts()
            self?.found(all)
        }
    }
    func found(_ all: [String]?) {
        asking = false
        guard shortcuts == nil || shortcuts != all ?? [] || unsaid != (all == nil) else { return }                 // (asked again, and nothing is new)
        if all == nil, shortcuts?.isEmpty == false { return }                      // the ones from before will do
        (shortcuts, unsaid) = (all ?? [], all == nil)
        refresh()
    }
    @objc private func onceShortcut(_ button: NSPopUpButton) { named(button, .once) }
    @objc private func twiceShortcut(_ button: NSPopUpButton) { named(button, .twice) }
    private func named(_ button: NSPopUpButton, _ way: Way) {
        guard let name = button.selectedItem?.representedObject as? String, !name.isEmpty else { return }
        app.set(place, way, Deed(.shortcut, name, name: name))
        refresh()
    }

    func controlTextDidEndEditing(_ note: Notification) {
        guard let field = note.object as? NSTextField, let spot = typing[field] else { return }
        typed(field, spot.place, spot.way)
        say(field, spot.hint)
        light()
    }
    /// It can be tried as soon as it is an address.
    func controlTextDidChange(_ note: Notification) {
        guard let field = note.object as? NSTextField, let spot = typing[field] else { return }
        guard field.stringValue.isEmpty || Deed.address(field.stringValue) != nil else { return }      // (half an address: wait)
        typed(field, spot.place, spot.way)
        say(field, spot.hint)
        light()
    }
    private func say(_ field: NSTextField, _ hint: NSTextField) {
        let wrong = !field.stringValue.isEmpty && Deed.address(field.stringValue) == nil
        let browser = typing[field].flatMap { app.plan.deed($0.place, $0.way).browser }, gone = browser.map { Pages.place($0) == nil } ?? false
        hint.stringValue = wrong ? "That is not a web address." : gone ? "It isn't on this Mac any more: choose another." : Pages.finds(browser) ? "A tab that has it open comes to the front." : "It opens in a new tab."
        hint.textColor = wrong || gone ? .systemOrange : Look.soft
    }
    /// -> it is another one
    @discardableResult
    private func typed(_ field: NSTextField, _ place: Place, _ way: Way) -> Bool {
        let now = app.plan.deed(place, way), words = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard now.kind == .page, words != now.value else { return false }           // (it may be to do something else by now)
        app.set(place, way, Deed(.page, words, name: Deed.address(words)?.host ?? words, browser: now.browser))
        return true
    }

    /// The next keys pressed in this window are the ones.
    private func record(_ what: (place: Place, way: Way)?) {
        if let monitor { NSEvent.removeMonitor(monitor) }
        (monitor, recording) = (nil, what)
        guard let what else { return }
        monitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self, event.window === self.window else { return event }
            let bare = event.modifierFlags.intersection([.control, .option, .shift, .command]).isEmpty
            if !(event.keyCode == 53 && bare) { self.app.set(what.place, what.way, Deed(.keys, Keys(event).value, name: Keys.name(event))) }
            self.record(nil)
            self.refresh()
            return nil
        }
    }

    // --- teaching

    private func noBumps() { bumpTimer?.invalidate(); (bumpTimer, left) = (nil, 0) }
    func teach(more: Bool) {
        noBumps()
        record(nil)
        app.teach(more: more)
        refresh()
    }
    private func teaching(_ lesson: Lesson) {
        let stop = Soft.make("Stop") { [weak self] in self?.noBumps(); self?.app.leaveLesson(); self?.refresh() }
        let back = Soft.make("Take back the last") { [weak self] in self?.app.undoTap(); self?.refresh() }
        if let deaf = app.deaf {
            text("Taps can't be felt now", size: 17, weight: .semibold, color: Look.ink, after: 6)
            text(deaf, after: 18)
            return buttons([stop])
        }
        switch lesson.step {
        case .tap(let place, let n):
            let number = (Lesson.order.firstIndex(of: place) ?? 0) + 1
            text("Step \(number) of 4", size: 12, weight: .semibold, after: 6)
            text(place == .frameLeft ? "Tap the left side" : place == .frameTop ? "Tap the top" : "Tap the right side", size: 17, weight: .semibold, color: Look.ink, after: 6)
            text("Flick the \(place == .frameTop ? "top" : place == .frameLeft ? "left" : "right") of the screen's frame lightly with a fingertip, like knocking on a glass. Wait a moment between taps. Keep your other hand off the Mac.", after: 18)
            dots(n)
            buttons(lesson.canUndo ? [back, stop] : [stop])
        case .bumps:
            text("Step 4 of 4", size: 12, weight: .semibold, after: 6)
            text("Now use your Mac", size: 17, weight: .semibold, color: Look.ink, after: 6)
            text("Type something, click, scroll, put your hands on it and take them off, move it a little. Don't tap the frame. So it learns what is not a tap.", after: 18)
            if left > 0 {
                text("\(left) seconds left", size: 15, weight: .medium, color: Look.ink, after: 14)
                buttons([stop])
            } else {
                buttons([Soft.make("Start", main: true) { [weak self] in self?.bumps() }, stop] + (lesson.canUndo ? [back] : []))
            }
        case .done: break
        }
    }
    private func dots(_ n: Int) {
        let all = NSView(frame: NSRect(x: 0, y: y, width: 1, height: 18))
        all.setAccessibilityElement(true)
        all.setAccessibilityRole(.staticText)
        all.setAccessibilityLabel("\(n) of \(Lesson.each) taps")
        card.addSubview(all)
        for k in 0..<Lesson.each {
            let dot = NSView(frame: NSRect(x: 18 + CGFloat(k) * 26, y: y, width: 18, height: 18))
            dot.wantsLayer = true
            dot.layer?.cornerRadius = 9
            dot.layer?.backgroundColor = (k < n ? Look.mint : NSColor.white.withAlphaComponent(0.14)).cgColor
            card.addSubview(dot)
        }
        y += 18 + 20
    }
    /// For who can't see it.
    private func tell(_ words: String) {
        guard let window, NSWorkspace.shared.isVoiceOverEnabled else { return }
        NSAccessibility.post(element: window, notification: .announcementRequested, userInfo: [.announcement: words, .priority: NSAccessibilityPriorityLevel.high.rawValue])
    }
    func bumps() {
        app.beginBumps()
        left = Int(Lesson.seconds)
        refresh()
        tell("Use your Mac for \(left) seconds")
        bumpTimer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] timer in
            MainActor.assumeIsolated {
                guard let self, self.isOpen, self.app.lesson != nil else { return timer.invalidate() }
                guard self.app.hears else { self.noBumps(); self.app.againBumps(); return self.refresh() }     // (the lid was shut, the Mac locked): once more, from the start
                self.left -= 1
                if self.left <= 0 {
                    self.noBumps()
                    self.app.finishLesson()
                    self.place = .frameTop
                    self.tell("Done. Mint Touch knows your taps")
                }
                self.refresh()
            }
        }
    }
    /// A knock came while it is being taught.
    func learned(_ counts: Bool, busy: Bool) {
        guard isOpen else { return }
        if counts {
            refresh()
            switch app.lesson?.step {
            case .tap(let place, 0): tell("Next: \(place.name.lowercased())")
            case .tap(_, let n): tell("\(n)")
            case .bumps: tell("Next: use your Mac")
            default: break
            }
        }
        if app.lesson?.tapped == true { live.stringValue = hint(); live.textColor = Look.ink; tell(hint()) }
        if case .tap(let place, _)? = app.lesson?.step {
            if counts { drawing?.light(place) } else if busy { live.stringValue = "That came from the trackpad or a key: not counted."; live.textColor = Look.ink }
        }
    }
}
