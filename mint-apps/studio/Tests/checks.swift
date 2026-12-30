// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit
import AVFoundation

@MainActor
enum Checks {
    private static var done = 0, wrong = 0
    static func that(_ ok: Bool, _ what: String) {
        done += 1
        if !ok { wrong += 1; print("WRONG: \(what)") }
    }
    static func same<T: Equatable>(_ a: T, _ b: T, _ what: String) { that(a == b, "\(what): \(a) is not \(b)") }
    static func near(_ a: Double, _ b: Double, _ what: String, by: Double = 0.001) { that(abs(a - b) <= by, "\(what): \(a) is not \(b)") }
    static func end() -> Never {
        print("\(done) checks, \(wrong) wrong")
        exit(wrong == 0 ? 0 : 1)
    }

    /// Files let go on the notch while others are still being opened come after those.
    static func drops() async {
        let studio = Studio()
        studio.take([URL(fileURLWithPath: "/nowhere/first.mov")])
        that(studio.opening, "it opens the first")
        studio.take([URL(fileURLWithPath: "/nowhere/second.mov")])
        studio.take([URL(fileURLWithPath: "/nowhere/third.mov")])
        for _ in 0..<500 where studio.opening || studio.trouble?.contains("third") != true { try? await Task.sleep(nanoseconds: 10_000_000) }
        that(!studio.opening && ["first", "second", "third"].allSatisfy { studio.trouble?.contains($0) == true }, "then the others, and none is left out: \(studio.trouble ?? "nothing")")
    }

    static func logic() {
        clips()
        cuts()
        words()
        files()
        pointer()
        zooms()
        pauses()
        shapes()
        pictures()
        recording()
        names()
    }

    /// Ten seconds of footage "a", five of "b".
    static func project() -> Project {
        var out = Project(name: "Test")
        var a = Source(id: "a", kind: "video", name: "a", file: "/a.mov", length: 10, wide: 1920, high: 1080), b = a
        a.sounds = true
        (b.id, b.length) = ("b", 5)
        out.sources = [a, b]
        out.clips = [Clip(id: "1", source: "a", from: 0, to: 10), Clip(id: "2", source: "b", from: 0, to: 5)]
        return out
    }
    private static func ends(_ project: Project) -> [[Double]] { project.clips.map { [$0.from, $0.to].map { ($0 * 1000).rounded() / 1000 } } }

    private static func clips() {
        var p = project()
        same(p.long, 15, "how long")
        same(p.spot(at: 12), Project.Spot(clip: 1, time: 2), "what is seen at 12 s")
        same(p.spot(at: 99)?.time, 5, "after the end: the last moment")
        same(p.time(of: 2, in: "b"), 12, "when a moment is seen")
        p.clips[0].speed = 2
        near(p.time(of: 8, in: "a") ?? -1, 4, "twice as fast")
        near(p.time(of: 1, in: "b") ?? -1, 6, "and what follows comes sooner")
        let n = p.split(at: 2)
        same(n, 1, "split")
        same(ends(p), [[0, 4], [4, 10], [0, 5]], "split at the right moment of the footage")
        that(p.clips[0].id != p.clips[1].id, "two pieces, two ids")
        that(p.split(at: 2) == nil, "nothing to split at an edge")
        same(p.times(from: 3, to: 6, in: "a").count, 1, "a split does not break what lasts over it")
        p.move(2, to: 0)
        same(p.clips.map(\.source), ["b", "a", "a"], "moved to the beginning")
        p.move(0, to: 3)
        same(p.clips.map(\.source), ["a", "a", "b"], "and to the end")
        p.trim(2, from: 1, to: 99)
        same(ends(p)[2], [1, 5], "not longer than its footage")
        p.trim(2, from: 7)
        that(p.clips[2].long >= Project.least - 1e-9, "never shorter than nothing")
        p.zooms = [Zoom(source: "b", from: 0, to: 1), Zoom(source: "a", from: 0, to: 1)]
        p.remove(2)
        same(p.sources.map(\.id), ["a"], "footage nobody sees goes")
        same(p.zooms.map(\.source), ["a"], "and its zooms")
        p.remove(1); p.remove(0)
        same(p.clips.count, 1, "the last piece stays")
    }

