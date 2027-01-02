// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Sound: a volume of its own for every app. This is the part that talks to Mint, remembers what you chose, and puts the window, the sign in the
// menu bar and the engine (Engine.swift) together.

import AppKit
import UniformTypeIdentifiers

@MainActor
final class Sound: NSObject, MintApp, MixerOwner {
    private(set) var wants: [String: Want] = [:]
    private var picture = Picture(), heard: [String: Double] = [:]
    private var settings = Settings(), file = URL(fileURLWithPath: "/dev/null"), saving: DispatchWorkItem?, speaking: DispatchWorkItem?, said = ""
    private weak var mint: Mint?
    private var engine: Engine?
    private lazy var mixer = Mixer(self)
    private lazy var pill = Pill()
    private var bar: NSStatusItem?
    private static var now: Double { ProcessInfo.processInfo.systemUptime }

    // --- what Mint says

    func start(_ mint: Mint) {
        (self.mint, settings) = (mint, mint.settings)
        file = mint.data.appendingPathComponent("volumes.json")
        wants = Saved.read(file)
        if let voice = mint.voice { wants[Own.key] = Own.heard(voice, wants[Own.key] ?? Want(kept: true)) }
        let engine = Engine(log: { [weak mint] in mint?.log($0) }) { [weak self] picture in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.saw(picture) } }
        }
        self.engine = engine
        engine.start(wants.filter { $0.key != Own.key }, calm: calm, quietEnds: settings.on("boost_ends"))
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { _ in engine.anew() }
        sign()
        tell()
    }
    func changed(_ settings: Settings) {
        self.settings = settings
        engine?.set(calm: calm, quietEnds: settings.on("boost_ends"))
        sign()
        renew()
    }
    /// Its slider in Mint's Settings was moved, or Mint's voice was switched on or off.
    func changed(voice: Voice?) {
        guard speaking == nil else { return }                // (being moved here right now)
        let want = wants[Own.key] ?? Want(kept: true), new = Own.heard(voice, want)
        if new != want || voice != nil && wants[Own.key] == nil { wants[Own.key] = new; save() }
        renew()
        tell()
    }
    func stop() {
        if speaking != nil { speaking?.cancel(); speak() }
        mixer.close()
        save(now: true)
        engine?.stop()
    }

    private var calm: Float { settings.on("calls") ? ["half": 0.25, "silent": 0][settings.choice("calm")] ?? 0.05 : 1 }

    func run(_ command: String, keys: String) {
        switch command {
        case "quieter", "louder": step(command == "louder")
        case "mute":
            guard let app = meant() else { return nobody() }
            mute(app.key)
            show(app)
        case "boost": boost(picture.boost > 1 ? 1 : usual, say: true)
        case "normal": allBack(); pill.say("arrow.counterclockwise", "Every app has its own volume again")
        default: mixer.isOpen ? mixer.close() : open()
        }
    }
    /// By voice: "set Spotify 30".
    func asked(_ command: String, words: String) -> String? {
        guard command == "set" else { return nil }
        if let whole = Meant.whole(words) { return asked(whole) }
        guard let (name, order) = Meant.order(words) else { return "FAILED: say which app and how loud, such as Spotify 30." }
        guard var app = Meant.whom(name, known: everyone, here: installed) else {
            if name.contains("facetime") { return "FAILED: macOS keeps the volume of FaceTime calls to itself. The Mac's own volume changes it." }
            let there = picture.players.filter { !$0.isMacsCall && ($0.plays || heard[$0.key] != nil) }.map(\.name).sorted()
            return "FAILED: no app that can be heard is called “\(name)”. " + (there.isEmpty ? "Nothing plays now." : "There is: \(there.joined(separator: ", ")).")
        }
        if let key = picture.sites[app.key] { app = Player(key: key, name: Sites.named(key).name, pid: 0) }       // (what the browser plays has its own volume now)
        var new = Meant.apply(order, to: wants[app.key] ?? Want())
        if !picture.players.contains(where: { $0.key == app.key }) { new.kept = true }             // (it is seen, though it doesn't play)
        put(app.key, new)
        show(app)
        switch app.key == Own.key ? .fine : picture.state {
        case .refused, .several: return "FAILED: " + status(picture.state)
        default:
            if Sites.isSite(app.key), Lines.isBlind(picture) {
                return "FAILED: \(app.name) is kept at \(new.muted ? "silent" : "\(new.percent) %"), but it only counts once Mint may see which websites are open: Privacy & Security ▸ Automation ▸ Hey Mint."
            }
            return new.muted ? "\(app.name) is silent now." : "\(app.name) is at \(new.percent) % now."
        }
    }

    private func asked(_ whole: Meant.Whole) -> String {
        let before = picture.boost, by: Double
        switch whole {
        case .notOurs: return "FAILED: that is the Mac's own volume and no boost: set_volume changes it."
        case .to(let new): by = new
        case .by(let step): by = Boost.fit(((before + step) * 100).rounded() / 100)
        case .more: by = Boost.next(before, up: true)
        case .less: by = Boost.next(before, up: false)
        case .usual: by = usual
        }
        if by > 1, picture.output?.isSeveral == true { return "FAILED: " + status(.several) }
        let refused = picture.state == .refused
        boost(by, say: true)                                 // (also then: perhaps it is allowed by now)
        if by > 1, refused { return "FAILED: " + status(.refused) + ". If that was switched on just now, the boost is on." }
        guard by > 1 else { return before > 1 ? "The boost is off." : "There is no boost: it is off already." }
        return picture.allowed ? "Everything on \(picture.output?.name ?? "the Mac's output") is boosted to \(Boost.words(by)) now. It ends by itself on another output."
            : "The boost is set to \(Boost.words(by)). If macOS asks whether Mint may record system audio, press Allow: that is its name for changing volumes."
    }

    // --- the boost

    /// How strong a key or the widget makes it.
    private var usual: Double { Double(settings.choice("boost_by")).map { Boost.fit($0 / 100) } ?? Boost.usual }
    func boost(_ by: Double) { boost(by, say: false) }
    private func boost(_ by: Double, say: Bool) {
        engine?.boost(by)
        guard say, !mixer.isOpen else { return }
        if by > 1, picture.output?.isSeveral == true { return pill.say("exclamationmark.triangle", "Not on several outputs at once") }
        pill.say(by > 1 ? "bolt.fill" : "bolt.slash.fill", by > 1 ? "Boost " + Boost.words(by) : "Boost is off")
    }
    /// It ended without being asked to.
    private func ended(_ why: Picture.Ended) {
        guard !mixer.isOpen else { return }
        switch why {
        case .output: pill.say("bolt.slash.fill", "Boost is off on \(picture.output?.name ?? "the new output")")
        case .refused: pill.say("exclamationmark.triangle", "Mint isn't allowed to change volumes yet")
        case .several: pill.say("exclamationmark.triangle", "Not on several outputs at once")
        case .quiet: break                                   // (nobody listens)
        }
    }

    // --- what the engine sees

    private func saw(_ new: Picture) {
        let now = Sound.now
        for player in picture.players where player.plays { heard[player.key] = now }           // (until just now, or still)
        for player in new.players where player.plays { heard[player.key] = now }
        let here = Set(new.players.map(\.key))
        heard = heard.filter { here.contains($0.key) }
        let old = picture
        picture = new
        if old.boost > 1, new.boost == 1, let why = new.ended { ended(why) }
        if old.boost != new.boost { sign() }
        renew()
        tell()
    }
    private var sight: Sight {
        let lines = Lines.make(picture, wants, heard: heard, shown: mixer.isOpen ? mixer.keysShown : [], now: Sound.now, calm: settings.on("calls"), own: own, name: called)
        return Sight(output: picture.output, devices: picture.devices, level: picture.level, muted: picture.muted, boost: picture.boost, lines: lines, state: picture.state)
    }
    /// `without`: one that was just taken out; the others stay where they are.
    private func renew(without key: String? = nil) {
        guard mixer.isOpen else { return }
        if let key { mixer.forget(key) }
        mixer.renew(sight)
    }
    /// The name of an app that doesn't run now.
    private func called(_ key: String) -> String? {
        if let name = names[key] { return name }
        guard let place = NSWorkspace.shared.urlForApplication(withBundleIdentifier: key) else { return nil }
        names[key] = place.deletingPathExtension().lastPathComponent
        return names[key]
    }
    private var names: [String: String] = [:]
    /// What Mint's voice is called; "" while it has none.
    private var own: String { mint?.voice == nil ? "" : Own.name(mint?.name ?? "Mint") }
    /// All that can be meant by name: what has a line to the sound, what is kept, the websites.
    private var everyone: [Player] {
        let mints = own.isEmpty ? [] : [Player(key: Own.key, name: own, pid: 0)]
        let others = wants.keys.filter { key in key != Own.key && !picture.players.contains { $0.key == key } }
        return mints + picture.players + others.compactMap { key in
            (Sites.isSite(key) ? Sites.named(key).name : called(key)).map { Player(key: key, name: $0, pid: 0, plays: picture.sites.values.contains(key)) }
        }
    }
    /// The apps on this Mac: those that are open, and those in the folders for apps. Looked up only when somebody says a name that isn't known.
    private func installed() -> [Player] {
        let open = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular }.compactMap { app in
            app.bundleIdentifier.map { Player(key: $0, name: app.localizedName ?? $0, pid: 0) }
        }
        let folders = ["/Applications", "/System/Applications", NSHomeDirectory() + "/Applications"]
        let there = folders.flatMap { folder in
            ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasSuffix(".app") }.compactMap { file in
                Bundle(path: folder + "/" + file)?.bundleIdentifier.map { Player(key: $0, name: String(file.dropLast(4)), pid: 0) }
            }
        }
        var seen: Set<String> = []
        return (open + there).filter { !$0.key.contains("heymint") && seen.insert($0.key).inserted }
    }

    private func status(_ state: Picture.State) -> String {
        switch state {
        case .refused: return "macOS doesn't let Mint change volumes: Privacy & Security ▸ Screen & System Audio Recording"
        case .asking: return "macOS asks if Mint may record system audio: that changes volumes"
        case .several: return "\(picture.output?.name ?? "This output") is several outputs in one: volumes can't change there"
        case .fine where picture.boost > 1: return "Everything is boosted to \(Boost.words(picture.boost))"
        case .fine:
            let many = wants.filter { $0.value.isChanged($0.key) && ($0.key != Own.key || !own.isEmpty) }.count
            return many == 0 ? "Every app has its own volume" : many == 1 ? "One volume is changed" : "\(many) volumes are changed"
        }
    }
    private func tell() {
        let words = status(picture.state)
        if words != said { said = words; mint?.status(words) }
    }

    // --- what the user wants

    private func put(_ key: String, _ want: Want) {
        wants[key] = want.isNothing && !Sites.isSite(key) && key != Own.key ? nil : want
        pass(key)
        save()
        renew()
        tell()
    }
    /// To the one who changes it: Mint its own voice, the engine all others.
    private func pass(_ key: String) {
        guard key == Own.key else { return engine?.set(key, wants[key]) ?? () }
        guard speaking == nil else { return }                // (ten times a second at most, the last one always)
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.speak() } }
        speaking = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.1, execute: work)
    }
    private func speak() {
        speaking = nil
        guard let mint, mint.voice != nil, let want = wants[Own.key] else { return }
        let voice = Voice(level: (want.level * 1000).rounded() / 1000, silent: want.muted)
        if voice != mint.voice { mint.speak(voice) }
    }
    /// A moment after the last change: a slider changes a hundred times.
    private func save(now: Bool = false) {
        saving?.cancel()
        let write = { [weak self] in
            guard let self else { return }
            do { try Saved.write(self.wants, to: self.file) } catch { self.mint?.log("the volumes couldn't be kept: \(error.localizedDescription)") }
        }
        guard !now else { if saving != nil { write(); saving = nil }; return }
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { write(); self?.saving = nil } }
        saving = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6, execute: work)
    }

    func move(_ key: String, to level: Double) { var want = wants[key] ?? Want(); (want.level, want.muted) = (level, false); put(key, want) }
    func mute(_ key: String) { var want = wants[key] ?? Want(); want.muted.toggle(); put(key, want) }
    func back(_ key: String) { put(key, (wants[key] ?? Want()).loudAsUsual) }
    func allBack() {
        engine?.boost(1)
        for (key, want) in wants where want.isChanged(key) {
            wants[key] = key == Own.key ? Want(muted: want.muted, kept: true) : want.loudAsUsual.isNothing && !Sites.isSite(key) ? nil : want.loudAsUsual
            pass(key)
        }
        save()
        renew()
        tell()
    }
    func play(_ key: String, on output: String) { var want = wants[key] ?? Want(); want.output = output; put(key, want) }
    func keep(_ key: String, _ on: Bool) {
        guard !on else {
            var want = wants[key] ?? Want()
            want.kept = true
            put(key, want)
            if Sites.isSite(key) { engine?.askBrowsers() }
            return
        }
        if key == Own.key {                                  // (only the row goes: how Mint speaks stays, and is in its Settings)
            wants[key]?.kept = false
        } else {
            wants[key] = nil
        }
        heard[key] = nil
        pass(key)
        save()
        renew(without: key)
        tell()
    }
    func main(_ level: Double) { engine?.volume(level) }
    func mainMute() { engine?.mute(!picture.muted) }
    func use(_ device: Device) { engine?.use(device) }
    func options() { mint?.openSettings() }
    func allow() {
        mixer.close()
        if let place = URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture") { NSWorkspace.shared.open(place) }
    }

    // --- the app in front

    private func meant() -> Player? {
        guard let app = Meant.app(picture.players, front: NSWorkspace.shared.frontmostApplication?.bundleIdentifier, heard: heard) else { return nil }
        return picture.sites[app.key].map { Player(key: $0, name: Sites.named($0).name, pid: 0) } ?? app
    }
    private func nobody() { pill.say("speaker.slash", "No app plays right now") }
    private func step(_ up: Bool) {
        guard let app = meant() else { return nobody() }
        put(app.key, (wants[app.key] ?? Want()).stepped(up))
        show(app)
    }
    private func show(_ app: Player) {
        guard !mixer.isOpen else { return }
        switch app.key == Own.key ? .fine : picture.state {
        case .refused, .several: pill.say("exclamationmark.triangle", picture.state == .refused ? "Mint isn't allowed to change volumes yet" : "Not on several outputs at once")
        default: pill.level(Row.picture(Line(key: app.key, name: app.name, pid: app.pid)), wants[app.key] ?? Want(), of: app.name)
        }
    }

    // --- adding: before it plays, so that it is right from the first sound

    func add() -> NSMenu {
        let menu = NSMenu(), apps = NSMenu(), sites = NSMenu()
        func small(_ image: NSImage?) -> NSImage? { let copy = image?.copy() as? NSImage; copy?.size = NSSize(width: 18, height: 18); return copy }
        let shown = Set(mixer.keysShown)
        let open = NSWorkspace.shared.runningApplications.filter { app in
            app.activationPolicy == .regular && app.bundleIdentifier.map { !shown.contains($0) && !$0.contains("heymint") } ?? false
        }
        for app in open.sorted(by: { ($0.localizedName ?? "").localizedCaseInsensitiveCompare($1.localizedName ?? "") == .orderedAscending }) {
            guard let key = app.bundleIdentifier else { continue }
            let item = Item(app.localizedName ?? key) { [weak self] in self?.keep(key, true) }
            item.image = small(app.icon)
            apps.addItem(item)
        }
        if !apps.items.isEmpty { apps.addItem(.separator()) }
        apps.addItem(Item("Another app…") { [weak self] in self?.chooseApp() })
        for site in Sites.known where wants[site.key] == nil {
            let item = Item(site.name) { [weak self] in self?.keep(site.key, true) }
            item.image = small(Logos.of(site))
            sites.addItem(item)
        }
        if !sites.items.isEmpty { sites.addItem(.separator()) }
        sites.addItem(Item("Another website…") { [weak self] in self?.typeSite() })
        if !own.isEmpty, wants[Own.key]?.kept == false {
            let item = Item(own) { [weak self] in self?.keep(Own.key, true) }
            item.image = small(Row.picture(Line(key: Own.key, name: own, pid: 0)))
            menu.addItem(item)
        }
        for (title, symbol, sub) in [("An app", "app.fill", apps), ("A website", "globe", sites)] {
            let item = NSMenuItem(title: title, action: nil, keyEquivalent: "")
            item.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
            item.submenu = sub
            menu.addItem(item)
        }
        return menu
    }
    private func chooseApp() {
        mixer.close()
        let panel = NSOpenPanel()
        panel.directoryURL = URL(fileURLWithPath: "/Applications")
        panel.allowedContentTypes = [.application]
        (panel.message, panel.prompt) = ("Which app should have a volume of its own?", "Add")
        NSApp.activate(ignoringOtherApps: true)
        guard panel.runModal() == .OK, let place = panel.url else { return }
        guard let key = Bundle(url: place)?.bundleIdentifier else { return pill.say("exclamationmark.triangle", "This app can't be added") }
        keep(key, true)
        self.open()
    }
    private func typeSite(_ wrong: String = "") {
        mixer.close()
        let alert = NSAlert(), field = NSTextField(frame: NSRect(x: 0, y: 0, width: 260, height: 24))
        alert.messageText = "Which website should have a volume of its own?"
        alert.informativeText = wrong.isEmpty ? "Its address, such as twitch.tv. It counts in Chrome, Brave, Edge and Safari." : "“\(wrong.prefix(60))” isn't the address of a website. It looks like twitch.tv."
        (field.placeholderString, field.stringValue) = ("twitch.tv", wrong)
        alert.accessoryView = field
        alert.addButton(withTitle: "Add")
        alert.addButton(withTitle: "Cancel")
        alert.window.initialFirstResponder = field
        NSApp.activate(ignoringOtherApps: true)
        guard alert.runModal() == .alertFirstButtonReturn else { return }
        guard let key = Sites.key(typed: field.stringValue) else { return typeSite(field.stringValue) }
        keep(key, true)
        self.open()
    }

    // --- the window and the sign in the menu bar

    private func open() {
        let place = bar?.button?.window?.frame, mouse = NSEvent.mouseLocation
        let screen = NSScreen.screens.first { NSMouseInRect(mouse, $0.frame, false) } ?? NSScreen.main
        let seen = place.flatMap { frame in screen.map { $0.frame.intersects(frame) && frame.width > 0 } } ?? false      // (a full menu bar hides signs far outside)
        engine?.watch(true)
        mixer.show(sight, under: seen ? place : nil, on: screen)
    }
    func closed() { engine?.watch(false) }

    private func sign() {
        guard settings.on("bar") else {
            if let bar { NSStatusBar.system.removeStatusItem(bar) }
            return bar = nil
        }
        defer { face() }
        guard bar == nil else { return }
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.autosaveName = "MintSound"
        item.button?.target = self
        item.button?.action = #selector(pressed)
        item.button?.sendAction(on: [.leftMouseDown, .rightMouseDown])
        bar = item
    }
    /// Orange while everything is boosted, so that it isn't forgotten.
    private func face() {
        let on = picture.boost > 1, plain = NSImage.SymbolConfiguration(pointSize: 13, weight: .medium)
        let image = NSImage(systemSymbolName: "slider.vertical.3", accessibilityDescription: on ? "Mint Sound, boost is on" : "Mint Sound")?
            .withSymbolConfiguration(on ? plain.applying(.init(paletteColors: [Look.over])) : plain)
        image?.isTemplate = !on
        bar?.button?.image = image
        bar?.button?.toolTip = on ? "Mint Sound: everything is boosted to \(Boost.words(picture.boost))" : "Mint Sound: a volume for every app"
    }
    @objc private func pressed() {
        if mixer.isOpen { mixer.close() } else if !mixer.justClosed { open() }
    }
}
