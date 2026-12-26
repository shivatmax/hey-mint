// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Drives the parts of Mint Drops (mint-apps/drops) for tests/test_mint_drops.py, one name per run. It uses clipboards of its own, never the
// user's, and shows nothing on the screen. A failed check prints its line and ends with 1.

import AppKit

func expect(_ ok: Bool, _ words: String = "", line: Int = #line) {
    if !ok { print("line \(line): \(words)"); exit(1) }
}

@MainActor func text(_ words: String) -> Thing { Thing(kind: Words.kind(words), key: Board.hash("text", words), text: words, items: [[("public.utf8-plain-text", Data(words.utf8))]]) }

@MainActor func picture(_ wide: Int, _ high: Int, _ type: NSBitmapImageRep.FileType = .png) -> Data {
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: wide, pixelsHigh: high, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                               colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    rep.setColor(.systemTeal, atX: 1, y: 1)
    return rep.representation(using: type, properties: [:])!
}

@MainActor func pass(_ seconds: Double) { RunLoop.main.run(until: Date().addingTimeInterval(seconds)) }

@MainActor func until(_ seconds: Double, _ ready: () -> Bool) -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while !ready(), Date() < end { pass(0.02) }
    return ready()
}

MainActor.assumeIsolated {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)
    let start = Date(timeIntervalSinceReferenceDate: 1000), board = NSPasteboard.withUniqueName()
    let folder = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : ""
    @MainActor func at(_ seconds: Double) -> Date { start.addingTimeInterval(seconds) }
    let shelf = Shelf()
    @MainActor func names() -> [String] { shelf.things.map(\.text) }
    @MainActor func saw(_ words: String, _ seconds: Double) { let thing = text(words); shelf.saw(thing.key, thing, at: at(seconds)) }

    switch CommandLine.arguments[1] {
    case "forget":
        shelf.start(from: 0, at: start)
        expect(shelf.forget(at: start) == nil)
        saw("one", 10); saw("two", 40); saw("one", 70)
        expect(names() == ["one", "two"], "\(names())")                     // copied again: once, on top
        expect(shelf.forget(at: at(100)) == at(160))
        expect(shelf.forget(at: at(160)) == at(190) && names() == ["one"])
        shelf.keep = 600
        expect(shelf.forget(at: at(200)) == at(670))
        shelf.clear()
        expect(shelf.forget(at: at(201)) == nil)
        shelf.keep = 1000
        for n in 0..<40 { saw("n\(n)", 300 + 5 * Double(n)) }
        expect(shelf.things.count == Shelf.most && names().first == "n39")
        shelf.clear()
        for n in 0..<4 { shelf.saw(n + 1, Thing(kind: .picture, key: n + 1, text: "\(n)", items: [[("public.png", Data(count: 40_000_000))]]), at: at(600 + 5 * Double(n))) }
        expect(names() == ["3", "2"], "\(names())")                         // no more than fits
        shelf.saw(9, Thing(kind: .picture, key: 9, text: "huge", items: [[("public.png", Data(count: 120_000_000))]]), at: at(700))
        expect(names() == ["huge"])                                         // the last one always

    case "due":
        shelf.start(from: 0, at: start)
        expect(shelf.due == 0)
        saw("one", 10)
        expect(shelf.due == 0)                                              // copied and pasted: no drop
        saw("one", 20)
        expect(shelf.due == 0 && shelf.things.count == 1)                   // the same once more is still one
        saw("later", 80.5)
        expect(shelf.due == 0 && shelf.things.count == 2)                   // more than a minute between them
        saw("next", 140.5)
        expect(shelf.due == 3)
        shelf.forget(at: at(200.5))
        expect(names() == ["next"] && shelf.due == 1, "\(names())")         // it stays until the second one is forgotten
        shelf.forget(at: at(260.5))
        expect(shelf.due == 0)
        shelf.keep = 60                                                     // the shortest: the first is gone when the second is a second old
        saw("a", 270); saw("b", 329)
        shelf.forget(at: at(331))
        expect(names() == ["b"] && shelf.due == 1, "\(names())")
        shelf.keep = 120; shelf.clear()
        expect(shelf.due == 0)
        saw("mine", 400); saw("dictated", 410); saw("mine", 410.8)          // borrowed for a moment: not a second one
        expect(names() == ["mine"] && shelf.due == 0, "\(names())")
        var shot = Thing(kind: .picture, key: 5, files: ["/tmp/a.png"], shot: 5, size: [10, 10])
        shot.at = at(395)
        shelf.shot(shot)
        expect(shelf.due == 2)                                              // a screenshot counts, also one that is heard of late
        shelf.clear(); saw("a", 500); saw("b", 530); saw("b", 570)          // the second one copied again: the drop stays
        expect(names() == ["b", "a"] && shelf.due == 2, "\(shelf.due)")
        shelf.forget(at: at(625)); saw("b", 640)
        expect(names() == ["b"] && shelf.due == 1, "\(shelf.due)")
        shelf.clear(); saw("a", 700); shot.at = at(755); shelf.shot(shot); shot.key = 6; shot.at = at(763); shelf.shot(shot)
        expect(shelf.due == 2, "\(shelf.due)")                              // a screenshot that is saved again
        for (first, due) in [(false, 0), (true, 2)] {                       // a screenshot while dictation has the clipboard
            shelf.clear(); shelf.start(from: 1, at: at(800))
            if first { saw("real", 850) } else { shelf.saw(1, nil, at: at(850)) }
            saw("dictated", 900); shot.at = at(900.4); shelf.shot(shot)
            if first { saw("real", 900.8) } else { shelf.saw(1, nil, at: at(900.8)) }
            expect(shelf.things.count == (first ? 2 : 1) && shelf.due == due, "\(first) \(names()) \(shelf.due)")
        }

    case "borrowed":
        // Dictation: its words on the clipboard, a paste, and what was there is back.
        shelf.start(from: 0, at: start)
        saw("mine", 5)
        saw("dictated", 30); saw("mine", 30.8)
        expect(names() == ["mine"] && shelf.things[0].at == at(5), "\(names())")
        // Several in a row, one of them something the user had copied before.
        saw("other", 50); saw("mine", 60); saw("x", 65); saw("other", 65.7); saw("mine", 66.5)
        expect(names() == ["mine", "other"] && shelf.things[1].at == at(50) && shelf.things[0].at == at(60), "\(names())")
        // Two copies by hand, one after the other, are two.
        saw("a", 70); saw("b", 73); saw("a", 76)
        expect(names().prefix(2) == ["a", "b"], "\(names())")
        // A password was there, and an empty clipboard.
        shelf.saw(1, nil, at: at(80)); saw("said", 90); shelf.saw(1, nil, at: at(90.7))
        shelf.saw(0, nil, at: at(100)); saw("said", 110); shelf.saw(0, nil, at: at(110.7))
        expect(!names().contains("said"))
        // Cleared or forgotten meanwhile: it doesn't come back.
        saw("old", 200); saw("now", 205); saw("old", 210); shelf.clear(); saw("now", 210.7)
        expect(names() == [], "\(names())")

        // Borrowed and put back between two looks: Mint's mark says so, also when the old one was forgotten long ago. Copied by hand: it is there.
        shelf.clear(); shelf.start(from: text("private").key, at: at(300))
        let mine = text("private")
        shelf.saw(mine.key, mine, putBack: true, at: at(310))
        expect(names() == [], "\(names())")
        shelf.saw(mine.key, mine, at: at(320)); shelf.saw(mine.key, mine, putBack: true, at: at(330))
        expect(names() == ["private"] && shelf.things[0].at == at(320))
        shelf.saw(mine.key, mine, at: at(340))
        expect(shelf.things[0].at == at(340))
        saw("dictated", 350); shelf.saw(mine.key, mine, putBack: true, at: at(350.7))
        expect(names() == ["private"] && shelf.things[0].at == at(340), "\(names())")
        // Copied and dictated before the first look: what is put back is new, the dictated words go. The same when it is nothing to show.
        shelf.clear(); saw("said", 360); shelf.saw(text("unseen").key, text("unseen"), putBack: true, at: at(360.6))
        expect(names() == ["unseen"], "\(names())")
        saw("said", 370); shelf.saw(12345, nil, putBack: true, at: at(370.7))
        expect(names() == ["unseen"], "\(names())")
        shelf.clear()
        // Mint pastes several (marked as not to keep, so they all look the same), and puts back what was there.
        for (kept, hides) in [(true, true), (false, true), (true, false), (false, false)] {
            shelf.clear(); shelf.start(from: 0, at: at(379)); saw("first", 380)
            if !kept { shelf.clear() }
            for n in 0..<5 { hides ? shelf.saw(1, nil, at: at(390 + 0.5 * Double(n))) : saw("same", 390 + 0.5 * Double(n)) }
            shelf.saw(text("first").key, text("first"), putBack: true, at: at(392.5))
            expect(names() == (kept ? ["first"] : []) && (!kept || shelf.things[0].at == at(380)), "\(kept) \(hides) \(names())")
        }
        // The Mac was busy, and what is put back is seen late.
        shelf.clear(); saw("old", 393); shelf.clear(); saw("said", 396); shelf.saw(text("old").key, text("old"), putBack: true, at: at(397.8))
        expect(names() == [], "\(names())")
        // The same copied three times in a row, though it was forgotten before; and once more after others.
        shelf.clear(); for n in 0..<3 { saw("old", 398 + 0.3 * Double(n)) }
        expect(names() == ["old"] && shelf.things[0].at == at(398.6), "\(names())")
        saw("said", 398.9); saw("old", 399.2)
        expect(names() == ["old"] && shelf.things[0].at == at(398.6), "\(names())")
        for (n, words) in ["a", "b", "c", "d", "a"].enumerated() { saw(words, 400 + 1.2 * Double(n)) }
        expect(names().prefix(4) == ["a", "d", "c", "b"], "\(names())")      // by hand, but quickly

    case "words":
        let kinds: [(String, Thing.Kind)] = [
            ("Hi Alex", .text), ("https://example.com/a?b=c", .link), ("http://localhost:3000", .link), ("https://example.com and more", .text), ("https://", .text),
            ("mailto:alex@example.com", .text), ("#2FA9C9", .colour), ("#fff", .colour), ("#11223344", .colour), ("#general", .text), ("#12", .text), ("123456", .text),
            ("password: letmein", .secret), ("4111 1111 1111 1111", .secret), ("sk-" + "abcdefghijklmnop1234", .secret), ("ghp_" + "aB3dE5fG7hI9jK1lM3nO5pQ7rS9t", .secret),
            ("eyJhbGciOi.eyJzdWIiOi.SflKxwRJSM", .secret), ("-----BEGIN " + "PRIVATE KEY-----\nabc", .secret), ("Xk9#mQ2$vL7pR4wT8zB1nY6", .secret),
            ("9b2d8c1e4f6a7b8c9d0e1f2a3b4c5d6e7f8a9b0c", .text), ("550e8400-e29b-41d4-a716-446655440000", .text), ("~/Documents/Report2024Final.pdf", .text),
            ("alex.long.name.2024@Example.com", .text), ("東京タワー", .text), ("Tr0ub4dor&3", .secret), ("Summer2024!", .secret), ("k9#Lm2$pQ7!xR4vT", .secret), ("$userName1", .text), ("Room 12B!", .text),
            ("postgres://admin:S3cretPw9@db.example.com:5432/app", .secret), ("https://alex:S3cretPw9@example.com/x", .secret), ("https://example.com/Page1?Q=2&b=3", .link),
            ("Authorization: Bearer abcdefghijklmnop1234", .secret), ("items[0]&&Foo2(bar)", .text)]
        for (words, kind) in kinds { expect(Words.kind(words) == kind, "\(words): \(Words.kind(words))") }
        expect(Words.colour("#fff") == NSColor(srgbRed: 1, green: 1, blue: 1, alpha: 1))
        let began = Date()
        _ = Words.kind(String(repeating: "word 12 and some more, ", count: 400_000))
        expect(Date().timeIntervalSince(began) < 2)

    case "read":
        @MainActor func put(_ kinds: [(String, Data)]) {
            board.clearContents()
            let item = NSPasteboardItem()
            for (kind, data) in kinds { item.setData(data, forType: .init(kind)) }
            board.writeObjects([item])
        }
        board.clearContents()
        expect(Board.read(board).0 == 0 && Board.read(board).1 == nil)
        let words = ("public.utf8-plain-text", Data("Grüße".utf8))
        for mark in Board.hidden { put([words, (mark, Data())]); expect(Board.read(board).1 == nil, mark) }
        put([words, ("public.html", Data("<b>Gr</b>".utf8)), ("com.example.own", Data([1, 2])), ("public.tiff", picture(20, 20, .tiff))])
        var (key, thing) = Board.read(board)
        expect(thing?.kind == .text && thing?.text == "Grüße" && Set(thing!.items[0].map(\.0)) == ["public.utf8-plain-text", "public.html", "com.example.own"], "\(thing!.items[0].map(\.0))")
        expect(Paste.put(.thing(0), [thing!], on: board) && Board.read(board).0 == key && board.data(forType: .init("com.example.own")) == Data([1, 2]))
        put([words, (Board.putBack.rawValue, Data([1]))])
        expect(Board.read(board).0 == key && Board.read(board).1?.items[0].count == 1)                          // (the mark isn't passed on)
        put([("public.utf8-plain-text", Data(" \n ".utf8))])
        expect(Board.read(board).1 == nil)
        put([("com.example.own", Data([1]))])
        expect(Board.read(board).1 == nil)
        put([("public.png", picture(64, 32))])
        (key, thing) = Board.read(board)
        expect(thing?.kind == .picture && thing?.size == [64, 32])
        expect(Paste.put(.thing(0), [thing!], on: board) && Board.read(board).0 == key)
        expect(NSBitmapImageRep(data: board.data(forType: .tiff) ?? Data())?.pixelsWide == 64)                 // for apps that only take this
        put([("public.tiff", picture(300, 200, .tiff))])
        thing = Board.read(board).1
        expect(thing?.kind == .picture && thing?.size == [300, 200] && thing?.items[0][0].0 == "public.png" && thing!.weight < 30_000)
        expect(Picture.small(thing!, 100)?.width == 100)
        put([("public.png", picture(40, 30)), ("public.utf8-plain-text", Data("https://example.com/cat.png".utf8))])       // a browser's Copy Image
        thing = Board.read(board).1
        expect(thing?.kind == .picture && thing?.items[0].map(\.0) == ["public.png", "public.utf8-plain-text"])
        put([("public.png", Data("not a picture".utf8))])
        expect(Board.read(board).1 == nil)
        board.clearContents()
        board.writeObjects([URL(fileURLWithPath: "/etc/hosts") as NSURL, URL(fileURLWithPath: "/Library") as NSURL])
        expect(Board.read(board).1?.files == ["/etc/hosts", "/Library"] || Board.read(board).1?.files == ["/etc/hosts", "/Library/"], "\(Board.read(board).1!.files)")

    case "paste":
        var file = Thing(kind: .files, key: 1, files: ["/etc/hosts"]), other = Thing(kind: .files, key: 2, files: ["/Library", "/gone/away"])
        let shot = Thing(kind: .picture, key: 3, items: [[("public.png", picture(10, 10))]], size: [10, 10])
        let all = [text("one\n"), text("https://example.com"), shot, shot, file, other, text("last")]
        let steps = Paste.steps(all)
        expect(steps == [.text("one\nhttps://example.com"), .thing(2), .thing(3), .files(["/etc/hosts", "/Library", "/gone/away"]), .thing(6)], "\(steps)")
        expect(Paste.put(steps[0], all, on: board) && board.string(forType: .string) == "one\nhttps://example.com")
        expect(Paste.put(steps[3], all, on: board) && Board.read(board).1?.files.count == 2)
        file.files = ["/gone/away"]; other.files = []
        let count = board.changeCount
        expect(!Paste.put(.files(["/gone/away"]), [file], on: board) && board.changeCount == count)            // gone: the clipboard stays
        var saved = shot
        (saved.items, saved.files, saved.shot) = ([], ["/gone/away.png"], 5)
        expect(!Paste.put(.thing(0), [saved], on: board) && board.changeCount == count)
        saved.files = [folder + "/kept.png"]
        try! picture(12, 8).write(to: URL(fileURLWithPath: saved.files[0]))
        expect(Paste.put(.thing(0), [saved], on: board) && Board.read(board).1?.size == [12, 8])               // a screenshot goes in as a picture
        expect(Paste.putAll([all[0], shot, shot], on: board) && board.pasteboardItems?.count == 3)
        expect(Paste.putAll([all[0], all[1]], on: board) && board.string(forType: .string) == "one\nhttps://example.com")
        expect((0..<50).contains(Paste.vKey()))

    case "shots":
        let shots = Shots(folder)
        var seen: [Thing] = []
        shots.onShot = { seen.append($0); shelf.shot($0) }
        shots.onMoved = { shelf.moved($0) }
        @MainActor func save(_ name: String, mark: Bool, size: Int = 30) {
            let path = folder + "/" + name, first = folder + "/." + name
            try! picture(size, 20).write(to: URL(fileURLWithPath: first))
            if mark { setxattr(first, "com.apple.metadata:kMDItemIsScreenCapture", "1", 1, 0, 0) }
            rename(first, path)
        }
        save("Before.png", mark: true)
        shots.start()
        pass(0.6)
        expect(seen.isEmpty)
        save("Bildschirmfoto 2026.png", mark: true)
        expect(until(5) { seen.count == 1 } && seen[0].size == [30, 20] && seen[0].shot != nil, "\(seen)")
        save("CleanShot 1.png", mark: false, size: 31)
        expect(until(5) { seen.count == 2 })
        save("holiday.png", mark: false)
        try! Data("Screenshot".utf8).write(to: URL(fileURLWithPath: folder + "/Screenshot broken.png"))
        rename(folder + "/Before.png", folder + "/Screenshot renamed.png")
        try! FileManager.default.removeItem(atPath: folder + "/CleanShot 1.png")
        pass(1)
        expect(seen.count == 2, "\(seen.map(\.text))")
        rename(folder + "/Bildschirmfoto 2026.png", folder + "/better name.png")                              // the same one, somewhere else
        expect(until(5) { shelf.things.contains { $0.files[0].hasSuffix("better name.png") } } && shelf.things.count == 2)
        save("Screenshot same.png", mark: true, size: 50); expect(until(5) { seen.count == 3 }); shelf.clear()
        save("Screenshot same.png", mark: true, size: 51)                                                    // a script that always takes the same name
        expect(until(5) { seen.count == 4 } && shelf.things.count == 1, "\(seen.count)")
        shelf.clear(); shelf.shot(seen[0]); shelf.shot(seen[1]); shelf.moved({ var one = seen[0]; one.files = [folder + "/better name.png"]; return one }())
        save("better name.png", mark: true, size: 33)                                                         // edited and saved: still one
        expect(until(5) { shelf.things.contains { $0.size == [33, 20] } } && shelf.things.count == 2, "\(shelf.things)")
        save("better name.png", mark: true)
        expect(until(5) { !shelf.things.contains { $0.size == [33, 20] } })
        // The same picture by the clipboard at that moment is one thing, whichever comes first.
        let copy = Thing(kind: .picture, key: 77, items: [[("public.png", picture(30, 20))]], size: [30, 20])
        shelf.saw(77, copy)
        expect(shelf.things.count == 2)
        shelf.clear()
        shelf.saw(78, Thing(kind: .picture, key: 78, items: copy.items, size: [44, 20]))
        save("Screenshot 3.png", mark: true, size: 44)
        expect(until(5) { shelf.things.count == 1 && shelf.things[0].shot != nil }, "\(shelf.things)")
        shelf.clear()
        rename(folder + "/Screenshot 3.png", folder + "/forgotten.png")
        pass(0.8)
        expect(shelf.things.isEmpty)                                                                          // it stays forgotten
        let both = seen.count                                                                                 // Mint Shots saves a picture and copies it: the copy counts
        try! Data(contentsOf: URL(fileURLWithPath: folder + "/better name.png")).write(to: URL(fileURLWithPath: folder + "/.hidden"))
        setxattr(folder + "/.hidden", "app.heymint.copied", "1", 1, 0, 0)
        rename(folder + "/.hidden", folder + "/Screenshot 5.png")
        pass(0.8)
        expect(seen.count == both && shelf.things.isEmpty, "\(seen.map(\.text))")
        shots.stop()
        save("Screenshot 4.png", mark: true)
        pass(0.6)
        expect(shelf.things.isEmpty)

    case "watch":
        let watch = Watch(board)
        var changes: [String] = []
        watch.onChange = { changes.append(board.string(forType: .string) ?? "") }
        watch.start()
        @MainActor func copy(_ words: String) { board.clearContents(); board.setString(words, forType: .string) }
        copy("one")
        expect(until(6) { changes == ["one"] }, "\(changes)")
        copy("two"); copy("three")
        expect(until(6) { changes.last == "three" })
        let before = changes.count
        copy("own"); watch.mine()
        pass(1.2)
        expect(changes.count == before && watch.isMine, "\(changes)")
        board.clearContents()                                                  // emptied first, filled a moment later
        pass(0.9)
        board.setString("late", forType: .string)
        expect(until(6) { changes.last == "late" || changes.last == "" })

    case "place":
        guard let screen = NSScreen.main else { exit(0) }
        let room = Place.room(screen), size = Drop.size
        var place = Place()
        expect(abs(place.frame(size, on: screen).maxY - room.maxY) <= 1 && abs(place.frame(size, on: screen).midX - room.midX) <= 1)
        place = Place(NSRect(x: room.maxX + 50, y: room.minY + 100, width: size.width, height: size.height), on: screen)
        expect(place.x == 1 && room.contains(place.frame(size, on: screen).insetBy(dx: 1, dy: 1)))
        let url = URL(fileURLWithPath: folder)
        try! JSONEncoder().encode(place).write(to: url.appendingPathComponent("place.json"))
        expect(Drop(url).place == place)
        for bad in ["{\"x\": 7, \"y\": 1}", "nonsense"] {
            try! Data(bad.utf8).write(to: url.appendingPathComponent("place.json"))
            expect(Drop(url).place == Place())
        }

    case "tray":
        let tray = Tray()
        var chosen: [[String]] = [], closed = 0
        tray.onChoose = { chosen.append($0.map(\.text)) }
        tray.onClose = { closed += 1 }
        for n in 0..<7 { saw("thing \(n)", 5 * Double(n)) }
        _ = tray.view(shelf.things, minutes: 2, keyboard: true)
        expect(tray.cards.count == 7)
        _ = tray.key(20, "\"")                                                 // the key 3, on a French keyboard
        expect(chosen == [["thing 4"]], "\(chosen)")
        _ = tray.key(36, "\r")
        expect(chosen.last == ["thing 6"])                                     // Return: the first one
        _ = tray.key(124, ""); _ = tray.key(49, " "); _ = tray.key(18, "1"); _ = tray.key(21, "4"); _ = tray.key(21, "4")
        expect(chosen.count == 2 && tray.cards.map(\.picked) == [2, 1, nil, nil, nil, nil, nil], "\(tray.cards.map(\.picked))")
        _ = tray.key(36, "\r")
        expect(chosen.last == ["thing 5", "thing 6"])                          // in the order they were picked
        saw("new", 100)
        _ = tray.view(shelf.things, minutes: 2, keyboard: true)                // one more was copied: the picks stay
        expect(tray.cards.map(\.picked).prefix(4) == [nil, 2, 1, nil])
        _ = tray.key(53, "")
        expect(tray.picked.isEmpty)
        _ = tray.key(0, "a", command: true)
        expect(tray.picked.count == 8)
        _ = tray.view([], minutes: 2)
        expect(tray.cards.isEmpty && tray.picked.isEmpty && tray.key(36, "\r") && chosen.count == 3)

    default: expect(false, "no such check")
    }
    board.releaseGlobally()
    exit(0)
}
