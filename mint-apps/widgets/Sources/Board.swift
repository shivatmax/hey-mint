// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// All the widgets: where they are, their colours, when each is due, and their file.

import AppKit
import IOKit.ps

@MainActor
final class Board: NSObject {
    private(set) var windows: [CardWindow] = []
    private let file: URL
    private var kept = Kept()
    private(set) var timer: Timer?
    private var due: [String: Date] = [:]
    private var saving = false, stuck = false, damaged = false
    private var paper: (url: URL?, changed: Date?)
    private var outside: Any?
    private(set) var inFront = false
    private(set) var settings = Settings()
    let openSettings: () -> Void, status: (String, [String]) -> Void
    private lazy var gallery = Gallery(self)
    private var form: Form?

    private struct Kept {
        var items: [Item] = []
        var hidden = false
        var last: Item?                                 // removed last: can be put back
        // What this version can't read stays in the file as it is:
        var strange: [Any] = []                         // whole widgets,
        var raw: [String: [String: Any]] = [:]          // the widgets as they were read (by their ids),
        var rest: [String: Any] = [:]                   // and the other parts of the file.
    }

    init(_ folder: URL, settings: Settings, openSettings: @escaping () -> Void, status: @escaping (String, [String]) -> Void) {
        file = folder.appendingPathComponent("widgets.json")
        self.settings = settings
        self.openSettings = openSettings
        self.status = status
        super.init()
        PhotoCard.folder = folder
        Usage.shared = Usage(folder)
    }

    var locked: Bool { settings.on("locked") }
    var folder: URL { file.deletingLastPathComponent() }

    // --- the file

    /// -> it is the first time: there is no file.
    func open() -> Bool {
        let there = FileManager.default.fileExists(atPath: file.path)
        if there {
            if let raw = try? Data(contentsOf: file) {
                if let all = try? JSONSerialization.jsonObject(with: raw) as? [String: Any], all["items"] == nil || all["items"] is [Any] { read(all) } else {
                    let aside = folder.appendingPathComponent("widgets.damaged-\(UUID().uuidString.prefix(8)).json")
                    damaged = true
                    stuck = (try? FileManager.default.copyItem(at: file, to: aside)) == nil
                }
            } else { stuck = true }                     // never write over what can't be read
        }
        colour()
        listen()
        listens = true
        for item in kept.items { put(item) }
        show()
        wants()
        return !there
    }

    private func read(_ all: [String: Any]) {
        func item(_ any: Any?) -> Item? {
            guard let any = any as? [String: Any], let raw = try? JSONSerialization.data(withJSONObject: any) else { return nil }
            guard var one = try? JSONDecoder().decode(Item.self, from: raw) else { return nil }
            if kept.raw[one.id] != nil { one.id = UUID().uuidString }       // (two with one name would become one)
            kept.raw[one.id] = any
            return one
        }
        kept.rest = all
        for (key, value) in all["theme"] as? [String: Any] ?? [:] { if let value = value as? String { theme[key] = value } }
        kept.hidden = all["hidden"] as? Bool ?? false
        kept.last = item(all["last"])
        for any in all["items"] as? [Any] ?? [] { if let one = item(any) { kept.items.append(one) } else { kept.strange.append(any) } }
    }

    func save() {
        guard !saving else { return }
        saving = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { MainActor.assumeIsolated { self.write() } }
    }

    func write() {
        saving = false
        let shown = Dictionary(windows.map { ($0.view.card.item.id, $0.view.card.item) }, uniquingKeysWith: { $1 })
        kept.items = kept.items.map { shown[$0.id] ?? $0 }                 // (a kind this version doesn't know stays in the file)
        guard !stuck else { return }
        func plain(_ item: Item) -> Any? {
            guard let raw = try? JSONEncoder().encode(item), let new = try? JSONSerialization.jsonObject(with: raw) as? [String: Any] else { return nil }
            guard let old = kept.raw[item.id] else { return new }
            var out = old.merging(new) { $1 }
            // What isn't text stays too, under another name once there is a text of ours in its place.
            var set = new["set"] as? [String: Any] ?? [:]
            let was = old["set"] as? [String: Any] ?? [:]
            for (key, value) in was where !(value is String) {
                var name = key
                while set[name] != nil || (name != key && was[name] != nil) { name += " (before)" }
                set[name] = value
            }
            out["set"] = set
            if let size = old["size"] as? String, Size(rawValue: size).map({ Kind.of(item.kind)?.sizes.contains($0) == false }) ?? true { out["size"] = size }    // (until it gets another one here)
            return out
        }
        var all = kept.rest
        all["hidden"] = kept.hidden
        all["theme"] = (all["theme"] as? [String: Any] ?? [:]).filter { !Theme.knows($0.key, $0.value) }.merging(theme.set) { $1 }
        all["items"] = kept.items.compactMap(plain) + kept.strange
        if let last = kept.last { all["last"] = plain(last) }
        guard let raw = try? JSONSerialization.data(withJSONObject: all, options: [.prettyPrinted, .sortedKeys]) else { return }
        try? raw.write(to: file, options: .atomic)
    }

