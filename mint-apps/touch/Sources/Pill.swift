// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small pill that says what a slide does: a sign and a bar, low in the middle of the screen you work on. (At the top Mint's notch
// can hang down over it.)

import AppKit

@MainActor
final class Pill {
    private static let wide: CGFloat = 212, high: CGFloat = 44
    let panel = GlassPanel(level: .popUpMenu)
    private let icon = NSImageView(frame: NSRect(x: 14, y: 11, width: 24, height: 22))
    private let track = CALayer(), bar = CALayer()
    private let words = label("", size: 13, weight: .medium)
    private var off: DispatchWorkItem?
    private var sign = ""

    init() {
        panel.ignoresMouseEvents = true
        panel.glass.layer?.cornerRadius = Self.high / 2
        icon.contentTintColor = Look.ink
        for layer in [track, bar] {
            layer.cornerRadius = 3
            layer.frame = CGRect(x: 48, y: Self.high / 2 - 3, width: Self.wide - 48 - 20, height: 6)
            panel.glass.layer?.addSublayer(layer)
        }
        track.backgroundColor = NSColor.white.withAlphaComponent(0.2).cgColor
        bar.backgroundColor = Look.mint.cgColor
        panel.glass.addSubview(icon)
        panel.glass.addSubview(words)
    }

    private func put(_ symbol: String) {
        guard symbol != sign else { return }
        sign = symbol
        icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)?.withSymbolConfiguration(.init(pointSize: 15, weight: .semibold))
    }

    func level(_ symbol: String, _ value: Double) {
        put(symbol)
        (track.isHidden, bar.isHidden, words.isHidden) = (false, false, true)
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        bar.frame.size.width = max(value > 0 ? 6 : 0, track.frame.width * value)
        CATransaction.commit()
        show(Self.wide, 0.9)
    }

    func say(_ symbol: String, _ text: String, for seconds: Double = 1.2) {
        put(symbol)
        (track.isHidden, bar.isHidden, words.isHidden) = (true, true, false)
        words.stringValue = text
        words.sizeToFit()
        let width = min(420, ceil(words.frame.width))
        words.frame = NSRect(x: 46, y: (Self.high - words.frame.height) / 2, width: width, height: words.frame.height)
        show(46 + width + 20, seconds)
    }

    private func show(_ width: CGFloat, _ seconds: Double) {
        let screen = NSScreen.screens.first { NSMouseInRect(NSEvent.mouseLocation, $0.frame, false) } ?? NSScreen.main
        if let seen = screen?.visibleFrame {
            let frame = NSRect(x: (seen.midX - width / 2).rounded(), y: seen.minY + 56, width: width, height: Self.high)
            if !panel.isVisible || panel.frame != frame { panel.isVisible ? panel.setFrame(frame, display: true) : panel.show(frame) }
        }
        off?.cancel()
        let work = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.panel.hide() } }
        off = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }
    func hide() { off?.cancel(); panel.hide() }
}
