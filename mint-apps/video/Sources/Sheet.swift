// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// All the settings of a video, on a few pages. Each line is a name, what can be chosen, and a few words when they are needed.

import AppKit
import UniformTypeIdentifiers

@MainActor
final class Sheet {
    static let pages = ["Picture", "Clean up", "Video", "Sound", "Subtitles", "Chapters", "File"]
    private let item: Item, film: Film, wide: CGFloat
    private let first: Plan
    /// Always as it is now: the part that is kept is picked beside this page.
    private var plan: Plan { item.plan ?? first }
    /// A change of the settings. `redraw`: other lines change with it. `picture`: the picture changes.
    private let changed: ((inout Plan) -> Void, _ redraw: Bool, _ picture: Bool) -> Void
    private(set) var view = Flat()
    private var y: CGFloat = 0
    private static let left: CGFloat = 168

    init(_ item: Item, _ film: Film, _ plan: Plan, page: Int, wide: CGFloat, changed: @escaping ((inout Plan) -> Void, Bool, Bool) -> Void) {
        (self.item, self.film, self.first, self.wide, self.changed) = (item, film, plan, wide, changed)
        view = Flat.card(NSRect(x: 0, y: 0, width: wide, height: 10))
        y = 10
        switch page {
        case 0: picture()
        case 1: clean()
        case 2: video()
        case 3: sound()
        case 4: subtitles()
        case 5: chapters()
        default: file()
        }
        view.setFrameSize(NSSize(width: wide, height: y + 8))
    }

    private func set(_ redraw: Bool = true, _ picture: Bool = false, _ change: (inout Plan) -> Void) { changed({ change(&$0); $0.settle() }, redraw, picture) }

    /// The page is left: its controls hold it, and it holds them.
    func end() { view.subviews.forEach { $0.removeFromSuperview() } }

    // --- lines

    private func row(_ title: String, _ controls: [NSView], _ hint: String = "") {
        let name = label(title, size: 12.5)
        name.lineBreakMode = .byTruncatingMiddle
        name.frame = NSRect(x: 16, y: y + 9, width: Sheet.left - 24, height: 17)
        if name.intrinsicContentSize.width > name.frame.width { name.toolTip = title }
        view.addSubview(name)
        var x = Sheet.left
        for control in controls {
            control.setFrameOrigin(NSPoint(x: x, y: y + (34 - control.frame.height) / 2))
            view.addSubview(control)
            x += control.frame.width + 10
        }
        y += 34
        if !hint.isEmpty { note(hint, x: Sheet.left + 2, up: 2) }
    }

    private func note(_ words: String, x: CGFloat = 16, up: CGFloat = 0) {
        let text = label(words, size: 11.5, color: Look.soft)
        text.maximumNumberOfLines = 0
        text.lineBreakMode = .byWordWrapping
        text.preferredMaxLayoutWidth = wide - x - 16
        let high = ceil(text.sizeThatFits(NSSize(width: wide - x - 16, height: 1000)).height)
        text.frame = NSRect(x: x, y: y - up, width: wide - x - 16, height: high)
        view.addSubview(text)
        y += high + 6 - up
    }

    private func tick(_ title: String, _ on: Bool, hint: String? = nil, _ job: @escaping (Bool) -> Void) { row("", [Tick.make(title, on, hint: hint, job)]) }
    private func value(_ text: String, _ wide: CGFloat = 96) -> NSTextField {
        let words = label(text, size: 12, color: Look.soft)
        words.setFrameSize(NSSize(width: wide, height: 16))
        return words
    }

    // --- pages