    // --- putting on and taking off

    @discardableResult
    private func put(_ item: Item) -> CardWindow? {
        guard let kind = Kind.of(item.kind) else { return nil }
        let card = kind.make(item)
        if !kind.sizes.contains(card.item.size) { card.item.size = kind.usual }
        let view = CardView(card, look: look(card), board: self), window = CardWindow(view)
        card.edit = { [weak self, weak view] in if let view { self?.edit(view) } }
        if inFront { window.level = .floating }
        windows.append(window)
        window.setFrame(place(card.item), display: false)
        return window
    }

    func add(_ kind: Kind, size: Size? = nil, set: [String: String] = [:]) {
        var item = Item(kind: kind.key, size: size ?? kind.usual)
        item.set = set
        let screen = gallery.screen ?? NSScreen.main ?? NSScreen.screens.first
        item.screen = Board.name(screen)
        let spot = free(for: item.size.points, on: screen, near: nil)
        (item.x, item.y) = (spot.x, spot.y)
        kept.items.append(item)
        kept.hidden = false
        guard let window = put(item) else { return }
        show()
        window.alphaValue = 0
        Look.move(0.25) { window.animator().alphaValue = 1 }
        wants()
        save()
        // It can't show anything before one thing is known: ask for that now.
        if kind.options.contains(where: \.must), set.isEmpty { edit(window.view) }
    }

    func remove(_ view: CardView) {
        guard let window = view.window as? CardWindow else { return }
        if view.card.kind.holds, !view.card.item.set.isEmpty {
            NSApp.activate(ignoringOtherApps: true)
            let ask = NSAlert()
            ask.messageText = "Remove this \(view.card.kind.name.lowercased()) widget?"
            ask.informativeText = "What is on it goes too. Until you remove another one, Add Widgets can put it back."
            ask.addButton(withTitle: "Remove")
            ask.addButton(withTitle: "Keep")
            guard ask.runModal() == .alertFirstButtonReturn else { return }
        }
        write()                                         // (what was typed a moment ago is in `item`, then in the file)
        kept.last.map { Kind.of($0.kind)?.make($0).removed() }                      // the one before can't come back any more
        kept.last = view.card.item
        kept.items.removeAll { $0.id == view.card.item.id }
        windows.removeAll { $0 === window }
        if form?.view === view { form?.close() }
        window.orderOut(nil)
        wants()
        write()
        gallery.refresh()
    }

    var last: Item? { kept.last.flatMap { Kind.of($0.kind) == nil ? nil : $0 } }
    func putBack() {
        guard let item = last else { return }
        (kept.last, kept.rest["last"]) = (nil, nil)
        kept.items.append(item)
        kept.hidden = false
        put(item)
        show()
        wants()
        save()
    }

    /// The permissions the cards on the desktop miss.
    private func wants() {
        let calendar = windows.contains { ($0.view.card as? DatedCard)?.useless == true }
        let count = windows.count
        status(stuck ? "Your widgets' file can't be read, so changes aren't kept" : damaged && count == 0 ? "Your widgets' file was damaged. A copy of it is kept" :
               kept.hidden ? "Hidden" : count == 0 ? "No widgets yet" : count == 1 ? "1 widget on your desktop" : "\(count) widgets on your desktop", calendar ? ["calendar"] : [])
    }

    // --- places

    static func name(_ screen: NSScreen?) -> String {
        guard let number = screen?.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? CGDirectDisplayID,
              let id = CGDisplayCreateUUIDFromDisplayID(number)?.takeRetainedValue() else { return "" }
        return CFUUIDCreateString(nil, id) as String
    }

