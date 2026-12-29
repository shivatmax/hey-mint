// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Doing it: open, press, play, lock.

import AppKit
import UniformTypeIdentifiers

/// Keys as they were pressed: "19:1179648" is ⌘⇧2.
struct Keys: Equatable {
    var code: UInt16, flags: UInt
    private static let ours: NSEvent.ModifierFlags = [.control, .option, .shift, .command, .function]

    init(_ event: NSEvent) { (code, flags) = (event.keyCode, event.modifierFlags.intersection(Self.ours).rawValue) }
    init?(_ words: String) {
        let parts = words.split(separator: ":")
        guard parts.count == 2, let code = UInt16(parts[0]), code < 128, let flags = UInt(parts[1]) else { return nil }
        (self.code, self.flags) = (code, NSEvent.ModifierFlags(rawValue: flags).intersection(Self.ours).rawValue)
    }
    var value: String { "\(code):\(flags)" }

    private static let named: [UInt16: String] = [
        36: "Return", 48: "Tab", 49: "Space", 51: "Delete", 53: "Esc", 76: "Enter", 117: "Forward Delete", 123: "←", 124: "→", 125: "↓", 126: "↑",
        115: "Home", 119: "End", 116: "Page Up", 121: "Page Down", 122: "F1", 120: "F2", 99: "F3", 118: "F4", 96: "F5", 97: "F6", 98: "F7", 100: "F8",
        101: "F9", 109: "F10", 103: "F11", 111: "F12"]
    static func name(_ event: NSEvent) -> String {
        let flags = event.modifierFlags
        var words = ""
        for (flag, sign) in [(NSEvent.ModifierFlags.control, "⌃"), (.option, "⌥"), (.shift, "⇧"), (.command, "⌘")] where flags.contains(flag) { words += sign }
        return words + (named[event.keyCode] ?? event.characters(byApplyingModifiers: [])?.uppercased() ?? "?")
    }

    @MainActor func press() {
        let flags = NSEvent.ModifierFlags(rawValue: flags), source = CGEventSource(stateID: .hidSystemState)
        var held = CGEventFlags()
        for (flag, one) in [(NSEvent.ModifierFlags.control, CGEventFlags.maskControl), (.option, .maskAlternate), (.shift, .maskShift),
                            (.command, .maskCommand), (.function, .maskSecondaryFn)] where flags.contains(flag) { held.insert(one) }
        if (123...126).contains(code) { held.formUnion([.maskSecondaryFn, .maskNumericPad]) }           // (as a keyboard sends arrows)
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: source, virtualKey: code, keyDown: down)
            event?.flags = held
            event?.post(tap: .cghidEventTap)
        }
    }
}

@MainActor
enum Doing {
    /// -> what the pill says when it couldn't
    static func run(_ deed: Deed, failed: @escaping @MainActor (String) -> Void) {
        switch deed.kind {
        case .nothing: break
        case .app:
            let place = URL(fileURLWithPath: deed.value)
            guard FileManager.default.fileExists(atPath: deed.value) else { return failed("\(deed.words) isn't there any more") }
            NSWorkspace.shared.openApplication(at: place, configuration: NSWorkspace.OpenConfiguration()) { _, error in
                if error != nil { Task { @MainActor in failed("\(deed.words) didn't open") } }
            }
        case .file:
            guard FileManager.default.fileExists(atPath: deed.value) else { return failed("\(deed.words) isn't there any more") }
            NSWorkspace.shared.open(URL(fileURLWithPath: deed.value))
        case .page:
            guard let url = Deed.address(deed.value) else { return failed("That is not a web address") }
            Pages.open(url, in: deed.browser, failed: failed)
        case .keys: Keys(deed.value)?.press()
        case .shortcut: shortcut(deed.value, failed)
        case .play: media(16)
        case .next: media(17)
        case .previous: media(18)
        case .mute:
            let volume = Volume()
            guard let now = volume.muted else { return failed("This speaker can't be silenced") }
            volume.mute(!now)
        case .windows: dock("com.apple.expose.awake")
        case .desktop: dock("com.apple.showdesktop.awake")
        case .before: Keys("123:\(NSEvent.ModifierFlags.control.rawValue)")?.press()
        case .after: Keys("124:\(NSEvent.ModifierFlags.control.rawValue)")?.press()
        case .shot: NSWorkspace.shared.openApplication(at: URL(fileURLWithPath: "/System/Applications/Utilities/Screenshot.app"), configuration: NSWorkspace.OpenConfiguration())
        case .lock: lock()
        }
    }

