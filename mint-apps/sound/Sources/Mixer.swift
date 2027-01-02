// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window: the Mac's own volume and what it plays on, then a row for every app.

import AppKit
import CoreAudio

/// What the window shows. Made anew at every change; the rows that stay the same are left alone.
struct Sight: Equatable {
    var output: Device?, devices: [Device] = [], level: Double?, muted = false, boost = 1.0, lines: [Line] = [], state = Picture.State.fine
    var changed: Bool { boost > 1 || lines.contains { $0.want.isChanged($0.key) } }
}

@MainActor
protocol MixerOwner: AnyObject {
    func move(_ key: String, to level: Double)
    func mute(_ key: String)
    func back(_ key: String)
    func allBack()
    func play(_ key: String, on output: String)
    func keep(_ key: String, _ on: Bool)
    func add() -> NSMenu
    func main(_ level: Double)
    func mainMute()
    func boost(_ by: Double)
    func use(_ device: Device)
    func options()
    func allow()
    func closed()
}

private final class Flat: NSView { override var isFlipped: Bool { true } }

@MainActor
final class Mixer: NSObject {
    static let wide: CGFloat = 336, edge: CGFloat = 16, row: CGFloat = 54, most = 7
    private unowned let owner: MixerOwner
    private var panel: GlassPanel?
    private let page = Flat(), list = Flat(), scroll = NSScrollView()
    private lazy var head = Head(owner)
    private var rows: [String: Row] = [:], order: [String] = []
    private let empty = label("Nothing plays right now.\nApps show up here when they make a sound.", size: 12.5, color: Look.soft)
    private let note = NSView(), noteWords = label("", size: 12, color: Look.ink)
    private lazy var allow = Word("Open System Settings", main: true) { [weak self] in self?.owner.allow() }
    private lazy var plus = Word("+  Add an app or website") { [weak self] in self?.add() }
    private lazy var reset = Sign("arrow.counterclockwise", "Everything back to 100 %") { [weak self] in self?.owner.allBack() }
    private lazy var gear = Sign("gearshape.fill", "Mint Sound's settings") { [weak self] in self?.close(); self?.owner.options() }
    private let lines = [CALayer(), CALayer()]
    private var keys: Any?, outside: Any?, top = NSPoint.zero, closedAt = -1.0
    private(set) var sight = Sight()

    init(_ owner: MixerOwner) { self.owner = owner; super.init() }
    var isOpen: Bool { panel?.isVisible == true }
    /// A click on the sign in the menu bar closes the window by itself, as a click outside: it must not open it again.
    var justClosed: Bool { ProcessInfo.processInfo.systemUptime - closedAt < 0.25 }

