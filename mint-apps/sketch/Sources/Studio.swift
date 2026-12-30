// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The program with the windows: finds what is meant, opens it, and brings the result to the app the user came from.

import AppKit
import ApplicationServices
import Carbon.HIToolbox

/// The user's options, as the first program passes them on.
struct Wishes { var closes = true, shows = false, saves = "beside" }

@MainActor
final class Studio {
    private(set) var desks: [Desk] = []
    private(set) var wishes = Wishes()
    var data = FileManager.default.temporaryDirectory
    private(set) var start: Start?
    private var seen: Set<String> = [], note: Note?, offer: Offer?, busy = 0, alone = false
    var pens: Desk.Pens?
    var out: URL { Sketch.out(data) }
    var canPaste = AXIsProcessTrusted()
    /// For the checks: everything happens, but no window comes on the screen.
    nonisolated static let unseen = ProcessInfo.processInfo.environment["MINT_SKETCH_UNSEEN"] != nil

    /// The whole of this program. Never returns.
    nonisolated static func run() -> Never {
        MainActor.assumeIsolated {
            let studio = Studio(), application = NSApplication.shared
            application.setActivationPolicy(.accessory)
            signal(SIGPIPE, SIG_IGN)
            Thread.detachNewThread {
                while let line = readLine() {
                    guard let words = line.data(using: .utf8), let order = try? JSONSerialization.jsonObject(with: words) as? [String: Any] else { continue }
                    DispatchQueue.main.async { MainActor.assumeIsolated { studio.heard(order) } }
                }
                DispatchQueue.main.async { MainActor.assumeIsolated { studio.left() } }
            }
            application.run()
        }
        exit(0)
    }

    private func say(_ message: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(0x0A)
        line.withUnsafeBytes { _ = write(1, $0.baseAddress, $0.count) }
    }

