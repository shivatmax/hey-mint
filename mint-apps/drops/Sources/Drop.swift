// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The drop: it hangs where the user put it, as long as Shelf.due says so.

import AppKit

/// Where the drop hangs: parts of the screen, so that it fits every screen.
struct Place: Codable, Equatable {
    var x = 0.5, y = 1.0                          // the middle of the top

    @MainActor func frame(_ size: NSSize, on screen: NSScreen) -> NSRect {
        let room = Place.room(screen)
        return NSRect(x: (room.minX + (room.width - size.width) * x).rounded(), y: (room.minY + (room.height - size.height) * y).rounded(), width: size.width, height: size.height)
    }

    @MainActor init(_ frame: NSRect, on screen: NSScreen) {
        let room = Place.room(screen)
        x = min(1, max(0, (frame.minX - room.minX) / max(1, room.width - frame.width)))
        y = min(1, max(0, (frame.minY - room.minY) / max(1, room.height - frame.height)))
        if y > 0.97 { y = 1 }                     // (back to the edge)
    }
    init() {}

    /// Without the menu bar, the Dock and the camera.
    @MainActor static func room(_ screen: NSScreen) -> NSRect {
        var room = screen.visibleFrame
        room.size.height = min(room.maxY, screen.frame.maxY - screen.safeAreaInsets.top) - room.minY
        return room
    }

    @MainActor static var screen: NSScreen? {
        let pointer = NSEvent.mouseLocation
        return NSScreen.screens.first { NSMouseInRect(pointer, $0.frame, false) } ?? NSScreen.main
    }
}

@MainActor
final class Drop {
    var onClick: (() -> Void)?, onForget: (() -> Void)?, onSettings: (() -> Void)?
    static let size = NSSize(width: 44, height: 50)
    let view = DropView(frame: NSRect(origin: .zero, size: Drop.size))
    private var panel: NSPanel?, dim = 0
    private let saved: URL
    private(set) var place = Place()

    init(_ folder: URL) {
        saved = folder.appendingPathComponent("place.json")
        if let data = try? Data(contentsOf: saved), let place = try? JSONDecoder().decode(Place.self, from: data), (0...1).contains(place.x), (0...1).contains(place.y) { self.place = place }
        view.onClick = { [weak self] in self?.onClick?() }
        view.onHover = { [weak self] over in over ? self?.wake() : self?.rest() }
        view.onDragged = { [weak self] in self?.dragged() }
        view.onMenu = { [weak self] in self?.menu() }
    }

    var frame: NSRect? { panel?.isVisible == true ? panel?.frame : nil }

    /// `new`: something was copied just now.
    func show(_ count: Int, new: Bool) {
        view.count = count
        let first = panel?.isVisible != true
        let panel = self.panel ?? make()
        self.panel = panel
        if new || first, !view.isHeld, let screen = Place.screen { panel.setFrame(place.frame(Drop.size, on: screen), display: true) }
        panel.orderFrontRegardless()
        if new || first { view.fall(first); wake(); rest() }
    }

    func hide() {
        dim += 1
        panel?.orderOut(nil)
    }

    private func make() -> NSPanel {
        let panel = NSPanel(contentRect: NSRect(origin: .zero, size: Drop.size), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
        panel.level = .popUpMenu
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.animationBehavior = .none
        panel.sharingType = .none                       // not in screenshots
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        panel.contentView = view
        return panel
    }

    private func wake() {
        dim += 1
        panel?.alphaValue = 1
    }

    /// After a moment it is less in the way.
    private func rest() {
        dim += 1
        let now = dim
        DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [weak self] in
            MainActor.assumeIsolated {
                guard let self, self.dim == now, let panel = self.panel else { return }
                Look.move(0.6) { panel.animator().alphaValue = 0.55 }
            }
        }
    }

    private func dragged() {
        guard let panel, let screen = NSScreen.screens.first(where: { NSMouseInRect(NSPoint(x: panel.frame.midX, y: panel.frame.midY), $0.frame, false) }) ?? Place.screen else { return }
        place = Place(panel.frame, on: screen)
        Look.move(0.2) { panel.animator().setFrame(place.frame(Drop.size, on: screen), display: true) }
        try? JSONEncoder().encode(place).write(to: saved, options: .atomic)
    }

    private func menu() -> NSMenu {
        let menu = NSMenu()
        for (title, act) in [("Show What You Copied", onClick), ("Forget It All Now", onForget), ("Mint Drops Settings", onSettings)] {
            menu.addItem(Choice(title) { act?() })
        }
        return menu
    }

