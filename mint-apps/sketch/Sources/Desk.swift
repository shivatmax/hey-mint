// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window with one picture or video: tools at the top, the picture, and below what to do with it.

import AVFoundation
import AppKit
import UniformTypeIdentifiers

@MainActor
final class Desk: NSObject, NSWindowDelegate, NSDraggingSource {
    enum Thing { case picture(Picture), video(Clip, CGImage?) }
    static let top: CGFloat = 52, options: CGFloat = 40, foot: CGFloat = 58, least = NSSize(width: 860, height: 520)

    private unowned let studio: Studio
    let found: Found, thing: Thing, window: Pane, paper = Paper(), board: Board
    /// The app the user was in: it gets the result.
    private(set) var target: NSRunningApplication?
    private(set) var way: Way
    private let root = Flat(), head = Flat(), row = Flat(), foot = Flat(), said = label("", size: 12, color: Look.soft)
    private var tools: [(Tool, Key)] = [], undo: Key?, redo: Key?
    private var reel: Reel?, play: Key?, clock: NSTextField?, reelRow: Flat?, screen: AVPlayerLayer?, player: AVPlayer?, watch: Any?, ends: NSObjectProtocol?, playTimes: Times?
    private var old: CALayer?, showing: Task<Void, Never>?, strip: Task<Void, Never>?, starting: Task<Void, Never>?
    private var wanted: (time: Double, exact: Bool)?
    private var job: Clip.Job?, bar: Bar?, made: (sheet: Sheet, file: URL)?, making = Sheet(), closes = false, words = 0
    private var looks = false                                 // for what is private: until it is hidden, nothing leaves
    private var stays = 4.0, holds = false                    // how the next mark on a video shows. 0: to the end

    var clip: Clip? { if case .video(let clip, _) = thing { return clip } else { return nil } }

    init(_ studio: Studio, _ found: Found, _ thing: Thing, target: NSRunningApplication?, way: Way = .paste) {
        (self.studio, self.found, self.thing, self.target, self.way) = (studio, found, thing, target, way)
        let size: CGSize, base: CGImage?
        var extra: CGFloat = 0
        switch thing {
        case .picture(let picture): (size, base) = (CGSize(width: picture.image.width, height: picture.image.height), picture.image)
        case .video(let clip, let first): (size, base, extra) = (clip.size, first, Reel.high + 38)
        }
        board = Board(paper, size: size, base: base)
        let screen = NSScreen.main?.visibleFrame.size ?? NSSize(width: 1280, height: 800), bars = Desk.top + Desk.options + Desk.foot + extra
        let most = NSSize(width: screen.width * 0.86, height: screen.height * 0.88), dots = NSScreen.main?.backingScaleFactor ?? 2
        let fit = min(1, (most.width - 36) / (size.width / dots), (most.height - bars - 20) / (size.height / dots)) / dots * 1.0
        let wide = min(most.width, max(Desk.least.width, size.width * fit + 36)), high = min(most.height, max(Desk.least.height, size.height * fit + bars + 20))
        window = Pane.make(NSSize(width: wide.rounded(), height: high.rounded()), title: "Mint Sketch, \(found.name)")
        super.init()
        window.minSize = Desk.least
        window.delegate = self
        window.contentView = root
        window.onKey = { [weak self] in self?.key($0) ?? false }
        window.onDrop = { [weak self] in self?.studio.open($0, target: self?.target) }
        root.wantsLayer = true
        root.onLayout = { [weak self] in self?.place() }
        for part in [head, row, board, foot] as [NSView] { root.addSubview(part) }
        board.onPick = { [weak self] in self?.pickedChanged() }
        paper.changed = { [weak self] in self?.changed() }
        restore()
        makeHead()
        if let clip { makeReel(clip) }
        makeFoot()
        makeOptions()
        window.setContentSize(NSSize(width: wide.rounded(), height: high.rounded()))
        window.center()
        if case .picture(let picture) = thing, picture.isSmaller { say("It was very large, so this is a smaller copy") }
    }

    func show() {
        guard !Studio.unseen else { return }
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        if !board.isTyping { window.makeFirstResponder(board) }
    }

    private func place() {
        let all = root.bounds
        head.frame = NSRect(x: 0, y: 0, width: all.width, height: Desk.top)
        row.frame = NSRect(x: 0, y: Desk.top, width: all.width, height: Desk.options)
        foot.frame = NSRect(x: 0, y: all.height - Desk.foot, width: all.width, height: Desk.foot)
        var low = foot.frame.minY
        if let reel, let reelRow {
            reel.frame = NSRect(x: 12, y: low - Reel.high, width: all.width - 24, height: Reel.high)
            reelRow.frame = NSRect(x: 0, y: reel.frame.minY - 38, width: all.width, height: 38)
            low = reelRow.frame.minY
        }
        let was = board.frame
        board.frame = NSRect(x: 0, y: row.frame.maxY, width: all.width, height: max(1, low - row.frame.maxY))
        if was != board.frame { board.needsLayout = true }
        layoutHead()
        layoutOptions()
        layoutFoot()
        placeScreen()
    }