    private func make() -> GlassPanel {
        let panel = GlassPanel(keys: true)
        panel.setAccessibilityTitle("Mint Sound")
        panel.title = "Mint Sound"
        page.wantsLayer = true
        panel.glass.addSubview(page)
        for line in lines { line.backgroundColor = NSColor.white.withAlphaComponent(0.1).cgColor; page.layer?.addSublayer(line) }
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.scrollerStyle = .overlay
        scroll.documentView = list
        for text in [empty, noteWords] { text.maximumNumberOfLines = 0; text.lineBreakMode = .byWordWrapping }
        empty.alignment = .center
        note.wantsLayer = true
        note.layer?.cornerRadius = 10
        note.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.08).cgColor
        note.addSubview(noteWords)
        note.addSubview(allow)
        for view in [head, note, scroll, empty, plus, reset, gear] as [NSView] { page.addSubview(view) }
        NotificationCenter.default.addObserver(forName: NSWindow.didResignKeyNotification, object: panel, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.close() }
        }
        return panel
    }

    // --- showing

    /// `under`: the sign in the menu bar. Without one: at the top right, where macOS has its own.
    func show(_ sight: Sight, under: NSRect?, on screen: NSScreen?) {
        let panel = self.panel ?? make()
        self.panel = panel
        order = []
        fill(sight)
        guard let room = (screen ?? NSScreen.main)?.visibleFrame else { return }
        let left = (under?.midX ?? room.maxX) - Mixer.wide / 2
        top = NSPoint(x: min(max(left, room.minX + 8), room.maxX - Mixer.wide - 8).rounded(), y: min(under?.minY ?? room.maxY, room.maxY) - 6)
        list.scroll(NSPoint.zero)
        panel.show(frame)
        panel.makeKey()
        panel.makeFirstResponder((order.first { $0 != Own.key } ?? order.first).flatMap { rows[$0]?.slide } ?? head.slide)
        panel.recalculateKeyViewLoop()
        listen()
    }
    private var frame: NSRect { NSRect(x: top.x, y: top.y - page.frame.height, width: page.frame.width, height: page.frame.height) }

    func renew(_ sight: Sight) {
        guard isOpen, sight != self.sight else { return }
        let old = page.frame.height, before = Set(order)
        fill(sight)
        if Set(order) != before { panel?.recalculateKeyViewLoop() }
        if page.frame.height != old { panel?.setFrame(frame, display: true) }
    }

    func forget(_ key: String) { order.removeAll { $0 == key } }

    /// Its content. -> How big it is.
    @discardableResult
    func fill(_ sight: Sight) -> NSSize {
        self.sight = sight
        let wide = Mixer.wide, edge = Mixer.edge
        head.show(sight)
        head.frame = NSRect(x: 0, y: 6, width: wide, height: Head.high)
        var y = head.frame.maxY + 6
        lines[0].frame = NSRect(x: edge, y: y, width: wide - 2 * edge, height: 1)
        y += 1
        y = tell(sight.state, y)

        let gone = Set(rows.keys).subtracting(sight.lines.map(\.key))
        for key in gone { rows.removeValue(forKey: key)?.removeFromSuperview() }
        for (n, line) in sight.lines.enumerated() {
            let row = rows[line.key] ?? Row(line.key, owner)
            if rows[line.key] == nil { rows[line.key] = row; list.addSubview(row) }
            row.show(line, sight)
            row.frame = NSRect(x: 0, y: CGFloat(n) * Mixer.row, width: wide, height: Mixer.row)
        }
        order = sight.lines.map(\.key)
        let many = CGFloat(order.count) * Mixer.row, seen = order.count > Mixer.most ? (CGFloat(Mixer.most) + 0.5) * Mixer.row : many
        list.frame = NSRect(x: 0, y: 0, width: wide, height: many)
        scroll.frame = NSRect(x: 0, y: y + (order.isEmpty ? 0 : 5), width: wide, height: seen)
        if !order.isEmpty { y += seen + 10 }
        empty.isHidden = order.contains { $0 != Own.key }            // (Mint's own row alone: the others are still to come)
        if !empty.isHidden {
            let high = ceil(empty.cell?.cellSize(forBounds: NSRect(x: 0, y: 0, width: wide - 48, height: 400)).height ?? 34), above: CGFloat = order.isEmpty ? 20 : 6
            empty.frame = NSRect(x: 24, y: y + above, width: wide - 48, height: high)
            y += high + above + 20
        }
        lines[1].frame = NSRect(x: edge, y: y, width: wide - 2 * edge, height: 1)
        reset.isHidden = !sight.changed
        plus.setFrameOrigin(NSPoint(x: edge - 4, y: y + 8))
        reset.setFrameOrigin(NSPoint(x: wide - edge - 24 - 30, y: y + 9))
        gear.setFrameOrigin(NSPoint(x: wide - edge - 24, y: y + 9))
        y += 42
        page.frame = NSRect(x: 0, y: 0, width: wide, height: y)
        return page.frame.size
    }

    /// What stands in the way, in plain words.
    private func tell(_ state: Picture.State, _ y: CGFloat) -> CGFloat {
        note.isHidden = state == .fine
        guard state != .fine else { return y }
        let words: [Picture.State: String] = [
            .asking: "macOS asks if Mint may record system audio. Press Allow: that is its name for changing an app's volume. Nothing is recorded.",
            .refused: "macOS doesn't let Mint change the volume of apps yet. Switch Hey Mint on under Screen & System Audio Recording. Nothing is recorded.",
            .several: "\(sight.output?.name ?? "This output") plays on several outputs at once. There, macOS can't change one app alone: choose another output above."]
        noteWords.stringValue = words[state] ?? ""
        let wide = Mixer.wide - 2 * Mixer.edge
        let high = ceil(noteWords.cell?.cellSize(forBounds: NSRect(x: 0, y: 0, width: wide - 24, height: 400)).height ?? 48)
        allow.isHidden = state != .refused
        let button: CGFloat = state == .refused ? 34 : 0
        note.frame = NSRect(x: Mixer.edge, y: y + 10, width: wide, height: high + 20 + button)
        noteWords.frame = NSRect(x: 12, y: 10 + button, width: wide - 24, height: high)
        allow.setFrameOrigin(NSPoint(x: 10, y: 10))
        return note.frame.maxY + 4
    }

    private func add() {
        owner.add().popUp(positioning: nil, at: NSPoint(x: plus.frame.minX, y: plus.frame.maxY + 4), in: page)
    }

    // --- closing

    private func listen() {
        if keys == nil {
            keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
                guard let self, event.window === self.panel else { return event }
                let command = event.modifierFlags.intersection([.command, .option, .control]) == .command
                guard event.keyCode == 53 || command && event.charactersIgnoringModifiers?.lowercased() == "w" else { return event }
                self.close()
                return nil
            }
        }
        if outside == nil {
            outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in MainActor.assumeIsolated { self?.close() } }
        }
    }
    func close() {
        guard isOpen else { return }
        for monitor in [keys, outside].compactMap({ $0 }) { NSEvent.removeMonitor(monitor) }
        (keys, outside) = (nil, nil)
        closedAt = ProcessInfo.processInfo.systemUptime
        head.slide.letGo()
        panel?.hide()
        for row in rows.values { row.removeFromSuperview() }         // (nothing moves and no icons stay in memory while it is closed)
        (rows, order) = ([:], [])
        owner.closed()
    }

    // --- for the checks
    func view(_ sight: Sight) -> NSView {
        let panel = self.panel ?? make()
        self.panel = panel
        panel.setContentSize(fill(sight))
        return panel.glass
    }
    func row(_ key: String) -> Row? { rows[key] }
    var keysShown: [String] { order }
    var chips: [Chip] { head.chips }
}

