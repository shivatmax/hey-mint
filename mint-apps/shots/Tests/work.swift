// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Drawing, choosing, keeping, reading and recordings: with pictures made here, in a folder and on a clipboard of their own.

import AppKit
import AVFoundation

/// A picture with something on it, y down.
func drawn(_ wide: Int, _ high: Int, _ back: NSColor = .white, _ draw: (CGContext) -> Void = { _ in }) -> CGImage {
    let context = Bits.context(wide, high)!
    context.setFillColor(back.cgColor)
    context.fill(CGRect(x: 0, y: 0, width: wide, height: high))
    context.translateBy(x: 0, y: CGFloat(high))
    context.scaleBy(x: 1, y: -1)
    draw(context)
    return context.makeImage()!
}
func text(_ words: String, at place: CGPoint, size: CGFloat = 28, _ color: NSColor = .black, in context: CGContext) {
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
    (words as NSString).draw(at: place, withAttributes: [.font: NSFont.systemFont(ofSize: size), .foregroundColor: color])
    NSGraphicsContext.restoreGraphicsState()
}
/// Red, green, blue and how clear, 0...255, y down.
func tone(_ image: CGImage, _ x: Int, _ y: Int) -> [Int] {
    let all = Bits.bytes(image)!, p = (y * image.width + x) * 4
    return [all[p + 2], all[p + 1], all[p], all[p + 3]].map(Int.init)
}
func close(_ a: [Int], _ b: [Int], by: Int = 12) -> Bool { zip(a, b).allSatisfy { abs($0 - $1) <= by } }

func markTests() {
    let page = drawn(400, 300) { text("secret words 1234", at: CGPoint(x: 60, y: 100), in: $0) }, painter = Painter(image: page, unit: 2)
    var sheet = Sheet()
    check(painter.result(sheet) === page, "nothing drawn: the very same picture")
    sheet.add(Mark(id: sheet.next, kind: .box, from: CGPoint(x: 300, y: 250), to: CGPoint(x: 200, y: 200)))
    var out = painter.result(sheet)!
    check(out.width == 400 && out.height == 300, "as big as before")
    check(close(tone(out, 250, 200), [255, 59, 48, 255], by: 25), "the box's upper edge is where it was drawn: \(tone(out, 250, 200))")
    check(close(tone(out, 250, 225), [255, 255, 255, 255]), "and its inside is free: \(tone(out, 250, 225))")
    check(tone(out, 250, 50) == [255, 255, 255, 255], "not upside down")

    // --- hidden is gone
    let box = CGRect(x: 50, y: 90, width: 300, height: 50)
    func hidden(_ words: String, _ back: NSColor = .white, _ ink: NSColor = .black) -> CGImage {
        let page = drawn(400, 300, back) { text(words, at: CGPoint(x: 60, y: 100), ink, in: $0) }
        var sheet = Sheet()
        sheet.add(Mark(id: 1, kind: .hide, from: box.origin, to: CGPoint(x: box.maxX, y: box.maxY)))
        return Painter(image: page, unit: 2).result(sheet)!
    }
    let one = hidden("secret words 1234"), two = hidden("other things 98"), none = hidden("")
    check(Bits.bytes(one)! == Bits.bytes(two)! && Bits.bytes(one)! == Bits.bytes(none)!, "what is hidden can't be told from any other words, or from none")
    var tones = Set<[Int]>()
    for x in stride(from: 55, to: 345, by: 10) { tones.insert(tone(one, x, 110)) }
    check(tones.count > 5, "it looks like tiles, not like an empty place: \(tones.count)")
    check(tone(one, 200, 80) == [255, 255, 255, 255] && tone(one, 200, 145) == [255, 255, 255, 255], "only there")
    let night = hidden("password", NSColor(srgbRed: 0.1, green: 0.1, blue: 0.12, alpha: 1), .white)
    check(tone(night, 100, 110).prefix(3).allSatisfy { $0 < 130 }, "dark on dark ground: \(tone(night, 100, 110))")
    var over = Sheet()
    over.add(Mark(id: 1, kind: .arrow, from: CGPoint(x: 60, y: 115), to: CGPoint(x: 340, y: 115)))
    over.add(Mark(id: 2, kind: .hide, from: box.origin, to: CGPoint(x: box.maxX, y: box.maxY)))
    check(close(tone(painter.result(over)!, 220, 115), [255, 59, 48, 255], by: 25), "an arrow stays above what is hidden")
    // Cut through a hidden place, on a ground: nothing comes back at an edge.
    over.cut = CGRect(x: 100, y: 95, width: 200, height: 40)
    over.marks.removeFirst()
    let words = Bits.bytes(painter.result(over)!)!, clean = Bits.bytes(Painter(image: drawn(400, 300), unit: 2).result(over)!)!
    check(words == clean, "cut and hidden: still nothing of the words")

    // --- cut and ground
    sheet = Sheet()
    sheet.cut = CGRect(x: 40, y: 20, width: 200, height: 100)
    out = painter.result(sheet)!
    check(out.width == 200 && out.height == 100, "cut to size")
    check(Bits.bytes(out)! == Bits.bytes(page.cropping(to: CGRect(x: 40, y: 20, width: 200, height: 100))!)!, "cut at the right place")
    sheet.ground = 1
    out = painter.result(sheet)!
    let margin = Int(painter.margin(sheet))
    check(out.width == 200 + 2 * margin && margin >= 56, "a ground gives it room: \(margin)")
    check(tone(out, 2, 2) != [255, 255, 255, 255] && tone(out, 2, 2)[3] == 255, "the ground is there")
    check(tone(out, margin + 100, margin + 5) == [255, 255, 255, 255], "and the picture on it")
    let deep = tone(out, margin + 100, margin + 100 + 14).reduce(0, +), high = tone(out, margin + 100, margin - 14).reduce(0, +)
    check(deep < high, "its shadow falls down: \(deep) \(high)")
    sheet.cut = CGRect(x: 900, y: 900, width: 50, height: 50)
    check(painter.kept(sheet) == painter.whole, "a cut that isn't in the picture counts for nothing")

    // --- where things are
    sheet = Sheet()
    sheet.add(Mark(id: 1, kind: .hide, from: CGPoint(x: 50, y: 50), to: CGPoint(x: 150, y: 150)))
    sheet.add(Mark(id: 2, kind: .arrow, from: CGPoint(x: 60, y: 60), to: CGPoint(x: 140, y: 140)))
    sheet.add(Mark(id: 3, kind: .box, from: CGPoint(x: 200, y: 50), to: CGPoint(x: 350, y: 200)))
    check(painter.mark(at: CGPoint(x: 100, y: 102), sheet, near: 8)?.id == 2, "the arrow on the hidden place")
    check(painter.mark(at: CGPoint(x: 70, y: 140), sheet, near: 8)?.id == 1, "the hidden place beside it")
    check(painter.mark(at: CGPoint(x: 201, y: 120), sheet, near: 8)?.id == 3, "a box by its line")
    check(painter.mark(at: CGPoint(x: 275, y: 120), sheet, near: 8) == nil, "not by its inside: something can be drawn in it")
    for n in 4...7 { sheet.add(Mark(id: n, kind: .number, from: CGPoint(x: n * 10, y: 250))) }
    check(sheet.number(6) == 3, "numbers count by themselves")
    sheet.marks.removeAll { $0.id == 5 }
    check(sheet.number(6) == 2 && sheet.next == 8, "and close up")
}

