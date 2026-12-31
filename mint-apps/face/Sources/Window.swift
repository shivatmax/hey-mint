// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window with the faces and the password. It is made when it is opened and gone when it is closed. Nothing in it is cut off: what
// is too long for its line goes on in the next one, and the row grows.

import AppKit

private final class Page: NSView { override var isFlipped: Bool { true } }

/// A soft button, as wide as its words, that knows what to do.
private final class Soft: NSButton {
    enum Kind { case main, quiet, plain, danger }
    static let high: CGFloat = 28
    private static let green = NSColor(srgbRed: 0.24, green: 0.80, blue: 0.62, alpha: 1), red = NSColor(srgbRed: 0.86, green: 0.33, blue: 0.29, alpha: 1)
    private var job: (() -> Void)?
    private var kind = Kind.quiet
    private var over = false { didSet { paint() } }

    static func make(_ title: String, _ kind: Kind = .quiet, hint: String? = nil, symbol: String? = nil, _ job: @escaping () -> Void) -> Soft {
        let button = Soft(title: "", target: nil, action: #selector(go))
        (button.target, button.job, button.kind) = (button, job, kind)
        button.isBordered = false
        button.wantsLayer = true
        button.layer?.cornerRadius = high / 2
        button.toolTip = hint
        button.setAccessibilityLabel(hint ?? title)
        button.identifier = NSUserInterfaceItemIdentifier(hint ?? title)
        if let symbol {                                 // a sign alone
            button.image = NSImage(systemSymbolName: symbol, accessibilityDescription: hint)?.withSymbolConfiguration(.init(pointSize: 12, weight: .medium))
            button.imagePosition = .imageOnly
            button.contentTintColor = Look.soft
            button.setFrameSize(NSSize(width: high, height: high))
        } else {
            let color: NSColor = kind == .main ? NSColor(srgbRed: 0.02, green: 0.13, blue: 0.09, alpha: 1) : kind == .plain ? Look.soft : Look.ink
            button.attributedTitle = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 12.5, weight: .medium), .foregroundColor: color])
            button.setFrameSize(NSSize(width: ceil(button.attributedTitle.size().width) + (kind == .plain ? 16 : 28), height: high))
        }
        button.addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeInKeyWindow, .inVisibleRect], owner: button))
        button.paint()
        return button
    }

    private func paint() {
        let color: NSColor
        switch kind {
        case .main: color = over ? Self.green.blended(withFraction: 0.18, of: .white)! : Self.green
        case .quiet: color = NSColor.white.withAlphaComponent(over ? 0.17 : 0.10)
        case .plain: color = NSColor.white.withAlphaComponent(over ? 0.08 : 0)
        case .danger: color = over ? Self.red.blended(withFraction: 0.15, of: .white)! : Self.red
        }
        layer?.backgroundColor = color.cgColor
    }

    override func mouseEntered(with event: NSEvent) { over = true }
    override func mouseExited(with event: NSEvent) { over = false }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: Self.high / 2, yRadius: Self.high / 2).fill() }
    @objc private func go() { job?() }

    /// Two people can have the same name: the keyboard stays with the right one.
    func of(_ person: Person) -> Soft {
        identifier = NSUserInterfaceItemIdentifier("\(person.id) \(attributedTitle.string.isEmpty ? toolTip ?? "" : attributedTitle.string)")
        return self
    }
}

@MainActor
final class FaceWindow: NSObject, NSWindowDelegate, NSTextFieldDelegate {
    private static let wide: CGFloat = 500, edge: CGFloat = 26
    private static let warm = NSColor(srgbRed: 1.0, green: 0.72, blue: 0.42, alpha: 1), secretField = "password"
    private unowned let app: FaceID
    private var window: NSWindow?
    private var asksPassword = false, checking = false, wrong: String?
    private var forgetting = false, removing: String?, renaming: String?
    private var said: (String, Bool?)?
    private var drawing = false
    private weak var secret: NSSecureTextField?, nameBox: NSTextField?      // (apart, so that a password can never be taken for a name)
    private var visit = 0                           // a new one each time it is opened: an answer from before is not for this one
    private weak var reveal: NSView?                // what was just opened: it scrolls into view

    init(_ app: FaceID) { self.app = app }

