// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Video: any video into one that plays anywhere, or a smaller one. The work is done by HandBrake's engine (Engine.swift).

import AppKit

@MainActor
final class Convert: MintApp {
    private var mint: Mint?
    let works = Works(), presets = Presets()
    private(set) lazy var window = ConvertWindow(self)
    private lazy var note = Note()
    private var fetcher: Fetch?, asking = 0
    /// Videos that are made as soon as they were looked into.
    private var atOnce: Set<String> = []
    private(set) var pending: [String] = [], fetched = 0.0, fetchWrong: String?, nothing: String?
    var fetching: Bool { fetcher != nil }
    /// What the next videos start with: the choice of the last time.
    private var last: (look: String, send: Int64) = (Aim.everywhere.rawValue, 0)
    private var lastFile: URL { Engine.home.appendingPathComponent("last") }

    func start(_ mint: Mint) {
        self.mint = mint
        Engine.home = mint.data
        begin(mint.settings)
        tellMint()
    }

    /// (apart, so that the checks can do without Mint)
    func begin(_ settings: Settings) {
        works.settings = settings
        works.cleanUp()
        Pictures.sweep()
        let words = ((try? String(contentsOf: lastFile, encoding: .utf8)) ?? "").split(separator: "\n").map(String.init)
        if let look = words.first, Aim(rawValue: look) != nil || look.hasPrefix("=") { last = (look, words.count > 1 ? Int64(words[1]) ?? 0 : 0) }
        works.needsPlan = { [weak self] item in self?.plan(item) }
        works.changed = { [weak self] item in
            guard let self else { return }
            if let item, item.state == .failed { self.atOnce.remove(item.path) }
            if self.sleepy, !self.works.working.isEmpty { self.sleepy = false; if !self.hush { self.note.calm() } }
            if let item { self.window.refresh(item) } else { self.window.refresh() }
            self.tellMint()
        }
        works.finished = { [weak self] items in self?.finished(items) }
    }

    func changed(_ settings: Settings) {
        works.settings = settings
        works.next()                                        // (more of them at a time, maybe)
        window.refresh()
    }

    func stop() {
        fetcher?.cancel()
        works.stopAll()
        window.close()
    }

    func run(_ command: String, keys: String) {
        switch command {
        case "engine": remove()
        case "window": window.show(); ready()
        default:
            asking += 1
            let now = asking
            Finder.selected { [weak self] files, refused in
                guard let self, self.asking == now else { return }
                let videos = Videos.among(files)
                self.nothing = refused ? "Mint may not ask Finder what you picked: System Settings ▸ Privacy & Security ▸ Automation. Dropping works without it."
                    : !files.isEmpty && videos.isEmpty ? "What you picked in Finder isn't a video." : nil
                let atOnce = command == "now" && !videos.isEmpty
                if !atOnce || !Engine.isHere { self.window.show() }
                self.ready()
                if videos.isEmpty, let nothing = self.nothing, !self.works.items.isEmpty { self.say(refused ? "Mint may not ask Finder what you picked" : nothing.replacingOccurrences(of: ".", with: "")) }
                if videos.isEmpty { self.window.refresh() } else { self.add(videos, atOnce: atOnce) }
            }
        }
    }

    /// Dragged to the notch.
    func open(_ files: [URL], as key: String) {
        asking += 1                                         // (an answer of Finder that is still on its way counts no more)
        nothing = nil
        window.show()
        ready()
        add(files.map(\.path))
    }

    private func ready() { if Engine.isHere { presets.load {} } }
    func openSettings() { mint?.openSettings() }
    func closed() { nothing = nil }

    // --- the engine

    func fetch() {
        guard fetcher == nil, !Engine.isHere else { return }
        (fetched, fetchWrong) = (0, nil)
        fetcher = Fetch(part: { [weak self] part in self?.fetched = part; self?.window.fetched(part) }, done: { [weak self] wrong in
            guard let self else { return }
            (self.fetcher, self.fetchWrong) = (nil, wrong)
            self.window.refresh()
            self.tellMint()
            guard wrong == nil else { return }
            self.ready()
            let waiting = self.pending
            self.pending = []
            self.add(waiting)
        })
        window.refresh()
        tellMint()
    }
    func stopFetching() {
        guard fetched < 1 else { return }                    // (it is here: it's being checked, which takes a moment)
        fetcher?.cancel()
        fetcher = nil
        atOnce = []
        window.refresh()
        tellMint()
    }

    private func remove() {
        guard works.working.isEmpty, works.waiting.isEmpty else { return window.show() }
        works.remove(works.items)
        Engine.remove()
        window.refresh()
        tellMint()
    }

    // --- videos