@MainActor
func canvasTests() {
    let page = drawn(800, 600), canvas = Canvas(Painter(image: page, unit: 2), Sheet())
    var steps: [Sheet] = []
    canvas.onChange = { steps.append($0) }
    func stroke(_ from: CGPoint, _ to: CGPoint, straight: Bool = false) { canvas.press(from); canvas.drag(CGPoint(x: (from.x + to.x) / 2, y: (from.y + to.y) / 2)); canvas.drag(to, straight: straight); canvas.release() }
    canvas.pick(.arrow)
    stroke(CGPoint(x: 100, y: 100), CGPoint(x: 300, y: 200))
    check(canvas.sheet.marks.count == 1 && canvas.sheet.marks[0].kind == .arrow && canvas.sheet.marks[0].to == CGPoint(x: 300, y: 200), "an arrow is drawn")
    check(steps == [Sheet()] && canvas.picked == 1, "one step back, and it is picked")
    stroke(CGPoint(x: 300, y: 200), CGPoint(x: 400, y: 100))
    check(canvas.sheet.marks.count == 1 && canvas.sheet.marks[0].to == CGPoint(x: 400, y: 100) && canvas.sheet.marks[0].from == CGPoint(x: 100, y: 100), "its end can be moved")
    stroke(CGPoint(x: 250, y: 100), CGPoint(x: 250, y: 180))
    check(canvas.sheet.marks[0].from == CGPoint(x: 100, y: 180) && canvas.sheet.marks[0].to == CGPoint(x: 400, y: 180), "and all of it: \(canvas.sheet.marks[0])")
    canvas.press(CGPoint(x: 600, y: 500)); canvas.release()
    check(canvas.sheet.marks.count == 1 && steps.count == 3, "a click on nothing draws nothing")
    canvas.pick(.box)
    stroke(CGPoint(x: 500, y: 300), CGPoint(x: 600, y: 350), straight: true)
    check(canvas.sheet.marks[1].box == CGRect(x: 500, y: 300, width: 100, height: 100), "with Shift a square: \(canvas.sheet.marks[1].box)")
    stroke(CGPoint(x: 600, y: 400), CGPoint(x: 700, y: 380))
    check(canvas.sheet.marks.count == 2 && canvas.sheet.marks[1].box == CGRect(x: 500, y: 300, width: 200, height: 80), "a corner can be moved: \(canvas.sheet.marks[1].box)")
    canvas.dress(color: 4)
    check(canvas.sheet.marks[1].color == 4 && canvas.sheet.marks[0].color == 0, "a colour goes to what is picked")
    check(canvas.remove() && canvas.sheet.marks.count == 1 && !canvas.remove(), "and Delete takes it away")
    canvas.pick(.number)
    canvas.press(CGPoint(x: 50, y: 400)); canvas.release()
    canvas.press(CGPoint(x: 150, y: 400)); canvas.release()
    check(canvas.sheet.marks.filter { $0.kind == .number }.count == 2, "a click makes a number")
    canvas.pick(.pen)
    stroke(CGPoint(x: 10, y: 500), CGPoint(x: 90, y: 560))
    check(canvas.sheet.marks.last?.line.count == 3 && canvas.picked == nil, "by hand")
    stroke(CGPoint(x: 700, y: 550), CGPoint(x: 900, y: 700))
    check(canvas.sheet.marks.last!.line.allSatisfy { $0.x <= 800 && $0.y <= 600 }, "never outside the picture")

    // Words
    canvas.pick(.text)
    canvas.press(CGPoint(x: 300, y: 450))
    check(canvas.writing != nil, "a click with Text starts words")
    canvas.writing?.string = "Look here"
    let count = canvas.sheet.marks.count, back = steps.count
    canvas.settle()
    check(canvas.writing == nil && canvas.sheet.marks.count == count + 1 && canvas.sheet.marks.last?.words == "Look here" && steps.count == back + 1, "and they are there")
    let words = canvas.sheet.marks.last!
    canvas.press(CGPoint(x: words.from.x + 10, y: words.from.y + 20), twice: true)
    check(canvas.writing?.string == "Look here", "a double-click changes them")
    canvas.writing?.string = "  "
    canvas.settle()
    check(canvas.sheet.marks.count == count, "empty words go")
    canvas.press(CGPoint(x: 300, y: 450)); canvas.settle()
    check(canvas.sheet.marks.count == count && steps.count == back + 2, "words that were never typed are no step")

    // Cut
    canvas.pick(.cut)
    stroke(CGPoint(x: 100, y: 100), CGPoint(x: 500, y: 400))
    check(canvas.sheet.cut == CGRect(x: 100, y: 100, width: 400, height: 300) && canvas.frame.size == CGSize(width: 800, height: 600), "cut, and the whole is still seen")
    stroke(CGPoint(x: 500, y: 400), CGPoint(x: 600, y: 500))
    check(canvas.sheet.cut == CGRect(x: 100, y: 100, width: 500, height: 400), "a corner of the cut moves")
    canvas.pick(.arrow)
    check(canvas.frame.size == CGSize(width: 500, height: 400), "with another tool only what is kept is seen")
    stroke(CGPoint(x: 10, y: 300), CGPoint(x: 60, y: 390))
    check(canvas.sheet.marks.last?.from == CGPoint(x: 110, y: 400), "and what is drawn is at the right place: \(canvas.sheet.marks.last!.from)")

    // Nothing is put where it can't be seen
    let ground = Canvas(Painter(image: page, unit: 2), { var sheet = Sheet(); (sheet.ground, sheet.cut) = (2, CGRect(x: 100, y: 100, width: 400, height: 300)); return sheet }())
    ground.pick(.number)
    ground.press(CGPoint(x: 2, y: 2)); ground.release()
    check(ground.sheet.marks.last?.from == CGPoint(x: 100, y: 100), "a number beside the picture goes to its edge: \(ground.sheet.marks.last!.from)")
    ground.press(CGPoint(x: 57, y: 57)); ground.drag(CGPoint(x: 300, y: 200)); ground.drag(CGPoint(x: 3000, y: 200)); ground.release()
    check(ground.sheet.marks.count == 1 && ground.sheet.marks[0].from.x == 500, "moved away it stays at the edge: \(ground.sheet.marks[0].from)")
    var cut = Sheet()
    for n in 1...3 { cut.add(Mark(id: n, kind: .number, from: CGPoint(x: n * 100, y: 50))) }
    cut.cut = CGRect(x: 150, y: 0, width: 400, height: 400)
    check(cut.number(2) == 1 && cut.number(3) == 2, "numbers that were cut away don't count")

    // Long words
    let painter = Painter(image: page, unit: 2), kept = CGRect(x: 0, y: 0, width: 800, height: 600)
    var long = Mark(id: 1, kind: .text, from: CGPoint(x: 750, y: 580))
    long.words = "Look here"
    let short = painter.bounds(painter.fitted(long, in: kept))
    check(short.maxX <= 800 && short.maxY <= 600 && painter.fitted(long, in: kept).words == "Look here", "words at the edge go to the left: \(short)")
    long.words = "This is a much longer sentence that can't ever be on only one line of such a small picture"
    let many = painter.fitted(long, in: kept)
    check(kept.contains(painter.bounds(many)) && many.words.contains("\n") && many.words.replacingOccurrences(of: "\n", with: " ") == long.words, "or onto more lines: \(painter.bounds(many))")
    long.words = String(repeating: "w", count: 120)
    check(kept.contains(painter.bounds(painter.fitted(long, in: kept))), "also one endless word")
    (long.words, long.from) = ("Fits", CGPoint(x: 30, y: 40))
    check(painter.fitted(long, in: kept) == long, "what fits stays")
}