    // --- the tools

    private func makeHead() {
        tools = Tool.all.map { tool in
            let about = tool.about
            return (tool, Key.make(symbol: about.symbol, .tool, hint: "\(about.name) (\(about.key))") { [weak self] in self?.take(tool) })
        }
        layoutHead()
        take(board.tool)
    }
    private func layoutHead() {
        let views = tools.map(\.1), wide = views.reduce(CGFloat(-4)) { $0 + $1.frame.width + 4 }
        head.row(views, x: max(84, ((head.bounds.width - wide) / 2).rounded()), gap: 4, high: Desk.top)
    }
    func take(_ tool: Tool) {
        stop()
        board.tool = tool
        for (which, key) in tools { key.on = which == tool }
        makeOptions()
        window.makeFirstResponder(board)
    }

    // --- what the tool, or the mark that is picked, can look like

    private var kind: Kind? { paper.mark(board.picked)?.kind ?? board.tool.kind }
    private var shownFor: String = ""

    private func pickedChanged() {
        reel?.picked = board.picked
        makeOptions()
        makeWhen()
    }

    private func hint(_ text: String) -> NSTextField {
        let line = label(text, size: 12, color: Look.soft)
        line.sizeToFit()
        return line
    }
    private func gap(_ wide: CGFloat = 10) -> NSView { NSView(frame: NSRect(x: 0, y: 0, width: wide, height: 1)) }

    private func makeOptions() {
        let mark = paper.mark(board.picked)
        row.subviews.forEach { $0.removeFromSuperview() }
        var views: [NSView] = []
        if board.tool == .crop {
            views = [hint("Draw over the part to keep, or drag a corner"), gap(), Key.make("Whole \(clip == nil ? "picture" : "video")", .chip) { [weak self] in self?.paper.change { $0.crop = nil } },
                     Key.make("Done", .chip) { [weak self] in self?.take(.draw(.arrow)) }]
        } else if let kind {
            if ![.hide, .light, .stamp].contains(kind) {
                let tint = mark?.tint ?? (kind == .marker ? board.glow : board.tint)
                views += Tint.all.map { entry in
                    let dot = Dot.make(entry.name, tint: entry.tint, big: 16) { [weak self] in self?.color(entry.tint) }
                    dot.on = entry.tint == tint
                    return dot
                }
                views += [Key.make(symbol: "eyedropper", .chip, hint: "Take a colour from the screen") { [weak self] in self?.sample() }, gap()]
            }
            if ![.hide, .light].contains(kind) {
                let step = mark.map { board.measure.step($0) } ?? board.steps[kind] ?? 1
                views += [("Small", CGFloat(6)), ("Medium", 10), ("Large", 15)].enumerated().map { n, about in
                    let dot = Dot.make(about.0, tint: nil, big: about.1) { [weak self] in self?.size(n) }
                    dot.on = n == step
                    return dot
                }
                views.append(gap())
            }
            let style = mark?.style ?? board.styles[kind] ?? Tool.styles(kind).first?.style
            views += Tool.styles(kind).map { entry in
                let chip = Key.make(entry.name, .chip) { [weak self] in self?.style(entry.style) }
                chip.on = entry.style == style
                return chip
            }
            if kind == .stamp {
                let shown = mark?.words ?? board.stamp
                views += Tool.stamps.map { stamp in
                    let key = Key.make(stamp, .chip) { [weak self] in self?.emoji(stamp) }
                    key.setFrameSize(NSSize(width: 30, height: 26))
                    key.on = stamp == shown
                    return key
                }
            }
            if kind == .hide, mark == nil, clip == nil {
                views += [gap(), Key.make("Find private details", symbol: "sparkle.magnifyingglass", .chip, hint: "Finds email addresses, phone and card numbers, passwords and keys, and hides them") { [weak self] in self?.hide(faces: false) },
                          Key.make("Find faces", symbol: "face.dashed", .chip) { [weak self] in self?.hide(faces: true) }]
            }
            if kind == .hide, mark == nil, clip != nil { views += [gap(), hint("It stays where you put it: check it when the picture moves")] }
            if mark == nil {
                let tips: [Kind: String] = [.pen: "Hold still at the end for a straight line, a circle or a box", .number: "Click, or drag to point at something", .text: "⇧⏎ for a new line",
                                            .marker: "Hold ⇧ to keep it straight", .light: "All around it goes darker"]
                if let tip = tips[kind] { views += [gap(), hint(tip)] }
            } else {
                views += [gap(), Key.make(symbol: "trash", .chip, hint: "Remove it (⌫)") { [weak self] in self?.remove() }]
            }
        } else { views = [hint(paper.sheet.marks.isEmpty ? "Nothing drawn yet. Pick a tool above" : "Click something you drew to move or change it")] }
        options = views
        layoutOptions()
    }
    private var options: [NSView] = []
    private func layoutOptions() {
        let wide = options.reduce(CGFloat(-6)) { $0 + $1.frame.width + 6 }
        row.row(options, x: max(12, ((row.bounds.width - wide) / 2).rounded()), gap: 6, high: Desk.options)
    }

