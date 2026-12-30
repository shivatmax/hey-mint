// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window: drop files, choose, see how far it is, and what came of it.

import AppKit

@MainActor
final class Panel {
    private let panel = GlassPanel(keys: true, level: .floating)
    private let catcher = Catcher()
    private let stack = NSStackView()
    private static let wide: CGFloat = 340
    var onFiles: (([String]) -> Void)? { didSet { catcher.onFiles = onFiles } }
    var onGo: ((Choice) -> Void)?
    private var escape: (() -> Void)?, enter: (() -> Void)?
    private var bar: Bar?, below: NSTextField?
    private var choice = Choice(name: "", kind: .zip)
    private var cards: [Card] = []
    private var name: NSTextField?, secret: Secret?, size: NSTextField?, tip: NSTextField?, lighter: NSButton?, each: NSPopUpButton?
    private var keys: Any?, leaving = 0, hint = ""
    /// It waits for a choice: the shortcut then closes it. With a result on it, the shortcut starts the next one.
    private(set) var waits = false
    /// It waits for a password: nothing else starts until that is answered or closed.
    private(set) var asks = false
    private var told = false, shown = false  // files came meanwhile and weren't taken; the line that says so is in view
    private static let parts: [(String, Int64)] = [("In one file", 0), ("In parts of 10 MB", 10_000_000), ("In parts of 25 MB", 25_000_000),
                                                   ("In parts of 100 MB", 100_000_000), ("In parts of 1 GB", 1_000_000_000), ("In parts of 4 GB", 4_000_000_000)]

    var isVisible: Bool { panel.isVisible }

    init() {
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        catcher.autoresizingMask = [.width, .height]
        catcher.frame = panel.glass.bounds
        panel.glass.addSubview(catcher)
        catcher.addSubview(stack)
        NSLayoutConstraint.activate([stack.leadingAnchor.constraint(equalTo: catcher.leadingAnchor, constant: 20),
                                     stack.topAnchor.constraint(equalTo: catcher.topAnchor, constant: 18),
                                     stack.widthAnchor.constraint(equalToConstant: Panel.wide)])
        panel.isMovableByWindowBackground = true
        panel.autorecalculatesKeyViewLoop = true
        panel.setAccessibilityTitle("Mint Compress")
    }

    // --- what it shows

    func drop() {
        clear()
        told = false
        head("Mint Compress")
        let zone = Zone(frame: .zero)
        zone.translatesAutoresizingMaskIntoConstraints = false
        zone.heightAnchor.constraint(equalToConstant: 120).isActive = true
        full(zone)
        note("Files become one small file. Archives open.")
        escape = { [weak self] in self?.close() }
        waits = true
        present(keys: true)
    }