@MainActor
func editorTests() {
    let page = drawn(1200, 800), home = place("editor"), shot = Shot(unit: 2, screen: nil, home: home), editor = Editor(shot, page)
    var ended: [CGImage?] = []
    editor.onDone = { ended.append($1) }
    check(!editor.changed && !editor.window.isVisible, "nothing yet")
    let hidden = [Reading.Hidden(kind: "mail", box: CGRect(x: 100, y: 100, width: 200, height: 30)), Reading.Hidden(kind: "card", box: CGRect(x: 100, y: 200, width: 200, height: 30))]
    editor.cover(hidden)
    check(editor.sheet.marks.count == 2 && editor.changed, "private things are covered")
    editor.cover(hidden)
    check(editor.sheet.marks.count == 2, "once")
    editor.undo()
    check(editor.sheet.marks.isEmpty && !editor.changed, "undo takes all of them away")
    editor.undo()
    editor.redo()
    check(editor.sheet.marks.count == 2, "redo brings them back")
    func press(_ letter: String, _ code: UInt16, _ held: NSEvent.ModifierFlags = []) -> Bool {
        editor.key(NSEvent.keyEvent(with: .keyDown, location: .zero, modifierFlags: held, timestamp: 0, windowNumber: 0, context: nil, characters: letter, charactersIgnoringModifiers: letter, isARepeat: false, keyCode: code)!)
    }
    check(press("n", 45) && editor.canvas.tool == .number, "N is Number")
    check(press("z", 6, .command) && editor.sheet.marks.isEmpty, "⌘Z")
    check(press("Z", 6, [.command, .shift]) && editor.sheet.marks.count == 2, "⇧⌘Z")
    check(!press("q", 12, .command), "other keys are not taken")
    check(editor.rest() != nil, "what isn't saved yet is there to be kept when Mint ends")
    editor.done()
    editor.done()
    check(ended.count == 1 && ended[0] != nil && shot.sheet.marks.count == 2 && editor.rest() == nil, "done, once")
    check(Editor.found(0).contains("nothing") && Editor.found(1).hasPrefix("Hid 1 thing.") && Editor.found(3).hasPrefix("Hid 3 things"), "its words")
}

/// A new folder of our own.
func place(_ name: String) -> URL {
    let url = FileManager.default.temporaryDirectory.appendingPathComponent("mint-shots-\(getpid())/\(name)")
    try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}
func marks(_ url: URL) -> Set<String> {
    let size = listxattr(url.path, nil, 0, 0)
    guard size > 0 else { return [] }
    var names = [CChar](repeating: 0, count: size)
    listxattr(url.path, &names, size, 0)
    return Set(names.split(separator: 0).map { String(decoding: $0.map(UInt8.init(bitPattern:)), as: UTF8.self) })
}

@MainActor
func keepTests() async {
    let folder = place("desk"), home = place("home"), board = NSPasteboard(name: .init("mint-shots-checks-\(getpid())"))
    defer { board.releaseGlobally() }
    let date = Date(timeIntervalSince1970: 1_800_000_000)
    check(Keep.name(at: date, zone: TimeZone(identifier: "UTC")!) == "Screenshot 2027-01-15 at 08.00.00", "its name: \(Keep.name(at: date, zone: TimeZone(identifier: "UTC")!))")
    check(Keep.folder(folder.path).path == folder.path && Keep.folder("/no/such/place").lastPathComponent == "Desktop" && Keep.folder("").lastPathComponent == "Desktop", "the user's folder, or the Desktop")
    try? Data([1]).write(to: folder.appendingPathComponent("a.png"))
    check(Keep.free("a", "png", in: folder).lastPathComponent == "a 2.png", "never the name of another file")
    do { try Keep.write(Data([2]), to: folder.appendingPathComponent("a.png"), copied: false); check(false, "it wrote over a file") } catch {}
    check((try? Data(contentsOf: folder.appendingPathComponent("a.png"))) == Data([1]), "the other file is as it was")
    check((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) == ["a.png"], "nothing is left lying about")

    let page = drawn(600, 400) { text("One", at: CGPoint(x: 20, y: 20), in: $0) }, desk = place("desk2")
    let shot = Shot(unit: 2, screen: nil, home: home)
    var (said, good) = await shot.keep(page, .both, folder: desk, board: board)
    check(good && said == "Copied and saved" && shot.file?.deletingLastPathComponent().path == desk.path, "copied and saved")
    check(marks(shot.file!).isSuperset(of: ["com.apple.metadata:kMDItemIsScreenCapture", Keep.copied]), "macOS and Mint know what it is: \(marks(shot.file!))")
    check(Keep.open(shot.file!)?.width == 600 && NSImage(contentsOf: shot.file!)?.size == NSSize(width: 300, height: 200), "it is as big as on the screen")
    check(board.data(forType: .png) == (try? Data(contentsOf: shot.file!)), "the same picture on the clipboard")
    check(shot.first == nil && shot.original()?.width == 600, "no second copy until it is changed")
    let file = shot.file!
    var sheet = Sheet()
    sheet.add(Mark(id: 1, kind: .hide, from: .zero, to: CGPoint(x: 200, y: 100)))
    (said, good) = await shot.keep(Painter(image: page, unit: 2).result(sheet)!, .both, folder: desk, board: board)
    check(good && shot.file == file && (try? FileManager.default.contentsOfDirectory(atPath: desk.path))?.count == 1, "a change goes into the same file")
    check(Bits.bytes(shot.original()!)! == Bits.bytes(page)!, "and the first picture can still be brought back")
    check(shot.first?.path.hasPrefix(home.path) == true, "from our own folder")

    // It can't be written: what is dragged and copied from the card is the changed picture all the same.
    let hidden = Bits.bytes(Keep.open(file)!)!
    sheet.add(Mark(id: 2, kind: .hide, from: CGPoint(x: 300, y: 100), to: CGPoint(x: 500, y: 300)))
    let locked = Painter(image: page, unit: 2).result(sheet)!
    chmod(desk.path, 0o500)
    (said, good) = await shot.keep(locked, .both, folder: desk, board: board)
    chmod(desk.path, 0o700)
    check(!good && said.contains("as it was") && Bits.bytes(Keep.open(shot.now!)!)! == Bits.bytes(locked)! && Bits.bytes(Keep.open(file)!)! == hidden, "never the one with less hidden: \(said)")
    check(Bits.bytes(shot.original()!)! == Bits.bytes(page)!, "the first picture is still the first")
    (said, good) = await shot.keep(locked, .copy, folder: desk, board: board)
    check(good && shot.now == file && Bits.bytes(Keep.open(file)!)! == Bits.bytes(locked)!, "a file that is there is kept up to date, whatever new ones do")

    let only = Shot(unit: 1, screen: nil, home: home)
    (said, good) = await only.keep(page, .copy, folder: desk, board: board)
    check(good && said == "Copied" && only.file == nil && only.now != nil && (try? FileManager.default.contentsOfDirectory(atPath: desk.path))?.count == 1, "only copied: nothing on the Desktop")
    board.clearContents()
    let saved = Shot(unit: 1, screen: nil, home: home)
    (said, good) = await saved.keep(page, .save, folder: desk, board: board)
    check(good && said == "Saved" && board.data(forType: .png) == nil && !marks(saved.file!).contains(Keep.copied), "only saved: the clipboard is left alone")
    // Copied by hand, then something hidden: what is still on the clipboard is replaced, something newer isn't.
    saved.copy(try! Data(contentsOf: saved.file!), to: board)
    (said, good) = await saved.keep(locked, .save, folder: desk, board: board)
    check(good && board.data(forType: .png) == (try? Data(contentsOf: saved.file!)) && marks(saved.file!).contains(Keep.copied), "the picture with less hidden doesn't stay on the clipboard: \(said)")
    Keep.copy(words: "Something else", to: board)
    _ = await saved.keep(page, .save, folder: desk, board: board)
    check(board.string(forType: .string) == "Something else", "what was copied since is left alone")
    board.clearContents()
    // The app's own folder can't be written: never the picture with less hidden
    let shut = place("shut"), poor = Shot(unit: 1, screen: nil, home: shut)
    _ = await poor.keep(page, .copy, board: board)
    chmod(shut.path, 0o500)
    (said, good) = await poor.keep(locked, .copy, copies: false, board: board)
    chmod(shut.path, 0o700)
    check(!good && poor.now == nil, "nothing to drag rather than the wrong one: \(said) \(String(describing: poor.now))")
    board.clearContents()
    let nowhere = Shot(unit: 1, screen: nil, home: home)
    (said, good) = await nowhere.keep(page, .save, folder: URL(fileURLWithPath: "/no/such/folder"), board: board)
    check(!good && said.contains("folder") && board.data(forType: .png) != nil && nowhere.now != nil, "where it can't be saved it is copied, and it says so: \(said)")

    let held = Shot(unit: 1, screen: nil, home: home)
    check(held.hold(page) && held.file == nil && held.original()?.width == 600, "a picture from elsewhere")
    (said, good) = await held.keep(page, .both, folder: desk, board: board)
    check(held.file != nil && held.original()?.width == 600, "is saved once it is done")
    check(Long.told(.lost).contains("missing") && Long.told(.full).contains("isn't in it") && Long.told(.same).isEmpty && Long.told(.grew).isEmpty, "what a long page says at its end")
    check(Shots.told("Hello there\nand more\nlines", code: false) == "Copied: Hello there and 2 more lines", Shots.told("Hello there\nand more\nlines", code: false))

    // Recordings that an earlier run left
    let films = place("films"), out = place("out")
    try? Data(repeating: 7, count: 9000).write(to: films.appendingPathComponent("film-1.mp4"))
    try? Data(repeating: 7, count: 90).write(to: films.appendingPathComponent("film-2.mp4"))
    try? Data(repeating: 7, count: 9000).write(to: films.appendingPathComponent("Screenshot x.png"))
    check(Rec.rescue(films, to: out) == 1 && (try? FileManager.default.contentsOfDirectory(atPath: films.path)) == [] && (try? FileManager.default.contentsOfDirectory(atPath: out.path))?.count == 1, "are saved, and the rest goes")
    let area = Before(place("area").appendingPathComponent("a.json"))
    check(area.area == nil, "no area yet")
    area.area = (7, CGRect(x: 1, y: 2, width: 3, height: 4))
    check(area.area?.0 == 7 && area.area?.1 == CGRect(x: 1, y: 2, width: 3, height: 4), "the same area again")
}