    private func color(_ tint: Tint) {
        if kind == .marker { board.glow = tint } else { board.tint = tint }
        if let id = board.picked { paper.change(id) { $0.tint = tint } }
        remember()
    }
    private func sample() {
        NSColorSampler().show { [weak self] color in
            MainActor.assumeIsolated {
                guard let self, let color = color?.usingColorSpace(.sRGB) else { return }
                self.color(Tint(r: color.redComponent, g: color.greenComponent, b: color.blueComponent))
            }
        }
    }
    private func size(_ step: Int) {
        guard let kind else { return }
        board.steps[kind] = step
        let size = board.measure.size(kind, step)
        if let id = board.picked { paper.change(id) { $0.size = size } }
        remember()
    }
    private func style(_ style: Style) {
        guard let kind else { return }
        board.styles[kind] = style
        if let id = board.picked { paper.change(id) { $0.style = style } }
        remember()
    }
    private func emoji(_ stamp: String) {
        board.stamp = stamp
        if let id = board.picked { paper.change(id) { $0.words = stamp } }
        remember()
    }
    func remove() {
        guard let id = board.picked else { return }
        board.write(true)                                     // (if it is a text that is just being written)
        paper.change { $0.marks.removeAll { $0.id == id } }
    }

    /// The colour, sizes and looks stay as they were chosen, for the next picture.
    private func remember() {
        studio.pens = Pens(tint: board.tint, glow: board.glow, steps: board.steps, styles: board.styles, stamp: board.stamp)
        makeOptions()
        if !board.isTyping { window.makeFirstResponder(board) }
    }
    private func restore() {
        guard let pens = studio.pens else { return }
        (board.tint, board.glow, board.steps, board.styles, board.stamp) = (pens.tint, pens.glow, pens.steps, pens.styles, pens.stamp)
    }
    struct Pens { var tint: Tint, glow: Tint, steps: [Kind: Int], styles: [Kind: Style], stamp: String }

