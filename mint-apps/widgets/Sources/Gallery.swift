// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window of the widgets: "Add widgets", all of them as they look and a click puts one on the desktop, and "Theme" (Theme.swift).

import AppKit

/// A card as a picture, with made-up things on it.
@MainActor
func picture(_ card: Card, _ tone: CardView.Tone, scale: CGFloat = 1) -> NSImage {
    card.sample = true
    card.look()
    let size = card.size.points
    guard let shot = CardView(card, look: tone, board: nil).shot(CGRect(origin: .zero, size: size), scale: scale * 2) else { return NSImage() }
    return NSImage(cgImage: shot, size: NSSize(width: size.width * scale, height: size.height * scale))
}

/// A picture that is made when it is seen for the first time.
@MainActor
final class Sample {
    let size: CGSize
    private let make: @MainActor () -> NSImage
    private lazy var image = make()

    init(_ kind: Kind, _ size: Size, _ tone: CardView.Tone, scale: CGFloat) {
        self.size = CGSize(width: size.points.width * scale, height: size.points.height * scale)
        make = { picture(kind.make(Item(kind: kind.key, size: size, set: GalleryPage.made(kind))), tone, scale: scale) }
    }
    func draw(in rect: CGRect) { image.draw(in: rect, from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil) }
}

@MainActor
final class Gallery: NSObject, NSWindowDelegate {
    private weak var board: Board?
    enum Tab { case widgets, theme }
    private var window: NSWindow?, page: Page?, tab = Tab.widgets

    init(_ board: Board) { self.board = board }

    /// Where new widgets go: the screen it is on.
    var screen: NSScreen? { window?.screen }

    func shows(_ tab: Tab) -> Bool { window != nil && self.tab == tab }

    func open(_ tab: Tab = .widgets) {
        guard board != nil else { return }
        if window == nil {
            let new = GalleryWindow(contentRect: NSRect(x: 0, y: 0, width: GalleryPage.wide, height: 620), styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: true)
            new.title = "Mint Widgets"
            new.titleVisibility = .hidden
            new.titlebarAppearsTransparent = true
            new.isReleasedWhenClosed = false
            new.contentMinSize = NSSize(width: GalleryPage.wide, height: 360)
            new.contentMaxSize = NSSize(width: GalleryPage.wide, height: 2400)
            new.delegate = self
            let scroll = GalleryScroll()
            scroll.hasVerticalScroller = true
            scroll.drawsBackground = false
            scroll.scrollerStyle = .overlay
            new.contentView = scroll
            new.center()
            window = new
        }
        if page == nil || self.tab != tab { show(tab) }
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
        window?.orderFrontRegardless()                  // (macOS may leave a helper's window behind the app in front)
    }

    /// The other page: only the one that is shown is there.
    private func show(_ tab: Tab) {
        guard let board, let scroll = window?.contentView as? NSScrollView else { return }
        let turn: @MainActor (Tab) -> Void = { [weak self] to in if self?.tab != to { self?.show(to) } }
        self.tab = tab
        page = tab == .widgets ? GalleryPage(board, turn: turn) : ThemePage(board, turn: turn)
        scroll.documentView = page
        if tab == .theme { board.repaper() }
        recolour()
        page?.scroll(NSPoint(x: 0, y: -100))
    }

    /// Both pages begin alike: what one does here, and the way to the other.
    static func head(_ c: Canvas, _ tab: Tab, _ title: String, _ words: String, _ turn: @escaping @MainActor (Tab) -> Void) {
        c.text(title, 26, .black, in: CGRect(x: 28, y: 40, width: 400, height: 34))
        c.text(words, 13, .medium, c.palette.faint, in: CGRect(x: 28, y: 76, width: 744, height: 20))
        let whole = CGRect(x: GalleryPage.wide - 28 - 188, y: 38, width: 188, height: 32)
        c.pill(whole, c.palette.soft)
        for (n, (to, name)) in [(Tab.widgets, "Widgets"), (.theme, "Theme")].enumerated() {
            let box = CGRect(x: whole.minX + 3 + CGFloat(n) * 91, y: whole.minY + 3, width: 91, height: 26), on = to == tab
            if on || c.hover == "tab-\(name)" { c.pill(box, on ? c.palette.accent : c.palette.track) }
            c.text(name, 12, .bold, on ? c.palette.onAccent : c.palette.ink, in: box, align: .center, middle: true, silent: true)
            c.hit("tab-\(name)", box, name, on: on) { turn(to) }
        }
    }

    func redraw() { page?.needsDisplay = true }
    func refresh() { (page as? GalleryPage)?.lay() }
    func recolour() {
        guard let window, let page, let board else { return }
        window.appearance = NSAppearance(named: board.look.dark ? .darkAqua : .aqua)
        window.backgroundColor = page.palette.card
        (page as? GalleryPage)?.lay()
        (page as? ThemePage)?.lay()
    }

    func windowWillClose(_ notification: Notification) { window = nil; page = nil }         // (its pictures go too)
}

/// Scrolls in step with the page, which draws what is seen and nothing ahead of it.
final class GalleryScroll: NSScrollView {
    override class var isCompatibleWithResponsiveScrolling: Bool { false }
}

final class GalleryWindow: NSWindow {
    override func cancelOperation(_ sender: Any?) { close() }
    override func keyDown(with event: NSEvent) {
        if event.modifierFlags.contains(.command), event.charactersIgnoringModifiers == "w" { close() } else { super.keyDown(with: event) }
    }
}