    func choose(_ first: Choice, more: Bool, files: [String]) {
        clear()
        told = false
        choice = first
        let icon = NSImageView(image: files.count == 1 ? NSWorkspace.shared.icon(forFile: files[0]) : NSImage(named: NSImage.multipleDocumentsName) ?? NSImage())
        icon.widthAnchor.constraint(equalToConstant: 36).isActive = true
        icon.heightAnchor.constraint(equalToConstant: 36).isActive = true
        let field = Panel.field(first.name)
        field.setAccessibilityLabel("Name")
        name = field
        let size = label("Looking…", size: 11.5, color: Look.soft)
        self.size = size
        let words = NSStackView(views: [field, size])
        words.orientation = .vertical
        words.alignment = .leading
        words.spacing = 3
        field.widthAnchor.constraint(equalToConstant: Panel.wide - 46 - 30).isActive = true
        row([icon, words, closer()])
        var kinds: [(Kind, String, String)] = [(.zip, "Zip", more ? "Everywhere" : "Opens everywhere"), (.sevenZip, "7z", "Smallest")]
        if more { kinds += [(.tgz, "tar.gz", "For Linux"), (.txz, "tar.xz", "Linux, small")] }
        let space: CGFloat = 8, each = (Panel.wide - space * CGFloat(kinds.count - 1)) / CGFloat(kinds.count)
        cards = kinds.map { kind, title, words in
            let card = Card(title, words, wide: each)
            card.onClick = { [weak self] in self?.pick(kind) }
            card.kind = kind
            return card
        }
        row(cards, space)
        let secret = Secret()
        self.secret = secret
        full(secret)
        let popup = NSPopUpButton(frame: .zero, pullsDown: false)
        popup.addItems(withTitles: Panel.parts.map(\.0))
        popup.setAccessibilityLabel("One file or parts")
        self.each = popup
        let light = NSButton(checkboxWithTitle: "Lighter photos and videos", target: nil, action: nil)
        light.isHidden = true
        lighter = light
        full(light)
        let tip = label("", size: 11.5, color: Look.soft)
        tip.isHidden = true
        tip.maximumNumberOfLines = 3
        tip.lineBreakMode = .byWordWrapping
        tip.preferredMaxLayoutWidth = Panel.wide
        self.tip = tip
        full(tip)
        let go = Pill("Compress", main: true) { [weak self] in self?.go() }
        row([popup, Panel.gap(), go])
        enter = { [weak self] in self?.go() }
        escape = { [weak self] in self?.close() }
        secret.onChange = { [weak self] in self?.advise() }
        pick(kinds.contains { $0.0 == first.kind } ? first.kind : .zip)
        waits = true
        present(keys: true)
    }

    /// How much it is, and what that means for the choice.
    func facts(_ facts: Facts) {
        guard let size, let lighter else { return }
        if let wrong = facts.wrong { size.stringValue = wrong; return }
        size.stringValue = "\(facts.count) \(facts.count == 1 ? "file" : "files"), \(ByteCountFormatter.string(fromByteCount: facts.bytes, countStyle: .file))"
        if facts.media > 0 {
            lighter.isHidden = false
            lighter.toolTip = "Copies with a little less detail go in the archive. Your own files stay as they are."
        }
        if facts.bytes > 0, Double(facts.tight) / Double(facts.bytes) > 0.6 {
            hint = facts.media > 0 ? "Photos and videos hardly shrink in an archive. Lighter copies do: a little less detail, and your own files stay as they are."
                : "Most of this is packed tight already, so it won't get much smaller."
        }
        advise()
    }

    /// The line under the choices.
    private func advise() {
        guard let tip else { return }
        let lost = choice.kind != .zip && secret?.text.isEmpty == false
        tip.stringValue = lost ? "Only a zip can have a password. This one will be made without." : hint
        tip.isHidden = tip.stringValue.isEmpty
        fit()
    }

    /// `asked`: the user started it just now. Otherwise it stays hidden when it is.
    func working(_ title: String, asked: Bool, cancel: @escaping () -> Void) {
        let shows = asked || panel.isVisible
        clear()
        head(title, closes: false)
        let bar = Bar()
        self.bar = bar
        full(bar)
        let below = label(" ", size: 11.5, color: Look.soft)
        below.lineBreakMode = .byTruncatingMiddle
        below.widthAnchor.constraint(equalToConstant: Panel.wide - 160).isActive = true
        self.below = below
        row([below, Panel.gap(), Pill("Hide") { [weak self] in self?.close() }, Pill("Cancel") { [weak self] in self?.told = false; cancel() }])
        if told { note(Panel.later); shown = true }
        escape = { [weak self] in self?.close() }              // (it goes on; the shortcut shows it again)
        if shows { present(keys: asked) }
    }

    private static let later = "One thing at a time: drop the new files again after this."
    /// Said once more at the end: the line may have been there for a moment only.
    private func again(_ words: String) -> String {
        defer { told = false }
        return told ? words + "\nYou can drop the other files again now." : words
    }