    /// Where it goes now. A screen that isn't there: the main one, and its own place is kept for when it is back.
    private func place(_ item: Item) -> NSRect {
        let screen = NSScreen.screens.first { Board.name($0) == item.screen } ?? NSScreen.screens.first
        let whole = screen?.frame ?? .zero, size = item.size.points
        let x = min(max(whole.minX + item.x, whole.minX), whole.maxX - size.width)
        let y = min(max(whole.maxY - item.y - size.height, whole.minY), whole.maxY - size.height)
        return NSRect(origin: NSPoint(x: x, y: y), size: size)
    }

    /// The nearest place on `screen` where it lies on no other widget (from the top left of the screen). near nil: from the
    /// top left on, below each other.
    func free(for size: CGSize, on screen: NSScreen?, near: CGPoint?, but: CardWindow? = nil) -> CGPoint {
        guard let screen else { return .zero }
        let whole = screen.frame, seen = screen.visibleFrame, gap = Size.gap
        let room = CGRect(x: seen.minX - whole.minX, y: whole.maxY - seen.maxY, width: seen.width, height: seen.height).insetBy(dx: 12, dy: 12)
        let others = windows.filter { $0 !== but && $0.screen?.frame == whole || ($0 !== but && whole.contains(NSPoint(x: $0.frame.midX, y: $0.frame.midY))) }
            .map { CGRect(x: $0.frame.minX - whole.minX, y: whole.maxY - $0.frame.maxY, width: $0.frame.width, height: $0.frame.height) }
        return Board.free(for: size, in: room, others: others, near: near, gap: gap)
    }

    nonisolated static func free(for size: CGSize, in room: CGRect, others: [CGRect], near: CGPoint?, gap: CGFloat) -> CGPoint {
        let far = CGPoint(x: max(room.minX, room.maxX - size.width), y: max(room.minY, room.maxY - size.height))
        func hold(_ p: CGPoint) -> CGPoint { CGPoint(x: min(max(p.x, room.minX), far.x), y: min(max(p.y, room.minY), far.y)) }
        func open(_ p: CGPoint) -> Bool {
            let box = CGRect(origin: p, size: size)
            return !others.contains { $0.insetBy(dx: 1, dy: 1).intersects(box) }
        }
        var xs = [room.minX, far.x], ys = [room.minY, far.y]
        for other in others {
            xs += [other.minX, other.maxX + gap, other.minX - gap - size.width, other.maxX - size.width]
            ys += [other.minY, other.maxY + gap, other.minY - gap - size.height, other.maxY - size.height]
        }
        if let near {                                   // where it was let go, on the edges of its neighbours if they are near
            var p = near
            if let x = xs.min(by: { abs($0 - near.x) < abs($1 - near.x) }), abs(x - near.x) < 12 { p.x = x }
            if let y = ys.min(by: { abs($0 - near.y) < abs($1 - near.y) }), abs(y - near.y) < 12 { p.y = y }
            p = hold(p)
            if open(p) { return p }
            xs.append(p.x); ys.append(p.y)
        }
        let spots = xs.flatMap { x in ys.map { hold(CGPoint(x: x, y: $0)) } }.filter(open)
        let best = spots.min { a, b in
            if let near { return hypot(a.x - near.x, a.y - near.y) < hypot(b.x - near.x, b.y - near.y) }
            return (a.x, a.y) < (b.x, b.y)
        }
        return best ?? hold(near ?? CGPoint(x: room.minX + CGFloat(others.count % 8) * 24, y: room.minY + CGFloat(others.count % 8) * 24))
    }

    func dropped(_ view: CardView) {
        guard let window = view.window as? CardWindow else { return }
        let middle = NSPoint(x: window.frame.midX, y: window.frame.midY)
        let screen = NSScreen.screens.first { $0.frame.contains(middle) } ?? window.screen ?? NSScreen.screens.first
        settle(window, on: screen)
    }

    private func settle(_ window: CardWindow, on screen: NSScreen?) {
        guard let screen else { return }
        let whole = screen.frame, frame = window.frame
        let spot = free(for: frame.size, on: screen, near: CGPoint(x: frame.minX - whole.minX, y: whole.maxY - frame.maxY), but: window)
        window.view.card.item.screen = Board.name(screen)
        (window.view.card.item.x, window.view.card.item.y) = (spot.x, spot.y)
        let to = NSRect(x: whole.minX + spot.x, y: whole.maxY - spot.y - frame.height, width: frame.width, height: frame.height)
        Look.move(0.22) { window.animator().setFrame(to, display: true) }
        save()
    }