final class GalleryPage: Page {
    static let wide: CGFloat = 800
    private static let edge: CGFloat = 28, gap: CGFloat = 16, high: CGFloat = 236, columns = 3
    private weak var board: Board?
    private var tiles: [(kind: Kind, rect: CGRect, picture: Sample)] = [], heads: [(String, CGRect)] = [], back: CGRect?
    private var added: String?
    private let turn: @MainActor (Gallery.Tab) -> Void

    init(_ board: Board, turn: @escaping @MainActor (Gallery.Tab) -> Void = { _ in }) {
        (self.board, self.turn) = (board, turn)
        super.init(frame: .zero)
        lay()
    }
    required init?(coder: NSCoder) { fatalError("not used") }

    override var palette: Palette { Palette(board?.look.hue ?? Hue.of("mint")!, dark: board?.look.dark ?? false, plain: true, accent: board?.look.accent) }

    func lay() {
        guard let board else { return }
        let edge = GalleryPage.edge, gap = GalleryPage.gap, wide = (GalleryPage.wide - edge * 2 - gap * CGFloat(GalleryPage.columns - 1)) / CGFloat(GalleryPage.columns)
        var y: CGFloat = 146 - (board.last == nil ? 30 : 0)
        (tiles, heads) = ([], [])
        back = board.last == nil ? nil : CGRect(x: GalleryPage.wide - edge - 210, y: 104, width: 210, height: 30)
        for group in Kind.groups {
            heads.append((group, CGRect(x: edge, y: y, width: 400, height: 24)))
            y += 34
            let kinds = Kind.all.filter { $0.group == group }
            for (n, kind) in kinds.enumerated() {
                let box = CGRect(x: edge + CGFloat(n % GalleryPage.columns) * (wide + gap), y: y + CGFloat(n / GalleryPage.columns) * (GalleryPage.high + gap), width: wide, height: GalleryPage.high)
                let size = kind.sizes.contains(.small) ? Size.small : kind.usual
                tiles.append((kind, box, Sample(kind, size, board.look, scale: min(1, 140 / size.points.height, (wide - 24) / size.points.width))))
            }
            y += CGFloat((kinds.count + GalleryPage.columns - 1) / GalleryPage.columns) * (GalleryPage.high + gap) + 14
        }
        setFrameSize(NSSize(width: GalleryPage.wide, height: y + 8))
        needsDisplay = true
    }

    /// What the cards that ask first show here.
    static func made(_ kind: Kind) -> [String: String] {
        switch kind.key {
        case "countdown": return ["title": "Holiday", "date": Say.key(Say.now + 45 * 86400)]
        case "since": return ["title": "Moved in", "date": Say.key(Say.now - 312 * 86400)]
        default: return [:]
        }
    }

    override func paint(_ c: Canvas) {
        let letters = board?.look.letters ?? .rounded
        Canvas.letters = letters
        Gallery.head(c, .widgets, "Add widgets", "Click one to put it on your desktop. Drag it anywhere; its settings are on the three dots or a right click.", turn)
        if let back, let last = board?.last, let kind = Kind.of(last.kind) {
            c.wordButton("back", "Put back \(kind.name)", center: NSPoint(x: back.midX, y: back.midY), main: false) { [weak self] in self?.board?.putBack(); self?.lay() }
        }
        for (words, box) in heads { c.text(words, 16, .heavy, in: box) }
        let quiet = c.palette.card.blended(withFraction: 0.5, of: c.palette.soft) ?? c.palette.soft          // (solid: half the work of a see-through one)
        for (kind, box, image) in tiles {
            let key = "add-\(kind.key)", over = c.hover?.hasSuffix("-" + kind.key) == true, seen = sees(box)
            if seen {
                c.pill(box, over ? c.shade(key, c.palette.soft) : quiet, corner: 24)
                image.draw(in: CGRect(x: box.midX - image.size.width / 2, y: box.minY + 14 + (140 - image.size.height) / 2, width: image.size.width, height: image.size.height))
                Canvas.letters = letters
                c.text(kind.name, 14, .heavy, in: CGRect(x: box.minX + 16, y: box.minY + 166, width: box.width - 32, height: 20))
                c.text(added == kind.key ? "It is on your desktop" : kind.about, 12, .medium, added == kind.key ? c.palette.accent : c.palette.faint, in: CGRect(x: box.minX + 16, y: box.minY + 185, width: box.width - 32, height: 17))
            }
            c.hit(key, box, "Add \(kind.name): \(kind.about)") { [weak self] in self?.add(kind, kind.usual) }
            var x = box.minX + 14
            for size in Size.allCases where kind.sizes.contains(size) && kind.sizes.count > 1 {
                let name = "\(size.rawValue)-\(kind.key)", chip = CGRect(x: x, y: box.maxY - 30, width: size == .medium ? 62 : 52, height: 21)
                if seen {
                    c.pill(chip, c.shade(name, c.palette.track))
                    c.text(size.name, 11, .bold, in: chip, align: .center, middle: true, silent: true)
                }
                c.hit(name, chip, "Add \(kind.name), \(size.rawValue)") { [weak self] in self?.add(kind, size) }
                x = chip.maxX + 6
            }
        }
    }

    private func add(_ kind: Kind, _ size: Size) {
        board?.add(kind, size: size)
        added = kind.key
        needsDisplay = true
        DispatchQueue.main.asyncAfter(deadline: .now() + 2.5) { [weak self] in
            MainActor.assumeIsolated { if self?.added == kind.key { self?.added = nil; self?.needsDisplay = true } }
        }
    }

    override func accessibilityLabel() -> String? { "Add widgets" }
}