    private static func cuts() {
        var p = project()
        p.cut(4...12)
        same(ends(p), [[0, 4], [2, 5]], "cut over two pieces")
        p.cut(0...100)
        same(ends(p), [[0, 4], [2, 5]], "never all of it")
        p = project()
        p.cut([1...2, 3...4, 9.99...10], in: "a")
        same(ends(p), [[0, 1], [2, 3], [4, 9.99], [0, 5]], "moments of one footage")
        same(Set(p.clips.map(\.id)).count, 4, "every piece has its own id")
        that(p.isShorter && !project().isShorter, "it knows that something is missing")
        p.restore()
        same(ends(p), [[0, 10], [0, 5]], "brought back")
        // what is left stays as it is: its speed, its volume, its place
        p = project()
        p.cut([4...6], in: "a")
        (p.clips[0].speed, p.clips[1].loud) = (2, 0.5)
        p.move(2, to: 0)
        p.restore()
        same(ends(p), [[0, 5], [0, 6], [6, 10]], "brought back where it was"); same(p.clips.map(\.speed), [1, 2, 1], "as fast as it was"); same(p.clips.map(\.loud), [1, 1, 0.5], "as loud as it was")
        p = project()
        p.cut(9...15)
        same(ends(p), [[0, 9]], "all of the second one is gone")
        p.restore()
        same(ends(p), [[0, 10], [0, 5]], "and comes back after the first")
        p.cut([0...10], in: "a")
        p.restore()
        same(ends(p), [[0, 10], [0, 5]], "or before the second")
        p.hurry([2...6], in: "a", speed: 4)
        p.cut(0...0.5)
        p.restore()
        same(p.clips.map(\.speed), [1, 4, 1, 1], "what goes by fast still does"); same(ends(p).first, [0, 2], "and the beginning is there")
        p = project()
        p.keep(2...11)
        same(ends(p), [[2, 10], [0, 1]], "only this part")
        p = project()
        p.cut([0.3...1], in: "a")
        p.trim(0, from: 0.3)
        p.cut(5...6)
        same(p.clips.count, 4, "the shortest piece there can be isn't lost when something else is cut")
        p = project()
        p.hurry([2...6], in: "a", speed: 4)
        same(p.clips.map(\.speed), [1, 4, 1, 1], "fast in the middle")
        same(p.clips[1].loud, 0, "and silent")
        near(p.long, 12, "three seconds less")
        p.hurry([1...7], in: "a", speed: 4)
        same(p.clips.map(\.speed).max(), 4, "never faster than that, however often"); same(ends(p), [[0, 1], [1, 2], [2, 6], [6, 7], [7, 10], [0, 5]], "only what wasn't yet")
        var fast = project()
        fast.clips[0].speed = 2
        fast.cut(1...2)
        same(ends(fast), [[0, 2], [4, 10], [0, 5]], "cut in a faster piece")
    }

    private static func words() {
        let said = Hearing.apart(" Well, um", from: 1, to: 2)
        same(said.map(\.text), ["Well,", "um"], "one piece, two words")
        near(said.last?.to ?? 0, 2, "they end together")
        that(Hearing.isEmpty(Word(from: 0, to: 1, text: "Um,")) && !Hearing.isEmpty(Word(from: 0, to: 1, text: "umbrella")), "um is empty, umbrella isn't")
        var p = project()
        p.words["a"] = [Word(from: 0, to: 0.5, text: "So"), Word(from: 0.6, to: 1.0, text: "um"), Word(from: 1.1, to: 1.5, text: "click"), Word(from: 5, to: 5.5, text: "Then")]
        p.cut(Hearing.fillers(p.words["a"]!), in: "a")
        that(p.time(of: 0.8, in: "a") == nil && p.time(of: 1.3, in: "a") != nil && p.time(of: 0.2, in: "a") != nil, "only the um goes")
        p.lines.show = true
        let lines = Scene.lines(p, wide: 1000, size: 48)
        same(lines.map { $0.words.map(\.text).joined(separator: " ") }, ["So click", "Then"], "captions follow the cuts, and a pause ends a line")
        let srt = Export.srt(p)
        that(srt.hasPrefix("1\n00:00:00,000 --> ") && srt.contains("\nSo click\n") && srt.contains("\n2\n"), "an .srt file: \(srt)")
        same(Export.srt(project()), "", "no words, no captions")
    }

