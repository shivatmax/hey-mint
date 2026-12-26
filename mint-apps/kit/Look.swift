// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint's look, for the panels of Mint apps: dark glass, soft corners, one green.

import AppKit

@MainActor
enum Look {
    nonisolated static let mint = NSColor(srgbRed: 0.24, green: 0.86, blue: 0.66, alpha: 1)
    nonisolated static let ink = NSColor.white.withAlphaComponent(0.95)
    nonisolated static let soft = NSColor.white.withAlphaComponent(0.6)
    static let corner: CGFloat = 18

    static var calm: Bool { NSWorkspace.shared.accessibilityDisplayShouldReduceMotion }

    /// Run `changes` on animator proxies; at once when the user asked macOS for less motion.
    static func move(_ seconds: Double, _ changes: () -> Void, then done: (@MainActor () -> Void)? = nil) {
        NSAnimationContext.runAnimationGroup({ context in
            context.duration = calm ? 0 : seconds
            context.timingFunction = CAMediaTimingFunction(controlPoints: 0.2, 0.9, 0.3, 1)
            context.allowsImplicitAnimation = true
            changes()
        }, completionHandler: { MainActor.assumeIsolated { done?() } })
    }
}

/// A floating panel that never takes the place of the app in front. `keys`: it can take the keyboard.
@MainActor
final class GlassPanel: NSPanel {
    private let takesKeys: Bool
    let glass = NSVisualEffectView()

    init(keys: Bool = false, level: NSWindow.Level = .popUpMenu) {
        takesKeys = keys
        super.init(contentRect: NSRect(x: 0, y: 0, width: 200, height: 120),
                   styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        self.level = level
        isOpaque = false
        backgroundColor = .clear
        hasShadow = true
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        animationBehavior = .none
        appearance = NSAppearance(named: .darkAqua)
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        glass.material = .hudWindow
        glass.blendingMode = .behindWindow
        glass.state = .active
        glass.wantsLayer = true
        glass.layer?.cornerRadius = Look.corner
        glass.layer?.cornerCurve = .continuous
        glass.layer?.masksToBounds = true
        glass.layer?.borderWidth = 1
        glass.layer?.borderColor = NSColor.white.withAlphaComponent(0.14).cgColor
        let shade = CALayer()                       // (over a white window the glass alone is too light to read on)
        shade.backgroundColor = NSColor.black.withAlphaComponent(0.42).cgColor
        shade.autoresizingMask = [.layerWidthSizable, .layerHeightSizable]
        shade.frame = glass.bounds
        glass.layer?.addSublayer(shade)
        contentView = glass
    }

    override var canBecomeKey: Bool { takesKeys }
    override var canBecomeMain: Bool { false }

    func show(_ frame: NSRect) {
        if isVisible, alphaValue > 0.5 {
            Look.move(0.16) { animator().setFrame(frame, display: true) }
            return
        }
        setFrame(frame, display: true)
        alphaValue = 0
        orderFrontRegardless()
        Look.move(0.12) { animator().alphaValue = 1 }
    }

    func hide() {
        guard isVisible else { return }
        alphaValue = 0
        orderOut(nil)
    }
}

@MainActor
func label(_ text: String, size: CGFloat, weight: NSFont.Weight = .regular, color: NSColor = Look.ink) -> NSTextField {
    let field = NSTextField(labelWithString: text)
    field.font = .systemFont(ofSize: size, weight: weight)
    field.textColor = color
    field.lineBreakMode = .byTruncatingTail
    return field
}