    func show() {
        if window == nil {
            let made = NSWindow(contentRect: NSRect(x: 0, y: 0, width: Self.wide, height: 300), styleMask: [.titled, .closable, .fullSizeContentView], backing: .buffered, defer: true)
            made.title = "Mint Face ID"
            made.titleVisibility = .hidden
            made.titlebarAppearsTransparent = true
            made.appearance = NSAppearance(named: .darkAqua)
            made.backgroundColor = Self.ground
            made.isReleasedWhenClosed = false
            made.isMovableByWindowBackground = true
            made.delegate = self
            window = made
            refresh()
            made.center()
        }
        refresh()
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
    static let ground = NSColor(srgbRed: 0.075, green: 0.09, blue: 0.09, alpha: 1)

    func close() { window?.close() }

    func windowDidBecomeKey(_ notification: Notification) { app.checkCamera(anew: true) }

    func windowWillClose(_ notification: Notification) {
        let late = typedName()
        secret?.stringValue = ""
        drawing = true
        window?.contentView = nil
        drawing = false
        window = nil
        visit += 1
        if let late { app.rename(late.0, late.1) }
        app.windowClosed()
        (asksPassword, checking, wrong, forgetting, removing, renaming, said) = (false, false, nil, false, nil, nil, nil)
    }

    // --- drawing

    private var page = Page(), card = Page()
    private var y: CGFloat = 0                      // on the page
    private var low: CGFloat = 0                    // in the card
    private var inner: CGFloat { Self.wide - 2 * Self.edge }

    func refresh() {
        guard let window else { return }
        drawing = true                              // (a field that is taken away has not been finished)
        defer { drawing = false }
        let boxes = [secret, nameBox].compactMap { $0 }.map { (id: $0.identifier, words: $0.stringValue, at: $0.currentEditor()?.selectedRange) }
        let typedIn = (window.firstResponder as? NSTextView)?.delegate as? NSView, focus = (typedIn ?? window.firstResponder as? NSView)?.identifier
        (secret, nameBox, reveal) = (nil, nil, nil)
        page = Page(frame: NSRect(x: 0, y: 0, width: Self.wide, height: 10))
        y = 42
        head()
        switch app.state {
        case .closed, .opening: asleep()
        case .broken: lost()
        case .stale: changed()
        case .noChip: text("This Mac has no Secure Enclave, so there is no safe place for your password. Mint Face ID needs a Mac with Apple silicon.")
        case .new, .open: app.contents.people.isEmpty ? begin() : all()
        }
        y += 20
        page.setFrameSize(NSSize(width: Self.wide, height: y))
        var frame = window.frameRect(forContentRect: NSRect(x: 0, y: 0, width: Self.wide, height: y))
        frame.origin = NSPoint(x: window.frame.minX, y: window.frame.maxY - frame.height)
        let room = (window.screen ?? NSScreen.main)?.visibleFrame.height ?? 800
        if frame.height > room {                        // many people: it scrolls, below the strip with the close button
            frame.origin.y += frame.height - room
            frame.size.height = room
            let holder = NSView(frame: NSRect(x: 0, y: 0, width: Self.wide, height: room)), scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: Self.wide, height: room - Self.strip))
            let at = (window.contentView?.subviews.first as? NSScrollView)?.contentView.bounds.origin ?? .zero
            scroll.hasVerticalScroller = true
            scroll.drawsBackground = false
            scroll.automaticallyAdjustsContentInsets = false
            page.setFrameSize(NSSize(width: Self.wide, height: y - Self.strip))
            page.setBoundsOrigin(NSPoint(x: 0, y: Self.strip))
            scroll.documentView = page
            holder.addSubview(scroll)
            window.contentView = holder
            scroll.contentView.scroll(to: scroll.contentView.constrainBoundsRect(NSRect(origin: at, size: scroll.contentView.bounds.size)).origin)
            scroll.reflectScrolledClipView(scroll.contentView)
        } else {
            window.contentView = page
        }
        if let seen = (window.screen ?? NSScreen.main)?.visibleFrame, frame.minY < seen.minY { frame.origin.y = seen.minY }
        window.setFrame(frame, display: true)
        for box in [secret, nameBox].compactMap({ $0 }) {
            let old = boxes.first { $0.id == box.identifier }
            if let old { box.stringValue = old.words }
            guard old == nil || focus == box.identifier else { continue }                       // (a new one has the keyboard at once)
            window.makeFirstResponder(box)
            if let at = old?.at { box.currentEditor()?.selectedRange = at }                     // (typing goes on where it was)
            if old == nil { reveal = box === secret ? box.superview : box }     // (the card of all faces can be taller than the window)
        }
        if let focus, window.firstResponder === window, let same = Self.find(focus, in: page) { window.makeFirstResponder(same) }
        if let reveal { page.scrollToVisible(page.convert(reveal.bounds, from: reveal).insetBy(dx: 0, dy: -14)) }
        opening = false
    }
    private static let strip: CGFloat = 28
    private var opening = false                     // "Forget everything?" was just asked for

    private static func find(_ id: NSUserInterfaceItemIdentifier, in view: NSView) -> NSView? {
        view.identifier == id ? view : view.subviews.lazy.compactMap { find(id, in: $0) }.first
    }

    /// Words over as many lines as they need. -> their height
    @discardableResult
    private func put(_ line: NSTextField, in view: NSView, x: CGFloat, y: CGFloat, width: CGFloat) -> CGFloat {
        line.maximumNumberOfLines = 0
        line.lineBreakMode = .byWordWrapping
        line.preferredMaxLayoutWidth = width
        let high = ceil(line.sizeThatFits(NSSize(width: width, height: 4000)).height)
        line.frame = NSRect(x: x, y: y, width: width, height: high)
        view.addSubview(line)
        return high
    }

    private func text(_ words: String, size: CGFloat = 13, color: NSColor = Look.soft, after: CGFloat = 16) {
        y += put(label(words, size: size, color: color), in: page, x: Self.edge, y: y, width: inner) + after
    }

    private func heading(_ words: String) {
        y += put(label(words, size: 12, weight: .semibold, color: Look.soft), in: page, x: Self.edge + 4, y: y, width: inner - 8) + 7
    }

    /// Rows that belong together, on one soft card.
    private func group(_ rows: () -> Void) {
        card = Page(frame: NSRect(x: Self.edge, y: y, width: inner, height: 10))
        card.wantsLayer = true
        card.layer?.cornerRadius = 16
        card.layer?.cornerCurve = .continuous
        card.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.05).cgColor
        low = 0
        rows()
        card.setFrameSize(NSSize(width: inner, height: low))
        page.addSubview(card)
        y += low + 18
    }

    private enum Sign { case symbol(String), number(Int) }

    /// A sign, a title with a line under it, and buttons at the right. It is as high as its words need.
    private func row(_ sign: Sign, _ title: NSView, _ hint: String, _ buttons: [NSButton], tint: NSColor = Look.soft, hintColor: NSColor = Look.soft) {
        let top = low, left: CGFloat = 60
        if top > 0 {
            let line = NSView(frame: NSRect(x: left, y: top, width: inner - left, height: 1))
            line.wantsLayer = true
            line.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.07).cgColor
            card.addSubview(line)
        }
        let taken = buttons.reduce(0) { $0 + $1.frame.width + 6 }, beside = inner - left - 14 - taken - (buttons.isEmpty ? 0 : 6)
        let under = beside < 150                        // no room next to the buttons: they go below
        let width = under ? inner - left - 14 : beside
        var high: CGFloat
        if let words = title as? NSTextField, !words.isEditable { high = put(words, in: card, x: left, y: top, width: width) } else {
            high = max(20, title.frame.height)
            title.frame = NSRect(x: left, y: top, width: title is NSTextField ? width : min(width, title.frame.width), height: high)
            card.addSubview(title)
        }
        var line: NSTextField?
        if !hint.isEmpty {
            line = label(hint, size: 12, color: hintColor)
            high += 2 + put(line!, in: card, x: left, y: top + high + 2, width: width)
        }
        let tall = max(58, high + 24), first = under ? 12 : (tall - high) / 2
        title.setFrameOrigin(NSPoint(x: left, y: top + first))
        if let line { line.setFrameOrigin(NSPoint(x: left, y: top + first + high - line.frame.height)) }
        let round = Page(frame: NSRect(x: 14, y: top + (under ? 12 : (tall - 32) / 2), width: 32, height: 32))
        round.wantsLayer = true
        round.layer?.cornerRadius = 16
        round.layer?.backgroundColor = tint.withAlphaComponent(0.14).cgColor
        switch sign {
        case .symbol(let name):
            let icon = NSImageView(frame: round.bounds)
            icon.image = NSImage(systemSymbolName: name, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 15, weight: .medium))
            icon.contentTintColor = tint
            round.addSubview(icon)
        case .number(let n):
            let number = label("\(n)", size: 14, weight: .semibold, color: tint)
            number.alignment = .center
            number.sizeToFit()
            number.frame = NSRect(x: 0, y: (32 - number.frame.height) / 2, width: 32, height: number.frame.height)
            round.addSubview(number)
        }
        card.addSubview(round)
        var x = under ? left : inner - 14 - taken + (buttons.isEmpty ? 0 : 6)
        for button in buttons {
            button.setFrameOrigin(NSPoint(x: x, y: under ? top + 12 + high + 10 : top + (tall - button.frame.height) / 2))
            card.addSubview(button)
            x += button.frame.width + 6
        }
        low = top + (under ? high + 12 + 10 + Soft.high + 14 : tall)
    }

    private func name(_ words: String) -> NSTextField { label(words, size: 13.5, weight: .medium) }

    private func head() {
        let sign = Page(frame: NSRect(x: Self.edge, y: y, width: 46, height: 46)), wash = CAGradientLayer(), icon = NSImageView(frame: NSRect(x: 0, y: 0, width: 46, height: 46))
        sign.wantsLayer = true
        wash.frame = sign.bounds
        wash.cornerRadius = 13
        wash.cornerCurve = .continuous
        wash.colors = [NSColor(srgbRed: 0.34, green: 0.86, blue: 0.68, alpha: 1).cgColor, NSColor(srgbRed: 0.12, green: 0.58, blue: 0.50, alpha: 1).cgColor]
        (wash.startPoint, wash.endPoint) = (CGPoint(x: 0, y: 0), CGPoint(x: 1, y: 1))
        sign.layer?.addSublayer(wash)
        icon.image = NSImage(systemSymbolName: "faceid", accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 24, weight: .medium))
        icon.contentTintColor = .white
        sign.addSubview(icon)
        page.addSubview(sign)
        let x = Self.edge + 60, width = inner - 60
        let line = app.ready && !app.unlocks ? "Unlocking is switched off in Mint's settings." : app.waitsForBlink ? "Look at your Mac, blink, and it unlocks." : "Look at your Mac, and it unlocks."
        var high = put(label("Mint Face ID", size: 20, weight: .semibold), in: page, x: x, y: y, width: width)
        high += 2 + put(label(line, size: 13, color: Look.soft), in: page, x: x, y: y + high + 2, width: width)
        y += max(46, high) + 22
    }

    private func asleep() {
        let waits = app.state == .opening
        text("Your faces and your password are locked away in this Mac. Say that it's you once after each start, and it works until you log out.")
        group {
            row(.symbol("lock.fill"), name(waits ? "Waiting for you" : "Asleep"), waits ? "Touch ID or your password" : app.locked ? "Your keychain is locked" : app.unsure ? "It couldn't be opened just now" : "It can't unlock your Mac yet",
                waits ? [] : [Soft.make("Wake it up", .main) { [weak self] in self?.app.open(asking: true) }])
        }
        camera()
        forget()
    }

    private func afresh(_ symbol: String, _ title: String) {
        group {
            row(.symbol(symbol), name(title), "Your password and your face, again. It takes a minute", [
                Soft.make("Try again") { [weak self] in self?.app.open(asking: true) },
                Soft.make("Start again", .main) { [weak self] in self?.forgetAll() }], tint: Self.warm)
        }
    }

    private func lost() {
        text("What was saved on this Mac can't be read any more. That happens when it was moved from another Mac, or when \"Mint Face ID\" was deleted from your keychain.")
        afresh("exclamationmark.triangle.fill", "Start again")
    }

    private func changed() {
        text("The password saved here doesn't open this Mac any more: it was changed. So that nobody can slip in a face of their own, Mint Face ID starts afresh.")
        afresh("key.fill", "Set it up again")
    }

    /// Nobody is known yet: two steps.
    private func begin() {
        let have = app.contents.password != nil
        camera()
        heading("Set it up")
        group {
            password(have ? .symbol("checkmark") : .number(1))
            if have { newFace(.number(2), "Add your face") } else {
                row(.number(2), name("Add your face"), "It takes about 15 seconds", [])
            }
            trust()
        }
        small()
    }

    private func all() {
        camera()
        heading("Faces")
        group {
            for person in app.contents.people { face(person) }
            newFace(.symbol("plus"), "Add another person")
        }
        heading("Unlocking")
        group {
            trust()
            tryOut()
            password(.symbol("key.fill"))
            if app.wantsSpeed {
                row(.symbol("eye"), name("Unlock without a blink?"), "Easier to fool with a photo", [Soft.make("It's me") { [weak self] in self?.app.askForSpeed() }])
            }
        }
        small()
    }

    private func face(_ person: Person) {
        if removing == person.id {
            row(.symbol("face.smiling"), name("Remove \(person.name)?"), "This face won't unlock your Mac any more", [
                Soft.make("Keep") { [weak self] in self?.removing = nil; self?.refresh() }.of(person),
                Soft.make("Remove", .danger) { [weak self] in self?.removing = nil; self?.said = nil; self?.app.remove(person) }.of(person)], tint: Self.warm)
            return
        }
        if renaming == person.id {
            let words = typing(NSTextField(string: person.name), person.id, "Name of this face")
            nameBox = words
            row(.symbol("face.smiling"), words, "", [Soft.make("Done", .main) { [weak self] in self?.named() }], tint: Look.mint)
            return
        }
        row(.symbol("face.smiling"), name(person.name), "Added \(person.made.formatted(date: .abbreviated, time: .omitted))", [
            Soft.make("Add a look", hint: "Add a look of \(person.name): with glasses, a beard, or in other light") { [weak self] in self?.app.addFace(to: person) }.of(person),
            Soft.make("", .plain, hint: "Change the name of \(person.name)", symbol: "pencil") { [weak self] in self?.edit(person) }.of(person),
            Soft.make("", .plain, hint: "Remove \(person.name)", symbol: "trash") { [weak self] in self?.removing = person.id; self?.refresh() }.of(person)], tint: Look.mint)
    }

    private var waits: Bool { app.camera == .ask || app.camera == .denied }
    /// On top as long as macOS doesn't let it see.
    private func camera() {
        guard waits else { return }
        group {
            row(.symbol("camera.fill"), name("Allow the camera"), app.camera == .ask ? "macOS asks you once, in the name of Mint Face ID" : "Switch on Mint Face ID in System Settings", [
                Soft.make(app.camera == .ask ? "Allow" : "Open Settings", .main) { [weak self] in self?.app.allowCamera() }], tint: Self.warm)
        }
    }

    private func newFace(_ sign: Sign, _ title: String) {
        let first = app.contents.people.isEmpty, problem = app.camera == .camera && !(app.note.map(FaceID.aboutSaving.contains) ?? false) ? "No camera found" : app.note
        row(sign, name(title), problem ?? (first ? "It takes about 15 seconds" : "They can then unlock this Mac too"),
            waits ? [] : [Soft.make("Add", first ? .main : .quiet) { [weak self] in self?.app.addFace() }],
            tint: first ? Look.mint : Look.soft, hintColor: problem == nil ? Look.soft : Self.warm)
    }

    private func password(_ sign: Sign) {
        let have = app.contents.password != nil
        if asksPassword {
            let box = NSSecureTextField(string: "")
            _ = typing(box, Self.secretField, "Password of this Mac")
            box.isEnabled = !checking
            secret = box
            let save = Soft.make(checking ? "Checking" : "Save", checking ? .quiet : .main) { [weak self] in self?.enter() }
            row(sign, box, wrong ?? "", [Soft.make("Cancel") { [weak self] in self?.noPassword() }, save], tint: Look.mint, hintColor: Self.warm)
            return
        }
        let old = app.passwordIsOld
        row(sign, name("Your Mac's password"), old ? "It was changed: enter the new one" : have ? "Locked away in this Mac" : "Mint types it for you when it sees you",
            [Soft.make(have ? "Change" : "Enter", have && !old ? .quiet : .main) { [weak self] in
                self?.keepName()
                self?.asksPassword = true
                self?.refresh()
            }], tint: old ? Self.warm : Look.mint, hintColor: old ? Self.warm : Look.soft)
    }

    private func trust() {
        guard !AXIsProcessTrusted() else { return }
        row(.symbol("hand.raised.fill"), name("Mint may not type yet"), "Switch Mint on in the list that opens", [Soft.make("Allow", .main) {
            NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!)
        }], tint: Self.warm)
    }

    private func tryOut() {
        let good = said?.1
        row(.symbol(good == true ? "checkmark" : "faceid"), name("Try it"), said?.0 ?? "As on the lock screen, but it unlocks nothing", [Soft.make("Try") { [weak self] in
            self?.app.tryIt { words, good in
                self?.said = words.isEmpty ? nil : (words, good)
                self?.refresh()
            }
        }], tint: good == false ? Self.warm : Look.mint, hintColor: good == false ? Self.warm : good == true ? Look.mint : Look.soft)
    }

    private func small() {
        for (symbol, words) in [("camera", "The camera is on only while your Mac is locked and awake, or while you use this window. No picture is kept."),
                                ("shield", "It can't see depth as an iPhone does: a very good mask or a film of you may fool it. Touch ID is safer.")] {
            let icon = NSImageView(frame: NSRect(x: Self.edge + 4, y: y, width: 18, height: 15))
            icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 11, weight: .regular))
            icon.contentTintColor = Look.soft
            page.addSubview(icon)
            y += put(label(words, size: 11.5, color: Look.soft), in: page, x: Self.edge + 30, y: y, width: inner - 34) + 8
        }
        y += 6
        if app.contents != Contents() { forget() } else { y -= 8 }
    }

    private func forget() {
        guard forgetting else {
            let button = Soft.make("Forget everything", .plain) { [weak self] in self?.forgetting = true; self?.opening = true; self?.refresh() }
            button.setFrameOrigin(NSPoint(x: Self.edge - 4, y: y))
            page.addSubview(button)
            y += button.frame.height
            return
        }
        group {
            row(.symbol("trash"), name("Forget everything?"), "All faces and your password go from this Mac", [
                Soft.make("Keep") { [weak self] in self?.forgetting = false; self?.refresh() },
                Soft.make("Forget", .danger) { [weak self] in self?.forgetAll() }], tint: Self.warm)
        }
        if opening { reveal = card }
        y -= 18
    }

    /// Nothing typed or tried before stays behind.
    private func forgetAll() {
        secret?.stringValue = ""
        visit += 1
        (asksPassword, checking, wrong, forgetting, removing, renaming, said) = (false, false, nil, false, nil, nil, nil)
        app.forgetAll()
    }

    // --- typing

    private func typing(_ made: NSTextField, _ id: String, _ what: String) -> NSTextField {
        made.identifier = NSUserInterfaceItemIdentifier(id)
        made.placeholderString = what
        made.setAccessibilityLabel(what)
        made.font = .systemFont(ofSize: 13)
        made.bezelStyle = .roundedBezel
        made.cell?.isScrollable = true              // (one line, which moves along)
        made.cell?.usesSingleLineMode = true
        made.delegate = self
        made.setFrameSize(NSSize(width: 100, height: 26))
        return made
    }

    private func edit(_ person: Person) {
        guard !checking else { return }             // (its box has to stay until macOS has answered)
        keepName()
        noPassword()
        (renaming, removing) = (person.id, nil)
        refresh()
    }

    /// The name that is being typed, and whose it is.
    private func typedName() -> (Person, String)? {
        guard let id = renaming, let nameBox, nameBox.identifier?.rawValue == id, let person = app.contents.people.first(where: { $0.id == id }) else { return nil }
        return (person, nameBox.stringValue)
    }

    private func keepName() {
        let typed = typedName()
        renaming = nil
        if let typed { app.rename(typed.0, typed.1) }
    }

    private func named() {
        guard renaming != nil else { return }
        keepName()
        refresh()
    }

    private func noPassword() {
        guard asksPassword, !checking else { return }
        secret?.stringValue = ""
        (asksPassword, wrong) = (false, nil)
        refresh()
    }

    private func enter() {
        guard !checking, let words = secret?.stringValue, !words.isEmpty else { return }
        (checking, wrong) = (true, nil)
        refresh()
        app.setPassword(words) { [weak self, visit] problem in
            guard let self, self.visit == visit else { return }     // (closed meanwhile. A right one was kept all the same)
            secret?.stringValue = ""
            (checking, wrong, asksPassword) = (false, problem, problem != nil)
            refresh()
            if let secret { window?.makeFirstResponder(secret) }        // (it was closed to typing meanwhile)
        }
    }

    func control(_ control: NSControl, textView: NSTextView, doCommandBy command: Selector) -> Bool {
        let secret = control.identifier?.rawValue == Self.secretField
        switch command {
        case #selector(NSResponder.insertNewline(_:)): DispatchQueue.main.async { [weak self] in MainActor.assumeIsolated { secret ? self?.enter() : self?.named() } }
        case #selector(NSResponder.cancelOperation(_:)):
            DispatchQueue.main.async { [weak self] in MainActor.assumeIsolated {
                if secret { self?.noPassword() } else { self?.renaming = nil; self?.refresh() }
            } }
        default: return false
        }
        return true
    }

    /// Clicked somewhere else: a new name counts. (A password has its button.)
    func controlTextDidEndEditing(_ notification: Notification) {
        guard !drawing, let name = notification.object as? NSTextField, let id = name.identifier?.rawValue, id == renaming else { return }
        DispatchQueue.main.async { [weak self] in MainActor.assumeIsolated { if self?.renaming == id { self?.named() } } }
    }
}