    /// Mint ended, or the app was switched off. A sketch that isn't copied or saved yet may still be finished.
    private func left() {
        alone = true
        for desk in desks where !desk.isLosing && !desk.isBusy { desk.window.close() }
        start?.window.close()
        offer?.end()
        rest()
    }
    /// With nothing left to do, it ends.
    var ends: () -> Void = { exit(0) }
    private func rest() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { MainActor.assumeIsolated { if self.desks.isEmpty, self.start == nil, self.note == nil, self.offer == nil, self.busy == 0 { Offer.finish(); self.ends() } } }
    }

    private func heard(_ order: [String: Any]) {
        if let now = order["settings"] as? [String: Any] {
            wishes = Wishes(closes: now["close"] as? Bool ?? true, shows: now["show"] as? Bool ?? false, saves: now["save"] as? String ?? "")
        }
        if let path = order["data"] as? String, data.path != path {
            data = URL(fileURLWithPath: path, isDirectory: true)
            pens = Studio.pens(data)
            Out.tidy(out)
        }
        seen.formUnion(order["seen"] as? [String] ?? [])
        canPaste = AXIsProcessTrusted()
        let front = (order["front"] as? Int).flatMap { $0 > 0 ? NSRunningApplication(processIdentifier: pid_t($0)) : nil }
        switch order["do"] as? String {
        case "go": go(front)
        case "window": choose(front)
        case "files": open(files: order["files"] as? [String] ?? [], front)
        case "offer":
            let file = (order["file"] as? String).flatMap { Found(URL(fileURLWithPath: $0)) }, at = order["at"] as? [Double] ?? []
            offer(file ?? Found.copied(), front, at.count == 2 ? .drop(CGPoint(x: at[0], y: at[1])) : .paste)
        case "chooser": offer(nil, front, .chooser)
        case "nothing": offer?.end(); rest()
        case "shot": if let path = order["file"] as? String { shot(URL(fileURLWithPath: path), front) }
        case "refused": choose(front, words: "Mint may not take pictures of the screen yet. Allow it in System Settings ▸ Privacy & Security ▸ Screen & System Audio Recording.")
        default: rest()
        }
    }

    // --- what to sketch on

    private func go(_ front: NSRunningApplication?) {
        guard front?.bundleIdentifier == "com.apple.finder" else { return goOn(front) }
        busy += 1
        Finder.selected { files in
            self.busy -= 1
            let found = files.compactMap { Found(URL(fileURLWithPath: $0)) }
            found.isEmpty ? self.goOn(front) : self.open(found, target: front)
        }
    }
    private func goOn(_ front: NSRunningApplication?) {
        let copied = Found.copied(), shots = Found.shots(most: 1, within: 600)
        guard let meant = Found.meant(copied: copied, shots: shots, seen: seen) else {
            if let desk = desks.last { desk.meant(for: front ?? desk.target); return desk.show() }
            return choose(front)
        }
        if seen.contains(meant.key), let desk = desks.last(where: { $0.paper.isNew }) ?? desks.last { desk.meant(for: front ?? desk.target); return desk.show() }
        open([meant], target: front)
    }
    /// Dragged to the notch. (A link stands for the file it leads to.)
    func open(files: [String], _ front: NSRunningApplication?) {
        let all = files.map { URL(fileURLWithPath: $0).resolvingSymlinksInPath() }, found = all.compactMap { Found($0) }
        if !found.isEmpty { open(found, target: front) }
        if let bad = all.first(where: { Found($0) == nil }) { tell("“\(bad.lastPathComponent)” can't be opened") }
    }
    private func shot(_ file: URL, _ front: NSRunningApplication?) {
        let data = try? Data(contentsOf: file)
        try? FileManager.default.removeItem(at: file)
        guard let data else { return choose(front, words: "The picture of the screen can't be read") }
        open([Found(data, key: file.lastPathComponent)], target: front)
    }
    func openCopied(target: NSRunningApplication?) {
        guard let found = Found.copied() else { desks.last?.say("There is no picture or video on the clipboard"); return }
        open([found], target: target)
    }

    /// The button on a picture that was just put into another app, or at a window that chooses one. There is one at a time.
    private func offer(_ found: Found?, _ front: NSRunningApplication?, _ from: Offer.From) {
        guard let front, canPaste else { return rest() }
        if case .chooser = from, offer?.isChoosing(in: front) == true { return }
        offer?.end()
        var mine: Offer?
        mine = Offer(found, in: front, from: from) { [weak self] found, way in self?.open([found], target: front, way: way) } over: { [weak self] in
            guard let self, self.offer === mine else { return }
            self.offer = nil
            mine = nil
            self.rest()
        }
        offer = mine
    }

    /// Each in a window of its own.
    func open(_ all: [Found], target: NSRunningApplication?, way: Way? = nil) {
        guard !all.isEmpty else { return tell("Mint Sketch opens pictures, and MOV, MP4 and M4V videos") }
        for found in all.prefix(5) {
            if let desk = desks.last(where: { $0.found.key == found.key }) { desk.meant(for: target ?? desk.target, way); desk.show(); continue }
            seen.insert(found.key)
            say(["seen": [found.key]])
            switch found.what {
            case .picture(let data): Picture.open(data).map { put(found, .picture($0), target, way ?? .paste) } ?? tell("What was copied can't be opened")
            case .file(let url) where !Found.isVideo(url): Picture.open(url).map { put(found, .picture($0), target, way ?? .paste) } ?? tell("“\(url.lastPathComponent)” can't be opened")
            case .file(let url):
                busy += 1
                Task { @MainActor in
                    do {
                        let clip = try await Clip.open(url), first = await clip.still(0)
                        self.put(found, .video(clip, first), target, way ?? .paste)
                    } catch { self.tell((error as? Clip.Wrong)?.words ?? "“\(url.lastPathComponent)” can't be opened") }
                    self.busy -= 1
                }
            }
        }
        if all.count > 5 { desks.last?.say("These are the first 5 of \(all.count)") }
    }
    private func put(_ found: Found, _ thing: Desk.Thing, _ target: NSRunningApplication?, _ way: Way) {
        let desk = Desk(self, found, thing, target: target, way: way)
        if let last = desks.last { desk.window.setFrameTopLeftPoint(NSPoint(x: last.window.frame.minX + 26, y: last.window.frame.maxY - 26)) }
        desks.append(desk)
        let old = start
        start = nil
        old?.window.close()
        desk.show()
    }
    private func tell(_ words: String) {
        if let desk = desks.last { desk.say(words) } else { choose(nil, words: words) }
    }

    func choose(_ front: NSRunningApplication?, words: String? = nil) {
        if start == nil { start = Start(self, target: front) } else if let front { start?.target = front }
        start?.show(words)
    }
    /// The first program takes the picture: only one is under way at a time.
    func snap(_ front: NSRunningApplication?) {
        if alone { return tell("Mint isn't open, so it can't take a picture of the screen") }
        say(["snap": Int(front?.processIdentifier ?? 0)])
    }
    func startClosed() { start = nil; rest() }
    func closed(_ desk: Desk) {
        keepPens()
        desks.removeAll { $0 === desk }
        rest()
    }
    /// What is on the clipboard now is what was made here.
    func ours() {
        let key = "copy \(NSPasteboard.general.changeCount)"
        seen.insert(key)
        say(["seen": [key], "made": NSPasteboard.general.changeCount])
    }

    // --- where it goes

    /// Beside the file it came from. What was copied, and what can't be saved there, goes to Downloads.
    func place(for found: Found, besideIt: Bool = false) -> URL {
        let home = FileManager.default, choice = besideIt ? "beside" : wishes.saves
        if choice == "desktop" { return home.urls(for: .desktopDirectory, in: .userDomainMask)[0] }
        if choice != "downloads", case .file(let url) = found.what, home.isWritableFile(atPath: url.deletingLastPathComponent().path) { return url.deletingLastPathComponent() }
        return home.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
    }

    func say(_ words: String, on screen: NSScreen?, seconds: Double = 1.6) {
        let note = Note()
        self.note = note
        note.show(words, on: screen, seconds: seconds) { [weak self] in
            guard let self, self.note === note else { return }
            self.note = nil
            self.rest()
        }
    }

    /// The app the user came from is in front again.
    func back(to app: NSRunningApplication?) {
        guard desks.isEmpty, let app, !app.isTerminated else { return }
        NSApp.yieldActivation(to: app)
        app.activate(from: .current, options: [])
    }

    /// The app is brought to the front. `then` gets whether it is there.
    private func front(_ app: NSRunningApplication, _ then: @escaping @MainActor (Bool) -> Void) {
        busy += 1
        NSApp.yieldActivation(to: app)
        app.activate(from: .current, options: [])
        func look(_ left: Int) {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.06) {
                MainActor.assumeIsolated {
                    let there = self.isFront(app)
                    if !there, left == 12 { app.activate() }                   // (a second time, for apps that are slow to wake)
                    if !there, left > 0 { return look(left - 1) }
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.18) {
                        MainActor.assumeIsolated {
                            then(there && self.isFront(app))
                            self.busy -= 1
                            self.rest()
                        }
                    }
                }
            }
        }
        look(25)
    }
    private func isFront(_ app: NSRunningApplication) -> Bool { NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier }

    /// Only when the right app really is in front is ⌘V pressed. With a `spot`, the picture that is there goes first.
    func paste(in app: NSRunningApplication, on screen: NSScreen?, for spot: Near.Spot? = nil) {
        let count = NSPasteboard.general.changeCount
        func press(_ old: Near.Old) {
            if old == .lost { return say("The old picture isn't there any more. Yours is copied: press ⌘V where you want it", on: screen, seconds: 4) }
            if old == .moved { return say("This looks like another chat now. Yours is copied: press ⌘V where you want it", on: screen, seconds: 4) }
            guard isFront(app), NSPasteboard.general.changeCount == count else { return say("Copied. Press ⌘V where you want it", on: screen) }
            Studio.pressPaste()
            if old == .stays { say("The old picture is still there too. Take it out before you send", on: screen, seconds: 4) }
        }
        front(app) { there in
            guard there, let spot else { return there ? press(.out) : self.say("Copied. Press ⌘V where you want it", on: screen) }
            self.busy += 1
            DispatchQueue.global(qos: .userInitiated).async {
                let old = Near.takeOut(spot)
                if old == .out || old == .stays { Near.focus(spot) }
                Thread.sleep(forTimeInterval: 0.12)
                DispatchQueue.main.async { MainActor.assumeIsolated { press(old); self.busy -= 1; self.rest() } }
            }
        }
    }

    /// The new file is picked in the window that asks for one. The user goes on there.
    func pick(_ file: URL, in chooser: Chooser, of app: NSRunningApplication, on screen: NSScreen?) {
        func picked(_ good: Bool) {
            if !good { say("Saved as “\(file.lastPathComponent)”. Pick it in the list", on: screen, seconds: 4) }
            busy -= 1
            rest()
        }
        front(app) { _ in
            self.busy += 1
            DispatchQueue.global(qos: .userInitiated).async {
                let good = chooser.pick(file)
                DispatchQueue.main.async { MainActor.assumeIsolated { picked(good) } }
            }
        }
    }

    private static func pressPaste() {
        let key = vKey()
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: nil, virtualKey: key, keyDown: down)
            event?.flags = .maskCommand                       // (whatever else is held)
            event?.post(tap: .cghidEventTap)
        }
    }
    /// The key that is V with ⌘ held, on this keyboard layout.
    static func vKey() -> CGKeyCode {
        guard let source = TISCopyCurrentKeyboardLayoutInputSource()?.takeRetainedValue(), let found = TISGetInputSourceProperty(source, kTISPropertyUnicodeKeyLayoutData) else { return 9 }
        let layout = Unmanaged<CFData>.fromOpaque(found).takeUnretainedValue() as Data
        return layout.withUnsafeBytes { bytes in
            guard let table = bytes.bindMemory(to: UCKeyboardLayout.self).baseAddress else { return 9 }
            func types(_ key: UInt16) -> String {
                var dead: UInt32 = 0, count = 0, letters = [UniChar](repeating: 0, count: 4)
                UCKeyTranslate(table, key, UInt16(kUCKeyActionDown), UInt32(cmdKey >> 8), UInt32(LMGetKbdType()), OptionBits(kUCKeyTranslateNoDeadKeysMask), &dead, 4, &count, &letters)
                return String(utf16CodeUnits: letters, count: count).lowercased()
            }
            return types(9) == "v" ? 9 : (0..<50).first { types($0) == "v" } ?? 9
        }
    }

    // --- the pens, from one time to the next

    private static func pens(_ folder: URL) -> Desk.Pens? {
        guard let raw = try? Data(contentsOf: folder.appendingPathComponent("pens.json")), let all = try? JSONSerialization.jsonObject(with: raw) as? [String: Any] else { return nil }
        func tint(_ name: String, _ or: Tint) -> Tint {
            let parts = (all[name] as? [Double] ?? []).map { CGFloat(min(max($0, 0), 1)) }
            return parts.count == 3 ? Tint(r: parts[0], g: parts[1], b: parts[2]) : or
        }
        var pens = Desk.Pens(tint: tint("tint", .red), glow: tint("glow", .yellow), steps: [:], styles: [:], stamp: Tool.stamps[0])
        for (name, step) in all["steps"] as? [String: Int] ?? [:] { if let kind = Kind(rawValue: name), (0...2).contains(step) { pens.steps[kind] = step } }
        for (name, style) in all["styles"] as? [String: String] ?? [:] {
            if let kind = Kind(rawValue: name), let style = Style(rawValue: style), Tool.styles(kind).contains(where: { $0.style == style }) { pens.styles[kind] = style }
        }
        if let stamp = all["stamp"] as? String, Tool.stamps.contains(stamp) { pens.stamp = stamp }
        return pens
    }
    private func keepPens() {
        guard let pens else { return }
        let steps = Dictionary(uniqueKeysWithValues: pens.steps.map { ($0.key.rawValue, $0.value) }), styles = Dictionary(uniqueKeysWithValues: pens.styles.map { ($0.key.rawValue, $0.value.rawValue) })
        func parts(_ tint: Tint) -> [Double] { [tint.r, tint.g, tint.b].map(Double.init) }
        let all: [String: Any] = ["tint": parts(pens.tint), "glow": parts(pens.glow), "steps": steps, "styles": styles, "stamp": pens.stamp]
        if let raw = try? JSONSerialization.data(withJSONObject: all) { try? raw.write(to: data.appendingPathComponent("pens.json"), options: .atomic) }
    }
}