    func add(_ picked: [String], atOnce now: Bool = false) {
        guard !picked.isEmpty else { return }
        guard Engine.isHere else {
            let videos = Videos.among(picked)
            if now { atOnce.formUnion(videos) }
            pending += videos.filter { !pending.contains($0) }
            return window.refresh()
        }
        DispatchQueue.global(qos: .userInitiated).async {                  // (a folder can be big)
            let videos = Videos.among(picked)
            DispatchQueue.main.async { MainActor.assumeIsolated {
                self.nothing = videos.isEmpty ? "There was no video in it." : nil
                if videos.isEmpty {
                    if !self.works.items.isEmpty { self.say("There was no video in it") }
                    return self.window.refresh()
                }
                if now { self.atOnce.formUnion(videos) }
                if videos.count >= Videos.most { self.say("The first \(Videos.most) videos came in") }
                self.works.add(videos)
                for item in self.works.items where item.state == .ready && item.plan != nil && self.atOnce.remove(item.path) != nil { self.works.start(item) }
            } }
        }
    }

    /// A video gets the settings of the last time.
    func plan(_ item: Item, afresh: Bool = false) {
        guard let film = item.film else { return }
        let done: (Recipe?) -> Void = { [weak self] recipe in
            guard let self, item.film == film, item.state == .ready else { return }
            guard let recipe else {
                (item.state, item.wrong) = (.failed, "The engine doesn't answer")
                self.works.changed?(item)
                return
            }
            var plan = Plan(recipe: recipe, look: self.last.look)
            plan.send = self.last.look == Aim.send.rawValue ? max(1_000_000, self.last.send) : recipe.send
            plan.frame = recipe.frame
            plan.sound(film, after: plan)
            plan.lines = Plan.lines(film, recipe.home)
            item.plan = plan
            afresh ? self.window.refresh() : self.works.changed?(item)
            self.window.refresh(redraw: item)
            if self.atOnce.remove(item.path) != nil { self.works.start(item) }
        }
        if let look = Aim(rawValue: last.look) { return presets.get(look, film, done) }
        let name = String(last.look.dropFirst())
        if let own = presets.own.first(where: { $0.name == name }) { return done(own) }
        presets.get(name) { [weak self] recipe in
            if recipe != nil { return done(recipe) }
            self?.last = (Aim.everywhere.rawValue, 0)                       // (a preset that is gone)
            self?.presets.get(.everywhere, film, done)
        }
    }

    func change(_ item: Item, _ job: (inout Plan) -> Void) {
        guard var plan = item.plan else { return }
        job(&plan)
        item.plan = plan
        if plan.look == Aim.send.rawValue { remember(plan) }
    }

    private func remember(_ plan: Plan) {
        guard Aim(rawValue: plan.look) != nil || plan.look.hasPrefix("=") else { return }
        last = (plan.look, plan.send)
        try? "\(plan.look)\n\(plan.send)".write(to: lastFile, atomically: true, encoding: .utf8)
    }

    /// One of the four. What belongs to this video alone stays: the part that is kept, its subtitles, its edges, its tracks.
    func aim(_ item: Item, _ look: Aim) {
        guard let film = item.film else { return }
        presets.get(look, film) { [weak self] recipe in
            guard let recipe else { return }
            self?.put(recipe, look.rawValue, look == .send ? 25_000_000 : 0, on: item, film)
        }
    }
    func preset(_ item: Item, _ name: String) {
        guard let film = item.film else { return }
        presets.get(name) { [weak self] recipe in if let recipe { self?.put(recipe, "=" + name, 0, on: item, film) } }
    }
    func preset(_ item: Item, _ own: Recipe) { if let film = item.film { put(own, "=" + own.name, own.send, on: item, film) } }

    private func put(_ recipe: Recipe, _ look: String, _ send: Int64, on item: Item, _ film: Film) {
        guard var plan = item.plan, item.film == film, item.state != .working else { return }        // (the engine took a moment to answer)
        let old = plan.recipe, before = plan
        plan.recipe = recipe
        if recipe.turn == 0, !recipe.mirror { (plan.recipe.turn, plan.recipe.mirror) = (old.turn, old.mirror) }       // (a saved one can bring its own)
        if recipe.frame > 0 { plan.frame = recipe.frame }
        if old.cut == 3 { plan.recipe.cut = 3 }
        (plan.look, plan.send) = (look, look == Aim.send.rawValue && plan.send > 0 ? plan.send : send)
        plan.fit(film, from: old.home)
        plan.sound(film, after: before)
        item.plan = plan
        item.guess = 0
        remember(plan)
        window.refresh(redraw: item)
    }

