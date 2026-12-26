// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The pieces of the window.

import AppKit

/// Takes files that are dropped anywhere on the window.
@MainActor
final class Catcher: NSView {
    var onFiles: (([String]) -> Void)?

    override init(frame: NSRect) { super.init(frame: frame); registerForDraggedTypes([.fileURL]) }
    required init?(coder: NSCoder) { nil }

    private func files(_ info: NSDraggingInfo) -> [String] {
        (info.draggingPasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []).map(\.path)
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { onFiles != nil && !files(sender).isEmpty ? .copy : [] }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let files = files(sender)
        guard let onFiles, !files.isEmpty else { return false }
        DispatchQueue.main.async { MainActor.assumeIsolated { onFiles(files) } }
        return true
    }
}

/// "Drop files here".
@MainActor
final class Zone: NSView {
    private let edge = CAShapeLayer()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        edge.fillColor = NSColor.white.withAlphaComponent(0.04).cgColor
        edge.strokeColor = Look.mint.withAlphaComponent(0.55).cgColor
        edge.lineDashPattern = [6, 5]
        edge.lineWidth = 1.5
        layer?.addSublayer(edge)
        let icon = NSImageView(image: NSImage(systemSymbolName: "arrow.down.doc", accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: 24, weight: .regular)) ?? NSImage())
        icon.contentTintColor = Look.mint
        let words = NSStackView(views: [icon, label("Drop files here", size: 13, weight: .medium)])
        words.orientation = .vertical
        words.spacing = 8
        words.translatesAutoresizingMaskIntoConstraints = false
        addSubview(words)
        NSLayoutConstraint.activate([words.centerXAnchor.constraint(equalTo: centerXAnchor), words.centerYAnchor.constraint(equalTo: centerYAnchor)])
    }
    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        edge.frame = bounds
        edge.path = CGPath(roundedRect: bounds.insetBy(dx: 1, dy: 1), cornerWidth: 12, cornerHeight: 12, transform: nil)
    }
}

/// One kind of archive to pick.
@MainActor
final class Card: NSView {
    var kind = Kind.zip
    var onClick: (() -> Void)?
    var picked = false { didSet { paint() } }

    init(_ title: String, _ words: String, wide: CGFloat) {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.cornerCurve = .continuous
        let stack = NSStackView(views: [label(title, size: 14, weight: .semibold), label(words, size: 11, color: Look.soft)])
        stack.orientation = .vertical
        stack.spacing = 2
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([widthAnchor.constraint(equalToConstant: wide), heightAnchor.constraint(equalToConstant: 54),
                                     stack.centerXAnchor.constraint(equalTo: centerXAnchor), stack.centerYAnchor.constraint(equalTo: centerYAnchor)])
        setAccessibilityElement(true)
        setAccessibilityRole(.radioButton)
        setAccessibilityLabel("\(title). \(words)")
        paint()
    }
    required init?(coder: NSCoder) { nil }

    private func paint() {
        layer?.backgroundColor = (picked ? Look.mint.withAlphaComponent(0.16) : NSColor.white.withAlphaComponent(0.06)).cgColor
        layer?.borderWidth = picked ? 1.5 : 1
        layer?.borderColor = (picked ? Look.mint : NSColor.white.withAlphaComponent(0.1)).cgColor
        setAccessibilityValue(picked)
    }

    override var acceptsFirstResponder: Bool { true }
    override var focusRingMaskBounds: NSRect { bounds }
    override func drawFocusRingMask() { NSBezierPath(roundedRect: bounds, xRadius: 12, yRadius: 12).fill() }
    override func keyDown(with event: NSEvent) { event.keyCode == 49 ? onClick?() : super.keyDown(with: event) }
    override var mouseDownCanMoveWindow: Bool { false }
    override func hitTest(_ point: NSPoint) -> NSView? { super.hitTest(point) == nil ? nil : self }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) { onClick?() }
    override func accessibilityPerformPress() -> Bool { onClick?(); return true }
}

