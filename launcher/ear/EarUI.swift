// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
// What Mint looks like while only the Ear is running: the orb where it was (the picture Mint took of itself before unloading,
// breathing gently), and the ⌘J shortcut. Any of them brings Mint back.

import AppKit
import Carbon

final class EarUI: NSObject {
    var onOpen: ((String) -> Void)?                // "console", "settings"
    var onQuit: (() -> Void)?

    private var item: NSStatusItem?
    private var orb: NSPanel?
    private var orbHit: NSPanel?                   // the clickable spot on the orb (the picture lets clicks through)
    private var notch: NSPanel?                    // notch mode: a plain black notch, click to bring Mint back
    private var notchWanted = false
    private var notchView: OrbView?
    private var notchDot: CALayer?
    private var notchMicOff = false
    private var notchVoice = true                  // Settings ▸ General ▸ Voice
    private var hoverMonitor: Any?                 // pointer moves, only while the notch rests (see watchPointer)
    private var hoverWork: DispatchWorkItem?       // the dwell before a hover wakes Mint
    private var hoverWoken = false                 // Mint was asked for by this hover (until the pointer leaves)
    private var sign: NSPanel?                     // the little face beside the notch while Mint loads (no clicks)
    static let hoverDwell = 0.2                    // seconds the pointer rests on the notch before Mint is woken
    private var screenObserver: NSObjectProtocol?
    private var hotKey: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private let root: String

    init(root: String) {
        self.root = root
    }

    // --- menu bar ------------------------------------------------------------------

    func show(name: String, paused: Bool, shortcut: String, notchMode: Bool = false, voice: Bool = true) {
        // The menu bar icon is Mint Lite's (mint/ui/menubar.py), loaded or not; the Ear's own (syncItem) exists only while
        // Lite does not own one. The orb, the notch and the shortcut below are the Ear's while Mint is resting.
        _ = name
        if notchMode {
            hideOrb()
            clearSign()                       // a hover-started Mint that died before READY must not leave its face behind
            notchMicOff = paused
            notchVoice = voice
            showNotch()
            styleNotch()
        } else {
            notchWanted = false
            hideNotch()
            showOrb()
        }
        register(shortcut)
    }