    func resize(_ view: CardView, _ size: Size) {
        guard let window = view.window as? CardWindow, view.card.item.size != size else { return }
        let old = window.frame, new = size.points
        view.card.item.size = size
        kept.raw[view.card.item.id]?["size"] = nil
        window.setFrame(NSRect(x: old.minX, y: old.maxY - new.height, width: new.width, height: new.height), display: false)
        window.dress()
        view.arrange()
        view.card.look()
        view.needsDisplay = true
        settle(window, on: window.screen)
        plan()
        follow(view)
    }

    // --- showing

    private func show() {
        for window in windows { kept.hidden && !inFront ? window.orderOut(nil) : window.orderFrontRegardless() }
        turn()
    }

    /// Hide all, or show them again.
    func toggle() { hide(inFront || !kept.hidden) }

    func hide(_ on: Bool) {
        if inFront, on || kept.hidden { front(false) }              // (hidden ones can be in front for a moment)
        guard on != kept.hidden else { return }
        kept.hidden = on
        show()
        wants()
        save()
    }

    /// Over all windows, until a click somewhere else.
    func front(_ on: Bool) {
        guard on != inFront, !on || !windows.isEmpty else { if on { openGallery() }; return }
        inFront = on
        for window in windows { window.level = on ? .floating : CardWindow.lying }
        if on {
            outside = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in
                MainActor.assumeIsolated { self?.front(false) }
            }
        } else if let outside {
            NSEvent.removeMonitor(outside)
            self.outside = nil
        }
        show()
    }

    func openGallery(_ tab: Gallery.Tab = .widgets) { gallery.open(tab) }

    // --- colours

    /// How all widgets look.
    var theme = Theme() {
        didSet {
            guard theme != oldValue, listens else { return }
            forget(Theme.parts.map(\.key).filter { theme[$0] != oldValue[$0] })
            colour()
            save()
            plan(keep: true)                            // (from now on the wallpaper counts, or no more)
            gallery.redraw()
        }
    }
    /// A ready theme: all of its parts.
    func wear(_ new: Theme) {
        forget(Theme.parts.map(\.key))
        theme = new
        save()
    }
    /// One part of it.
    func mix(_ part: String, _ key: String) {
        forget([part])
        theme[part] = key
        save()
    }
    /// What a newer version had chosen for these parts goes once something else is chosen for them here.
    private func forget(_ parts: [String]) {
        kept.rest["theme"] = (kept.rest["theme"] as? [String: Any] ?? [:]).filter { !parts.contains($0.key) }
    }
    /// The hue of the wallpaper, and whether the Mac is dark: what a theme starts from.
    private(set) var paperHue = Hue.of("mint")!
    /// The wallpaper may have changed while no colour was taken from it.
    func repaper() { colour() }
    var macDark: Bool { NSApp.effectiveAppearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua }
    var look: CardView.Tone { theme.tone(paper: paperHue, mac: macDark) }

    /// A widget can have a look of its own.
    private func look(_ card: Card) -> CardView.Tone {
        var tone = look
        if let own = card.item.set[Card.own + "look"], ["light", "dark"].contains(own) { tone.dark = own == "dark" }
        if let own = card.item.set[Card.own + "style"], ["solid", "glass"].contains(own) { tone.glass = own == "glass" }
        return tone
    }

    private func colour() {
        // (The wallpaper is read only if a colour is taken from it, or the themes to choose from show it.)
        if Hue.of(theme["colors"]) == nil || gallery.shows(.theme) {
            let file = Wallpaper.file(on: NSScreen.screens.first)
            let changed = file.flatMap { try? FileManager.default.attributesOfItem(atPath: $0.path)[.modificationDate] as? Date }
            if file != paper.url || changed != paper.changed || file == nil {
                paper = (file, changed)
                paperHue = file.flatMap(Wallpaper.hue(of:)) ?? Hue.of("mint")!
            }
        }
        for window in windows {
            window.view.look = look(window.view.card)
            window.fit()
        }
        looked = Date()
        form?.follow()
        if page.map({ $0 == (look, paperHue, macDark) }) != true { page = (look, paperHue, macDark); gallery.recolour() }
    }
    private var looked = Date.distantPast, page: (CardView.Tone, Hue, Bool)?, listens = false

    func changed(_ settings: Settings) {
        self.settings = settings
        everyone()
    }

    /// An option of one widget, from its settings or its menu.
    func choose(_ view: CardView, _ key: String, _ value: String) {
        let card = view.card
        guard card[key] != value else { return }
        card[key] = value
        if key.hasPrefix(Card.own) {
            if value.isEmpty { card.item.set[key] = nil }
            view.look = look(card)
        }
        card.chose(key)
        card.look()
        view.arrange()
        card.keep()
        plan()
    }
    func paint(_ view: CardView, _ color: String) {
        view.card.item.color = color
        view.arrange()
        view.card.keep()
        follow(view)
    }
    /// Its settings, if they are open, show what it is now.
    func follow(_ view: CardView) { if form?.view === view { form?.follow() } }
    /// (for the checks: as if this window had been opened)
    func edits(_ one: Form) { form = one }

    // --- time and news

    private func listen() {
        let center = NotificationCenter.default, workspace = NSWorkspace.shared.notificationCenter
        center.addObserver(self, selector: #selector(seenAgain(_:)), name: NSWindow.didChangeOcclusionStateNotification, object: nil)
        center.addObserver(self, selector: #selector(screens), name: NSApplication.didChangeScreenParametersNotification, object: nil)
        center.addObserver(self, selector: #selector(calendar), name: Agenda.changed, object: nil)
        center.addObserver(self, selector: #selector(moved), name: .NSSystemTimeZoneDidChange, object: nil)
        for name in [NSNotification.Name.NSSystemClockDidChange, .NSCalendarDayChanged, NSLocale.currentLocaleDidChangeNotification] {
            center.addObserver(self, selector: #selector(clock), name: name, object: nil)
        }
        for name in [NSWorkspace.didWakeNotification, NSWorkspace.activeSpaceDidChangeNotification] {
            workspace.addObserver(self, selector: #selector(woke), name: name, object: nil)
        }
        DistributedNotificationCenter.default().addObserver(self, selector: #selector(darker), name: .init("AppleInterfaceThemeChangedNotification"), object: nil)
        net = Net.watch { [weak self] in self?.online() }
        let me = Unmanaged.passUnretained(self).toOpaque()
        if let source = IOPSNotificationCreateRunLoopSource({ me in
            guard let me else { return }
            let board = Unmanaged<Board>.fromOpaque(me).takeUnretainedValue()
            MainActor.assumeIsolated { board.tell { $0 is BatteryCard } }
        }, me)?.takeRetainedValue() {
            CFRunLoopAddSource(CFRunLoopGetMain(), source, .defaultMode)
            power = source
        }
    }
    /// It tells about the battery, and knows this board only by its address: it has to go first.
    nonisolated(unsafe) private(set) var power: CFRunLoopSource?
    deinit { power.map(CFRunLoopSourceInvalidate) }

    private var net: Any?
    private func online() {
        Forecast.shared.again()
        History.shared.again()
        tell { $0 is WeatherCard || $0 is HistoryCard }
    }

    private func tell(_ which: (Card) -> Bool) {
        for window in windows where which(window.view.card) { window.view.card.heard() }
    }
    private func everyone() { tell { _ in true }; plan() }

    @objc private func calendar() {
        for window in windows where window.view.card is DatedCard { window.view.card.heard(); replan(window.view.card) }
        wants()
    }
    /// "All day" is another time now: the events are read anew.
    @objc private func moved() { onMain { Say.forget(); Agenda.shared.forget(); self.everyone() } }
    @objc private func clock() { onMain { Say.forget(); self.everyone() } }
    @objc private func woke() { onMain { self.colour(); self.turn() } }
    @objc private func darker() { DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { MainActor.assumeIsolated { self.colour() } } }
    @objc private func screens() {
        onMain {
            for window in self.windows { window.setFrame(self.place(window.view.card.item), display: true) }
            self.colour()
        }
    }
    nonisolated private func onMain(_ job: @escaping @MainActor () -> Void) { DispatchQueue.main.async { MainActor.assumeIsolated { job() } } }

    private func seen(_ window: CardWindow) -> Bool { window.isVisible && window.occlusionState.contains(.visible) }

    @objc private func seenAgain(_ note: Notification) {
        guard let window = note.object as? CardWindow else { return }
        if seen(window) { due[window.view.card.item.id] = nil }
        turn()
    }

    /// One timer for all: it fires when the first card is due. A card nobody can see waits until it is seen again.
    private func turn() {
        let now = Date()
        if now.timeIntervalSince(looked) > 180 { colour() }                // (nobody says when the wallpaper changes)
        for window in windows where seen(window) || window.view.card.kind.always {
            let card = window.view.card
            if due[card.item.id] ?? .distantPast <= now { card.look(); card.redraw(); due[card.item.id] = card.next(now) ?? .distantFuture }
        }
        plan(keep: true)
    }

    func replan(_ card: Card) {
        due[card.item.id] = card.next(Date()) ?? .distantFuture
        plan(keep: true)
    }

    /// `keep` false: a card may have changed its mind about when.
    func plan(keep: Bool = false) {
        let now = Date()
        if !keep { for window in windows { due[window.view.card.item.id] = window.view.card.next(now) ?? .distantFuture } }
        let mine = Set(windows.map { $0.view.card.item.id })
        due = due.filter { mine.contains($0.key) }
        var first = windows.filter { seen($0) || $0.view.card.kind.always }.compactMap { due[$0.view.card.item.id] }.min() ?? .distantFuture
        if Hue.of(theme["colors"]) == nil, windows.contains(where: seen) { first = min(first, looked + 181) }     // (the wallpaper)
        if let timer, timer.isValid, abs(timer.fireDate.timeIntervalSince(first)) < 0.01 { return }
        timer?.invalidate()
        timer = nil
        guard first < .distantFuture else { return }
        let wait = max(0.05, first.timeIntervalSince(now)), new = Timer(timeInterval: wait, repeats: false) { [weak self] _ in
            MainActor.assumeIsolated { self?.timer = nil; self?.turn() }
        }
        new.tolerance = min(5, wait * 0.05)
        RunLoop.main.add(new, forMode: .common)
        timer = new
    }

    // --- a widget's menu

    func menu(for view: CardView) -> NSMenu {
        let card = view.card, menu = NSMenu()
        menu.autoenablesItems = false
        func line(_ title: String, _ to: NSMenu? = nil, on: Bool = false, _ act: @escaping @MainActor () -> Void) {
            let item = NSMenuItem(title: title, action: #selector(Pick.act), keyEquivalent: ""), pick = Pick(act)
            item.target = pick
            item.representedObject = pick
            item.state = on ? .on : .off
            (to ?? menu).addItem(item)
        }
        func part(_ title: String) -> NSMenu {
            let item = NSMenuItem(title: title, action: nil, keyEquivalent: ""), sub = NSMenu()
            sub.autoenablesItems = false
            item.submenu = sub
            menu.addItem(item)
            return sub
        }
        line("\(card.kind.name) Settings") { self.edit(view) }
        for (title, act) in card.extras { line(title) { act() } }
        menu.addItem(.separator())
        if card.kind.sizes.count > 1 {
            let sub = part("Size")
            for size in card.kind.sizes { line(size.name, sub, on: size == card.size) { self.resize(view, size) } }
        }
        let colours = part("Colour")
        line("Like the others", colours, on: card.item.color.isEmpty) { self.paint(view, "") }
        for (key, name, _) in Hue.named {
            line(name, colours, on: card.item.color == key) { self.paint(view, key) }
        }
        menu.addItem(.separator())
        line("Add Widgets") { self.openGallery() }
        line("Theme") { self.openGallery(.theme) }
        line("Mint's Settings") { self.openSettings() }
        menu.addItem(.separator())
        line("Remove") { self.remove(view) }
        return menu
    }

    func edit(_ view: CardView) {
        form?.close()
        form = Form(view, board: self)
        form?.open()
    }

    func has(_ view: CardView) -> Bool { windows.contains { $0.view === view } }
    func formClosed(_ one: Form) { if form === one { form = nil } }

    func stop() {
        write()
        timer?.invalidate()
        windows.forEach { $0.orderOut(nil) }
    }
}

/// What a line of a menu does.
@MainActor
final class Pick: NSObject {
    private let job: @MainActor () -> Void
    init(_ job: @escaping @MainActor () -> Void) { self.job = job }
    @objc func act() { job() }
}
