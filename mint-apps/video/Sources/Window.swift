// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window: the videos on the left, the one that is picked on the right, and one big button. It is made when it is opened; the work
// goes on when it is closed.

import AppKit
import UniformTypeIdentifiers

@MainActor
final class ConvertWindow: NSObject, NSWindowDelegate {
    static let wide: CGFloat = 940, high: CGFloat = 660, side: CGFloat = 300, foot: CGFloat = 60, edge: CGFloat = 24
    private unowned let app: Convert
    private(set) var window: NSWindow?
    private let root = Catcher(frame: NSRect(x: 0, y: 0, width: wide, height: high))
    private var rows: [Row] = [], list = NSScrollView(), right = NSScrollView(), foot = Flat()
    private var picked: Item?, stage: Stage?, guess: NSTextField?, bar: Bar?, far: NSTextField?, whole: Bar?, wholeWords: NSTextField?, tryButton: Soft?, stopButton: Soft?, every: Soft?
    private let pictures = Pictures(), thumbs = Pictures()
    private var open = false, page = 0, spots: [ObjectIdentifier: Double] = [:], showsLog = false
    private var keys: Any?, later: DispatchWorkItem?
    private var inner: CGFloat { Self.wide - Self.side - 2 * Self.edge }

    init(_ app: Convert) { self.app = app }
    var isOpen: Bool { window != nil }

    func show() {
        make()
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }

    /// (apart, so that the checks can look at it without showing it)
    func make() {
        if window == nil {
            let made = NSWindow(contentRect: NSRect(x: 0, y: 0, width: Self.wide, height: Self.high), styleMask: [.titled, .closable, .miniaturizable, .fullSizeContentView], backing: .buffered, defer: true)
            made.title = "Mint Video"
            made.titleVisibility = .hidden
            made.titlebarAppearsTransparent = true
            made.appearance = NSAppearance(named: .darkAqua)
            made.backgroundColor = Look.ground
            made.isReleasedWhenClosed = false
            made.isMovableByWindowBackground = true
            made.delegate = self
            made.autorecalculatesKeyViewLoop = true
            made.contentView = root
            window = made
            root.onFiles = { [weak self] in self?.app.add($0) }
            made.center()
            listen()
            refresh()
        }
    }

    func close() { window?.close() }

    func windowWillClose(_ notification: Notification) {
        window?.makeFirstResponder(nil)
        later?.cancel()
        pictures.cancel()
        thumbs.cancel()
        stage?.stop()
        if let keys { NSEvent.removeMonitor(keys) }
        keys = nil
        root.subviews.forEach { $0.removeFromSuperview() }
        rows = []
        forget()
        (whole, wholeWords) = (nil, nil)
        (list, right, foot, drawn, picked) = (NSScrollView(), NSScrollView(), Flat(), nil, nil)
        window?.contentView = nil
        window = nil
        app.closed()
    }

    func windowDidMiniaturize(_ notification: Notification) { stage?.rest() }

    /// The right side is drawn afresh, or goes.
    private func forget() {
        (stage, guess, bar, far, tryButton, every, ends) = (nil, nil, nil, nil, nil, nil, nil)
        guard let old = shown else { return }
        shown = nil
        DispatchQueue.main.async { MainActor.assumeIsolated { old.end() } }        // (one of its controls may be what asked for this)
    }

