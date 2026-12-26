// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit

@MainActor
enum Checks {
    private static var done = 0, wrong = 0
    static func that(_ ok: Bool, _ what: String) {
        done += 1
        if !ok { wrong += 1; print("WRONG: \(what)") }
    }
    static func same<T: Equatable>(_ a: T, _ b: T, _ what: String) { that(a == b, "\(what): \(a) is not \(b)") }
    static func end() -> Never {
        print("\(done) checks, \(wrong) wrong")
        exit(wrong == 0 ? 0 : 1)
    }

    static func film(_ wide: Int = 1920, _ high: Int = 1080, _ seconds: Double = 600, rate: Double = 30) -> Film {
        var film = Film()
        (film.width, film.height, film.seconds, film.rate) = (wide, high, seconds, rate)
        film.sounds = [Sound(number: 1, words: "English", language: "eng", codec: "aac", channels: 2), Sound(number: 2, words: "Hindi", language: "hin", codec: "aac", channels: 2)]
        film.words = [Words(number: 1, words: "English", language: "eng", text: true), Words(number: 2, words: "English", language: "eng", text: false)]
        film.chapters = [Chapter(name: "One", seconds: 300), Chapter(name: "Two", seconds: 300)]
        return film
    }
    static func recipe() -> Recipe {
        Recipe(["PresetName": "Test", "FileFormat": "av_mp4", "VideoEncoder": "x264", "VideoQualityType": 2, "VideoQualitySlider": 22.0, "VideoPreset": "fast", "VideoLevel": "4.0", "VideoFramerate": "30",
                "VideoFramerateMode": "pfr", "PictureWidth": 0, "PictureHeight": 0, "PictureCropMode": 0, "PictureRotate": "angle=0:hflip=0", "Something": "kept", "MetadataPassthru": true, "ChapterMarkers": true,
                "AudioList": [["AudioEncoder": "ca_aac", "AudioBitrate": 160, "AudioMixdown": "stereo"]]])
    }
    /// The word after `name`.
    static func after(_ name: String, _ words: [String]) -> String { words.firstIndex(of: name).flatMap { words.indices.contains($0 + 1) ? words[$0 + 1] : nil } ?? "" }

    static func logic() {
        engine()
        shapes()
        recipes()
        words()
        lines()
        files()
        queue()
    }