    private func picture() {
        let recipe = plan.recipe, most = min(recipe.most.wide, recipe.most.high)
        let sizes = [("0", "As the video has it"), ("2160", "4K"), ("1440", "1440p"), ("1080", "1080p"), ("720", "720p"), ("576", "576p"), ("540", "540p"), ("480", "480p"), ("360", "360p"), ("240", "240p")]
        let now = most == 0 && recipe.most.high > 0 ? recipe.most.high : most
        let shape = plan.shape(film), seen = shape.box ?? (shape.wide, shape.high)
        row("Biggest size", [Pop.make(sizes, "\(now)", label: "Biggest size") { [self] id in
            let high = Int(id) ?? 0
            set(true, true) { $0.recipe.most = high == 0 ? (0, 0) : ((high * 16 / 9 + 1) / 2 * 2, high) }
        }, value(plan.send > 0 ? "As it fits" : "\(seen.0) × \(seen.1)", 110)])
        row("Black edges", [Pop.make([("0", "Cut off by themselves"), ("1", "Cut off, but carefully"), ("2", "Leave them"), ("3", "Cut by hand")], "\(recipe.cut)", label: "Black edges") { [self] id in
            set(true, true) { $0.recipe.cut = Int(id) ?? 0; if id == "3", $0.bars == nil { $0.bars = $0.byHand(film) } }
        }])
        if recipe.cut == 3 {
            let bars = plan.byHand(film)
            let ends: [(String, WritableKeyPath<Edges, Int>, Int)] = [("Top", \.top, film.height), ("Bottom", \.bottom, film.height), ("Left", \.left, film.width), ("Right", \.right, film.width)]
            var fields: [NSView] = []
            for (name, path, whole) in ends {
                let word = value(name)
                word.setFrameSize(NSSize(width: ceil(word.intrinsicContentSize.width) + 2, height: 16))
                fields.append(word)
                fields.append(Typed.make("\(bars[keyPath: path])", label: "Cut at the \(name.lowercased())", wide: 46) { [self] text in
                    let cut = min(max(0, (Int(text) ?? 0) / 2 * 2), whole / 2 - 16)
                    set(true, true) { var new = $0.byHand(film); new[keyPath: path] = max(0, cut); $0.bars = new }
                })
            }
            row("", fields)
        }
        row("Turn it", [Pop.make([("0", "As it is"), ("90", "To the right"), ("180", "Upside down"), ("270", "To the left")], "\(recipe.turn)", label: "Turn it", wide: 150) { [self] id in
            set(true, true) { $0.recipe.turn = Int(id) ?? 0 }
        }, Tick.make("As in a mirror", recipe.mirror) { [self] on in set(true, true) { $0.recipe.mirror = on } }])
        let frames = [("0", "None"), ("1.7778", "Wide, 16:9"), ("0.5625", "Tall, 9:16, for Reels and Shorts"), ("1", "Square"), ("1.3333", "4:3"), ("0.8", "4:5")]
        let frame = frames.first { abs((Double($0.0) ?? 0) - plan.frame) < 0.01 }?.0 ?? "0"
        row("Add black borders", [Pop.make(frames, frame, label: "Add black borders") { [self] id in set(true, true) { $0.frame = Double(id) ?? 0 } }])
    }

    private static let strengths = [("off", "Off"), ("ultralight", "A touch"), ("light", "Light"), ("medium", "Medium"), ("strong", "Strong")]
    private static let more = strengths + [("stronger", "Stronger"), ("verystrong", "Very strong")]