/// A soft button with words.
@MainActor
final class Word: NSButton {
    private var job: (() -> Void)?
    init(_ words: String, main: Bool = false, _ job: @escaping () -> Void) {
        super.init(frame: .zero)
        self.job = job
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 13
        layer?.backgroundColor = (main ? Look.mint : NSColor.white.withAlphaComponent(0.1)).cgColor
        (target, action) = (self, #selector(go))
        let color = main ? NSColor.black.withAlphaComponent(0.85) : Look.ink
        attributedTitle = NSAttributedString(string: words, attributes: [.font: NSFont.systemFont(ofSize: 11.5, weight: .medium), .foregroundColor: color])
        setFrameSize(NSSize(width: ceil(attributedTitle.size().width) + 24, height: 26))
    }
    required init?(coder: NSCoder) { nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 13, yRadius: 13).fill() }
    @objc private func go() { job?() }
}

/// What every row has: a picture, a name, a number, the slider, and a button for silence.
@MainActor
class Strip: NSView {
    static let left: CGFloat = 56, right = Mixer.wide - 48
    let icon = NSImageView(frame: NSRect(x: Mixer.edge, y: 12, width: 30, height: 30))
    let name = label("", size: 12.5, weight: .medium), number = label("", size: 11.5, color: Look.soft)
    let slide: Slide
    private(set) lazy var silence = Sign("speaker.wave.2.fill", "Silent") { [weak self] in self?.slide.onMute?() }
    override var isFlipped: Bool { true }