    func hide(faces: Bool) {
        guard case .picture(let picture) = thing, !looks else { return }
        looks = true
        say(faces ? "Looking for faces…" : "Reading the picture…", stays: true)
        let style = board.styles[.hide] ?? .blur
        DispatchQueue.global(qos: .userInitiated).async {
            let places = Result { faces ? try Private.faces(picture.image) : try Private.find(picture.image) }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    self.looks = false
                    guard case .success(let places) = places else { return self.say("The picture can't be read") }
                    let old = self.paper.sheet.marks.filter { $0.kind == .hide }.map { Shape.rect($0.points[0], $0.points[1]) }
                    let new = places.filter { place in !old.contains { $0.insetBy(dx: -2, dy: -2).contains(place) } }
                    guard !new.isEmpty else { return self.say(places.isEmpty ? (faces ? "No faces found" : "Nothing private found. Have a look yourself too") : "All of it is hidden already") }
                    self.board.write(true)                    // (a text that is just being written is a step of its own)
                    self.paper.begin()
                    for place in new {
                        var mark = self.board.new(.hide)
                        mark.points = [place.origin, CGPoint(x: place.maxX, y: place.maxY)]
                        mark.style = style
                        _ = self.paper.add(mark)
                    }
                    self.paper.end()
                    let what = faces ? (new.count == 1 ? "1 face" : "\(new.count) faces") : (new.count == 1 ? "1 detail" : "\(new.count) details")
                    self.say("\(what) hidden. Have a look if that is all")
                }
            }
        }
    }

    // --- below

    private var left: [NSView] = [], right: [NSView] = []

    private func makeFoot() {
        foot.subviews.forEach { $0.removeFromSuperview() }
        if let job {
            let bar = Bar(frame: NSRect(x: 0, y: 0, width: 220, height: 6))
            bar.setAccessibilityElement(true)
            bar.setAccessibilityRole(.progressIndicator)
            bar.setAccessibilityLabel("Making the video")
            self.bar = bar
            left = [hint("Making the video…")]
            right = [bar, Key.make("Stop") { job.stop() }]
            return layoutFoot()
        }
        bar = nil
        let undo = Key.make(symbol: "arrow.uturn.backward", .tool, hint: "Undo (⌘Z)") { [weak self] in self?.paper.undo() }
        let redo = Key.make(symbol: "arrow.uturn.forward", .tool, hint: "Redo (⇧⌘Z)") { [weak self] in self?.paper.redo() }
        (self.undo, self.redo) = (undo, redo)
        left = [undo, redo, gap(6), Key.make(symbol: "photo.on.rectangle", .tool, hint: "Another picture or video (⌘O)") { [weak self] in self?.studio.choose(self?.target) }]
        if clip == nil {
            left.append(Key.make(symbol: "text.viewfinder", .tool, hint: "Copy the words in the picture") { [weak self] in self?.copyWords() })
        }
        right = clip == nil ? [Handle.make { [weak self] event, view in self?.dragOut(event, view) }] : []
        right += [Key.make("Save", hint: "Save it as a new file (⌘S)") { [weak self] in self?.save() }]
        if let name = targetName {
            right.append(Key.make("Copy", hint: "Copy it (⌘C)") { [weak self] in self?.copyIt() })
            let words: (title: String, hint: String)
            switch way {
            case .paste: words = ("Paste in \(name)", "Copies it and pastes it in \(name) (Return)")
            case .swap: words = ("Put back in \(name)", "Puts it in \(name) in the place of the old one (Return)")
            case .choose: words = ("Use in \(name)", "Saves it as a new file and picks that in \(name) (Return)")
            }
            right.append(Key.make("\(words.title)  ⏎", .main, hint: words.hint) { [weak self] in self?.paste() })
        } else { right.append(Key.make("Copy  ⏎", .main, hint: "Copy it (Return)") { [weak self] in self?.copyIt() }) }
        layoutFoot()
        steps()
    }
    private func layoutFoot() {
        foot.row(left, x: 14, gap: 4, high: Desk.foot)
        let wide = right.reduce(CGFloat(-8)) { $0 + $1.frame.width + 8 }
        let x = foot.bounds.width - 16 - wide
        foot.row(right, x: x, gap: 8, high: Desk.foot)
        if said.superview !== foot { foot.addSubview(said) }
        let from = (left.last?.frame.maxX ?? 0) + 14
        said.frame = NSRect(x: from, y: (Desk.foot - 16) / 2, width: max(0, x - 14 - from), height: 16)
    }
    private func steps() {
        undo?.isEnabled = paper.canUndo
        redo?.isEnabled = paper.canRedo
    }

    /// What the button calls the app that gets it. nil: nothing can be pasted there.
    private var targetName: String? {
        guard let target, !target.isTerminated, studio.canPaste, target.bundleIdentifier != "com.apple.finder", let name = target.localizedName, !name.isEmpty else { return nil }
        return name.count > 18 ? String(name.prefix(17)) + "…" : name
    }
    /// It was asked for again. From another app, it goes there; from the same one, it still goes where it was to go.
    func meant(for app: NSRunningApplication?, _ way: Way? = nil) {
        if let way { self.way = way } else if app?.processIdentifier != target?.processIdentifier { self.way = .paste }
        if case .choose(let chooser) = self.way, chooser.frame == nil { self.way = .paste }              // (that window is closed)
        target = app
        if job == nil { makeFoot() }
    }

    func say(_ text: String, stays: Bool = false) {
        said.stringValue = text
        said.toolTip = text
        words += 1
        let now = words
        NSAccessibility.post(element: window, notification: .announcementRequested, userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
        if !stays { DispatchQueue.main.asyncAfter(deadline: .now() + 6) { [weak self] in MainActor.assumeIsolated { if self?.words == now { self?.said.stringValue = "" } } } }
    }

    private func changed() {
        board.refresh()
        steps()
        reel?.needsDisplay = true
        if board.tool == .pick, board.picked == nil { makeOptions() }
        if clip != nil { makeWhen() }
        window.isDocumentEdited = isLosing
        placeScreen()
    }

    // --- keys

    private func key(_ event: NSEvent) -> Bool {
        if job != nil {                                       // (the video is being made: only stop, or close)
            if event.keyCode == 53 { job?.stop() }
            return true
        }
        let held = event.modifierFlags.intersection([.command, .shift, .option, .control]), letter = event.charactersIgnoringModifiers?.lowercased() ?? ""
        if held.contains(.command) {
            switch (letter, held) {
            case ("z", .command): board.write(false); paper.undo()
            case ("z", [.command, .shift]): board.write(false); paper.redo()
            case ("c", .command): copyIt()
            case ("s", .command): save()
            case ("o", .command): studio.choose(target)
            case ("d", .command): board.twin()
            case ("v", .command): studio.openCopied(target: target)
            case ("=", _), ("+", _): board.closer(board.closeness * 1.4)
            case ("-", _): board.closer(board.closeness / 1.4)
            case ("0", .command): board.closer(1)
            case ("\r", .command): done()
            default: return false
            }
            return true
        }
        guard held.subtracting(.shift).isEmpty, !board.isTyping, !(window.firstResponder is NSText) else { return false }
        // (someone who goes through the buttons with the keyboard presses them with these)
        let onButton = window.firstResponder is NSControl
        if board.key(event) { return true }
        switch event.keyCode {
        case 36, 76:
            if onButton { return false }
            board.tool == .crop ? take(.draw(.arrow)) : done()
            return true
        case 53:
            if board.tool == .crop { take(.draw(.arrow)) } else if isPlaying { stop() } else if board.picked != nil { board.pick(nil) } else { window.performClose(nil) }
            return true
        case 49 where clip != nil: if onButton { return false }; isPlaying ? stop() : start(); return true
        case 123 where clip != nil: step(-1, held.contains(.shift)); return true
        case 124 where clip != nil: step(1, held.contains(.shift)); return true
        default: break
        }
        guard held.isEmpty else { return false }
        if let tool = Tool.all.first(where: { $0.about.key.lowercased() == letter }) { take(tool); return true }
        if let n = Int(letter), (1...Tint.all.count).contains(n), kind != nil { color(Tint.all[n - 1].tint); return true }
        return false
    }
    private func done() { targetName == nil ? copyIt() : paste() }

    // --- what comes out

    /// The picture or the video as it is now. A video takes a while, so it comes later.
    private func finish(_ then: @escaping @MainActor (Result<(image: CGImage?, file: URL?), Error>) -> Void) {
        guard !looks else { return say("One moment, it is still looking", stays: true) }
        board.write(false)
        stop()
        let sheet = paper.sheet
        switch thing {
        case .picture(let picture):
            guard let image = Painter.finish(picture.image, sheet) else { return then(.failure(Clip.Wrong(words: "The picture couldn't be made"))) }
            making = sheet
            then(.success((image, nil)))
        case .video(let clip, _):
            guard job == nil else { return }
            if let made, made.sheet == sheet, FileManager.default.fileExists(atPath: made.file.path) { making = sheet; return then(.success((nil, made.file))) }
            let job = Clip.Job(), file = Out.free(studio.out, Out.name(found.name), "mp4")
            self.job = job
            making = sheet
            makeFoot()
            lock(true)
            Task { @MainActor in
                var wrong: Error?
                do { try await clip.make(sheet, to: file, job: job) { self.bar?.part = $0 } } catch { wrong = error }
                self.job = nil
                self.lock(false)
                self.makeFoot()
                if let wrong {
                    try? FileManager.default.removeItem(at: file)
                    then(.failure(wrong))
                } else {
                    self.made = (sheet, file)
                    then(.success((nil, file)))
                }
                if self.closes {                              // (as if it was asked for now: what isn't saved is asked about)
                    self.closes = false
                    if !self.isOver, self.windowShouldClose(self.window) { self.window.close() }
                }
            }
        }
    }
    /// While a video is made, nothing may change: what is seen here is what comes out.
    private func lock(_ on: Bool) {
        board.isLocked = on
        for part in [head, row, reelRow] { part?.isOff = on }
        reel?.isLocked = on
        if !on { makeOptions(); makeWhen() }
    }
    private func sorry(_ error: Error) {
        if error is CancellationError { return say("Stopped. Nothing was made") }
        say((error as? Clip.Wrong)?.words ?? error.localizedDescription)
    }

    private func toClipboard(_ then: @escaping @MainActor () -> Void) {
        finish { result in
            switch result {
            case .failure(let error): self.sorry(error)
            case .success(let made):
                var good = false
                if let image = made.image, case .picture(let picture) = self.thing { good = Out.copy(image, dots: picture.dots) }
                if let file = made.file { good = Out.copy(file) }
                guard good else { return self.say("It couldn't be copied") }
                self.paper.kept = self.making
                self.studio.ours()
                self.changed()
                then()
            }
        }
    }
    func copyIt() {
        toClipboard {
            guard self.studio.wishes.closes else { return self.say("Copied") }
            let screen = self.window.screen, back = self.target
            self.window.close()
            self.studio.say("Copied. Press ⌘V where you want it", on: screen)
            self.studio.back(to: back)
        }
    }
    func paste() {
        guard let target, targetName != nil else { return copyIt() }
        if case .choose(let chooser) = way {
            return save(besideIt: true) { file in
                let screen = self.window.screen
                self.window.close()
                self.studio.pick(file, in: chooser, of: target, on: screen)
            }
        }
        toClipboard {
            let screen = self.window.screen
            self.window.close()
            if case .swap(let spot) = self.way { self.studio.paste(in: target, on: screen, for: spot) } else { self.studio.paste(in: target, on: screen) }
        }
    }

    /// `besideIt`: whatever the user's option says, since that folder is the one that is open where the file is needed.
    func save(besideIt: Bool = false, _ then: (@MainActor (URL) -> Void)? = nil) {
        finish { result in
            switch result {
            case .failure(let error): self.sorry(error)
            case .success(let made):
                do {
                    let folder = self.studio.place(for: self.found, besideIt: besideIt), name = Out.name(self.found.name), file: URL
                    if let image = made.image, case .picture(let picture) = self.thing {
                        var kind = UTType.png, ending = "png"
                        if case .file(let old) = self.found.what, ["jpg", "jpeg"].contains(old.pathExtension.lowercased()) { (kind, ending) = (.jpeg, "jpg") }
                        guard let data = Picture.data(image, dots: picture.dots, as: kind) else { throw Clip.Wrong(words: "The picture couldn't be made") }
                        file = try Out.save(data, folder, name, ending)
                    } else if let video = made.file {
                        file = try Out.save(video, folder, name)
                    } else { return }
                    self.paper.kept = self.making
                    self.changed()
                    if let then { return then(file) }
                    self.say("Saved in \(folder.lastPathComponent) as “\(file.lastPathComponent)”")
                    if self.studio.wishes.shows { NSWorkspace.shared.activateFileViewerSelecting([file]) }
                } catch { self.sorry(error) }
            }
        }
    }

    /// The checks have one of their own.
    static var clipboard = NSPasteboard.general
    func copyWords() {
        guard case .picture(let picture) = thing else { return }
        guard !looks else { return say("One moment, it is still looking", stays: true) }
        board.write(false)
        say("Reading the picture…", stays: true)
        // (what was hidden is not read)
        let sheet = Sheet(marks: paper.sheet.marks.filter { $0.kind == .hide }, crop: paper.sheet.crop)
        DispatchQueue.global(qos: .userInitiated).async {
            let words = Painter.finish(picture.image, sheet).flatMap { try? Private.words($0) } ?? ""
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard !words.isEmpty else { return self.say("No words found") }
                    Desk.clipboard.clearContents()
                    Desk.clipboard.setString(words, forType: .string)
                    self.say("Its words are copied")
                }
            }
        }
    }

    // --- dragged to where it should go

    private func dragOut(_ event: NSEvent, _ view: NSView) {
        guard case .picture(let picture) = thing else { return }
        guard !looks else { return say("One moment, it is still looking", stays: true) }
        board.write(false)
        guard let image = Painter.finish(picture.image, paper.sheet), let data = Picture.data(image, dots: picture.dots),
              let file = try? Out.save(data, studio.out, Out.name(found.name), "png") else { return say("The picture couldn't be made") }
        let item = NSDraggingItem(pasteboardWriter: file as NSURL), part = min(1, 180 / CGFloat(max(image.width, image.height)))
        let big = NSSize(width: CGFloat(image.width) * part, height: CGFloat(image.height) * part), at = view.convert(event.locationInWindow, from: nil)
        item.setDraggingFrame(NSRect(x: at.x - big.width / 2, y: at.y - big.height / 2, width: big.width, height: big.height), contents: NSImage(cgImage: image, size: big))
        view.beginDraggingSession(with: [item], event: event, source: self)
    }
    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation { context == .outsideApplication ? .copy : [] }
    func draggingSession(_ session: NSDraggingSession, endedAt point: NSPoint, operation: NSDragOperation) {
        guard !operation.isEmpty else { return }
        paper.kept = paper.sheet
        changed()
        say("It's there")
    }

    // --- the end

    /// A video is being made of it.
    var isBusy: Bool { job != nil }
    /// Something would be lost if it closed now.
    var isLosing: Bool { paper.isNew && paper.sheet != Sheet() }
    private(set) var isOver = false

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        board.write(false)
        if let job {                                         // (first it stops, then it closes)
            closes = true
            job.stop()
            return false
        }
        guard isLosing else { return true }
        guard !Studio.unseen else { return false }
        let ask = NSAlert()
        ask.messageText = "Throw away this sketch?"
        ask.informativeText = "It isn't copied or saved yet."
        ask.addButton(withTitle: "Keep it")
        ask.addButton(withTitle: "Throw away").hasDestructiveAction = true
        ask.beginSheetModal(for: window) { [weak self] answer in MainActor.assumeIsolated { if answer == .alertSecondButtonReturn { self?.window.close() } } }
        return false
    }
    func windowWillClose(_ notification: Notification) {
        isOver = true
        stop()
        showing?.cancel()
        strip?.cancel()
        starting?.cancel()
        studio.closed(self)
    }

    // --- a video

    var isPlaying: Bool { player != nil || starting != nil }

    private func makeReel(_ clip: Clip) {
        let reel = Reel(paper, seconds: clip.seconds, last: clip.last), line = Flat()
        (self.reel, reelRow) = (reel, line)
        reel.onSeek = { [weak self] in self?.stop(); self?.go($0, exact: $1) }
        reel.onPick = { [weak self] id in
            guard let self else { return }
            self.stop()
            self.board.pick(id)
            if let mark = self.paper.mark(id), !self.isSeen(mark) { self.go(mark.from, exact: true) }
        }
        root.addSubview(reel)
        root.addSubview(line)
        board.isSeen = { [weak self] in self?.isSeen($0) ?? true }
        board.onDown = { [weak self] in self?.stop() }
        board.when = { [weak self] kind in
            guard let self else { return (0, 0, false) }
            if kind == .hide { return (0, clip.seconds, false) }              // (what is hidden should not show later on)
            let now = self.reel?.now ?? 0
            if self.holds { return (now, now + (self.stays > 0 ? self.stays : 4), true) }
            let end = self.stays > 0 ? min(clip.seconds, now + self.stays) : clip.seconds
            return (end - now < 0.5 ? max(0, end - 0.5) : now, end, false)
        }
        makeWhen()
        strip = Task { @MainActor [weak self] in
            let pictures = await clip.strip(14, high: 90)
            if !Task.isCancelled { self?.reel?.pictures = pictures }
        }
    }

    private func isSeen(_ mark: Mark) -> Bool {
        guard let clip, let now = reel?.now else { return true }
        if mark.holds { return abs(mark.from - now) < max(Times.near, clip.frame / 2) }
        return now >= mark.from - 0.001 && (now < mark.to || mark.to >= clip.seconds - clip.frame)
    }

    /// Play, the time, and how long the mark shows.
    private func makeWhen() {
        guard let clip, let line = reelRow else { return }
        line.subviews.forEach { $0.removeFromSuperview() }
        let play = Key.make(symbol: isPlaying ? "pause.fill" : "play.fill", .tool, hint: isPlaying ? "Stop (Space)" : "Play it with your marks (Space)") { [weak self] in
            guard let self else { return }
            self.isPlaying ? self.stop() : self.start()
        }
        let clock = label("", size: 12, color: Look.soft)
        clock.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        (self.play, self.clock) = (play, clock)
        clock.stringValue = "\(Times.words(reel?.now ?? 0)) / \(Times.words(clip.seconds))"
        clock.sizeToFit()
        clock.setFrameSize(NSSize(width: clock.frame.width + 14, height: clock.frame.height))
        let mark = paper.mark(board.picked), long = mark.map { $0.to >= clip.seconds - 0.01 && !$0.holds ? 0 : $0.length } ?? stays, still = mark?.holds ?? holds
        // What is hidden stays so to the end, unless its bar is pulled: a button for a few seconds would show it again.
        if let mark, mark.kind == .hide {
            let whole = mark.from <= 0.01 && mark.to >= clip.seconds - 0.01
            line.row([play, clock, gap(14), hint(whole ? "Hidden from beginning to end" : "Hidden only while its bar is there")], x: 16, gap: 6, high: 38)
            return
        }
        var views: [NSView] = [play, clock, gap(14), hint(mark == nil ? "What you draw shows for" : "Shows for")]
        for (seconds, name) in [(2.0, "2 s"), (4, "4 s"), (8, "8 s"), (0, "To the end")] where !(still && seconds == 0) {
            let chip = Key.make(name, .chip) { [weak self] in self?.lasts(seconds) }
            chip.on = abs(seconds - long) < 0.05
            views.append(chip)
        }
        let hold = Key.make("Stop the video meanwhile", symbol: "pause.rectangle", .chip, hint: "The video stands still while it shows, and then goes on") { [weak self] in self?.hold(!still) }
        hold.on = still
        views += [gap(8), hold]
        line.row(views, x: 16, gap: 6, high: 38)
    }
    private func lasts(_ seconds: Double) {
        guard let clip else { return }
        stays = seconds
        if let id = board.picked {
            paper.change(id) { mark in
                if mark.holds { mark.to = mark.from + max(1, seconds) } else { mark.to = seconds > 0 ? min(clip.seconds, mark.from + seconds) : clip.seconds }
            }
        }
        makeWhen()
    }
    private func hold(_ on: Bool) {
        guard let clip else { return }
        holds = on
        if on, stays == 0 { stays = 4 }
        if let id = board.picked, let now = reel?.now {
            paper.change(id) { mark in
                let long = min(mark.length, 30)
                if on { (mark.from, mark.to, mark.holds) = (min(now, clip.last), min(now, clip.last) + (mark.to >= clip.seconds - 0.01 ? 4 : max(1, long)), true) }
                else { (mark.to, mark.holds) = (min(clip.seconds, mark.from + long), false) }
            }
        }
        makeWhen()
    }

    /// The picture at a time. While the hand moves, the newest one that was asked for.
    func go(_ time: Double, exact: Bool) {
        guard let clip, let reel else { return }
        let time = min(max(time, 0), clip.last)
        reel.now = time
        clock?.stringValue = "\(Times.words(time)) / \(Times.words(clip.seconds))"
        if let picked = paper.mark(board.picked), !isSeen(picked), !exact { board.pick(nil) }
        wanted = (time, exact)
        board.needsDisplay = true
        guard showing == nil else { return }
        showing = Task { @MainActor [weak self] in
            while let self, let next = self.wanted, !Task.isCancelled {
                self.wanted = nil
                let image = await clip.still(next.time, quickly: !next.exact)
                if Task.isCancelled { return }
                if let image { self.board.show(image) }
                self.old?.removeFromSuperlayer()
            }
            self?.showing = nil
        }
    }
    private func step(_ way: Double, _ far: Bool) {
        guard let clip, let reel else { return }
        stop()
        go(reel.now + way * (far ? 1 : clip.frame), exact: true)
    }

    func start() {
        guard let clip, let reel, !isPlaying, job == nil else { return }
        board.write(false)
        board.pick(nil)
        let sheet = paper.sheet, times = Times(sheet.marks, cut: sheet.trim ?? 0...clip.seconds)
        let from = reel.now >= times.to - 0.1 || reel.now < times.from ? 0 : times.made(reel.now)
        starting = Task { @MainActor [weak self] in
            do {
                let cut = try clip.cut(times), film = clip.film(cut, times, Sheet(marks: sheet.marks), moves: !Look.calm)
                guard let self, !Task.isCancelled else { return }
                let item = AVPlayerItem(asset: cut)
                item.videoComposition = film
                let player = AVPlayer(playerItem: item), layer = AVPlayerLayer(player: player)
                player.volume = Desk.silent ? 0 : 1
                layer.videoGravity = .resize
                (self.player, self.screen, self.playTimes, self.starting) = (player, layer, times, nil)
                self.root.layer?.addSublayer(layer)
                self.placeScreen()
                await player.seek(to: Clip.time(from), toleranceBefore: .zero, toleranceAfter: .zero)
                guard self.player === player else { return }
                let whole = Times(sheet.marks, cut: 0...clip.seconds)
                self.watch = player.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 30), queue: .main) { [weak self] time in
                    MainActor.assumeIsolated {
                        guard let self, self.player === player else { return }
                        let here = times.video(time.seconds)
                        self.reel?.now = min(here.time, clip.last)
                        let before = times.made(here.time)
                        self.reel?.playing = whole.made(here.time) + (here.still ? time.seconds - before : 0)
                        self.clock?.stringValue = "\(Times.words(here.time)) / \(Times.words(clip.seconds))"
                    }
                }
                self.ends = NotificationCenter.default.addObserver(forName: AVPlayerItem.didPlayToEndTimeNotification, object: item, queue: .main) { [weak self] _ in
                    MainActor.assumeIsolated { self?.stop(at: times.from) }
                }
                self.makeWhen()
                player.play()
            } catch {
                self?.starting = nil
                self?.makeWhen()
                self?.sorry(error)
            }
        }
        makeWhen()
    }
    /// For the checks: a video that plays is not heard.
    static var silent = false

    func stop(at time: Double? = nil) {
        guard isPlaying else { return }
        starting?.cancel()
        starting = nil
        player?.pause()
        if let watch { player?.removeTimeObserver(watch) }
        if let ends { NotificationCenter.default.removeObserver(ends) }
        old?.removeFromSuperlayer()
        old = screen                                         // (it goes when the picture under it is the right one)
        (player, watch, ends, screen, playTimes) = (nil, nil, nil, nil, nil)
        reel?.playing = nil
        go(time ?? reel?.now ?? 0, exact: true)
        makeWhen()
    }

    /// The playing video lies exactly over the picture; what is cropped off is cut from it.
    private func placeScreen() {
        guard let screen else { return }
        let whole = board.convert(board.onView(CGRect(origin: .zero, size: board.size)), to: root), part = board.convert(board.place, to: root)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        screen.frame = whole
        let mask = CALayer()
        mask.backgroundColor = .black
        mask.frame = CGRect(x: part.minX - whole.minX, y: part.minY - whole.minY, width: part.width, height: part.height)
        screen.mask = mask
        CATransaction.commit()
    }
}