    /// A media key, as the keyboard sends it.
    private static func media(_ key: Int) {
        for state in [0xA, 0xB] {
            NSEvent.otherEvent(with: .systemDefined, location: .zero, modifierFlags: NSEvent.ModifierFlags(rawValue: UInt(state << 8)), timestamp: 0, windowNumber: 0,
                               context: nil, subtype: 8, data1: (key << 16) | (state << 8), data2: -1)?.cgEvent?.post(tap: .cghidEventTap)
        }
    }

    /// The Dock shows it, and again puts it back.
    private static func dock(_ word: String) {
        guard let found = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "CoreDockSendNotification") else { return }
        unsafeBitCast(found, to: (@convention(c) (CFString, Int32) -> Void).self)(word as CFString, 0)
    }

    private static func lock() {
        guard let library = dlopen("/System/Library/PrivateFrameworks/login.framework/Versions/Current/login", RTLD_NOW),
              let found = dlsym(library, "SACLockScreenImmediate") else { return }
        unsafeBitCast(found, to: (@convention(c) () -> Void).self)()
    }

    private static func shortcut(_ name: String, _ failed: @escaping @MainActor (String) -> Void) {
        Task.detached { if await Run.wait("/usr/bin/shortcuts", ["run", name], seconds: 600) == nil { await failed("“\(name)” didn't run") } }
    }
    /// nil: macOS didn't say
    static func shortcuts() async -> [String]? {
        guard let words = await Run.wait("/usr/bin/shortcuts", ["list"], seconds: 10) else { return nil }
        return words.split(separator: "\n").map(String.init).sorted { $0.localizedStandardCompare($1) == .orderedAscending }
    }
}

enum Run {
    /// -> what it printed; nil when it failed or took too long
    static func wait(_ program: String, _ words: [String], seconds: Double) async -> String? {
        await withCheckedContinuation { done in
            DispatchQueue.global(qos: .userInitiated).async {
                let task = Process(), pipe = Pipe()
                task.executableURL = URL(fileURLWithPath: program)
                task.arguments = words
                task.standardOutput = pipe
                task.standardError = FileHandle.nullDevice
                task.standardInput = FileHandle.nullDevice
                guard (try? task.run()) != nil else { return done.resume(returning: nil) }
                let late = DispatchWorkItem { task.terminate() }
                DispatchQueue.global().asyncAfter(deadline: .now() + seconds, execute: late)
                let data = pipe.fileHandleForReading.readDataToEndOfFile()
                task.waitUntilExit()
                late.cancel()
                done.resume(returning: task.terminationStatus == 0 ? String(decoding: data, as: UTF8.self) : nil)
            }
        }
    }
}

/// A web page: its tab, when it is open already, else a new one.
@MainActor
enum Pages {
    nonisolated private static let chrome = ["com.google.Chrome", "com.google.Chrome.beta", "com.brave.Browser", "com.microsoft.edgemac", "com.vivaldi.Vivaldi", "org.chromium.Chromium"]

    nonisolated private static let any = URL(string: "https://example.com")!