    /// The same for the others: but not what is about this one video.
    func useForAll(_ item: Item) {
        guard let plan = item.plan else { return }
        for other in works.items where other !== item && other.state == .ready {
            guard let film = other.film, var new = other.plan else { continue }
            let old = new.recipe
            (new.recipe, new.look, new.send, new.frame) = (plan.recipe, plan.look, plan.send, plan.frame)
            if new.recipe.cut == 3 { new.recipe.cut = 0 }
            (new.recipe.turn, new.recipe.mirror) = (old.turn, old.mirror)
            let tracks = other.plan?.picks(film).map(\.number) ?? []                 // (which tracks go in stays, how they sound is copied)
            new.fit(film, from: old.home)
            if plan.sounds != nil || new.sounds != nil, !tracks.isEmpty, let first = item.film.flatMap({ plan.picks($0).first }) {
                new.sounds = tracks.map { track in var pick = first; pick.number = track; return pick }
            } else if let was = other.plan { new.sound(film, after: was) }
            other.plan = new
            other.guess = 0
        }
        say("Set for all videos")
    }

    func keep(_ item: Item, _ plan: Plan, as name: String) {
        var kept = plan.recipe
        if kept.cut == 3 { kept.cut = 0 }                                       // (the edges of this one video)
        (kept.send, kept.frame) = (plan.send, plan.frame)
        if let sound = plan.sounds?.first { kept.keep(sound) }
        presets.keep(kept, as: name)
        change(item) { $0.look = "=" + name; $0.recipe.name = name }
        if let plan = item.plan { remember(plan) }
        window.refresh(redraw: item)
    }

    /// The presets the user made in HandBrake, if there are some.
    static func handBrakes() -> URL? {
        let home = FileManager.default.homeDirectoryForCurrentUser
        return ["Library/Containers/fr.handbrake.HandBrake/Data/Library/Application Support/HandBrake/UserPresets.json", "Library/Application Support/HandBrake/UserPresets.json"]
            .map(home.appendingPathComponent).first { FileManager.default.fileExists(atPath: $0.path) }
    }

    func start() {
        works.ready.forEach { if let plan = $0.plan { remember(plan) } }
        works.start()
    }

    func clear() { works.remove(works.items.filter { $0.state == .done }) }

    func placeWords(_ item: Item?) -> String {
        if let item, works.settings.choice("save") != "downloads", works.settings.choice("save") != "movies", works.place(item) != (item.path as NSString).deletingLastPathComponent { return "Saved in Movies" }
        return ["downloads": "Saved in Downloads", "movies": "Saved in Movies"][works.settings.choice("save")] ?? "Saved beside the video"
    }

    // --- to the user

    var hush = false                         // (the checks: no words on the screen)
    private(set) var said = ""
    private func say(_ words: String) {
        said = words
        if !hush { note.say(words, nil, stays: 4) }
    }
    /// The Mac counts down to sleep. New work ends that.
    private(set) var sleepy = false
    lazy var sleeps: () -> Bool = { [unowned self] in works.settings.on("sleep") }
    private func finished(_ items: [Item]) {
        let good = items.filter { $0.state == .done }, bad = items.count - good.count, files = good.compactMap(\.made).map { URL(fileURLWithPath: $0) }
        sleepy = sleeps() && (window.isOpen || !files.isEmpty)
        if hush { return }
        if works.settings.on("show"), !files.isEmpty { NSWorkspace.shared.activateFileViewerSelecting(files) }
        let words = good.isEmpty ? (items.count == 1 ? "A video couldn't be converted" : "The videos couldn't be converted")
            : (good.count == 1 ? "“\(files[0].lastPathComponent)” is ready" : "\(good.count) videos are ready") + (bad > 0 ? ", \(bad) didn't work" : "")
        if sleepy {
            return note.count(words + ". The Mac goes to sleep") { [weak self] in if let works = self?.works, works.working.isEmpty, works.waiting.isEmpty { Convert.sleep() } }
        }
        guard !(window.isOpen && NSApp.isActive) else { return }
        note.say(words, good.isEmpty ? ("Show", { [weak self] in self?.window.show() }) : ("Show in Finder", { NSWorkspace.shared.activateFileViewerSelecting(files) }))
    }

    private static func sleep() {
        let run = Process()
        run.executableURL = URL(fileURLWithPath: "/usr/bin/pmset")
        run.arguments = ["sleepnow"]
        try? run.run()
    }

    private var told = ""
    /// The line on the app's page in Mint's settings.
    private func tellMint() {
        let busy = works.working.count + works.waiting.count
        let words = fetching ? "Getting the engine" : busy > 0 ? (works.paused ? "Paused" : "Converting \(busy == 1 ? "a video" : "\(busy) videos")") : Engine.isHere ? "Ready" : "Open it once to get the engine"
        if words != told { told = words; mint?.status(words) }
    }
}

