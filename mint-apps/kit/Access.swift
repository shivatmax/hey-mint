// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// For apps that need "accessibility": what is on the screen, in short words, and which desktop a window is on.
//
// Which of the window server's undocumented functions to call, and with what, follows DockDoor
// (https://github.com/ejbills/DockDoor), Copyright (C) 2024 Ethan Bills, GPL-3.0, which in turn follows
// AltTab (https://github.com/lwouis/alt-tab-macos, GPL-3.0) and Hammerspoon.

import AppKit
import ApplicationServices

@_silgen_name("_AXUIElementGetWindow") private func _AXUIElementGetWindow(_ element: AXUIElement, _ id: inout CGWindowID) -> AXError
@_silgen_name("CGSMainConnectionID") private func CGSMainConnectionID() -> UInt32
@_silgen_name("CGSCopySpacesForWindows")
private func CGSCopySpacesForWindows(_ connection: UInt32, _ mask: UInt64, _ windows: CFArray) -> Unmanaged<CFArray>?
@_silgen_name("CGSCopyManagedDisplaySpaces") private func CGSCopyManagedDisplaySpaces(_ connection: UInt32) -> Unmanaged<CFArray>?

extension AXUIElement {
    static func app(_ pid: pid_t) -> AXUIElement {
        let element = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(element, 0.3)          // an app that hangs must not hold the others
        return element
    }

    func get(_ name: String) -> CFTypeRef? {
        var value: CFTypeRef?
        return AXUIElementCopyAttributeValue(self, name as CFString, &value) == .success ? value : nil
    }

    func text(_ name: String) -> String? { get(name) as? String }
    func flag(_ name: String) -> Bool { get(name) as? Bool ?? false }
    func list(_ name: String) -> [AXUIElement] { get(name) as? [AXUIElement] ?? [] }

    func element(_ name: String) -> AXUIElement? {
        guard let value = get(name), CFGetTypeID(value) == AXUIElementGetTypeID() else { return nil }
        return (value as! AXUIElement)
    }

    /// On the screen, from the top left of the main display.
    var frame: CGRect? {
        var point = CGPoint.zero, size = CGSize.zero
        guard let at = get(kAXPositionAttribute), let big = get(kAXSizeAttribute),
              CFGetTypeID(at) == AXValueGetTypeID(), CFGetTypeID(big) == AXValueGetTypeID(),
              AXValueGetValue(at as! AXValue, .cgPoint, &point), AXValueGetValue(big as! AXValue, .cgSize, &size) else { return nil }
        return CGRect(origin: point, size: size)
    }

    var windowID: CGWindowID? {
        var id: CGWindowID = 0
        return _AXUIElementGetWindow(self, &id) == .success && id != 0 ? id : nil
    }

    @discardableResult func press(_ action: String = kAXPressAction) -> Bool { AXUIElementPerformAction(self, action as CFString) == .success }
    @discardableResult func set(_ name: String, _ value: CFTypeRef) -> Bool { AXUIElementSetAttributeValue(self, name as CFString, value) == .success }
}

enum Desktops {
    /// The desktops on screen now, one per display.
    static func current() -> Set<UInt64> {
        let displays = CGSCopyManagedDisplaySpaces(CGSMainConnectionID())?.takeRetainedValue() as? [[String: Any]] ?? []
        return Set(displays.compactMap { (($0["Current Space"] as? [String: Any])?["id64"] as? NSNumber)?.uint64Value })
    }

    /// A window that is on another desktop (or in full screen on one) than those of `current`.
    static func elsewhere(_ id: CGWindowID, _ current: Set<UInt64>) -> Bool {
        let spaces = CGSCopySpacesForWindows(CGSMainConnectionID(), 7, [NSNumber(value: id)] as CFArray)?.takeRetainedValue() as? [NSNumber] ?? []
        return !spaces.isEmpty && current.isDisjoint(with: spaces.map(\.uint64Value))
    }
}
