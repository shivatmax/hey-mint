// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The half that can be seen (this program with --window): the window, and the small panel for quick things. It ends when both are
// closed and nothing is being moved any more.

import AppKit
import Combine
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
/// Its buttons work with the first click, though the app in front stays in front.
private final class Host<V: View>: NSHostingView<V> { override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true } }

@MainActor
final class Studio: NSObject, MintApp, NSWindowDelegate {
    private var mint: Mint!, model: Model!, heard = 0
    private var window: NSWindow?, panel: GlassPanel?, quick: Quick?, away: DispatchWorkItem?, waiting: [(kind: Quick.Kind, bundle: String, name: String)] = []

    func start(_ mint: Mint) {
        Disk.leaveCloudAlone()
        self.mint = mint
        model = Model(folder: mint.data)
        model.take(mint.settings)
        model.mine = { mint.log("mine " + $0) }
        model.free = { [weak self] in self?.settle() }
    }
    func changed(_ settings: Settings) {
        model.take(settings)
        window?.appearance = model.appearance
        window?.backgroundColor = Tone.back
    }

    func stop() { model.bin.halt() }

    func run(_ command: String, keys: String) {
        heard += 1
        let parts = command.split(separator: "|", omittingEmptySubsequences: false).map(String.init)
        switch parts[0] {
        case "scan": show(.clean); if ![.found, .looking, .cleaning].contains(model.clean.stage) { model.clean.look() }
        case "storage": show(.storage)
        case "back": show(.trash)
        case "apps": show(.apps)
        case "memory": show(.memory)
        case "quick", "free", "low": small(Quick.Kind(rawValue: parts[0]) ?? .quick)
        case "uninstall" where parts.count > 1:
            show(.apps)
            model.apps.review(at: command.dropFirst(10).split(separator: "\0").map(String.init))
        case "gone" where parts.count > 2: small(.gone, bundle: parts[1], name: parts[2...].joined(separator: "|"))
        default: show(window == nil ? .home : model.page)
        }
    }

    // --- the window

    func show(_ page: Model.Page) {
        later()
        hide()
        if window == nil {
            let made = Pane(contentRect: NSRect(x: 0, y: 0, width: 900, height: 620), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: true)
            (made.title, made.titleVisibility, made.titlebarAppearsTransparent) = ("Mint Clean", .hidden, true)
            (made.appearance, made.backgroundColor) = (model.appearance, Tone.back)
            (made.isReleasedWhenClosed, made.isMovableByWindowBackground, made.delegate) = (false, true, self)
            made.contentView = Host(rootView: Everything(model: model))
            made.contentMinSize = NSSize(width: 820, height: 560)
            made.center()
            window = made
        }
        model.page = page
        model.opened()
        NSApp.activate(ignoringOtherApps: true)
        if window?.isMiniaturized == true { window?.deminiaturize(nil) }
        window?.makeKeyAndOrderFront(nil)
        settle()
    }
    func windowDidBecomeKey(_ notification: Notification) { model.look() }
    func windowWillClose(_ notification: Notification) {
        model.clean.stop(ifLooking: true)
        model.storage.stop(ifLooking: true)
        window?.contentView = nil
        window = nil
        settle()
    }

    // --- the small panel

    private func small(_ kind: Quick.Kind, bundle: String = "", name: String = "") {
        if let old = quick {
            if kind == .gone || kind == .low { return waiting.append((kind, bundle, name)) }           // (what comes by itself waits its turn)
            let looks = [.looking, .cleaning].contains(old.clean.stage) || old.clean.stage == .found && old.clean.size > 0
            if kind == .quick, old.kind == .quick, looks { return leave(after: 90) }                    // (the shortcut again)
            later()
            old.clean.stop(ifLooking: true)
        }
        away?.cancel()
        let quick = Quick(kind, name: name, model: model)
        quick.close = { [weak self, weak quick] in if self?.quick === quick { self?.hide(); self?.settle() } }
        quick.more = { [weak self] page in self?.quick = nil; self?.show(page) }
        quick.later = { [weak self, weak quick] seconds in if self?.quick === quick { self?.leave(after: seconds) } }
        self.quick = quick
        guard kind == .gone else { quick.start(); return put(quick) }
        quick.start(bundle: bundle) { [weak self] size in
            guard let self, self.quick === quick else { return }
            if size > 1_000_000 { self.put(quick) } else { self.quick = nil; self.settle() }
        }
    }
    /// Something else shows: an offer that nobody answered comes again.
    private func later() {
        if let old = quick, old.kind == .gone, old.apps.stage != .going, old.done.isEmpty { waiting.insert((.gone, old.bundle, old.name), at: 0) }
    }
    private func put(_ quick: Quick) {
        let panel = panel ?? GlassPanel()
        self.panel = panel
        panel.glass.subviews.forEach { $0.removeFromSuperview() }
        let host = Host(rootView: QuickView(quick: quick, model: model, clean: quick.clean, eaters: model.eaters, apps: quick.apps, sized: { [weak self] in self?.fit($0) }))
        host.translatesAutoresizingMaskIntoConstraints = true
        panel.glass.addSubview(host)
        host.frame = NSRect(origin: .zero, size: host.fittingSize)
        fit(host.fittingSize)
        leave(after: 90)
    }
    private func fit(_ size: CGSize) {
        guard let panel, size.width > 40, size.height > 40 else { return }
        let mouse = NSEvent.mouseLocation
        guard let screen = (panel.isVisible ? panel.screen : nil) ?? NSScreen.screens.first(where: { $0.frame.contains(mouse) }) ?? NSScreen.main else { return }
        panel.glass.subviews.first?.frame = NSRect(origin: .zero, size: size)
        panel.show(NSRect(x: screen.frame.midX - size.width / 2, y: screen.visibleFrame.maxY - size.height - 12, width: size.width, height: size.height))
    }
    private func leave(after seconds: Double) {
        away?.cancel()
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated {
            guard let self, let panel = self.panel, panel.isVisible else { return }
            // (nobody at the Mac has read it yet)
            let idle = CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: CGEventType(rawValue: ~0)!)
            if panel.frame.contains(NSEvent.mouseLocation) || self.model.busy > 0 { self.leave(after: 3) } else if idle > 60 { self.leave(after: 20) } else { self.hide(); self.settle() }
        } }
        away = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }
    private func hide() {
        away?.cancel()
        panel?.hide()
        panel?.glass.subviews.forEach { $0.removeFromSuperview() }
        quick?.clean.stop(ifLooking: true)
        model.clean.refresh()
        (panel, quick) = (nil, nil)
    }

    /// Nothing to see and nothing to do: the keeper lets it end, unless it has just asked for something else.
    private func settle() {
        if quick == nil, !waiting.isEmpty {
            let next = waiting.removeFirst()
            return small(next.kind, bundle: next.bundle, name: next.name)
        }
        guard window == nil, quick == nil, model.busy == 0 else { return }
        mint.log("bye \(heard)")
    }
}