    init(main: Bool) {
        slide = Slide(main: main)
        super.init(frame: NSRect(x: 0, y: 0, width: Mixer.wide, height: Mixer.row))
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.setAccessibilityElement(false)
        number.font = .monospacedDigitSystemFont(ofSize: 11.5, weight: .regular)
        number.alignment = .right
        slide.frame = NSRect(x: Strip.left - 2, y: 27, width: Strip.right - Strip.left + 2, height: Slide.high)
        silence.setFrameOrigin(NSPoint(x: Mixer.wide - Mixer.edge - 24, y: 25))
        number.frame = NSRect(x: Strip.right - 60, y: 8, width: 60, height: 15)
        for view in [icon, name, number, slide, silence] as [NSView] { addSubview(view) }
    }
    required init?(coder: NSCoder) { nil }

    func put(_ level: Double, muted: Bool, number words: String, of who: String) {
        if !slide.isHeld { slide.set(level) }
        slide.muted = muted
        number.stringValue = words
        slide.setAccessibilityLabel(who + " volume")
        silence.put(muted || level == 0 ? "speaker.slash.fill" : level < 0.5 ? "speaker.wave.1.fill" : "speaker.wave.2.fill",
                    muted ? "Let \(who) be heard" : "Make \(who) silent", strong: muted)
    }
}

/// One of the boosts to choose from.
@MainActor
final class Chip: NSButton {
    private var job: (() -> Void)?
    private(set) var isOn = false
    init(_ job: @escaping () -> Void) {
        super.init(frame: NSRect(x: 0, y: 0, width: 50, height: 22))
        self.job = job
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 11
        (target, action) = (self, #selector(go))
        setAccessibilityRole(.radioButton)
    }
    required init?(coder: NSCoder) { nil }
    /// `strong`: louder than the Mac is by itself, in the colour the sliders have there.
    func put(_ words: String, on: Bool, strong: Bool, can: Bool) {
        (isOn, isEnabled) = (on, can)
        let color = on ? strong ? Look.over : NSColor.white.withAlphaComponent(0.24) : NSColor.white.withAlphaComponent(0.08)
        layer?.backgroundColor = color.cgColor
        let ink = on ? strong ? NSColor.black.withAlphaComponent(0.85) : Look.ink : Look.soft
        attributedTitle = NSAttributedString(string: words, attributes: [.font: NSFont.monospacedDigitSystemFont(ofSize: 11, weight: on ? .semibold : .medium), .foregroundColor: ink])
        alphaValue = can ? 1 : 0.45
        setAccessibilityLabel(strong ? "Boost to " + words : "No boost")
        setAccessibilityValue(NSNumber(value: on ? 1 : 0))
    }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 11, yRadius: 11).fill() }
    @objc private func go() { job?() }
}

/// The Mac's own volume, and what it plays on. Under it the boost: buttons and not a longer slider, so that pulling the slider to its end is never a shock.
@MainActor
final class Head: Strip {
    static let high = Mixer.row + 32
    private unowned let owner: MixerOwner
    private var sight = Sight()
    private let words = label("Boost", size: 11.5, color: Look.soft)
    private(set) lazy var chips = Boost.steps.indices.map { n in Chip { [weak self] in self.map { $0.owner.boost($0.shown[n]) } } }
    private var shown = Boost.steps
    private lazy var pick = Sign("chevron.up.chevron.down", "Choose what the Mac plays on", size: 20) { [weak self] in self?.choose() }