    private static func engine() {
        var blocks = Blocks()
        let said = "junk\nVersion: {\n    \"Arch\": \"arm64\"\n}\nProgress: {\n    \"State\": \"WORKING\",\n    \"Working\": {\n        \"Pass\": 2, \"PassCount\": 2, \"Progress\": 0.5, \"ETASeconds\": 9\n    }\n}\nnoise {\n"
        var got: [(String, [String: Any])] = []
        for byte in Data(said.utf8) { got += blocks.add(Data([byte])) }                      // (however it is cut)
        same(got.map(\.0), ["Version", "Progress"], "blocks")
        same(Far(got.last?.1 ?? [:])?.part ?? -1, 0.75, "two passes are one bar")
        that(Far(["State": "SCANNING"]) == nil, "a look isn't work")
        // two halves in one file: only this Mac's is kept
        let place = FileManager.default.temporaryDirectory.appendingPathComponent("mint-checks-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: place, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: place) }
        func big(_ n: Int) -> [UInt8] { [UInt8(n >> 24 & 255), UInt8(n >> 16 & 255), UInt8(n >> 8 & 255), UInt8(n & 255)] }
        var both = Data(big(0xCAFE_BABE) + big(2) + big(0x0100_0007) + big(3) + big(100) + big(4) + big(0) + big(0x0100_000C) + big(0) + big(104) + big(5) + big(0))
        both.append(Data(repeating: 0, count: 100 - both.count) + Data("INTELAPPLE".utf8.prefix(4)) + Data("APPLE".utf8))
        let from = place.appendingPathComponent("both"), to = place.appendingPathComponent("one")
        try? both.write(to: from)
        try? Engine.thin(from, to: to)
        same((try? String(contentsOf: to, encoding: .utf8)) ?? "", "APPLE", "the Apple half")
        try? both.prefix(106).write(to: from)
        that((try? Engine.thin(from, to: to)) == nil, "a file that was cut short is refused")
        that((try? Engine.put(from)) == nil && !Engine.isHere, "another file is refused")
        that((try? Engine.check(URL(fileURLWithPath: "/bin/ls"))) == nil, "a program of somebody else is refused")
        let list = "[20:00:00] x\nGeneral/\n    Fast 1080p30\n        H.264 video\nHardware/\n    H.265 NVENC 1080p\n    H.265 Apple VideoToolbox 1080p\nOther/\n    AV1 QSV 2160p 4K\n"
        same(Presets.read(list).map { "\($0.title):\($0.names.joined(separator: "|"))" }, ["General:Fast 1080p30", "Hardware:H.265 Apple VideoToolbox 1080p"], "the list of presets")
    }

    private static func shapes() {
        var plan = Plan(recipe: recipe()), film = film()
        same([plan.shape(film).wide, plan.shape(film).high], [1920, 1080], "as big as it is")
        plan.recipe.most = (1280, 720)
        same([plan.shape(film).wide, plan.shape(film).high], [1280, 720], "720p")
        let tall = Checks.film(1080, 1920)
        same([plan.shape(tall).wide, plan.shape(tall).high], [720, 1280], "720p of a tall one")
        plan.recipe.turn = 90
        same([plan.shape(film).wide, plan.shape(film).high], [720, 1280], "turned")
        plan.recipe.most = (3840, 2160)
        same([plan.shape(film).wide, plan.shape(film).high], [1080, 1920], "never made bigger")
        (plan.recipe.turn, plan.recipe.most) = (0, (0, 0))
        film.bars = Edges(top: 140, bottom: 140, left: 0, right: 0)
        same(plan.shape(film).high, 800, "black edges are cut")
        plan.recipe.cut = 2
        same(plan.shape(film).high, 1080, "black edges stay")
        plan.recipe.cut = 3
        plan.bars = Edges(top: 10, bottom: 20, left: 30, right: 40)
        plan.recipe.turn = 90
        same(plan.cut(film), Edges(top: 30, bottom: 40, left: 20, right: 10), "edges turn with the picture")
        plan.recipe.turn = 0
        plan.recipe.mirror = true
        same(plan.cut(film), Edges(top: 10, bottom: 20, left: 40, right: 30), "edges of a mirrored picture")
        plan.recipe.turn = 90
        same(plan.cut(film), Edges(top: 40, bottom: 30, left: 20, right: 10), "mirrored, and then turned")
        plan.recipe.turn = 0
        (plan.recipe.cut, film.loose) = (1, Edges(top: 100, bottom: 100, left: 0, right: 0))
        same(plan.cut(film), film.loose, "careful cuts less")
        // HDR: only where there is some, and always where the picture data can't hold it
        var hdr = film
        hdr.bright = true
        var bright = Plan(recipe: recipe())
        that(bright.ready(hdr)?.plain == true && bright.ready(film)?.plain == false, "8 bits hold no HDR")
        bright.recipe.coderID = "x265_10bit"
        that(bright.ready(hdr)?.plain == false, "10 bits do")
        bright.recipe.plain = true
        that(bright.ready(hdr)?.plain == true && bright.ready(film)?.plain == false, "normal colours are for HDR alone")
        (plan.recipe.mirror, plan.recipe.cut, plan.bars) = (false, 2, nil)
        plan.frame = 9.0 / 16
        let box = plan.shape(film)
        same([box.wide, box.high, box.box?.wide ?? 0, box.box?.high ?? 0], [1080, 608, 1080, 1920], "a wide one with borders for a phone")
        plan.frame = 16.0 / 9
        that(plan.shape(film).box == nil, "no borders where it fits")
        var tv = Checks.film(720, 576)
        tv.stretch = 64.0 / 45
        plan.frame = 0
        same([plan.shape(tv).wide, plan.shape(tv).high], [1024, 576], "pixels that aren't square")
    }

    private static func recipes() {
        var one = recipe()
        one.rate = ""
        same(one.json["VideoFramerateMode"] as? String, "vfr", "as many pictures as it has")
        one.rate = "24"
        same([one.json["VideoFramerate"] as? String, one.json["VideoFramerateMode"] as? String], ["24", "pfr"], "at most 24")
        one.steady = true
        same(one.json["VideoFramerateMode"] as? String, "cfr", "always 24")
        one.most = (1280, 720)
        same(one.json["VideoLevel"] as? String, "auto", "the level doesn't hold the size back")
        one.coderID = "vt_h265"
        that(one.quality == 58 && one.speed == "quality" && one.extra.isEmpty, "another kind starts afresh")
        one.home = "webm"
        that(one.coderID == "VP9" && one.sound == "opus", "a WebM gets what it can hold")
        one.home = "mp4"
        that(one.sound == "ca_aac", "and back")
        (one.noise, one.sharp, one.stripes) = ("light", "medium", "auto")
        that(one.noise == "light" && one.noiseWay == "nlmeans" && one.sharp == "medium" && one.stripes == "auto", "filters on")
        (one.noise, one.sharp, one.stripes) = ("off", "off", "off")
        that(one.noise == "off" && one.sharp == "off" && one.stripes == "off", "filters off")
        same(one.json["Something"] as? String, "kept", "what this app doesn't know stays")
        let back = Recipe.all(in: one.file(as: "Mine"))
        that(back.count == 1 && back[0].name == "Mine" && back[0].home == "mp4", "it can be read again")
        let nested = Data("{\"PresetList\":[{\"Folder\":true,\"PresetName\":\"F\",\"ChildrenArray\":[{\"PresetName\":\"A\",\"VideoEncoder\":\"x264\"},{\"PresetName\":\"B\",\"VideoEncoder\":\"x265\"}]}]}".utf8)
        same(Recipe.all(in: nested).map(\.name), ["A", "B"], "presets in folders")
        same(Recipe.all(in: Data("nothing".utf8)).count, 0, "a file with none")
        for coder in Coder.list { that(coder.homes.isSubset(of: ["mp4", "mov", "mkv", "webm"]) && (!coder.hasQuality || (min(coder.from, coder.to)...max(coder.from, coder.to)).contains(coder.usual)), coder.id) }
    }

    private static func words() {
        let room = FileManager.default.temporaryDirectory.appendingPathComponent("mint-checks-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: room, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: room) }
        let film = film()
        var plan = Plan(recipe: recipe())
        plan.lines = Plan.lines(film, "mp4")
        same(plan.lines.map(\.number), [1], "words as text go into an MP4")
        same(Plan.lines(film, "mkv").map(\.number), [1, 2], "and all of them into an MKV")
        var said = (try? plan.words("/a b.mkv", film, room: room)) ?? []
        same([after("-i", said), after("-s", said), after("--crop", said)], ["/a b.mkv", "1", "0:0:0:0"], "a plain one")
        that(!said.contains("-a") && !said.contains("--stop-at") && said.contains("--subtitle-burned=none"), "the rest is as the preset has it")
        (plan.from, plan.to) = (60, 90)
        plan.sounds = [Pick(number: 1, coder: "copy"), Pick(number: 2, kbps: 96, mix: "mono", gain: -3, night: true), Pick(number: 9)]
        plan.chapters = ["Start, here", "back\\slash"]
        said = (try? plan.words("/a.mkv", film, room: room)) ?? []
        same([after("--start-at", said), after("--stop-at", said)], ["seconds:60.000", "seconds:30.000"], "a part of it")
        same([after("-a", said), after("-E", said), after("-B", said), after("-6", said), after("--gain", said)], ["1,2", "copy,ca_aac", "0,96", "none,mono", "0,-3"], "two tracks")
        that(said.contains("--acompressor=,nightmode"), "a filter for the second one only")
        same((try? String(contentsOf: room.appendingPathComponent("chapters.csv"), encoding: .utf8)) ?? "", "1,Start\\, here\n2,back\\\\slash\n", "names of chapters")
        plan.recipe.home = "webm"
        plan.send = 50_000_000
        said = (try? plan.words("/a.mkv", film, room: room)) ?? []
        same(after("-E", said), "opus,opus", "a WebM that has to fit keeps its sound")
        that(((plan.ready(film)?.json["AudioList"] as? [[String: Any]])?.first?["AudioEncoder"] as? String) == "opus", "also when no track is picked")
        (plan.recipe.home, plan.send) = ("mp4", 0)
        plan.sounds = []
        same(after("-a", (try? plan.words("/a.mkv", film, room: room)) ?? []), "none", "no sound")
        // a file of subtitles, with a comma in its name and in an old encoding
        let file = room.appendingPathComponent("a, b.srt")
        try? Data([0x31, 0x0A, 0xE9]).write(to: file)
        Sheet.change(&plan.lines, "burn", Line(file: file.path, language: "fre", late: 1.5))
        said = (try? plan.words("/a.mkv", film, room: room)) ?? []
        that(!after("--srt-file", said).contains(",") && said.contains("--srt-burn=1") && after("--srt-offset", said) == "1500" && after("--srt-lang", said) == "fre", "a file of subtitles")
        same((try? String(contentsOfFile: after("--srt-file", said), encoding: .utf8)) ?? "", "1\né", "it is UTF-8 now")
        // only one can be in the picture, only one is on
        Sheet.change(&plan.lines, "burn", Line(number: 1, language: "eng"))
        same(plan.lines.filter(\.burned).count, 1, "one in the picture")
        Sheet.change(&plan.lines, "no", Line(number: 1, language: "eng"))
        that(!plan.lines.contains { $0.number == 1 && $0.file.isEmpty }, "left out")
        plan.frame = 1
        said = (try? plan.words("/a.mkv", film, room: room)) ?? []
        same(after("--pad", said), "width=1920:height=1920:color=black", "borders")
    }

    private static func lines() {
        // it has to fit
        let short = film(1920, 1080, 30), long = film(1920, 1080, 7200)
        for (bytes, film) in [(Int64(25_000_000), short), (10_000_000, short), (10_000_000, Checks.film(3840, 2160, 60, rate: 60)), (100_000_000, long)] {
            guard let fit = Plan.fitting(bytes, film, film.seconds, silent: false) else { that(false, "it can fit"); continue }
            let size = Double(fit.kbps + fit.sound) * 1000 / 8 * film.seconds
            that(size < Double(bytes) && size > Double(bytes) * 0.85 && fit.high <= min(film.width, film.height), "\(bytes) for \(film.seconds) s: \(fit)")
        }
        that(Plan.fitting(1_000_000, long, long.seconds, silent: false) == nil, "two hours don't fit in a megabyte")
        same(Plan.fitting(25_000_000, short, 30, silent: false)?.high, 1080, "a short one keeps its size")
        var plan = Plan(recipe: recipe())
        plan.send = 10_000_000
        let tall = Checks.film(1080, 1920, 120)
        if let ready = plan.ready(tall) {
            that(!ready.byQuality && ready.twice && ready.kbps < 700, "it goes by the data rate")
            var sized = plan
            sized.recipe = ready
            that(sized.shape(tall).high > sized.shape(tall).wide && sized.shape(tall).wide < 1080, "a tall one stays tall")
        } else { that(false, "two minutes fit") }
        // times
        same([Film.clock(0), Film.clock(65), Film.clock(3723.5)], ["0:00", "1:05", "1:02:03.5"], "clocks")
        same([Film.seconds("1:05"), Film.seconds("1:02:03.5"), Film.seconds("7"), Film.seconds("x"), Film.seconds("1:-2"), Film.seconds("")], [65, 3723.5, 7, nil, nil, nil], "and back")
        same([Film.time(42), Film.time(600), Film.time(5520), Film.time(7200), Film.time(90)], ["42 s", "10 min", "1 h 32 min", "2 h", "1 min 30 s"], "lengths")
        same([Row.saved(100, 40), Row.saved(100, 130), Row.saved(100, 100)], ["60 % smaller", "bigger than before", "as big as before"], "what came of it")
    }

    private static func files() {
        let place = FileManager.default.temporaryDirectory.appendingPathComponent("mint-checks-\(UUID().uuidString)"), files = FileManager.default
        defer { try? files.removeItem(at: place) }
        for path in ["in/two.mkv", "in/one.MP4", "in/words.txt", "in/.hidden.mp4", "in/deep/ten.avi", "in/Film/VIDEO_TS/VTS_01_1.VOB", "x.mov"] {
            let file = place.appendingPathComponent(path)
            try? files.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
            files.createFile(atPath: file.path, contents: Data("abc".utf8))
        }
        let found = Videos.among([place.appendingPathComponent("in").path, place.appendingPathComponent("x.mov").path, place.appendingPathComponent("x.mov").path, place.appendingPathComponent("in/words.txt").path])
        same(found.map { ($0 as NSString).lastPathComponent }.sorted(), ["Film", "one.MP4", "ten.avi", "two.mkv", "x.mov"], "the videos in a folder")
        let folder = place.path
        for n in 0..<3 {
            let new = place.appendingPathComponent("new")
            files.createFile(atPath: new.path, contents: Data("\(n)".utf8))
            same(Works.put(new.path, in: folder, "x", "mov").map { ($0 as NSString).lastPathComponent }, ["x (converted).mov", "x (converted 2).mov", "x (converted 3).mov"][n], "a free name")
        }
        same((try? String(contentsOf: place.appendingPathComponent("x.mov"), encoding: .utf8)) ?? "", "abc", "nothing is written over")
        same([Works.clean("a/b:c"), Works.clean("..x"), Works.clean(" "), Works.clean(String(repeating: "é", count: 300)).utf8.count <= 220 ? "ok" : "long"], ["a-b-c", "x", "Video", "ok"], "names")
        // what goes missing on the way to the new one
        do {
            let old = film()                                         // (two tracks of sound, two of subtitles)
            var plan = Plan(recipe: recipe())
            plan.sounds = [Pick(number: 1), Pick(number: 2)]
            plan.lines = [Line(number: 1), Line(number: 2)]
            same(plan.lost(old, old), nil, "all of it")
            for (what, change) in [("sound tracks", { $0.sounds = nil }), ("sound tracks", { $0.sounds = [Pick(number: 1), Pick(number: 1, coder: "copy")] }), ("sound tracks", { $0.sounds = [] }),
                                   ("subtitles", { $0.lines = [Line(number: 1), Line(file: "/a.srt")] }), ("subtitles", { $0.lines[0].burned = true }), ("subtitles", { $0.lines[1].forced = true })] as [(String, (inout Plan) -> Void)] {
                var other = plan
                change(&other)
                same(other.lost(old, old), what, "\(what) are missing")
            }
            plan.lines.append(Line(file: "/a.srt"))
            same(plan.lost(old, old), "subtitles", "the added ones didn't come")
            var new = old
            new.words.append(Words(number: 3, words: "English", language: "eng", text: true))
            same(plan.lost(old, new), nil, "added ones don't matter")
            new.sounds = []
            same(plan.lost(old, new), "sound tracks", "no sound came")
            // in a WebM: a file that is drawn in puts the video's own out
            var web = plan
            web.recipe.home = "webm"
            web.sounds = plan.sounds
            web.lines = [Line(number: 1, burned: true)]
            Sheet.add(&web, "/b.srt")
            same(web.lines, [Line(file: "/b.srt", burned: true)], "only the file")
            same(web.lost(old, old), "subtitles", "a WebM has none of its own")
            web.lines = [Line(number: 1), Line(number: 2)]
            same(web.lost(old, old), "subtitles", "whatever the list says")
            // a preset that takes every track, and one that cuts by hand
            var json = plan.recipe.json
            (json["AudioTrackSelectionBehavior"], json["AudioLanguageList"], json["PictureCropMode"], json["PictureTopCrop"]) = ("all", ["any"], 3, 20)
            plan.recipe = Recipe(json)
            plan.sounds = nil
            plan.lines.removeLast()
            same(plan.lost(old, old), nil, "a preset with all tracks")
            same(plan.cut(old).top, 20, "the preset's edges")
            plan.bars = Edges(top: 8, bottom: 0, left: 0, right: 0)
            same(plan.cut(old).top, 8, "this video's own")
        }
        // presets that come in don't replace the user's, and a file that can't be read isn't written over
        do {
            let was = Engine.home, mine = Presets()
            defer { Engine.home = was }
            Engine.home = place
            mine.keep(recipe(), as: "Mine")
            var other = recipe()
            other.quality = 30
            same(mine.bring(other.file(as: "Mine")).new, 1, "one came")
            same(mine.own.map(\.name), ["Mine", "Mine 2"], "beside the old one")
            same(mine.own.first?.quality, 22, "which is as it was")
            let more = mine.bring(other.file(as: "Mine"))
            same([more.found, more.new, mine.own.count], [1, 0, 2], "the same file again brings nothing new")
            _ = mine.bring(other.file(as: "Email"))
            same(mine.own.map(\.name), ["Mine", "Mine 2", "Email"], "the same settings with another name")
            files.createFile(atPath: place.appendingPathComponent("presets.json").path, contents: Data("{ broken".utf8))
            let next = Presets()
            next.load {}
            next.keep(recipe(), as: "New")
            same(((try? files.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasPrefix("presets") }.count, 2, "it was put aside")
        }
        that(Works.why([], "/not/there.mp4").contains("any more"), "a video that is gone")
    }
}

/// With the real engine: every step a user takes, without a window on the screen.
@MainActor
final class Real {
    private let image: String, videos: String, pictures: String?, app = Convert()
    private let home = FileManager.default.temporaryDirectory.appendingPathComponent("mint-checks-\(UUID().uuidString)")
    private var steps: [(String, () -> Bool)] = [], began = Date()

    init(_ image: String, _ videos: String, _ pictures: String?) { (self.image, self.videos, self.pictures) = (image, videos, pictures) }

    private func item(_ name: String) -> Item { app.works.items.first { $0.title == name } ?? Item(name) }
    private func snap(_ name: String) {
        guard let pictures else { return }
        let view = app.window.view
        view.layoutSubtreeIfNeeded()
        // The window's own dark ground is not part of the view, so it is given one for the picture.
        view.wantsLayer = true
        view.layer?.backgroundColor = Look.ground.cgColor
        guard let bits = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
        view.cacheDisplay(in: view.bounds, to: bits)
        try? bits.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: pictures).appendingPathComponent(name + ".png"))
    }
    /// The facts of a video that was made.
    private func look(_ path: String, _ then: @escaping (Film) -> Void) { Works.look(into: path) { found, _ in then(found?.films.first ?? Film()) } }

    /// Runs `job`, then waits until `ready` says so.
    private func step(_ name: String, _ job: @escaping () -> Void, until ready: @escaping () -> Bool) {
        steps.append((name, { job(); return true }))
        steps.append((name, ready))
    }
    private func put() {
        do { try Engine.put(URL(fileURLWithPath: image)) } catch {
            Checks.that(false, "no engine: \(error)")
            steps.removeAll()                                        // (nothing else can be checked)
        }
    }
    private var patience = 60.0
    private func go() {
        guard !steps.isEmpty else {
            try? FileManager.default.removeItem(at: home)
            Checks.end()
        }
        if steps[0].1() { if !steps.isEmpty { steps.removeFirst() }; began = Date(); return DispatchQueue.main.async { MainActor.assumeIsolated { self.go() } } }
        if Date().timeIntervalSince(began) > patience { Checks.that(false, "\(steps[0].0) took too long"); steps.removeAll() }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.05) { MainActor.assumeIsolated { self.go() } }
    }