@MainActor
func pickTests() {
    guard let screen = NSScreen.screens.first else { return print("(no screen here: choosing is not checked)") }
    let size = screen.frame.size, image = drawn(Int(size.width), Int(size.height), .gray), still = Still(screen: screen, display: screen.display, image: image)
    let origin = CGDisplayBounds(screen.display).origin, windows = [Seen(id: 5, frame: CGRect(x: origin.x + 100, y: origin.y + 100, width: 300, height: 200), layer: 0), Seen(id: 6, frame: CGRect(x: origin.x + 50, y: origin.y + 50, width: 600, height: 400), layer: 0)]
    let pick = Pick()
    var got: [Picked?] = []
    func open(_ want: Want = .picture) -> PickView { pick.open([still], windows: windows, want: want, loupe: true, show: false) { got.append($0) }; return pick.shown[0] }
    var view = open()
    view.press(CGPoint(x: 150, y: 150)); view.release(CGPoint(x: 150, y: 150))
    check(got.count == 1 && got[0]?.window?.id == 5 && got[0]?.area == CGRect(x: 100, y: 100, width: 300, height: 200) && !pick.isOpen, "a click takes the window in front")
    view = open()
    view.press(CGPoint(x: 150, y: 150)); view.drag(CGPoint(x: 152, y: 151)); view.release(CGPoint(x: 152, y: 151))
    check(got.last??.window?.id == 5, "a hand that shakes is still a click")
    view = open(.text)
    view.press(CGPoint(x: 400, y: 300)); view.drag(CGPoint(x: 200, y: 150)); view.release(CGPoint(x: 200, y: 150))
    check(got.last??.area == CGRect(x: 200, y: 150, width: 200, height: 150) && got.last??.window == nil && got.last??.want == .text, "a drag takes the area, whichever way it goes")
    view = open()
    view.press(CGPoint(x: 10, y: 10)); view.release(CGPoint(x: 10, y: 10))
    check(got.last??.window == nil && got.last??.area.size == size, "a click on the desktop takes the screen: \(String(describing: got.last??.area)) \(size) \(String(describing: got.last??.window))")
    view = open()
    view.press(CGPoint(x: 100, y: 100)); view.drag(CGPoint(x: 300, y: 150), square: true)
    check(view.area == CGRect(x: 100, y: 100, width: 200, height: 200), "Shift makes it a square: \(String(describing: view.area))")
    view.release(CGPoint(x: 300, y: 150))
    view = open()
    view.press(CGPoint(x: 100, y: 100)); view.drag(CGPoint(x: 103, y: 300)); view.release(CGPoint(x: 103, y: 300))
    check(pick.isOpen, "an area too narrow to be meant is not taken")
    if let bar = view.barPlace { check(abs(bar.midX - size.width / 2) < 1 && bar.maxY < size.height && bar.minY > size.height / 2 && bar.width > 330, "the bar is at the bottom, in the middle: \(bar)") } else { check(false, "there is a bar") }
    pick.turn(.film)
    check(pick.want == .film, "another kind while it is open")
    pick.close(nil)
    check(got.last! == nil && !pick.isOpen, "cancelled")

    // What counts as a window
    func one(_ id: Int, _ layer: Int, _ frame: CGRect, pid: Int = 999, alpha: Double = 1) -> [String: Any] {
        [kCGWindowNumber as String: CGWindowID(id), kCGWindowLayer as String: layer, kCGWindowAlpha as String: alpha, kCGWindowOwnerPID as String: pid_t(pid), kCGWindowBounds as String: frame.dictionaryRepresentation]
    }
    let all = CGRect(x: 0, y: 0, width: 1440, height: 900), list = [one(1, 25, CGRect(x: 0, y: 0, width: 60, height: 24)), one(2, 101, CGRect(x: 10, y: 24, width: 200, height: 300)), one(3, 8, all), one(4, 0, CGRect(x: 5, y: 5, width: 500, height: 500), alpha: 0),
                                                                 one(5, 0, all), one(6, 101, CGRect(x: 1, y: 1, width: 200, height: 200), pid: 77), one(7, 0, CGRect(x: 1, y: 1, width: 10, height: 10))]
    check(Grab.pick(list, own: 77, screens: [all]).map(\.id) == [2, 5], "menus and windows; not the menu bar, clear sheets, our cards or specks")
    let half = Grab.cut(Still(screen: screen, display: 1, image: drawn(Int(size.width) * 2, Int(size.height) * 2) { $0.setFillColor(CGColor(srgbRed: 1, green: 0, blue: 0, alpha: 1)); $0.fill(CGRect(x: 200, y: 100, width: 100, height: 60)) }), CGRect(x: 100, y: 50, width: 50, height: 30))!
    check(half.width == 100 && half.height == 60 && tone(half, 0, 0) == [255, 0, 0, 255] && tone(half, 99, 59) == [255, 0, 0, 255], "a part is cut to the point")
}