extension Out {
    /// A copy of a made video, never over another file.
    static func save(_ video: URL, _ folder: URL, _ name: String) throws -> URL {
        for _ in 0..<50 {
            let url = free(folder, name, "mp4")
            do { try FileManager.default.copyItem(at: video, to: url) } catch CocoaError.fileWriteFileExists { continue }
            return url
        }
        throw CocoaError(.fileWriteUnknown)
    }
}

/// Drag the finished picture from here to anywhere.
@MainActor
final class Handle: NSView {
    private var job: ((NSEvent, NSView) -> Void)?, down = false
    static func make(_ job: @escaping (NSEvent, NSView) -> Void) -> Handle {
        let words = label("Drag", size: 13, weight: .medium, color: Look.ink.withAlphaComponent(0.72))
        words.sizeToFit()
        words.setFrameOrigin(NSPoint(x: 32, y: ((32 - words.frame.height) / 2).rounded()))
        let handle = Handle(frame: NSRect(x: 0, y: 0, width: words.frame.maxX + 10, height: 32)), icon = NSImageView(frame: NSRect(x: 4, y: 0, width: 28, height: 32))
        handle.addSubview(words)
        handle.job = job
        icon.image = NSImage(systemSymbolName: "hand.draw", accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 15, weight: .medium))
        icon.contentTintColor = Look.ink.withAlphaComponent(0.72)
        icon.unregisterDraggedTypes()
        handle.addSubview(icon)
        handle.toolTip = "Drag it from here into a chat, a mail or a folder"
        handle.setAccessibilityElement(false)                 // (with VoiceOver, Copy does the same)
        return handle
    }
    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { down = true }
    override func mouseDragged(with event: NSEvent) { if down { down = false; job?(event, self) } }
    override func resetCursorRects() { addCursorRect(bounds, cursor: .openHand) }
}
