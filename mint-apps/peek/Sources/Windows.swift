// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The windows of this Mac: which there are, their pictures, and going to one, closing it, putting it away.
//
// How this is done - the window server's functions that Apple doesn't document, which of them to call and with what - is
// adapted from DockDoor (https://github.com/ejbills/DockDoor), Copyright (C) 2024 Ethan Bills, GPL-3.0, which in turn follows
// AltTab (https://github.com/lwouis/alt-tab-macos, GPL-3.0) and Hammerspoon.

import AppKit
import ApplicationServices

// --- functions without a header --------------------------------------------------------------------------------------------

@_silgen_name("CGSMainConnectionID") private func CGSMainConnectionID() -> UInt32
@_silgen_name("CGSHWCaptureWindowList")
private func CGSHWCaptureWindowList(_ connection: UInt32, _ windows: UnsafePointer<UInt32>, _ count: UInt32, _ options: UInt32) -> Unmanaged<CFArray>?

private struct Serial { var high: UInt32 = 0, low: UInt32 = 0 }
@_silgen_name("GetProcessForPID") private func GetProcessForPID(_ pid: pid_t, _ serial: UnsafeMutablePointer<Serial>) -> OSStatus

private typealias SetFront = @convention(c) (UnsafeMutableRawPointer, CGWindowID, UInt32) -> CGError
private typealias PostRecord = @convention(c) (UnsafeMutableRawPointer, UnsafeMutablePointer<UInt8>) -> CGError
private let skyLight = dlopen("/System/Library/PrivateFrameworks/SkyLight.framework/SkyLight", RTLD_LAZY)
private let setFront = dlsym(skyLight, "_SLPSSetFrontProcessWithOptions").map { unsafeBitCast($0, to: SetFront.self) }
private let postRecord = dlsym(skyLight, "SLPSPostEventRecordTo").map { unsafeBitCast($0, to: PostRecord.self) }

// --- one window ----------------------------------------------------------------------------------------------------------------

struct Window {
    let id: CGWindowID
    let app: NSRunningApplication
    let title: String
    let frame: CGRect
    let minimized: Bool
    /// On a desktop that shows now, and not put away.
    let visible: Bool
    /// None: it is on another desktop, where Accessibility doesn't reach. It can be shown and gone to, not closed.
    let element: AXUIElement?

    var name: String { title.isEmpty ? app.localizedName ?? "Window" : title }
}

struct Which {
    var minimized = true, spaces = true
}

/// Reads and changes windows. Asking an app can take a moment: call it from `Windows.queue`, not from the main thread.
enum Windows {
    static let queue = DispatchQueue(label: "windows", qos: .userInteractive)
    private static let least = CGSize(width: 100, height: 60)

    private struct Seen { let id: CGWindowID, pid: pid_t, frame: CGRect, title: String, onScreen: Bool }