@MainActor
func cardTests() async {
    let cards = Cards(), home = place("cards")
    var gone = 0
    cards.onGone = { _ in gone += 1 }
    let film = Shot(film: home.appendingPathComponent("x.mp4"), screen: nil, home: home, seconds: 75), card = Card(film, "Saved", warm: false)
    check(Thumb.time(75) == "1:15" && card.size.width == Card.wide, "a recording's card")
    card.work(true, "Making a GIF…")
    check(card.isBusy, "it waits while something is done with it")
    var acts = 0
    card.onAct = { _ in acts += 1 }
    let thumb = card.panel.glass.subviews.compactMap { $0 as? Thumb }.first!
    check(!thumb.accessibilityPerformPress() && acts == 0, "a picture whose private things are being looked for can't be opened")
    card.dress()
    check(card.panel.glass.subviews.compactMap { $0 as? Thumb }.first?.rests == true, "also when the card was drawn again")
    card.work(false)
    check(card.panel.glass.subviews.compactMap { $0 as? Thumb }.first!.accessibilityPerformPress() && acts == 1, "afterwards it can")
    let room = NSSize(width: 1440, height: 875), tall = Pin.size(800, 20_000, room), usual = Pin.size(600, 400, room), speck = Pin.size(20, 10, room)
    check(tall.height <= 790 && abs(tall.height / tall.width - 25) < 0.1 && usual == NSSize(width: 600, height: 400) && speck.width == 80, "pins fit on the screen: \(tall) \(usual) \(speck)")
    card.end()
    // A card that is at work isn't pushed out by new ones.
    let many = Cards(), works = many.show(Shot(unit: 1, screen: nil, home: home), words: "1", quiet: true)
    works.work(true)
    for n in 2...5 { _ = many.show(Shot(unit: 1, screen: nil, home: home), words: "\(n)", quiet: true) }
    check(many.all.count == Cards.most && many.all[0] === works, "a card that is at work stays")
    many.all.forEach { many.close($0) }
    check(Rec.place(home).lastPathComponent.hasPrefix("film-"), "where a recording is made")
    _ = (cards, gone)
}

@MainActor
func readTests() async {
    Job.program = URL(fileURLWithPath: CommandLine.arguments[0])
    let page = drawn(1400, 700) { context in
        text("Meeting notes for Friday", at: CGPoint(x: 60, y: 60), size: 40, in: context)
        text("Write to alex@example.com about the invoice", at: CGPoint(x: 60, y: 200), size: 32, in: context)
        text("Card 4111 1111 1111 1111", at: CGPoint(x: 60, y: 320), size: 32, in: context)
        text("Nothing private in this line", at: CGPoint(x: 60, y: 440), size: 32, in: context)
    }
    guard let reading = await Job.read(page, correct: true) else { return check(false, "a picture is read") }
    check(reading.words.contains("Meeting notes for Friday") && reading.words.contains("Nothing private in this line"), "its words: \(reading.words)")
    check(reading.words.range(of: "Meeting")!.lowerBound < reading.words.range(of: "Nothing")!.lowerBound, "from top to bottom")
    check(Set(reading.hide.map(\.kind)) == ["mail", "card"], "what is private in it: \(reading.hide.map(\.kind))")
    if let mail = reading.hide.first(where: { $0.kind == "mail" })?.box {
        check(mail.minX > 140 && mail.minX <= 174 && mail.maxX >= 440 && mail.maxX < 480 && mail.minY > 180 && mail.minY <= 206 && mail.maxY >= 238 && mail.maxY < 260, "and where: \(mail)")
        // Hidden, it can't be read any more.
        let sheet = Editor.cover(reading.hide, on: Sheet()), again = await Job.read(Painter(image: page, unit: 2).result(sheet)!, correct: false)
        check(again?.hide.isEmpty == true && again?.words.contains("example") == false && again?.words.contains("1111") == false && again?.words.contains("Nothing private") == true, "hidden, it can't be read any more: \(again?.words ?? "")")
    }
    // What the reader left out is seen, and looked at again; and what is found twice is one.
    let three = drawn(900, 300) { context in for n in 0..<3 { text("Line \(n) with some words in it", at: CGPoint(x: 40, y: 40 + n * 80), size: 26, in: context) } }
    func line(_ y: Int) -> Read.Line { Read.Line(words: "Line", box: CGRect(x: 36, y: y, width: 400, height: 34)) { _ in nil } }
    let left = Read.left(three, [line(38), line(198)]), none = Read.left(three, [line(38), line(118), line(198)])
    check(left.count == 1 && left[0].lowerBound >= 118 && left[0].upperBound <= 156 && none.isEmpty, "the line nobody read: \(left) \(none)")
    let twice = Read.once([.init(kind: "key", box: CGRect(x: 10, y: 10, width: 50, height: 20)), .init(kind: "key", box: CGRect(x: 14, y: 8, width: 60, height: 20)), .init(kind: "mail", box: CGRect(x: 10, y: 60, width: 50, height: 20))])
    check(twice.count == 2 && twice[0].box == CGRect(x: 10, y: 8, width: 64, height: 22), "a place that was found twice: \(twice)")
    let code = drawn(1400, 1500) { context in
        NSGraphicsContext.saveGraphicsState()
        defer { NSGraphicsContext.restoreGraphicsState() }
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: true)
        for n in 0..<28 { ("\"password\": \"Zx81-spectrum\(n)\"," as NSString).draw(at: NSPoint(x: 40, y: 40 + n * 36), withAttributes: [.font: NSFont.monospacedSystemFont(ofSize: 24, weight: .regular), .foregroundColor: NSColor.black]) }
    }
    let many = await Job.read(code, correct: false)?.hide.count ?? 0
    check(many >= 26 && many <= 30, "passwords in small letters, line after line: \(many) of 28")
    let blank = await Job.read(drawn(300, 200), correct: true)
    check(blank != nil && blank!.words.isEmpty, "an empty picture has no words")
}

