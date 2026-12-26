// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small pill on the lock screen that says what is going on.
//
// macOS has no public way to show a window there. Which of the window server's undocumented functions to call, and with what, follows
// SkyLightWindow (https://github.com/Lakr233/SkyLightWindow), MIT, as Glance (https://github.com/jonnyoo/glance), MIT, uses it. If macOS
// drops them, the pill is not there and all else works.

import AppKit

@MainActor
private final class AboveLock {
    static let shared: AboveLock? = AboveLock()
    private typealias Connect = @convention(c) () -> Int32
    private typealias Make = @convention(c) (Int32, Int32, Int32) -> Int32
    private typealias Level = @convention(c) (Int32, Int32, Int32) -> Int32
    private typealias Show = @convention(c) (Int32, CFArray) -> Int32
    private typealias Add = @convention(c) (Int32, Int32, CFArray, Int32) -> Int32
    private typealias Remove = @convention(c) (Int32, CFArray, CFArray) -> Int32
    private let connection: Int32, space: Int32, add: Add, remove: Remove

    private init?() {
        guard let library = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/Versions/A/SkyLight", RTLD_NOW) else { return nil }
        func find<T>(_ name: String, _ type: T.Type) -> T? { dlsym(library, name).map { unsafeBitCast($0, to: type) } }
        guard let connect = find("SLSMainConnectionID", Connect.self), let make = find("SLSSpaceCreate", Make.self),
              let level = find("SLSSpaceSetAbsoluteLevel", Level.self), let show = find("SLSShowSpaces", Show.self),
              let add = find("SLSSpaceAddWindowsAndRemoveFromSpaces", Add.self), let remove = find("SLSRemoveWindowsFromSpaces", Remove.self) else { return nil }
        connection = connect()
        space = make(connection, 1, 0)              // (another flag makes Finder draw the desktop's icons in it)
        _ = level(connection, space, 400)           // where macOS shows notifications over the lock screen
        _ = show(connection, [space] as CFArray)
        (self.add, self.remove) = (add, remove)
    }

    func raise(_ window: NSWindow) { _ = add(connection, space, [window.windowNumber] as CFArray, 7) }
    func lower(_ window: NSWindow) { _ = remove(connection, [window.windowNumber] as CFArray, [space] as CFArray) }
}

@MainActor
final class Pill {
    private let panel = GlassPanel(level: .screenSaver)
    private let icon = NSImageView(), words = label("", size: 13, weight: .medium)
    private var turn = 0
    private var up = false
    static let height: CGFloat = 36

    init() {
        panel.ignoresMouseEvents = true
        panel.glass.layer?.cornerRadius = Self.height / 2
        panel.glass.addSubview(icon)
        panel.glass.addSubview(words)
    }

    func show(_ symbol: String, _ text: String, _ color: NSColor = Look.ink, for seconds: Double? = nil) {
        guard let screen = NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 }) ?? NSScreen.main else { return }
        turn += 1
        icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 14, weight: .medium))
        icon.contentTintColor = color
        words.stringValue = text
        words.sizeToFit()
        let wide = ceil(words.frame.width) + 54
        icon.frame = NSRect(x: 13, y: 8, width: 20, height: 20)
        words.frame = NSRect(x: 39, y: (Self.height - words.frame.height) / 2, width: ceil(words.frame.width) + 2, height: words.frame.height)
        panel.show(NSRect(x: screen.frame.midX - wide / 2, y: screen.frame.maxY - max(screen.safeAreaInsets.top, 24) - 12 - Self.height, width: wide, height: Self.height))
        if !up { up = true; AboveLock.shared?.raise(panel) }
        guard let seconds else { return }
        let mine = turn
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { [weak self] in MainActor.assumeIsolated { if self?.turn == mine { self?.hide() } } }
    }

    func hide() {
        turn += 1
        guard up else { return }
        up = false
        AboveLock.shared?.lower(panel)          // (an ordinary window again before the desktop is back)
        panel.hide()
    }
}