    init(_ owner: MixerOwner) {
        self.owner = owner
        super.init(main: true)
        slide.onMove = { owner.main($0) }
        slide.onMute = { owner.mainMute() }
        icon.contentTintColor = Look.ink
        addSubview(pick)
        words.frame = NSRect(x: Mixer.edge, y: Mixer.row + 5, width: 38, height: 15)
        addSubview(words)
        for (n, chip) in chips.enumerated() {
            chip.setFrameOrigin(NSPoint(x: 54 + CGFloat(n) * 54, y: Mixer.row + 1))
            addSubview(chip)
        }
        name.addGestureRecognizer(NSClickGestureRecognizer(target: self, action: #selector(choose)))
    }
    required init?(coder: NSCoder) { nil }

    func show(_ sight: Sight) {
        self.sight = sight
        let device = sight.output, can = sight.level != nil
        icon.image = NSImage(systemSymbolName: device?.symbol ?? "speaker.slash", accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 17, weight: .medium))
        name.stringValue = device?.name ?? "No output"
        let wide = min(name.cell?.cellSize.width ?? 0, Strip.right - Strip.left - 24 - (can ? 48 : 0))
        name.frame = NSRect(x: Strip.left, y: 7, width: ceil(wide), height: 17)
        pick.setFrameOrigin(NSPoint(x: name.frame.maxX + 2, y: 5))
        pick.isHidden = sight.devices.count < 2
        slide.isEnabled = can
        let level = sight.level ?? 1
        put(level, muted: sight.muted, number: can ? (sight.muted ? "Silent" : "\(Int((level * 100).rounded())) %") : "", of: "the Mac")
        silence.isHidden = !can
        slide.toolTip = can ? nil : "\(name.stringValue) has no volume of its own that a Mac can change. Its remote has."
        show(boost: sight.boost)
    }

    /// One that was asked for by voice, such as 250 %, takes the place of the button next to it.
    private func show(boost by: Double) {
        shown = Boost.steps
        if !shown.contains(by), let near = shown.indices.dropFirst().min(by: { abs(shown[$0] - by) < abs(shown[$1] - by) }) { shown[near] = by }
        let can = sight.output.map { !$0.isSeveral } ?? false
        words.textColor = by > 1 ? Look.over : Look.soft
        for (chip, step) in zip(chips, shown) {
            chip.put(step == 1 ? "Off" : Boost.words(step), on: step == by, strong: step > 1, can: can)
            chip.toolTip = !can ? "Not on several outputs at once." : step == 1 ? "As loud as the Mac is by itself"
                : "Makes everything louder than the Mac's own volume allows, for when a video or a call is too quiet. Turn headphones down first."
        }
    }

    @objc private func choose() {
        guard !pick.isHidden else { return }
        let menu = NSMenu()
        for device in sight.devices {
            let item = Item(device.name) { [weak self] in self?.owner.use(device) }
            item.image = NSImage(systemSymbolName: device.symbol, accessibilityDescription: nil)
            item.state = device.id == sight.output?.id ? .on : .off
            menu.addItem(item)
        }
        menu.popUp(positioning: nil, at: NSPoint(x: Strip.left - 20, y: 26), in: self)
    }
}

/// A line of a menu that knows what to do.
final class Item: NSMenuItem {
    private var job: (() -> Void)?
    init(_ title: String, _ job: @escaping () -> Void) {
        super.init(title: title, action: #selector(go), keyEquivalent: "")
        (self.job, target) = (job, self)
    }
    required init(coder: NSCoder) { super.init(coder: coder) }
    @objc private func go() { job?() }
}

/// One app.
@MainActor
final class Row: Strip {
    private unowned let owner: MixerOwner
    let key: String
    private let bars = Bars()
    private var line: Line?, devices: [Device] = [], usual = "", pid: Int32 = -1
    private(set) lazy var more = Sign("ellipsis", "More", size: 20) { [weak self] in self?.choose() }

    init(_ key: String, _ owner: MixerOwner) {
        (self.key, self.owner) = (key, owner)
        super.init(main: false)
        slide.onMove = { owner.move(key, to: $0) }
        slide.onMute = { owner.mute(key) }
        slide.onBack = { owner.back(key) }
        addSubview(bars)
        addSubview(more)
        more.setFrameOrigin(NSPoint(x: Mixer.wide - Mixer.edge - 22, y: 4))
    }
    required init?(coder: NSCoder) { nil }