    private static func seen(_ options: CGWindowListOption) -> [Seen] {
        let list = CGWindowListCopyWindowInfo([options, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        return list.compactMap { row in
            guard row[kCGWindowLayer as String] as? Int == 0, (row[kCGWindowAlpha as String] as? Double ?? 1) > 0.01,
                  let id = row[kCGWindowNumber as String] as? CGWindowID, let pid = row[kCGWindowOwnerPID as String] as? pid_t,
                  let box = row[kCGWindowBounds as String] as? NSDictionary, let frame = CGRect(dictionaryRepresentation: box),
                  frame.width >= least.width, frame.height >= least.height else { return nil }
            return Seen(id: id, pid: pid, frame: frame, title: row[kCGWindowName as String] as? String ?? "",
                        onScreen: row[kCGWindowIsOnscreen as String] as? Bool ?? false)
        }
    }

    /// The front window of an app now (0: none on this desktop). A sheet or a pop-up over it is not one.
    static func front(of pid: pid_t) -> CGWindowID {
        let mine = seen(.optionOnScreenOnly).filter { $0.pid == pid }
        guard mine.count > 1 else { return mine.first?.id ?? 0 }
        let real = Set(AXUIElement.app(pid).list(kAXWindowsAttribute).compactMap(\.windowID))
        return (mine.first { real.contains($0.id) } ?? mine[0]).id
    }

    /// The windows of these apps, the front one first; the ones not on this desktop last.
    static func of(_ apps: [NSRunningApplication], _ which: Which) -> [Window] {
        let all = seen(.optionAll)
        let order = Dictionary(all.enumerated().map { ($1.id, $0) }, uniquingKeysWith: { first, _ in first })
        let onScreen = Set(all.filter(\.onScreen).map(\.id))
        let here = Desktops.current()
        var found = [[Window]](repeating: [], count: apps.count)
        let lock = NSLock()
        DispatchQueue.concurrentPerform(iterations: apps.count) { n in
            let app = apps[n], pid = app.processIdentifier
            let mine = Dictionary(all.filter { $0.pid == pid }.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
            guard !mine.isEmpty else { return }
            var windows: [Window] = [], reached = Set<CGWindowID>()
            for element in AXUIElement.app(pid).list(kAXWindowsAttribute) {
                guard let id = element.windowID else { continue }
                reached.insert(id)
                let kind = element.text(kAXSubroleAttribute)
                guard let window = mine[id], kind == kAXStandardWindowSubrole || kind == kAXDialogSubrole
                        || (kind != kAXSystemDialogSubrole && element.element(kAXCloseButtonAttribute) != nil) else { continue }
                let away = element.flag(kAXMinimizedAttribute)
                if away && !which.minimized { continue }
                windows.append(Window(id: id, app: app, title: element.text(kAXTitleAttribute) ?? window.title, frame: window.frame,
                                      minimized: away, visible: window.onScreen && !away, element: element))
            }
            if which.spaces {
                for window in mine.values where !reached.contains(window.id) && !window.onScreen && !window.title.isEmpty
                    && Desktops.elsewhere(window.id, here) {
                    windows.append(Window(id: window.id, app: app, title: window.title, frame: window.frame, minimized: false, visible: false, element: nil))
                }
            }
            lock.lock(); found[n] = windows; lock.unlock()
        }
        func place(_ window: Window) -> Int { (order[window.id] ?? 9999) + (onScreen.contains(window.id) ? 0 : 10_000) }
        return found.flatMap { $0 }.sorted { place($0) < place($1) }
    }

    /// The apps that can have windows to go to.
    static func apps() -> [NSRunningApplication] {
        NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular && !$0.isTerminated }
    }

    // --- its picture

    /// At most `size` pixels, whole. nil: macOS gave none (no permission, or the window is gone).
    static func picture(_ id: CGWindowID, _ size: CGSize) -> CGImage? {
        var window = id
        // ignoreGlobalClipShape, fullSize (Stage Manager skews it otherwise), nominalResolution (a quarter of the memory)
        let options: UInt32 = 1 << 11 | 1 << 19 | 1 << 9
        guard let image = (CGSHWCaptureWindowList(CGSMainConnectionID(), &window, 1, options)?.takeRetainedValue() as? [CGImage])?.first,
              image.width > 1, image.height > 1 else { return nil }
        let scale = min(1, size.width / CGFloat(image.width), size.height / CGFloat(image.height))
        let w = max(1, Int(CGFloat(image.width) * scale)), h = max(1, Int(CGFloat(image.height) * scale))
        guard let context = CGContext(data: nil, width: w, height: h, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedFirst.rawValue | CGBitmapInfo.byteOrder32Little.rawValue)
        else { return nil }
        context.interpolationQuality = .medium
        context.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        return context.makeImage()
    }

    // --- what can be done with it

    static func go(to window: Window) {
        let pid = window.app.processIdentifier
        if window.app.isHidden { window.app.unhide() }
        if window.minimized { window.element?.set(kAXMinimizedAttribute, kCFBooleanFalse) }
        var serial = Serial()
        if GetProcessForPID(pid, &serial) == noErr, let setFront {
            _ = setFront(&serial, window.id, 0x200)
            makeKey(&serial, window.id)
        } else {
            window.app.activate()
        }
        window.element?.press(kAXRaiseAction)
        window.element?.set(kAXMainAttribute, kCFBooleanTrue)
    }

    /// Two events to the window server, just outside the window: it becomes the one that takes the keyboard.
    private static func makeKey(_ serial: inout Serial, _ id: CGWindowID) {
        guard let postRecord else { return }
        var bytes = [UInt8](repeating: 0, count: 0x100)
        bytes[0x04] = 0xF8
        bytes[0x3A] = 0x10
        withUnsafeBytes(of: id) { bytes.replaceSubrange(0x3C..<0x40, with: $0) }
        withUnsafeBytes(of: CGPoint(x: -1, y: -1)) { bytes.replaceSubrange(0x20..<0x30, with: $0) }
        for kind: UInt8 in [0x01, 0x02] {
            bytes[0x08] = kind
            _ = postRecord(&serial, &bytes)
        }
    }

    /// -> it was asked to. (It may still ask whether to save.)
    static func close(_ window: Window) -> Bool { window.element?.element(kAXCloseButtonAttribute)?.press() ?? false }

    static func putAway(_ window: Window) -> Bool {
        window.element?.set(kAXMinimizedAttribute, window.minimized ? kCFBooleanFalse : kCFBooleanTrue) ?? false
    }
}
