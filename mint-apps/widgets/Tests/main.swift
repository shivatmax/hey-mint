// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Checks of what can go wrong quietly, and a picture of every card. Nothing is shown on the screen.
//   python scripts/mint_apps.py test widgets                  the checks
//   build/mint-apps/MintWidgetsTests pictures DIR             after that: all cards, light and dark

import AppKit

@MainActor var failed = 0
@MainActor func check(_ good: Bool, _ what: String, line: Int = #line) { if !good { failed += 1; print("FAILED (line \(line)): \(what)") } }
@MainActor func same<T: Equatable>(_ have: T, _ want: T, _ what: String, line: Int = #line) { check(have == want, "\(what): \(have), not \(want)", line: line) }

@MainActor func card(_ kind: String, _ size: Size? = nil, _ set: [String: String] = [:], color: String = "") -> Card {
    let kind = Kind.of(kind)!
    return kind.make(Item(kind: kind.key, size: size ?? kind.usual, color: color, set: set))
}

@MainActor func save(_ image: NSImage, _ file: URL) {
    let scale: CGFloat = 2, raw = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(image.size.width * scale), pixelsHigh: Int(image.size.height * scale), bitsPerSample: 8,
                                                  samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    raw.size = image.size
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: raw)
    image.draw(in: NSRect(origin: .zero, size: image.size))
    NSGraphicsContext.restoreGraphicsState()
    try? raw.representation(using: .png, properties: [:])?.write(to: file)
}

/// All cards in all their sizes on one picture for each group.
@MainActor func pictures(_ folder: URL) {
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    for dark in [false, true] {
        for (g, group) in Kind.groups.enumerated() {
            var rows: [[NSImage]] = []
            let hue = [Hue.of("mint")!, Hue.of("violet")!, Hue.of("blue")!, Hue.of("orange")!, Hue.of("rose")!][g]
            for kind in Kind.all where kind.group == group {
                rows.append(kind.sizes.sorted { $0.points.height * 1000 + $0.points.width < $1.points.height * 1000 + $1.points.width }.map {
                    picture(kind.make(Item(kind: kind.key, size: $0, set: GalleryPage.made(kind))), CardView.Tone(hue: hue, dark: dark, glass: false))
                })
            }
            if group == "Time" {
                rows.append(["", "+", "more"].map { step in                 // the calendar: today, another month, all events of a day
                    let one = card("month", .large, ["mark": "red"], color: "grey") as! MonthCard
                    one.sample = true
                    if step == "+" { one.go(1) } else if !step.isEmpty { press(one, "+1 event, show all") }
                    return picture(one, CardView.Tone(hue: hue, dark: dark, glass: false))
                })
                rows.append(["stacked", "plain"].flatMap { look in [Size.small, .medium, .large].map { picture(card("clock", $0, ["look": look]), CardView.Tone(hue: hue, dark: dark, glass: false)) } })
                rows.append([Size.small, .medium].map { picture(card("year", $0, ["span": "month"]), CardView.Tone(hue: hue, dark: dark, glass: false)) })
            }
            let wide = rows.map { $0.reduce(16) { $0 + $1.size.width + 16 } }.max() ?? 100, high = rows.reduce(16) { $0 + ($1.map(\.size.height).max() ?? 0) + 16 }
            let sheet = NSImage(size: NSSize(width: wide, height: high), flipped: true) { all in
                (dark ? NSColor(white: 0.12, alpha: 1) : NSColor(white: 0.75, alpha: 1)).setFill()
                all.fill()
                var y: CGFloat = 16
                for row in rows {
                    var x: CGFloat = 16
                    for image in row {
                        image.draw(in: NSRect(x: x, y: y, width: image.size.width, height: image.size.height), from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
                        x += image.size.width + 16
                    }
                    y += (row.map(\.size.height).max() ?? 0) + 16
                }
                return true
            }
            save(sheet, folder.appendingPathComponent("\(g)-\(dark ? "dark" : "light").png"))
        }
    }
}

/// What the window of the widgets costs: open, scrolled to its end, on the other page, and closed. It lies under everything else and can't be seen.
@MainActor func weigh() {
    func megabytes() -> Int {
        var all = task_vm_info_data_t(), count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        _ = withUnsafeMutablePointer(to: &all) { $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) } }
        return Int(all.phys_footprint / 1_048_576)
    }
    func wait(_ seconds: Double) { RunLoop.main.run(until: Date() + seconds) }
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: folder) }
    let board = Board(folder, settings: Settings(), openSettings: {}, status: { _, _ in }); _ = board.open()
    print("before: \(megabytes()) MB")
    for round in 1...3 {
        autoreleasepool {
            let window = NSWindow(contentRect: NSRect(x: 100, y: 100, width: GalleryPage.wide, height: 620), styleMask: [.borderless], backing: .buffered, defer: false)
            window.isReleasedWhenClosed = false
            window.level = NSWindow.Level(Int(CGWindowLevelForKey(.minimumWindow)))
            window.ignoresMouseEvents = true
            let scroll = GalleryScroll()
            scroll.hasVerticalScroller = true
            window.contentView = scroll
            scroll.documentView = GalleryPage(board)
            window.orderFrontRegardless()
            wait(1)
            var most = megabytes()
            print("round \(round), open: \(most) MB")
            let end = scroll.documentView!.frame.height - 620, began = clock()
            for step in 0...150 {
                scroll.contentView.scroll(to: NSPoint(x: 0, y: end * Double(step) / 150))
                scroll.reflectScrolledClipView(scroll.contentView)
                wait(1.0 / 60)
                most = max(most, megabytes())
            }
            print("scrolled: \(megabytes()) MB, at most \(most) MB, \(Int(Double(clock() - began) / Double(CLOCKS_PER_SEC) * 1000 / 151)) ms for each step")
            scroll.documentView = ThemePage(board) { _ in }
            wait(1)
            print("theme: \(megabytes()) MB")
            window.close()
            window.contentView = nil
        }
        wait(2)
        print("closed: \(megabytes()) MB")
    }
    board.stop()
}

