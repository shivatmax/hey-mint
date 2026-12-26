// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window for marking up a picture: a few tools with their names on them, seven colours, and two big buttons.

import AppKit

enum Tool: String, CaseIterable {
    case arrow, box, pen, marker, text, number, hide, cut
    var kind: Mark.Kind? { Mark.Kind(rawValue: rawValue) }
    var title: String { ["Arrow", "Box", "Pen", "Marker", "Text", "Number", "Hide", "Crop"][Tool.allCases.firstIndex(of: self)!] }
    var symbol: String { ["arrow.up.right", "rectangle", "pencil.tip", "highlighter", "textformat", "1.circle", "eye.slash", "crop"][Tool.allCases.firstIndex(of: self)!] }
    var key: String { ["a", "b", "p", "m", "t", "n", "h", "c"][Tool.allCases.firstIndex(of: self)!] }
    var hint: String {
        ["Drag from where it starts to what it points at", "Drag round something", "Draw by hand", "Drag over words to colour them", "Click where the words go", "Click to put 1, then 2, then 3…",
         "Drag over what nobody should see. It is gone for good in the copy you share", "Drag over what you want to keep"][Tool.allCases.firstIndex(of: self)!]
    }
}

@MainActor
final class Editor: NSObject, NSWindowDelegate {
    let shot: Shot, painter: Painter
    private(set) var window: NSWindow!
    let canvas: Canvas
    private let scroll = NSScrollView(), top = Flat(), foot = Flat(), said = label("", size: 12, weight: .medium), words = Quiet()
    private var tools: [Tool: Soft] = [:], colors: [Dot] = [], sizes: [Soft] = [], grounds: [Dot] = [], back: Soft?, again: Soft?, seek: Soft?, read: Soft?
    private(set) var busy = false                  // private things are looked for
    private var past: [Sheet] = [], ahead: [Sheet] = [], saved: Sheet, keys: Any?, isDone = false, fitted = false, turn = 0
    private var then: (() -> Void)?, ending: Int?      // asked for while private things are looked for; Done comes last, and has the clipboard's count from then
    var board = NSPasteboard.general               // (the checks have their own)
    private(set) var copies = true                 // nothing was copied since Done was clicked
    /// The picture with everything on it, or nil when the window was closed without. `end`: the window goes.
    var onDone: ((Editor, CGImage?) -> Void)?, onCopy: ((CGImage) -> Void)?, onRead: ((CGImage) -> Void)?
    static let topHigh: CGFloat = 68, footHigh: CGFloat = 56, least = NSSize(width: 900, height: 480)

    init(_ shot: Shot, _ image: CGImage) {
        (self.shot, painter) = (shot, Painter(image: image, unit: shot.unit))
        canvas = Canvas(painter, shot.sheet)
        saved = shot.sheet
        super.init()
        make()
    }

    var sheet: Sheet { canvas.sheet }
    var changed: Bool { sheet != saved }

