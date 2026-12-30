// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Shots: pictures of the screen, long pages, the words in a picture and recordings; and what is done with them afterwards.

import AppKit

@MainActor
final class Shots: MintApp {
    private var mint: Mint?, settings = Settings(), home = FileManager.default.temporaryDirectory
    private let pick = Pick(), cards = Cards()
    private var editors: [Editor] = [], long: Long?, rec: Rec?, last: Shot?, picture: Shot?, keeping: [Shot] = [], seeking: [Shot] = [], before: Before?, busy = false
    private var gifs: [ObjectIdentifier: (Process, Pipe)] = [:]
    static let door = "The first time, macOS asks if Mint may record the screen"

    func start(_ mint: Mint) {
        self.mint = mint
        home = mint.data.appendingPathComponent("now", isDirectory: true)
        before = Before(mint.data.appendingPathComponent("area.json"))
        tidy()
        Ready.start(mint.data.appendingPathComponent("reader"))
        cards.onAct = { [weak self] act, card in self?.act(act, card) }
        cards.onGone = { [weak self] shot in self?.release(shot) }
        // A screen came or went: what is frozen on them is no longer true.
        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in MainActor.assumeIsolated { self?.pick.close(nil) } }
        changed(mint.settings)
    }

    /// What an earlier run left: a recording that was never put in its place is saved, the rest goes. (The one that made it may still be ending.)
    private func tidy() {
        let home = home, began = Date()
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { MainActor.assumeIsolated { [weak self] in
            guard self != nil else { return }
            Task {
                let saved = await Task.detached { Rec.rescue(home, to: Keep.folder(), before: began) }.value
                if saved > 0 { Say.words(saved == 1 ? "Your last recording was saved" : "\(saved) recordings were saved", seconds: 4) }
            }
        } }
    }

    func changed(_ settings: Settings) {
        self.settings = settings
        cards.left = settings.choice("side") == "left"
        cards.seconds = Double(settings.choice("card")) ?? 10
        ready()
    }

    private func ready() {
        let sees = Grab.allowed
        mint?.status(sees ? "" : "Waits until Mint may record the screen", needs: (sees ? [] : ["screen"]) + (AXIsProcessTrusted() ? [] : ["accessibility"]))
    }
    /// Without it macOS only gives the wallpaper.
    private func may() -> Bool {
        if Grab.allowed { return true }
        ready()
        CGRequestScreenCaptureAccess()
        Say.words("Mint needs Screen Recording first", symbol: "lock.fill", color: Look.warm, seconds: 4)
        mint?.openSettings()
        return false
    }

    func run(_ command: String, keys: String) {
        switch command {
        case "take": choose(.picture)
        case "text": choose(.text)
        case "long": if let long { long.finish() } else { choose(.long) }
        case "record": if let rec { rec.stop() } else { choose(.film) }
        case "screen": whole()
        case "again": again()
        case "hide": if let picture { bring(picture); hide(picture) } else { Say.words("There is no screenshot yet", symbol: "camera.viewfinder", color: Look.warm) }
        case "markup": copied()
        case "last": if let last { bring(last) } else { Say.words("There is no screenshot yet", symbol: "camera.viewfinder", color: Look.warm) }
        case "keyboard": NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.Keyboard-Settings.extension?Shortcuts")!)
        default: break
        }
    }

    func stop() {
        pick.close(nil)
        long?.end(nil, "")
        rec?.stop()                                                          // (its own program finishes the file, and the next start puts it in its place)
        for (process, _) in gifs.values { process.terminate() }
        // What was drawn and isn't in a file yet: as a picture of its own if nobody said Done, or as Done would have done it.
        var needed = Set<String>()
        func late(_ shot: Shot, _ sheet: Sheet, over: URL?, _ after: Shot.After, hides: Bool = false) {
            if Late.start(shot, sheet, over: over, after: after, folder: Keep.folder(), hides: hides), let source = shot.source { needed.insert(source.lastPathComponent) }
        }
        for editor in editors { if let sheet = editor.rest() { late(editor.shot, sheet, over: editor.isEnding ? editor.shot.file : nil, editor.way(after), hides: editor.busy) } }
        // (private things were still looked for: that is done first)
        for shot in seeking {
            if shot.file != nil || shot.isOn() { late(shot, shot.sheet, over: shot.file, shot.file != nil && !shot.isOn() ? .save : .copy, hides: true) }
        }
        for shot in keeping where shot.isSaving && !shot.seeks {
            shot.hurry()
            late(shot, shot.sheet, over: shot.file, shot.mayCopy() || shot.isOn() ? after : .save)
        }
        for url in (try? FileManager.default.contentsOfDirectory(at: home, includingPropertiesForKeys: nil)) ?? [] where !url.lastPathComponent.hasPrefix("film-") && !needed.contains(url.lastPathComponent) { try? FileManager.default.removeItem(at: url) }
    }

    // --- choosing

    private func choose(_ want: Want) {
        if pick.isOpen { return pick.want == want ? pick.close(nil) : pick.turn(want) }          // (the same keys again: never mind)
        guard !busy, long == nil else { return }
        guard rec == nil || want != .film else { return }
        guard may() else { return }
        busy = true
        Task {
            defer { busy = false }
            let windows = Grab.windows()
            guard let stills = try? await Grab.stills() else { return failed() }
            pick.open(stills, windows: windows, want: want, loupe: settings.on("loupe")) { picked in if let picked { self.take(picked) } }
        }
    }
    private func failed() {
        ready()
        Say.words("The screen couldn't be read", symbol: "exclamationmark.triangle.fill", color: Look.warm, seconds: 3)
    }

    private func take(_ picked: Picked) {
        let screen = picked.still.screen, unit = CGFloat(picked.still.image.width) / screen.frame.width
        switch picked.want {
        case .picture:
            before?.area = (picked.still.display, picked.area)
            Task {
                var image: CGImage?
                if let window = picked.window, window.layer == 0 { image = await Grab.window(window.id) }          // (whole, also where another window is over it)
                guard let image = image ?? Grab.cut(picked.still, picked.area) else { return failed() }
                await kept(image, unit: unit, screen: screen)
            }
        case .text:
            guard let image = Grab.cut(picked.still, picked.area) else { return failed() }
            words(image, screen)
        case .long:
            guard min(picked.area.width, picked.area.height) >= 60 else { return Say.words("Choose a bigger part of the page", symbol: "rectangle.expand.vertical", color: Look.warm, on: screen) }
            let long = Long(picked)
            self.long = long
            long.start { [weak self] image, words in
                guard let self else { return }
                self.long = nil
                if let image { Task { await self.kept(image, unit: unit, screen: screen, words: words) } } else if !words.isEmpty { Say.words(words, symbol: "exclamationmark.triangle.fill", color: Look.warm) }
            }
        case .film: record(picked)
        }
    }

    private func whole() {
        guard may(), !busy, !pick.isOpen, long == nil else { return }
        busy = true
        Task {
            defer { busy = false }
            guard let still = try? await Grab.stills(only: NSScreen.under).first else { return failed() }
            await kept(still.image, unit: CGFloat(still.image.width) / still.screen.frame.width, screen: still.screen)
        }
    }

    private func again() {
        guard let (display, area) = before?.area, let screen = NSScreen.screens.first(where: { $0.display == display }) else { return choose(.picture) }
        guard may(), !busy, !pick.isOpen, long == nil else { return }
        busy = true
        Task {
            defer { busy = false }
            guard let still = try? await Grab.stills(only: screen).first, let image = Grab.cut(still, area) else { return failed() }
            await kept(image, unit: CGFloat(still.image.width) / screen.frame.width, screen: screen)
        }
    }

    // --- a picture that was taken

    private var after: Shot.After { Shot.After(rawValue: settings.choice("after")) ?? .both }

    private func newest(_ shot: Shot) {
        let old = [last, picture].compactMap { $0 }
        last = shot
        if !shot.isFilm { picture = shot }
        old.forEach(release)
    }
    /// The last one, or the last picture before a recording: "last" and "hide" still need them.
    private func isNewest(_ shot: Shot) -> Bool { last === shot || picture === shot }
    /// What we kept for it goes, unless it is still in use somewhere.
    private func release(_ shot: Shot) {
        guard !isNewest(shot), !cards.all.contains(where: { $0.shot === shot }), !editors.contains(where: { $0.shot === shot }), !(keeping + seeking).contains(where: { $0 === shot }) else { return }
        shot.forget()
    }
    private func kept(_ image: CGImage, unit: CGFloat, screen: NSScreen?, words: String = "") async {
        let shot = Shot(unit: unit, screen: screen, home: home)
        newest(shot)
        let (said, good) = await changed(shot, image)
        card(shot, words.isEmpty ? said : words, warm: !good || !words.isEmpty)
    }
    /// The card, or only its words when the user wants no cards.
    private func card(_ shot: Shot, _ words: String, warm: Bool = false) {
        guard settings.choice("card") != "none" else { return Say.words(words, symbol: warm ? "exclamationmark.triangle.fill" : "checkmark.circle.fill", color: warm ? Look.warm : Look.mint, on: shot.screen) }
        _ = cards.show(shot, words: words, warm: warm)
    }
    private func bring(_ shot: Shot) {
        if shot.seeks, !cards.all.contains(where: { $0.shot === shot }) { return Say.words("Still looking for private things…", symbol: "eye.slash") }
        guard let url = shot.now, FileManager.default.fileExists(atPath: url.path) else { return Say.words("It isn't there any more", symbol: "questionmark.circle", color: Look.warm) }
        _ = cards.show(shot, words: shot.isFilm ? "Your last recording" : "Your last screenshot")
    }

    private func act(_ act: Cards.Act, _ card: Card) {
        let shot = card.shot
        guard act == .close || !card.isBusy else { return }
        guard act == .close || act == .trash || shot.now.map({ FileManager.default.fileExists(atPath: $0.path) }) == true else { return card.say("It isn't there any more", warm: true) }
        switch act {
        case .open: if shot.isFilm { if let file = shot.file { NSWorkspace.shared.open(file) } } else { edit(shot) }
        case .copy:
            if shot.isFilm, let file = shot.file { Keep.copy(file: file) } else if let url = shot.now, let png = try? Data(contentsOf: url) { shot.copy(png) }
            card.say("Copied")
        case .hide: hide(shot)
        case .pin: if let image = shot.now.flatMap(Keep.open) { Pin.add(image, unit: shot.unit, on: shot.screen); cards.close(card) }
        case .show: if let file = shot.file { NSWorkspace.shared.activateFileViewerSelecting([file]) }
        case .gif: gif(card)
        case .close: cards.close(card)
        case .trash:
            if let file = shot.file, FileManager.default.fileExists(atPath: file.path) {
                guard (try? FileManager.default.trashItem(at: file, resultingItemURL: nil)) != nil else { return card.say("It couldn't be moved to the Trash", warm: true) }
            }
            if last === shot { last = nil }
            if picture === shot { picture = nil }
            cards.close(card)
        }
    }

    // --- marking up

    private func edit(_ shot: Shot) {
        if let open = editors.first(where: { $0.shot === shot }) { return open.open() }
        if cards.all.contains(where: { $0.shot === shot && $0.isBusy }) { return }
        guard let image = shot.original() else { return Say.words("It isn't there any more", symbol: "questionmark.circle", color: Look.warm) }
        let editor = Editor(shot, image)
        editors.append(editor)
        if let card = cards.all.first(where: { $0.shot === shot }) { cards.close(card, forget: false) }
        editor.onCopy = { [weak shot] image in if let shot, let png = Keep.png(image, unit: shot.unit) { shot.copy(png) } }
        editor.onRead = { [weak self, weak editor] image in self?.words(image, editor?.window.screen) }
        editor.onDone = { [weak self] editor, image in
            guard let self else { return }
            self.editors.removeAll { $0 === editor }
            guard let image else { return self.release(shot) }
            self.newest(shot)
            Task {
                let (said, good) = await self.changed(shot, image, copies: editor.copies)
                self.card(shot, said, warm: !good)
                self.release(shot)
            }
        }
        editor.open()
    }

    /// Into its file, or wherever pictures go. If the app has to end meanwhile, stop() sees to it.
    private func changed(_ shot: Shot, _ image: CGImage, copies: Bool = true) async -> (String, Bool) {
        keeping.append(shot)
        defer { keeping.removeAll { $0 === shot } }
        return await shot.keep(image, after, copies: copies)
    }

    private func hide(_ shot: Shot) {
        guard let image = shot.original() else { return }
        if let open = editors.first(where: { $0.shot === shot }) { open.open(); return open.seekPrivate() }
        guard let card = cards.all.first(where: { $0.shot === shot }), !card.isBusy, !shot.seeks else { return }
        card.work(true, Ready.words("Looking for private things…"))
        shot.seeks = true
        seeking.append(shot)
        Task {
            defer {
                shot.seeks = false
                seeking.removeAll { $0 === shot }
                release(shot)
            }
            let reading = await Job.read(image, correct: false)
            // (until the file is the new one the card gives nothing away)
            @MainActor func over(_ words: String, warm: Bool = false) {
                card.work(false)
                card.say(words, warm: warm)
                card.wait(cards.seconds)
                if warm, !cards.all.contains(where: { $0 === card }) { Say.words(words, symbol: "exclamationmark.triangle.fill", color: Look.warm, seconds: 4) }
            }
            guard let reading else { return over("The picture couldn't be read. Nothing is hidden", warm: true) }
            let sheet = Editor.cover(reading.hide, on: shot.sheet)
            guard sheet != shot.sheet || shot.behind else { return over(Editor.found(reading.hide.count)) }
            guard let done = Painter(image: image, unit: shot.unit).result(sheet) else { return over("The picture couldn't be made. Nothing is hidden", warm: true) }
            shot.sheet = sheet
            // It takes the place of the picture on the clipboard, if that is still there. Anything newer stays.
            let isOn = shot.isOn(), (said, good) = await changed(shot, done, copies: false)
            card.work(false)
            if cards.all.contains(where: { $0 === card }) { _ = cards.show(shot, words: !good ? said : isOn || after == .save ? Editor.found(reading.hide.count) : "Hidden. Click Copy to copy it again", warm: !good) }
        }
    }

    /// Any picture on the clipboard, also one that another app put there.
    private func copied() {
        let board = NSPasteboard.general, file = (board.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL])?.first
        let data = board.data(forType: .png) ?? board.data(forType: .tiff)
        guard let source = file.flatMap({ CGImageSourceCreateWithURL($0 as CFURL, nil) }) ?? data.flatMap({ CGImageSourceCreateWithData($0 as CFData, nil) }), let image = Keep.upright(source) else {
            return Say.words("There is no picture on the clipboard", symbol: "doc.on.clipboard", color: Look.warm)
        }
        markUp(image, source)
    }
    /// Pictures that were dragged to the notch: each in an editor of its own. The files stay as they are.
    func open(_ files: [URL], as key: String) {
        for file in files {
            guard let source = CGImageSourceCreateWithURL(file as CFURL, nil), let image = Keep.upright(source) else {
                Say.words("“\(file.lastPathComponent)” couldn't be opened", symbol: "exclamationmark.triangle.fill", color: Look.warm)
                continue
            }
            markUp(image, source)
        }
    }
    private func markUp(_ image: CGImage, _ source: CGImageSource) {
        let shot = Shot(unit: Keep.unit(source), screen: NSScreen.under, home: home)
        guard shot.hold(image) else { return Say.words("The picture couldn't be opened", symbol: "exclamationmark.triangle.fill", color: Look.warm) }
        edit(shot)
    }

    // --- words

    private func words(_ image: CGImage, _ screen: NSScreen?) {
        Say.words(Ready.words("Reading…"), symbol: "text.viewfinder", seconds: Job.patience(image), on: screen)
        let board = NSPasteboard.general.changeCount
        Task {
            guard let reading = await Job.read(image, correct: true) else { return Say.words("It couldn't be read", symbol: "exclamationmark.triangle.fill", color: Look.warm, on: screen) }
            let text = Shots.text(reading)
            guard !text.isEmpty else { return Say.words("There are no words in it", symbol: "text.viewfinder", color: Look.warm, on: screen) }
            guard NSPasteboard.general.changeCount == board else { return Say.words("You copied something else meanwhile. That stays", symbol: "doc.on.clipboard", color: Look.warm, seconds: 4, on: screen) }
            Keep.copy(words: text)
            Say.words(Shots.told(text, code: reading.words.isEmpty), seconds: 3, on: screen)
        }
    }
    /// The words, and what the codes say, unless it is written there as well.
    static func text(_ reading: Reading) -> String { ([reading.words] + reading.codes.filter { !reading.words.contains($0) }).filter { !$0.isEmpty }.joined(separator: "\n") }
    /// "Copied: the first few words"
    static func told(_ text: String, code: Bool) -> String {
        let line = text.split(whereSeparator: \.isNewline).first.map(String.init) ?? "", short = line.count > 44 ? line.prefix(42) + "…" : line[...], more = text.split(whereSeparator: \.isNewline).count - 1
        return (code ? "Copied the code: " : "Copied: ") + short + (more > 0 ? " and \(more) more line\(more == 1 ? "" : "s")" : "")
    }

    // --- recordings

    private func record(_ picked: Picked) {
        guard rec == nil else { return Say.words("It is recording already. Stop that one first", symbol: "record.circle", color: Look.warm, on: picked.still.screen) }
        let rec = Rec(picked, home: home)
        self.rec = rec
        rec.start(area: picked.area, sound: settings.on("sound"), pointer: settings.on("pointer")) { [weak self] end in
            guard let self else { return }
            self.rec = nil
            switch end {
            case .nothing(let words): Say.words(words, symbol: "exclamationmark.triangle.fill", color: Look.warm, seconds: 4, on: rec.screen)
            case .done(let film, let seconds, let whole):
                let picture = Film.picture(film), folder = Keep.folder()
                Task {
                    guard let file = await Task.detached(operation: { try? Rec.put(film, in: folder) }).value else {
                        return Say.words("The recording couldn't be saved in \(folder.lastPathComponent). Mint tries again when it starts", symbol: "exclamationmark.triangle.fill", color: Look.warm, seconds: 6, on: rec.screen)
                    }
                    let shot = Shot(film: file, screen: rec.screen, home: self.home, seconds: seconds)
                    shot.small = Keep.small(picture, most: 480)
                    shot.size = CGSize(width: shot.small?.width ?? 16, height: shot.small?.height ?? 9)
                    try? FileManager.default.removeItem(at: picture)
                    self.newest(shot)
                    self.card(shot, whole ? "Saved" : "It broke off. What there is was saved", warm: !whole)
                }
            }
        }
    }

    private func gif(_ card: Card) {
        let shot = card.shot
        guard let film = shot.file, !card.isBusy else { return }
        guard shot.seconds <= Gif.mostSeconds else { return card.say("Too long for a GIF: \(Int(Gif.mostSeconds)) seconds at most", warm: true) }
        let to = home.appendingPathComponent("gif-\(UUID().uuidString.prefix(8)).gif"), process = Process(), input = Pipe(), id = ObjectIdentifier(card)
        process.executableURL = Job.program
        process.arguments = ["--job", "gif", film.path, to.path]
        (process.standardInput, process.standardOutput, process.standardError) = (input, FileHandle.nullDevice, FileHandle.nullDevice)
        let board = NSPasteboard.general.changeCount
        process.terminationHandler = { [weak self] process in
            let good = process.terminationStatus == 0
            DispatchQueue.main.async { MainActor.assumeIsolated {
                self?.gifs[id] = nil
                Task { [weak self] in
                    let made = !good ? nil : await Task.detached { try? Rec.put(to, in: film.deletingLastPathComponent(), ending: "gif", name: film.deletingPathExtension().lastPathComponent) }.value
                    try? FileManager.default.removeItem(at: to)
                    card.work(false)
                    card.wait(self?.cards.seconds ?? 10)
                    guard let made else { return card.say("The GIF couldn't be made", warm: true) }
                    // Something newer that was copied meanwhile stays on the clipboard.
                    let copies = NSPasteboard.general.changeCount == board
                    if copies { Keep.copy(file: made) }
                    card.say(copies ? "The GIF is copied, and saved beside it" : "The GIF is saved beside it")
                }
            } }
        }
        do { try process.run() } catch { return card.say("The GIF couldn't be made", warm: true) }
        gifs[id] = (process, input)
        card.work(true, "Making a GIF…")
    }
}

/// The area that was taken last, for "the same area again". Only where it was: a screen's number and four numbers.
struct Before {
    private let url: URL
    init(_ url: URL) { self.url = url }
    var area: (CGDirectDisplayID, CGRect)? {
        get {
            guard let data = try? Data(contentsOf: url), let n = try? JSONDecoder().decode([Double].self, from: data), n.count == 5, n[3] >= 1, n[4] >= 1, let display = CGDirectDisplayID(exactly: n[0]) else { return nil }
            return (display, CGRect(x: n[1], y: n[2], width: n[3], height: n[4]))
        }
        nonmutating set {
            guard let (display, area) = newValue else { return }
            try? JSONEncoder().encode([Double(display), area.minX, area.minY, area.width, area.height]).write(to: url, options: .atomic)
        }
    }
}