    func start() {
        try? FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        Engine.home = home
        app.hush = true
        let work = home.appendingPathComponent("work")
        try? FileManager.default.copyItem(atPath: videos, toPath: work.path)
        let files = { (names: [String]) in names.map { work.appendingPathComponent($0).path } }
        app.begin(Settings())
        app.window.make()
        snap("1-engine")
        var there = false, made: Film?
        step("the engine", {
            // ("fetch": from HandBrake's page, as the button does it)
            if self.image == "fetch" { return self.app.fetch() }
            self.put()
        }, until: { Checks.same(self.app.fetchWrong, nil, "it was fetched"); return Engine.isHere && !self.app.fetching })
        step("presets", { Checks.that((Videos.size(Engine.program.path)) < 70_000_000, "one half of the engine"); self.app.window.refresh(); self.snap("2-empty"); self.app.presets.load { there = true } }, until: { there })
        step("a look", {
            Checks.that(self.app.presets.groups.count > 4, "groups of presets")
            self.app.add(files(["Holiday film.mkv", "phone.mp4", "bars.avi", "bad.mp4", "hdr.mov", "tv.mpg"]))
        }, until: { self.app.works.items.count == 6 && !self.app.works.items.contains { $0.state == .looking || ($0.state == .ready && $0.plan == nil) } && self.item("Holiday film.mkv").picture != nil })
        step("choices", {
            let film = self.item("Holiday film.mkv").film ?? Film()
            Checks.same([film.sounds.count, film.words.count, film.chapters.count, film.width], [2, 1, 2, 1920], "what is in it")
            Checks.same(self.item("bad.mp4").state, .failed, "not a video")
            Checks.that(self.item("hdr.mov").film?.bright == true && self.item("hdr.mov").plan?.recipe.plain == true, "HDR becomes normal")
            Checks.that((self.item("bars.avi").film?.bars.top ?? 0) >= 56, "black edges are seen")
            let phone = self.item("phone.mp4").plan?.recipe
            Checks.that(phone?.most.wide == 1920 && phone?.most.high == 1080 && phone?.rate == "30", "plays anywhere: at most 1080p and 30 a second")
        }, until: { self.app.works.items.allSatisfy { $0.picture != nil || $0.state == .failed } })
        step("pages", {
            self.snap("3-ready")
            for page in 0..<Sheet.pages.count { self.app.window.look(open: true, page: page); self.snap("4-\(page)") }
            self.app.window.look(open: false, page: 0)
            self.app.aim(self.item("phone.mp4"), .send)
            self.app.change(self.item("phone.mp4")) { $0.send = 2_000_000 }
            self.app.change(self.item("Holiday film.mkv")) { plan in
                (plan.from, plan.to) = (5, 9)
                plan.sounds = [Pick(number: 1), Pick(number: 2, coder: "copy", kbps: 0)]
                plan.recipe.speed = "ultrafast"
            }
            self.app.preset(self.item("tv.mpg"), "H.265 Apple VideoToolbox 1080p")
        }, until: { self.item("phone.mp4").plan?.look == "send" && self.item("tv.mpg").plan?.look.hasPrefix("=") == true })
        step("a sample", { self.there = nil; self.maker.piece(self.item("bars.avi"), at: 2, long: 2, before: false) { file, bytes in self.there = (file, bytes) } }, until: { self.there != nil })
        let stage = Stage(frame: NSRect(x: 0, y: 0, width: 320, height: 180))
        step("it plays once", {
            Checks.that(self.there?.0 != nil && (self.there?.1 ?? 0) > 1000, "a sample came")
            self.there?.0.map(stage.play)
            Checks.that(stage.isPlaying && !stage.rests, "it plays")
        }, until: { stage.rests })
        step("work", {
            stage.toggle()
            Checks.that(!stage.rests, "a click starts it again")
            stage.rest()
            Checks.that(stage.rests, "and it can be stopped")
            stage.stop()
            Checks.that(!stage.isPlaying && !FileManager.default.fileExists(atPath: self.there?.0?.path ?? "/"), "the sample is thrown away")
            self.app.start()
        }, until: { self.item("Holiday film.mkv").far.part > 0 || self.item("Holiday film.mkv").state == .done })
        step("all of it", { self.snap("5-work") }, until: { self.app.works.working.isEmpty && self.app.works.waiting.isEmpty })
        step("results", {
            for name in ["Holiday film.mkv", "phone.mp4", "bars.avi", "hdr.mov", "tv.mpg"] { Checks.same(self.item(name).state, .done, name + " " + self.item(name).wrong) }
            Checks.that(self.item("phone.mp4").size > 0 && self.item("phone.mp4").size <= 2_000_000, "it fits: \(self.item("phone.mp4").size)")
            Checks.same((self.item("phone.mp4").made ?? "").hasSuffix("phone (converted).mp4"), true, "beside the old one")
            Checks.same(FileManager.default.contents(atPath: work.appendingPathComponent("phone.mp4").path)?.count, FileManager.default.contents(atPath: self.videos + "/phone.mp4")?.count, "the old one is as it was")
            Checks.that(!((try? FileManager.default.contentsOfDirectory(atPath: work.path)) ?? []).contains { $0.hasPrefix(Works.hidden) }, "nothing is left over")
            self.app.window.pick(self.item("phone.mp4")); self.snap("6-done")
            self.app.window.pick(self.item("bad.mp4")); self.snap("7-sorry")
            self.look(self.item("Holiday film.mkv").made ?? "") { made = $0 }
        }, until: { made != nil })
        step("the part", {
            Checks.that(abs((made?.seconds ?? 0) - 4) < 0.3 && made?.sounds.count == 2 && made?.words.count == 1, "four seconds, two tracks, subtitles: \(made?.seconds ?? 0) \(made?.sounds.count ?? 0) \(made?.words.count ?? 0)")
            made = nil
            self.look(self.item("hdr.mov").made ?? "") { made = $0 }
        }, until: { made != nil })
        // everything else it can make
        var facts: [String: Film] = [:]
        let bin = home.appendingPathComponent("bin")
        step("harder ones", {
            Checks.same(made?.bright, false, "no HDR any more")
            try? FileManager.default.createDirectory(at: bin, withIntermediateDirectories: true)
            self.app.works.throwAway = { file in (try? FileManager.default.moveItem(at: file, to: bin.appendingPathComponent(file.lastPathComponent))) != nil }
            self.app.works.throwsAway = { true }
            for name in ["Holiday film.mkv", "phone.mp4", "bars.avi", "hdr.mov", "tv.mpg"] { self.app.works.again(self.item(name)) }
            self.app.change(self.item("Holiday film.mkv")) { plan in
                (plan.from, plan.to, plan.recipe.home, plan.recipe.coderID, plan.recipe.speed, plan.frame) = (2, 4, "webm", "svt_av1", "10", 9.0 / 16)
                plan.recipe.most = (640, 360)
                plan.sounds = [Pick(number: 2, coder: "opus", kbps: 64, mix: "mono")]
                plan.lines = [Line(file: work.appendingPathComponent("s.srt").path, language: "eng", burned: true)]
            }
            self.app.change(self.item("phone.mp4")) { plan in
                (plan.look, plan.send, plan.recipe.home, plan.recipe.coderID, plan.recipe.turn, plan.recipe.rate, plan.recipe.steady) = ("", 0, "mkv", "vt_h265", 90, "30", true)
                (plan.recipe.send, plan.recipe.frame) = (5_000_000, 0.5)               // (what a saved preset has more than HandBrake's: the engine passes over it)
            }
            self.app.change(self.item("bars.avi")) { plan in
                (plan.recipe.home, plan.recipe.coderID, plan.recipe.gray, plan.recipe.noise, plan.recipe.sharp, plan.sounds) = ("mov", "vt_prores", true, "light", "light", [])
            }
            self.app.change(self.item("hdr.mov")) { plan in (plan.recipe.home, plan.recipe.coderID, plan.recipe.speed, plan.recipe.plain) = ("mkv", "svt_av1_10bit", "10", false) }
            self.app.change(self.item("tv.mpg")) { plan in (plan.recipe.coderID, plan.recipe.speed, plan.recipe.stripes, plan.recipe.byQuality, plan.recipe.kbps, plan.recipe.twice) = ("x264", "veryfast", "auto", false, 900, true) }
            self.app.start()
        }, until: { self.app.works.working.isEmpty && self.app.works.waiting.isEmpty })
        step("what they are", {
            for item in self.app.works.items where item.state != .failed || item.title != "bad.mp4" {
                Checks.same(item.state, .done, "\(item.title) \(item.wrong) \(item.log.suffix(40).joined(separator: "\n"))")
                self.look(item.made ?? "") { facts[item.title] = $0 }
            }
        }, until: { facts.count == 5 })
        step("stop", {
            let film0 = facts["Holiday film.mkv"], phone = facts["phone.mp4"], bars = facts["bars.avi"], hdr = facts["hdr.mov"], tv = facts["tv.mpg"]
            Checks.that((self.item("Holiday film.mkv").made ?? "").hasSuffix(".webm") && film0?.sounds.count == 1 && film0?.words.count == 0 && abs((film0?.seconds ?? 0) - 2) < 0.3, "a WebM of two seconds")
            Checks.that((film0?.height ?? 0) > (film0?.width ?? 0), "in a tall frame: \(film0?.width ?? 0) x \(film0?.height ?? 0)")
            Checks.that((phone?.width ?? 0) > (phone?.height ?? 0) && abs((phone?.rate ?? 0) - 30) < 0.1, "turned, 30 a second: \(phone?.width ?? 0) \(phone?.rate ?? 0)")
            Checks.that(bars?.sounds.isEmpty == true && (self.item("bars.avi").made ?? "").hasSuffix(".mov") && (bars?.height ?? 0) < 600, "ProRes without sound and edges")
            Checks.same(hdr?.bright, true, "HDR stays")
            Checks.that((tv?.seconds ?? 0) > 3, "two passes")
            // the old ones went, but not the one of which only a part was kept
            Checks.same(((try? FileManager.default.contentsOfDirectory(atPath: bin.path)) ?? []).sorted(), ["bars.avi", "hdr.mov", "phone.mp4", "tv.mpg"], "the old ones")
            self.app.works.throwsAway = { false }
            let film = self.item("Holiday film.mkv")
            self.app.works.again(film)
            self.app.change(film) { ($0.to, $0.from, $0.recipe.speed) = (0, 0, "veryslow") }
            self.app.works.start(film)
        }, until: { self.item("Holiday film.mkv").far.part > 0 })
        step("stopped", {
            self.app.works.pause(true)
            Checks.that(self.item("Holiday film.mkv").isPaused, "it waits")
            self.app.works.stop(self.item("Holiday film.mkv"))
            Checks.same(self.item("Holiday film.mkv").state, .ready, "back to its settings")
            Checks.that(!((try? FileManager.default.contentsOfDirectory(atPath: work.path)) ?? []).contains { $0.hasPrefix(Works.hidden) }, "a stopped one leaves nothing")
            self.app.window.close()
        }, until: { !self.app.window.isOpen })
        go()
    }
    /// For the guide's clip (guide/make_video_clip.py): the window, picture by picture, from three videos to three that are done.
    func film() {
        patience = 300
        let work = home.appendingPathComponent("Movies")
        try? FileManager.default.createDirectory(at: home, withIntermediateDirectories: true)
        try? FileManager.default.copyItem(atPath: videos, toPath: work.path)
        Engine.home = home
        app.hush = true
        app.begin(Settings())
        app.window.make()
        var there = false, frame = 0, held = 0
        func shoot(_ times: Int) { for _ in 0..<times { frame += 1; self.snap(String(format: "%04d", frame)) } }
        let names = ["Holiday.mkv", "Boat trip.mov", "Night walk.avi"]
        step("the engine", { self.put() }, until: { Engine.isHere })
        step("presets", { self.app.presets.load { there = true } }, until: { there })
        step("a look", { self.app.add(names.map { work.appendingPathComponent($0).path }) }, until: { self.app.works.items.count == 3 && self.app.works.items.allSatisfy { $0.picture != nil } })
        step("look", { shoot(14); self.app.aim(self.item(names[0]), .small) }, until: { self.item(names[0]).plan?.look == "small" })
        step("picked", { there = false; self.app.useForAll(self.item(names[0])); DispatchQueue.main.asyncAfter(deadline: .now() + 2) { there = true } }, until: { there })
        step("work", { shoot(14); self.app.start() }, until: { held += 1; if held % 2 == 0 { shoot(1) }; return self.app.works.working.isEmpty && self.app.works.waiting.isEmpty })
        step("done", { shoot(26) }, until: { true })
        go()
    }

