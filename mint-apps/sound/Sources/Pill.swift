// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What a key did, for a moment near the top of the screen: the app's picture, a bar and a number.

import AppKit

@MainActor
final class Pill {
    private static let high: CGFloat = 46, wide: CGFloat = 250
    private let panel = GlassPanel(level: .statusBar)
    private let icon = NSImageView(frame: NSRect(x: 12, y: 10, width: 26, height: 26))
    private let track = CALayer(), bar = CALayer(), over = CALayer()
    private let words = label("", size: 13, weight: .medium), number = label("", size: 12, color: Look.soft)
    private var off: DispatchWorkItem?

    init() {
        panel.ignoresMouseEvents = true
        panel.glass.layer?.cornerRadius = Pill.high / 2
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.contentTintColor = Look.ink
        track.backgroundColor = NSColor.white.withAlphaComponent(0.2).cgColor
        over.backgroundColor = NSColor(srgbRed: 1, green: 0.72, blue: 0.36, alpha: 1).cgColor
        for layer in [track, bar, over] { layer.cornerRadius = 3; panel.glass.layer?.addSublayer(layer) }
        number.alignment = .right
        number.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
        for view in [icon, words, number] as [NSView] { panel.glass.addSubview(view) }
    }

    func level(_ picture: NSImage?, _ want: Want, of who: String) {
        let from: CGFloat = 50, wide = Pill.wide - from - 66, one = wide / CGFloat(Loudness.most), level = CGFloat(want.level)
        icon.image = picture
        words.isHidden = true
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        for layer in [track, bar, over] { layer.isHidden = false }
        bar.backgroundColor = (want.muted ? NSColor.white.withAlphaComponent(0.35) : Look.mint).cgColor
        track.frame = NSRect(x: from, y: Pill.high / 2 - 3, width: wide, height: 6)
        bar.frame = NSRect(x: from, y: Pill.high / 2 - 3, width: min(level, 1) * one, height: 6)
        over.frame = NSRect(x: from + one, y: Pill.high / 2 - 3, width: max(0, level - 1) * one, height: 6)
        over.isHidden = level <= 1 || want.muted
        CATransaction.commit()
        number.isHidden = false
        number.stringValue = want.muted ? "Silent" : "\(want.percent) %"
        number.frame = NSRect(x: Pill.wide - 66, y: (Pill.high - 15) / 2, width: 50, height: 15)
        show(Pill.wide, 1.0)
        tell(who + ": " + number.stringValue)
    }

    func say(_ symbol: String, _ text: String) {
        icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 15, weight: .semibold))
        for layer in [track, bar, over] { layer.isHidden = true }
        number.isHidden = true
        words.isHidden = false
        words.stringValue = text
        let size = words.cell?.cellSize ?? .zero, wide = min(420, ceil(size.width))
        words.frame = NSRect(x: 48, y: (Pill.high - size.height) / 2, width: wide, height: size.height)
        show(48 + wide + 22, 1.8)
        tell(text)
    }
    private func tell(_ text: String) {
        NSAccessibility.post(element: NSApp as Any, notification: .announcementRequested, userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.medium.rawValue])
    }

    private func show(_ width: CGFloat, _ seconds: Double) {
        let screen = NSScreen.screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) } ?? NSScreen.main
        if let seen = screen?.visibleFrame {
            let frame = NSRect(x: (seen.midX - width / 2).rounded(), y: seen.maxY - Pill.high - 14, width: width, height: Pill.high)
            if !panel.isVisible { panel.show(frame) } else if panel.frame != frame { panel.setFrame(frame, display: true) }
        }
        off?.cancel()
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.panel.hide() } }
        off = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }
    func hide() { off?.cancel(); panel.hide() }
}
