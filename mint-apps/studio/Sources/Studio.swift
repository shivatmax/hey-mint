// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The studio's own program: one window, that shows all projects or one of them, and the booth that records.

import AppKit
import SwiftUI

@MainActor
final class Studio: NSObject, ObservableObject, NSWindowDelegate, NSApplicationDelegate {
    @Published private(set) var editor: Editor?
    @Published private(set) var entries: [Works.Entry] = []
    /// What went wrong. Said in the editor when it is open, else at the bottom of the first page.
    @Published var trouble: String? { didSet { if let editor, let trouble { editor.say(trouble, bad: true); self.trouble = nil } } }
    @Published var saving = false { didSet { editor?.takesFiles = !saving } }
    @Published private(set) var opening = false
    /// Files that were let go on the notch while others were still being opened: they come after those.
    private var next: [[URL]] = [], missed: [String] = []
    let save = Save()
    /// The last thing that is still being written after a project was closed.
    static var last: Task<Void, Never>?

    private(set) var window: NSWindow?
    private var stage: Stage?, line: Timeline?, keys: Any?, covers: [String: (Date, NSImage)] = [:], leaving = false
    var options: [String: Any] = [:]
    private var data: URL?
    private lazy var booth = Booth(self)

    nonisolated static func run() -> Never {
        MainActor.assumeIsolated {
            let application = NSApplication.shared, studio = Studio()
            application.setActivationPolicy(.accessory)
            application.delegate = studio
            studio.menus()
            Line.listen({ studio.heard($0) }, gone: { studio.leave() })
            application.run()
        }
        exit(0)
    }

    private func heard(_ said: [String: Any]) {
        if let new = said["options"] as? [String: Any] { options = new }
        if let folder = said["folder"] as? String, !folder.isEmpty { data = URL(fileURLWithPath: folder, isDirectory: true) }
        if leaving { if said["do"] != nil { Line.say(["late": said]) }; return }              // (the next one does it)
        switch said["do"] as? String {
        case "window": show()
        case "record": record()
        case "picture": picture()
        case "stop": booth.stop()
        case "pause": booth.pause()
        case "open":
            let files = (said["files"] as? [String] ?? []).map { URL(fileURLWithPath: $0) }
            show()
            if said["refused"] as? Bool == true { trouble = "Mint may not ask Finder what you picked: System Settings ▸ Privacy & Security ▸ Automation. Dropping works without it." }
            else if !files.isEmpty { take(files) }
        default: break
        }
    }

    /// Mint ends, or a new version comes: what is recorded or saved is finished first.
    func leave() {
        guard !leaving else { return }
        leaving = true
        Line.say(["leaving": true])
        Task {
            await booth.finishNow()
            editor?.save()
            while save.works { try? await Task.sleep(nanoseconds: 300_000_000) }
            closeEditor()
            await Self.last?.value
            exit(0)
        }
    }

    /// Nothing open, nothing going on: nothing in memory.
    func rest() {
        guard window == nil, !booth.isOpen, !leaving else { return }
        leave()
    }

    // --- the window

    func show() {
        make()
        guard !Booth.isPlain else { return }
        NSApp.setActivationPolicy(.regular)
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }

    /// (apart, so that the checks can look at it without showing it)
    func make() {
        guard window == nil else { return }
        let made = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1240, height: 800), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: true)
        made.title = "Mint Studio"
        made.titleVisibility = .hidden
        made.titlebarAppearsTransparent = true
        made.toolbar = NSToolbar()                              // (empty: it puts the three buttons in the middle of the bar)
        made.toolbarStyle = .unified
        made.titlebarSeparatorStyle = .none
        made.appearance = NSAppearance(named: .darkAqua)
        made.backgroundColor = NSColor(srgbRed: 0.072, green: 0.086, blue: 0.086, alpha: 1)
        made.isReleasedWhenClosed = false
        made.minSize = NSSize(width: 980, height: 640)
        made.delegate = self
        made.collectionBehavior = .fullScreenPrimary
        window = made
        NSApp.applicationIconImage = Self.icon
        Task { await Works.recover(); if editor == nil { entries = Works.all() } }
        entries = Works.all()
        fill()
        if let screen = NSScreen.main?.visibleFrame, screen.width < 1240 || screen.height < 800 { made.setContentSize(NSSize(width: min(1240, screen.width), height: min(770, screen.height - 30))) }
        made.center()
        listen()
    }

    private func fill() {
        guard let window else { return }
        if let editor {
            let stage = stage ?? Stage(editor), line = line ?? Timeline(editor)
            (self.stage, self.line) = (stage, line)
            window.contentView = Self.host(EditorView(editor: editor, studio: self, stage: stage, line: line))
        } else { window.contentView = Self.host(HomeView(studio: self)) }
    }

    private static func host<V: View>(_ view: V) -> NSView {
        let made = NSHostingView(rootView: view.environment(\.colorScheme, .dark))
        made.safeAreaRegions = []                           // (the bar at the top is part of the view)
        made.sizingOptions = []
        return made
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        guard save.works else { return true }
        let ask = NSAlert()
        ask.messageText = "It is still saving"
        ask.informativeText = "If you close the window now, the file isn't made. The project itself is kept."
        ask.addButton(withTitle: "Go on saving")
        ask.addButton(withTitle: "Close")
        ask.beginSheetModal(for: sender) { [weak self] answer in if answer == .alertSecondButtonReturn { self?.save.stop(); sender.close() } }
        return false
    }

    func windowWillClose(_ notification: Notification) {
        closeEditor()
        if let keys { NSEvent.removeMonitor(keys) }
        keys = nil
        window?.contentView = nil
        window = nil
        saving = false
        NSApp.setActivationPolicy(.accessory)
        rest()
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply { leave(); return .terminateLater }        // (it ends itself when all is put away; "cancel" would stop the Mac from shutting down)
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool { show(); return true }

    private func closeEditor() {
        editor?.close()
        (editor, stage, line) = (nil, nil, nil)
    }

    func home() {
        guard !save.works else { return }
        closeEditor()
        saving = false
        entries = Works.all()
        fill()
        // (its small picture is made after it was closed)
        Task { await Self.last?.value; entries = Works.all() }
    }

    static let icon: NSImage = {
        let size = NSSize(width: 512, height: 512)
        guard let made = Paint.draw(512, 512, { context in
            let box = CGRect(x: 50, y: 50, width: 412, height: 412)
            context.addPath(CGPath(roundedRect: box, cornerWidth: 94, cornerHeight: 94, transform: nil))
            context.clip()
            if let wash = Paint.wash("mint", 512, 512) { context.draw(wash, in: box) }
            context.setFillColor(NSColor.white.withAlphaComponent(0.22).cgColor)
            context.fillEllipse(in: CGRect(x: 146, y: 146, width: 220, height: 220))
            context.setFillColor(.white)
            context.fillEllipse(in: CGRect(x: 194, y: 194, width: 124, height: 124))
        }) else { return NSImage(size: size) }
        return NSImage(cgImage: made, size: size)
    }()

    func cover(_ entry: Works.Entry) -> NSImage? {
        // (it is made a moment after the project was closed)
        guard let made = (try? FileManager.default.attributesOfItem(atPath: entry.picture.path))?[.modificationDate] as? Date else { return nil }
        if let known = covers[entry.id], known.0 == made { return known.1 }
        guard let image = NSImage(contentsOf: entry.picture) else { return nil }
        covers[entry.id] = (made, image)
        return image
    }

    // --- projects

    func open(project folder: URL) {
        do { begin(try Works.open(folder), folder) } catch { trouble = error.localizedDescription }
    }

    func begin(_ project: Project, _ folder: URL) {
        closeEditor()
        let made = Editor(project, folder: folder)
        made.remembers = { [weak self] in self?.remember($0) }
        editor = made
        saving = false
        fill()
        window?.makeFirstResponder(nil)
    }

    func trash(_ entry: Works.Entry) {
        do { try Works.trash(entry.folder); entries.removeAll { $0.id == entry.id } } catch { trouble = error.localizedDescription }
    }

    /// Files from the notch or Finder.
    func take(_ files: [URL]) { if opening { next.append(files) } else { open(files) } }

    /// Files become a project of their own; `quick`: the job they are for. (To add them to the open one: Add, or drop them on it.)
    func open(_ urls: [URL], for quick: String? = nil) {
        guard !opening else { return }
        guard !save.works else { missed.append("It is still saving. Open this when it is done."); next = []; return tell() }
        (opening, trouble) = (true, nil)
        Task {
            defer {
                opening = false
                if next.isEmpty { tell() } else { open(next.removeFirst()) }
            }
            var found: [Source] = [], wrong: String?
            for url in urls { do { found.append(try await Works.take(url)) } catch { wrong = error.localizedDescription } }
            if let job = Quick.all.first(where: { $0.id == quick }) {
                if let no = found.compactMap({ job.refuses($0) }).first { wrong = no }
                found.removeAll { job.refuses($0) != nil }
            }
            guard let first = found.first else { missed.append(wrong ?? "There is nothing in it that can be opened."); return }
            // (pictures and videos together: one after the other. Each on its own only when it is one)
            if quick != "join", quick != nil { found = [first] }
            do {
                let project = Self.project(found, quick), folder = try Works.folder(project.name)
                try Works.save(project, in: folder)
                begin(project, folder)
                if let quick { start(quick) }
                if let wrong { missed.append(wrong) }
            } catch { missed.append(error.localizedDescription) }
        }
    }

    /// What couldn't be opened, of everything that came one after the other.
    private func tell() {
        var said: [String] = []
        for words in missed where !said.contains(words) { said.append(words) }
        missed = []
        if !said.isEmpty { trouble = said.joined(separator: "\n") }
    }

    nonisolated static func project(_ sources: [Source], _ quick: String?) -> Project {
        var out = Project(name: sources[0].name, made: Date(), sources: sources, clips: sources.map(Works.clip))
        if sources.allSatisfy({ !$0.seen }) { (out.frame.back, out.frame.shape) = ("wash:mint", "16:9") }
        switch quick {
        case "frame": (out.frame.back, out.frame.space, out.frame.corner, out.frame.shadow) = ("wash:dawn", 0.09, 0.3, 0.6)
        case "tall": (out.frame.shape, out.frame.fill) = ("9:16", true)
        case "cutout": (out.cutout.what, out.frame.back) = (sources[0].isPicture ? "thing" : "person", "clear")
        default: break
        }
        return out
    }

    private func start(_ quick: String) {
        guard let editor else { return }
        switch quick {
        case "cutout": editor.tab = .cutout
        case "captions": editor.tab = .words; editor.hear(nil)
        case "clean": editor.tab = .sound; editor.voice(clean: true, even: true) { editor.say("The sound is clean. Press Space to hear it") }
        case "pauses": editor.tab = .cut; editor.whenHeard { editor.cutPauses() }
        case "crop": editor.crop(true)
        case "tall": editor.tab = .look; if !editor.project.isPicture { editor.followFaces() }
        case "gif": openSave(as: "gif")
        case "hide": editor.addMark("hide")
        case "sound": openSave(as: "sound")
        case "speed": editor.tab = .cut; editor.pick = editor.project.clips.first.map { .clip($0.id) } ?? .none
        default: break
        }
    }

    /// `kind`: what a quick job makes of it.
    func openSave(as kind: String = "") {
        guard let editor, !editor.project.clips.isEmpty else { return }
        editor.pause()
        if save.works { saving = true; return }
        save.prepare(editor.project, as: kind)
        saving = true
    }

    func finished(_ url: URL) { if window?.isKeyWindow != true { NSApp.requestUserAttention(.informationalRequest) } }

    // --- recording

    func record() { booth.open(video: true) }
    func picture() { booth.open(video: false) }
    func settings() { Line.say(["settings": true]) }

    /// How new recordings look: as the user chose, or well enough.
    var usual: Project {
        if let data, let kept = try? Data(contentsOf: data.appendingPathComponent("look.json")), let project = try? Paper.read(kept) { return project }
        var out = Project()
        (out.frame.back, out.frame.space, out.frame.corner) = ("wash:mint", 0.07, 0.35)
        return out
    }
    /// What was chosen for the last recording.
    var kept: [String: Any]? {
        get { data.flatMap { try? Data(contentsOf: $0.appendingPathComponent("booth.json")) }.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] } }
        set { if let data, let newValue, let made = try? JSONSerialization.data(withJSONObject: newValue) { try? made.write(to: data.appendingPathComponent("booth.json"), options: .atomic) } }
    }
    private func remember(_ project: Project) {
        var out = Project()
        (out.frame, out.hand, out.bubble, out.lines, out.pace) = (project.frame, project.hand, project.bubble, project.lines, project.pace)
        if !out.frame.back.hasPrefix("wash:"), !out.frame.back.hasPrefix("color:"), !out.frame.back.hasPrefix("file:/"), out.frame.back != "blur" { out.frame.back = "none" }
        if let data { try? Paper.write(out).write(to: data.appendingPathComponent("look.json"), options: .atomic) }
    }

    /// A recording is there: it opens, with its zooms already made.
    func recorded(_ source: Source, _ folder: URL, box: [Double]? = nil) {
        var project = usual
        let when = DateFormatter()
        (when.dateStyle, when.timeStyle) = (.medium, .short)
        (project.name, project.made) = ("\(source.kind == "image" ? "Picture" : "Recording"), \(when.string(from: Date()))", Date())
        (project.sources, project.clips) = ([source], [Works.clip(source)])
        if let box { (project.bubble.x, project.bubble.y) = (box[0], box[1]) }
        project.lines.show = false
        if source.kind == "screen", options["zoom"] as? Bool ?? true, let pointer = Stuff(folder).pointer(source) { project.zooms = AutoZoom.zooms(pointer, source: source.id, length: source.length) }
        // (until it is saved, what is needed to find it again stays there)
        do { try Works.save(project, in: folder); try? FileManager.default.removeItem(at: folder.appendingPathComponent("take.json")) } catch { trouble = error.localizedDescription }
        guard !leaving else { return }                          // (it is there the next time)
        make()
        begin(project, folder)
        show()
        if options["clean"] as? Bool ?? false, source.mic != nil { editor?.voice(clean: true, even: true) }
    }

    // --- keys and menus

    private func listen() {
        keys = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self, event.window === self.window, let editor = self.editor, !self.saving, editor.cropping == nil || [36, 53, 76].contains(event.keyCode) else { return event }
            let held = event.modifierFlags.intersection([.command, .option, .control, .shift]), typing = self.window?.firstResponder is NSText
            if editor.cropping != nil { if event.keyCode == 53 { editor.crop(false) } else { self.stage?.applyCrop() }; return nil }
            if typing { if event.keyCode == 53 || event.keyCode == 36 && held.isEmpty { self.window?.makeFirstResponder(nil); return nil }; return event }
            guard held.isEmpty || held == .shift else { return event }
            let step = held == .shift ? 1.0 : 1.0 / 30
            switch event.keyCode {
            case 49: editor.toggle()
            case 51, 117: editor.delete()
            case 53: editor.pick = .none
            case 123: editor.pause(); editor.go(editor.head.time - step)
            case 124: editor.pause(); editor.go(editor.head.time + step)
            case 115: editor.go(0)
            case 119: editor.go(editor.project.long)
            default:
                switch event.charactersIgnoringModifiers?.lowercased() {
                case "s": editor.split()
                case "z": editor.addZoom()
                case "t": editor.addMark("text")
                default: return event
                }
            }
            return nil
        }
    }

    private func menus() {
        let bar = NSMenu()
        func menu(_ title: String, _ items: [(String, Selector?, String, NSEvent.ModifierFlags)]) {
            let item = NSMenuItem(), menu = NSMenu(title: title)
            for (words, act, key, held) in items {
                if words.isEmpty { menu.addItem(.separator()); continue }
                let one = NSMenuItem(title: words, action: act, keyEquivalent: key)
                one.keyEquivalentModifierMask = held
                if act.map({ responds(to: $0) }) == true { one.target = self }
                menu.addItem(one)
            }
            item.submenu = menu
            bar.addItem(item)
        }
        menu("Mint Studio", [("Hide Mint Studio", #selector(NSApplication.hide(_:)), "h", .command), ("", nil, "", []), ("Quit Mint Studio", #selector(NSApplication.terminate(_:)), "q", .command)])
        menu("File", [("Record the Screen", #selector(menuRecord), "n", .command), ("Open", #selector(menuOpen), "o", .command), ("", nil, "", []), ("Save the Finished File", #selector(menuSave), "e", .command), ("All Projects", #selector(menuHome), "0", .command), ("", nil, "", []), ("Close", #selector(NSWindow.performClose(_:)), "w", .command)])
        menu("Edit", [("Undo", #selector(menuUndo), "z", .command), ("Redo", #selector(menuRedo), "z", [.command, .shift]), ("", nil, "", []), ("Cut", #selector(NSText.cut(_:)), "x", .command), ("Copy", #selector(NSText.copy(_:)), "c", .command), ("Paste", #selector(NSText.paste(_:)), "v", .command), ("Select All", #selector(NSText.selectAll(_:)), "a", .command)])
        menu("Window", [("Minimize", #selector(NSWindow.performMiniaturize(_:)), "m", .command), ("Zoom", #selector(NSWindow.performZoom(_:)), "", [])])
        NSApp.mainMenu = bar
    }
    @objc private func menuRecord() { record() }
    @objc private func menuOpen() { Pickers.files("A video, a picture or a sound") { [weak self] in self?.open($0) } }
    @objc private func menuSave() { if editor?.cropping == nil { openSave() } }
    @objc private func menuHome() { home() }
    /// The text that is being typed: in the window, or in a small one above it.
    private var typed: NSText? { ((NSApp.keyWindow ?? window)?.firstResponder as? NSText).flatMap { $0.isEditable ? $0 : nil } }
    @objc private func menuUndo() { if let text = typed { if let undo = text.undoManager, undo.canUndo { undo.undo() } else if text.window === window { editor?.undo() } } else { editor?.undo() } }
    @objc private func menuRedo() { if let text = typed { if let undo = text.undoManager, undo.canRedo { undo.redo() } else if text.window === window { editor?.redo() } } else { editor?.redo() } }
}
