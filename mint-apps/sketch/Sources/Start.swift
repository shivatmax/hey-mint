// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window for when nothing was copied: drop something, take a picture of the screen, or pick one of the last screenshots.

import AppKit
import UniformTypeIdentifiers

@MainActor
final class Start: NSObject, NSWindowDelegate {
    private unowned let studio: Studio
    var target: NSRunningApplication?
    let window = Pane.make(NSSize(width: 560, height: 420), title: "Mint Sketch")
    private let root = Flat(), folder = Found.folder()
    private var words: String?, source: DispatchSourceFileSystemObject?, known: Set<String> = [], due = false

    init(_ studio: Studio, target: NSRunningApplication?) {
        (self.studio, self.target) = (studio, target)
        super.init()
        window.styleMask.remove(.resizable)
        window.delegate = self
        window.contentView = root
        window.onDrop = { [weak self] in self?.open($0) }
        window.onKey = { [weak self] event in
            guard let self else { return false }
            let held = event.modifierFlags.intersection([.command, .shift, .option, .control]), letter = event.charactersIgnoringModifiers?.lowercased() ?? ""
            if held == .command, letter == "o" { self.pick(); return true }
            if held == .command, letter == "v" { self.paste(); return true }
            if held.isEmpty, event.keyCode == 53 { self.window.close(); return true }
            return false
        }
        watch()
    }

    func show(_ words: String?) {
        self.words = words
        draw()
        guard !Studio.unseen else { return }
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
    }
    private func open(_ found: [Found]) { studio.open(found, target: target) }

    func draw() {
        root.subviews.forEach { $0.removeFromSuperview() }
        let wide = root.bounds.width
        func middle(_ view: NSView, _ y: CGFloat) {
            view.setFrameOrigin(NSPoint(x: ((wide - view.frame.width) / 2).rounded(), y: y))
            root.addSubview(view)
        }
        let icon = NSImageView(frame: NSRect(x: 0, y: 0, width: 60, height: 50))
        icon.image = NSImage(systemSymbolName: "pencil.and.scribble", accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 34, weight: .medium))
        icon.contentTintColor = Look.green
        middle(icon, 48)
        let title = label("Drop a picture or video here", size: 20, weight: .semibold)
        title.sizeToFit()
        middle(title, 106)
        let line = label(words ?? "Next time copy a picture, or take a screenshot, and press the shortcut: it opens right away.", size: 13, color: Look.soft)
        line.alignment = .center
        line.maximumNumberOfLines = 3
        line.lineBreakMode = .byWordWrapping
        line.setFrameSize(NSSize(width: 440, height: ceil(line.sizeThatFits(NSSize(width: 440, height: 200)).height)))
        middle(line, 138)
        let keys = [Key.make("Take a picture", symbol: "camera.viewfinder", .main, hint: "A part of the screen, or a window") { [weak self] in self?.snap() },
                    Key.make("Open…", hint: "Pick a file (⌘O)") { [weak self] in self?.pick() }, Key.make("Paste", hint: "What was copied (⌘V)") { [weak self] in self?.paste() }]
        let row = Flat(frame: NSRect(x: 0, y: 0, width: keys.reduce(CGFloat(-10)) { $0 + $1.frame.width + 10 }, height: 32))
        row.row(keys, x: 0, gap: 10)
        middle(row, line.frame.maxY + 18)
        let shots = Found.shots(folder, most: 4).map(\.found), high: CGFloat = shots.isEmpty ? 270 : 400
        if window.contentLayoutRect.height > 0, abs(root.bounds.height - high) > 1 { window.setContentSize(NSSize(width: wide, height: high)) }
        known = Set(Found.shots(folder, most: 1, within: 600).map(\.found.key))
        guard !shots.isEmpty else { return }
        let head = label("Your last screenshots", size: 12, weight: .medium, color: Look.soft)
        head.sizeToFit()
        middle(head, 262)
        let cards = shots.map { found in Card.make(found) { [weak self] in self?.open([found]) } }
        let line2 = Flat(frame: NSRect(x: 0, y: 0, width: cards.reduce(CGFloat(-12)) { $0 + $1.frame.width + 12 }, height: 100))
        line2.row(cards, x: 0, gap: 12)
        middle(line2, 288)
    }

    /// This window goes first, so that it isn't in the picture.
    private func snap() {
        studio.snap(target)
        window.close()
    }
    private func pick() {
        let ask = NSOpenPanel()
        ask.allowedContentTypes = (Found.pictures.sorted() + Found.videos.sorted()).compactMap { UTType(filenameExtension: $0) }
        ask.allowsMultipleSelection = true
        ask.beginSheetModal(for: window) { [weak self] answer in MainActor.assumeIsolated { if answer == .OK { self?.open(ask.urls.compactMap { Found($0) }) } } }
    }
    private func paste() {
        if let found = Found.copied() { open([found]) } else { show("There is no picture or video on the clipboard.") }
    }

    /// macOS saves a screenshot only when its small preview in the corner is gone. If one comes while this window waits, it is meant.
    private func watch() {
        let file = Darwin.open(folder, O_EVTONLY)
        guard file >= 0 else { return }
        let source = DispatchSource.makeFileSystemObjectSource(fileDescriptor: file, eventMask: [.write], queue: .main)
        source.setEventHandler { [weak self] in
            MainActor.assumeIsolated {
                guard let self, !self.due else { return }
                self.due = true
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in
                    MainActor.assumeIsolated {
                        guard let self, self.source != nil else { return }
                        self.due = false
                        if let new = Found.shots(self.folder, most: 1, within: 20).first?.found, !self.known.contains(new.key) { self.open([new]) }
                    }
                }
            }
        }
        source.setCancelHandler { close(file) }
        self.source = source
        source.resume()
    }

    func windowWillClose(_ notification: Notification) {
        source?.cancel()
        source = nil
        studio.startClosed()
    }
}

/// A screenshot, small.
@MainActor
final class Card: NSButton {
    private var job: () -> Void = {}
    static func make(_ found: Found, _ job: @escaping () -> Void) -> Card {
        let card = Card(title: "", target: nil, action: #selector(go))
        (card.target, card.job) = (card, job)
        card.setFrameSize(NSSize(width: 118, height: 84))
        card.isBordered = false
        card.wantsLayer = true
        card.layer?.cornerRadius = 10
        card.layer?.masksToBounds = true
        card.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.07).cgColor
        card.layer?.contentsGravity = .resizeAspectFill
        card.toolTip = found.name
        card.setAccessibilityLabel(found.name)
        guard case .file(let url) = found.what else { return card }
        Task { @MainActor [weak card] in
            let image: CGImage?
            if Found.isVideo(url) { image = try? await Clip.open(url).strip(1, high: 168).first }
            else {
                image = await Task.detached {
                    let how: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: 300]
                    return CGImageSourceCreateWithURL(url as CFURL, nil).flatMap { CGImageSourceCreateThumbnailAtIndex($0, 0, how as CFDictionary) }
                }.value
            }
            card?.layer?.contents = image
        }
        return card
    }
    @objc private func go() { job() }
}