    /// No menu bar of its own, so the usual shortcuts are done by hand.
    private func listen() {
        keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self, event.window === self.window, self.window?.attachedSheet == nil else { return event }
            let held = event.modifierFlags.intersection([.command, .option, .control, .shift]), typing = self.window?.firstResponder is NSText
            let letter = event.charactersIgnoringModifiers ?? ""
            if held == .command {
                let edits = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)), "a": #selector(NSText.selectAll(_:))]
                if let edit = edits[letter], typing, NSApp.sendAction(edit, to: nil, from: nil) { return nil }
                switch letter {
                case "w": self.window?.performClose(nil); return nil
                case "m": self.window?.miniaturize(nil); return nil
                case "o": self.choose(); return nil
                case "v":
                    let files = (NSPasteboard.general.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []).map(\.path)
                    if !files.isEmpty { self.app.add(files); return nil }
                default: break
                }
            }
            guard held.isEmpty, !typing, let picked = self.picked, let at = self.app.works.items.firstIndex(where: { $0 === picked }) else { return event }
            switch event.keyCode {
            case 125 where !(self.window?.firstResponder is NSControl): self.pick(self.app.works.items[min(at + 1, self.app.works.items.count - 1)]); return nil
            case 126 where !(self.window?.firstResponder is NSControl): self.pick(self.app.works.items[max(at - 1, 0)]); return nil
            case 51, 117: self.remove(picked); return nil
            default: return event
            }
        }
    }

    // --- what is on it

    func refresh() {
        guard window != nil else { return }
        let image = drawn?.item === picked ? stage?.image : nil
        stage?.stop()
        pictures.cancel()
        root.subviews.forEach { $0.removeFromSuperview() }
        rows = []
        forget()
        (whole, wholeWords) = (nil, nil)
        guard Engine.isHere else { return welcome() }
        guard !app.works.items.isEmpty else { return empty() }
        if picked == nil || !app.works.items.contains(where: { $0 === picked }) { picked = app.works.items.first }
        drawSide()
        drawRight(keeping: drawn?.item === picked ? image : nil)
        drawFoot()
        thumb()
    }

    /// One video changed: only what shows it is drawn again.
    func refresh(_ item: Item) {
        guard window != nil, let row = rows.first(where: { $0.item === item }) else { return }
        let shows = item === picked
        row.refresh()
        if shows, let bar, let far, item.state == .working || item.state == .waiting {
            bar.part = item.far.part
            bar.waits = item.isPaused
            far.stringValue = Row.words(item)
        } else if shows, drawn?.item !== item || drawn?.state != item.state || drawn?.paused != item.isPaused { drawRight() }
        drawFoot()
        thumb()
    }
    /// Its settings changed.
    func refresh(redraw item: Item) { if window != nil, item === picked { drawRight() } }
    private var drawn: (item: Item, state: Item.State, paused: Bool)?

    // --- before there is anything

    private func middle(_ views: [(NSView, CGFloat)]) {
        let high = views.reduce(0) { $0 + $1.0.frame.height + $1.1 }
        var y = (Self.high - high) / 2 - 10
        for (view, after) in views {
            view.setFrameOrigin(NSPoint(x: (Self.wide - view.frame.width) / 2, y: y))
            root.addSubview(view)
            y += view.frame.height + after
        }
    }

    private static func words(_ text: String, size: CGFloat = 13, weight: NSFont.Weight = .regular, color: NSColor = Look.soft, wide: CGFloat = 440) -> NSTextField {
        let line = label(text, size: size, weight: weight, color: color)
        line.alignment = .center
        line.maximumNumberOfLines = 0
        line.lineBreakMode = .byWordWrapping
        line.preferredMaxLayoutWidth = wide
        line.setFrameSize(NSSize(width: wide, height: ceil(line.sizeThatFits(NSSize(width: wide, height: 1000)).height)))
        return line
    }

    private static func sign(_ symbol: String) -> NSView {
        let sign = Flat(frame: NSRect(x: 0, y: 0, width: 64, height: 64)), wash = CAGradientLayer(), icon = NSImageView(frame: sign.bounds)
        sign.wantsLayer = true
        wash.frame = sign.bounds
        wash.cornerRadius = 18
        wash.cornerCurve = .continuous
        wash.colors = [NSColor(srgbRed: 0.98, green: 0.55, blue: 0.45, alpha: 1).cgColor, NSColor(srgbRed: 0.82, green: 0.30, blue: 0.38, alpha: 1).cgColor]
        (wash.startPoint, wash.endPoint) = (CGPoint(x: 0, y: 0), CGPoint(x: 1, y: 1))
        sign.layer?.addSublayer(wash)
        icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 28, weight: .medium))
        icon.contentTintColor = .white
        sign.addSubview(icon)
        return sign
    }

    /// The engine isn't there yet.
    private func welcome() {
        root.onFiles = { [weak self] in self?.app.add($0) }
        var views: [(NSView, CGFloat)] = [(Self.sign("film.stack"), 18), (Self.words("Mint Video", size: 22, weight: .semibold, color: Look.ink), 8)]
        if app.fetching {
            let bar = Bar(frame: NSRect(x: 0, y: 0, width: 300, height: 6))
            bar.part = app.fetched
            whole = bar
            let line = Self.words(app.fetched >= 1 ? "Checking it…" : "Getting the engine…")
            wholeWords = line
            let stop = Soft.make("Cancel") { [weak self] in self?.app.stopFetching() }
            stop.isHidden = app.fetched >= 1
            stopButton = stop
            views += [(line, 16), (bar, 20), (stop, 0)]
        } else {
            let waits = app.pending.count
            views.append((Self.words("It makes almost any video play anywhere, or take less space.\n\nThe work is done by HandBrake's engine, which is free and open source. It is fetched once, from HandBrake's own page: \(Engine.megabytes) MB."), 20))
            if let wrong = app.fetchWrong { views.append((Self.words(wrong + ".", color: Look.warm), 14)) }
            views.append((Soft.make("Get the engine", .main) { [weak self] in self?.app.fetch() }, waits > 0 ? 14 : 0))
            if waits > 0 { views.append((Self.words("Your \(waits == 1 ? "video is" : "\(waits) videos are") next.", size: 12), 0)) }
        }
        middle(views)
    }

    func fetched(_ part: Double) {
        whole?.part = part
        wholeWords?.stringValue = part >= 1 ? "Checking it…" : "Getting the engine…"
        stopButton?.isHidden = part >= 1
    }

    private func empty() {
        let zone = CAShapeLayer(), box = Flat(frame: NSRect(x: 0, y: 0, width: 560, height: 300))
        box.wantsLayer = true
        zone.path = CGPath(roundedRect: box.bounds.insetBy(dx: 1, dy: 1), cornerWidth: 22, cornerHeight: 22, transform: nil)
        zone.fillColor = NSColor.white.withAlphaComponent(0.03).cgColor
        zone.strokeColor = Look.mint.withAlphaComponent(0.5).cgColor
        zone.lineDashPattern = [7, 6]
        zone.lineWidth = 1.5
        box.layer?.addSublayer(zone)
        middle([(box, 0)])
        let views: [(NSView, CGFloat)] = [(Self.sign("film.stack"), 16), (Self.words("Drop videos here", size: 18, weight: .semibold, color: Look.ink), 6),
                                          (Self.words(app.nothing ?? "Or a whole folder, or a DVD."), 18), (Soft.make("Choose videos…", .main) { [weak self] in self?.choose() }, 0)]
        let high = views.reduce(0) { $0 + $1.0.frame.height + $1.1 }
        var y = (box.frame.height - high) / 2
        for (view, after) in views {
            view.setFrameOrigin(NSPoint(x: (box.frame.width - view.frame.width) / 2, y: y))
            box.addSubview(view)
            y += view.frame.height + after
        }
    }

    func choose() {
        guard let window, Engine.isHere else { return }
        let panel = NSOpenPanel()
        (panel.canChooseDirectories, panel.allowsMultipleSelection) = (true, true)
        panel.prompt = "Add"
        panel.message = "Videos, folders with videos, or a DVD"
        panel.beginSheetModal(for: window) { [weak self] answer in if answer == .OK { self?.app.add(panel.urls.map(\.path)) } }
    }

    // --- the list

    private func drawSide() {
        let side = Flat(frame: NSRect(x: 0, y: 0, width: Self.side, height: Self.high))
        side.wantsLayer = true
        side.layer?.backgroundColor = Look.side.cgColor
        let add = Soft.make("Add", symbol: "plus", hint: "Add videos") { [weak self] in self?.choose() }
        add.setFrameOrigin(NSPoint(x: Self.side - add.frame.width - 12, y: 36))
        side.addSubview(add)
        let title = label("Videos", size: 15, weight: .semibold)
        title.frame = NSRect(x: 18, y: 41, width: 120, height: 20)
        side.addSubview(title)
        let old = list.contentView.bounds.origin
        list = Self.scroller(NSRect(x: 0, y: 74, width: Self.side, height: Self.high - 74 - Self.foot))
        let page = Flat(frame: NSRect(x: 0, y: 0, width: Self.side, height: 10))
        for (n, item) in app.works.items.enumerated() {
            let row = Row(item, wide: Self.side - 16)
            row.setFrameOrigin(NSPoint(x: 8, y: CGFloat(n) * (Row.high + 2)))
            row.picked = item === picked
            row.onClick = { [weak self] in self?.pick(item) }
            row.onRemove = { [weak self] in self?.remove(item) }
            page.addSubview(row)
            rows.append(row)
        }
        page.setFrameSize(NSSize(width: Self.side, height: CGFloat(rows.count) * (Row.high + 2) + 8))
        list.documentView = page
        side.addSubview(list)
        list.contentView.scroll(to: list.contentView.constrainBoundsRect(NSRect(origin: old, size: list.contentView.bounds.size)).origin)
        root.addSubview(side)
    }

    private static func scroller(_ frame: NSRect) -> NSScrollView {
        let scroll = NSScrollView(frame: frame)
        (scroll.hasVerticalScroller, scroll.drawsBackground, scroll.automaticallyAdjustsContentInsets) = (true, false, false)
        scroll.scrollerStyle = .overlay
        return scroll
    }

    /// Off the list. One that is being made is asked about: it may have taken an hour.
    func remove(_ item: Item) {
        guard item.state == .working else { return app.works.remove(item) }
        ask(item) { [weak self] in self?.app.works.remove(item) }
    }
    /// (can be answered by the checks, which show nothing)
    lazy var ask: (Item, @escaping () -> Void) -> Void = { [weak self] item, yes in
        guard let window = self?.window, window.attachedSheet == nil else { return }
        let ask = NSAlert()
        ask.messageText = "Stop converting “\(item.title)”?"
        ask.informativeText = "What is made of it so far is lost. The old video stays as it is."
        ask.addButton(withTitle: "Stop it")
        ask.addButton(withTitle: "Go on")
        ask.beginSheetModal(for: window) { answer in if answer == .alertFirstButtonReturn { yes() } }
    }

    func pick(_ item: Item) {
        window?.makeFirstResponder(nil)                             // (what was typed belongs to the one before)
        guard item !== picked else { return }
        picked = item
        showsLog = false
        rows.forEach { $0.picked = $0.item === item }
        if let row = rows.first(where: { $0.picked }) { row.scrollToVisible(row.bounds) }
        drawRight(top: true)
        drawFoot()
    }

    // --- the one that is picked

    private func drawRight(top: Bool = false, keeping kept: NSImage? = nil) {
        guard let item = picked, window != nil else { return }
        let old = top ? .zero : right.contentView.bounds.origin, image = kept ?? (drawn?.item === item ? stage?.image : nil)
        stage?.stop()
        pictures.cancel()
        later?.cancel()
        right.removeFromSuperview()
        forget()
        drawn = (item, item.state, item.isPaused)
        let place = NSRect(x: Self.side, y: 28, width: Self.wide - Self.side, height: Self.high - 28 - Self.foot)
        right = Self.scroller(place)
        let sheet = Flat(frame: NSRect(x: 0, y: 0, width: place.width, height: 10))
        var y: CGFloat = 8
        let name = label(item.title, size: 16, weight: .semibold)
        name.lineBreakMode = .byTruncatingMiddle
        name.frame = NSRect(x: Self.edge, y: y, width: inner, height: 21)
        name.toolTip = item.title
        sheet.addSubview(name)
        y += 24
        if let film = item.film {
            let facts = label("\(film.facts) · \(Videos.bytes(item.bytes))", size: 12, color: Look.soft)
            facts.frame = NSRect(x: Self.edge, y: y, width: inner - 200, height: 16)
            sheet.addSubview(facts)
            y += 28
        }
        switch item.state {
        case .ready where item.plan != nil: if let film = item.film { y = edit(item, film, sheet, y, image) }
        case .looking, .ready:
            y += 200
            let line = Self.words("Looking into it…", wide: inner)
            line.setFrameOrigin(NSPoint(x: Self.edge, y: y))
            sheet.addSubview(line)
        case .waiting, .working: y = work(item, sheet, y, image)
        case .done: y = done(item, sheet, y)
        case .failed: y = sorry(item, sheet, y)
        }
        sheet.setFrameSize(NSSize(width: place.width, height: max(y + 16, place.height)))
        right.documentView = sheet
        root.addSubview(right)
        right.contentView.scroll(to: right.contentView.constrainBoundsRect(NSRect(origin: old, size: right.contentView.bounds.size)).origin)
        right.reflectScrolledClipView(right.contentView)
    }

    private func edit(_ item: Item, _ film: Film, _ sheet: Flat, _ from: CGFloat, _ image: NSImage?) -> CGFloat {
        var y = from
        guard let plan = item.plan else { return y }
        let id = ObjectIdentifier(item), spot = spots[id] ?? min(film.seconds * 0.2, 60)
        let guess = label("", size: 12, weight: .medium, color: Look.mint)
        guess.alignment = .right
        guess.frame = NSRect(x: Self.wide - Self.side - Self.edge - 220, y: y - 28, width: 220, height: 16)
        sheet.addSubview(guess)
        self.guess = guess
        tell(item)
        if item.films.count > 1 {                                    // a DVD: which of its films
            let pop = Pop.make(item.films.enumerated().map { ("\($0.offset)", "Title \($0.element.number), \(Film.time($0.element.seconds))") }, "\(item.which)", label: "Which film", wide: 230) { [weak self] id in
                item.which = Int(id) ?? 0
                item.name = Works.named(item)
                (item.picture, item.guess) = (nil, 0)
                self?.app.plan(item, afresh: true)
            }
            pop.setFrameOrigin(NSPoint(x: Self.edge, y: y))
            sheet.addSubview(pop)
            y += 36
        }
        // (with all settings open the picture is small and has its buttons beside it, so that the settings get the room)
        let high: CGFloat = open ? 150 : 306, broad: CGFloat = open ? 267 : inner, stage = Stage(frame: NSRect(x: Self.edge, y: y, width: broad, height: high))
        self.stage = stage
        sheet.addSubview(stage)
        if let image { stage.image = image } else { stage.say("Making a picture…") }
        let button = Soft.make("See 6 seconds", symbol: "play.fill", hint: "Makes a few seconds with these settings and plays them") { [weak self] in self?.sample(item, before: false) }
        let was = Soft.make("As it is now", .plain, hint: "The same seconds of the old video") { [weak self] in self?.sample(item, before: true) }
        let beside = Self.edge + broad + 16
        button.setFrameOrigin(open ? NSPoint(x: beside, y: y + 42) : NSPoint(x: Self.edge, y: y + high + 9))
        was.setFrameOrigin(open ? NSPoint(x: beside, y: y + 76) : NSPoint(x: Self.edge + button.frame.width + 4, y: y + high + 9))
        sheet.addSubview(button)
        sheet.addSubview(was)
        tryButton = button
        let time = label(Film.clock(spot.rounded()), size: 11.5, color: Look.soft)
        time.alignment = .right
        time.frame = NSRect(x: Self.wide - Self.side - Self.edge - 90, y: open ? y + 48 : y + high + 15, width: 90, height: 15)
        sheet.addSubview(time)
        y += high + (open ? 12 : 42)
        // the part that is kept
        let track = Track(frame: NSRect(x: Self.edge + 76, y: y, width: inner - 152, height: 26))
        (track.long, track.from, track.to, track.spot) = (film.seconds, plan.from, plan.to > 0 ? plan.to : film.seconds, spot)
        func cut(_ a: Double, _ b: Double) {
            app.change(item) { ($0.from, $0.to) = (a, b >= film.seconds ? 0 : b) }
            item.guess = 0
            stale(item)
        }
        let start = Typed.make(Film.clock(plan.from), label: "Start", wide: 66) { [weak self, weak track] text in
            if let track, let at = Film.seconds(text) { cut(min(at, max(0, track.to - 0.5)), track.to) }
            self?.typed(item, track, start: true)
        }
        let end = Typed.make(Film.clock(track.to), label: "End", wide: 66) { [weak self, weak track] text in
            if let track, let at = Film.seconds(text) { cut(track.from, max(track.from + 0.5, min(at, film.seconds))) }
            self?.typed(item, track, start: false)
        }
        (start.alignment, end.alignment) = (.center, .center)
        start.setFrameOrigin(NSPoint(x: Self.edge, y: y + 1))
        end.setFrameOrigin(NSPoint(x: Self.wide - Self.side - Self.edge - 66, y: y + 1))
        track.setAccessibilityLabel("The part that is kept")
        track.onSpot = { [weak self] at, last in
            time.stringValue = Film.clock(at.rounded())
            self?.spots[id] = at
            if last { self?.still(item) }
        }
        track.onCut = { [weak self] a, b, last in
            (start.stringValue, end.stringValue) = (Film.clock(a), Film.clock(b))
            if last {
                cut(a, b)
                if item.plan?.send ?? 0 > 0 { self?.drawRight() } else { self?.tell(item) }          // (how long it is says how good it gets)
            }
        }
        [track, start, end].forEach(sheet.addSubview)
        ends = (start, end)
        y += 40
        // the four choices
        let gap: CGFloat = 10, each = (inner - 3 * gap) / 4
        for (n, look) in Aim.allCases.enumerated() {
            let card = Card(NSRect(x: Self.edge + CGFloat(n) * (each + gap), y: y, width: each, height: open ? 34 : 58), look.title, open ? "" : look.words, picked: plan.look == look.rawValue)
            card.onClick = { [weak self] in self?.app.aim(item, look) }
            sheet.addSubview(card)
        }
        y += open ? 44 : 70
        if plan.send > 0 {
            let sizes: [(String, Int64)] = [("10 MB", 10_000_000), ("25 MB", 25_000_000), ("50 MB", 50_000_000), ("100 MB", 100_000_000)]
            let tabs = Tabs.make(sizes.map(\.0), sizes.firstIndex { $0.1 == plan.send } ?? -1, label: "At most") { [weak self] n in self?.app.change(item) { $0.send = sizes[n].1 }; self?.drawRight() }
            let words = label("At most", size: 12.5), own = Typed.make(sizes.contains { $0.1 == plan.send } ? "" : "\(plan.send / 1_000_000)", label: "Another size in megabytes", wide: 64, hint: "Other") { [weak self] text in
                if let size = Double(text.replacingOccurrences(of: ",", with: ".")), size >= 0.5, size < 1_000_000 { self?.app.change(item) { $0.send = Int64(size * 1_000_000) } }
                self?.drawRight()
            }, unit = label("MB", size: 12, color: Look.soft)
            var x = Self.edge + 4
            for (view, wide) in [(words, 56.0), (tabs, tabs.frame.width + 10), (own, 68), (unit, 26)] as [(NSView, CGFloat)] {
                if view === words || view === unit { view.setFrameSize(NSSize(width: wide, height: 17)) }
                view.setFrameOrigin(NSPoint(x: x, y: y + (26 - view.frame.height) / 2))
                sheet.addSubview(view)
                x += wide
            }
            y += 38
            if let fit = plan.ready(film), plan.shape(film).high > fit.most.high, fit.most.high > 0, fit.most.high < 480 {
                y = line("It gets small and soft: this is a lot of video for \(Videos.bytes(plan.send)). A shorter part looks better.", sheet, y)
            } else if plan.ready(film) == nil { y = line("It is too long for \(Videos.bytes(plan.send)). Keep a shorter part, or let it be bigger.", sheet, y) }
        }
        // everything else
        let more = Soft.make("All settings", .plain, symbol: open ? "chevron.up" : "chevron.down") { [weak self] in self?.open.toggle(); self?.drawRight() }
        more.setFrameOrigin(NSPoint(x: Self.edge - 4, y: y))
        sheet.addSubview(more)
        let presets = Soft.make(plan.look.hasPrefix("=") ? String(plan.look.dropFirst()) : "Presets", symbol: "slider.horizontal.3", hint: "HandBrake's presets, and your own") { [weak self] in self?.menu(item) }
        if presets.frame.width > 240 { presets.setFrameSize(NSSize(width: 240, height: Soft.high)) }
        presets.setFrameOrigin(NSPoint(x: Self.wide - Self.side - Self.edge - presets.frame.width, y: y))
        presets.identifier = NSUserInterfaceItemIdentifier("presets")
        sheet.addSubview(presets)
        let every = Soft.make("Use for all videos", .plain) { [weak self] in if let item = self?.picked { self?.app.useForAll(item) } }
        every.setFrameOrigin(NSPoint(x: presets.frame.minX - every.frame.width - 6, y: y))
        every.isHidden = app.works.ready.count < 2
        sheet.addSubview(every)
        self.every = every
        y += 38
        if open {
            let tabs = Tabs.make(Sheet.pages, page, label: "Settings", wide: inner) { [weak self] n in self?.page = n; self?.drawRight() }
            tabs.setFrameOrigin(NSPoint(x: Self.edge, y: y))
            sheet.addSubview(tabs)
            y += tabs.frame.height + 10
            let lines = Sheet(item, film, plan, page: page, wide: inner) { [weak self] change, redraw, picture in
                guard let self else { return }
                self.app.change(item, change)
                item.guess = 0
                self.tell(item)
                if redraw { self.drawRight() } else if picture { self.still(item) } else { self.stale(item) }
            }
            lines.view.setFrameOrigin(NSPoint(x: Self.edge, y: y))
            sheet.addSubview(lines.view)
            shown = lines
            y += lines.view.frame.height
        }
        still(item)
        return y
    }
    private var shown: Sheet?
    private var ends: (Typed, Typed)?

    /// A time was typed: the line and both fields show what came of it. They stay, as the next field may have been clicked already.
    private func typed(_ item: Item, _ track: Track?, start: Bool) {
        guard let film = item.film, let plan = item.plan else { return }
        if plan.send > 0 { return drawRight() }
        if let track {
            (track.from, track.to) = (plan.from, plan.to > 0 ? plan.to : film.seconds)
            track.needsDisplay = true
        }
        (start ? ends?.0 : ends?.1)?.stringValue = Film.clock(start ? plan.from : plan.to > 0 ? plan.to : film.seconds)
        tell(item)
    }

    private func line(_ text: String, _ sheet: Flat, _ y: CGFloat) -> CGFloat {
        let words = Self.words(text, size: 12, color: Look.warm, wide: inner - 8)
        words.alignment = .left
        words.setFrameOrigin(NSPoint(x: Self.edge + 4, y: y - 4))
        sheet.addSubview(words)
        return y + words.frame.height + 6
    }

    /// How big it may become, as far as that is known.
    private func tell(_ item: Item) {
        guard let film = item.film, let plan = item.plan else { return }
        guess?.stringValue = plan.send > 0 ? "At most \(Videos.bytes(plan.send))" : item.guess > 0 ? "About \(Videos.bytes(item.guess))"
            : plan.length(film) < film.seconds - 0.05 ? "\(Film.time(plan.length(film))) of it" : ""
    }

    /// A sample that is made or plays shows the settings of before.
    private func stale(_ item: Item) { if stage?.isPlaying == true || tryButton?.isEnabled == false { still(item) } }

    /// The frame, a moment after the last change.
    private func still(_ item: Item) {
        later?.cancel()
        pictures.cancel()
        tryButton?.isEnabled = true
        let job = DispatchWorkItem { [weak self] in
            guard let self, self.window != nil, self.picked === item, item.state == .ready, let film = item.film else { return }
            self.stage?.stop()
            let at = self.spots[ObjectIdentifier(item)] ?? min(film.seconds * 0.2, 60)
            self.pictures.still(item, at: at, wide: 1200) { [weak self] image in
                guard let self, self.picked === item else { return }
                if let image {
                    self.stage?.image = image
                    if item.picture == nil { item.picture = Pictures.small(image); self.rows.first { $0.item === item }?.refresh() }
                } else if self.stage?.image == nil { self.stage?.say("No picture from here") }
            }
        }
        later = job
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25, execute: job)
    }

    /// A small picture for each line of the list, one after the other, while nothing else is going on.
    private func thumb() {
        guard window != nil, !thumbs.isBusy, app.works.working.isEmpty,
              let item = app.works.items.first(where: { $0.state == .ready && $0.plan != nil && $0.picture == nil && !$0.hasNoPicture && $0 !== picked }), let film = item.film else { return }
        thumbs.still(item, at: min(film.seconds * 0.2, 60), wide: 320) { [weak self] image in
            if let image { item.picture = Pictures.small(image) } else { item.hasNoPicture = true }
            guard let self else { return }
            self.rows.first { $0.item === item }?.refresh()
            self.thumb()
        }
    }

    private func sample(_ item: Item, before: Bool) {
        guard let film = item.film, let plan = item.plan, let stage else { return }
        later?.cancel()
        let end = plan.to > 0 ? plan.to : film.seconds, spot = spots[ObjectIdentifier(item)] ?? min(film.seconds * 0.2, 60)
        let at = min(max(plan.from, spot), max(plan.from, end - 6)), long = min(6, end - at)
        stage.stop()
        let old = stage.image
        stage.image = nil
        stage.say("Making \(Int(long.rounded(.up))) seconds…")
        tryButton?.isEnabled = false
        pictures.piece(item, at: at, long: long, before: before) { [weak self, weak stage] file, bytes in
            guard let self else { return }
            self.tryButton?.isEnabled = true
            guard let stage, stage === self.stage else { if let file { try? FileManager.default.removeItem(at: file) }; return }
            guard let file else { stage.image = old; if old == nil { stage.say("That didn't work") }; return }
            stage.say("")
            stage.play(file)
            if !before, plan.send == 0 {
                item.guess = Int64(Double(bytes) / long * plan.length(film))
                self.tell(item)
            }
        }
    }

    // --- presets

    private func menu(_ item: Item) {
        guard let button = right.documentView?.subviews.first(where: { $0.identifier?.rawValue == "presets" }) else { return }
        let menu = NSMenu()
        func add(_ title: String, to menu: NSMenu, _ job: @escaping () -> Void) { menu.addItem(Choice(title, job)) }
        for one in app.presets.own { add(one.name, to: menu) { [weak self] in self?.app.preset(item, one) } }
        if !app.presets.own.isEmpty { menu.addItem(.separator()) }
        for group in app.presets.groups {
            let under = NSMenu(), head = NSMenuItem(title: "HandBrake: \(group.title)", action: nil, keyEquivalent: "")
            for name in group.names { add(name, to: under) { [weak self] in self?.app.preset(item, name) } }
            head.submenu = under
            menu.addItem(head)
        }
        menu.addItem(.separator())
        add("Save these settings…", to: menu) { [weak self] in self?.keep(item) }
        add("Bring in presets from a file…", to: menu) { [weak self] in self?.bring() }
        if let theirs = Convert.handBrakes() { add("Bring in your presets from HandBrake", to: menu) { [weak self] in self?.brought(theirs) } }
        if !app.presets.own.isEmpty {
            let under = NSMenu(), head = NSMenuItem(title: "Remove", action: nil, keyEquivalent: ""), out = NSMenu(), save = NSMenuItem(title: "Save to a file", action: nil, keyEquivalent: "")
            for one in app.presets.own {
                add(one.name, to: under) { [weak self] in self?.app.presets.forget(one.name) }
                add(one.name, to: out) { [weak self] in self?.export(one) }
            }
            (head.submenu, save.submenu) = (under, out)
            menu.addItem(save)
            menu.addItem(head)
        }
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: button.bounds.height + 4), in: button)
    }

    private func keep(_ item: Item) {
        guard let window, let plan = item.plan else { return }
        let ask = NSAlert(), field = NSTextField(frame: NSRect(x: 0, y: 0, width: 240, height: 24))
        ask.messageText = "Save these settings"
        ask.informativeText = "They show under Presets, for every video."
        field.placeholderString = "Name"
        field.setAccessibilityLabel("Name")
        ask.accessoryView = field
        ask.addButton(withTitle: "Save")
        ask.addButton(withTitle: "Cancel")
        ask.window.initialFirstResponder = field
        ask.beginSheetModal(for: window) { [weak self] answer in
            let name = field.stringValue.trimmingCharacters(in: .whitespaces)
            guard answer == .alertFirstButtonReturn, !name.isEmpty else { return }
            guard let self, self.app.presets.own.contains(where: { $0.name == name }) else { self?.app.keep(item, plan, as: name); return }
            DispatchQueue.main.async { MainActor.assumeIsolated {                       // (this question has to be gone first)
                guard let window = self.window else { return }
                let again = NSAlert()
                again.messageText = "Replace “\(name)”?"
                again.informativeText = "There are settings with this name already."
                again.addButton(withTitle: "Replace")
                again.addButton(withTitle: "Cancel")
                again.beginSheetModal(for: window) { answer in if answer == .alertFirstButtonReturn { self.app.keep(item, plan, as: name) } }
            } }
        }
    }

    private func bring() {
        guard let window else { return }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        panel.beginSheetModal(for: window) { [weak self] answer in if answer == .OK, let url = panel.url { self?.brought(url) } }
    }
    private func brought(_ file: URL) {
        guard let window else { return }
        let (found, count) = (try? Data(contentsOf: file)).map(app.presets.bring) ?? (0, 0)
        let say = NSAlert()
        say.messageText = found == 0 ? "There are no presets in it" : count == 0 ? "You have them already" : count == 1 ? "One preset came in" : "\(count) presets came in"
        say.informativeText = found == 0 ? "A file that HandBrake saved its presets to is what it needs." : "They are at the top of Presets."
        say.beginSheetModal(for: window)
    }
    private func export(_ one: Recipe) {
        guard let window else { return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = Works.clean(one.name) + ".json"
        panel.allowedContentTypes = [.json]
        panel.beginSheetModal(for: window) { answer in if answer == .OK, let url = panel.url { try? one.file(as: one.name).write(to: url) } }
    }

    // --- while it works, and after

    private func work(_ item: Item, _ sheet: Flat, _ from: CGFloat, _ image: NSImage?) -> CGFloat {
        var y = from
        let stage = Stage(frame: NSRect(x: Self.edge, y: y, width: inner, height: 306))
        stage.image = image ?? item.picture
        stage.alphaValue = 0.75
        self.stage = stage
        sheet.addSubview(stage)
        y += 326
        let bar = Bar(frame: NSRect(x: Self.edge, y: y, width: inner, height: 8)), far = label(Row.words(item), size: 13)
        bar.part = item.far.part
        bar.waits = item.isPaused
        (self.bar, self.far) = (bar, far)
        sheet.addSubview(bar)
        y += 22
        far.frame = NSRect(x: Self.edge, y: y + 5, width: inner - 120, height: 18)
        sheet.addSubview(far)
        let stop = Soft.make("Stop") { [weak self] in self?.app.works.stop(item) }
        stop.setFrameOrigin(NSPoint(x: Self.wide - Self.side - Self.edge - stop.frame.width, y: y))
        sheet.addSubview(stop)
        return y + 40
    }

    private func result(_ symbol: String, _ color: NSColor, _ title: String, _ words: String, _ buttons: [Soft], _ sheet: Flat, _ from: CGFloat) -> CGFloat {
        var y = from + 70
        let icon = NSImageView(frame: NSRect(x: Self.edge, y: y, width: inner, height: 56))
        icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 44, weight: .regular))
        icon.contentTintColor = color
        sheet.addSubview(icon)
        y += 74
        for line in [Self.words(title, size: 18, weight: .semibold, color: Look.ink, wide: inner), Self.words(words, wide: inner - 60)] where !line.stringValue.isEmpty {
            line.setFrameOrigin(NSPoint(x: Self.edge + (inner - line.frame.width) / 2, y: y))
            sheet.addSubview(line)
            y += line.frame.height + 8
        }
        y += 14
        let wide = buttons.reduce(-8) { $0 + $1.frame.width + 8 }
        var x = Self.edge + (inner - wide) / 2
        for button in buttons {
            button.setFrameOrigin(NSPoint(x: x, y: y))
            sheet.addSubview(button)
            x += button.frame.width + 8
        }
        return y + 44
    }

    private func done(_ item: Item, _ sheet: Flat, _ from: CGFloat) -> CGFloat {
        guard let made = item.made else { return from }
        let url = URL(fileURLWithPath: made), smaller = item.size < item.bytes
        let title = smaller ? "\(Videos.bytes(item.bytes)) is now \(Videos.bytes(item.size))" : Videos.bytes(item.size)
        var words = "“\(url.lastPathComponent)” is in \(url.deletingLastPathComponent().lastPathComponent)."
        if !smaller, item.plan?.look == Aim.everywhere.rawValue || item.plan?.look == Aim.small.rawValue { words += " It isn't smaller: the old one was packed tight already." }
        if !item.wrong.isEmpty { words += " \(item.wrong)." }
        return result("checkmark.circle", Look.mint, title, words, [
            Soft.make("Show in Finder", .main) { NSWorkspace.shared.activateFileViewerSelecting([url]) },
            Soft.make("Play") { NSWorkspace.shared.open(url) },
            Soft.make("Make another") { [weak self] in self?.app.works.again(item) }], sheet, from)
    }

    private func sorry(_ item: Item, _ sheet: Flat, _ from: CGFloat) -> CGFloat {
        var buttons = [Soft.make(item.films.isEmpty || item.plan == nil ? "Try again" : "Back to its settings", .main) { [weak self] in self?.app.works.again(item) }]
        if !item.log.isEmpty { buttons.append(Soft.make(showsLog ? "Hide the report" : "What the engine said") { [weak self] in self?.showsLog.toggle(); self?.drawRight() }) }
        var y = result("exclamationmark.triangle", Look.warm, "That didn't work", item.wrong + ".", buttons, sheet, from)
        if showsLog {
            let scroll = NSTextView.scrollableTextView()
            scroll.frame = NSRect(x: Self.edge, y: y, width: inner, height: 220)
            if let text = scroll.documentView as? NSTextView {
                text.string = item.log.joined(separator: "\n")
                (text.isEditable, text.font, text.textColor) = (false, .monospacedSystemFont(ofSize: 10.5, weight: .regular), Look.soft)
                text.scrollToEndOfDocument(nil)
            }
            sheet.addSubview(scroll)
            y += 230
        }
        return y
    }

    // --- the big button

    private func drawFoot() {
        guard window != nil, !rows.isEmpty else { return }
        let works = app.works, busy = !works.working.isEmpty || !works.waiting.isEmpty, ready = works.ready.count
        every?.isHidden = ready < 2
        if busy, let whole, let wholeWords, footIs == "\(works.working.count) \(works.waiting.count) \(works.paused) \(ready)" {
            whole.part = works.far
            wholeWords.stringValue = overall()
            return
        }
        footIs = "\(works.working.count) \(works.waiting.count) \(works.paused) \(ready)"
        foot.removeFromSuperview()
        (whole, wholeWords) = (nil, nil)
        foot = Flat(frame: NSRect(x: 0, y: Self.high - Self.foot, width: Self.wide, height: Self.foot))
        foot.wantsLayer = true
        foot.layer?.backgroundColor = NSColor(srgbRed: 0.125, green: 0.145, blue: 0.145, alpha: 1).cgColor
        var buttons: [Soft] = []
        if ready > 0 { buttons.append(Soft.make(busy ? "Convert \(ready) more" : ready == 1 ? "Convert" : "Convert \(ready) videos", .main) { [weak self] in self?.window?.makeFirstResponder(nil); self?.app.start() }) }
        if busy {
            buttons.append(Soft.make(works.paused ? "Go on" : "Pause") { [weak self] in self?.app.works.pause(!(self?.app.works.paused ?? false)); self?.drawFoot() })
            buttons.append(Soft.make("Stop all") { [weak self] in self?.app.works.stopAll() })
        } else if ready == 0, works.items.contains(where: { $0.state == .done }), !works.items.contains(where: { $0.state == .looking }) {
            buttons.append(Soft.make("Clear the list") { [weak self] in self?.app.clear() })
        }
        var x = Self.wide - 18
        for button in buttons {
            x -= button.frame.width
            button.setFrameOrigin(NSPoint(x: x, y: (Self.foot - Soft.high) / 2))
            foot.addSubview(button)
            x -= 8
        }
        if busy {
            let bar = Bar(frame: NSRect(x: 20, y: 36, width: x - 40, height: 6)), words = label(overall(), size: 12, color: Look.soft)
            words.frame = NSRect(x: 20, y: 14, width: x - 40, height: 16)
            bar.part = works.far
            (whole, wholeWords) = (bar, words)
            foot.addSubview(bar)
            foot.addSubview(words)
        } else {
            let place = Soft.make(app.placeWords(picked), .plain, symbol: "folder", hint: "Change it in Settings") { [weak self] in self?.app.openSettings() }
            place.setFrameOrigin(NSPoint(x: 10, y: (Self.foot - Soft.high) / 2))
            foot.addSubview(place)
        }
        root.addSubview(foot)
    }
    private var footIs = ""

    private func overall() -> String {
        let works = app.works, left = works.waiting.count
        return (works.paused ? "Paused at " : "") + "\(Int(works.far * 100)) %" + (left > 0 ? " · \(left) waiting" : "")
    }

    // --- for the pictures of the tests
    var view: NSView { root }
    func look(open: Bool, page: Int) { (self.open, self.page) = (open, page); drawRight() }
    var shows: (sheet: Sheet?, stage: Stage?, every: Soft?, sample: Soft?, guess: String) { (shown, stage, every, tryButton, guess?.stringValue ?? "") }
}

/// A line of a menu that knows what to do.
@MainActor
final class Choice: NSMenuItem {
    private let job: () -> Void
    init(_ title: String, _ job: @escaping () -> Void) {
        self.job = job
        super.init(title: title, action: #selector(go), keyEquivalent: "")
        target = self
    }
    required init(coder: NSCoder) { fatalError() }
    @objc private func go() { job() }
}