/// A whole key and a code for a second factor, drawn and read as a user's picture would be.
@MainActor
func keyTests() async {
    var dice = Dice(5)
    let letters = Array("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"), rows = 14
    let filter = CIFilter(name: "CIQRCodeGenerator", parameters: ["inputMessage": Data("otpauth://totp/Acme:alex?secret=JBSWY3DPEHPK3PXP".utf8)])!, code = filter.outputImage!.transformed(by: .init(scaleX: 6, y: 6))
    let sign = CIContext().createCGImage(code, from: code.extent)!
    let page = drawn(1500, 1200) { context in
        text("-----BEGIN PRIVATE KEY-----", at: CGPoint(x: 60, y: 40), size: 28, in: context)
        for n in 1...rows { text(String((0..<64).map { _ in letters.randomElement(using: &dice)! }), at: CGPoint(x: 60, y: 40 + n * 40), size: 28, in: context) }
        text("-----END PRIVATE KEY-----", at: CGPoint(x: 60, y: 40 + (rows + 1) * 40), size: 28, in: context)
        context.translateBy(x: 0, y: CGFloat(780 + sign.height))
        context.scaleBy(x: 1, y: -1)
        context.draw(sign, in: CGRect(x: 60, y: 0, width: sign.width, height: sign.height))
    }
    guard let reading = await Job.read(page, correct: false) else { return check(false, "a key is read") }
    let bare = (0...rows + 1).filter { n in !reading.hide.contains { $0.box.minY <= CGFloat(40 + n * 40 + 14) && $0.box.maxY >= CGFloat(40 + n * 40 + 14) && $0.box.width > 200 } }
    check(bare.isEmpty, "every line of a key is hidden, not \(bare)")
    check(reading.hide.contains { $0.box.contains(CGPoint(x: 60 + sign.width / 2, y: 780 + sign.height / 2)) }, "and the code for a second factor: \(reading.codes)")
    // On a long page, where one piece ends and the next begins
    let long = drawn(700, 5600) { context in
        context.translateBy(x: 0, y: CGFloat(2370 + sign.height))
        context.scaleBy(x: 1, y: -1)
        context.draw(sign, in: CGRect(x: 60, y: 0, width: sign.width, height: sign.height))
    }
    let far = await Job.read(long, correct: false), middle = CGPoint(x: 60 + sign.width / 2, y: 2370 + sign.height / 2)
    check(far?.hide.count == 1 && far?.hide[0].box.contains(middle) == true && far?.codes.count == 1, "a code between two pieces of a long page: \(far?.hide ?? []) \(sign.height)")
}

/// Done while private things are still looked for: what goes out has them hidden.
@MainActor
func hurryTests() async {
    let page = drawn(1000, 400) { text("Write to alex@example.com today", at: CGPoint(x: 60, y: 160), size: 36, in: $0) }
    let shot = Shot(unit: 2, screen: nil, home: place("hurry")), editor = Editor(shot, page)
    var out: [CGImage] = []
    var isDone = false
    editor.onDone = { if let image = $1 { out.append(image); isDone = true } }
    editor.onCopy = { check(!isDone, "Done comes last"); out.append($0) }
    var read: CGImage?
    editor.onRead = { read = $0 }
    editor.readWords()
    check(read === page, "with nothing hidden its words are read from the picture as it is")
    editor.seekPrivate()
    editor.done()
    editor.copyAll()
    check(out.isEmpty, "nothing leaves while it looks")
    for _ in 0..<600 where out.isEmpty { try? await Task.sleep(nanoseconds: 50_000_000) }
    editor.readWords()
    let words = await Job.read(read!, correct: false)?.words ?? "?"
    check(!words.contains("example") && words.contains("Write"), "hidden words are not copied as text: \(words)")
    check(out.count == 2 && isDone && shot.sheet.marks.count == 1 && shot.sheet.marks[0].kind == .hide, "then it goes, with that hidden")
    check(editor.copies, "and onto the clipboard, as nothing else was copied")
    // Something else is copied between Done and then
    let board = NSPasteboard(name: .init("app.heymint.shots.test.done")), other = Shot(unit: 2, screen: nil, home: place("newer"))
    _ = await other.keep(page, .copy, board: board)
    check(other.isOn(board) && other.file == nil, "a picture on the clipboard")
    let next = Editor(other, page)
    next.board = board
    var ended = false
    next.onDone = { ended = $1 != nil }
    check(next.way(.both) == .save && next.way(.copy) == .copy, "Mint ends and nobody said Done: a picture of its own, or only copied")
    next.seekPrivate()
    check(next.way(.both) == .both, "while it looks, what isn't covered yet doesn't stay on the clipboard")
    next.done()
    check(next.way(.both) == .both && next.way(.copy) == .copy, "as Done would have done it")
    Keep.copy(words: "newer", to: board)
    check(next.way(.both) == .save && next.way(.copy) == .save, "something newer stays, and the drawing isn't lost")
    for _ in 0..<600 where !ended { try? await Task.sleep(nanoseconds: 50_000_000) }
    check(ended && !next.copies, "Done, and the clipboard keeps what is newer")
    let kept = await other.keep(page, .copy, copies: next.copies, board: board)
    check(board.string(forType: .string) == "newer" && kept.1 && kept.0.hasPrefix("Not copied"), "it says so: \(kept)")
    // …or while its file is made
    let big = Shot(unit: 2, screen: nil, home: place("newest")), saves = Task { await big.keep(page, .copy, board: board) }
    for _ in 0..<200 where !big.isSaving { await Task.yield() }
    check(big.began == board.changeCount, "it is for the clipboard as it was then")
    Keep.copy(words: "newest", to: board)
    _ = await saves.value
    check(board.string(forType: .string) == "newest" && big.now != nil, "what was copied meanwhile stays too")
    // Two pictures, one right after the other: the later one is copied, whichever is made first
    let slow = Shot(unit: 2, screen: nil, home: place("first")), fast = Shot(unit: 2, screen: nil, home: place("second")), tall = Bits.context(3000, 8000)!.makeImage()!
    let one = Task { await fast.keep(page, .copy, board: board) }
    for _ in 0..<200 where !fast.isSaving { await Task.yield() }
    let two = Task { await slow.keep(tall, .copy, board: board) }
    let (first, second) = (await one.value, await two.value)
    check(first.0 == "Copied" && second.0 == "Copied" && slow.isOn(board) && !fast.isOn(board), "the later one is on the clipboard: \(first) \(second)")
    // An older one in which private things are hidden meanwhile doesn't take the place of a newer one
    _ = await fast.keep(page, .copy, board: board)
    let newer = Task { await slow.keep(tall, .copy, board: board) }
    for _ in 0..<200 where !slow.isSaving { await Task.yield() }
    let again = await fast.keep(page, .copy, copies: false, board: board), last = await newer.value
    check(again.1 && last.0 == "Copied" && slow.isOn(board), "the newer one is copied: \(last)")
    let three = Task { await slow.keep(tall, .copy, board: board) }
    for _ in 0..<200 where !slow.isSaving { await Task.yield() }
    fast.copy(Keep.png(page, unit: 2)!, to: board)
    _ = await three.value
    check(fast.isOn(board), "but not over one that was copied with a click meanwhile")
    board.releaseGlobally()
}