    private func make() {
        let room = (shot.screen ?? NSScreen.main)?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1400, height: 900), size = painter.size(shot.sheet)
        let wide = min(max(Self.least.width, size.width / shot.unit + 60), room.width * 0.9), high = min(max(Self.least.height, size.height / shot.unit + 60 + Self.topHigh + Self.footHigh), room.height * 0.9)
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: wide.rounded(), height: high.rounded()), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: true)
        window.title = "Mint Shots"
        (window.titleVisibility, window.titlebarAppearsTransparent, window.isReleasedWhenClosed) = (.hidden, true, false)
        (window.appearance, window.backgroundColor, window.minSize) = (NSAppearance(named: .darkAqua), Look.ground, NSSize(width: Self.least.width, height: Self.least.height))
        window.delegate = self
        let root = Room(frame: NSRect(x: 0, y: 0, width: wide.rounded(), height: high.rounded()))
        root.onSize = { [weak self] in self?.place() }
        window.contentView = root
        for bar in [top, foot] { bar.wantsLayer = true; bar.layer?.backgroundColor = Look.bar.cgColor }
        let clip = Middle()
        clip.drawsBackground = false
        scroll.contentView = clip
        (scroll.drawsBackground, scroll.hasVerticalScroller, scroll.hasHorizontalScroller, scroll.scrollerStyle) = (false, true, true, .overlay)
        (scroll.allowsMagnification, scroll.minMagnification, scroll.maxMagnification) = (true, 0.02, 8)
        scroll.documentView = canvas
        words.wantsLayer = true
        (words.layer!.backgroundColor, words.layer!.cornerRadius) = (CGColor(srgbRed: 0.07, green: 0.08, blue: 0.09, alpha: 0.94), 15)
        (words.layer!.borderWidth, words.layer!.borderColor, words.isHidden) = (1, CGColor(gray: 1, alpha: 0.14), true)
        words.addSubview(said)
        for view in [scroll, top, foot, words] as [NSView] { root.addSubview(view) }
        fill()
        canvas.onChange = { [weak self] old in self?.did(old) }
        canvas.onPicked = { [weak self] in self?.show() }
        canvas.pick(.arrow)
        place()
        show()
        window.center()
    }

    func open() {
        listen()
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(canvas)
        fit()
    }

    // --- what is on it

    private func fill() {
        var x: CGFloat = 0
        for tool in Tool.allCases {
            let button = Soft.make(tool.title, .tool, symbol: tool.symbol, hint: "\(tool.hint) (\(tool.key.uppercased()))", high: 46) { [weak self] in self?.pick(tool) }
            button.setAccessibilityLabel(tool.title)
            button.setFrameSize(NSSize(width: 54, height: 46))
            button.setFrameOrigin(NSPoint(x: x, y: 11))
            x += 56
            tools[tool] = button
            top.addSubview(button)
        }
        x += 14
        for n in Ink.all.indices {
            let dot = Dot(NSRect(x: x, y: 23, width: 22, height: 22), Ink.all[n], nil, Ink.names[n]) { [weak self] in self?.canvas.dress(color: n); self?.show() }
            colors.append(dot)
            top.addSubview(dot)
            x += 26
        }
        x += 12
        for (n, name) in ["Small", "Medium", "Large"].enumerated() {
            let button = Soft.make("", .tool, symbol: "circle.fill", hint: name, high: 30) { [weak self] in self?.canvas.dress(size: n); self?.show() }
            button.image = button.image?.withSymbolConfiguration(.init(pointSize: [5, 9, 14][n], weight: .regular))
            button.setFrameSize(NSSize(width: 28, height: 30))
            button.setFrameOrigin(NSPoint(x: x, y: 19))
            sizes.append(button)
            top.addSubview(button)
            x += 29
        }
        x += 12
        let back = Soft.make("", .tool, symbol: "arrow.uturn.backward", hint: "Undo (⌘Z)", high: 30) { [weak self] in self?.undo() }
        let again = Soft.make("", .tool, symbol: "arrow.uturn.forward", hint: "Redo (⇧⌘Z)", high: 30) { [weak self] in self?.redo() }
        for button in [back, again] { button.setFrameSize(NSSize(width: 32, height: 30)); button.setFrameOrigin(NSPoint(x: x, y: 19)); top.addSubview(button); x += 34 }
        (self.back, self.again, across) = (back, again, x)

        let title = label("Background", size: 12, color: Look.soft)
        title.frame = NSRect(x: 18, y: 20, width: 74, height: 16)
        foot.addSubview(title)
        x = 96
        for n in Ground.names.indices {
            let dot = Dot(NSRect(x: x, y: 17, width: 22, height: 22), Ground.colors[n].0, n == 0 ? nil : Ground.colors[n].1, Ground.names[n], none: n == 0) { [weak self] in self?.ground(n) }
            grounds.append(dot)
            foot.addSubview(dot)
            x += 27
        }
        let seek = Soft.make("Hide private things", symbol: "eye.slash", hint: "Finds e-mail addresses, phone and card numbers, passwords and keys, and covers them") { [weak self] in self?.seekPrivate() }
        let read = Soft.make("Copy text", symbol: "text.viewfinder", hint: "Copies the words in the picture") { [weak self] in self?.readWords() }
        let copy = Soft.make("Copy", symbol: "doc.on.doc", hint: "Copy the picture (⌘C)") { [weak self] in self?.copyAll() }
        let done = Soft.make("Done", .main, hint: "Copy and save it as chosen in the settings, and close (⌘S)") { [weak self] in self?.done() }
        seek.setFrameOrigin(NSPoint(x: x + 14, y: 14))
        read.setFrameOrigin(NSPoint(x: seek.frame.maxX + 8, y: 14))
        for view in [seek, read, copy, done] as [NSView] { foot.addSubview(view) }
        (self.seek, self.read, ends) = (seek, read, [copy, done])
    }
    private var across: CGFloat = 0, ends: [Soft] = []

    private func place() {
        guard let root = window?.contentView else { return }
        let size = root.bounds.size
        top.frame = NSRect(x: 0, y: 0, width: size.width, height: Self.topHigh)
        foot.frame = NSRect(x: 0, y: size.height - Self.footHigh, width: size.width, height: Self.footHigh)
        scroll.frame = NSRect(x: 0, y: Self.topHigh, width: size.width, height: size.height - Self.topHigh - Self.footHigh)
        let start = max(76, ((size.width - across) / 2).rounded())                   // (not under the window's three buttons)
        top.bounds.origin.x = -start
        guard ends.count == 2 else { return }
        ends[1].setFrameOrigin(NSPoint(x: size.width - 16 - ends[1].frame.width, y: 14))
        ends[0].setFrameOrigin(NSPoint(x: ends[1].frame.minX - 8 - ends[0].frame.width, y: 14))
        placeWords()
        if !fitted { fit() }
    }
    /// All of it in the window; a long page as wide as the window, from its top.
    func fit() {
        let size = canvas.frame.size, room = scroll.bounds.insetBy(dx: 20, dy: 20).size
        guard size.width > 0, size.height > 0, room.width > 0, room.height > 0 else { return }
        let all = min(room.width / size.width, room.height / size.height), wide = room.width / size.width, most = 1 / shot.unit
        let part = min(size.height > size.width * 2.5 ? max(all, min(wide, most * 0.75)) : all, most)
        scroll.magnification = max(part, 0.02)
        canvas.scroll(.zero)
        fitted = window?.isVisible ?? false
    }

    private func show() {
        for (tool, button) in tools { button.isOn = canvas.tool == tool }
        for (n, dot) in colors.enumerated() { dot.isOn = canvas.color == n }
        for (n, button) in sizes.enumerated() { button.isOn = canvas.size == n }
        for (n, dot) in grounds.enumerated() { dot.isOn = sheet.ground == n }
        back?.isEnabled = !past.isEmpty
        again?.isEnabled = !ahead.isEmpty
    }
    /// A line over the bottom of the picture, that goes by itself. Clicks go through it.
    func say(_ text: String, warm: Bool = false, seconds: Double = 5) {
        (said.stringValue, said.textColor, words.isHidden) = (text, warm ? Look.warm : Look.ink, text.isEmpty)
        placeWords()
        turn += 1
        let now = turn
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [weak self] in MainActor.assumeIsolated { if let self, self.turn == now { self.words.isHidden = true } } }
        if window?.isVisible == true { NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue]) }
    }
    private func placeWords() {
        guard let room = window?.contentView?.bounds else { return }
        let wide = min(ceil(said.attributedStringValue.size().width) + 6, room.width - 60)
        words.frame = NSRect(x: ((room.width - wide - 32) / 2).rounded(), y: room.height - Self.footHigh - 42, width: wide + 32, height: 30)
        said.frame = NSRect(x: 16, y: 7, width: wide, height: 16)
    }

    // --- what is done

    func pick(_ tool: Tool) {
        canvas.pick(tool)
        say(tool.hint)
        show()
    }
    private func ground(_ n: Int) {
        canvas.settle()
        var next = sheet
        next.ground = n
        change(next)
        fit()
    }
    private func did(_ old: Sheet) { past.append(old); if past.count > 200 { past.removeFirst() }; ahead = []; show() }
    func change(_ next: Sheet) {
        guard next != sheet else { return }
        let old = sheet
        canvas.put(next)
        did(old)
    }
    func undo() { canvas.settle(); if let old = past.popLast() { ahead.append(sheet); step(old) } }
    func redo() { canvas.settle(); if let next = ahead.popLast() { past.append(sheet); step(next) } }
    private func step(_ to: Sheet) {
        let size = canvas.frame.size
        canvas.put(to)
        if canvas.frame.size != size { fit() }
        show()
    }

    func seekPrivate() {
        guard !busy else { return }
        busy = true
        seek?.isEnabled = false
        say(Ready.words("Looking for private things…"), seconds: Job.patience(painter.image))
        Task {
            let reading = await Job.read(painter.image, correct: false)
            busy = false
            seek?.isEnabled = true
            let (then, ending) = (then, ending)
            (self.then, self.ending) = (nil, nil)
            guard let reading else { return say("The picture couldn't be read. Nothing is hidden", warm: true, seconds: 8) }
            say(Editor.found(cover(reading.hide)), seconds: 8)
            then?()
            if let ending {
                done(copies: ending == board.changeCount || shot.isOn(board))
            }
        }
    }
    /// Covers what isn't covered yet. -> how many places
    @discardableResult
    func cover(_ places: [Reading.Hidden]) -> Int {
        canvas.settle()
        let next = Editor.cover(places, on: sheet)
        change(next)
        return places.count
    }
    static func cover(_ places: [Reading.Hidden], on sheet: Sheet) -> Sheet {
        var next = sheet
        for one in places where !next.marks.contains(where: { $0.kind == .hide && $0.box.insetBy(dx: -1, dy: -1).contains(one.box) }) {
            next.add(Mark(id: next.next, kind: .hide, from: one.box.origin, to: CGPoint(x: one.box.maxX, y: one.box.maxY)))
        }
        return next
    }
    static func found(_ count: Int) -> String { count == 0 ? "Found nothing private. Look yourself before you share it" : "Hid \(count == 1 ? "1 thing" : "\(count) things"). Look it over before you share it" }

    /// The words that are still seen: not what is hidden or cut away. (Arrows and the like are left out, they only get in the way.)
    func readWords() {
        guard !waits({ [weak self] in self?.readWords() }) else { return }
        canvas.settle()
        var only = sheet
        only.marks.removeAll { $0.kind != .hide }
        only.ground = 0
        if let image = painter.result(only) { onRead?(image) }
    }
    func copyAll() {
        guard !waits({ [weak self] in self?.copyAll() }) else { return }
        canvas.settle()
        if let image = painter.result(sheet) { onCopy?(image); say("Copied") }
    }
    func done(copies: Bool = true) {
        guard !isDone, !waits(nil) else { return }
        canvas.settle()
        guard let image = painter.result(sheet) else { return say("The picture couldn't be made", warm: true) }
        (isDone, self.copies) = (true, copies)
        (shot.sheet, saved) = (sheet, sheet)
        end()
        onDone?(self, image)
    }

    /// While private things are looked for nothing leaves the window: it would leave with them.
    /// nil: Done, which comes last.
    func waits(_ job: (() -> Void)?) -> Bool {
        guard busy else { return false }
        let count = board.changeCount
        if job == nil { ending = count } else {
            then = { [weak self] in if self?.board.changeCount == count { job?() } else { self?.say("You copied something else meanwhile. That stays", warm: true) } }
        }
        say(Ready.words("Looking for private things first…"), seconds: Job.patience(painter.image))
        return true
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        canvas.settle()
        guard changed, !isDone else { return true }
        let ask = NSAlert()
        ask.messageText = "Keep what you drew?"
        ask.informativeText = "Without it, the picture stays as it was."
        for title in ["Keep it", "Don't keep it", "Go on drawing"] { ask.addButton(withTitle: title) }
        ask.beginSheetModal(for: window) { [weak self] answer in
            guard let self else { return }
            if answer == .alertFirstButtonReturn { self.done() } else if answer == .alertSecondButtonReturn { self.saved = self.sheet; self.window.close() }
        }
        return false
    }
    func windowWillClose(_ notification: Notification) {
        if let keys { NSEvent.removeMonitor(keys) }
        keys = nil
        if !isDone { isDone = true; onDone?(self, nil) }
    }
    private func end() { window.delegate = nil; if let keys { NSEvent.removeMonitor(keys) }; keys = nil; window.orderOut(nil); window.contentView = nil }

    /// Mint ends while the window is open with something new on it.
    func rest() -> Sheet? { canvas.settle(); return (changed || busy) && !isDone ? sheet : nil }
    var isEnding: Bool { ending != nil }            // Done was clicked, and waits for the private things
    /// Mint ends: where what is on it goes. Something newer on the clipboard stays, and then the drawing gets a file, or it would be lost.
    func way(_ after: Shot.After) -> Shot.After {
        if isEnding { return ending == board.changeCount || shot.isOn(board) ? after : .save }
        guard shot.isOn(board) else { return .save }
        return after == .copy ? .copy : busy ? .both : .save                          // (what isn't covered yet doesn't stay there)
    }

    /// No menu bar of its own, so the usual shortcuts are done by hand.
    private func listen() {
        guard keys == nil else { return }
        keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self, event.window === self.window, self.window.attachedSheet == nil else { return event }
            return self.key(event) ? nil : event
        }
    }
    func key(_ event: NSEvent) -> Bool {
        let held = event.modifierFlags.intersection([.command, .option, .control, .shift]), letter = (event.charactersIgnoringModifiers ?? "").lowercased(), types = window.firstResponder is NSText
        if types {
            let edits = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)), "a": #selector(NSText.selectAll(_:))]
            if held == .command, let edit = edits[letter] { return NSApp.sendAction(edit, to: nil, from: nil) }
            if held == .command, letter == "s" { done(); return true }
            if letter == "z", held == .command || held == [.command, .shift] {
                let back = window.firstResponder?.undoManager
                if held == .command, back?.canUndo == true { back?.undo() } else if held != .command, back?.canRedo == true { back?.redo() }
                return true
            }
            return false
        }
        switch (held, letter) {
        case (.command, "z"): undo()
        case ([.command, .shift], "z"): redo()
        case (.command, "c"): copyAll()
        case (.command, "s"): done()
        case (.command, "w"): window.performClose(nil)
        case (.command, "0"): fit()
        case (.command, "="), (.command, "+"), ([.command, .shift], "+"), ([.command, .shift], "="): scroll.magnification *= 1.25
        case (.command, "-"): scroll.magnification /= 1.25
        case ([], _), (.shift, _):
            let step: CGFloat = (held == .shift ? 10 : 1) * shot.unit
            switch event.keyCode {
            case 51, 117: return canvas.remove()
            case 53: if !canvas.unpick() { window.performClose(nil) }
            case 36, 76: if canvas.tool == .cut { pick(.arrow) } else { done() }
            case 123: return canvas.nudge(-step, 0)
            case 124: return canvas.nudge(step, 0)
            case 125: return canvas.nudge(0, step)
            case 126: return canvas.nudge(0, -step)
            default:
                guard held.isEmpty, let tool = Tool.allCases.first(where: { $0.key == letter }) else { return false }
                pick(tool)
            }
        default: return false
        }
        return true
    }
}