/// A round button.
@MainActor
final class Pill: NSButton {
    private let act: () -> Void

    init(_ title: String, main: Bool = false, act: @escaping () -> Void) {
        self.act = act
        super.init(frame: .zero)
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 14
        layer?.backgroundColor = (main ? Look.mint : NSColor.white.withAlphaComponent(0.12)).cgColor
        attributedTitle = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 12.5, weight: .semibold),
                                                                         .foregroundColor: main ? NSColor.black.withAlphaComponent(0.85) : Look.ink])
        target = self
        action = #selector(press)
        heightAnchor.constraint(equalToConstant: 28).isActive = true
        widthAnchor.constraint(equalToConstant: ceil(attributedTitle.size().width) + 28).isActive = true
    }
    required init?(coder: NSCoder) { nil }

    @objc private func press() { act() }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// How far it is.
@MainActor
final class Bar: NSView {
    private let fill = CALayer()
    var part = 0.0 { didSet { needsLayout = true; setAccessibilityValue("\(Int(part * 100)) %") } }

    init() {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 3
        layer?.masksToBounds = true
        layer?.backgroundColor = NSColor.white.withAlphaComponent(0.12).cgColor
        fill.backgroundColor = Look.mint.cgColor
        layer?.addSublayer(fill)
        heightAnchor.constraint(equalToConstant: 6).isActive = true
        setAccessibilityElement(true)
        setAccessibilityRole(.progressIndicator)
    }
    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        fill.frame = CGRect(x: 0, y: 0, width: bounds.width * part, height: bounds.height)
    }
}

/// A password: hidden, with an eye to look at what was typed.
@MainActor
final class Secret: NSView, NSTextFieldDelegate {
    var onChange: (() -> Void)?
    private let dots = NSSecureTextField(), plain = NSTextField()
    private let eye = NSButton()
    var text: String { plain.isHidden ? dots.stringValue : plain.stringValue }

    init(_ words: String = "Password (if you want one)") {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.cornerRadius = 9
        layer?.backgroundColor = NSColor.white.withAlphaComponent(0.08).cgColor
        for field in [dots, plain] {
            field.delegate = self
            field.isBordered = false
            field.drawsBackground = false
            field.focusRingType = .none
            field.font = .systemFont(ofSize: 13)
            field.textColor = Look.ink
            field.placeholderString = words
            field.setAccessibilityLabel("Password")
            field.cell?.isScrollable = true
            field.translatesAutoresizingMaskIntoConstraints = false
            addSubview(field)
            NSLayoutConstraint.activate([field.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10),
                                         field.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -34),
                                         field.centerYAnchor.constraint(equalTo: centerYAnchor)])
        }
        plain.isHidden = true
        eye.isBordered = false
        eye.contentTintColor = Look.soft
        eye.target = self
        eye.action = #selector(look)
        eye.translatesAutoresizingMaskIntoConstraints = false
        addSubview(eye)
        NSLayoutConstraint.activate([eye.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -9), eye.centerYAnchor.constraint(equalTo: centerYAnchor),
                                     heightAnchor.constraint(equalToConstant: 32)])
        paint()
    }
    required init?(coder: NSCoder) { nil }

    private func paint() {
        eye.image = NSImage(systemSymbolName: plain.isHidden ? "eye" : "eye.slash", accessibilityDescription: plain.isHidden ? "Show the password" : "Hide the password")
    }

    @objc private func look() {
        let (from, to) = plain.isHidden ? (dots, plain) : (plain, dots)
        to.stringValue = from.stringValue
        from.stringValue = ""
        from.isHidden = true
        to.isHidden = false
        paint()
        window?.makeFirstResponder(to)
    }

    func controlTextDidChange(_ note: Notification) { onChange?() }
    func focus() {
        let field = plain.isHidden ? dots : plain
        if field.currentEditor() == nil { window?.makeFirstResponder(field) }      // (or what is typed gets selected, and the next key replaces it)
    }
}