    /// Files came while it is at something else.
    func busy() {
        if !shown { note(Panel.later) }
        (told, shown) = (true, true)
        present(keys: true)
    }

    func part(_ part: Double, _ name: String) {
        bar?.part = part
        below?.stringValue = name
    }

    /// `stays`: there is something to read, so it doesn't go by itself.
    func done(_ title: String, _ words: String, stays: Bool = false, show: @escaping () -> Void) {
        let stays = stays || told
        clear()
        head(title)
        note(again(words))
        row([Panel.gap(), Pill("Show in Finder", main: true) { [weak self] in show(); self?.close() }])
        enter = { [weak self] in show(); self?.close() }
        escape = { [weak self] in self?.close() }
        present()
        if !stays { leave(after: 7) }
    }

    func ask(_ title: String, _ words: String, skip: (() -> Void)? = nil, end: @escaping () -> Void, then: @escaping (String) -> Void) {
        clear()
        head(title)
        note(words)
        let secret = Secret("Password")
        self.secret = secret
        full(secret)
        let go = { if !secret.text.isEmpty { then(secret.text) } }
        row([Panel.gap()] + (skip.map { [Pill("Skip", act: $0)] } ?? []) + [Pill("Open", main: true, act: go)])
        enter = go
        escape = end
        asks = true
        present()
        secret.focus()
    }

    func sorry(_ title: String, _ words: String) {
        clear()
        head(title)
        note(again(words))
        escape = { [weak self] in self?.close() }
        enter = escape
        present()
    }

    // --- the choices

    private func pick(_ kind: Kind) {
        choice.kind = kind
        cards.forEach { $0.picked = $0.kind == kind }
        secret?.isHidden = kind != .zip                        // (a 7z with a password: macOS's library can't make one)
        advise()
    }

    private func go() {
        guard let onGo, let name else { return }
        choice.name = Pack.fit(name.stringValue)           // (the ending is added)
        choice.password = choice.kind == .zip ? secret?.text ?? "" : ""
        choice.each = Panel.parts[max(0, each?.indexOfSelectedItem ?? 0)].1
        choice.lighter = lighter.map { !$0.isHidden && $0.state == .on } ?? false
        self.onGo = nil                                        // (Return twice is once)
        onGo(choice)
    }

    // --- building blocks

    private func clear() {
        leaving += 1
        stack.arrangedSubviews.forEach { stack.removeArrangedSubview($0); $0.removeFromSuperview() }
        (cards, bar, below, name, secret, size, tip, lighter, each, escape, enter, onGo) = ([], nil, nil, nil, nil, nil, nil, nil, nil, nil, nil, nil)
        onFiles = nil
        (waits, asks, shown) = (false, false, false)
        hint = ""
    }

    private func full(_ view: NSView) {
        stack.addArrangedSubview(view)
        view.widthAnchor.constraint(equalToConstant: Panel.wide).isActive = true
    }

    private func row(_ views: [NSView], _ space: CGFloat = 10) {
        let row = NSStackView(views: views)
        row.spacing = space
        row.alignment = .centerY
        full(row)
    }

    private static func gap() -> NSView {
        let gap = NSView()
        gap.setContentHuggingPriority(.init(1), for: .horizontal)
        return gap
    }

