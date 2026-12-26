// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The Dock, watched through Accessibility: which app the pointer rests on, and the row of apps ⌘Tab shows. macOS says when
// either changes; nothing is asked on a timer (except while ⌘ is held, until ⌘Tab's row is there).
// That the Dock tells this way follows DockDoor (Copyright (C) 2024 Ethan Bills, GPL-3.0).

import AppKit
import ApplicationServices

/// Hears one list of the Dock change. Ends when let go of.
@MainActor
private final class Listener {
    private let observer: AXObserver
    let list: AXUIElement
    private let heard: (String) -> Void

    init?(_ pid: pid_t, _ list: AXUIElement, _ heard: @escaping (String) -> Void) {
        var made: AXObserver?
        let callback: AXObserverCallback = { _, _, name, context in
            guard let context else { return }
            let listener = Unmanaged<Listener>.fromOpaque(context).takeUnretainedValue()
            let name = name as String
            MainActor.assumeIsolated { listener.heard(name) }
        }
        guard AXObserverCreate(pid, callback, &made) == .success, let made else { return nil }
        observer = made
        self.list = list
        self.heard = heard
        let me = Unmanaged.passUnretained(self).toOpaque()
        guard AXObserverAddNotification(made, list, kAXSelectedChildrenChangedNotification as CFString, me) == .success else { return nil }
        AXObserverAddNotification(made, list, kAXUIElementDestroyedNotification as CFString, me)
        CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(made), .commonModes)
    }

    func end() { CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .commonModes) }
}

/// An app's place in the Dock (or in ⌘Tab's row).
struct Spot {
    let app: NSRunningApplication
    /// On the screen, from the top left of the main display.
    let frame: CGRect
}

@MainActor
final class Dock {
    enum Side { case bottom, left, right }

    /// The pointer rests on this app now (nil: on something else, or nothing).
    var onHover: ((Spot?) -> Void)?
    /// ⌘Tab shows its row, on this app (nil: the row is gone).
    var onCommandTab: ((Spot?) -> Void)?
    var watchesCommandTab = false { didSet { if watchesCommandTab != oldValue { watchCommand() } } }

    private var pid: pid_t = 0
    private var element: AXUIElement?
    private var hover: Listener?, row: Listener?
    private var ending: DispatchSourceProcess?
    private var monitor: Any?
    private var looking: Timer?
    private var tries = 0
    private var wanted = false

    var watching: Bool { hover != nil }

    /// Find the Dock and listen. When it restarts (it does after some settings), it is found again.
    func watch() {
        wanted = true
        guard hover == nil, AXIsProcessTrusted() else { return }
        guard let dock = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.dock").first else { return retry() }
        pid = dock.processIdentifier
        let app = AXUIElement.app(pid)
        guard let list = app.list(kAXChildrenAttribute).first(where: { $0.text(kAXRoleAttribute) == kAXListRole }),
              let listener = Listener(pid, list, { [weak self] name in
                  if name == kAXUIElementDestroyedNotification { self?.lost() } else { self?.moved() }
              }) else { return retry() }
        tries = 0
        element = app
        hover = listener
        let source = DispatchSource.makeProcessSource(identifier: pid, eventMask: .exit, queue: .main)
        source.setEventHandler { [weak self] in MainActor.assumeIsolated { self?.lost() } }
        source.resume()
        ending = source
    }

    func stop() {
        wanted = false
        tries = 0
        hover?.end(); hover = nil
        endRow()
        ending?.cancel(); ending = nil
        element = nil
        watchesCommandTab = false
    }

    private func lost() {
        hover?.end(); hover = nil
        endRow()
        ending?.cancel(); ending = nil
        element = nil
        onHover?(nil)
        retry()
    }

    private func retry() {
        tries += 1
        guard tries <= 20 else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + min(1 + Double(tries), 10)) { [weak self] in
            if self?.wanted == true { self?.watch() }
        }
    }

    private func moved() { onHover?(resting) }

    /// The app the pointer rests on, asked for now.
    var resting: Spot? {
        guard let item = hover?.list.list(kAXSelectedChildrenAttribute).first,
              item.text(kAXSubroleAttribute) == "AXApplicationDockItem" else { return nil }
        return spot(item)
    }

    private func spot(_ item: AXUIElement) -> Spot? {
        guard let frame = item.frame else { return nil }
        let url = (item.get(kAXURLAttribute) as? NSURL)?.absoluteURL?.standardizedFileURL
        let apps = Windows.apps()
        let title = item.text(kAXTitleAttribute)
        let same = url == nil ? [] : apps.filter { $0.bundleURL?.standardizedFileURL == url }
        guard let app = same.first(where: { $0.localizedName == title }) ?? same.first
                ?? (url == nil ? apps.first { $0.localizedName == title } : nil) else { return nil }
        return Spot(app: app, frame: frame)
    }

    /// Which edge it is on, from the shape and the place of its row.
    var side: Side {
        guard let frame = hover?.list.frame else { return .bottom }
        if frame.width >= frame.height { return .bottom }
        let screen = Screen.with(CGPoint(x: frame.midX, y: frame.midY))
        return frame.midX < screen.midX ? .left : .right
    }

    // --- ⌘Tab

    private func watchCommand() {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        endRow()
        guard watchesCommandTab else { return }
        monitor = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged) { [weak self] event in
            let held = event.modifierFlags.contains(.command)
            MainActor.assumeIsolated { held ? self?.look() : self?.endRow() }
        }
    }

    /// ⌘ went down: is its row there? Asked ten times a second while it is held, until it is.
    private func look() {
        guard looking == nil, row == nil, element != nil else { return }
        let timer = Timer(timeInterval: 0.1, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.find() } }
        timer.tolerance = 0.03
        RunLoop.main.add(timer, forMode: .common)
        looking = timer
    }

    private func find() {
        guard CGEventSource.flagsState(.combinedSessionState).contains(.maskCommand), let element else { return endRow() }
        guard let list = element.list(kAXChildrenAttribute).first(where: { $0.text(kAXSubroleAttribute) == "AXProcessSwitcherList" })
        else { return }
        looking?.invalidate(); looking = nil
        row = Listener(pid, list) { [weak self] name in
            if name == kAXUIElementDestroyedNotification { self?.endRow() } else { self?.rowMoved() }
        }
        rowMoved()
    }

    private func rowMoved() {
        guard let list = row?.list, let item = list.list(kAXSelectedChildrenAttribute).first, let frame = list.frame else { return }
        guard let spot = spot(item) else { onCommandTab?(nil); return }
        onCommandTab?(Spot(app: spot.app, frame: frame))
    }

    private func endRow() {
        looking?.invalidate(); looking = nil
        guard row != nil else { return }
        row?.end(); row = nil
        onCommandTab?(nil)
    }
}

/// Screens in the window server's way of counting: from the top left of the main display, down.
@MainActor
enum Screen {
    private static var top: CGFloat { NSScreen.screens.first?.frame.maxY ?? 0 }

    static func flip(_ rect: CGRect) -> CGRect { CGRect(x: rect.minX, y: top - rect.maxY, width: rect.width, height: rect.height) }
    static var pointer: CGPoint { let at = NSEvent.mouseLocation; return CGPoint(x: at.x, y: top - at.y) }

    static func with(_ point: CGPoint) -> CGRect {
        let all = NSScreen.screens.map { flip($0.frame) }
        return all.first { $0.contains(point) } ?? all.min { away($0, point) < away($1, point) } ?? .zero
    }

    private static func away(_ rect: CGRect, _ point: CGPoint) -> CGFloat { hypot(rect.midX - point.x, rect.midY - point.y) }
}