    /// The browser macOS uses.
    static var usual: Deed.Browser? { NSWorkspace.shared.urlForApplication(toOpen: any).flatMap(browser) }
    /// The browsers on this Mac. (Other apps take web addresses as well, a terminal for example.)
    static func browsers() -> [Deed.Browser] {
        let pages = Set(NSWorkspace.shared.urlsForApplications(toOpen: .html))
        var all: [Deed.Browser] = []
        for app in NSWorkspace.shared.urlsForApplications(toOpen: any) where pages.contains(app) && !hidden(app) {
            guard let types = Bundle(url: app)?.infoDictionary?["NSUserActivityTypes"] as? [String], types.contains(NSUserActivityTypeBrowsingWeb),
                  let one = browser(app), !all.contains(where: { $0.id == one.id }) else { continue }
            all.append(one)
        }
        return all.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }
    private static func browser(_ app: URL) -> Deed.Browser? {
        guard let id = Bundle(url: app)?.bundleIdentifier else { return nil }
        let name = FileManager.default.displayName(atPath: app.path)
        return Deed.Browser(id: id, name: name.hasSuffix(".app") ? String(name.dropLast(4)) : name)
    }
    /// In the Trash, or a copy that a tool keeps for itself.
    nonisolated static func hidden(_ app: URL) -> Bool { app.pathComponents.contains { $0.hasPrefix(".") || $0 == "Caches" || $0 == "node_modules" } }
    /// Where it is; nil: it is gone.
    static func place(_ browser: Deed.Browser) -> URL? { NSWorkspace.shared.urlsForApplications(withBundleIdentifier: browser.id).first { !hidden($0) } }

    /// This browser can say what is open in its tabs.
    static func finds(_ browser: Deed.Browser?) -> Bool { (browser ?? usual).map { script($0.id) != nil } ?? false }

    /// `only`: in this browser and no other, whichever macOS uses.
    static func open(_ url: URL, in only: Deed.Browser?, failed: @escaping @MainActor (String) -> Void) {
        let app = only.map(place) ?? NSWorkspace.shared.urlForApplication(toOpen: url)
        if let only, app == nil { return failed("\(only.name) isn't on this Mac any more") }
        func fresh() {
            guard let only, let app else { NSWorkspace.shared.open(url); return }
            NSWorkspace.shared.open([url], withApplicationAt: app, configuration: NSWorkspace.OpenConfiguration()) { _, error in
                if error != nil { Task { @MainActor in failed("\(only.name) didn't open") } }
            }
        }
        guard let id = only?.id ?? app.flatMap({ Bundle(url: $0)?.bundleIdentifier }), let script = script(id),
              !NSRunningApplication.runningApplications(withBundleIdentifier: id).isEmpty else { return fresh() }
        Task {
            let found = await Run.wait("/usr/bin/osascript", ["-e", script, start(url)], seconds: 3)
            if found?.trimmingCharacters(in: .whitespacesAndNewlines) == "yes" {
                NSRunningApplication.runningApplications(withBundleIdentifier: id).first?.activate()
            } else { fresh() }
        }
    }

    /// What the address of its tab begins with.
    nonisolated static func start(_ url: URL) -> String {
        var words = url.absoluteString
        while words.hasSuffix("/") { words.removeLast() }
        return words
    }

    /// The address goes in as an argument, never as part of the script. "…/a" is not "…/abc".
    nonisolated static func script(_ browser: String) -> String? {
        let safari = browser == "com.apple.Safari"
        guard safari || chrome.contains(browser) else { return nil }
        let show = safari ? "set current tab of w to t" : "set active tab index of w to n"
        return """
        on run argv
          set wanted to item 1 of argv
          tell application id "\(browser)"
            repeat with w in windows
              set n to 0
              repeat with t in tabs of w
                set n to n + 1
                set here to URL of t
                if here is wanted or here starts with (wanted & "/") or here starts with (wanted & "?") or here starts with (wanted & "#") then
                  \(show)
                  set index of w to 1
                  return "yes"
                end if
              end repeat
            end repeat
          end tell
          return "no"
        end run
        """
    }
}