    /// The Ear's small icon: shown only while no live Lite owns the menu bar icon (a Lite that is down or still starting),
    /// removed the moment one does. `wanted` is that check plus the user's menubar_icon setting (Controller.syncItem).
    func syncItem(wanted: Bool, name: String) {
        guard wanted else {
            if let item { NSStatusBar.system.removeStatusItem(item) }
            item = nil
            return
        }
        guard item == nil else { return }
        let made = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        made.button?.title = "○"
        made.button?.toolTip = name
        let menu = NSMenu()
        menu.autoenablesItems = false
        let state = NSMenuItem(title: "\(name) is starting…", action: nil, keyEquivalent: "")
        state.isEnabled = false
        menu.addItem(state)
        menu.addItem(.separator())
        let settings = NSMenuItem(title: "Settings", action: #selector(openSettings), keyEquivalent: ",")
        settings.target = self
        menu.addItem(settings)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "Quit Hey Mint", action: #selector(quit), keyEquivalent: "q")
        quit.target = self
        menu.addItem(quit)
        made.menu = menu
        item = made
    }

    func hide() {
        if let item { NSStatusBar.system.removeStatusItem(item) }
        item = nil
        hideOrb()
        notchWanted = false
        hideNotch()
        unregister()
    }

    private func hideOrb() {
        orb?.orderOut(nil)
        orb = nil
        orbHit?.orderOut(nil)
        orbHit = nil
    }

    @objc private func openConsole() { onOpen?("console") }
    @objc private func openSettings() { onOpen?("settings") }
    @objc private func quit() { onQuit?() }

    // --- the orb -------------------------------------------------------------------

    private func showOrb() {
        guard orb == nil else { return }
        let info = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: root + "/ear/orb.json")))) as? [String: Any]
        let size = CGFloat((info?["size"] as? NSNumber)?.doubleValue ?? 124)
        let diameter = CGFloat((info?["diameter"] as? NSNumber)?.doubleValue ?? 44)
        let screen = NSScreen.main?.visibleFrame ?? .zero
        var x = CGFloat((info?["x"] as? NSNumber)?.doubleValue ?? Double(screen.maxX - 70 - size / 2))
        var y = CGFloat((info?["y"] as? NSNumber)?.doubleValue ?? Double(screen.minY + 70 - size / 2))
        // Keep it on a screen that still exists (a display may have been unplugged).
        if !NSScreen.screens.contains(where: { $0.frame.insetBy(dx: -8, dy: -8).contains(NSPoint(x: x + size / 2, y: y + size / 2)) }) {
            x = screen.maxX - 70 - size / 2
            y = screen.minY + 70 - size / 2
        }
        let panel = NSPanel(contentRect: NSRect(x: x, y: y, width: size, height: size),
                            styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.sharingType = .none

        let view = OrbView(frame: NSRect(x: 0, y: 0, width: size, height: size))
        view.wantsLayer = true
        view.onClick = { [weak self] in self?.onOpen?("console") }
        let layer = CALayer()
        layer.frame = view.bounds
        if let image = NSImage(contentsOfFile: root + "/ear/orb.png") {
            layer.contents = image
            layer.contentsGravity = .resizeAspect
        } else {
            // No picture yet: a plain orb in the theme's spirit.
            let circle = CAGradientLayer()
            circle.type = .radial
            circle.colors = [NSColor(calibratedRed: 0.55, green: 0.95, blue: 0.80, alpha: 1).cgColor,
                             NSColor(calibratedRed: 0.10, green: 0.55, blue: 0.45, alpha: 1).cgColor]
            circle.startPoint = CGPoint(x: 0.5, y: 0.5)
            circle.endPoint = CGPoint(x: 1, y: 1)
            circle.frame = NSRect(x: (size - diameter) / 2, y: (size - diameter) / 2, width: diameter, height: diameter)
            circle.cornerRadius = diameter / 2
            layer.addSublayer(circle)
        }
        view.layer?.addSublayer(layer)
        // Asleep, the real orb breathes; so does this one (Core Animation, no CPU from us).
        let breathe = CABasicAnimation(keyPath: "opacity")
        breathe.fromValue = 1.0
        breathe.toValue = 0.78
        breathe.duration = 2.4
        breathe.autoreverses = true
        breathe.repeatCount = .infinity
        breathe.timingFunction = CAMediaTimingFunction(name: .easeInEaseOut)
        layer.add(breathe, forKey: "breathe")
        panel.contentView = view
        panel.orderFrontRegardless()
        orb = panel

        // Clickable only on the orb itself, as in Mint: elsewhere the window is air. A small panel of its own
        // over the orb takes the click (before Dec 2026 a 10-a-second timer moved the pointer test - all day,
        // for a picture).
        let spot = diameter * 1.2                  // about the old pointer test's circle (radius 0.75 x diameter)
        let hit = NSPanel(contentRect: NSRect(x: x + (size - spot) / 2, y: y + (size - spot) / 2, width: spot, height: spot),
                          styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        hit.level = .statusBar
        hit.isOpaque = false
        hit.backgroundColor = .clear
        hit.hasShadow = false
        hit.ignoresMouseEvents = false
        hit.hidesOnDeactivate = false
        hit.collectionBehavior = panel.collectionBehavior
        hit.sharingType = .none
        let target = OrbView(frame: NSRect(x: 0, y: 0, width: spot, height: spot))
        target.wantsLayer = true
        target.layer?.backgroundColor = NSColor(white: 0, alpha: 0.01).cgColor     // never click-through
        target.onClick = { [weak self] in self?.onOpen?("console") }
        hit.contentView = target
        hit.orderFrontRegardless()
        orbHit = hit
    }

    // --- notch mode ------------------------------------------------------------------

    /// The hover zone of the resting notch, in screen points: the same one the full Mint uses (mint/ui/notch.py
    /// near_zone): the camera row, half the notch plus one 32 pt wing to each side, and 4 pt under it. `cutout` is the
    /// gap between the screen's two top corner areas; the notch is that plus 4 pt of black.
    static func hoverZone(screenFrame: NSRect, cutoutMinX: CGFloat, cutoutMaxX: CGFloat, height: CGFloat) -> NSRect {
        let half = max(120, cutoutMaxX - cutoutMinX) / 2 + 2 + 32
        return NSRect(x: screenFrame.midX - half, y: screenFrame.maxY - height - 4, width: 2 * half, height: height + 4 + 2)
    }

    /// Should this look at the pointer start a dwell (true) or cancel one (false)? Pure, for checking: a dwell starts when
    /// the pointer is in the zone and Mint has not been asked for by this hover yet.
    static func startsDwell(inZone: Bool, woken: Bool, dwelling: Bool) -> Bool {
        inZone && !woken && !dwelling
    }

    /// Where the little face goes while Mint loads: a small black wing to the LEFT of the camera cutout, in the menu-bar
    /// strip (the cutout itself has no pixels, so anything inside it is invisible).
    static func signRect(screenFrame: NSRect, cutoutMinX: CGFloat, height: CGFloat, wing: CGFloat = 28) -> NSRect {
        NSRect(x: cutoutMinX - wing, y: screenFrame.maxY - height, width: wing, height: height)
    }

    /// Pointer moves, watched only while the notch rests: a global mouse-moved monitor needs no permission and the
    /// closure is one rectangle test (no timer). A pointer that rests in the zone for `hoverDwell` wakes Mint ("notch"),
    /// with a face beside the notch while it loads; passing through the menu bar does not.
    private func watchPointer(zone: NSRect, signFrame: NSRect, height: CGFloat) {
        stopWatching()
        let check: () -> Void = { [weak self] in
            guard let self, self.notch != nil else { return }
            let inside = zone.contains(NSEvent.mouseLocation)
            if !inside {
                self.hoverWork?.cancel()
                self.hoverWork = nil
                self.hoverWoken = false
                return
            }
            guard EarUI.startsDwell(inZone: inside, woken: self.hoverWoken, dwelling: self.hoverWork != nil) else { return }
            let work = DispatchWorkItem { [weak self] in
                guard let self else { return }
                self.hoverWork = nil
                guard self.notch != nil, !self.hoverWoken, zone.contains(NSEvent.mouseLocation) else { return }
                self.hoverWoken = true
                self.showSign(signFrame, height: height)
                self.onOpen?("notch")
            }
            self.hoverWork = work
            DispatchQueue.main.asyncAfter(deadline: .now() + EarUI.hoverDwell, execute: work)
        }
        // Only a real move starts a dwell: a pointer parked on the notch while Mint unloads must not reload it
        // (every idle period, forever). A hover that happened while it unloaded is Mint's to report (exit code 77).
        hoverMonitor = NSEvent.addGlobalMonitorForEvents(matching: .mouseMoved) { _ in check() }
    }

    /// Takes the loading face away and lets the next hover wake Mint again (Mint is not loading: it came up, or it died).
    func clearSign() {
        sign?.orderOut(nil)
        sign = nil
        hoverWork?.cancel()
        hoverWork = nil
        hoverWoken = false
    }

    private func stopWatching() {
        if let hoverMonitor { NSEvent.removeMonitor(hoverMonitor) }
        hoverMonitor = nil
        hoverWork?.cancel()
        hoverWork = nil
        hoverWoken = false
    }

    /// The feedback while Mint loads: a still mint face (a dim grey ring with a slash while the microphone is off - "Hey Mint"
    /// cannot hear you then) on a small black wing beside the notch. It takes no clicks; it goes with the Ear's notch when
    /// Mint's own is up (hideNotch). A still picture: no animation.
    private func showSign(_ frame: NSRect, height: CGFloat) {
        guard sign == nil else { return }
        let panel = NSPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.sharingType = .none
        let view = NSView(frame: NSRect(origin: .zero, size: frame.size))
        view.wantsLayer = true
        view.layer?.backgroundColor = NSColor.black.cgColor
        view.layer?.cornerRadius = min(8, height / 2)
        view.layer?.maskedCorners = [.layerMinXMinYCorner]           // rounded at the bottom left
        let size: CGFloat = 13
        let face = CALayer()
        face.frame = NSRect(x: (frame.width - size) / 2, y: (height - size) / 2, width: size, height: size)
        face.cornerRadius = size / 2
        if notchMicOff {
            let grey = NSColor(white: 0.6, alpha: 0.85).cgColor
            face.borderWidth = 1.3
            face.borderColor = grey
            let slash = CAShapeLayer()
            let line = CGMutablePath()
            line.move(to: CGPoint(x: size * 0.2, y: size * 0.82))
            line.addLine(to: CGPoint(x: size * 0.82, y: size * 0.2))
            slash.path = line
            slash.lineWidth = 1.4
            slash.lineCap = .round
            slash.fillColor = nil
            slash.strokeColor = grey
            face.addSublayer(slash)
        } else {
            face.backgroundColor = NSColor(srgbRed: 0.24, green: 0.86, blue: 0.62, alpha: 1).cgColor
            for dx: CGFloat in [-2.8, 2.8] {
                let eye = CALayer()
                eye.bounds = NSRect(x: 0, y: 0, width: 2.2, height: 3.4)
                eye.cornerRadius = 1.1
                eye.position = CGPoint(x: size / 2 + dx, y: size / 2 + 0.8)
                eye.backgroundColor = NSColor(white: 0.04, alpha: 1).cgColor
                face.addSublayer(eye)
            }
        }
        view.layer?.addSublayer(face)
        panel.contentView = view
        panel.orderFrontRegardless()
        sign = panel
    }

    /// Notch mode, unloaded: no orb (Mint lives in the notch). Over a real camera notch, a black shape exactly its
    /// size that brings Mint (and its notch) back on a click, and on a hover: the pointer resting in the notch's hover
    /// zone (see watchPointer) wakes Mint, with a small face beside the notch while it loads. Nothing is drawn while
    /// it rests (the camera notch is a hole: only the strip beside it has pixels). A screen without a notch gets nothing:
    /// a panel there would sit on the menu bar and take its clicks; the wake word, the menu-bar glyph and the
    /// shortcut bring Mint back as with the orb. No timer: Core Animation draws it once; it is placed again when
    /// the displays change.
    private func showNotch() {
        if screenObserver == nil {
            screenObserver = NotificationCenter.default.addObserver(
                forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
                guard let self, self.notch != nil || self.notchWanted else { return }
                self.hideNotch()
                self.showNotch()
            }
        }
        notchWanted = true
        guard notch == nil else { return }
        guard let screen = NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 }),
              let left = screen.auxiliaryTopLeftArea, let right = screen.auxiliaryTopRightArea else { return }
        let frame = screen.frame
        let width = max(120, right.minX - left.maxX)
        let height = screen.safeAreaInsets.top
        let rect = NSRect(x: frame.midX - width / 2, y: frame.maxY - height, width: width, height: height)
        let zone = EarUI.hoverZone(screenFrame: frame, cutoutMinX: left.maxX, cutoutMaxX: right.minX, height: height)
        let signFrame = EarUI.signRect(screenFrame: frame, cutoutMinX: rect.minX, height: height)
        let panel = NSPanel(contentRect: rect, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.level = .statusBar
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.ignoresMouseEvents = false
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.sharingType = .none
        let view = OrbView(frame: NSRect(origin: .zero, size: rect.size))
        view.wantsLayer = true
        view.layer?.backgroundColor = NSColor.black.cgColor
        view.layer?.cornerRadius = min(10, height / 2)
        view.layer?.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]     // rounded at the bottom
        view.onClick = { [weak self] in self?.onOpen?("notch") }
        let dot = CALayer()
        let size: CGFloat = 6
        dot.frame = NSRect(x: (rect.width - size) / 2, y: 5, width: size, height: size)
        dot.cornerRadius = size / 2
        view.layer?.addSublayer(dot)
        notchView = view
        notchDot = dot
        panel.contentView = view
        panel.orderFrontRegardless()
        notch = panel
        styleNotch()
        watchPointer(zone: zone, signFrame: signFrame, height: height)
    }

    /// The look of the resting notch: a glowing mint dot, or (microphone off) a dim grey ring, and the tooltip to match.
    private func styleNotch() {
        guard let view = notchView, let dot = notchDot else { return }
        if notchMicOff {
            dot.backgroundColor = NSColor.clear.cgColor
            dot.borderWidth = 1.2
            dot.borderColor = NSColor(white: 0.6, alpha: 0.75).cgColor
            dot.shadowOpacity = 0
            view.toolTip = "Microphone off - Hey Mint can't hear you. Click to bring Mint back"
        } else {
            let mint = NSColor(srgbRed: 0.24, green: 0.86, blue: 0.62, alpha: 1)
            dot.backgroundColor = mint.withAlphaComponent(0.85).cgColor
            dot.borderWidth = 0
            dot.shadowColor = mint.cgColor
            dot.shadowOpacity = 0.9
            dot.shadowRadius = 4
            dot.shadowOffset = .zero
            view.toolTip = "Mint is resting - click to bring it back" + (notchVoice ? ", or say 'Hey Mint'" : "")
        }
    }

    private func hideNotch() {
        stopWatching()
        sign?.orderOut(nil)
        sign = nil
        notch?.orderOut(nil)
        notch = nil
        notchView = nil
        notchDot = nil
    }

    // --- ⌘J ------------------------------------------------------------------------

    static let keys: [String: UInt32] = [
        "return": 36, "enter": 36, "tab": 48, "space": 49, "escape": 53, "esc": 53,
        "a": 0, "b": 11, "c": 8, "d": 2, "e": 14, "f": 3, "g": 5, "h": 4, "i": 34, "j": 38, "k": 40, "l": 37,
        "m": 46, "n": 45, "o": 31, "p": 35, "q": 12, "r": 15, "s": 1, "t": 17, "u": 32, "v": 9, "w": 13, "x": 7,
        "y": 16, "z": 6, "0": 29, "1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25,
        "comma": 43, "period": 47, "slash": 44, "minus": 27, "equal": 24, "grave": 50,
        "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
        "f11": 103, "f12": 111,
    ]

    static func parse(_ shortcut: String) -> (code: UInt32, mask: UInt32, char: String, flags: NSEvent.ModifierFlags)? {
        let parts = shortcut.lowercased().replacingOccurrences(of: "-", with: "+").split(separator: "+")
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        guard let key = parts.last, let code = keys[key] else { return nil }
        var mask: UInt32 = 0
        var flags: NSEvent.ModifierFlags = []
        for modifier in parts.dropLast() {
            switch modifier {
            case "cmd", "command", "⌘": mask |= UInt32(cmdKey); flags.insert(.command)
            case "shift", "⇧": mask |= UInt32(shiftKey); flags.insert(.shift)
            case "option", "opt", "alt", "⌥": mask |= UInt32(optionKey); flags.insert(.option)
            case "ctrl", "control", "⌃": mask |= UInt32(controlKey); flags.insert(.control)
            default: return nil
            }
        }
        return (code, mask, key.count == 1 ? key : "", flags)
    }

    private func register(_ shortcut: String) {
        unregister()
        guard let parsed = EarUI.parse(shortcut) else { return }
        if handler == nil {
            var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
            let me = Unmanaged.passUnretained(self).toOpaque()
            InstallEventHandler(GetApplicationEventTarget(), { _, event, data in
                // Only our own ⌘J: the watchdog's ⌃⌥⌘M goes through the same event (Watchdog.swift).
                var id = EventHotKeyID()
                let got = GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                                            nil, MemoryLayout<EventHotKeyID>.size, nil, &id)
                guard got == noErr, id.signature == OSType(0x4D45_4152), let data else { return OSStatus(eventNotHandledErr) }
                let ui = Unmanaged<EarUI>.fromOpaque(data).takeUnretainedValue()
                DispatchQueue.main.async { ui.onOpen?("console") }
                return noErr
            }, 1, &spec, me, &handler)
        }
        let id = EventHotKeyID(signature: OSType(0x4D45_4152), id: 1)       // 'MEAR'
        let status = RegisterEventHotKey(parsed.code, parsed.mask, id, GetApplicationEventTarget(), 0, &hotKey)
        if status != noErr { Log.write("[ear] shortcut \(shortcut) unavailable (\(status))") }
    }

    /// Before Mint starts: it registers the same shortcut itself.
    func unregister() {
        if let hotKey { UnregisterEventHotKey(hotKey) }
        hotKey = nil
    }
}

final class OrbView: NSView {
    var onClick: (() -> Void)?
    override func mouseDown(with event: NSEvent) { onClick?() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}