    private func clean() {
        let recipe = plan.recipe
        row("Noise and grain", [Pop.make(Sheet.strengths, recipe.noise, label: "Noise and grain", wide: 130) { [self] id in set(true, true) { $0.recipe.noise = id } }]
            + (recipe.noise == "off" ? [] : [Pop.make([("nlmeans", "Careful, slow"), ("hqdn3d", "Quick")], recipe.noiseWay, label: "How", wide: 140) { [self] id in
                set(false, true) { $0.recipe.noiseWay = id } }]))
        row("Sharpen", [Pop.make(Sheet.more, recipe.sharp, label: "Sharpen", wide: 130) { [self] id in set(false, true) { $0.recipe.sharp = id } }])
        row("Blocks", [Pop.make(Sheet.more, recipe.blocks, label: "Blocks", wide: 130) { [self] id in set(false, true) { $0.recipe.blocks = id } }], "The little squares of a video that was made too small.")
        row("Colour edges", [Pop.make(Sheet.more, recipe.edges, label: "Colour edges", wide: 130) { [self] id in set(false, true) { $0.recipe.edges = id } }])
        row("Stripes", [Pop.make([("off", "Leave them"), ("auto", "Take them out where they are"), ("always", "Take them out everywhere")], recipe.stripes, label: "Stripes") { [self] id in
            set(false, true) { $0.recipe.stripes = id } }], film.combed ? "This video has some." : "Old TV and camcorder videos have them when things move.")
        tick("A film that was changed for TV (30 pictures a second back to 24)", recipe.telecine) { [self] on in set(false, false) { $0.recipe.telecine = on } }
        tick("Steps in skies and shadows", recipe.bands, hint: "Smooths them (deband)") { [self] on in set(false, true) { $0.recipe.bands = on } }
        tick("Black and white", recipe.gray) { [self] on in set(false, true) { $0.recipe.gray = on } }
        if film.bright, !recipe.coder.deep {
            note("HDR becomes normal colours: this kind of picture data can't hold it.", x: Sheet.left + 2)
        } else if film.bright {
            tick("HDR to normal colours", recipe.plain, hint: "For screens that can't show HDR") { [self] on in set(false, true) { $0.recipe.plain = on } }
        }
    }

    private func video() {
        let recipe = plan.recipe, coder = recipe.coder
        row("Kind of picture data", [Pop.make(Coder.list.filter { $0.homes.contains(recipe.home) && (plan.send == 0 || $0.hasQuality) }.map { ($0.id, $0.title) }, recipe.coderID, label: "Kind of picture data", wide: 270) { [self] id in
            set(true, false) { $0.recipe.coderID = id; $0.look = "" } }])
        if plan.send > 0 {
            note("How good it can be follows from the size it has to fit in.", x: Sheet.left + 2)
        } else if coder.hasQuality {
            row("Go by", [Pop.make([("quality", "How good it looks"), ("rate", "A fixed data rate")], recipe.byQuality ? "quality" : "rate", label: "Go by", wide: 180) { [self] id in
                set(true, false) { $0.recipe.byQuality = id == "quality" } }])
        }
        if plan.send == 0, coder.hasQuality, recipe.byQuality {
            let said = value(Sheet.number(recipe.quality), 40), up = coder.to > coder.from
            let from = up ? recipe.quality : -recipe.quality
            row("Smaller or better", [Knob.make(up ? coder.from : -coder.from, up ? coder.to : -coder.to, from, label: "Smaller or better", wide: 260) { [self] at, last in
                let new = (abs(at) * 2).rounded() / 2
                said.stringValue = Sheet.number(new)
                if last { set(false, false) { $0.recipe.quality = new } }
            }, said])
        }
        if plan.send == 0, !recipe.byQuality, coder.hasQuality {
            row("Data rate", [Typed.make("\(recipe.kbps)", label: "Data rate in kilobits a second", wide: 70) { [self] text in
                set(true, false) { $0.recipe.kbps = min(500_000, max(50, Int(text) ?? $0.recipe.kbps)) } }, value("kbit/s", 50),
                Tick.make("In two passes", recipe.twice, hint: "Takes twice as long and looks better") { [self] on in set(false, false) { $0.recipe.twice = on } }])
        }
        if coder.speeds.count > 1 {
            let at = coder.speeds.firstIndex(of: recipe.speed) ?? coder.speeds.count / 2, said = value(recipe.speed, 80)
            row("Quicker or smaller", [Knob.make(0, Double(coder.speeds.count - 1), Double(at), steps: coder.speeds.count, label: "Quicker or smaller", wide: 260) { [self] at, last in
                let new = coder.speeds[min(coder.speeds.count - 1, max(0, Int(at.rounded())))]
                said.stringValue = new
                if last { set(false, false) { $0.recipe.speed = new } }
            }, said])
        }
        let rates = ["", "5", "10", "12", "15", "20", "23.976", "24", "25", "29.97", "30", "48", "50", "59.94", "60", "72", "75", "90", "100", "120"]
        row("Pictures a second", [Pop.make(rates.map { ($0, $0.isEmpty ? "As the video has it" : $0) }, recipe.rate, label: "Pictures a second", wide: 160) { [self] id in
            set(false, false) { $0.recipe.rate = id } },
            Tick.make("Always the same", recipe.steady, hint: "Some editing programs need it") { [self] on in set(false, false) { $0.recipe.steady = on } }])
        let tunes = ["film": "Films", "animation": "Cartoons", "grain": "Grain that should stay", "stillimage": "Slides", "fastdecode": "Weak devices", "zerolatency": "Live video", "screen": "Screen recordings",
                     "vq": "Eyes", "psnr": "Measurements"]
        if !coder.tunes.isEmpty {
            row("Made for", [Pop.make([("", "Anything")] + coder.tunes.map { ($0, tunes[$0] ?? $0) }, recipe.tune == "none" ? "" : recipe.tune, label: "Made for") { [self] id in set(false, false) { $0.recipe.tune = id } }])
        }
        if !coder.profiles.isEmpty {
            row("Profile", [Pop.make([("auto", "Best one by itself")] + coder.profiles.map { ($0, $0) }, recipe.profile, label: "Profile", wide: 180) { [self] id in set(false, false) { $0.recipe.profile = id } }])
        }
        if coder.hasQuality, coder.id != "theora" {
            row("Own options", [Typed.make(recipe.extra, label: "Own options for the encoder", wide: 300, hint: "keyint=60:bframes=4") { [self] text in
                set(false, false) { $0.recipe.extra = text.trimmingCharacters(in: .whitespaces) } }])
        }
    }
    private static func number(_ value: Double) -> String { value == value.rounded() ? "\(Int(value))" : String(format: "%.1f", value) }