MainActor.assumeIsolated {
    _ = NSApplication.shared
    if CommandLine.arguments.last == "weigh" { weigh(); exit(0) }
    if CommandLine.arguments.count > 2, CommandLine.arguments[1] == "pictures" {
        Say.fixed = Say.calendar.date(from: DateComponents(year: 2026, month: 12, day: 24, hour: 10, minute: 9, second: 36))
        pictures(URL(fileURLWithPath: CommandLine.arguments[2]))
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("widgets-check-page"), board = Board(folder, settings: Settings(), openSettings: {}, status: { _, _ in }), page = GalleryPage(board)
        @MainActor func shoot(_ view: NSView, _ name: String) {
            var raw = view.bitmapImageRepForCachingDisplay(in: view.bounds)
            if let page = view as? Page {
                raw = page.shot(page.bounds, scale: 2).map(NSBitmapImageRep.init(cgImage:))
            } else if let raw {
                view.cacheDisplay(in: view.bounds, to: raw)
            }
            try? raw?.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: CommandLine.arguments[2]).appendingPathComponent(name + ".png"))
        }
        shoot(page, "gallery")
        shoot(ThemePage(board) { _ in }, "theme")
        for kind in ["clock", "month", "weather", "timer", "countdown"] {
            let view = CardView(card(kind), look: board.look, board: board), form = Form(view, board: board)
            form.stack.layoutSubtreeIfNeeded()
            shoot(form.stack, "settings-" + kind)
        }
        withExtendedLifetime(board) {}
        exit(0)
    }
    checks()
    print(failed == 0 ? "all good" : "\(failed) failed")
    exit(failed == 0 ? 0 : 1)
}