@MainActor
func lateTests() async {
    // Drawn and not saved when the app has to end: the other program saves it, also when this one is gone.
    let folder = place("late"), context = Bits.context(1600, 9000)!
    context.setFillColor(CGColor(srgbRed: 0.2, green: 0.6, blue: 0.4, alpha: 1))
    context.fill(CGRect(x: 0, y: 0, width: 1600, height: 9000))
    let image = context.makeImage()!, shot = Shot(unit: 2, screen: nil, home: folder.appendingPathComponent("home"))
    check(shot.hold(image), "a long page")
    var sheet = Sheet()
    sheet.add(Mark(id: 1, kind: .hide, from: CGPoint(x: 100, y: 100), to: CGPoint(x: 500, y: 300)))
    (sheet.cut, sheet.ground) = (CGRect(x: 0, y: 0, width: 1600, height: 8000), 2)
    sheet.add(Mark(id: 2, kind: .text, from: CGPoint(x: 100, y: 700), words: "Alex"))
    let want = Painter(image: image, unit: 2).result(sheet)!, out = folder.appendingPathComponent("out"), over = folder.appendingPathComponent("mine.png")
    try? FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)
    try? Keep.write(Keep.png(image, unit: 2)!, to: over, copied: false)
    let began = Date()
    check(Late.start(shot, sheet, over: nil, after: .save, folder: out) && Late.start(shot, sheet, over: over, after: .save, folder: out), "handed over")
    let took = Date().timeIntervalSince(began)
    check(took < 1.4, "without waiting for it: \(took) s")
    var files: [String] = []
    for _ in 0..<600 where files.isEmpty || Keep.open(over)?.width != want.width { try? await Task.sleep(nanoseconds: 50_000_000); files = ((try? FileManager.default.contentsOfDirectory(atPath: out.path)) ?? []).filter { !$0.hasPrefix(".") } }
    let saved = files.first.flatMap { Keep.open(out.appendingPathComponent($0)) }
    check(files.count == 1 && saved.flatMap(Bits.bytes) == Bits.bytes(want), "what was drawn is saved, just as it was: \(files)")
    check(Keep.open(over).flatMap(Bits.bytes) == Bits.bytes(want), "after Done, in the same file")
    // Private things were still looked for in it: that is done first
    let note = drawn(1200, 300) { text("Write to alex@example.com about it", at: CGPoint(x: 60, y: 120), size: 32, in: $0) }, secret = Shot(unit: 2, screen: nil, home: folder.appendingPathComponent("home"))
    check(secret.hold(note), "a note")
    let mine = folder.appendingPathComponent("note.png"), late = NSPasteboard(name: .init("app.heymint.shots.test.hide"))
    try? Keep.write(Keep.png(note, unit: 2)!, to: mine, copied: false)
    let before = try? Data(contentsOf: mine)
    check(Late.start(secret, Sheet(), over: mine, after: .save, folder: out, hides: true), "handed over with something to look for")
    for _ in 0..<2400 where (try? Data(contentsOf: mine)) == before { try? await Task.sleep(nanoseconds: 50_000_000) }
    let kept = Keep.open(mine).flatMap(Bits.bytes), was = Bits.bytes(note)!
    check(kept != nil && kept! != was, "what is private is hidden in the file, though the app has gone")
    // ... and if it can't be read, the picture is not passed off as one with nothing private in it
    let seen = try? Data(contentsOf: mine), old = Set((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [])
    late.clearContents()
    for (over, after) in [(mine, "save"), (nil, "both"), (nil, "copy")] as [(URL?, String)] {
        let went = await Late(picture: secret.source!, unit: 2, sheet: Sheet(), folder: folder, over: over, after: after, hides: true).save(late) { _ in nil }
        check(!went, "it says that it didn't work (\(after))")
    }
    let new = Set((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []).subtracting(old)
    let noted = folder.appendingPathComponent("\(mine.deletingPathExtension().lastPathComponent) (nothing is hidden).png")
    check(seen != nil && (try? Data(contentsOf: noted)) == seen && !FileManager.default.fileExists(atPath: mine.path), "the file there was is as it was, and its name says it too")
    check(new.count == 3 && new.allSatisfy { $0.contains("(nothing is hidden)") }, "what is saved says so in its name, and what was only to be copied is not saved: \(new)")
    check(late.data(forType: .png) == nil, "and it is not copied")
    late.releaseGlobally()
    // Just taken, and the app has to end before its file is made
    let fresh = Shot(unit: 2, screen: nil, home: folder.appendingPathComponent("home")), nobody = NSPasteboard(name: .init("app.heymint.shots.test.fresh"))
    let taking = Task { await fresh.keep(image, .save, folder: folder.appendingPathComponent("gone"), board: nobody) }
    for _ in 0..<200 where !fresh.isSaving { await Task.yield() }
    let start = Date()
    fresh.hurry()
    check(fresh.source != nil && Date().timeIntervalSince(start) < 1.4, "a new picture is put down in time: \(Date().timeIntervalSince(start)) s")
    check(Late.start(fresh, fresh.sheet, over: nil, after: .save, folder: out), "and handed over")
    for _ in 0..<600 where files.count < 2 { try? await Task.sleep(nanoseconds: 50_000_000); files = ((try? FileManager.default.contentsOfDirectory(atPath: out.path)) ?? []).filter { !$0.hasPrefix(".") } }
    let raws = files.compactMap { Keep.open(out.appendingPathComponent($0)) }.filter { $0.height == 9000 }
    check(raws.count == 1 && Bits.bytes(raws[0]) == Bits.bytes(image), "it is saved as it was taken")
    _ = await taking.value
    raws.isEmpty ? () : files.forEach { if Keep.open(out.appendingPathComponent($0))?.height == 9000 { try? FileManager.default.removeItem(at: out.appendingPathComponent($0)) } }
    nobody.clearContents()
    nobody.setString("newer", forType: .string)
    _ = await fresh.keep(image, .both, copies: false, folder: out, board: nobody)
    check(nobody.string(forType: .string) == "newer", "something newer stays on the clipboard")
    if let file = fresh.file { try? FileManager.default.removeItem(at: file) }
    nobody.releaseGlobally()
    let own = NSPasteboard(name: .init("app.heymint.shots.test.late")), saves = Task { await shot.keep(image, .copy, folder: out, board: own) }
    for _ in 0..<200 where !shot.isSaving { await Task.yield() }
    check(shot.isSaving, "it is known that a picture is on its way")
    _ = await saves.value
    check(!shot.isSaving, "and when it is there")
    let isCopied = await Late(picture: shot.source!, unit: 2, sheet: sheet, folder: out, over: nil, after: "copy").save(own)
    check(isCopied && own.data(forType: .png) != nil && (try? FileManager.default.contentsOfDirectory(atPath: out.path).count) == 1, "Only copied stays only copied")
    Keep.copy(words: "newer", to: own)
    _ = await Late(picture: shot.source!, unit: 2, sheet: sheet, folder: out, over: nil, after: "copy", count: own.changeCount - 1).save(own)
    check(own.string(forType: .string) == "newer", "what was copied after the app had ended stays")
    own.releaseGlobally()
    check(Job.patience(image) > 190 && Job.patience(image) < 200, "a long page may take longer to read")
    // The reader is made ready once for this program, before it is needed.
    let mark = folder.appendingPathComponent("reader")
    check(Ready.isReady && Ready.words("Reading…") == "Reading…", "nothing to say without an app")
    Ready.start(mark, after: 0)
    check(!Ready.isReady && Ready.words("Reading…").contains("first time"), "it says that the first time takes longer")
    for _ in 0..<3600 where !Ready.isReady { try? await Task.sleep(nanoseconds: 50_000_000) }
    check(Ready.isReady && Ready.words("Reading…") == "Reading…", "and then it is ready")
    try? "macOS 1".write(to: mark, atomically: true, encoding: .utf8)
    check(!Ready.isReady, "not for another macOS or another version")
    check(Shots.text(Reading(words: "Scan me", codes: ["https://example.com"])) == "Scan me\nhttps://example.com" && Shots.text(Reading(words: "See example.com", codes: ["example.com"])) == "See example.com" && Shots.text(Reading(words: "", codes: ["a", "b"])) == "a\nb", "a code beside words is copied too, but not twice")
    check(Long.isLate(Date(), now: Date() + 1) && !Long.isLate(Date(), now: Date() + 2) && !Long.isLate(.distantPast), "a click on Stop just after the pointer stopped it does not start it again")
}

/// A recording that breaks off (the disk is full): what is there is given to the user, and nothing is when nothing is.
@MainActor
func brokenTests() async {
    guard let screen = NSScreen.main else { return }
    let folder = place("broken"), ours = Job.program, script = folder.appendingPathComponent("film.sh")
    defer { Job.program = ours }
    let still = Still(screen: screen, display: 1, image: Bits.context(20, 20)!.makeImage()!)
    func end(_ script: URL, _ lines: String) async -> Rec.End {
        try? "#!/bin/sh\n\(lines)\n".write(to: script, atomically: true, encoding: .utf8)
        chmod(script.path, 0o700)
        Job.program = script
        let area = CGRect(x: 10, y: 10, width: 300, height: 200), rec = Rec(Picked(want: .film, still: still, area: area, window: nil), home: folder, show: false)
        return await withCheckedContinuation { done in rec.start(area: area, sound: false, pointer: false) { end in _ = rec; done.resume(returning: end) } }
    }
    let half = await end(script, "head -c 9000 /dev/zero > \"$3\"; echo started; sleep 0.3; echo \"failed can't write\"")
    if case .done(let film, _, let whole) = half { check(!whole && FileManager.default.fileExists(atPath: film.path), "what was recorded is kept") } else { check(false, "what was recorded is kept: \(half)") }
    let none = await end(script, "echo \"failed no screen\"")
    if case .nothing(let words) = none { check(!words.isEmpty, "and it says when there is nothing") } else { check(false, "nothing: \(none)") }
}

@MainActor
func gifTests() async {
    let folder = place("gif"), film = folder.appendingPathComponent("a.mp4"), gif = folder.appendingPathComponent("a.gif")
    guard let writer = try? AVAssetWriter(outputURL: film, fileType: .mp4) else { return check(false, "a film to try") }
    let input = AVAssetWriterInput(mediaType: .video, outputSettings: [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: 320, AVVideoHeightKey: 200])
    let room = AVAssetWriterInputPixelBufferAdaptor(assetWriterInput: input, sourcePixelBufferAttributes: [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA, kCVPixelBufferWidthKey as String: 320, kCVPixelBufferHeightKey as String: 200])
    writer.add(input)
    writer.startWriting()
    writer.startSession(atSourceTime: .zero)
    for n in [0, 1, 2, 30, 50] {                                     // two seconds, with a still stretch in the middle
        var buffer: CVPixelBuffer?
        CVPixelBufferCreate(nil, 320, 200, kCVPixelFormatType_32BGRA, nil, &buffer)
        CVPixelBufferLockBaseAddress(buffer!, [])
        memset(CVPixelBufferGetBaseAddress(buffer!)!, Int32(n * 4), CVPixelBufferGetDataSize(buffer!))
        CVPixelBufferUnlockBaseAddress(buffer!, [])
        while !input.isReadyForMoreMediaData { try? await Task.sleep(nanoseconds: 2_000_000) }
        room.append(buffer!, withPresentationTime: CMTime(value: CMTimeValue(n), timescale: 30))
    }
    input.markAsFinished()
    writer.endSession(atSourceTime: CMTime(value: 60, timescale: 30))
    await writer.finishWriting()
    let made = await Gif.make(from: film, to: gif)
    check(made, "a GIF is made")
    guard let source = CGImageSourceCreateWithURL(gif as CFURL, nil) else { return check(false, "and can be opened") }
    let count = CGImageSourceGetCount(source)
    var long = 0.0
    for n in 0..<count { long += ((CGImageSourceCopyPropertiesAtIndex(source, n, nil) as? [CFString: Any])?[kCGImagePropertyGIFDictionary] as? [CFString: Any])?[kCGImagePropertyGIFUnclampedDelayTime] as? Double ?? 0 }
    check(count == 4 && abs(long - 2) < 0.03, "as long as the film: \(count) pictures, \(long) s")
    let early = CGImageSourceCreateImageAtIndex(source, 1, nil)!, late = CGImageSourceCreateImageAtIndex(source, count - 1, nil)!
    check(tone(early, 100, 100)[0] < 40 && tone(late, 100, 100)[0] > 180, "each picture at its time: \(tone(early, 100, 100)) \(tone(late, 100, 100))")
    // Only what changed is written, at its place, and as it comes: nothing piles up in memory.
    let strip = Gif.Strip(folder.appendingPathComponent("b.gif"), 900, 560)!
    func written() -> Int { ((try? FileManager.default.attributesOfItem(atPath: folder.appendingPathComponent("b.gif").path))?[.size] as? Int) ?? 0 }
    var sizes: [Int] = []
    for n in 0..<120 {
        autoreleasepool {
            let context = Bits.context(900, 560)!
            context.setFillColor(CGColor(srgbRed: 0.9, green: 0.95, blue: 1, alpha: 1))
            context.fill(CGRect(x: 0, y: 0, width: 900, height: 560))
            context.setFillColor(CGColor(srgbRed: 0.8, green: 0.1, blue: 0.1, alpha: 1))
            context.fill(CGRect(x: 100 + n * 5, y: 200, width: 40, height: 40))
            strip.add(context.makeImage()!, 8)
        }
        sizes.append(written())
    }
    check(strip.end() && zip(sizes.dropFirst(), sizes.dropFirst(2)).allSatisfy(<) && sizes[119] - sizes[60] < 60 * 4000, "every picture is written when the next one comes, and only what moved: \(sizes.last ?? 0) bytes")
    let moved = CGImageSourceCreateWithURL(folder.appendingPathComponent("b.gif") as CFURL, nil)!, end = CGImageSourceCreateImageAtIndex(moved, 119, nil)
    check(CGImageSourceGetCount(moved) == 120 && end?.width == 900 && end?.height == 560, "every picture is whole again: \(CGImageSourceGetCount(moved)) \(end?.width ?? 0) x \(end?.height ?? 0)")
    if let end { check(tone(end, 715, 340)[0] > 180 && tone(end, 715, 340)[1] < 60 && tone(end, 650, 340)[1] > 220 && tone(end, 20, 20)[1] > 220, "the red one is where it went, and nowhere else: \(tone(end, 715, 340)) \(tone(end, 650, 340)) \(tone(end, 20, 20))") }
    check(Gif.rate(10) == 12 && abs(Gif.rate(90) - 600 / 90) < 0.01, "long ones have fewer pictures a second")
    let order = Film.Order(Film.Order.words(film, display: 3, area: CGRect(x: 1.5, y: 2, width: 300, height: 200), hiding: [4, 5], sound: true, pointer: false, seconds: 60))
    check(order?.area == CGRect(x: 1.5, y: 2, width: 300, height: 200) && order?.hiding == [4, 5] && order?.sound == true && order?.pointer == false && order?.display == 3, "what a recording is told")
    check(Film.size(CGSize(width: 301, height: 201), scale: 1) == (300, 200) && Film.size(CGSize(width: 3000, height: 1000), scale: 2) == (4096, 1364), "sizes an encoder takes: \(Film.size(CGSize(width: 3000, height: 1000), scale: 2))")
}