    /// Everything that can be picked in the window, on a small video: "kinds" of picture, sound and file, or the "presets". "kinds 1 4": the second of four parts.
    func every(_ order: String) {
        let words = order.split(separator: " ").map(String.init), what = words[0], part = words.count > 2 ? Int(words[1]) ?? 0 : 0, parts = words.count > 2 ? Int(words[2]) ?? 1 : 1
        let work = home.appendingPathComponent("work"), clip = videos + "/clip.mkv"
        try? FileManager.default.createDirectory(at: work, withIntermediateDirectories: true)
        Engine.home = home
        app.hush = true
        patience = 600
        app.begin(Settings())
        var jobs: [(String, (inout Plan) -> Void)] = [], names: [String] = [], there = false
        let sound: (inout Plan, Pick) -> Void = { plan, pick in plan.sounds = [pick] }
        for coder in Coder.list {
            let homes = Home.list.map(\.id).filter { coder.homes.contains($0) }, home = homes[homes.count > 2 ? 2 : 0]
            for home in homes { jobs.append(("\(coder.id) \(home)", { ($0.recipe.home, $0.recipe.coderID) = (home, coder.id) })) }
            for profile in coder.profiles { jobs.append(("\(coder.id) profile \(profile)", { ($0.recipe.home, $0.recipe.coderID, $0.recipe.profile) = (home, coder.id, profile) })) }
            for tune in coder.tunes { jobs.append(("\(coder.id) tune \(tune)", { ($0.recipe.home, $0.recipe.coderID, $0.recipe.tune) = (home, coder.id, tune) })) }
            for speed in Set([coder.speeds.first, coder.speeds.last].compactMap { $0 }) { jobs.append(("\(coder.id) speed \(speed)", { ($0.recipe.home, $0.recipe.coderID, $0.recipe.speed) = (home, coder.id, speed) })) }
            if coder.hasQuality { jobs.append(("\(coder.id) two passes", { ($0.recipe.home, $0.recipe.coderID, $0.recipe.byQuality, $0.recipe.kbps, $0.recipe.twice) = (home, coder.id, false, 500, true) })) }
        }
        for home in Home.list.map(\.id) {
            for coder in Pick.coders(home) { jobs.append(("sound \(coder.id) \(home)", { $0.recipe.home = home; sound(&$0, Pick(number: 1, coder: coder.id, kbps: Pick.usual(coder.id))) })) }
        }
        step("the engine", {
            if self.image == "fetch" { return self.app.fetch() }
            self.put()
        }, until: { Engine.isHere && !self.app.fetching })
        step("presets", { self.app.presets.load { there = true } }, until: { there })
        step("a look", {
            names = what == "presets" ? self.app.presets.groups.flatMap(\.names) : jobs.map(\.0)
            Checks.that(names.count > 40, "enough of them: \(names.count)")
            let mine = names.indices.filter { $0 % parts == part }
            (names, jobs) = (mine.map { names[$0] }, what == "presets" ? [] : mine.map { jobs[$0] })
            let files = names.indices.map { work.appendingPathComponent("\($0).mkv").path }
            for file in files { try? FileManager.default.copyItem(atPath: clip, toPath: file) }
            self.app.works.add(files)
        }, until: { self.app.works.items.count == names.count && self.app.works.items.allSatisfy { $0.plan != nil || $0.state == .failed } })
        step("choices", {
            for (n, name) in names.enumerated() {
                let item = self.item("\(n).mkv")
                if what == "presets" { self.app.preset(item, name) } else { self.app.change(item) { jobs[n].1(&$0) } }
            }
        }, until: { what != "presets" || self.app.works.items.allSatisfy { $0.plan?.look.hasPrefix("=") == true } })
        step("all of it", { self.app.start() }, until: { self.app.works.working.isEmpty && self.app.works.waiting.isEmpty })
        var seen = 0
        func next() {
            guard seen < names.count else { return }
            let item = self.item("\(seen).mkv"), name = names[seen]
            Checks.that(item.state == .done, "\(name): \(item.wrong) \(item.log.filter { $0.lowercased().contains("error") }.prefix(3))")
            self.look(item.made ?? "") { film in
                if item.state == .done { Checks.that(film.width > 0 && film.seconds > 0.8 && film.sounds.count >= 1, "\(name) can be read: \(film.width) \(film.seconds) \(film.sounds.count)") }
                seen += 1
                next()
            }
        }
        step("a look at them", next, until: { seen == names.count })
        go()
    }
    private let maker = Pictures()
    private var there: (URL?, Int64)?
}