extension Plan {
    /// After the settings of another preset came in: the subtitles and sound that this kind of file can hold.
    mutating func fit(_ film: Film, from home: String) {
        let new = recipe.home
        if lines == Plan.lines(film, home) { lines = Plan.lines(film, new) } else if new != home {
            lines = lines.filter { line in line.burned || !line.file.isEmpty || (new != "webm" && (new == "mkv" || film.words.first { $0.number == line.number }?.text == true)) }
        }
        let coders = Pick.coders(new).map(\.id), coder = coders.contains(recipe.sound) ? recipe.sound : new == "webm" ? "opus" : "ca_aac"
        if let old = sounds { sounds = old.map { pick in var pick = pick; if pick.coder != "copy" || new == "webm" { (pick.coder, pick.kbps) = (coder, recipe.soundKbps) }; return pick } }
    }
}

/// A few words at the top of the screen, when the window isn't there to say it.
@MainActor
final class Note {
    private let panel = GlassPanel(level: .statusBar)
    private var turn = 0

    func say(_ words: String, _ button: (String, () -> Void)?, stays: Double = 8) {
        turn += 1
        let now = turn
        show(words, button.map { [$0] } ?? [])
        DispatchQueue.main.asyncAfter(deadline: .now() + stays) { [weak self] in if self?.turn == now { self?.panel.hide() } }
    }

    /// The countdown ends: there is work again.
    func calm() {
        turn += 1
        panel.hide()
    }

    /// Counts down from 30, and can be stopped.
    func count(_ words: String, _ then: @escaping () -> Void) {
        turn += 1
        let now = turn
        func step(_ left: Int) {
            guard turn == now else { return }
            if left == 0 { panel.hide(); return then() }
            show("\(words) in \(left) s", [("Stay awake", { [weak self] in self?.turn += 1; self?.panel.hide() })])
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) { step(left - 1) }
        }
        step(30)
    }

    private func show(_ words: String, _ buttons: [(String, () -> Void)]) {
        panel.glass.subviews.forEach { $0.removeFromSuperview() }
        let line = label(words, size: 13, weight: .medium)
        line.lineBreakMode = .byTruncatingMiddle
        line.sizeToFit()
        line.frame = NSRect(x: 18, y: 15, width: min(420, line.frame.width + 4), height: 18)
        panel.glass.addSubview(line)
        var x = line.frame.maxX + 14
        for (title, job) in buttons {
            let button = Soft.make(title, .main) { [weak self] in job(); self?.turn += 1; self?.panel.hide() }
            button.setFrameOrigin(NSPoint(x: x, y: 10))
            panel.glass.addSubview(button)
            x = button.frame.maxX + 10
        }
        let screen = (NSScreen.main ?? NSScreen.screens.first)?.visibleFrame ?? .zero, size = NSSize(width: x + 4, height: 48)
        panel.show(NSRect(x: (screen.midX - size.width / 2).rounded(), y: screen.maxY - size.height - 12, width: size.width, height: size.height))
    }
}

/// What is picked in Finder.
enum Finder {
    private static let script = """
    tell application "Finder"
    set out to ""
    repeat with i in (get selection)
    set out to out & POSIX path of (i as alias) & (ASCII character 0)
    end repeat
    return out
    end tell
    """

    /// `refused`: Mint may not ask it.
    static func selected(_ then: @escaping @MainActor ([String], Bool) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let ask = Process(), out = Pipe(), wrong = Pipe()
            ask.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
            ask.arguments = ["-e", script]
            ask.standardOutput = out
            ask.standardError = wrong
            ask.standardInput = FileHandle.nullDevice
            var said = Data(), sorry = Data()
            if (try? ask.run()) != nil {
                DispatchQueue.global().asyncAfter(deadline: .now() + 60) { if ask.isRunning { ask.terminate() } }     // (the first time macOS asks the user)
                said = out.fileHandleForReading.readDataToEndOfFile()
                sorry = wrong.fileHandleForReading.readDataToEndOfFile()
                ask.waitUntilExit()
            }
            var files: [String] = []
            for part in String(decoding: said, as: UTF8.self).split(separator: "\0") where part != "\n" {
                files.append(part.count > 1 && part.hasSuffix("/") ? String(part.dropLast()) : String(part))
            }
            let refused = String(decoding: sorry, as: UTF8.self).contains("-1743")
            DispatchQueue.main.async { MainActor.assumeIsolated { then(files, refused) } }
        }
    }
}