    private var picks: [Pick] { plan.picks(film) }

    private func sound() {
        guard !film.sounds.isEmpty else { return note("This video has no sound.") }
        let picks = picks, coders = Pick.coders(plan.recipe.home)
        func change(_ number: Int, _ redraw: Bool = false, _ job: (inout Pick) -> Void) {
            var all = self.picks
            if let at = all.firstIndex(where: { $0.number == number }) { job(&all[at]) }
            set(redraw, false) { $0.sounds = all }
        }
        for track in film.sounds {
            let pick = picks.first { $0.number == track.number }
            let box = Tick.make(track.words, pick != nil) { [self] on in
                var all = self.picks.filter { $0.number != track.number }
                if on { all.append(Pick(number: track.number, coder: picks.first?.coder ?? coders[0].id, kbps: picks.first?.kbps ?? 160, mix: picks.first?.mix ?? "stereo")) }
                set(true, false) { $0.sounds = all.sorted { $0.number < $1.number } }
            }
            box.setFrameOrigin(NSPoint(x: 16, y: y + 8))
            box.setFrameSize(NSSize(width: min(box.frame.width, wide - 32), height: box.frame.height))
            view.addSubview(box)
            y += 34
            guard let pick else { continue }
            if plan.send > 0 { continue }                        // (its size is worked out)
            row("   Kind", [Pop.make(coders, pick.coder, label: "Kind of sound", wide: 210) { id in change(track.number, true) { $0.coder = id; $0.kbps = Pick.usual(id) } }]
                + (pick.hasRate ? [Pop.make([64, 80, 96, 128, 160, 192, 224, 256, 320, 384, 448, 512, 640].map { ("\($0)", "\($0) kbit/s") }, "\(pick.kbps)", label: "Data rate", wide: 110) { id in
                    change(track.number) { $0.kbps = Int(id) ?? 160 } }] : []))
            guard pick.coder != "copy" else { continue }
            let said = value(pick.gain == 0 ? "" : String(format: "%+.0f dB", pick.gain), 50)
            row("   Speakers", [Pop.make([("mono", "One (mono)"), ("stereo", "Two (stereo)"), ("dpl2", "Dolby Surround"), ("5point1", "5.1"), ("7point1", "7.1")], pick.mix, label: "Speakers", wide: 150) { id in
                change(track.number) { $0.mix = id } }])
            row("   Louder or quieter", [Knob.make(-20, 20, pick.gain, label: "Louder or quieter", wide: 200) { at, last in
                said.stringValue = at.rounded() == 0 ? "" : String(format: "%+.0f dB", at)
                if last { change(track.number) { $0.gain = at.rounded() } }
            }, said])
            row("", [Tick.make("Quiet parts louder", pick.night, hint: "For films at night") { on in change(track.number) { $0.night = on } },
                     Tick.make("Less hiss", pick.calm) { on in change(track.number) { $0.calm = on } }])
        }
        if plan.sounds == nil, plan.recipe.surround { note("If the video has AC3 surround sound, it goes in as well, as it is.") }
    }

