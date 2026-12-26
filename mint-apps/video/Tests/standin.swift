// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The queue with a stand-in for the engine: a small script that answers as HandBrake's program does, so that these run everywhere.

import AppKit

extension Checks {
    /// In the script's folder: `sizes` (how big the next results are, one a line), `slow` (while it is there, looks at results wait), `hold` (while
    /// it is there, work goes on), `said` (the words of every run). A video is a text file: "<sound tracks> <subtitles> <seconds>", or "bad".
    private static let script = """
    #!/bin/sh
    here="$(dirname "$0")"
    case "$1" in --preset-list) printf 'General/\\n    Fast 1080p30\\n' >&2; exit 0;;
      --preset-export) echo '{"PresetList":[{"PresetName":"x","VideoEncoder":"x264","FileFormat":"av_mp4","VideoQualityType":2,"VideoQualitySlider":22}]}'; exit 0;; esac
    printf '%s\\n' "$*" >> "$here/said"
    scan=; in=; out=
    while [ $# -gt 0 ]; do case "$1" in --scan) scan=1;; -i) in="$2"; shift;; -o) out="$2"; shift;; esac; shift; done
    if [ -n "$scan" ]; then
      case "$in" in *.mp4) while [ -e "$here/slow" ]; do sleep 0.05; done;; esac
      read -r sounds words long < "$in"
      [ "$sounds" = bad ] && exit 2
      many() { n=1; while [ $n -le "$1" ]; do [ $n -gt 1 ] && printf ,; printf '{"TrackNumber":%d,"Format":"%s"}' $n "$2"; n=$((n+1)); done; }
      printf 'JSON Title Set: {\\n"MainFeature": 1, "TitleList": [{"Index": 1, "Geometry": {"Width": 640, "Height": 360, "PAR": {"Num": 1, "Den": 1}}, "Duration": {"Ticks": %d},' $((long * 90000))
      printf '"AudioList": [%s], "SubtitleList": [%s]}]\\n}\\n' "$(many "$sounds" text)" "$(many "$words" "$(cat "$here/kind" 2>/dev/null || echo text)")"
      exit 0
    fi
    printf 'Progress: {\\n"State": "WORKING", "Working": {"Pass": 1, "PassCount": 1, "Progress": 0.5}\\n}\\n'
    while [ -e "$here/hold" ]; do sleep 0.05; done
    cat "$here/result" > "$out" 2>/dev/null || cat "$in" > "$out"
    if [ -s "$here/sizes" ]; then
      size="$(head -1 "$here/sizes")"; tail -n +2 "$here/sizes" > "$here/rest"; mv "$here/rest" "$here/sizes"
      dd if=/dev/zero of="$out" bs=1 count=0 seek="$size" 2>/dev/null
    fi
    exit 0
    """