    func show(_ line: Line, _ sight: Sight) {
        (self.line, devices) = (line, sight.devices.filter { !$0.isSeveral })
        usual = sight.output?.name ?? ""
        if pid != line.pid || icon.image == nil { pid = line.pid; icon.image = Row.picture(line) }
        icon.alphaValue = line.runs ? 1 : 0.55
        let part = line.isCall ? "a call" : !line.browser.isEmpty ? "in " + Row.short(line.browser) : line.output
        let words = NSMutableAttributedString(string: line.name, attributes: [.font: NSFont.systemFont(ofSize: 12.5, weight: .medium), .foregroundColor: Look.ink])
        if !part.isEmpty { words.append(NSAttributedString(string: "  " + part, attributes: [.font: NSFont.systemFont(ofSize: 11.5), .foregroundColor: Look.soft])) }
        let cut = NSMutableParagraphStyle()
        cut.lineBreakMode = .byTruncatingTail
        words.addAttribute(.paragraphStyle, value: cut, range: NSRange(location: 0, length: words.length))
        name.attributedStringValue = words
        let room = Strip.right - Strip.left - 20 - (line.failed || line.calmed || line.blind ? 104 : 52)
        name.frame = NSRect(x: Strip.left, y: 7, width: ceil(min(name.cell?.cellSize.width ?? 0, room)), height: 17)
        name.toolTip = part.isEmpty ? line.name : line.name + ", " + part
        bars.setFrameOrigin(NSPoint(x: name.frame.maxX + 5, y: 10))
        bars.set(line.plays && !line.want.muted && line.want.level > 0)
        let can = !line.isCall && !line.failed
        slide.isEnabled = can
        silence.isHidden = !can
        more.isHidden = !can
        number.frame = NSRect(x: Strip.right - 112, y: 8, width: 112, height: 15)
        let said = line.isCall ? "" : line.failed ? "can't be changed" : line.blind ? "not allowed yet" : line.want.muted ? "Silent" : line.calmed ? "lower: a call" : "\(line.want.percent) %"
        put(line.want.level, muted: line.want.muted, number: said, of: line.name)
        slide.toolTip = line.isCall ? "macOS keeps the volume of FaceTime's calls to itself. Change it with the Mac's volume above."
            : line.failed ? "macOS didn't let Mint Sound at this app's sound. Start the app anew."
            : line.blind ? "Mint isn't allowed to see which websites are open. Allow it in System Settings ▸ Privacy & Security ▸ Automation ▸ Hey Mint."
            : line.isOwn ? "How loud Mint answers you. Settings ▸ Voice ▸ Speaking has the same slider."
            : line.isSite ? "Counts while this website plays in Chrome, Brave, Edge or Safari. A browser makes one sound of all its tabs, so the others get this volume too meanwhile." : nil
        more.setAccessibilityLabel("More for " + line.name)
    }

    /// "Google Chrome" -> "Chrome": there is little room beside the website's name.
    static func short(_ browser: String) -> String {
        ["Google ", "Microsoft ", " Browser"].reduce(browser) { $0.replacingOccurrences(of: $1, with: "") }
    }
    static func picture(_ line: Line) -> NSImage? {
        if line.isCall, let place = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.apple.FaceTime") { return NSWorkspace.shared.icon(forFile: place.path) }
        if line.isOwn { return Row.mints }
        if line.isSite { return Logos.of(Sites.named(line.key)) }
        if line.pid == 0, let place = NSWorkspace.shared.urlForApplication(withBundleIdentifier: line.key) { return NSWorkspace.shared.icon(forFile: place.path) }
        return NSRunningApplication(processIdentifier: line.pid)?.icon
            ?? NSImage(systemSymbolName: "terminal.fill", accessibilityDescription: nil)?.withSymbolConfiguration(.init(paletteColors: [Look.soft]))
    }

