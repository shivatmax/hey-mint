// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AVFoundation
import AppKit

@MainActor
enum Checks {
    private static var done = 0, wrong = 0, began = Date()
    /// Where it is, in case it stops there.
    static func now(_ what: String) { print(String(format: "%5.1f s  %@", Date().timeIntervalSince(began), what)); fflush(stdout) }
    static func that(_ ok: Bool, _ what: String) {
        done += 1
        if !ok { wrong += 1; print("WRONG: \(what)") }
    }
    static func same<T: Equatable>(_ a: T, _ b: T, _ what: String) { that(a == b, "\(what): \(a) is not \(b)") }
    static func near(_ a: Double, _ b: Double, _ far: Double, _ what: String) { that(abs(a - b) <= far, "\(what): \(a) is not about \(b)") }
    static func end() -> Never {
        try? FileManager.default.removeItem(at: folder)
        print("\(done) checks, \(wrong) wrong")
        exit(wrong == 0 ? 0 : 1)
    }

    static let folder: URL = {
        let made = FileManager.default.temporaryDirectory.appendingPathComponent("sketch-checks-\(UUID().uuidString)")
        try! FileManager.default.createDirectory(at: made, withIntermediateDirectories: true)
        return made
    }()
    static let pictures = ProcessInfo.processInfo.environment["SKETCH_CHECK_PICTURES"].flatMap { $0.isEmpty ? nil : URL(fileURLWithPath: $0) }
    static func look(_ image: CGImage?, _ name: String) {
        guard let pictures, let image, let data = Picture.data(image, dots: 144) else { return }
        try? data.write(to: pictures.appendingPathComponent(name + ".png"))
    }
    nonisolated static func p(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: x, y: y) }

    /// Red, green, blue of one pixel, from the top left.
    static func pixel(_ image: CGImage, _ x: Int, _ y: Int) -> [Int] {
        if last?.image !== image {
            guard let context = Painter.canvas(CGSize(width: image.width, height: image.height)) else { return [] }
            context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
            last = (image, context)
        }
        guard let context = last?.context, let data = context.data, x >= 0, y >= 0, x < image.width, y < image.height else { return [] }
        let raw = data.advanced(by: y * context.bytesPerRow + x * 4).assumingMemoryBound(to: UInt8.self)
        return [Int(raw[0]), Int(raw[1]), Int(raw[2])]
    }
    private static var last: (image: CGImage, context: CGContext)?
    static func plain(_ wide: Int, _ high: Int, _ gray: CGFloat = 1, _ draw: ((CGContext) -> Void)? = nil) -> CGImage {
        let context = Painter.canvas(CGSize(width: wide, height: high))!
        context.setFillColor(CGColor(srgbRed: gray, green: gray, blue: gray, alpha: 1))
        context.fill([CGRect(x: 0, y: 0, width: wide, height: high)])
        context.translateBy(x: 0, y: CGFloat(high))
        context.scaleBy(x: 1, y: -1)
        draw?(context)
        return context.makeImage()!
    }

    // --- numbers

    static func shapes() {
        same(Shape.start([p(0, 0), p(10, 0), p(10, 10)], 15), [p(0, 0), p(10, 0), p(10, 5)], "the beginning of a line")
        same(Shape.away(p(5, 3), [p(0, 0), p(10, 0)]), 3, "away from a line")
        same(Shape.away(p(5, 3), [p(5, 0)]), 3, "away from a point")
        let ring = (0...60).map { p(100 + 50 * cos(CGFloat($0) / 60 * 2 * .pi), 100 + 40 * sin(CGFloat($0) / 60 * 2 * .pi)) }
        same(Shape.meant(ring)?.kind, .oval, "a ring is a circle")
        var square: [CGPoint] = []
        for (a, b) in zip(Shape.box(CGRect(x: 10, y: 10, width: 80, height: 60)), Shape.box(CGRect(x: 10, y: 10, width: 80, height: 60)).dropFirst()) { square += (0..<12).map { Shape.between(a, b, CGFloat($0) / 12) } }
        same(Shape.meant(square)?.kind, .box, "four sides are a box")
        same(Shape.meant((0...20).map { p(CGFloat($0) * 5, $0 % 2 == 0 ? 0 : 1) })?.kind, .line, "a shaky line is a line")
        that(Shape.meant([p(0, 0), p(50, 80), p(100, 0), p(50, 5), p(0, 0)]) == nil, "a triangle stays as it is")
        that(Shape.meant((0...40).map { p(CGFloat($0) * 4, 40 * sin(CGFloat($0) / 4)) }) == nil, "a wave stays as it is")
        that(Shape.meant([p(3, 3), p(3, 3), p(3, 3), p(3, 3)]) == nil, "a dot stays as it is")
        let turned = Shape.straight(p(0, 0), p(100, 8))
        that(abs(turned.y) < 0.001 && turned.x > 100, "straight with shift")
        same(Shape.even(p(0, 0), p(-30, 10)), p(-30, 30), "even with shift")
        same(Shape.rough([p(0, 0), p(300, 0)], seed: 4, by: 3), Shape.rough([p(0, 0), p(300, 0)], seed: 4, by: 3), "the same hand twice")
        that(Shape.rough([p(0, 0), p(300, 0)], seed: 4, by: 3).allSatisfy { abs($0.y) <= 3 && $0.x > -4 && $0.x < 304 }, "a rough line stays near")
        let bent = Shape.curve(p(0, 0), p(100, 0), through: p(50, 40))
        that(Shape.distance(bent[16], p(50, 40)) < 0.01, "a curve goes through its middle")
        that(Shape.smooth([p(0, 0), p(20, 20), p(40, 0)], least: 1).count > 8, "smooth has more points")
        same(Shape.smooth([p(1, 1)], least: 1), [p(1, 1)], "one point")
        let small = Measure(CGSize(width: 300, height: 200)).unit, large = Measure(CGSize(width: 2940, height: 1912)).unit, tall = Measure(CGSize(width: 1200, height: 20000)).unit
        same(small, 1, "small pictures")
        that(large > 2.4 && large < 2.8, "Retina pictures: \(large)")
        that(tall < 3.5, "long pages: \(tall)")
    }

    static func mark(_ kind: Kind, _ points: [CGPoint], from: Double = 0, to: Double = 0, holds: Bool = false, id: Int = 1) -> Mark {
        var mark = Mark(kind: kind, points: points)
        (mark.id, mark.from, mark.to, mark.holds) = (id, from, to, holds)
        return mark
    }

    static func times() {
        let hold = mark(.arrow, [p(0, 0), p(9, 9)], from: 2, to: 5, holds: true), also = mark(.box, [p(0, 0), p(9, 9)], from: 2.01, to: 3, holds: true, id: 2)
        let free = mark(.oval, [p(0, 0), p(9, 9)], from: 1, to: 4, id: 3), late = mark(.pen, [p(0, 0)], from: 6, to: 7, holds: true, id: 4)
        let times = Times([late, hold, also, free], cut: 0...10)
        same(times.holds, [.init(at: 2, long: 3), .init(at: 6, long: 1)], "holds at the same picture are one")
        near(times.length, 14, 0.001, "length")
        near(times.made(1), 1, 0.001, "before")
        near(times.made(2), 2, 0.001, "where it stands still")
        near(times.made(2, after: true), 5, 0.001, "when it goes on")
        near(times.made(3), 6, 0.001, "after")
        near(times.made(10), 14, 0.001, "the end")
        that(times.video(3).still && times.video(3).time == 2, "it stands still at 3")
        that(!times.video(5.5).still, "it goes on")
        near(times.video(5.5).time, 2.5, 0.001, "and is there")
        near(times.video(99).time, 10, 0.001, "never past the end")
        for second in stride(from: 0.05, to: 14, by: 0.21) where !times.video(second).still { near(times.made(times.video(second).time), second, 0.002, "there and back") }
        near(times.shows(hold)!.lowerBound, 2, 0.001, "shows from")
        near(times.shows(hold)!.upperBound, 5, 0.001, "shows to")
        near(times.shows(also)!.upperBound, 2.99, 0.001, "the short one goes first")
        near(times.shows(free)!.upperBound, 7, 0.001, "one that began before stays during it")
        let cut = Times([hold, free], cut: 3...8)
        same(cut.holds, [], "a hold that was cut off")
        that(cut.shows(hold) == nil, "and its mark")
        near(cut.shows(free)!.lowerBound, 0, 0.001, "one that began before the cut")
        near(cut.shows(free)!.upperBound, 1, 0.001, "ends after it")
        near(cut.length, 5, 0.001, "cut")
        let seen = times.moments([hold], at: 2.1)
        that(seen.count == 1 && seen[0].drawn > 0.1 && seen[0].drawn < 0.95, "an arrow draws itself")
        same(times.moments([hold], at: 3).first?.drawn, 1, "and is whole")
        that(times.moments([hold], at: 1.9).isEmpty && times.moments([hold], at: 5.01).isEmpty, "only while it shows")
        same(times.moments([hold], at: 2.1, moves: false).first?.drawn, 1, "nothing moves with less motion")
        let secret = mark(.hide, [p(0, 0), p(9, 9)], from: 4, to: 5)
        for now in stride(from: 6.95, through: 8, by: 0.02) { that(times.moments([secret], at: now).first?.alpha == 1, "what is hidden is hidden all the time: \(now)") }
        that(times.moments([mark(.oval, [p(0, 0), p(1, 1)], from: 0, to: 10)], at: 14).count == 1, "to the very end")
        same(times.moments([mark(.arrow, [p(0, 0), p(1, 1)], from: 0, to: 4)], at: 0).first?.drawn, 1, "from the first picture on it is there")
        same(Times.words(3725), "1:02:05", "hours")
        same(Times.words(65.9), "1:05", "minutes")
    }

    static func secrets() {
        func hidden(_ line: String) -> [String] { Private.parts(line).map { String(line[$0]) } }
        same(hidden("Write to alex@acme.example.com today"), ["alex@acme.example.com"], "an address")
        same(hidden("Mail: sam.lee+news @ acme.com"), ["sam.lee+news @ acme.com"], "an address with spaces")
        same(hidden("Card 4242 4242 4242 4242 exp 12/30"), ["4242 4242 4242 4242"], "a card")
        same(hidden("Order 4242 4242 4242 4243"), [], "no card")
        same(hidden("IBAN DE89 3704 0044 0532 0130 00"), ["DE89 3704 0044 0532 0130 00"], "an account")
        same(hidden("Password: hunter2 !"), ["hunter2 !"], "a password")
        same(hidden("password: Summer@2024.Home#77!"), ["Summer@2024.Home#77!"], "a password that looks like an address")
        same(hidden("token=abc@x.de-9f8e7d6c5b4a"), ["abc@x.de-9f8e7d6c5b4a"], "all of it")
        same(hidden("api_key = abc123"), ["abc123"], "a key")
        same(hidden("Call +49 30 901820 now"), ["+49 30 901820"], "a phone number")
        same(hidden("Call (415) 555-0132"), ["(415) 555-0132"], "another")
        same(hidden("Call 98765 43210"), ["98765 43210"], "and another")
        same(hidden("ghp_abcdefghijklmnop1234567890ABCD"), ["ghp_abcdefghijklmnop1234567890ABCD"], "a GitHub key")
        same(hidden("AKIAIOSFODNN7EXAMPLE"), ["AKIAIOSFODNN7EXAMPLE"], "a cloud key")
        same(hidden("9f86d081884c7d659a2feaa0c55ad015a3bf4f1b"), ["9f86d081884c7d659a2feaa0c55ad015a3bf4f1b"], "a long key")
        for line in ["Total 1,234,567.89", "2026-12-26 19:30", "Version 14.2.1 (23C71)", "Revenue 2025 2026 2027", "Invoice 100234", "/Applications/Notes.app/Contents/Resources", "The secretary has a pin", "Tokens used: ", "supercalifragilisticexpialidocious",
                     "Meeting 10:30 - 11:45", "1920 x 1080"] { same(hidden(line), [], "nothing private") }
    }

    static func files() {
        func found(_ key: String) -> Found { Found(Data(), key: key) }
        func meant(_ copied: String?, _ shot: (String, Double)?, _ seen: Set<String> = []) -> String? {
            Found.meant(copied: copied.map(found), shots: shot.map { [(found($0.0), $0.1)] } ?? [], seen: seen)?.key
        }
        same(meant("copy", ("shot", 5)), "shot", "a new screenshot comes first")
        same(meant("copy", ("shot", 200)), "copy", "then what was copied")
        same(meant("copy", ("shot", 200), ["copy"]), "shot", "unless it was opened already")
        same(meant("copy", ("shot", 5), ["shot"]), "copy", "so was the screenshot")
        same(meant("copy", ("shot", 5), ["shot", "copy"]), "copy", "both opened: what is on the clipboard")
        same(meant(nil, ("shot", 3000)), nil, "an old one is not meant")
        same(meant(nil, nil), nil, "nothing")
        same(Out.name("Report"), "Report sketch", "name")
        same(Out.name("Report sketch"), "Report sketch", "name of a sketch")
        same(Out.name("Report sketch 3"), "Report sketch", "name of a third")
        let one = try! Out.save(Data("a".utf8), folder, "x", "png"), two = try! Out.save(Data("b".utf8), folder, "x", "png")
        same([one, two].map(\.lastPathComponent), ["x.png", "x 2.png"], "never over a file")
        same(try! String(contentsOf: one, encoding: .utf8), "a", "the first is as it was")
        let image = plain(400, 200, 0.5), file = folder.appendingPathComponent("Screenshot 1.png")
        try! Picture.data(image, dots: 144)!.write(to: file)
        same(Picture.open(file)?.dots, 144, "dots per inch stay")
        same(Picture.open(file)?.image.width, 400, "width")
        that(Picture.open(Data("nonsense".utf8)) == nil, "nonsense is no picture")
        same(Found.shots(folder.path).map(\.found.name), ["Screenshot 1"], "screenshots by name")
        that(Found(folder) == nil && Found(folder.appendingPathComponent("no.png")) == nil, "a folder, or nothing")
        let old = folder.appendingPathComponent("made")
        try! FileManager.default.createDirectory(at: old, withIntermediateDirectories: true)
        for (name, age) in [("old.png", 3.0), ("new.png", 1.0)] {
            let url = old.appendingPathComponent(name)
            try! Data().write(to: url)
            try! FileManager.default.setAttributes([.modificationDate: Date().addingTimeInterval(-age * 86400)], ofItemAtPath: url.path)
        }
        Out.tidy(old)
        same(try! FileManager.default.contentsOfDirectory(atPath: old.path), ["new.png"], "old ones go")
        let board = NSPasteboard(name: .init("sketch-checks-\(UUID().uuidString)"))
        defer { board.releaseGlobally() }
        that(Out.copy(image, dots: 144, to: board), "copies")
        that(board.data(forType: .png) != nil && board.data(forType: .tiff) != nil, "in both kinds")
        if case .picture(let data)? = Found.copied(board)?.what { same(Picture.open(data)?.dots, 144, "comes back") } else { that(false, "comes back") }
        board.clearContents()
        board.setString("words", forType: .string)
        that(Found.copied(board) == nil, "words are no picture")
        board.clearContents()
        board.writeObjects([file as NSURL])
        if case .file(let url)? = Found.copied(board)?.what { same(url.lastPathComponent, "Screenshot 1.png", "a copied file") } else { that(false, "a copied file") }
        let rest = Windows.Rest()
        same(rest.add(Data("{\"a\":1}\n{\"b\"".utf8)).count, 1, "one line")
        same(rest.add(Data(":2}\n".utf8)).first?["b"] as? Int, 2, "and the rest of the next")
    }

    static func paper() {
        let paper = Paper()
        let one = paper.add(mark(.number, [p(1, 1)])), two = paper.add(mark(.number, [p(2, 2)])), three = paper.add(mark(.number, [p(3, 3)]))
        same(paper.sheet.marks.map(\.words), ["1", "2", "3"], "numbers count")
        paper.change { $0.marks.removeAll { $0.id == two } }
        same(paper.sheet.marks.map(\.words), ["1", "2"], "and close up")
        paper.undo()
        same(paper.sheet.marks.map(\.words), ["1", "2", "3"], "undo")
        paper.redo()
        same(paper.sheet.marks.count, 2, "redo")
        paper.begin()
        for n in 0..<5 { paper.change(one) { $0.points[0].x = CGFloat(n * 10) } }
        paper.end()
        paper.undo()
        same(paper.mark(one)?.points[0].x, 1, "a whole pull is one step")
        that(paper.canRedo, "redo is there")
        paper.change(three) { $0.size = 99 }
        that(!paper.canRedo, "a new step ends it")
        paper.begin()
        paper.change(three) { $0.size = 5 }
        paper.forget()
        same(paper.mark(three)?.size, 99, "as if it had not begun")
        that(paper.isNew, "not kept yet")
        paper.kept = paper.sheet
        that(!paper.isNew, "kept")
    }

    // --- what is drawn

    static func painting() {
        let base = plain(400, 300)
        func made(_ marks: [Mark], crop: CGRect? = nil, on image: CGImage? = nil) -> CGImage { Painter.finish(image ?? base, Sheet(marks: marks, crop: crop))! }
        var box = mark(.box, [p(50, 50), p(150, 120)])
        box.style = .filled
        let filled = made([box])
        same(pixel(filled, 100, 80), [255, 59, 69], "a filled box")
        same(pixel(filled, 300, 250), [255, 255, 255], "and nothing beside it")
        let line = made([mark(.line, [p(10, 200), p(390, 200)])])
        that(pixel(line, 200, 200)[1] < 100, "a line")
        that(pixel(made([mark(.arrow, [p(10, 200), p(390, 200)])]), 385, 200)[1] < 100, "an arrow reaches its end")
        that(pixel(made([mark(.pen, [p(200, 200)])]), 200, 200)[1] < 100, "a dot")
        let cropped = made([box], crop: CGRect(x: 40, y: 40, width: 100, height: 60))
        same([cropped.width, cropped.height], [100, 60], "cropped")
        same(pixel(cropped, 20, 20), [255, 59, 69], "in the right place")
        same(pixel(cropped, 3, 3), [255, 255, 255], "from its corner")
        // What is hidden is gone: no black and white stripes, and it is not the average either.
        let stripes = plain(400, 300) { context in
            context.setFillColor(CGColor(gray: 0, alpha: 1))
            for n in 0..<100 { context.fill([CGRect(x: n * 4, y: 0, width: 2, height: 300)]) }
        }
        var hide = mark(.hide, [p(100, 100), p(300, 200)])
        hide.style = .blur
        let blurred = made([hide], on: stripes), row = (110..<290).map { pixel(blurred, $0, 150)[0] }
        that(row.max()! - row.min()! < 90 && zip(row, row.dropFirst()).allSatisfy { abs($0 - $1) < 12 }, "blurred stripes: \(row.min()!) to \(row.max()!)")
        that([100, 299].allSatisfy { ![0, 255].contains(pixel(blurred, $0, 101)[0]) }, "to its edge")
        that(Set((90..<100).map { pixel(blurred, $0, 150)[0] }) == [0, 255], "beside it nothing changes")
        hide.style = .cover
        same(pixel(made([hide], on: stripes), 201, 150), [23, 26, 31], "black")
        // The lens shows twice as big, but not what is hidden.
        var lens = mark(.lens, [p(200, 150), p(260, 150)], id: 2)
        let through = made([hide, lens], on: stripes)
        same(pixel(through, 200, 150), [23, 26, 31], "hidden in the lens too")
        lens.points = [p(60, 60), p(100, 60)]
        let bigger = (40..<80).map { pixel(made([lens], on: stripes), $0, 60)[0] }
        that(zip(bigger, bigger.dropFirst()).filter { ($0 > 127) != ($1 > 127) }.count <= 12, "twice as big")
        // Two lights: both are lit, also where they lie over each other.
        let lights = made([mark(.light, [p(50, 50), p(150, 150)]), mark(.light, [p(100, 100), p(200, 200)], id: 2)])
        same([pixel(lights, 60, 60), pixel(lights, 125, 125), pixel(lights, 190, 190)], [[255, 255, 255], [255, 255, 255], [255, 255, 255]], "lit")
        that(pixel(lights, 300, 250)[0] < 120, "dark around")
        for kind in Kind.allCases {
            for style in Tool.styles(kind).map(\.style) + (Tool.styles(kind).isEmpty ? [.plain] : []) {
                var one = mark(kind, kind.isSpot ? [p(200, 150)] : [p(120, 90), p(280, 200)])
                (one.style, one.words, one.size) = (style, kind == .text ? "Hello" : kind == .stamp ? "🔥" : "1", Measure(CGSize(width: 400, height: 300)).size(kind, 1))
                let image = made([one], on: stripes), room = Painter.bounds(one, 1).insetBy(dx: -14, dy: -14)
                var inside = 0, outside = 0
                for x in stride(from: 0, to: 400, by: 7) { for y in stride(from: 0, to: 300, by: 7) where pixel(image, x, y) != (x % 4 < 2 ? [0, 0, 0] : [255, 255, 255]) { if room.contains(p(CGFloat(x), CGFloat(y))) { inside += 1 } else { outside += 1 } } }
                that(kind == .light ? outside > 100 : inside > 0 && outside == 0, "\(kind) \(style) is drawn where it says: \(inside) in, \(outside) out")
                that(Painter.hit(one, kind == .number || kind == .stamp ? p(200, 150) : kind == .lens ? p(130, 95) : kind == .text ? p(210, 160) : Painter.lines(one, 1).first?.first ?? p(200, 150), near: 4, unit: 1), "\(kind) \(style) can be picked")
            }
        }
        // Half of a line that draws itself.
        let canvas = Painter.canvas(CGSize(width: 400, height: 300))!
        canvas.translateBy(x: 0, y: 300)
        canvas.scaleBy(x: 1, y: -1)
        Painter(CGSize(width: 400, height: 300)).paint([Moment(mark: mark(.line, [p(0, 150), p(400, 150)]), drawn: 0.5)], in: canvas)
        let half = canvas.makeImage()!
        that(pixel(half, 100, 150)[0] > 200 && pixel(half, 300, 150)[0] == 0, "half a line")
    }

    // --- the hand

    static func board(_ image: CGImage) -> Board {
        let board = Board(Paper(), size: CGSize(width: image.width, height: image.height), base: image)
        board.frame = NSRect(x: 0, y: 0, width: 836, height: 620)
        board.layoutSubtreeIfNeeded()
        return board
    }
    static func pull(_ board: Board, _ from: CGPoint, _ to: CGPoint, even: Bool = false) {
        board.down(board.onView(from), even: even)
        for n in 1...8 { board.drag(board.onView(Shape.between(from, to, CGFloat(n) / 8)), even: even) }
        board.up(board.onView(to))
    }

    static func hand() {
        let board = board(plain(800, 600)), paper = board.paper
        near(Double(board.scale), 1, 0.001, "as big as it is")
        pull(board, p(100, 100), p(300, 200))
        same(paper.sheet.marks.count, 1, "one arrow")
        same(paper.sheet.marks[0].kind, .arrow, "is an arrow")
        that(Shape.distance(paper.sheet.marks[0].points[1], p(300, 200)) < 0.5, "to where the hand went")
        that(board.picked == paper.sheet.marks[0].id, "and picked")
        pull(board, p(200, 150), p(200, 250))
        same(paper.sheet.marks[0].points.count, 3, "its middle bends it")
        pull(board, p(100, 100), p(50, 120))
        that(Shape.distance(paper.sheet.marks[0].points[0], p(50, 120)) < 0.5, "its end moves")
        paper.undo()
        that(Shape.distance(paper.sheet.marks[0].points[0], p(100, 100)) < 0.5, "and back")
        board.down(board.onView(p(600, 500)))
        board.up(board.onView(p(600, 500)))
        same(board.picked, nil, "a click beside it lets go")
        same(paper.sheet.marks.count, 1, "and draws nothing")
        board.tool = .draw(.box)
        pull(board, p(400, 100), p(500, 130), even: true)
        same(paper.sheet.marks[1].points, [p(400, 100), p(500, 200)], "even sides with shift")
        pull(board, p(500, 200), p(350, 80))
        same(Shape.rect(paper.sheet.marks[1].points[0], paper.sheet.marks[1].points[1]), CGRect(x: 350, y: 80, width: 50, height: 20), "a corner pulled over to the other side")
        board.tool = .draw(.number)
        for x in [100, 200] { board.down(board.onView(p(CGFloat(x), 400))); board.up(board.onView(p(CGFloat(x), 400))) }
        same(paper.sheet.marks.suffix(2).map(\.words), ["1", "2"], "numbers")
        pull(board, p(300, 400), p(380, 450))
        same(paper.sheet.marks.last?.points.count, 2, "a number that points")
        let before = paper.sheet.marks.count
        board.tool = .draw(.pen)
        pull(board, p(500, 300), p(700, 500))
        same(paper.sheet.marks.count, before + 1, "ink")
        same(board.picked, nil, "ink is not picked")
        // The hand goes round and stands still.
        let ring = (0...40).map { p(200 + 60 * cos(CGFloat($0) / 40 * 2 * .pi), 250 + 60 * sin(CGFloat($0) / 40 * 2 * .pi)) }
        board.down(board.onView(ring[0]))
        ring.dropFirst().forEach { board.drag(board.onView($0)) }
        board.straighten()
        board.up(board.onView(ring[40]))
        same(paper.sheet.marks.last?.kind, .oval, "round ink becomes a circle")
        paper.undo()
        same(paper.sheet.marks.count, before + 1, "in one step")
        // Words.
        board.tool = .draw(.text)
        board.down(board.onView(p(100, 500)))
        that(board.isTyping, "a click starts words")
        board.write(false)
        same(paper.sheet.marks.count, before + 1, "no words, no mark")
        board.down(board.onView(p(100, 500)))
        let field = board.subviews.compactMap { $0 as? NSTextView }.first!
        field.string = "Look here"
        field.delegate?.textDidChange?(Notification(name: NSText.didChangeNotification, object: field))
        board.write(true)
        same(paper.sheet.marks.last?.words, "Look here", "words")
        let room = Painter.room(paper.sheet.marks.last!), high = paper.sheet.marks.last!.size
        pull(board, p(room.maxX, room.maxY), p(room.minX + room.width * 2, room.minY + room.height * 2))
        that(abs(paper.sheet.marks.last!.size - high * 2) < high * 0.15, "twice as big")
        paper.undo()
        paper.undo()
        same(paper.sheet.marks.count, before + 1, "words are one step")
        // Moved, and never outside when it is new.
        board.tool = .draw(.box)
        pull(board, p(700, 500), p(2000, 2000))
        same(paper.sheet.marks.last?.points[1], p(800, 600), "not outside of the picture")
        board.tool = .pick
        pull(board, p(100, 100), p(110, 130))
        that(Shape.distance(paper.sheet.marks[0].points[0], p(110, 130)) < 1.5, "moved by its line: \(paper.sheet.marks[0].points[0])")
        // Crop.
        board.tool = .crop
        pull(board, p(100, 100), p(500, 400))
        same(paper.sheet.crop, CGRect(x: 100, y: 100, width: 400, height: 300), "crop")
        pull(board, p(300, 200), p(900, 200))
        same(paper.sheet.crop, CGRect(x: 400, y: 100, width: 400, height: 300), "slides to the edge")
        pull(board, p(800, 400), p(700, 300))
        same(paper.sheet.crop, CGRect(x: 400, y: 100, width: 300, height: 200), "by its corner")
        board.tool = .pick
        near(Double(board.onPaper(p(418, 310)).x), 550, 1, "only the crop is shown")
        board.closer(4)
        near(Double(board.closeness), 4, 0.001, "closer")
        board.closer(0.1)
        near(Double(board.closeness), 1, 0.001, "never further away than all of it")
    }

    static func reading() async {
        let page = page()
        look(page, "page")
        let places = try! Private.find(page)
        that(places.count >= 3, "private things on a page: \(places.count)")
        that(places.contains { $0.intersects(CGRect(x: 250, y: 250, width: 300, height: 40)) }, "the address")
        that(!places.contains { $0.intersects(CGRect(x: 60, y: 40, width: 600, height: 60)) }, "not its title")
        let words = try! Private.words(page)
        that(words.contains("Quarterly") && words.contains("alex@acme.com"), "its words: \(words)")
        let sheet = Sheet(marks: places.map { var one = mark(.hide, [$0.origin, p($0.maxX, $0.maxY)]); one.style = .blur; return one })
        let hidden = Painter.finish(page, sheet)!, after = try! Private.words(hidden)
        that(!after.contains("alex") && !after.contains("4242") && after.contains("Quarterly"), "after hiding: \(after)")
    }

    /// Something like an app's window.
    static func page() -> CGImage {
        plain(1400, 900, 0.97) { context in
            context.setFillColor(CGColor(gray: 1, alpha: 1))
            context.fill([CGRect(x: 40, y: 130, width: 1320, height: 730)])
            func say(_ words: String, _ x: CGFloat, _ y: CGFloat, _ size: CGFloat, _ weight: NSFont.Weight = .regular, _ gray: CGFloat = 0.15) {
                Painter.write(NSAttributedString(string: words, attributes: [.font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: NSColor(white: gray, alpha: 1)]), at: p(x, y), context)
            }
            say("Quarterly report", 60, 40, 46, .bold)
            for (n, line) in [("Name", "Alex Morgan"), ("Email", "alex@acme.com"), ("Card", "4242 4242 4242 4242"), ("Phone", "+49 30 901820"), ("Plan", "Team, 12 seats"), ("Next bill", "14 January")].enumerated() {
                say(line.0, 80, 170 + CGFloat(n) * 80, 28, .medium, 0.5)
                say(line.1, 260, 170 + CGFloat(n) * 80, 28)
            }
            for n in 0..<7 {
                context.setFillColor(CGColor(srgbRed: 0.36, green: 0.52, blue: 0.95, alpha: 1))
                context.fill([CGRect(x: 780 + n * 76, y: 640 - n * 55, width: 48, height: 60 + n * 55)])
            }
            context.setFillColor(CGColor(srgbRed: 0.1, green: 0.7, blue: 0.5, alpha: 1))
            context.addPath(Painter.soft(CGRect(x: 1080, y: 760, width: 230, height: 64), 32))
            context.fillPath()
            say("Download", 1130, 774, 28, .semibold, 1)
        }
    }

    // --- videos

    /// 3 seconds, 30 pictures a second, each a little lighter than the one before, with a quiet tone.
    static func film(_ wide: Int = 640, _ high: Int = 400, turned: Bool = false, name: String = "film", block: Range<Int>? = nil, about: [String: Any] = [:]) async -> URL {
        let url = folder.appendingPathComponent(name + ".mov")
        let writer = try! AVAssetWriter(outputURL: url, fileType: .mov)
        let picture = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: wide, AVVideoHeightKey: high].merging(about) { $1 })
        if turned { picture.transform = CGAffineTransform(rotationAngle: .pi / 2).translatedBy(x: 0, y: -CGFloat(high)) }
        let feed = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: picture, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: wide, kCVPixelBufferHeightKey as String: high])
        let sound = AVAssetWriterInput(mediaType: .audio, outputSettings: [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 44100, AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 64000])
        (picture.expectsMediaDataInRealTime, sound.expectsMediaDataInRealTime) = (true, true)
        writer.add(picture)
        writer.add(sound)
        writer.startWriting()
        writer.startSession(atSourceTime: .zero)
        let format = AVAudioFormat(standardFormatWithSampleRate: 44100, channels: 1)!
        for n in 0..<90 {
            while !picture.isReadyForMoreMediaData, writer.status == .writing { try! await Task.sleep(nanoseconds: 2_000_000) }
            guard writer.status == .writing else { that(false, "the test video \(name): \(String(describing: writer.error))"); break }
            var buffer: CVPixelBuffer?
            CVPixelBufferPoolCreatePixelBuffer(nil, feed.pixelBufferPool!, &buffer)
            CVPixelBufferLockBaseAddress(buffer!, [])
            memset(CVPixelBufferGetBaseAddress(buffer!), Int32(30 + n * 2), CVPixelBufferGetDataSize(buffer!))
            if let block {                                    // (bright from top to bottom)
                let raw = CVPixelBufferGetBaseAddress(buffer!)!, row = CVPixelBufferGetBytesPerRow(buffer!)
                memset(raw, 20, CVPixelBufferGetDataSize(buffer!))
                for y in 0..<high { memset(raw + y * row + block.lowerBound * 4, 250, block.count * 4) }
            }
            CVPixelBufferUnlockBaseAddress(buffer!, [])
            feed.append(buffer!, withPresentationTime: CMTime(value: Int64(n), timescale: 30))
            let pcm = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 1470)!
            pcm.frameLength = 1470
            for k in 0..<1470 { pcm.floatChannelData![0][k] = 0.2 * sin(Float(n * 1470 + k) * 0.06) }
            var block: CMSampleBuffer?, about = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 44100), presentationTimeStamp: CMTime(value: Int64(n * 1470), timescale: 44100), decodeTimeStamp: .invalid)
            CMSampleBufferCreate(allocator: nil, dataBuffer: nil, dataReady: false, makeDataReadyCallback: nil, refcon: nil, formatDescription: format.formatDescription, sampleCount: 1470, sampleTimingEntryCount: 1, sampleTimingArray: &about,
                                 sampleSizeEntryCount: 0, sampleSizeArray: nil, sampleBufferOut: &block)
            CMSampleBufferSetDataBufferFromAudioBufferList(block!, blockBufferAllocator: nil, blockBufferMemoryAllocator: nil, flags: 0, bufferList: pcm.audioBufferList)
            while !sound.isReadyForMoreMediaData, writer.status == .writing { try! await Task.sleep(nanoseconds: 2_000_000) }
            sound.append(block!)
        }
        picture.markAsFinished()
        sound.markAsFinished()
        await writer.finishWriting()
        return url
    }

    static func videos() async {
        let url = await film(), clip = try! await Clip.open(url)
        near(clip.seconds, 3, 0.05, "3 seconds")
        same(clip.size, CGSize(width: 640, height: 400), "its size")
        that(clip.sounds, "it has sound")
        let at = await clip.still(1)!
        near(Double(pixel(at, 300, 200)[0]), Double(pixel(await clip.still(1.01)!, 300, 200)[0]), 3, "a picture at a time")

        // One arrow for which the video waits, a box beside it, a hidden place, a cut and a crop.
        var arrow = mark(.arrow, [p(100, 200), p(500, 200)], from: 1, to: 2.5, holds: true)
        arrow.size = 20
        var box = mark(.box, [p(200, 60), p(300, 120)], from: 0.5, to: 0.9, id: 2)
        box.style = .filled
        var hide = mark(.hide, [p(400, 300), p(600, 380)], from: 0, to: 3, id: 3)
        hide.style = .cover
        now("a video")
        let sheet = Sheet(marks: [arrow, box, hide], crop: CGRect(x: 40, y: 20, width: 580, height: 371), trim: 0.2...2.6)
        let place = folder.appendingPathComponent("made.mp4"), job = Clip.Job()
        var told = 0.0
        do { try await clip.make(sheet, to: place, job: job) { told = max(told, $0) } } catch { that(false, "makes a video: \(error)"); return }
        let made = try! await Clip.open(place)
        near(made.seconds, 2.4 + 1.5, 0.06, "cut, and longer by the time it waits")
        same(made.size, CGSize(width: 580, height: 370), "cropped, with even sides")
        that(made.sounds, "its sound is there")
        that(told > 0, "tells how far it is")
        func color(_ time: Double, _ x: Int, _ y: Int) async -> [Int] { pixel(await made.still(time)!, x, y) }
        let red = { (c: [Int]) in c[0] > 200 && c[1] < 120 && c[2] < 130 }
        that(red(await color(0.5, 210, 70)), "the box shows")
        for time in [0.1, 1.0] { that(!red(await color(time, 210, 70)), "only when it should") }
        that(red(await color(1.6, 200, 180)), "the arrow shows")
        for time in [0.7, 2.6] { that(!red(await color(time, 200, 180)), "only then") }
        let early = await color(0.9, 420, 180), late = await color(2.0, 420, 180)
        that(!red(early) && red(late), "it draws itself, from its tail: \(early), \(late)")
        near(Double(await color(1.0, 20, 340)[0]), Double(await color(2.2, 20, 340)[0]), 3, "the video waits")
        that(await color(3.0, 20, 340)[0] > (await color(2.2, 20, 340)[0]) + 20, "and goes on")
        for time in stride(from: 0.0, to: 3.8, by: 0.3) { that((await color(time, 460, 320)).allSatisfy { $0 < 60 }, "hidden at \(time)") }
        look(await made.still(2.2), "video")

        now("a phone's video")
        // The other way round: a phone's video, with a blurred place.
        let phone = try! await Clip.open(await film(480, 320, turned: true, name: "phone"))
        same(phone.size, CGSize(width: 320, height: 480), "upright")
        var corner = mark(.box, [p(0, 0), p(80, 60)], from: 0, to: 3)
        corner.style = .filled
        var blur = mark(.hide, [p(200, 400), p(300, 470)], from: 0, to: 3, id: 2)
        blur.style = .blur
        let upright = folder.appendingPathComponent("phone.mp4")
        do {
            try await phone.make(Sheet(marks: [corner, blur]), to: upright, job: Clip.Job()) { _ in }
            let there = try await Clip.open(upright)
            same(there.size, CGSize(width: 320, height: 480), "stays upright")
            that(red(pixel(await there.still(1)!, 20, 20)), "its corner is at the top left")
            near(there.seconds, phone.seconds, 0.05, "as long")
        } catch { that(false, "a phone's video: \(error)") }

        // Pixels that aren't square, and an edge that isn't seen: what is hidden where the user saw it is hidden in the new video.
        let kinds: [(String, [String: Any])] = [
            ("wide pixels", [AVVideoPixelAspectRatioKey: [AVVideoPixelAspectRatioHorizontalSpacingKey: 4, AVVideoPixelAspectRatioVerticalSpacingKey: 3]]),
            ("an edge", [AVVideoCleanApertureKey: [AVVideoCleanApertureWidthKey: 280, AVVideoCleanApertureHeightKey: 240, AVVideoCleanApertureHorizontalOffsetKey: 0, AVVideoCleanApertureVerticalOffsetKey: 0]]),
            ("an edge on one side", [AVVideoCleanApertureKey: [AVVideoCleanApertureWidthKey: 280, AVVideoCleanApertureHeightKey: 200, AVVideoCleanApertureHorizontalOffsetKey: 20, AVVideoCleanApertureVerticalOffsetKey: -20]]),
        ]
        for (name, about) in kinds {
            now(name)
            let odd = try! await Clip.open(await film(320, 240, name: name, block: 200..<260, about: about)), seen = await odd.still(1)!
            func bright(_ image: CGImage) -> [Int] { (0..<image.width).filter { pixel(image, $0, image.height / 2)[0] > 90 } }
            let there = bright(seen), wide = CGFloat(seen.width)
            that(abs(CGFloat(seen.width) - odd.size.width) <= 1 && abs(CGFloat(seen.height) - odd.size.height) <= 1, "\(name): its size")
            that(there.count > 30, "\(name): the bright part is seen")
            guard let from = there.first, let to = there.last else { continue }
            // Its left half is hidden: what is left of it says that everything else is where it was.
            let half = CGFloat(from + to) / 2
            var cover = mark(.hide, [p(CGFloat(from) - 6, 0), p(half, odd.size.height)], from: 0, to: 3)
            cover.style = .cover
            let hidden = folder.appendingPathComponent(name + " hidden.mp4")
            try! await odd.make(Sheet(marks: [cover], trim: 0...0.5), to: hidden, job: Clip.Job()) { _ in }
            let after = await (try! Clip.open(hidden)).still(0.2)!, left = bright(after)
            near(Double(after.width), Double(wide), 2, "\(name): as wide")
            near(Double(left.first ?? 0), Double(half), 4, "\(name): what is hidden is where the user saw it")
            near(Double(left.last ?? 0), Double(to), 3, "\(name): and the rest too")
        }

        let stopped = Clip.Job()
        stopped.stop()
        do { try await clip.make(sheet, to: folder.appendingPathComponent("no.mp4"), job: stopped) { _ in }; that(false, "stopped") } catch { that(error is CancellationError, "stopped") }
        let broken = folder.appendingPathComponent("broken.mp4")
        try! Data("nothing".utf8).write(to: broken)
        do { _ = try await Clip.open(broken); that(false, "a broken video") } catch { that(error is Clip.Wrong, "a broken video says so") }
        same(Clip.shape(CGSize(width: 5120, height: 2880), crop: nil).out, CGSize(width: 3840, height: 2160), "very large ones get smaller")
    }

    // --- the windows, never shown

    static func picture(_ window: NSWindow, _ name: String) {
        guard pictures != nil, let view = window.contentView else { return }
        view.layoutSubtreeIfNeeded()
        guard let made = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
        view.cacheDisplay(in: view.bounds, to: made)
        guard let front = made.cgImage, let context = Painter.canvas(CGSize(width: front.width, height: front.height)) else { return }
        context.setFillColor(Look.ground.cgColor)
        context.fill([CGRect(x: 0, y: 0, width: front.width, height: front.height)])
        context.draw(front, in: CGRect(x: 0, y: 0, width: front.width, height: front.height))
        look(context.makeImage(), name)
    }

    static func windows() async {
        let studio = Studio(), page = page()
        studio.ends = {}
        studio.data = folder.appendingPathComponent("own")
        let desk = Desk(studio, Found(Data(), key: "page"), .picture(Picture(image: page, dots: 144)), target: nil), board = desk.board
        desk.window.contentView?.layoutSubtreeIfNeeded()
        picture(desk.window, "desk-empty")
        pull(board, p(620, 480), p(860, 560))
        pull(board, Shape.between(p(620, 480), p(860, 560)), p(760, 470))
        desk.take(.draw(.box))
        pull(board, p(1060, 745), p(1330, 840))
        desk.take(.draw(.hide))
        for y in [245, 325, 405] { pull(board, p(255, CGFloat(y)), p(560, CGFloat(y) + 42)) }
        desk.take(.draw(.number))
        for (n, at) in [p(60, 190), p(60, 510)].enumerated() { board.down(board.onView(at)); board.up(board.onView(at)); same(board.paper.sheet.marks.last?.words, String(n + 1), "number") }
        desk.take(.draw(.stamp))
        board.down(board.onView(p(1300, 200)))
        board.up(board.onView(p(1300, 200)))
        desk.take(.draw(.marker))
        pull(board, p(62, 90), p(420, 90), even: true)
        desk.take(.draw(.text))
        board.down(board.onView(p(480, 610)))
        let field = board.subviews.compactMap { $0 as? NSTextView }.first!
        field.string = "This one is new"
        field.delegate?.textDidChange?(Notification(name: NSText.didChangeNotification, object: field))
        picture(desk.window, "desk-typing")
        board.write(true)
        picture(desk.window, "desk")
        look(Painter.finish(page, desk.paper.sheet), "made")
        for tool in Tool.all { desk.take(tool); picture(desk.window, "tool-\(tool.about.name)") }
        // The Edit button, on a picture in a chat.
        let shown = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 420, height: 270), styleMask: [.borderless], backing: .buffered, defer: true), sent = NSImageView(frame: NSRect(x: 0, y: 0, width: 420, height: 270))
        shown.isReleasedWhenClosed = false
        sent.image = NSImage(cgImage: page, size: NSSize(width: 420, height: 270))
        sent.imageScaling = .scaleAxesIndependently
        shown.contentView = sent
        let edit = Key.make("Edit", symbol: "pencil", .main, hint: "Edit this before you send it") {}
        edit.setFrameSize(Pill.size)
        edit.layer?.cornerRadius = Pill.size.height / 2
        edit.setFrameOrigin(NSPoint(x: 420 - Pill.size.width - 6, y: 270 - Pill.size.height - 6))
        sent.addSubview(edit)
        that(edit.attributedTitle.size().width + 32 <= Pill.size.width, "its word fits")
        picture(shown, "edit-button")
        // The keyboard.
        func press(_ letter: String, _ code: UInt16, _ held: NSEvent.ModifierFlags = []) {
            let event = NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: held, timestamp: 0, windowNumber: 0, context: nil, characters: letter, charactersIgnoringModifiers: letter, isARepeat: false, keyCode: code)!
            if held.contains(.command) { _ = desk.window.performKeyEquivalent(with: event) } else { desk.window.keyDown(with: event) }
        }
        for (letter, code, tool) in [("p", UInt16(35), Tool.draw(.pen)), ("b", 11, .draw(.hide)), ("v", 9, .pick), ("c", 8, .crop)] { press(letter, code); same(desk.board.tool, tool, "the key \(letter)") }
        press("\r", 36)
        same(desk.board.tool, .draw(.arrow), "Return ends the crop")
        let many = desk.paper.sheet.marks.count
        press("z", 6, .command)
        same(desk.paper.sheet.marks.count, many - 1, "undo by key")
        press("z", 6, [.command, .shift])
        same(desk.paper.sheet.marks.count, many, "redo by key")
        press("4", 21)
        same(desk.board.tint, .blue, "a colour by its number")
        board.pick(desk.paper.sheet.marks[0].id)
        let was = desk.paper.sheet.marks[0].points[0]
        press("", 124)
        that(desk.paper.sheet.marks[0].points[0].x > was.x, "an arrow key moves it")
        // Words have steps of their own, and the bin takes them too.
        let text = desk.paper.sheet.marks.count
        desk.take(.draw(.text))
        board.down(board.onView(p(200, 700)))
        let words = board.subviews.compactMap { $0 as? NSTextView }.first!
        words.insertText("Hello", replacementRange: NSRange(location: 0, length: 0))
        words.breakUndoCoalescing()
        words.insertText(" world", replacementRange: NSRange(location: 5, length: 0))
        desk.window.makeFirstResponder(words)
        press("z", 6, .command)
        that(board.isTyping && desk.paper.sheet.marks.count == text + 1, "⌘Z in a text only takes back what was typed")
        that(words.string != "Hello world", "which is less now: \(words.string)")
        press("z", 6, [.command, .shift])
        same(words.string, "Hello world", "and comes back")
        desk.remove()
        same(desk.paper.sheet.marks.count, text, "the bin takes a text that is being written")
        that(!board.isTyping, "which ends the writing")
        press("z", 6, .command)
        same(desk.paper.sheet.marks.count, text + 1, "and undo still works")
        press("z", 6, [.command, .shift])
        board.pick(desk.paper.sheet.marks[0].id)
        press("d", 2, .command)
        same(desk.paper.sheet.marks.count, many + 1, "a twin")
        press("", 51)
        same(desk.paper.sheet.marks.count, many, "and gone")
        // Every button fits, on the smallest window.
        desk.window.setContentSize(Desk.least)
        for tool in Tool.all {
            desk.take(tool)
            desk.window.contentView?.layoutSubtreeIfNeeded()
            for part in desk.window.contentView!.subviews where part is Flat {
                for view in part.subviews where !view.isHidden && view.frame.width > 0 {
                    that(view.frame.minX >= 0 && view.frame.maxX <= part.bounds.width + 0.5, "\(tool.about.name): all of it is seen: \(view.accessibilityLabel() ?? "") \(view.frame)")
                }
            }
        }
        var rough = desk.paper.sheet
        for n in rough.marks.indices { if Tool.styles(rough.marks[n].kind).contains(where: { $0.style == .rough }) { rough.marks[n].style = .rough }; if rough.marks[n].kind == .text { rough.marks[n].style = .hand } }
        rough.marks.append(mark(.lens, [p(1000, 480), p(1110, 480)], id: 77))
        rough.marks.append(mark(.light, [p(40, 130), p(1340, 850)], id: 78))
        look(Painter.finish(page, rough), "made-rough")

        let clip = try! await Clip.open(await film(1280, 720, name: "long")), first = await clip.still(0)
        let video = Desk(studio, Found(folder.appendingPathComponent("long.mov"))!, .video(clip, first), target: nil)
        video.window.contentView?.layoutSubtreeIfNeeded()
        video.go(1, exact: true)
        try! await Task.sleep(nanoseconds: 400_000_000)
        pull(video.board, p(300, 300), p(800, 400))
        same(video.paper.sheet.marks.first?.from, 1, "a mark begins where the video is")
        near(video.paper.sheet.marks.first?.to ?? 0, clip.seconds, 0.01, "and is not longer than the video")
        video.take(.draw(.hide))
        pull(video.board, p(900, 500), p(1200, 650))
        same(video.paper.sheet.marks.last.map { [$0.from, $0.to] }, [0, clip.seconds], "what is hidden is hidden from the beginning to the end")
        picture(video.window, "desk-video")
        video.start()
        for _ in 0..<40 where !video.isPlaying || video.board.isHidden { try! await Task.sleep(nanoseconds: 50_000_000) }
        try! await Task.sleep(nanoseconds: 1_200_000_000)
        that(video.isPlaying, "it plays")
        let few = video.paper.sheet.marks.count
        video.take(.draw(.box))
        video.start()
        pull(video.board, p(100, 100), p(200, 200))
        that(!video.isPlaying && video.paper.sheet.marks.count == few + 1, "drawing on it stops it")
        video.paper.undo()
        func titles(_ view: NSView) -> [String] { ((view as? NSButton).map { [$0.title] } ?? []) + view.subviews.flatMap(titles) }
        video.board.pick(video.paper.sheet.marks[0].id)
        that(titles(video.window.contentView!).contains("2 s"), "how long a mark shows")
        video.board.pick(video.paper.sheet.marks.last!.id)
        that(!titles(video.window.contentView!).contains("2 s"), "what is hidden has no such button")
        // While the new video is made, nothing changes.
        let before = video.paper.sheet
        that(video.isLosing, "it isn't saved yet")
        video.save()
        that(video.board.isLocked, "it is being made")
        pull(video.board, p(100, 100), p(200, 200))
        video.window.keyDown(with: NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: [], timestamp: 0, windowNumber: 0, context: nil, characters: "\u{7f}", charactersIgnoringModifiers: "\u{7f}", isARepeat: false, keyCode: 51)!)
        same(video.paper.sheet, before, "nothing can be changed meanwhile")
        for _ in 0..<2400 where video.board.isLocked { try! await Task.sleep(nanoseconds: 50_000_000) }
        that(!video.isLosing && FileManager.default.fileExists(atPath: folder.appendingPathComponent("long sketch.mp4").path), "it is saved")
        pull(video.board, p(100, 100), p(200, 200))
        that(video.isLosing, "after another mark it isn't")
        video.save()
        that(!video.windowShouldClose(video.window), "closing it stops that first")
        for _ in 0..<2400 where video.board.isLocked { try! await Task.sleep(nanoseconds: 50_000_000) }
        that(!video.isOver && video.isLosing, "and then it asks, as always")
        video.window.setContentSize(Desk.least)
        video.window.contentView?.layoutSubtreeIfNeeded()
        for part in video.window.contentView!.subviews where part is Flat {
            for view in part.subviews { that(view.frame.minX >= 0 && view.frame.maxX <= part.bounds.width + 0.5, "under a video all of it is seen: \(view.accessibilityLabel() ?? "") \(view.frame)") }
        }
        reel(clip)
        let whole = folder.appendingPathComponent("crop.png")                     // (in a folder of its own: what is saved goes beside it)
        try! Picture.data(page, dots: 144)!.write(to: whole)
        let cropped = Desk(studio, Found(whole)!, .picture(Picture(image: page, dots: 144)), target: nil)
        that(!cropped.isLosing, "nothing to lose")
        cropped.paper.change { $0.crop = CGRect(x: 10, y: 10, width: 300, height: 200) }
        that(cropped.isLosing, "a crop is something too")
        cropped.hide(faces: true)
        let own = NSPasteboard(name: .init("io.github.shivatmax.heymint.check.words.\(getpid())"))
        defer { own.releaseGlobally() }
        own.clearContents()
        (Desk.clipboard, cropped.board.tool) = (own, .draw(.text))
        cropped.copyWords()
        cropped.save()
        that(cropped.isLosing, "while it looks for private things, nothing leaves")
        for _ in 0..<200 where cropped.isLosing { try! await Task.sleep(nanoseconds: 50_000_000); cropped.save() }
        that(!cropped.isLosing, "and then it does")
        same(own.string(forType: .string), nil, "nor do the words")
        // Private things are found while a text is written: two steps, one for each.
        let steps = Desk(studio, Found(whole)!, .picture(Picture(image: page, dots: 144)), target: nil)
        steps.hide(faces: false)
        steps.take(.draw(.text))
        steps.board.down(steps.board.onView(p(480, 610)))
        let line = steps.board.subviews.compactMap { $0 as? NSTextView }.first!
        line.string = "see"
        line.delegate?.textDidChange?(Notification(name: NSText.didChangeNotification, object: line))
        func hides() -> Int { steps.paper.sheet.marks.filter { $0.kind == .hide }.count }
        for _ in 0..<600 where hides() == 0 { try! await Task.sleep(nanoseconds: 50_000_000) }
        that(hides() > 0 && steps.paper.sheet.marks.contains { $0.words == "see" }, "both are there")
        that(!steps.board.isTyping, "the text is finished")
        steps.paper.undo()
        that(hides() == 0 && steps.paper.sheet.marks.count == 1, "the first step back shows them, and leaves the text")
        steps.paper.undo()
        same(steps.paper.sheet.marks.count, 0, "the second takes the text")
        steps.copyWords()
        for _ in 0..<600 where own.string(forType: .string) == nil { try! await Task.sleep(nanoseconds: 50_000_000) }
        that(own.string(forType: .string)?.contains("Quarterly") == true, "the words of a picture")
        steps.window.close()
        cropped.window.close()
        let start = Start(studio, target: nil)
        start.draw()
        picture(start.window, "start")
        start.window.close()
        desk.paper.kept = desk.paper.sheet
        desk.window.close()
        video.paper.kept = video.paper.sheet
        video.window.close()
    }

    private static func reel(_ clip: Clip) {
        let paper = Paper(), reel = Reel(paper, seconds: 3, last: 2.96)
        reel.frame = NSRect(x: 0, y: 0, width: 320, height: Reel.high)          // (100 a second)
        var now = 0.0
        reel.onSeek = { time, _ in now = time; reel.now = time }
        func pull(_ from: CGPoint, _ to: CGPoint) { reel.down(from); reel.drag(Shape.between(from, to)); reel.drag(to); reel.up(to) }
        pull(p(60, 20), p(160, 20))
        near(now, 1.5, 0.02, "seek")
        pull(p(12, 20), p(60, 20))
        near(paper.sheet.trim?.lowerBound ?? 0, 0.5, 0.02, "cut from")
        pull(p(308, 20), p(210, 20))
        near(paper.sheet.trim?.upperBound ?? 0, 2, 0.05, "cut to")
        paper.undo()
        paper.undo()
        same(paper.sheet.trim, nil, "and undone")
        let id = paper.add(mark(.arrow, [p(0, 0), p(9, 9)], from: 1, to: 2))
        pull(p(150, 53), p(200, 53))
        near(paper.mark(id)!.from, 1.5, 0.03, "a bar moves")
        near(paper.mark(id)!.length, 1, 0.001, "and is as long")
        pull(p(258, 53), p(208, 53))
        near(paper.mark(id)!.to, 2, 0.04, "its end")
        paper.change(id) { ($0.from, $0.to, $0.holds) = (1, 3, true) }
        near(Times(paper.sheet.marks, cut: 0...3).length, 5, 0.001, "longer")
        reel.down(p(10 + 300 * 3 / 5 - 3, 53))
        reel.drag(p(10 + 300 * 2 / 4, 53))
        reel.up(p(160, 53))
        near(paper.mark(id)!.length, 1, 0.06, "a shorter wait")
    }

    // --- the two programs, with no window on the screen

    // --- the Edit button

    static func near() {
        for name in ["Remove file", "Close", "×", "Datei entfernen", "Delete attachment", "删除图片", "Supprimer l’image"] { that(Near.takesOut(name), "takes out: \(name)") }
        for name in ["", "Send", "Edit image", "Closed captions", "Download", "Explore", "Clearance"] { that(!Near.takesOut(name), "doesn't: \(name)") }

        func part(_ role: String, _ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ name: String = "", kind: String = "") -> Part {
            Part(element: AXUIElementCreateApplication(pid_t(100_000 + Int(x) * 7 + Int(y))), role: role, kind: kind, name: name, frame: CGRect(x: x, y: y, width: w, height: h))
        }
        let old = part("AXImage", 100, 100, 300, 200), new = part("AXImage", 100, 600, 150, 100), face = part("AXImage", 40, 100, 36, 36)
        let out = part("AXButton", 236, 594, 20, 20, "Remove"), close = part("AXButton", 10, 10, 14, 14, "Close", kind: "AXCloseButton"), send = part("AXButton", 230, 680, 30, 30, "Send")
        let before = Set([old, face].compactMap(\.element)), all = [face, old, send, close, out, new]
        same(Near.best(all, before: before, shape: 1.5)?.part.frame, new.frame, "the new one, not the one in the chat")
        same(Near.best([face, old, send], before: before, shape: 1.5)?.part.frame, nil, "an old one alone isn't it")
        same(Near.best([part("AXImage", 5, 5, 90, 90)], before: before, shape: 1.5)?.part.frame, nil, "nor is a new one of another shape")
        same(Near.best([part("AXImage", 100, 600, 60, 60), out.moved(150, 595)], before: [], shape: 3)?.part.frame.width, 60, "a cut-off small one with its button is")
        same(Near.best([part("AXImage", 5, 5, 12, 8)], before: [], shape: 1.5)?.part.frame, nil, "a symbol never is")
        that(Near.best(all, before: before, shape: 1.5)?.isSure == true, "and that is certain")
        that(Near.best(all, before: nil, shape: 1.5)?.isSure == false, "not when it can't be known what was there before")
        let two = all + [part("AXImage", 500, 600, 150, 100), part("AXButton", 636, 594, 20, 20, "Remove")]
        that(Near.best(two, before: before, shape: 1.5)?.isSure == false, "nor with two new ones")
        let cut = [part("AXImage", 100, 600, 60, 60), part("AXButton", 150, 594, 20, 20, "Remove file"), old, face]
        let field = CGRect(x: 90, y: 670, width: 500, height: 40)
        same(Near.best(cut, before: nil, shape: 1.5, field: field)?.part.frame.width, 60, "in an app that only just speaks: the only one that can be taken out")
        same(Near.best(cut, before: nil, shape: nil, field: field)?.part.frame.width, 60, "a video too")
        that(Near.best(cut + [part("AXImage", 300, 600, 60, 60), part("AXButton", 350, 594, 20, 20, "Remove file")], before: nil, shape: 1.5, field: field) == nil, "of two of them, none")
        that(Near.best(cut, before: nil, shape: 1.5) == nil && Near.best(cut, before: nil, shape: 1.5, field: field.offsetBy(dx: 0, dy: 300)) == nil, "nor one that isn't at the field")
        let link = [part("AXImage", 100, 580, 360, 80), part("AXButton", 446, 574, 20, 20, "Remove preview")]
        that(Near.best(link, before: nil, shape: 1.5, field: field) == nil, "nor the picture of a link")
        that(Near.best(cut, before: Set(cut.compactMap(\.element)), shape: 1.5) == nil, "nor one that is known to be from before")
        for title in ["Alex | Acme", "(3) Alex | Acme", "* Alex | Acme", "[12+] Alex | Acme", "Alex | 2 new items | Acme", "Alex | Acme - 10+ unread messages"] { same(Near.chat(title), "Alex | Acme", "the same chat: \(title)") }
        same(Near.chat("Alex (DM) - Acme - 2 neue Elemente - Slack"), "Alex (DM) - Acme - Slack", "in other languages too")
        for (one, two) in [("Chat | Alex | Teams", "Chat | Sam | Teams"), ("Discord | @alex", "(1) Discord | #general | Acme"), ("Channel 1 - Acme", "Channel 2 - Acme"), ("Alex-Ray | Acme", "Alex | Acme"),
                           ("Chat | 360 Review | Teams", "Chat | 2 Factor | Teams"), ("Acme - 2025 Budget", "Acme - 2026 Budget"), ("[2025] Plan", "[2026] Plan"), ("Acme - 2 Newton", "Acme - 3 Newton"),
                           ("Mail - 14 Downing St - Re: new contract - Outlook", "Mail - 22 Baker St - Re: new contract - Outlook"), ("Room - 101 - What is new - Teams", "Room - 102 - What is new - Teams")] {
            that(Near.chat(one) != Near.chat(two), "not the same: \(one), \(two)")
        }
        that(Near.isEdited("Plan", "Plan — Edited") && Near.isEdited("Plan — Edited", "Plan"), "the same text, changed")
        that(!Near.isEdited("Note", "Note Two") && !Near.isEdited("", " — Edited") && !Near.isEdited("Plan — Edited", "Plan — Saved") && !Near.isEdited("Plan", "Plan — 2") && !Near.isEdited("Plan", "Plan — Budget"), "and others")
        that(Near.isEdited("Plan", "Plan — 編集済み") && Near.isEdited("Plan", "Plan — Modifié"), "in other languages")
        that(Near.best(two, before: Set(two.compactMap(\.element)), shape: 1.5) == nil, "of two old ones, none")
        same(Near.best(all, before: before, shape: nil)?.part.frame, new.frame, "a video by its button")
        same(Near.best(all, before: Set(all.compactMap(\.element)), shape: nil)?.part.frame, nil, "but only a new one")
        same(Near.remover(of: new.frame, all)?.name, "Remove", "its button")
        same(Near.remover(of: old.frame, all)?.name, nil, "no button")
        same(Near.remover(of: CGRect(x: 0, y: 0, width: 700, height: 500), all)?.name, nil, "never the window's own")
        let twin = part("AXImage", 260, 600, 150, 100), outTwin = part("AXButton", 396, 594, 20, 20, "Remove")
        same(Near.remover(of: new.frame, [new, twin, outTwin])?.name, nil, "nor the neighbour's")
        same(Near.remover(of: twin.frame, [new, twin, out, outTwin])?.frame, outTwin.frame, "each its own")

        let room = CGRect(x: 0, y: 30, width: 1400, height: 800), big = CGRect(x: 100, y: 100, width: 600, height: 400)
        let at = Pill.spot(big, beside: nil, in: room)
        that(big.contains(at) && at.maxX == big.maxX - 6 && at.minY == big.minY + 6, "in the top right corner")
        let x = CGRect(x: 670, y: 106, width: 24, height: 24)
        that(!Pill.spot(big, beside: x, in: room).intersects(x) && big.contains(Pill.spot(big, beside: x, in: room)), "beside the button that is there")
        let small = CGRect(x: 100, y: 600, width: 60, height: 60)
        that(!Pill.spot(small, beside: nil, in: room).intersects(small), "above a small one")
        for frame in [CGRect(x: -300, y: -200, width: 500, height: 300), CGRect(x: 1390, y: 20, width: 60, height: 60), CGRect(x: 0, y: 0, width: 1400, height: 900)] {
            for spot in [Pill.spot(frame, beside: nil, in: room), Pill.over(frame, in: room), Pill.corner(frame, in: room)] { that(room.contains(spot), "always on the screen \(frame)") }
        }

        let board = NSPasteboard(name: .init("io.github.shivatmax.heymint.check.watch.\(getpid())"))
        defer { board.releaseGlobally() }
        func copied(_ fill: () -> Void) -> Bool { board.clearContents(); fill(); return Watch.isPicture(board) }
        let file = folder.appendingPathComponent("watch.png"), words = folder.appendingPathComponent("watch.txt")
        try! Picture.data(plain(30, 20, 0.5), dots: 72)!.write(to: file)
        try! Data("a".utf8).write(to: words)
        that(copied { board.setData(try! Data(contentsOf: file), forType: .png) }, "a copied picture")
        that(copied { board.writeObjects([file as NSURL]) }, "a copied file")
        that(!copied { board.setString("hello", forType: .string) }, "words are not")
        that(!copied { board.setString("a table", forType: .string); board.setData(Data([1]), forType: .png) }, "nor a table with a picture of it")
        that(!copied { board.writeObjects([words as NSURL]) }, "nor another file")
        that(!copied { board.writeObjects([file as NSURL, words as NSURL]) }, "nor several")
        that(!copied { board.setData(Data([1]), forType: .png); board.setData(Data(), forType: .init("org.nspasteboard.ConcealedType")) }, "nor what is secret")
        that(Watch.isOut("com.apple.finder", []) && Watch.isOut("com.adobe.Photoshop", []) && Watch.isOut("a.b", ["a.b"]) && !Watch.isOut("com.tinyspeck.slackmacgap", []), "where it shows")
        same(Offer.shape(Found(file)!)?.shape, 1.5, "the shape of a file")
        that(Offer.shape(Found(Data([1, 2]), key: "x")) == nil, "and of nothing")
    }

    /// With a real second app. macOS only lets a program look into others when the user allowed it.
    static func otherApp() async {
        guard AXIsProcessTrusted() else { return print("  (another app: not allowed to look into other apps here)") }
        let app = Process(), to = Pipe(), from = Pipe()
        app.executableURL = Bundle.main.executableURL
        app.arguments = [StandIn.flag]
        (app.standardInput, app.standardOutput) = (to, from)
        try! app.run()
        defer { app.terminate() }
        func tell(_ words: String) { to.fileHandleForWriting.write(Data((words + "\n").utf8)) }
        func answer() -> String { String(decoding: from.fileHandleForReading.availableData, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines) }
        func wait(_ what: String, _ seconds: Double = 6, _ ready: () -> Bool) async {
            for _ in 0..<Int(seconds * 20) where !ready() { try! await Task.sleep(nanoseconds: 50_000_000) }
            that(ready(), what)
        }
        same(answer(), "open", "the other app is there")
        guard let running = NSRunningApplication(processIdentifier: app.processIdentifier) else { return that(false, "it runs") }
        let found = Found(Picture.data(plain(300, 200, 0.5), dots: 72)!, key: "other")
        var got: [Way] = [], overs = 0
        func offer(_ found: Found?, _ from: Offer.From) -> Offer { Offer(found, in: running, from: from, take: { got.append($1) }, over: { overs += 1 }) }
        func away(_ job: @escaping @Sendable () -> Bool) async -> Bool { await withCheckedContinuation { done in DispatchQueue.global().async { done.resume(returning: job()) } } }

        func gone(_ spot: Near.Spot) async -> Near.Old { await withCheckedContinuation { done in DispatchQueue.global().async { done.resume(returning: Near.takeOut(spot)) } } }
        func there() -> String { tell("there"); return answer() }

        var one = offer(found, .paste)
        try! await Task.sleep(nanoseconds: 250_000_000)
        same(one.place, nil, "no button before there is a picture")
        tell("attach")
        await wait("the button comes") { one.place != nil }
        let picture = CGRect(x: 220, y: 300, width: 240, height: 160)          // (from the bottom left, as it was put)
        that(one.place.map { picture.contains($0) } ?? false, "on the picture: \(one.place ?? .zero)")
        one.click()
        if case .swap(let spot)? = got.first {
            that(spot.picture != nil && spot.at == nil, "it knows the picture")
            same(await gone(spot), .out, "it is taken out")
            same(await gone(spot), .lost, "what isn't there can't be")
        } else { that(false, "the picture is to be exchanged") }
        same(overs, 1, "the button is gone after a click")

        one = offer(found, .paste)
        tell("attach")
        await wait("it comes again") { one.place != nil }
        tell("out")
        await wait("and goes with the picture") { overs == 2 && one.place == nil }

        got = []
        one = offer(found, .paste)
        tell("attach-stuck")
        await wait("a picture that stays") { one.place != nil }
        one.click()
        if case .swap(let spot)? = got.first { same(await gone(spot), .stays, "it says when the old one is still there") } else { that(false, "to be exchanged") }

        tell("out")
        one = offer(found, .drop(CGPoint(x: 5, y: 5)))
        await wait("where nothing was put in, there is no button") { overs == 4 }

        // Another picture of the same shape was in the message before.
        tell("out")
        tell("attach|b")
        try! await Task.sleep(nanoseconds: 200_000_000)
        got = []
        one = offer(found, .paste)
        try! await Task.sleep(nanoseconds: 300_000_000)
        that(one.place == nil, "the one from before isn't taken for the new one")
        tell("attach|a")
        await wait("the button on the new one") { one.place != nil }
        that(one.place.map { picture.contains($0) } ?? false, "not on the old one")
        one.click()
        if case .swap(let spot)? = got.first {
            same(await gone(spot), .out, "taken out")
            same(there(), "there b", "only the new one")
            same(await gone(spot), .lost, "and never another instead of it")
            same(there(), "there b", "which stays")
            // The app made its windows anew: the same picture, or another one at its place?
            var other = spot
            tell("attach|a")
            try! await Task.sleep(nanoseconds: 200_000_000)
            same(spot.chat, "Chat | Alex | Acme", "it knows the chat")
            tell("title|Chat | Sam | Acme")
            tell("out|b")
            same(there(), "there a", "one is left")
            same(await gone(other), .moved, "in another chat nothing goes")
            tell("title|(2) Chat | Alex | Acme - 3 new items")
            other.label = Near.Label(picture: "dog.png", button: "Remove dog.png")
            same(await gone(other), .stays, "nor when it is called something else")
            tell("attach|b")
            try! await Task.sleep(nanoseconds: 200_000_000)
            same(await gone(spot), .stays, "with several there is no guess")
            tell("out|b")
            same(there(), "there a", "it is still there")
            same(await gone(spot), .out, "the same one goes, whatever element it is now")
            tell("attach|b")
        } else { that(false, "to be exchanged") }
        // The app keeps the same element, and shows another chat's picture in it.
        tell("attach|a")
        got = []
        one = offer(found, .paste)
        tell("out|a")
        try! await Task.sleep(nanoseconds: 200_000_000)
        tell("attach|a")
        await wait("the button once more") { one.place != nil }
        tell("call|a|cat.png")                                 // (it has a name once it is sent to the server)
        try! await Task.sleep(nanoseconds: 700_000_000)
        one.click()
        if case .swap(let spot)? = got.first {
            same(spot.label.picture, "cat.png", "its name now")
            tell("title|Chat | Sam | Acme")
            same(there(), "there ab", "still there")
            same(await gone(spot), .moved, "the same element in another chat stays")
            tell("title|Chat | Alex | Acme")
            tell("call|a|dog.png")
            same(there(), "there ab", "still there")
            same(await gone(spot), .moved, "and so does another picture in it")
            tell("call|a|cat.png")
            same(there(), "there ab", "still there")
            same(await gone(spot), .out, "the right one goes")
        } else { that(false, "to be exchanged") }
        // Both were there before Mint looked: it can't know which one it is.
        tell("attach|a")
        try! await Task.sleep(nanoseconds: 200_000_000)
        got = []
        one = offer(found, .paste)
        await wait("the button is somewhere") { one.place != nil }
        that(one.place.map { !picture.contains($0) } ?? false, "but on none of them")
        one.click()
        if case .swap(let spot)? = got.first {
            same(await gone(spot), .stays, "so nothing is taken out")
            same(there(), "there ab", "both stay")
            var never = Near.Spot(pid: spot.pid, field: spot.field, chat: spot.chat)
            same(await gone(never), .stays, "a picture that was never found isn't called gone")
            never.chat = "Chat | Sam | Acme"
            same(await gone(never), .moved, "but in another chat nothing is pasted")
            never.chat = spot.chat
            tell("no-field")
            same(there(), "there ab", "still there")
            same(await gone(never), .moved, "nor when the field is gone")
            tell("field")
        } else { that(false, "to be exchanged") }
        tell("out")

        // The editor says where it goes, and everything fits.
        let studio = Studio()
        studio.ends = {}
        studio.data = folder.appendingPathComponent("own")
        for way in [Way.paste, .swap(Near.Spot()), .choose(Chooser(panel: .app(running.processIdentifier)))] {
            let desk = Desk(studio, found, .picture(Picture(image: plain(300, 200, 0.5), dots: 72)), target: running, way: way)
            desk.window.setContentSize(Desk.least)
            desk.window.contentView?.layoutSubtreeIfNeeded()
            let views = desk.window.contentView!.subviews.last!.subviews.filter { !$0.isHidden && $0.frame.width > 0 }.sorted { $0.frame.minX < $1.frame.minX }
            that(zip(views, views.dropFirst()).allSatisfy { $0.frame.maxX <= $1.frame.minX + 0.5 }, "nothing lies over another")
            Checks.picture(desk.window, "desk-back-\(views.count)-\((views.last as? Key)?.title.prefix(4) ?? "")")
            desk.window.close()
        }

        // Back to a sketch that is open: it still goes where it was to go.
        let kept = Desk(studio, found, .picture(Picture(image: plain(300, 200, 0.5), dots: 72)), target: running, way: .swap(Near.Spot()))
        kept.meant(for: running)
        if case .swap = kept.way {} else { that(false, "from the same app it is still exchanged") }
        kept.meant(for: running, .choose(Chooser(panel: .app(running.processIdentifier))))
        kept.meant(for: running)
        if case .paste = kept.way {} else { that(false, "a window that chose a file and is closed isn't kept") }
        kept.meant(for: running, .swap(Near.Spot()))
        kept.meant(for: nil)
        if case .paste = kept.way {} else { that(false, "from another place it isn't") }
        kept.window.close()
        studio.choose(.current)
        studio.choose(running)
        same(studio.start?.target?.processIdentifier, running.processIdentifier, "the small window follows to the app it was asked for from")
        studio.choose(nil)
        same(studio.start?.target?.processIdentifier, running.processIdentifier, "and keeps it otherwise")
        studio.start?.window.close()

        // In a text there is no button to take it out, but it is one character.
        let pid = running.processIdentifier
        got = []
        one = offer(found, .paste)
        tell("type|see ")
        tell("paste")
        await wait("the button on a picture in a text") { one.place != nil }
        that(one.place.map { $0.maxX < 500 } ?? false, "there, not in the corner of the window: \(one.place ?? .zero)")
        tell("type| ok")
        try! await Task.sleep(nanoseconds: 500_000_000)
        that(one.place != nil, "it stays while the user writes on")
        one.click()
        if case .swap(let spot)? = got.first {
            same(spot.at, 4, "it knows where")
            same(await gone(spot), .out, "the picture is picked")
            tell("type|NEW")
            tell("text")
            same(answer(), "text see NEW ok", "so that what comes next takes its place, and nothing else goes")
            same(await gone(spot), .lost, "it isn't there any more")
            tell("paste|big")
            var elsewhere = spot
            elsewhere.at = 7
            same(await gone(elsewhere), .lost, "nor is one of another size taken for it")
        } else { that(false, "to be exchanged") }

        // A text with a picture of the same shape right before the cursor, and an app that takes its time.
        tell("empty")
        tell("type|see ")
        tell("paste")
        try! await Task.sleep(nanoseconds: 200_000_000)
        got = []
        one = offer(found, .paste)
        try! await Task.sleep(nanoseconds: 400_000_000)
        tell("paste")
        tell("title|Chat | Alex | Acme — Edited")
        let first = one.place
        await wait("the button goes on to the new one") { one.place != nil && one.place != first }
        try! await Task.sleep(nanoseconds: 600_000_000)
        one.click()
        if case .swap(let spot)? = got.first {
            same(spot.at, 5, "the new one, not the one from before")
            var other = spot
            (other.at, other.count, other.isSure) = (4, 5, false)
            same(await gone(other), .stays, "if the new one came even later, the old one isn't taken for it")
            tell("title|Chat | Sam | Acme — Edited")
            tell("text")
            same(answer(), "text see **", "both are there")
            same(await gone(spot), .moved, "in another note nothing is picked")
            tell("title|Chat | Alex | Acme — Edited")
            tell("text")
            same(answer(), "text see **", "still both")
            same(await gone(spot), .out, "in the same one it is")
            tell("type|NEW")
            tell("text")
            same(answer(), "text see *NEW", "and only that one goes")
        } else { that(false, "to be exchanged") }

        // Between two of the same shape, and the app takes its time.
        tell("title|Chat | Alex | Acme")
        tell("empty")
        tell("paste"); tell("paste"); tell("go|1")
        try! await Task.sleep(nanoseconds: 200_000_000)
        got = []
        one = offer(found, .paste)
        try! await Task.sleep(nanoseconds: 500_000_000)
        tell("paste")
        try! await Task.sleep(nanoseconds: 700_000_000)
        one.click()
        if case .swap(let spot)? = got.first {
            that(spot.at == 1 && spot.isSure, "the new one is found by the text that has grown: \(spot.at ?? -1)")
            var early = spot
            (early.at, early.count, early.isSure) = (0, 2, false)
            same(await gone(early), .stays, "a click before that takes nothing out")
            same(await gone(spot), .out, "it is picked")
            tell("type|NEW")
            tell("text")
            same(answer(), "text *NEW*", "and only that one goes")
        } else { that(false, "to be exchanged") }

        // The new one comes late, and with a new line.
        tell("empty"); tell("paste")
        try! await Task.sleep(nanoseconds: 200_000_000)
        got = []
        one = offer(found, .paste)
        try! await Task.sleep(nanoseconds: 400_000_000)
        tell("type|x"); tell("paste")
        try! await Task.sleep(nanoseconds: 700_000_000)
        one.click()
        if case .swap(let spot)? = got.first {
            var early = spot
            (early.at, early.count, early.isSure) = (0, 1, false)
            same(await gone(early), .stays, "the one from before isn't taken for it")
            same(await gone(spot), .out, "but the new one is")
            tell("type|NEW")
            tell("text")
            same(answer(), "text *xNEW", "and only that one goes")
        } else { that(false, "to be exchanged") }

        // Right before one of the same shape, and the cursor goes on to that one at once. Then another note.
        tell("title|Chat | Alex | Acme")
        tell("empty")
        tell("paste"); tell("go|0"); tell("paste")
        try! await Task.sleep(nanoseconds: 200_000_000)
        got = []
        one = offer(found, .paste)
        await wait("the button on the new one") { one.place != nil }
        tell("go|2")
        try! await Task.sleep(nanoseconds: 700_000_000)
        tell("title|Note Two")
        try! await Task.sleep(nanoseconds: 700_000_000)
        one.click()
        if case .swap(let spot)? = got.first {
            same(spot.at, 0, "it stays there, wherever the cursor goes")
            same(await gone(spot), .moved, "in another note nothing is picked, however soon it was opened")
            tell("title|Chat | Alex | Acme")
            tell("text")
            same(answer(), "text **", "both are there")
            same(await gone(spot), .out, "in its own it is")
        } else { that(false, "to be exchanged") }
        let had = overs
        one = offer(found, .drop(CGPoint(x: 5, y: 5)))
        tell("empty"); tell("paste")
        await wait("a picture at the cursor isn't what was dropped elsewhere") { overs == had + 1 }
        that(one.place == nil, "so there is no button")
        tell("empty"); tell("paste")
        one = offer(found, .drop(CGPoint(x: 700, y: (NSScreen.screens.first?.frame.maxY ?? 0) - 225)))
        await wait("dropped in the empty part of the text, it has one") { one.place != nil }
        got = []
        one.click()
        if case .swap(let spot)? = got.first {
            same(await gone(spot), .stays, "but the app may have refused it, and this may be another: it stays")
        } else { that(false, "to be exchanged") }
        got = []
        one = offer(found, .drop(CGPoint(x: 700, y: (NSScreen.screens.first?.frame.maxY ?? 0) - 225)))
        await wait("once more") { one.place != nil }
        tell("paste")
        try! await Task.sleep(nanoseconds: 700_000_000)
        one.click()
        if case .swap(let spot)? = got.first {
            same(await gone(spot), .stays, "also when something came later")
        } else { that(false, "to be exchanged") }
        // Text after the picture, and no picture at the cursor until the app has put it in.
        tell("empty"); tell("type|hi "); tell("type| sig"); tell("go|3")
        try! await Task.sleep(nanoseconds: 200_000_000)
        got = []
        one = offer(found, .drop(CGPoint(x: 700, y: (NSScreen.screens.first?.frame.maxY ?? 0) - 225)))
        try! await Task.sleep(nanoseconds: 100_000_000)
        tell("paste")
        await wait("a button above a signature") { one.place != nil }
        one.click()
        if case .swap(let spot)? = got.first {
            that(spot.at == 3 && spot.isSure, "certain, as the text has grown")
            same(await gone(spot), .out, "so it can be exchanged")
        } else { that(false, "to be exchanged") }
        got = []
        tell("go|4")
        one = offer(found, .drop(CGPoint(x: 700, y: (NSScreen.screens.first?.frame.maxY ?? 0) - 225)))
        await wait("a button there too when the app was quicker") { one.place != nil }
        one.click()
        if case .swap(let spot)? = got.first { same(await gone(spot), .stays, "but nothing proves it") } else { that(false, "to be exchanged") }
        // Dropped on the picture at the cursor, and the app puts it somewhere else.
        let on = CGPoint(x: 240, y: (NSScreen.screens.first?.frame.maxY ?? 0) - 270)
        for isLate in [true, false] {
            // (the user writes on at once)
            tell("empty"); tell("paste")
            try! await Task.sleep(nanoseconds: 200_000_000)
            got = []
            one = offer(found, .drop(on))
            await wait("a button on it") { one.place != nil }
            tell("type|hello")
            if isLate { tell("go|0"); tell("paste"); tell("go|7") }                       // (and then the app puts it before the old one)
            try! await Task.sleep(nanoseconds: 2_600_000_000)
            one.click()
            if case .swap(let spot)? = got.first { same(await gone(spot), isLate ? .stays : .out, "written on, late: \(isLate)") } else { that(false, "to be exchanged") }

            tell("empty"); tell("paste"); tell("type| abc"); tell("go|1")
            try! await Task.sleep(nanoseconds: 200_000_000)
            got = []
            one = offer(found, .drop(on))
            await wait("a button on it") { one.place != nil }
            if isLate { tell("go|5"); tell("paste"); tell("go|1") }
            try! await Task.sleep(nanoseconds: isLate ? 500_000_000 : 2_600_000_000)
            if !isLate { tell("go|5"); tell("type| and more") }
            one.click()
            tell("text")
            same(answer(), isLate ? "text * abc*" : "text * abc and more", "the text")
            if case .swap(let spot)? = got.first { same(await gone(spot), isLate ? .stays : .out, "late: \(isLate)") } else { that(false, "to be exchanged") }
        }
        tell("empty")

        // The window that chooses a file.
        let place = folder.appendingPathComponent("choose", isDirectory: true)
        try! FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        for name in ["one.png", "two.png", "three.txt"] { try! Picture.data(plain(30, 20, 0.5), dots: 72)!.write(to: place.appendingPathComponent(name)) }
        tell("choose|" + place.path)
        await wait("the window is there") { Chooser.open(in: pid) != nil }
        guard let chooser = Chooser.open(in: pid) else { return }
        that(chooser.picked().allSatisfy { Found($0) == nil }, "no picture is picked")
        one = offer(nil, .chooser)
        try! await Task.sleep(nanoseconds: 700_000_000)
        same(one.place, nil, "so there is no button")
        that(await away { chooser.pick(place.appendingPathComponent("one.png")) }, "a file is picked from outside")
        await wait("the button comes") { one.place != nil }
        tell("chosen")
        same(answer(), "chosen one.png", "the app has it too")
        that(await away { chooser.pick(place.appendingPathComponent("three.txt")) }, "another file")
        await wait("that isn't a picture: no button") { one.place == nil }
        that(await away { chooser.pick(place.appendingPathComponent("one.png")) }, "back")
        await wait("and again") { one.place != nil }
        got = []
        one.click()
        if case .choose? = got.first {} else { that(false, "a new file is to be chosen") }
        try! Picture.data(plain(30, 20, 0.2), dots: 72)!.write(to: place.appendingPathComponent("one sketch.png"))
        that(await away { chooser.pick(place.appendingPathComponent("one sketch.png")) }, "a file that is only just there")
        tell("chosen")
        same(answer(), "chosen one sketch.png", "the app gets the new one")
        that(await away { chooser.pick(place.appendingPathComponent("none.png"), within: 0.5) } == false, "not one that isn't there")
        overs = 0
        one = offer(nil, .chooser)
        await wait("a button at it") { one.place != nil }
        one.end()
        overs = 0
        tell("busy|3.7")
        one = offer(nil, .chooser)
        await wait("a button too when the app is too busy to answer for a while", 12) { one.place != nil }
        tell("close")
        await wait("it goes with the window") { overs == 1 }
    }

    static func programs() async {
        func wait(_ what: String, _ ready: () -> Bool) async {
            for _ in 0..<100 where !ready() { try! await Task.sleep(nanoseconds: 50_000_000) }
            that(ready(), what)
        }
        let windows = Windows(), data = folder.appendingPathComponent("data")
        try! FileManager.default.createDirectory(at: data, withIntermediateDirectories: true)
        windows.data = data
        windows.wishes = ["close": true, "show": false, "save": "beside"]
        func shot(_ name: String) -> URL {
            let file = Sketch.out(data).appendingPathComponent(name)
            try! Picture.data(plain(300, 200, 0.8), dots: 144)!.write(to: file)
            return file
        }
        let one = shot("one.png")
        that(windows.send(["do": "shot", "file": one.path, "front": 0]), "the order is taken")
        await wait("and done") { windows.seen == ["one.png"] }
        that(!FileManager.default.fileExists(atPath: one.path), "the picture of the screen is not kept")
        let first = windows.pid
        that(first != nil, "it stays while there is a window")
        windows.send(["do": "shot", "file": shot("two.png").path, "front": 0])
        await wait("a second picture") { windows.seen == ["one.png", "two.png"] }
        same(windows.pid, first, "in the same program")
        if let first { kill(first, SIGKILL) }
        await wait("it is gone") { !windows.isOpen }
        that(windows.send(["do": "shot", "file": shot("three.png").path, "front": 0]), "after a crash it starts again")
        await wait("and works") { windows.seen.last == "three.png" }
        let second = windows.pid ?? 0
        windows.leave()
        await wait("without Mint, and nothing unfinished, it ends") { !windows.isOpen && kill(second, 0) != 0 }
        windows.send(["do": "settings"])
        await wait("with nothing to do it ends too") { !windows.isOpen }
        let mode = (try? FileManager.default.attributesOfItem(atPath: Sketch.out(data).path)[.posixPermissions] as? Int) ?? 0
        same(mode, 0o700, "nobody else can look into its folder")
    }
}

private extension Part {
    func moved(_ x: CGFloat, _ y: CGFloat) -> Part { var part = self; part.frame.origin = CGPoint(x: x, y: y); return part }
}