/// Shown, but never in the way of the pointer.
private final class Quiet: Flat { override func hitTest(_ point: NSPoint) -> NSView? { nil } }
/// Tells when the window has another size.
private final class Room: Flat {
    var onSize: (() -> Void)?
    override func setFrameSize(_ size: NSSize) { super.setFrameSize(size); onSize?() }
}
/// Keeps a small picture in the middle of a big window.
private final class Middle: NSClipView {
    override func constrainBoundsRect(_ proposed: NSRect) -> NSRect {
        var rect = super.constrainBoundsRect(proposed)
        guard let size = documentView?.frame.size else { return rect }
        if rect.width > size.width { rect.origin.x = (size.width - rect.width) / 2 }
        if rect.height > size.height { rect.origin.y = (size.height - rect.height) / 2 }
        return rect
    }
}

/// A round of colour to click.
@MainActor
final class Dot: NSView {
    private let job: () -> Void, ring = CALayer()
    var isOn = false { didSet { ring.borderColor = CGColor(gray: 1, alpha: isOn ? 0.95 : 0); setAccessibilityValue(isOn) } }

    init(_ frame: NSRect, _ color: NSColor, _ deep: NSColor?, _ name: String, none: Bool = false, _ job: @escaping () -> Void) {
        self.job = job
        super.init(frame: frame)
        wantsLayer = true
        let wash = CAGradientLayer()
        wash.frame = bounds.insetBy(dx: 4, dy: 4)
        wash.cornerRadius = wash.frame.width / 2
        wash.colors = none ? [CGColor(gray: 1, alpha: 0.05), CGColor(gray: 1, alpha: 0.05)] : [color.cgColor, (deep ?? color).cgColor]
        (wash.borderWidth, wash.borderColor) = (1, CGColor(gray: 1, alpha: none ? 0.4 : 0.18))
        layer?.addSublayer(wash)
        if none {
            let line = CAShapeLayer(), path = CGMutablePath()
            path.move(to: CGPoint(x: wash.frame.minX + 3, y: wash.frame.minY + 3))
            path.addLine(to: CGPoint(x: wash.frame.maxX - 3, y: wash.frame.maxY - 3))
            (line.path, line.strokeColor, line.lineWidth) = (path, CGColor(gray: 1, alpha: 0.5), 1)
            layer?.addSublayer(line)
        }
        (ring.frame, ring.cornerRadius, ring.borderWidth, ring.borderColor) = (bounds, bounds.width / 2, 2, CGColor(gray: 1, alpha: 0))
        layer?.addSublayer(ring)
        toolTip = name
        setAccessibilityElement(true)
        setAccessibilityRole(.radioButton)
        setAccessibilityLabel(name)
    }
    required init?(coder: NSCoder) { nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { job() }
    override func accessibilityPerformPress() -> Bool { job(); return true }
}