    /// The app this one belongs to, wherever it is.
    private static var mints: NSImage? {
        let place = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "io.github.shivatmax.heymint")
        return place.map { NSWorkspace.shared.icon(forFile: $0.path) }
            ?? NSImage(systemSymbolName: "waveform", accessibilityDescription: nil)?.withSymbolConfiguration(.init(paletteColors: [Look.mint]))
    }

    /// What the button with the three dots has.
    func menu(_ line: Line) -> NSMenu {
        let menu = NSMenu()
        let back = Item("Back to 100 %") { [owner, key] in owner.back(key) }
        menu.autoenablesItems = false
        back.isEnabled = line.want.muted || line.want.level != 1
        menu.addItem(back)
        menu.addItem(Item(line.want.kept || line.isSite ? "Remove from the list" : "Keep in the list") { [owner, key] in owner.keep(key, !(line.want.kept || line.isSite)) })
        if devices.count > 1, !line.isOwn {
            menu.addItem(.separator())
            menu.addItem(.sectionHeader(title: "Play \(line.name) on"))
            let same = Item("The Mac's output" + (usual.isEmpty ? "" : " (\(usual))")) { [owner, key] in owner.play(key, on: "") }
            same.state = line.want.output.isEmpty ? .on : .off
            menu.addItem(same)
            for device in devices {
                let item = Item(device.name) { [owner, key] in owner.play(key, on: device.uid) }
                item.image = NSImage(systemSymbolName: device.symbol, accessibilityDescription: nil)
                item.state = device.uid == line.want.output ? .on : .off
                menu.addItem(item)
            }
        }
        return menu
    }
    private func choose() {
        guard let line else { return }
        menu(line).popUp(positioning: nil, at: NSPoint(x: more.frame.minX, y: more.frame.maxY + 4), in: self)
    }
}

/// The pictures of the websites: their own logos on a light tile, or a letter.
@MainActor
enum Logos {
    private static var made: [String: NSImage] = [:]
    static func of(_ site: Site) -> NSImage {
        if let here = made[site.key] { return here }
        let logo = site.logo.isEmpty ? nil : Bundle.main.resourceURL.flatMap { NSImage(contentsOf: $0.appendingPathComponent(site.logo + ".svg")) }
        let image = NSImage(size: NSSize(width: 30, height: 30), flipped: false) { all in
            let tile = all.insetBy(dx: 2, dy: 2)
            let shape = NSBezierPath(roundedRect: tile, xRadius: 6.5, yRadius: 6.5)
            guard let logo else {
                NSColor(hue: hue(site.name), saturation: 0.45, brightness: 0.75, alpha: 1).setFill()
                shape.fill()
                let letter = NSAttributedString(string: String(site.name.prefix(1)).uppercased(), attributes: [.font: NSFont.systemFont(ofSize: 15, weight: .bold), .foregroundColor: NSColor.white])
                let size = letter.size()
                letter.draw(at: NSPoint(x: all.midX - size.width / 2, y: all.midY - size.height / 2))
                return true
            }
            NSColor(white: 0.97, alpha: 1).setFill()
            shape.fill()
            let room = tile.insetBy(dx: 4.5, dy: 4.5), scale = min(room.width / max(1, logo.size.width), room.height / max(1, logo.size.height))
            let size = NSSize(width: logo.size.width * scale, height: logo.size.height * scale)
            logo.draw(in: NSRect(x: all.midX - size.width / 2, y: all.midY - size.height / 2, width: size.width, height: size.height))
            return true
        }
        made[site.key] = image
        return image
    }
    /// Always the same colour for the same name.
    private nonisolated static func hue(_ name: String) -> CGFloat { CGFloat(name.unicodeScalars.reduce(7) { ($0 * 31 + Int($1.value)) % 360 }) / 360 }
}
