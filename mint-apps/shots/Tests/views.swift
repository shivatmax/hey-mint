// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// SHOTS_LOOK=<folder>: pictures of the windows, drawn without showing them.

import AppKit

@MainActor
func look(_ folder: URL) {
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    func picture(_ view: NSView, _ name: String, back: NSColor = NSColor(white: 0.18, alpha: 1)) {
        view.layoutSubtreeIfNeeded()
        let scale: CGFloat = 2, size = view.bounds.size, context = Bits.context(Int(size.width * scale), Int(size.height * scale))!
        context.setFillColor(back.cgColor)
        context.fill(CGRect(x: 0, y: 0, width: context.width, height: context.height))
        guard let bits = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: context.width, pixelsHigh: context.height, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return }
        bits.size = size
        view.cacheDisplay(in: view.bounds, to: bits)
        if let image = bits.cgImage { context.draw(image, in: CGRect(x: 0, y: 0, width: context.width, height: context.height)) }
        try? Keep.png(context.makeImage()!, unit: scale)?.write(to: folder.appendingPathComponent(name + ".png"))
    }
    let page = drawn(1800, 1100, NSColor(white: 0.97, alpha: 1)) { context in
        context.setFillColor(CGColor(srgbRed: 0.2, green: 0.4, blue: 0.8, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: 1800, height: 90))
        text("Acme: your order", at: CGPoint(x: 60, y: 22), size: 38, .white, in: context)
        for (n, line) in ["Thank you, Alex. Your order is on its way.", "Sent to alex@example.com", "Paid with card 4111 1111 1111 1111", "Call +1 415 555 0132 if something is missing"].enumerated() { text(line, at: CGPoint(x: 60, y: 180 + n * 110), size: 40, in: context) }
    }
    var sheet = Sheet()
    sheet.add(Mark(id: 1, kind: .hide, from: CGPoint(x: 200, y: 288), to: CGPoint(x: 560, y: 340)))
    sheet.add(Mark(id: 2, kind: .arrow, from: CGPoint(x: 1300, y: 700), to: CGPoint(x: 900, y: 450)))
    sheet.add(Mark(id: 3, kind: .box, from: CGPoint(x: 40, y: 380), to: CGPoint(x: 820, y: 470), color: 4))
    var line = Mark(id: 4, kind: .marker, color: 2)
    line.line = [CGPoint(x: 60, y: 205), CGPoint(x: 700, y: 205)]
    sheet.add(line)
    sheet.add(Mark(id: 5, kind: .number, from: CGPoint(x: 1000, y: 180)))
    sheet.add(Mark(id: 6, kind: .number, from: CGPoint(x: 1100, y: 180), color: 2))
    var note = Mark(id: 7, kind: .text, from: CGPoint(x: 1050, y: 720), color: 0)
    note.words = "Check this"
    sheet.add(note)
    let painter = Painter(image: page, unit: 2)
    try? Keep.png(painter.result(sheet)!, unit: 2)?.write(to: folder.appendingPathComponent("result.png"))
    sheet.ground = 2
    try? Keep.png(painter.result(sheet)!, unit: 2)?.write(to: folder.appendingPathComponent("ground.png"))
    sheet.ground = 0
    let shot = Shot(unit: 2, screen: nil, home: folder)
    shot.sheet = sheet
    shot.size = CGSize(width: 1800, height: 1100)
    shot.small = Keep.small(page, most: 480)
    let editor = Editor(shot, page)
    editor.window.layoutIfNeeded()
    editor.fit()
    picture(editor.window.contentView!, "editor")
    editor.pick(.cut)
    picture(editor.window.contentView!, "editor-crop")
    _ = Before(folder)                                                        // (nothing of the user's is touched here)
    let card = Card(shot, "Copied and saved", warm: false)
    card.panel.setContentSize(card.size)
    picture(card.panel.contentView!, "card")
    let film = Shot(film: folder.appendingPathComponent("x.mp4"), screen: nil, home: folder, seconds: 75)
    (film.small, film.size) = (shot.small, shot.size)
    let other = Card(film, "Saved", warm: false)
    other.panel.setContentSize(other.size)
    picture(other.panel.contentView!, "card-film")
    guard let screen = NSScreen.screens.first else { return }
    let size = screen.frame.size, still = Still(screen: screen, display: screen.display, image: drawn(Int(size.width * 2), Int(size.height * 2), NSColor(srgbRed: 0.35, green: 0.5, blue: 0.55, alpha: 1)) { $0.scaleBy(x: 1, y: 1); $0.translateBy(x: 400, y: 300); $0.scaleBy(x: 1, y: -1); $0.draw(page, in: CGRect(x: 0, y: -1100, width: 1800, height: 1100)) })
    let origin = CGDisplayBounds(screen.display).origin, pick = Pick()
    pick.open([still], windows: [Seen(id: 1, frame: CGRect(x: origin.x + 200, y: origin.y + 150, width: 900, height: 550), layer: 0)], want: .picture, loupe: true, show: false) { _ in }
    func layers(_ name: String) {
        guard let view = pick.shown.first?.superview, let layer = view.layer, let context = Bits.context(Int(size.width), Int(size.height)) else { return }
        layer.render(in: context)
        try? Keep.png(context.makeImage()!, unit: 1)?.write(to: folder.appendingPathComponent(name + ".png"))
        picture(view, name + "-view")
    }
    let view = pick.shown[0]
    view.point(CGPoint(x: 400, y: 300))
    layers("pick-window")
    view.press(CGPoint(x: 225, y: 230))
    view.drag(CGPoint(x: 300, y: 252))
    layers("pick-drag")
    pick.close(nil)
    let picked = Picked(want: .film, still: still, area: CGRect(x: 100, y: 100, width: 600, height: 400), window: nil)
    let rec = Rec(picked, home: folder, show: false), long = Long(picked)
    picture(rec.view, "recording")
    long.layOut(show: false)
    picture(long.view, "long")
}
