// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Which windows there are, asked of macOS and of the app.

import AppKit
import ApplicationServices

/// A window as the window server has it.
struct Seen {
    let id: CGWindowID, pid: pid_t, frame: CGRect, onScreen: Bool
}

enum Windows {
    static let queue = DispatchQueue(label: "windows", qos: .userInitiated)
    private static let least = CGSize(width: 100, height: 60)

    /// The front one first. Nothing as high up as the menu bar, nothing unseen, nothing tiny.
    private static func seen(_ options: CGWindowListOption, _ relative: CGWindowID = kCGNullWindowID) -> [Seen] {
        let list = CGWindowListCopyWindowInfo([options, .excludeDesktopElements], relative) as? [[String: Any]] ?? []
        return list.compactMap { row in
            guard let layer = row[kCGWindowLayer as String] as? Int, (0..<Int(CGWindowLevelForKey(.mainMenuWindow))).contains(layer),
                  layer != Int(CGWindowLevelForKey(.dockWindow)), (row[kCGWindowAlpha as String] as? Double ?? 1) > 0.01,
                  let id = row[kCGWindowNumber as String] as? CGWindowID, let pid = row[kCGWindowOwnerPID as String] as? pid_t,
                  let box = row[kCGWindowBounds as String] as? NSDictionary, let frame = CGRect(dictionaryRepresentation: box),
                  frame.width >= least.width, frame.height >= least.height else { return nil }
            return Seen(id: id, pid: pid, frame: frame, onScreen: row[kCGWindowIsOnscreen as String] as? Bool ?? false)
        }
    }

    /// The window a click goes to, if it is one of an app in the Dock.
    static func under(_ point: CGPoint) -> Seen? {
        seen(.optionOnScreenOnly).first {
            $0.frame.contains(point) && NSRunningApplication(processIdentifier: $0.pid)?.activationPolicy == .regular
        }
    }

    static func front(of pid: pid_t) -> CGWindowID? { seen(.optionOnScreenOnly).first { $0.pid == pid }?.id }

    static func shows(_ window: CGWindowID) -> Bool { seen(.optionOnScreenOnly).contains { $0.id == window } }

    /// Not for the main thread: an app may take a moment to answer.
    static func left(of app: NSRunningApplication, closing: CGWindowID) -> Left {
        let pid = app.processIdentifier, element = AXUIElement.app(pid), here = Desktops.current()
        var value: CFTypeRef?
        guard !here.isEmpty, !locked, AXUIElementCopyAttributeValue(element, kAXWindowsAttribute as CFString, &value) == .success,
              let windows = value as? [AXUIElement] else { return .unclear }
        var told: [Glance.Told] = []
        for window in windows {
            guard let id = window.windowID else { return .unclear }
            let kind = window.text(kAXSubroleAttribute)
            told.append(Glance.Told(id: id, dialog: kind == kAXDialogSubrole || kind == kAXSystemDialogSubrole, minimised: window.flag(kAXMinimizedAttribute),
                                  sheet: id == closing && window.list(kAXChildrenAttribute).contains { $0.text(kAXRoleAttribute) == kAXSheetRole }))
        }
        let drawn = seen(.optionAll).filter { $0.pid == pid }.map { ($0.id, Glance.Drawn(onScreen: $0.onScreen, elsewhere: Desktops.elsewhere($0.id, here))) }
        let stage = UserDefaults(suiteName: "com.apple.WindowManager")?.bool(forKey: "GloballyEnabled") == true
        let hidden = element.flag(kAXHiddenAttribute)
        return Glance(told: told, drawn: Dictionary(drawn, uniquingKeysWith: { first, _ in first }), unseen: hidden || stage,
                      aside: hidden || (stage && !app.isActive)).left(closing: closing)
    }

    /// Nothing of the user's shows while the screen is locked or another user is on.
    private static var locked: Bool {
        guard let session = CGSessionCopyCurrentDictionary() as? [String: Any] else { return true }
        return session["CGSSessionScreenIsLocked"] as? Bool == true || session[kCGSessionOnConsoleKey as String] as? Bool != true
    }

    /// The top corners: left, and right for a Mac in a language written from the right and for apps that put it there.
    /// Lower in full screen, where the menu bar comes down above the button.
    static func corner(_ window: CGRect, _ at: CGPoint) -> Bool {
        let full = NSScreen.screens.contains { $0.frame.size == window.size }
        return window.contains(at) && at.y - window.minY < (full ? 100 : 60) && min(at.x - window.minX, window.maxX - at.x) < 100
    }

    enum Button { case pressed, elsewhere, unknown }

    /// Was that the window's red button? Unknown: it draws its own, or the app didn't say in time. Not for the main thread.
    static func button(of window: Seen, at point: CGPoint) -> Button {
        guard let element = AXUIElement.app(window.pid).list(kAXWindowsAttribute).first(where: { $0.windowID == window.id }),
              let frame = element.element(kAXCloseButtonAttribute)?.frame, !frame.isEmpty else { return .unknown }
        // (Electron apps that move the button tell its place from the bottom.)
        let turned = CGRect(x: frame.minX, y: window.frame.minY + window.frame.maxY - frame.maxY, width: frame.width, height: frame.height)
        if [frame, turned].contains(where: { $0.insetBy(dx: -6, dy: -6).contains(point) }) { return .pressed }
        // In full screen the button comes down with the menu bar, not always where the app says.
        let full = NSScreen.screens.contains { $0.frame.size == window.frame.size }
        return !full && corner(window.frame, CGPoint(x: frame.midX, y: frame.midY)) ? .elsewhere : .unknown
    }
}