    private func subtitles() {
        let web = plan.recipe.home == "webm"
        for track in film.words {
            let line = plan.lines.first { $0.file.isEmpty && $0.number == track.number }
            var ways = [("no", "Leave out")]
            if !web, track.text || plan.recipe.home == "mkv" { ways += [("yes", "Can be switched on"), ("on", "On from the start")] }
            ways.append(("burn", "Part of the picture"))
            row(track.words, [Pop.make(ways, Sheet.way(line), label: "Subtitles in \(track.words)", wide: 190) { [self] id in
                set(true, true) { Sheet.change(&$0.lines, id, Line(number: track.number, language: track.language), web: web) }
            }] + (line == nil || track.text ? [] : [Tick.make("Only foreign parts", line?.forced ?? false) { [self] on in
                set(false, true) { plan in if let at = plan.lines.firstIndex(where: { $0.file.isEmpty && $0.number == track.number }) { plan.lines[at].forced = on } } }]))
        }
        for line in plan.lines where !line.file.isEmpty {
            let name = (line.file as NSString).lastPathComponent
            let ways = (web ? (line.burned ? [] : [(Sheet.way(line), "Not in a WebM")]) : [("yes", "Can be switched on"), ("on", "On from the start")]) + [("burn", "Part of the picture"), ("no", "Take it out")]
            func edit(_ redraw: Bool, _ job: (inout Line) -> Void) { set(redraw, true) { plan in if let at = plan.lines.firstIndex(where: { $0.file == line.file }) { job(&plan.lines[at]) } } }
            row(name, [Pop.make(ways, Sheet.way(line), label: "Subtitles from \(name)", wide: 170) { [self] id in set(true, true) { Sheet.change(&$0.lines, id, line, web: web) } },
                       Pop.make(Sheet.languages, line.language, label: "Language", wide: 110) { id in edit(false) { $0.language = id } },
                       Typed.make(line.late == 0 ? "" : Sheet.number(line.late), label: "Seconds later", wide: 60, hint: "+0 s") { text in
                           edit(false) { $0.late = min(36_000, max(-36_000, Double(text.replacingOccurrences(of: ",", with: ".")) ?? 0)) } }])
        }
        if film.words.isEmpty, plan.lines.isEmpty { note("This video has no subtitles of its own.") }
        let add = Soft.make("Add a subtitle file…", symbol: "plus") { [weak self] in self?.ask() }
        add.setFrameOrigin(NSPoint(x: 16, y: y + 4))
        view.addSubview(add)
        y += 38
        if web { note("A WebM can't hold subtitles. They can be part of the picture.") }
    }
    private static let languages: [(String, String)] = [("und", "Language"), ("eng", "English"), ("ara", "Arabic"), ("ben", "Bengali"), ("chi", "Chinese"), ("dut", "Dutch"), ("fre", "French"), ("ger", "German"),
        ("hin", "Hindi"), ("ind", "Indonesian"), ("ita", "Italian"), ("jpn", "Japanese"), ("kor", "Korean"), ("mar", "Marathi"), ("pol", "Polish"), ("por", "Portuguese"), ("rus", "Russian"), ("spa", "Spanish"),
        ("swe", "Swedish"), ("tam", "Tamil"), ("tel", "Telugu"), ("tur", "Turkish"), ("ukr", "Ukrainian"), ("urd", "Urdu"), ("vie", "Vietnamese")]