    static func queue() {
        let files = FileManager.default, home = files.temporaryDirectory.appendingPathComponent("mint-checks-\(UUID().uuidString)"), was = Engine.home
        defer { try? files.removeItem(at: home); Engine.home = was }
        Engine.home = home
        let engine = Engine.program.deletingLastPathComponent()
        try? files.createDirectory(at: engine, withIntermediateDirectories: true)
        files.createFile(atPath: Engine.program.path, contents: Data(script.utf8), attributes: [.posixPermissions: 0o755])
        func put(_ name: String, _ text: String?) {
            let file = engine.appendingPathComponent(name)
            if let text { try? text.write(to: file, atomically: true, encoding: .utf8) } else { try? files.removeItem(at: file) }
        }
        func wait(_ what: String, _ ready: () -> Bool) {
            let end = Date().addingTimeInterval(60)
            while !ready(), Date() < end { RunLoop.main.run(until: Date().addingTimeInterval(0.01)) }
            that(ready(), what)
        }
        var trashed: [String] = []
        /// An app with these videos, looked into.
        func fresh(_ videos: [(String, String)], in folder: String = UUID().uuidString) -> (Convert, [Item]) {
            for name in ["sizes", "slow", "hold", "said", "result", "kind"] { put(name, nil) }
            trashed = []
            let app = Convert(), room = home.appendingPathComponent(folder)
            try? files.createDirectory(at: room, withIntermediateDirectories: true)
            app.hush = true
            app.begin(Settings())
            app.works.throwsAway = { true }
            app.works.throwAway = { trashed.append($0.lastPathComponent); return true }
            for (name, text) in videos { try? text.write(to: room.appendingPathComponent(name), atomically: true, encoding: .utf8) }
            app.works.add(videos.map { room.appendingPathComponent($0.0).path })
            wait("looked into \(videos.map(\.0))") { app.works.items.allSatisfy { $0.plan != nil || $0.state == .failed } }
            return (app, app.works.items)
        }
        func quiet(_ app: Convert) { wait("the end") { app.works.working.isEmpty && app.works.waiting.isEmpty } }

        // the old video goes only when nothing of it is missing
        for (old, new, goes) in [("1 1 60", "1 1 60", true), ("2 0 60", "1 0 60", false), ("1 2 60", "1 1 60", false), ("1 0 60", "0 0 60", false), ("1 0 7200", "1 0 7140", false), ("1 0 60", "bad", false)] {
            let (app, items) = fresh([("a.mkv", old)])
            put("result", new)
            app.change(items[0]) { plan in plan.sounds = items[0].film?.sounds.map { Pick(number: $0.number) } }
            app.works.start()
            quiet(app)
            same(items[0].state, .done, "\(old) became \(new)")
            same(trashed, goes ? ["a.mkv"] : [], "the old one of \(old) when \(new) came out")
            that(goes == items[0].wrong.isEmpty, "it says why: \(items[0].wrong)")
        }
        // as many as before, but not the same ones
        do {
            let (app, items) = fresh([("a.mkv", "2 1 60"), ("a.srt", "x"), ("b.mkv", "1 0 60")])
            let path = (items[0].path as NSString).deletingLastPathComponent
            app.change(items[0]) { $0.sounds = [Pick(number: 1), Pick(number: 1, coder: "copy")] }
            app.works.start(items[0])
            quiet(app)
            same(trashed, [], "two from one: \(items[0].wrong)")
            app.works.again(items[0])
            app.change(items[0]) { ($0.sounds, $0.lines) = ([Pick(number: 1), Pick(number: 2)], [Line(file: path + "/a.srt")]) }
            app.works.start(items[0])
            quiet(app)
            same(trashed, [], "other subtitles: \(items[0].wrong)")
            // what is changed while it is made doesn't count: it was made with the old settings
            app.works.again(items[0])
            app.change(items[0]) { ($0.sounds, $0.lines) = ([Pick(number: 1)], [Line(number: 1)]) }
            put("hold", "")
            app.works.start(items[0])
            wait("it works") { items[0].far.part > 0 }
            app.preset(items[0], recipe())
            same(items[0].plan?.look == "=Test", false, "no other settings now")
            app.change(items[0]) { $0.sounds = [Pick(number: 1), Pick(number: 2)] }
            put("hold", nil)
            quiet(app)
            same(trashed, [], "made with one track: \(items[0].wrong)")
            // the same when it was too big at first and is made again; one that only waits still takes other settings
            app.works.again(items[0])
            app.change(items[0]) { ($0.look, $0.send, $0.sounds, $0.lines) = ("send", 2_500_000, [Pick(number: 1)], [Line(number: 1)]) }
            put("sizes", "2600000\n2450000\n")
            put("hold", "")
            app.works.start(items[0])
            app.works.start(items[2])
            wait("it works") { items[0].far.part > 0 }
            app.preset(items[2], recipe())
            same(items[2].plan?.look, "=Test", "it waits: other settings")
            app.change(items[0]) { $0.sounds = [Pick(number: 1), Pick(number: 2)] }
            app.works.stop(items[2])
            put("hold", nil)
            quiet(app)
            same(items[0].size, 2_450_000, "made twice")
            same(trashed, [], "made twice with one track: \(items[0].wrong)")
            // one that is still being written
            put("hold", "")
            let film = items[2]
            app.works.start(film)
            wait("it works") { film.far.part > 0 }
            try? "1 0 60 and more".write(toFile: film.path, atomically: true, encoding: .utf8)
            put("result", "1 0 60")
            put("hold", nil)
            quiet(app)
            same(trashed, [], "it grew: \(film.wrong)")
        }
        // fits after the second try, measured by what was asked for
        do {
            let (app, items) = fresh([("a.mkv", "1 0 60")])
            app.works.throwsAway = { false }
            app.change(items[0]) { ($0.look, $0.send) = ("send", 2_500_000) }
            put("sizes", "2600000\n2450000\n2450000\n2450000\n")
            app.works.start()
            quiet(app)
            same([items[0].state == .done ? 1 : 0, items[0].size, items[0].plan?.send ?? 0], [1, 2_450_000, 2_500_000], "fits: \(items[0].wrong)")
            put("sizes", "2600000\n2600000\n2600000\n2600000\n")
            app.works.again(items[0])
            app.works.start()
            quiet(app)
            same(items[0].state, .failed, "never bigger than asked for")
        }
        // stopped or taken off the list while the new one is looked at: the old one stays
        for way in ["stop", "all", "remove"] {
            let (app, items) = fresh([("a.mkv", "1 0 60")])
            put("slow", "")
            app.works.start()
            wait("the new one is there") { items[0].made != nil }
            way == "stop" ? app.works.stop(items[0]) : way == "all" ? app.works.stopAll() : app.works.remove(items[0])
            put("slow", nil)
            RunLoop.main.run(until: Date().addingTimeInterval(0.4))
            same(trashed, [], "after \(way)")
            same(items[0].state, .ready, "after \(way) it is as before")
        }
        // paused, and one of them stopped: the others don't start
        do {
            let (app, items) = fresh([("a.mkv", "1 0 60"), ("b.mkv", "1 0 60")])
            put("hold", "")
            app.works.start()
            wait("a works") { items[0].far.part > 0 }
            app.works.pause(true)
            app.works.stop(items[0])
            that(app.works.paused && items[1].state == .waiting, "still paused")
            put("hold", nil)
            app.works.pause(false)
            quiet(app)
            same(items.map(\.state), [.ready, .done], "and on")
            app.works.start(items[0])
            app.works.pause(true)
            app.works.stop(items[0])
            that(!app.works.paused, "nothing left to be paused")
        }
        // a folder with a comma, and a file of subtitles
        do {
            let (app, items) = fresh([("a.mkv", "1 0 60"), ("a.srt", "bad")], in: "Trip, 2024")
            app.works.throwsAway = { false }
            app.change(items[0]) { $0.lines = [Line(file: ((items[0].path as NSString).deletingLastPathComponent as NSString).appendingPathComponent("a.srt"), language: "eng")] }
            app.works.start()
            quiet(app)
            let said = ((try? String(contentsOf: engine.appendingPathComponent("said"), encoding: .utf8)) ?? "").components(separatedBy: "\n").first { $0.contains("--srt-file") } ?? ""
            let file = said.components(separatedBy: "--srt-file ").last?.components(separatedBy: " --srt-codeset").first ?? ""
            that(!file.isEmpty && !file.contains(","), "no comma in \(file)")
            that(!file.isEmpty && !files.fileExists(atPath: file), "and it is gone afterwards")
        }
        // the folder of one that is made for a day isn't swept away, one that was left is
        do {
            let (app, items) = fresh([("a.mkv", "1 0 60"), ("b.mkv", "1 0 60")])
            app.works.throwsAway = { false }
            put("hold", "")
            app.works.start(items[0])
            wait("a works") { items[0].far.part > 0 }
            let folder = (items[0].path as NSString).deletingLastPathComponent, left = folder + "/" + Works.hidden + "left"
            try? files.createDirectory(atPath: left, withIntermediateDirectories: true)
            for name in (try? files.contentsOfDirectory(atPath: folder)) ?? [] where name.hasPrefix(Works.hidden) {
                try? files.setAttributes([.modificationDate: Date().addingTimeInterval(-200_000)], ofItemAtPath: folder + "/" + name)
            }
            app.works.sweep(folder)
            that(!files.fileExists(atPath: left), "what was left goes")
            put("hold", nil)
            quiet(app)
            same(items[0].state, .done, "the one that is made stays: \(items[0].wrong)")
        }
        // after a crash: its engine and its half made video go at the next start
        do {
            let (app, items) = fresh([("a.mkv", "1 0 60")])
            put("hold", "")
            app.works.start()
            wait("a works") { items[0].far.part > 0 }
            let folder = (items[0].path as NSString).deletingLastPathComponent
            func rooms() -> Int { ((try? files.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasPrefix(Works.hidden) }.count }
            same(rooms(), 1, "its folder")
            let next = Works()
            next.cleanUp()
            same(rooms(), 0, "its folder is gone")
            put("hold", nil)
            app.works.stopAll()
        }
        // "at once" is for the videos it was said about
        do {
            let (app, _) = fresh([])
            let room = home.appendingPathComponent("once")
            try? files.createDirectory(at: room, withIntermediateDirectories: true)
            for (name, text) in [("bad.mkv", "bad"), ("good.mkv", "1 0 60"), ("later.mkv", "1 0 60"), ("here.mkv", "1 0 60")] { try? text.write(to: room.appendingPathComponent(name), atomically: true, encoding: .utf8) }
            let path = { (name: String) in room.appendingPathComponent(name).path }
            app.works.throwsAway = { false }
            app.add([path("here.mkv")])
            wait("one is here") { app.works.items.first?.plan != nil }
            app.add([path("bad.mkv"), path("good.mkv"), path("here.mkv")], atOnce: true)
            wait("the good ones are made") { app.works.items.count == 3 && app.works.items.allSatisfy { $0.state == .done || $0.state == .failed } }
            app.add([path("later.mkv")])
            wait("another one") { app.works.items.last?.title == "later.mkv" && app.works.items.last?.plan != nil }
            RunLoop.main.run(until: Date().addingTimeInterval(0.2))
            same(app.works.items.last?.state, .ready, "it waits for Convert")
            app.works.remove(app.works.items[1])
            try? "1 0 60".write(toFile: path("bad.mkv"), atomically: true, encoding: .utf8)
            app.add([path("bad.mkv")])
            wait("the bad one is good now") { app.works.items.last?.title == "bad.mkv" && app.works.items.last?.plan != nil }
            RunLoop.main.run(until: Date().addingTimeInterval(0.2))
            same(app.works.items.last?.state, .ready, "and waits too")
        }
        window(fresh, put, wait)
    }

    private static func all<T: NSView>(_ kind: T.Type, in view: NSView?) -> [T] {
        guard let view else { return [] }
        return view.subviews.flatMap { sub in ((sub as? T).map { [$0] } ?? []) + all(kind, in: sub) }
    }
    private static func press(_ control: NSControl?) { control.map { _ = $0.sendAction($0.action, to: $0.target) } }

    /// The window, which is never shown: what is clicked in it, and what comes of it.
    private static func window(_ fresh: ([(String, String)], String) -> (Convert, [Item]), _ put: (String, String?) -> Void, _ wait: (String, () -> Bool) -> Void) {
        func soon(_ seconds: Double = 0.05) { RunLoop.main.run(until: Date().addingTimeInterval(seconds)) }
        func open(_ videos: [(String, String)]) -> (Convert, [Item]) {
            let (app, items) = fresh(videos, UUID().uuidString)
            app.works.throwsAway = { false }
            for item in items { app.change(item) { ($0.look, $0.send) = ("", 0) } }          // (each starts with the choice of the last one)
            app.window.make()
            return (app, items)
        }
        func ticks(_ app: Convert, _ title: String) -> Tick? { all(Tick.self, in: app.window.view).first { $0.title == title } }
        func flip(_ tick: Tick?) { that(tick != nil, "there is a box"); tick?.state = tick?.state == .on ? .off : .on; press(tick) }

        // a part that was dragged stays when something else is picked, and so does all that was picked before
        do {
            let (app, items) = open([("a.mkv", "2 0 60")])
            app.window.look(open: true, page: 0)
            let track = all(Track.self, in: app.window.view).first
            items[0].guess = 44_000_000
            track?.onCut?(5, 9, true)
            same([items[0].plan?.from, items[0].plan?.to], [5, 9], "dragged")
            same(items[0].guess, 0, "how big it gets isn't known any more")
            flip(ticks(app, "As in a mirror"))
            same([items[0].plan?.from, items[0].plan?.to], [5, 9], "and it stays")
            same(items[0].plan?.recipe.mirror, true, "mirrored")
            app.window.look(open: true, page: 3)
            flip(ticks(app, "Quiet parts louder"))
            flip(ticks(app, "Less hiss"))
            that(items[0].plan?.sounds?.first?.night == true && items[0].plan?.sounds?.first?.calm == true, "both of them")
            // the keys move the picture, not the part
            let line = all(Track.self, in: app.window.view).first
            let spot = line?.spot ?? 0
            that(line?.accessibilityPerformIncrement() == true && line?.spot == spot + 1, "a second on")
            same([items[0].plan?.from, items[0].plan?.to], [5, 9], "the part is the same")
            app.window.close()
        }
        // what was drawn before goes
        do {
            let (app, _) = open([("a.mkv", "1 0 60")])
            weak var sheet: Sheet?, track: Track?, last: Sheet?
            autoreleasepool {
                app.window.look(open: true, page: 0)
                (sheet, track) = (app.window.shows.sheet, all(Track.self, in: app.window.view).first)
                that(sheet != nil && track != nil, "drawn")
                app.window.look(open: true, page: 1)
                last = app.window.shows.sheet
            }
            wait("the page before is gone") { autoreleasepool { sheet == nil && track == nil } }
            autoreleasepool { app.window.close() }
            wait("and the last one with the window") { autoreleasepool { last == nil } }
        }
        // a sample that is given up doesn't leave its button grey
        do {
            let (app, _) = open([("a.mkv", "1 0 60")])
            put("hold", "")
            press(app.window.shows.sample)
            same(app.window.shows.sample?.isEnabled, false, "it is being made")
            all(Track.self, in: app.window.view).first?.onSpot?(20, true)
            same(app.window.shows.sample?.isEnabled, true, "and can be asked for again")
            put("hold", nil)
            app.window.close()
        }
        // "Use for all videos" comes with the second one
        do {
            let (app, items) = open([("a.mkv", "1 0 60")])
            same(app.window.shows.every?.isHidden, true, "one video")
            let more = (items[0].path as NSString).deletingLastPathComponent + "/b.mkv"
            try? "1 0 60".write(toFile: more, atomically: true, encoding: .utf8)
            app.works.add([more])
            wait("the second one") { app.works.ready.count == 2 }
            same(app.window.shows.every?.isHidden, false, "two videos")
            // a file that isn't a video is said to be none
            app.add([more + ".txt"])
            wait("it says so") { app.said == "There was no video in it" }
            app.window.close()
        }
        // a long list is cleared at once
        do {
            let (app, _) = open((0..<150).map { ("\($0).mkv", "1 0 60") })
            app.works.start()
            wait("all of them") { app.works.items.allSatisfy { $0.state == .done } }
            let began = Date()
            app.clear()
            let took = Date().timeIntervalSince(began)
            that(app.works.items.isEmpty && took < 1, "cleared in \(took) s")
            app.window.close()
        }
        // settings that are saved keep the size, the borders and the turn, but not the part and the edges of that one video
        do {
            let (app, items) = open([("a.mkv", "1 0 60"), ("b.mkv", "1 0 60")])
            app.change(items[0]) { ($0.look, $0.send, $0.frame, $0.recipe.turn, $0.recipe.cut, $0.from, $0.to) = ("send", 10_000_000, 0.5625, 90, 3, 5, 9) }
            guard let plan = items[0].plan else { return that(false, "a plan") }
            app.keep(items[0], plan, as: "Mine")
            same(items[0].plan?.send, 10_000_000, "the video itself keeps its size")
            let again = Presets()
            again.load {}
            guard let mine = again.own.first else { return that(false, "it was saved") }
            app.preset(items[1], mine)
            let other = items[1].plan
            that(other?.send == 10_000_000 && other?.frame == 0.5625 && other?.recipe.turn == 90, "a size, borders and a turn: \(other?.send ?? 0) \(other?.frame ?? 0) \(other?.recipe.turn ?? 0)")
            that(other?.from == 0 && other?.to == 0 && other?.recipe.cut == 0, "but not the part, nor the edges")
            app.change(items[1]) { $0.recipe.turn = 180 }
            app.preset(items[1], recipe())
            same([other?.look, items[1].plan?.recipe.turn.description], ["=Mine", "180"], "one without a turn leaves it as it is")
            same(items[1].plan?.send, 0, "and has no size")
            app.window.close()
        }
        // nothing is thrown away without a question while it is made
        do {
            let (app, items) = open([("a.mkv", "1 0 60"), ("b.mkv", "1 0 60")])
            app.window.remove(items[1])
            same(app.works.items.count, 1, "one that waits just goes")
            put("hold", "")
            app.works.start()
            wait("it works") { items[0].far.part > 0 }
            var asked = 0
            app.window.ask = { _, _ in asked += 1 }
            app.window.remove(items[0])
            that(app.works.items.count == 1 && asked == 1, "it asks")
            put("hold", nil)
            wait("it is done") { items[0].state == .done }
            app.window.close()
        }
        // what is typed counts for the button that is clicked next, and the field beside it can be gone to
        do {
            let (app, items) = open([("a.mkv", "1 0 60"), ("b.mkv", "1 0 60")])
            app.change(items[0]) { ($0.look, $0.send) = ("send", 25_000_000) }
            app.window.look(open: false, page: 0)
            func type(_ text: String, _ name: String) {
                guard let field = all(Typed.self, in: app.window.view).first(where: { $0.accessibilityLabel() == name }) else { return that(false, name) }
                app.window.window?.makeFirstResponder(field)
                field.currentEditor()?.selectAll(nil)
                field.currentEditor()?.insertText(text)
            }
            type("15", "Another size in megabytes")
            press(app.window.shows.every)
            same(items.map { $0.plan?.send }, [15_000_000, 15_000_000], "typed, then copied")
            for item in items { app.change(item) { ($0.look, $0.send) = ("", 0) } }
            app.window.look(open: false, page: 0)
            let end = all(Typed.self, in: app.window.view).first { $0.accessibilityLabel() == "End" }
            type("0:05", "Start")
            app.window.window?.makeFirstResponder(end)
            same(items[0].plan?.from, 5, "the start")
            that(end?.window != nil && end?.currentEditor() != nil, "the end is being typed")
            same(all(Track.self, in: app.window.view).first?.from, 5, "the line shows it")
            app.window.close()
        }
        // settings that change make an old sample stale, and a choice is only lit while it is true
        do {
            let (app, items) = open([("a.mkv", "1 0 60")])
            app.change(items[0]) { $0.look = "everywhere"; $0.recipe.most = (1920, 1080); $0.recipe.rate = "30" }
            app.window.look(open: true, page: 2)
            put("hold", "")
            press(app.window.shows.sample)
            same(app.window.shows.sample?.isEnabled, false, "a sample is made")
            let box = ticks(app, "Always the same")
            flip(box)
            same(app.window.shows.sample?.isEnabled, true, "and given up when something changes")
            press(app.window.shows.sample)
            all(Track.self, in: app.window.view).first?.onCut?(3, 60, true)
            same(app.window.shows.sample?.isEnabled, true, "and when the part changes")
            same(items[0].plan?.look, "everywhere", "still plays anywhere")
            put("hold", nil)
            app.change(items[0]) { $0.lines = [Line(file: "/a.srt")] }
            app.window.look(open: true, page: 6)
            func home(_ words: String) {
                guard let pop = all(Pop.self, in: app.window.view).first(where: { $0.accessibilityLabel() == "Kind of file" }) else { return that(false, "kinds") }
                pop.selectItem(withTitle: words)
                press(pop)
            }
            home("WebM, for web pages")
            same([items[0].plan?.look, items[0].plan?.recipe.home], ["", "webm"], "a WebM doesn't play anywhere")
            if let film = items[0].film { that((try? items[0].plan?.words("/a.mkv", film, room: Engine.home))?.contains("--srt-file") == false, "a WebM takes no subtitles") }
            home("MP4, plays everywhere")
            same(items[0].plan?.lines.map(\.file), ["/a.srt"], "they are still there")
            app.window.close()
        }
        // how it sounds goes to the others and into saved settings, which tracks go in doesn't
        do {
            let (app, items) = open([("a.mkv", "1 0 60"), ("b.mkv", "2 0 60"), ("c.mkv", "1 0 60")])
            app.change(items[0]) { $0.sounds = [Pick(number: 1, coder: "mp3", kbps: 192, mix: "mono", gain: 6, night: true, calm: true)] }
            app.change(items[1]) { $0.sounds = [Pick(number: 2)] }
            app.useForAll(items[0])
            same(items[1].plan?.sounds, [Pick(number: 2, coder: "mp3", kbps: 192, mix: "mono", gain: 6, night: true, calm: true)], "the second track, as the first one sounds")
            if let plan = items[0].plan { app.keep(items[0], plan, as: "Loud") }
            app.change(items[2]) { $0.sounds = nil }
            app.presets.own.first { $0.name == "Loud" }.map { app.preset(items[2], $0) }
            same(items[2].plan?.sounds, items[0].plan?.sounds, "a saved one")
            // another choice takes that away again, but not what was picked for this video
            app.preset(items[2], recipe())
            same(items[2].plan?.sounds, nil, "as before")
            app.change(items[1]) { $0.recipe = recipe(); $0.sounds = [Pick(number: 2, gain: 3)] }
            app.presets.own.first { $0.name == "Loud" }.map { app.preset(items[1], $0) }
            same(items[1].plan?.sounds, [Pick(number: 2, coder: "mp3", kbps: 192, mix: "mono", gain: 3, night: true, calm: true)], "still the second track, and as loud as it was made")
            app.preset(items[1], recipe())
            same(items[1].plan?.sounds, [Pick(number: 2, gain: 3)], "and back")
            // one without sound doesn't mute the others, and a muted one stays so
            app.change(items[0]) { $0.sounds = [] }
            app.change(items[2]) { $0.sounds = [Pick(number: 1, gain: 2)] }
            app.useForAll(items[0])
            same(items[2].plan?.sounds, [Pick(number: 1, gain: 2)], "it keeps its sound")
            app.change(items[0]) { $0.sounds = [Pick(number: 1, night: true)] }
            app.change(items[2]) { $0.sounds = [] }
            app.useForAll(items[0])
            same(items[2].plan?.sounds, [], "it stays muted")
            // from one that is muted, the others still get what the saved settings say
            app.change(items[0]) { $0.sounds = [] }
            app.change(items[2]) { ($0.recipe, $0.sounds) = (recipe(), nil) }
            app.presets.own.first { $0.name == "Loud" }.map { app.preset(items[0], $0) }
            app.useForAll(items[0])
            same([items[0].plan?.sounds?.count, items[2].plan?.sounds?.count], [0, 1], "one is muted, the other isn't")
            same(items[2].plan?.sounds?.first?.night, true, "and quiet parts are louder")
            app.window.close()
        }
        // more at a time counts at once, and work ends the countdown to sleep
        do {
            let (app, items) = open([("a.mkv", "1 0 60"), ("b.mkv", "1 0 60"), ("c.mkv", "1 0 60")])
            app.sleeps = { true }
            put("hold", "")
            app.works.start(items[0])
            app.works.start(items[1])
            same(app.works.working.count, 1, "one at a time")
            app.works.many = { 2 }
            app.changed(Settings())
            same(app.works.working.count, 2, "two at a time")
            put("hold", nil)
            wait("both") { app.works.working.isEmpty }
            that(app.sleepy, "it counts down")
            app.works.start(items[2])
            that(!app.sleepy, "there is work again")
            wait("the last") { app.works.working.isEmpty }
            app.window.close()
        }
        // one that had no answer from the engine gets its settings the next time
        do {
            let (app, items) = open([("a.mkv", "1 0 60")])
            (items[0].plan, items[0].state, items[0].wrong) = (nil, .failed, "The engine doesn't answer")
            app.works.again(items[0])
            wait("settings again") { items[0].plan != nil }
            same(items[0].state, .ready, "ready")
            app.window.close()
        }
        soon()
    }
}