    private static func files() {
        var p = project()
        p.zooms = [Zoom(source: "a", from: 1, to: 2, auto: true)]
        p.marks = [Mark(source: "a", kind: "hide", from: 0, to: 1)]
        p.words["a"] = [Word(from: 0, to: 1, text: "Grüße 👋")]
        p.sources[0].mic = Side(file: "mic.mov", late: -0.2, length: 9)
        same(try? Paper.read(Paper.write(p)), p, "written and read")
        // an older version knew less
        let old = #"{"name":"Old","sources":[{"id":"a","kind":"image","file":"/x.png","wide":10,"high":10}],"clips":[{"source":"a","to":5}],"frame":{"space":0.1},"something":{"new":1}}"#
        let read = try? Paper.read(Data(old.utf8))
        that(read?.frame.space == 0.1 && read?.frame.shadow == 0.5 && read?.isPicture == true && read?.clips.first?.speed == 1, "what isn't in an old file has its usual value")
        that((try? Paper.read(Data(#"{"version":99}"#.utf8))) == nil && (try? Paper.read(Data("[]".utf8))) == nil && (try? Paper.read(Data())) == nil, "a newer or broken file is refused")
        let place = FileManager.default.temporaryDirectory.appendingPathComponent("mint-studio-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: place) }
        same(Export.free(place, "a/b:c", "mp4").lastPathComponent, "a-b-c.mp4", "a name for a file")
        same(Export.free(place, "../..", "mp4").deletingLastPathComponent().standardizedFileURL, place.standardizedFileURL, "it stays in the folder")
        same(Export.free(place, "", "gif").lastPathComponent, "Mint Studio.gif", "no name")
        try? Data().write(to: place.appendingPathComponent("Film.mp4"))
        same(Export.free(place, "Film", "mp4").lastPathComponent, "Film 2.mp4", "never over a file")
        same(Works.kind(URL(fileURLWithPath: "/x/a.MP4")), "video", "a video"); same(Works.kind(URL(fileURLWithPath: "/x/a.heic")), "image", "a picture"); same(Works.kind(URL(fileURLWithPath: "/x/a.mp3")), "sound", "a sound")
        that(Works.kind(URL(fileURLWithPath: "/x/a.txt")) == nil, "a text is none of them")
        that((try? Works.trash(place)) == nil, "only projects can be thrown away")
        same(Works.shifted([1, 2, 3], late: 2 / Peaks.rate), [0, 0, 1, 2, 3], "a sound that began later"); same(Works.shifted([1, 2, 3], late: -1 / Peaks.rate), [2, 3], "or sooner")
    }

    private static func log(_ rows: [String]) -> Pointer { Pointer(rows.joined(separator: "\n")) }

    private static func pointer() {
        let p = log([#"["p",0,0,0,1,1,100,50,1000,500]"#, #"["m",0,100,50]"#, #"["s",0,0,"pointer-0.png",17,23,4,4]"#, #"["l",0,0]"#, #"["m",1,600,300]"#, #"["d",2,1100,550]"#, #"["u",2.1]"#, #"["k",3,"⌘ K"]"#, #"["k",3.5,""]"#, #"["m",4,"#])
        same(p.moves.count, 3, "moves (a click is one too, half a line none)")
        near(p.moves[1].x, 0.5, "parts of the picture"); near(p.moves[1].y, 0.5, "from the top")
        near(p.presses.first?.up ?? 0, 2.1, "until it was let go")
        same(p.keys.map(\.words), ["⌘ K", ""], "a shortcut, and that something was typed")
        same(p.look(at: 1), 0, "its shape")
        // a window that moves: the same place in it stays the same
        let moved = log([#"["p",0,0,0,1,1,0,0,1000,500]"#, #"["m",0.5,500,250]"#, #"["p",1,0,0,1,1,200,0,1000,500]"#, #"["m",1.5,700,250]"#])
        near(moved.moves.last?.x ?? 0, 0.5, "in a window that was moved")
        // a window that got half as wide keeps its shape, and the pointer is where it was in it
        same(Pointer.fitted([0, 0, 0.5, 1]), CGRect(x: 0.25, y: 0, width: 0.5, height: 1), "narrower"); same(Pointer.fitted([0, 0, 0.8, 0.8]), CGRect(x: 0, y: 0, width: 1, height: 1), "smaller, with the same shape")
        let thin = log([#"["p",0,0,0,0.5,1,0,0,500,1000]"#, #"["m",0.5,250,250]"#, #"["m",0.7,0,1000]"#, #"["m",0.8,-10,0]"#])
        same(thin.moves.map { [$0.x, $0.y] }.prefix(2), [[0.5, 0.25], [0.25, 1]], "the pointer in it"); near(thin.moves[2].x, 0.24, "just beside it, not at the edge of the picture")
        let beside = log([#"["p",0,0,0,0.5,1,0,0,500,1000]"#, #"["d",1,-10,500]"#, #"["u",1.1]"#, #"["d",9,250,500]"#, #"["u",9.1]"#])
        same(AutoZoom.zooms(beside, source: "a", length: 20).map(\.x), [0.5], "a click beside the window makes no zoom")
        // the way is smooth, but a click is where it was
        var rows = [#"["p",0,0,0,1,1,0,0,1000,1000]"#]
        for n in 0...240 { let t = Double(n) / 60; rows.append("[\"m\",\(t),\(Int(100 + 200 * t + (n % 2 == 0 ? 6 : -6))),500]") }
        rows += [#"["d",2,500,500]"#, #"["u",2.1]"#]
        let shaky = log(rows), way = Way(shaky, length: 4, smooth: 0.8), bare = Way(shaky, length: 4, smooth: 0)
        near(way.at(2).x, 0.5, "exact at a click", by: 0.004)
        func shake(_ way: Way) -> Double { (30..<90).map { n in let a = way.at(Double(n) / 60).x, b = way.at(Double(n + 1) / 60).x, c = way.at(Double(n + 2) / 60).x; return abs(a - 2 * b + c) }.reduce(0, +) }
        that(shake(way) < shake(bare) / 6, "much less shaky: \(shake(way)) \(shake(bare))")
        that(Way(Pointer(), length: 4, smooth: 0.5).isEmpty, "no pointer, no way")
        // the log can go on a little longer than the picture
        let late = Way(log([#"["p",0,0,0,1,1,0,0,1000,1000]"#, #"["m",0,100,100]"#, #"["d",4.8,900,900]"#, #"["u",4.9]"#]), length: 4, smooth: 0.8)
        that(!late.isEmpty && late.at(1).x < 0.2, "a click after the end changes nothing")
        // files that begin later say so, for a recording that breaks off
        same(log([#"["b",0.42,"mic.mov"]"#, #"["b",1.5,"camera.mov"]"#]).late, ["mic.mov": 0.42, "camera.mov": 1.5], "how late the voice is")
    }

    private static func zooms() {
        var rows = [#"["p",0,0,0,1,1,0,0,1000,1000]"#, #"["m",0,500,500]"#]
        for t in [3.0, 4.0, 20.0] { rows += ["[\"d\",\(t),300,300]", "[\"u\",\(t + 0.1)]"] }
        rows += [#"["d",40,-50,300]"#, #"["u",40.1]"#]
        let made = AutoZoom.zooms(log(rows), source: "a", length: 60)
        same(made.count, 2, "clicks close together are one zoom, and one outside of the picture is none")
        that(made.allSatisfy { $0.auto && $0.to > $0.from && $0.from >= 0 && $0.to <= 60 }, "inside of the footage")
        that(made[0].from < 3 && made[0].to > 4, "from before the first click to after the last")
        that(zip(made, made.dropFirst()).allSatisfy { $0.to <= $1.from }, "one after the other")
        let still = AutoZoom.still(log(rows), length: 60, least: 2)
        that(still.contains { $0.lowerBound > 4 && $0.upperBound < 20.01 } && !still.contains { $0.contains(20.0) && $0.contains(19.0) }, "where nothing was done: \(still)")
        same(AutoZoom.zooms(Pointer(), source: "a", length: 9).count, 0, "nothing done, no zooms")

        var p = project()
        p.zooms = [Zoom(source: "a", from: 3, to: 6, scale: 2, follow: false, x: 0.25, y: 0.25)]
        let camera = Camera(p, ways: [:], view: { _ in (1, 1) }, inside: { ($1, $2) })
        near(camera.at(0).zoom, 1, "all of it at first"); near(camera.at(5.5).zoom, 2, "close", by: 0.03)
        near(camera.at(9.5).zoom, 1, "and back", by: 0.03)
        var last = camera.at(0).zoom, most = 0.0
        for n in 1...900 { let now = camera.at(Double(n) / 60).zoom; most = max(most, abs(now - last)); last = now }
        that(most < 0.08, "never a jump: \(most)")
        p.zooms = []
        near(Camera(p, ways: [:], view: { _ in (1, 1) }, inside: { ($1, $2) }).at(5).zoom, 1, "no zoom")
    }

    private static func pauses() {
        // two sentences with a second and a half between them, over a little noise
        func sound(_ parts: [(Double, Float)]) -> [Float] { parts.flatMap { part in (0..<Int(part.0 * Peaks.rate)).map { n in part.1 * (0.8 + 0.2 * Float(n % 3) / 2) } } }
        let found = Pauses.find(sound([(2, 0.4), (1.5, 0.004), (2, 0.35), (0.3, 0.004), (1, 0.4)]))
        same(found.count, 1, "a pause, not a breath")
        that(found.first.map { $0.lowerBound > 2 && $0.lowerBound < 2.4 && $0.upperBound > 3.1 && $0.upperBound < 3.5 } ?? false, "with some room on both sides: \(found)")
        same(Pauses.find(sound([(5, 0.4)])).count, 0, "no pause in music"); same(Pauses.find(sound([(5, 0.001)])).count, 0, "nor where nobody speaks"); same(Pauses.find([]).count, 0, "nor in nothing")
        same(Pauses.both([0...4, 6...9], [3...7], least: 0.5), [3...4, 6...7], "quiet and still at once")
        // a video that plays in what is recorded is no pause, even when nobody speaks
        let mac = sound([(3, 0), (2, 0.2), (1, 0.001)])
        same(Pauses.silent(mac, length: 8, least: 0.5).map { [($0.lowerBound * 10).rounded() / 10, $0.upperBound] }, [[0, 3], [5, 8]], "where the Mac is silent; what isn't there is silent too")
        same(Pauses.silent([], length: 4, least: 0.5), [0...4], "no sound at all")
        // music: softer under a voice, gone at the end, and never two changes at once
        for (talk, end) in [([1.0...4.5, 4.8...6.0], 6.0), ([], 1.0), ([0...1], 1), ([0...6], 6), ([0.2...0.9, 2.5...2.6, 4.39...4.41], 6), ([5.9...6.0], 6), ([0...0.02], 0.05)] as [([Stretch], Double)] {
            let ramps = Movie.ramps(talk, end: end, full: 0.2)
            that(ramps.allSatisfy { $0.to > $0.from && $0.from >= 0 && $0.to <= end + 1e-9 } && zip(ramps, ramps.dropFirst()).allSatisfy { $0.to <= $1.from + 1e-9 && $0.now == $1.was }, "one after the other, without a jump: \(ramps)")
            that(ramps.last?.now == 0 && ramps.last?.to == end, "silent at the end: \(ramps)")
        }
        let ride = VoiceWork.ride([Double](repeating: 0.1, count: 200) + [Double](repeating: 0.02, count: 200) + [Double](repeating: 1e-9, count: 50))
        that(ride.allSatisfy { $0.isFinite && $0 > 0 }, "loudness never breaks")
        that(ride[350] > ride[50] * 1.2, "the quieter voice gets louder: \(ride[50]) \(ride[350])")
        that(ride[449] < ride[350] * 1.05, "silence isn't blown up: \(ride[449])")
    }

    private static func shapes() {
        var p = project()
        same(Plan.natural(p), CGSize(width: 1920, height: 1080), "its own shape")
        p.frame.shape = "9:16"
        same(Plan.size(p, short: 1080), CGSize(width: 1080, height: 1920), "tall")
        for shape in ["auto", "16:9", "9:16", "1:1", "4:5", "4:3", "21:9"] { for short in [360, 719, 1080, 2160] {
            p.frame.shape = shape
            let size = Plan.size(p, short: CGFloat(short))
            that(Int(size.width) % 2 == 0 && Int(size.height) % 2 == 0 && size.width > 0, "\(shape) \(short): even sides")
        } }
        p.frame.shape = "auto"
        p.sources[0].crop = [0.25, 0.25, 0.5, 0.5]
        same(Plan.used(p.sources[0]), CGSize(width: 960, height: 540), "cropped")
        p.sources[0].turned = 1
        let used = Plan.used(p.sources[0])
        same(used, CGSize(width: 540, height: 960), "and turned")
        for mirror in [false, true] {
            p.sources[0].mirror = mirror
            let there = Plan.inside(p.sources[0], 0.4, 0.6), back = Plan.outside(p.sources[0], there.0, there.1)
            that(abs(back.0 - 0.4) < 1e-9 && abs(back.1 - 0.6) < 1e-9, "a place and back again")
        }
        same(Wish.size(project(), Wish(short: 2160)), CGSize(width: 3840, height: 2160), "4K"); same(Wish.size(project(), Wish(kind: "gif", short: 480)).height, 480, "a GIF")
        var small = project()
        for n in small.sources.indices { (small.sources[n].wide, small.sources[n].high) = (320, 240) }
        same(Wish.size(small, Wish(short: 2160)).height, 480, "a small one isn't blown up")
        let fit = Wish(quality: "fit", megabytes: 10)
        near(Wish.bits(CGSize(width: 1920, height: 1080), fit, length: 60) * 60 / 8e6 + 60 * 128_000 / 8e6, 9.4, "fits in 10 MB", by: 0.1)
        var film = project()
        for (minutes, most) in [(0.1, 8.0), (1, 8), (5, 8), (10, 8), (20, 10), (20, 100), (60, 50)] {
            (film.sources, film.clips) = ([film.sources[0]], [Clip(source: "a", from: 0, to: minutes * 60)])
            film.sources[0].length = minutes * 60
            for rate in [24, 60] {
                let wish = Wish(rate: rate, quality: "fit", megabytes: most), size = Wish.size(film, wish)
                that(!Wish.isTooLong(film, wish) && Wish.megabytes(film, wish) <= most, "\(minutes) minutes fit in \(most) MB: \(Wish.megabytes(film, wish))")
                that(size.height >= 270 && Int(size.width) % 2 == 0, "large enough to be seen: \(size)")
            }
        }
        film.clips[0].to = 7200
        that(Wish.isTooLong(film, Wish(quality: "fit", megabytes: 8)) && Wish.megabytes(film, Wish(quality: "fit", megabytes: 8)) > 40, "two hours don't, and it says so")
        same(Clock.words(65.36), "1:05", "a time"); same(Clock.words(65.36, tenths: true), "1:05.3", "with tenths"); same(Clock.words(3725), "1:02:05", "with hours")
    }

    private static func pictures() {
        let place = FileManager.default.temporaryDirectory.appendingPathComponent("mint-studio-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: place) }
        // red on the left, blue on the right
        guard let image = Paint.draw(400, 200, { c in c.setFillColor(CGColor(srgbRed: 1, green: 0, blue: 0, alpha: 1)); c.fill(CGRect(x: 0, y: 0, width: 200, height: 200)); c.setFillColor(CGColor(srgbRed: 0, green: 0, blue: 1, alpha: 1)); c.fill(CGRect(x: 200, y: 0, width: 200, height: 200)) }) else { return that(false, "nothing can be drawn") }
        let file = place.appendingPathComponent("two.png")
        try? NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:])?.write(to: file)
        var p = Project(name: "Picture")
        p.sources = [Source(id: "i", kind: "image", name: "two", file: file.path, wide: 400, high: 200)]
        p.clips = [Works.clip(p.sources[0])]
        that(p.isPicture, "a picture is a picture")
        let stuff = Stuff(place), cutter = Cutter(Painter.context)
        func look(_ p: Project, _ x: Int, _ y: Int, _ wide: Int = 400, _ high: Int = 200) -> [Int] {
            guard let made = try? Export.shot(Scene(p, stuff, size: CGSize(width: wide, height: high)).draw(0, main: nil, cutter: cutter), CGSize(width: wide, height: high)) else { return [] }
            let bits = NSBitmapImageRep(cgImage: made), c = bits.colorAt(x: x, y: y)
            return [c?.redComponent, c?.greenComponent, c?.blueComponent, c?.alphaComponent].map { Int((($0 ?? -1) * 10).rounded()) }
        }
        func isRed(_ c: [Int]) -> Bool { c.count == 4 && c[0] >= 8 && c[1] <= 3 && c[2] <= 3 }
        func isBlue(_ c: [Int]) -> Bool { c.count == 4 && c[2] >= 8 && c[0] <= 3 && c[1] <= 3 }
        that(isRed(look(p, 50, 100)) && isBlue(look(p, 350, 100)), "as it is: \(look(p, 50, 100))")
        p.sources[0].mirror = true
        that(isBlue(look(p, 50, 100)) && isRed(look(p, 350, 100)), "mirrored")
        p.sources[0].mirror = false
        p.sources[0].turned = 1
        that(isRed(look(p, 100, 50, 200, 400)) && isBlue(look(p, 100, 350, 200, 400)), "a quarter to the right: what was on the left is at the top")
        p.sources[0].turned = 0
        for mirror in [false, true] {                           // Turn is always to the right, as it is seen
            (p.sources[0].mirror, p.sources[0].crop) = (mirror, [0, 0, 0.75, 1])                // (150 of 300 pixels are red... on the left, or on the right in a mirror)
            for quarter in 1...4 {
                Plan.turn(&p.sources[0])
                let tall = quarter % 2 == 1, size = Plan.used(p.sources[0])
                same([size.width, size.height], tall ? [200, 300] : [300, 200], "turned \(quarter), mirror \(mirror): its size")
                let ends = tall ? (look(p, 100, 20, 200, 300), look(p, 100, 280, 200, 300)) : (look(p, 20, 100, 300, 200), look(p, 280, 100, 300, 200))
                let redFirst = (quarter == 1 || quarter == 4) != mirror
                that(isRed(redFirst ? ends.0 : ends.1) && isBlue(redFirst ? ends.1 : ends.0), "turned \(quarter) to the right, mirror \(mirror): \(ends)")
            }
            that(zip(p.sources[0].crop, [0, 0, 0.75, 1]).allSatisfy { abs($0 - $1) < 1e-9 } && p.sources[0].turned == 0, "four turns: as it was")
        }
        p.sources[0].mirror = false
        p.sources[0].crop = [0.5, 0, 0.5, 1]
        that(isBlue(look(p, 20, 100, 200, 200)), "only the right half")
        p.sources[0].crop = [0, 0, 1, 1]
        (p.frame.back, p.frame.space, p.frame.corner) = ("color:#00FF00", 0.2, 1)
        that(look(p, 4, 4)[1] >= 9 && look(p, 4, 4)[0] <= 4, "the background around it: \(look(p, 4, 4))")
        p.frame.back = "clear"
        p.frame.shadow = 0
        same(look(p, 2, 2)[3], 0, "nothing behind it")
        (p.frame.back, p.frame.space, p.frame.corner) = ("none", 0, 0)
        p.marks = [Mark(source: "i", kind: "hide", from: 0, to: 3600, x: 0.25, y: 0.5, w: 0.2, h: 0.4, color: "#00FF00", style: "fill")]
        that(look(p, 100, 100)[1] >= 9 && isRed(look(p, 20, 20)), "something hidden, and only that")
        p.marks = []
        (p.cutout.what, p.cutout.key, p.cutout.near, p.frame.back) = ("green", "#0000FF", 0.3, "clear")
        that(look(p, 350, 100)[3] == 0 && isRed(look(p, 50, 100)), "one colour away: \(look(p, 350, 100)) \(look(p, 50, 100))")
        p.cutout.what = "none"
        func gray(_ tone: Tone) -> Double {
            let one = CIImage(color: CIColor(red: 0.5, green: 0.5, blue: 0.5)).cropped(to: CGRect(x: 0, y: 0, width: 4, height: 4))
            return (try? Export.shot(Scene.toned(one, tone), CGSize(width: 4, height: 4))).flatMap { NSBitmapImageRep(cgImage: $0).colorAt(x: 1, y: 1) }.map { Double($0.greenComponent) } ?? -1
        }
        let usual = gray(Tone())
        that(gray(Tone(light: -0.8)) < usual - 0.1 && gray(Tone(light: 0.8)) > usual + 0.1, "darker and lighter")
        for wash in Paint.washes { that(Paint.wash(wash.name, 64, 36) != nil, "the background \(wash.name)") }
        same(Paint.hex(Paint.color("#3DDBA8")), "#3DDBA8", "a colour and back")
    }

    private static func recording() {
        let watch = Watch()
        that(watch.time(5) == nil, "nothing before the beginning")
        watch.begin(10)
        near(watch.time(12) ?? -1, 2, "two seconds in")
        watch.pause(13)
        that(watch.time(14) == nil, "nothing while it is paused")
        near(watch.length, 3, "and it gets no longer")
        watch.resume(20)
        near(watch.time(21) ?? -1, 4, "goes on where it was")
        watch.pause(21); watch.pause(22); watch.resume(23); watch.resume(30)
        near(watch.time(24) ?? -1, 5, "a second Pause changes nothing")
        // a camera that begins after a pause, or in the middle of one
        for (zero, asks) in [(165.0, 170.0), (103, 170)] {
            let late = Watch()
            late.pause(101); late.begin(zero); late.resume(161)
            near(late.time(asks) ?? -1, asks - max(161, zero), "the pause before its beginning doesn't count")
        }
        let whole = Watch()
        whole.begin(100); whole.pause(101); whole.resume(161)
        near(whole.place(165) ?? -1, 5, "where the camera's beginning is"); near(whole.place(103) ?? -1, 1, "in a pause: where that is"); that(whole.time(103) == nil && whole.time(100.5) == 0.5, "also asked afterwards")
        same(Log.words([.command], "k", 40), "⌘ K", "a shortcut"); same(Log.words([.control, .shift], "", 124), "⌃ ⇧ →", "with an arrow")
        same(Log.words([], "p", 35), "", "what is typed is never written down"); same(Log.words([.shift], "P", 35), "", "nor a capital"); same(Log.words([.option], "@", 37), "", "nor a sign made with ⌥")

        // of typing only that it was, once a second at most: its rhythm would tell something too
        var typed = -1.0
        let rows = [(2.13, ""), (2.31, ""), (2.9, "⌘ S"), (2.95, ""), (3.04, ""), (4.99, "")].compactMap { Log.key($0.1, $0.0, &typed) }
        same(rows.map { "\($0[1]) \($0[2])" }, ["2.0 ", "2.9 ⌘ S", "3.0 ", "4.0 "], "keys")
        that(Recorder.isDead(hears: 200, heardAny: false, last: 9, now: 10), "only zeros: the microphone is off"); that(!Recorder.isDead(hears: 200, heardAny: true, last: 9, now: 10), "a quiet room isn't")
        that(Recorder.isDead(hears: 200, heardAny: true, last: 9, now: 15), "pulled out: nothing comes any more"); that(!Recorder.isDead(hears: 0, heardAny: false, last: 0, now: 99), "no microphone at all is no trouble")

        let all = CGRect(x: 0, y: 0, width: 1000, height: 800), box = CGRect(x: 100, y: 100, width: 400, height: 300)
        func at(_ x: Double, _ y: Double) -> CGPoint { CGPoint(x: x, y: y) }
        that(VeilView.grip(at(100, 100), box).map { $0 == (-1, -1) } ?? false, "a corner"); that(VeilView.grip(at(300, 400), box).map { $0 == (0, 1) } ?? false, "an edge"); that(VeilView.grip(at(300, 200), box) == nil, "the inside is no edge")
        same(VeilView.dragged(box, nil, at(200, 200), at(2000, -500), in: all), CGRect(x: 600, y: 0, width: 400, height: 300), "moved, but not off the screen")
        same(VeilView.dragged(box, (1, 1), at(500, 400), at(450, 5000), in: all), CGRect(x: 100, y: 100, width: 350, height: 700), "larger, up to the screen's edge")
        same(VeilView.dragged(box, (-1, 0), at(100, 200), at(900, 200), in: all).width, 80, "never too small")
        same(VeilView.dragged(box, nil, at(600, 500), at(900, 700), in: all), CGRect(x: 600, y: 500, width: 300, height: 200), "a new one from outside")
        same(VeilView.dragged(box, nil, at(600, 500), at(605, 505), in: all), box, "a click outside changes nothing")
        let seen = CGRect(x: 0, y: 0, width: 1000, height: 500)
        same(Booth.place(CGRect(x: 800, y: 0, width: 100, height: 100), in: seen).map { $0.map { ($0 * 100).rounded() } }, [85, 90], "the bubble is where the camera's window was")
        that(Booth.place(CGRect(x: 3000, y: 0, width: 100, height: 100), in: seen) == nil, "or where it usually is, if that was on another screen")
        same(BoothView.short("MacBook Air Microphone"), "MacBook Air", "a short name"); same(BoothView.short("Microphone"), "Microphone", "but not none")
    }

    private static func names() {
        same(Set(Quick.all.map(\.id)).count, Quick.all.count, "every quick job once")
        var tall = Source(kind: "video", name: "x", file: "/x", length: 3, wide: 100, high: 50)
        for quick in Quick.all { that(NSImage(systemSymbolName: quick.symbol, accessibilityDescription: nil) != nil, "\(quick.id) has a sign: \(quick.symbol)"); that(Studio.project([tall], quick.id).clips.count == 1, "\(quick.id) opens") }
        that(tall.sounds == false && ["clean", "pauses", "captions", "sound"].allSatisfy { id in Quick.all.first { $0.id == id }!.refuses(tall)?.contains("no sound") == true }, "a silent video has no sound to work on")
        that(Quick.all.first { $0.id == "frame" }!.refuses(tall) == "“Pretty screenshot” needs a picture, and “x” is a video.", "what it needs is said"); that(Quick.all.first { $0.id == "gif" }!.refuses(tall) == nil, "a GIF of a silent video")
        same(Dots.names.count, Dots.inks.count, "every colour has a name")
        same(Studio.project([tall], "tall").frame.shape, "9:16", "tall"); same(Studio.project([tall], "cutout").cutout.what, "person", "people in a video")
        tall.kind = "image"
        same(Studio.project([tall], "cutout").cutout.what, "thing", "the main thing in a picture")
        tall.kind = "sound"
        same(Studio.project([tall], nil).frame.shape, "16:9", "a sound gets something to look at")
        for tab in Tab.allCases { that(NSImage(systemSymbolName: tab.symbol, accessibilityDescription: nil) != nil, "\(tab.title) has a sign") }
    }
}