    static func way(_ line: Line?) -> String { line.map { $0.burned ? "burn" : $0.shown ? "on" : "yes" } ?? "no" }
    /// Only one can be part of the picture, and only one can be on from the start.
    static func change(_ lines: inout [Line], _ way: String, _ line: Line, web: Bool = false) {
        let at = lines.firstIndex { $0.file == line.file && $0.number == line.number }
        var new = at.map { lines[$0] } ?? line
        if way == "no" { if let at { lines.remove(at: at) }; return }
        if way == "burn" { for n in lines.indices { lines[n].burned = false } }
        if way == "on" { for n in lines.indices { lines[n].shown = false } }
        (new.burned, new.shown) = (way == "burn", way == "on")
        if let at { lines[at] = new } else { lines.append(new) }
        if web { lines.removeAll { $0.file.isEmpty && !$0.burned } }              // (a WebM has them in the picture or not at all)
        lines.sort { ($0.file.isEmpty ? 0 : 1, $0.number) < ($1.file.isEmpty ? 0 : 1, $1.number) }
    }

    private func ask() {
        let open = NSOpenPanel()
        open.allowedContentTypes = ["srt", "ass", "ssa"].compactMap { UTType(filenameExtension: $0) }
        open.allowsMultipleSelection = true
        open.directoryURL = URL(fileURLWithPath: item.path).deletingLastPathComponent()
        guard let window = view.window else { return }
        open.beginSheetModal(for: window) { [weak self] answer in
            guard let self, answer == .OK else { return }
            self.set(true, true) { plan in for url in open.urls { Sheet.add(&plan, url.path) } }
        }
    }
    static func add(_ plan: inout Plan, _ path: String) {
        guard !plan.lines.contains(where: { $0.file == path }) else { return }
        let web = plan.recipe.home == "webm"
        change(&plan.lines, web ? "burn" : "on", Line(number: 0, file: path), web: web)
    }

    private func chapters() {
        guard film.chapters.count > 1 else { return note("This video has no chapters.") }
        tick("Keep the chapters", plan.recipe.marks) { [self] on in set(true, false) { $0.recipe.marks = on } }
        guard plan.recipe.marks else { return }
        var start = 0.0
        for (n, chapter) in film.chapters.enumerated() {
            let name = plan.chapters.flatMap { $0.indices.contains(n) ? $0[n] : nil } ?? chapter.name
            row("\(n + 1).  \(Film.clock(start.rounded()))", [Typed.make(name, label: "Name of chapter \(n + 1)", wide: 330) { [self] text in
                set(false, false) { plan in
                    var all = plan.chapters ?? film.chapters.map(\.name)
                    if all.indices.contains(n) { all[n] = text }
                    plan.chapters = all
                }
            }])
            start += chapter.seconds
        }
    }

    private func file() {
        row("Kind of file", [Pop.make(Home.list.map { ($0.id, $0.words) }, plan.recipe.home, label: "Kind of file") { [self] id in
            set(true, false) { plan in
                let mine = plan.lines.isEmpty || plan.lines == Plan.lines(film, plan.recipe.home)
                plan.recipe.home = id
                if mine { plan.lines = Plan.lines(film, id) } else {
                    plan.lines = plan.lines.filter { line in line.burned || !line.file.isEmpty || (id != "webm" && (id == "mkv" || film.words.first { $0.number == line.number }?.text == true)) }
                }
                let coders = Pick.coders(id).map(\.0)
                if let sounds = plan.sounds {
                    plan.sounds = sounds.map { pick in var pick = pick; if !coders.contains(pick.coder) { pick.coder = coders[0]; pick.kbps = Pick.usual(coders[0]) }; return pick }
                }
            }
        }])
        row("Name", [Typed.make(item.name, label: "Name", wide: 330) { [self] text in
            item.name = Works.clean(text)
            set(false, false) { _ in }
        }])
        if ["mp4", "mov"].contains(plan.recipe.home) {
            tick("Starts at once on web pages", plan.recipe.web) { [self] on in set(false, false) { $0.recipe.web = on } }
        }
        tick("Keep its title, date and place", plan.recipe.facts) { [self] on in set(false, false) { $0.recipe.facts = on } }
    }
}
