// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The half that can be seen (this program with --window). It ends when the window is closed and nothing is being stopped any more.

import AppKit
import SwiftUI

/// ⌘X ⌘C ⌘V ⌘A ⌘Z and ⌘W, which come from a menu bar that this app doesn't have.
private final class Pane: NSWindow {
    override func performKeyEquivalent(with event: NSEvent) -> Bool {
        let held = event.modifierFlags.intersection([.command, .shift, .option, .control]), key = event.charactersIgnoringModifiers?.lowercased() ?? ""
        if held == .command, key == "w" { performClose(nil); return true }
        if firstResponder is NSText {
            let edits: [String: Selector] = ["x": #selector(NSText.cut(_:)), "c": #selector(NSText.copy(_:)), "v": #selector(NSText.paste(_:)), "a": #selector(NSText.selectAll(_:)), "z": Selector(("undo:"))]
            if held == .command, let edit = edits[key], NSApp.sendAction(edit, to: nil, from: self) { return true }
        }
        return super.performKeyEquivalent(with: event)
    }
}
private final class Holder<V: View>: NSHostingView<V> { override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true } }

@MainActor
final class Studio: NSObject, MintApp, NSWindowDelegate {
    private var mint: Mint!, heard = 0, window: NSWindow?, left = Date.distantPast
    private let model = Model()

    func start(_ mint: Mint) {
        self.mint = mint
        model.take(mint.settings)
        model.free = { [weak self] in self?.settle() }
    }
    func changed(_ settings: Settings) {
        model.take(settings)
        window?.appearance = model.appearance
        window?.backgroundColor = Tone.back
    }
    func stop() { model.end() }

    func run(_ command: String, keys: String) {
        heard += 1
        let parts = command.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
        switch parts[0] {
        case "ports": show(.ports)
        case "docker": show(.docker)
        case "vms": show(.machines)
        case "port" where parts.count > 1: show(.ports); model.query = parts[1]
        case "bar" where parts.count > 2:                                      // its sign in the menu bar: open, and closed again
            if let window, window.isVisible, window.isKeyWindow || Date().timeIntervalSince(left) < 0.5 { return window.performClose(nil) }
            let isNew = window == nil
            show(model.page)
            if isNew, let x = Double(parts[1]), let y = Double(parts[2]) { place(under: NSPoint(x: x, y: y)) }
        default: show(model.page)
        }
    }

    private func show(_ page: Model.Page) {
        if window == nil {
            let made = Pane(contentRect: NSRect(x: 0, y: 0, width: 900, height: 580), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: true)
            (made.title, made.titleVisibility, made.titlebarAppearsTransparent) = ("Mint Ports", .hidden, true)
            (made.appearance, made.backgroundColor) = (model.appearance, Tone.back)
            (made.isReleasedWhenClosed, made.isMovableByWindowBackground, made.delegate) = (false, true, self)
            made.contentView = Holder(rootView: Everything(model: model))
            made.contentMinSize = NSSize(width: 820, height: 420)
            made.center()
            window = made
        }
        if model.page != page { model.query = "" }
        (model.page, model.isAdding) = (page, false)
        model.begin()
        NSApp.activate(ignoringOtherApps: true)
        if window?.isMiniaturized == true { window?.deminiaturize(nil) }
        window?.makeKeyAndOrderFront(nil)
    }
    private func place(under point: NSPoint) {
        guard let window, let screen = NSScreen.screens.first(where: { NSMouseInRect(NSPoint(x: point.x, y: point.y - 2), $0.frame, false) }) else { return }
        let size = window.frame.size, room = screen.visibleFrame
        window.setFrameOrigin(NSPoint(x: min(max(room.minX + 8, point.x - size.width / 2), room.maxX - size.width - 8), y: room.maxY - size.height - 6))
    }
    func windowDidResignKey(_ notification: Notification) { left = Date() }
    func windowDidChangeOcclusionState(_ notification: Notification) {
        guard let window else { return }
        if window.occlusionState.contains(.visible) { model.begin() } else { model.rest() }
    }
    func windowWillClose(_ notification: Notification) {
        model.end()
        window?.contentView = nil
        window = nil
        settle()
    }
    /// Nothing to see and nothing to do: the keeper lets it end, unless it has just asked for something else.
    private func settle() { if window == nil, model.busy == 0 { mint.log("bye \(heard)") } }
}