    private final class Choice: NSMenuItem {
        private let act: () -> Void
        init(_ title: String, _ act: @escaping () -> Void) {
            self.act = act
            super.init(title: title, action: #selector(go), keyEquivalent: "")
            target = self
        }
        required init(coder: NSCoder) { fatalError() }
        @objc private func go() { act() }
    }
}

@MainActor
final class DropView: NSView {
    var onClick: (() -> Void)?, onHover: ((Bool) -> Void)?, onDragged: (() -> Void)?, onMenu: (() -> NSMenu?)?
    var count = 0 { didSet { if count != oldValue { paint() } } }
    private let body = CALayer(), shape = CAShapeLayer(), colours = CAGradientLayer(), shine = CALayer(), number = CATextLayer()
    private var grip: NSPoint?, moved = false
    var isHeld: Bool { grip != nil }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        let box = CGRect(x: (frame.width - 26) / 2, y: frame.height - 34, width: 26, height: 33)
        body.frame = box
        body.anchorPoint = CGPoint(x: 0.5, y: 1)                  // it hangs from its tip
        body.position = CGPoint(x: box.midX, y: box.maxY)
        let path = DropView.path(CGRect(origin: .zero, size: box.size))
        body.shadowPath = path
        body.shadowColor = .black
        body.shadowOpacity = 0.35
        body.shadowRadius = 3
        body.shadowOffset = CGSize(width: 0, height: -1.5)
        shape.path = path
        colours.frame = CGRect(origin: .zero, size: box.size)
        colours.colors = [NSColor(srgbRed: 0.55, green: 0.97, blue: 0.83, alpha: 1).cgColor, Look.mint.cgColor, NSColor(srgbRed: 0.1, green: 0.62, blue: 0.47, alpha: 1).cgColor]
        colours.locations = [0, 0.5, 1]
        colours.startPoint = CGPoint(x: 0.3, y: 1)
        colours.endPoint = CGPoint(x: 0.7, y: 0)
        colours.mask = shape
        body.addSublayer(colours)
        shine.frame = CGRect(x: 6, y: 16, width: 3, height: 6.5)
        shine.cornerRadius = 1.5
        shine.backgroundColor = NSColor.white.withAlphaComponent(0.75).cgColor
        shine.setAffineTransform(CGAffineTransform(rotationAngle: -0.45))
        body.addSublayer(shine)
        number.frame = CGRect(x: 0, y: 4, width: box.width, height: 15)
        number.alignmentMode = .center
        number.font = NSFont.systemFont(ofSize: 12, weight: .bold)
        number.fontSize = 12
        number.foregroundColor = NSColor.black.withAlphaComponent(0.75).cgColor
        number.contentsScale = 2
        body.addSublayer(number)
        layer?.addSublayer(body)
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        addTrackingArea(NSTrackingArea(rect: .zero, options: [.mouseEnteredAndExited, .activeAlways, .inVisibleRect], owner: self))
        paint()
    }
    required init?(coder: NSCoder) { nil }

    /// A drop: a circle with a tip at the top.
    static func path(_ box: CGRect) -> CGPath {
        let path = CGMutablePath(), r = box.width / 2, middle = CGPoint(x: box.midX, y: box.minY + r)
        let tip = CGPoint(x: box.midX, y: box.maxY), side = CGFloat.pi / 7
        let right = CGPoint(x: middle.x + r * cos(side), y: middle.y + r * sin(side)), left = CGPoint(x: middle.x - r * cos(side), y: right.y)
        path.move(to: tip)
        path.addCurve(to: right, control1: CGPoint(x: tip.x + 1.5, y: tip.y - 5), control2: CGPoint(x: right.x - 5 * sin(side), y: right.y + 5 * cos(side)))
        path.addArc(center: middle, radius: r, startAngle: side, endAngle: .pi - side, clockwise: true)
        path.addCurve(to: tip, control1: CGPoint(x: left.x + 5 * sin(side), y: left.y + 5 * cos(side)), control2: CGPoint(x: tip.x - 1.5, y: tip.y - 5))
        path.closeSubpath()
        return path
    }

    private func paint() {
        CATransaction.begin()
        CATransaction.setDisableActions(true)
        number.string = count > 1 ? "\(count)" : ""
        CATransaction.commit()
        setAccessibilityLabel(count == 1 ? "One thing you just copied" : "\(count) things you just copied")
        toolTip = count == 1 ? "What you just copied" : "\(count) things you just copied"
    }

    /// `first`: it comes from above. Otherwise it swells for a moment: one more.
    func fall(_ first: Bool) {
        guard !Look.calm else { return }
        let move = CASpringAnimation(keyPath: first ? "transform.scale" : "transform.scale.y")
        (move.fromValue, move.toValue) = (first ? 0.05 : 1.35, 1)
        (move.mass, move.stiffness, move.damping) = (1, 260, first ? 14 : 11)
        move.duration = min(1.2, move.settlingDuration)
        body.add(move, forKey: "fall")
    }

    override func hitTest(_ point: NSPoint) -> NSView? { body.frame.insetBy(dx: -3, dy: -3).contains(convert(point, from: superview)) ? self : nil }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseEntered(with event: NSEvent) { grow(1.12); onHover?(true) }
    override func mouseExited(with event: NSEvent) { grow(1); onHover?(false) }
    private func grow(_ to: CGFloat) { body.setAffineTransform(CGAffineTransform(scaleX: to, y: to)) }

    override func mouseDown(with event: NSEvent) { (grip, moved) = (event.locationInWindow, false) }
    override func mouseDragged(with event: NSEvent) {
        guard let grip, let window else { return }
        let to = NSEvent.mouseLocation
        if !moved, hypot(event.locationInWindow.x - grip.x, event.locationInWindow.y - grip.y) < 5 { return }
        moved = true
        window.setFrameOrigin(NSPoint(x: to.x - grip.x, y: to.y - grip.y))
    }
    override func mouseUp(with event: NSEvent) {
        guard grip != nil else { return }
        grip = nil
        moved ? onDragged?() : onClick?()
    }
    override func rightMouseDown(with event: NSEvent) { if let menu = onMenu?() { NSMenu.popUpContextMenu(menu, with: event, for: self) } }
    override func accessibilityPerformPress() -> Bool { onClick?(); return true }
    override func accessibilityPerformShowMenu() -> Bool { onMenu?()?.popUp(positioning: nil, at: .zero, in: self) ?? false }
}