    private func closer() -> NSButton {
        let button = NSButton(image: NSImage(systemSymbolName: "xmark", accessibilityDescription: "Close") ?? NSImage(), target: self, action: #selector(closing))
        button.isBordered = false
        button.contentTintColor = Look.soft
        button.widthAnchor.constraint(equalToConstant: 20).isActive = true
        return button
    }

    @objc private func closing() { if let escape { escape() } else { close() } }

    private func head(_ text: String, closes: Bool = true) {
        let title = label(text, size: 14, weight: .semibold)
        title.lineBreakMode = .byTruncatingMiddle
        title.setContentCompressionResistancePriority(.init(200), for: .horizontal)
        row(closes ? [title, Panel.gap(), closer()] : [title, Panel.gap()])
    }

    private func note(_ text: String) {
        let words = label(text, size: 12, color: Look.soft)
        words.maximumNumberOfLines = 16
        words.lineBreakMode = .byWordWrapping
        words.preferredMaxLayoutWidth = Panel.wide
        full(words)
    }

    static func field(_ text: String) -> NSTextField {
        let field = NSTextField(string: text)
        field.isBordered = false
        field.drawsBackground = false
        field.focusRingType = .none
        field.font = .systemFont(ofSize: 14, weight: .semibold)
        field.textColor = Look.ink
        field.lineBreakMode = .byTruncatingMiddle
        field.cell?.isScrollable = true
        return field
    }

    // --- on the screen

    /// `keys`: it takes the keyboard. Only when the user asked for it just now: a result that comes later must not catch what they type elsewhere.
    func present(keys takes: Bool = false) {
        let size = measure()
        if !panel.isVisible {
            let pointer = NSEvent.mouseLocation
            let screen = (NSScreen.screens.first { $0.frame.contains(pointer) } ?? NSScreen.main)?.visibleFrame ?? .zero
            panel.show(NSRect(x: (screen.midX - size.width / 2).rounded(), y: (screen.minY + screen.height * 0.72 - size.height).rounded(), width: size.width, height: size.height))
        } else { fit() }
        if takes { panel.makeKey() }
        if asks { secret?.focus() } else { panel.makeFirstResponder(nil) }
        if keys == nil {
            keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                guard let self, event.window === self.panel else { return event }
                if (self.panel.firstResponder as? NSTextView)?.hasMarkedText() == true { return event }     // (Return and Esc choose a Japanese word first)
                let plain = event.modifierFlags.intersection([.command, .option, .control]).isEmpty
                // (no menu bar of its own, so paste and the others are done by hand)
                let edits = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)), "a": #selector(NSText.selectAll(_:))]
                if event.modifierFlags.intersection([.command, .option, .control, .shift]) == .command,
                   let edit = edits[event.charactersIgnoringModifiers ?? ""], NSApp.sendAction(edit, to: nil, from: nil) { return nil }
                if event.keyCode == 53, plain, let escape = self.escape { escape(); return nil }
                if plain, !(self.panel.firstResponder is NSText), let at = self.cards.firstIndex(where: \.picked),
                   let step = [123: -1, 124: 1][Int(event.keyCode)] {
                    self.pick(self.cards[(at + step + self.cards.count) % self.cards.count].kind)
                    return nil
                }
                if event.keyCode == 36 || event.keyCode == 76, plain, let enter = self.enter { enter(); return nil }
                return event
            }
        }
    }

    private func measure() -> NSSize {
        stack.layoutSubtreeIfNeeded()
        return NSSize(width: Panel.wide + 40, height: stack.fittingSize.height + 36)
    }

    /// Its height for what is in it; the top edge stays where it is.
    private func fit() {
        guard panel.isVisible else { return }
        let size = measure(), now = panel.frame
        guard abs(now.height - size.height) > 0.5 else { return }
        panel.show(NSRect(x: now.minX, y: now.maxY - size.height, width: size.width, height: size.height))
    }

    func close() {
        leaving += 1
        if let keys { NSEvent.removeMonitor(keys) }
        keys = nil
        panel.hide()
        if bar == nil { clear(); told = false }                              // (a password doesn't stay in memory; what still works keeps its bar)
    }

    /// Goes by itself, but not from under the pointer.
    private func leave(after seconds: Double) {
        leaving += 1
        let now = leaving
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.leaving == now else { return }
                self.panel.frame.contains(NSEvent.mouseLocation) ? self.leave(after: 2) : self.close()
            }
        }
    }

    // --- for the pictures of the tests
    var view: NSView { panel.glass }
}
