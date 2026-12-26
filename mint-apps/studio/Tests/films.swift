// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// On real videos (tests/studio_app.sh makes them): what is saved, what the editor does, how the windows look, and the voice.
// Nothing is shown, played or recorded.

import AppKit
import AVFoundation
import SwiftUI

@MainActor
final class Real {
    let films: URL, pictures: URL?, room: URL
    init(_ films: String, pictures: String?) {
        self.films = URL(fileURLWithPath: films, isDirectory: true)
        self.pictures = pictures.map { URL(fileURLWithPath: $0, isDirectory: true) }
        room = Works.home
        Checks.that(ProcessInfo.processInfo.environment["MINT_STUDIO_HOME"] != nil && Editor.silent, "not in the user's own folder, and silent")
        if ProcessInfo.processInfo.environment["MINT_STUDIO_HOME"] == nil { Checks.end() }
    }
    private func film(_ name: String) -> URL { films.appendingPathComponent(name) }
    private func wait(_ most: Double = 30, _ what: String, until: () -> Bool) async {
        let end = Date().addingTimeInterval(most)
        while !until() { if Date() > end { return Checks.that(false, "it took too long: \(what)") }; try? await Task.sleep(nanoseconds: 50_000_000) }
    }

    struct Facts { var long = 0.0, wide = 0, high = 0, rate = 0.0, codec = "", sound = 0.0, bytes = 0 }
    private func facts(_ url: URL) async throws -> Facts {
        let asset = AVURLAsset(url: url)
        var out = Facts()
        out.long = try await asset.load(.duration).seconds
        out.bytes = (try url.resourceValues(forKeys: [.fileSizeKey])).fileSize ?? 0
        if let track = try await asset.loadTracks(withMediaType: .video).first {
            let (size, rate, kinds) = try await track.load(.naturalSize, .nominalFrameRate, .formatDescriptions)
            (out.wide, out.high, out.rate) = (Int(size.width), Int(size.height), Double(rate))
            let code = kinds.first.map { CMFormatDescriptionGetMediaSubType($0) } ?? 0
            out.codec = String(bytes: [24, 16, 8, 0].map { UInt8(code >> $0 & 255) }, encoding: .ascii) ?? ""
        }
        if let track = try await asset.loadTracks(withMediaType: .audio).first { out.sound = try await track.load(.timeRange).duration.seconds }
        return out
    }
    /// The colour of a moment at a part of the picture, 0…255.
    private func color(_ url: URL, _ time: Double, _ x: Double, _ y: Double) async throws -> [Int] {
        let make = AVAssetImageGenerator(asset: AVURLAsset(url: url))
        (make.requestedTimeToleranceBefore, make.requestedTimeToleranceAfter) = (.zero, .zero)
        return Self.color(try await make.image(at: Movie.time(time)).image, x, y)
    }
    static func color(_ image: CGImage, _ x: Double, _ y: Double) -> [Int] {
        guard let c = NSBitmapImageRep(cgImage: image).colorAt(x: Int(x * Double(image.width)), y: Int(y * Double(image.height))) else { return [] }
        return [c.redComponent, c.greenComponent, c.blueComponent, c.alphaComponent].map { Int(($0 * 255).rounded()) }
    }
    private func project(_ names: [String]) async throws -> (Project, URL) {
        var found: [Source] = []
        for name in names { found.append(try await Works.take(film(name))) }
        let project = Studio.project(found, nil), folder = try Works.folder(project.name)
        try Works.save(project, in: folder)
        return (project, folder)
    }
    /// A recording as the recorder leaves it: footage, a voice that began later, the camera, the pointer.
    private func recording() async throws -> (Project, URL) {
        let folder = try Works.folder("Recording")
        for (from, to) in [("screen.mp4", "screen.mp4"), ("voice.wav", "mic.wav"), ("camera.mp4", "camera.mp4")] { try FileManager.default.copyItem(at: film(from), to: folder.appendingPathComponent(to)) }
        var log = [#"["p",0,0,0,1,1,0,0,1280,720]"#]
        // (the pointer rests while nobody speaks)
        for n in 0..<720 where !(190...350).contains(n) { let t = Double(n) / 60; log.append("[\"m\",\(t),\(640 + 500 * sin(t * 0.7)),\(360 + 250 * sin(t * 1.1))]") }
        for t in [2.0, 2.8, 9.0] { log += ["[\"d\",\(t),\(640 + 500 * sin(t * 0.7)),\(360 + 250 * sin(t * 1.1))]", "[\"u\",\(t + 0.1)]"] }
        log.append(#"["k",3,"⌘ K"]"#)
        try log.joined(separator: "\n").write(to: folder.appendingPathComponent(Log.file), atomically: true, encoding: .utf8)
        var source = try await Works.take(folder.appendingPathComponent("screen.mp4"))
        (source.kind, source.file, source.mark, source.sounds, source.points, source.pointer) = ("screen", "screen.mp4", nil, false, 1280, Log.file)
        source.mic = Side(file: "mic.wav", late: 0.5, length: try await AVURLAsset(url: folder.appendingPathComponent("mic.wav")).load(.duration).seconds)
        source.camera = Side(file: "camera.mp4", late: 0, length: source.length)
        var project = Project(name: "How to add a filter", made: Date(), sources: [source], clips: [Works.clip(source)])
        (project.frame.back, project.frame.space, project.frame.corner) = ("wash:mint", 0.07, 0.35)
        project.zooms = AutoZoom.zooms(Stuff(folder).pointer(source)!, source: source.id, length: source.length)
        try Works.save(project, in: folder)
        return (project, folder)
    }

    // --- what is saved

    func saves() async throws {
        let out = room.appendingPathComponent("Saved"), (whole, folder) = try await project(["colors.mp4"]), stuff = Stuff(folder)
        // colors.mp4: red, then green, then blue, two seconds each, with a tone
        func save(_ project: Project, _ wish: Wish) async throws -> (URL, Facts) { let url = try await Export.run(project, stuff, wish, into: out) { _ in }; return (url, wish.kind == "video" || wish.kind == "sound" ? try await facts(url) : Facts()) }
        var p = whole
        p.cut(1...3)
        let (one, a) = try await save(p, Wish(short: 720, rate: 30, small: false))
        Checks.near(a.long, 4, "as long as what is left", by: 0.05)
        Checks.same([a.wide, a.high], [1280, 720], "its size"); Checks.same(a.codec, "avc1", "H.264"); Checks.near(a.rate, 30, "30 pictures a second", by: 0.5); Checks.near(a.sound, 4, "the sound too", by: 0.05)
        let red = try await color(one, 0.5, 0.5, 0.5), green = try await color(one, 1.5, 0.5, 0.5), blue = try await color(one, 3.5, 0.5, 0.5)
        Checks.that(red[0] > 200 && red[1] < 50, "red first: \(red)"); Checks.that(green[1] > 100 && green[0] < 60, "then what is left of green: \(green)"); Checks.that(blue[2] > 200 && blue[0] < 60, "then blue: \(blue)")
        let (_, b) = try await save(p, Wish(short: 1080, rate: 60))
        Checks.same([b.wide, b.high], [1920, 1080], "larger"); Checks.same(b.codec, "hvc1", "H.265"); Checks.near(b.rate, 60, "60 pictures a second", by: 0.5)
        p.clips[0].speed = 0.5
        // (macOS's stretched sound now and then goes on for a tenth of a second)
        for (speed, long) in [(0.5, 5.0), (0.5, 5.0), (0.8, 4.25), (3.0, 3.333), (0.5, 5.0), (1.5, 3.667)] {
            p.clips[0].speed = speed
            let (_, c) = try await save(p, Wish(short: 240, rate: 24))
            Checks.near(c.long, long, "a piece at \(speed)× changes the length", by: 0.06)
        }
        p.clips[0].speed = 0.5

        var seen = whole
        seen.frame.back = "clear"; seen.frame.space = 0.2; seen.frame.shadow = 0
        let (clear, d) = try await save(seen, Wish(short: 360, rate: 30, clear: true))
        Checks.same(clear.pathExtension, "mov", "a see-through video is a .mov")
        let corner = try await color(clear, 1, 0.02, 0.02), middle = try await color(clear, 1, 0.5, 0.5)
        Checks.that(d.long > 5.9 && corner[3] < 20 && middle[3] > 235, "nothing around it: \(corner) \(middle)")

        let (small, e) = try await save(whole, Wish(short: 1080, rate: 30, quality: "fit", megabytes: 1))
        Checks.that(e.bytes < 1_000_000 && e.bytes > 20_000, "fits in 1 MB: \(small.lastPathComponent) \(e.bytes)")
        // very little room: a smaller picture and a smaller sound, and it still fits
        let tight = Wish(short: 1080, rate: 60, quality: "fit", megabytes: 0.12), (_, h) = try await save(whole, tight)
        Checks.that(h.bytes < 132_000 && h.high < 720 && h.sound > 5.9, "6 s in 0.12 MB: \(h)")
        let (sound, f) = try await save(whole, Wish(kind: "sound"))
        Checks.that(sound.pathExtension == "m4a" && f.wide == 0 && abs(f.sound - 6) < 0.1, "only the sound: \(f)")
        let (gif, _) = try await save(p, Wish(kind: "gif", short: 240, rate: 10))
        let frames = CGImageSourceCreateWithURL(gif as CFURL, nil).map(CGImageSourceGetCount) ?? 0
        Checks.that(abs(frames - 50) <= 1, "a GIF with 10 pictures a second: \(frames)")
        let (still, _) = try await save(whole, Wish(kind: "picture", short: 0))
        let image = CGImageSourceCreateWithURL(still as CFURL, nil).flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) }
        Checks.same([image?.width, image?.height], [1280, 720], "a picture")
        do { _ = try await save(whole, Wish(kind: "captions")); Checks.that(false, "captions without words") } catch { Checks.that(true, "") }

        // Stop: nothing is left behind
        let before = try FileManager.default.contentsOfDirectory(atPath: out.path)
        let task = Task { try await Export.run(whole, stuff, Wish(short: 2160, rate: 60), into: out) { _ in } }
        try await Task.sleep(nanoseconds: 300_000_000)
        task.cancel()
        do { _ = try await task.value; Checks.that(false, "it went on after Stop") } catch { Checks.that(error is CancellationError, "stopped: \(error)") }
        Checks.same(try FileManager.default.contentsOfDirectory(atPath: out.path).filter { !before.contains($0) }, [], "no half a file")

        // other kinds of files, one after the other
        let (mixed, place) = try await project(["phone.mov", "photo.png", "tone.wav", "silent.mp4"])
        let phone = mixed.sources[0]
        Checks.that(phone.wide < phone.high, "a video that was filmed upright is upright: \(phone.wide) × \(phone.high)")
        let all = try await Export.run(mixed, Stuff(place), Wish(short: 360, rate: 30), into: out) { _ in }, g = try await facts(all)
        Checks.near(g.long, mixed.long, "all of them after each other", by: 0.1)
        Checks.near(g.sound, mixed.long - 3, "each with its sound (the last has none)", by: 0.15)
        do { _ = try await Works.take(film("broken.mp4")); Checks.that(false, "a broken file") } catch { Checks.that(error.localizedDescription.contains("broken"), "it says which file is broken") }
        do { _ = try await Works.take(film("notes.txt")); Checks.that(false, "a text") } catch { Checks.that(true, "") }
        // a file that went away
        var lost = whole
        lost.sources[0].file = "/nowhere/film.mp4"
        do { _ = try await Export.run(lost, stuff, Wish(), into: out) { _ in }; Checks.that(false, "a lost file") } catch { Checks.that(error.localizedDescription.contains("film.mp4"), "it says which file is gone: \(error.localizedDescription)") }
        // the end is silent: the sound file is as long all the same
        var hush = whole
        hush.split(at: 3)
        hush.clips[1].loud = 0
        Checks.near(try await save(hush, Wish(kind: "sound")).1.sound, 6, "a sound with a silent end", by: 0.06)
        // two voices in tracks of their own are both heard
        let (both, place2) = try await self.project(["tracks.mov"]), mixed2 = try await Export.run(both, Stuff(place2), Wish(kind: "sound"), into: out) { _ in }
        let first = await Peaks.read(film("tracks.mov")) ?? [], then = await Peaks.read(mixed2) ?? []
        Checks.that(first.count > 150 && first[50] < 0.02 && first[150] > 0.05, "the second one is read: \(first.count)"); Checks.that(then.count > 150 && then[50] < 0.02 && then[150] > 0.05, "and saved")
        // sound and picture stay together, also when it goes by faster or slower
        for speed in [0.5, 1, 1.5, 2, 4] {
            var beep = try await self.project(["beep.wav"]).0
            beep.clips[0].speed = speed
            for at in [0.5, 1.2, 1.9] { beep.split(at: at / speed) }
            let heard = await Peaks.read(try await Export.run(beep, Stuff(place2), Wish(kind: "sound"), into: out) { _ in }) ?? []
            Checks.near(Double(heard.firstIndex { $0 > 0.1 } ?? -100) / Peaks.rate, 2 / speed, "a beep at \(speed)× comes when it should", by: 0.03)
        }
        // a window that got half as wide isn't stretched
        let (thin, home) = try await self.project(["colors.mp4"])
        var narrow = thin
        (narrow.sources[0].kind, narrow.sources[0].pointer) = ("screen", Log.file)
        try "[\"p\",0,0,0,0.5,1,0,0,640,720]".write(to: home.appendingPathComponent(Log.file), atomically: true, encoding: .utf8)
        let slim = try await Export.still(narrow, Stuff(home), CGSize(width: 1280, height: 720), at: 0.5)
        Checks.that(Self.color(slim, 0.1, 0.5)[0] < 60 && Self.color(slim, 0.9, 0.5)[0] < 60 && Self.color(slim, 0.3, 0.5)[0] > 200 && Self.color(slim, 0.7, 0.5)[0] > 200, "it keeps its shape, in the middle")
        // music goes on under it
        var music = try await self.project(["silent.mp4"]).0
        music.sound.music = film("tone.wav").path
        let loud = try await facts(try await Export.run(music, stuff, Wish(short: 360, rate: 30), into: out) { _ in })
        Checks.near(loud.sound, music.long, "music until the end", by: 0.15)
        // and is softer under a voice that ends just before the end, or in a video of a second
        var under = try await self.project(["voice.wav"]).0
        let spoken = Stuff(folder)
        spoken.set(peaks: await Peaks.read(film("voice.wav")) ?? [], for: under.sources[0].id)
        under.sound.music = film("tone.wav").path
        for end in [under.long, 3.2, 1.0, 0.3] {
            under.clips[0].to = end
            Checks.near(try await facts(try await Export.run(under, spoken, Wish(kind: "sound"), into: out) { _ in }).sound, end, "music under \(end) s of a voice", by: 0.1)
        }
    }

    // --- the editor

    func editor() async throws {
        let (project, folder) = try await recording(), e = Editor(project, folder: folder)
        let id = project.sources[0].id
        await wait(20, "the footage is read") { !e.stuff.peaks(id).isEmpty && (e.films[id]?.count ?? 0) >= 4 && e.player.currentItem?.status == .readyToPlay }
        Checks.same(project.zooms.count, 2, "two zooms by itself")
        Checks.same(e.tabs, [.cut, .look, .zoom, .hand, .bubble, .words, .sound, .add, .cutout, .tone], "all there is for a recording")
        // voice.wav: speech, two seconds of nothing, speech; it began half a second late
        let quiet = Pauses.find(e.stuff.peaks(id), least: 1.5)
        Checks.that(!quiet.isEmpty, "a pause is found: \(quiet)")
        let whole = e.project.long, less = e.cutPauses()
        Checks.that(less > 0.8 && abs(e.project.long - (whole - less)) < 0.001, "pauses cut: \(less)")
        e.undo()
        Checks.same(e.project.long, whole, "taken back"); Checks.that(e.canRedo, "and could be done again")
        e.redo(); e.undo()
        e.hurryPauses()
        Checks.that(e.project.clips.contains { $0.speed == 4 } && e.project.long < whole, "or they go by fast")
        e.undo()

        // an end that is dragged stays under the pointer, and what got ready meanwhile stays too
        let line = Timeline(e), stand = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1000, height: 160), styleMask: [.borderless], backing: .buffered, defer: true)
        stand.isReleasedWhenClosed = false
        stand.contentView = line
        func mouse(_ kind: NSEvent.EventType, _ x: Double) -> NSEvent { NSEvent.mouseEvent(with: kind, location: NSPoint(x: x, y: 120), modifierFlags: [], timestamp: 0, windowNumber: stand.windowNumber, context: nil, eventNumber: 0, clickCount: 1, pressure: 1)! }
        var end = 0.0
        for x in stride(from: 999.0, to: 960, by: -1) where e.project.clips[0].to == 12 && end == 0 { line.mouseDown(with: mouse(.leftMouseDown, x)); line.mouseDragged(with: mouse(.leftMouseDragged, x - 100)); if e.project.clips[0].to < 11.5 { end = x } else { line.mouseUp(with: mouse(.leftMouseUp, x)); e.pick = .none } }
        var longs: [Double] = []
        for x in [500.0, 501, 500, 501, 500] { line.mouseDragged(with: mouse(.leftMouseDragged, x)); longs.append(e.project.long) }
        Checks.that(longs.allSatisfy { abs($0 - 12 * (500 - (end - 976)) / 976) < 0.4 } && (longs.max() ?? 9) - (longs.min() ?? 0) < 0.05, "the end is where the pointer is: \(longs)")
        e.change("") { $0.sound.voice = 0.5 }
        line.mouseDragged(with: mouse(.leftMouseDragged, 400))
        Checks.that(e.project.sound.voice == 0.5 && e.project.long < 5.5, "nothing else is taken back")
        line.mouseUp(with: mouse(.leftMouseUp, 400))
        while e.project != project, e.canUndo { e.undo() }
        Checks.same(e.project.long, whole, "all of it back")

        // sliders: one step back, not a hundred
        var waits: [Double] = []                                // (a background is drawn once, slowly, as these checks aren't optimised)
        for n in 1...20 { let from = Date(); e.change("space") { $0.frame.space = Double(n) / 100 }; waits.append(Date().timeIntervalSince(from)) }
        Checks.that(waits.sorted()[17] < 0.3, "a slider never waits: \(waits)")
        e.undo()
        Checks.near(e.project.frame.space, 0.07, "a slider is one step")

        e.go(4)
        e.split()
        Checks.same(e.project.clips.count, 2, "split where it stands")
        e.delete()
        Checks.same(e.project.clips.count, 1, "the picked piece is gone"); e.undo(); e.undo()
        e.go(6); e.addZoom()
        Checks.same(e.project.zooms.count, 3, "a zoom by hand"); Checks.that(e.tab == .zoom, "and its panel"); e.delete()
        for kind in ["text", "arrow", "box", "light", "hide"] { e.addMark(kind) }
        Checks.same(e.project.marks.count, 5, "things put on it"); Checks.that(e.project.marks.allSatisfy { $0.from <= 6.01 && $0.to > 6 }, "from now on")
        let drawn = try await Export.still(e.project, e.stuff, CGSize(width: 960, height: 540), at: 6.5), bare = try await Export.still(project, e.stuff, CGSize(width: 960, height: 540), at: 6.5)
        Checks.that(Self.differ(drawn, bare) > 0.02, "and they are seen")
        Checks.that(Timeline.step(5) * 5 <= Timeline.step(3) * 3 + 1, "five at once have five bars")
        e.pick = .none; e.delete()
        Checks.same(e.project.marks.count, 5, "Delete without a pick deletes nothing")

        // the voice, cleaned, is as long as it was: nothing slips
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in e.voice(clean: true, even: true) { done.resume() } }
        let better = Works.voice(e.project, e.project.sources[0], e.stuff)
        Checks.that(better?.0.lastPathComponent.hasPrefix("voice-") == true, "the cleaned voice is used"); Checks.near(better?.1 ?? 0, 0.5, "from the same moment")
        if let better { Checks.near(try await AVURLAsset(url: better.0).load(.duration).seconds, project.sources[0].mic!.length, "as long as before", by: 0.003) }
        e.crop(true)
        await wait(10, "the picture to crop") { e.picture != nil }
        let cropped = e.project
        e.undo()
        Checks.same(e.project, cropped, "nothing is taken back while cropping")
        e.crop(false)
        e.add([film("photo.png"), film("notes.txt")])
        await wait(10, "a picture is added") { !e.isBusy }
        Checks.same(e.project.clips.count, 2, "a picture at the end"); Checks.that(e.note?.bad == true, "and it says what it couldn't open")
        // the voice is clean: so is the one of what is added later
        e.add([film("phone.mov")])
        await wait(60, "added, and cleaned") { e.project.clips.count == 3 && !e.isBusy }
        Checks.that(e.project.sources.last.flatMap { Works.voice(e.project, $0, e.stuff) }?.0.lastPathComponent.hasPrefix("voice-") == true, "its sound is cleaned too")
        e.go(0); e.cutAll(before: false)
        Checks.that(e.project.clips.count == 3 && e.note?.words.contains("has to stay") == true, "not all of it can go: \(e.note?.words ?? "")")
        e.cutAll(before: true)
        Checks.same(e.note?.words, "There is nothing before this", "nor what isn't there")
        e.voice(clean: false, even: false)
        e.close()
        await Studio.last?.value
        let again = try Works.open(folder)
        Checks.same(again, e.project, "all of it is on the disk")
        Checks.that(FileManager.default.fileExists(atPath: folder.appendingPathComponent("cover.jpg").path), "with a small picture")
        Checks.that(Works.all().contains { $0.folder.standardizedFileURL == folder.standardizedFileURL && $0.kind == "screen" }, "and in the list")

        Checks.same(try FileManager.default.contentsOfDirectory(atPath: folder.path).filter { $0.hasPrefix("voice-") }, [], "copies of the sound nobody uses don't stay")

        // a video plays in what is recorded: quiet for the microphone, but no pause
        var loud = project
        let (stuff, first) = (Stuff(folder), project.sources[0].id)
        loud.sources[0].system = Side(file: "system.wav", late: 0, length: 12)
        let player = Editor(loud, folder: folder)
        await wait(20, "all is read") { !player.stuff.peaks(first).isEmpty && !player.stuff.peaks(first + Stuff.system).isEmpty }
        Checks.that(!player.pauses(loud).isEmpty, "no sound of the Mac: pauses")
        player.stuff.set(peaks: [Float](repeating: 0.2, count: 1200), for: first + Stuff.system)
        Checks.that(player.pauses(loud).isEmpty, "something plays the whole time: none")
        loud.sound.system = 0
        Checks.that(!player.pauses(loud).isEmpty, "unless nobody will hear it")
        player.close()
        _ = stuff

        // a silent video has no sound to clean, and says so
        let (mute, place) = try await self.project(["silent.mp4"]), quiet2 = Editor(mute, folder: place)
        quiet2.voice(clean: true)
        Checks.that(quiet2.note?.bad == true && !quiet2.project.sound.clean, "nothing to clean: \(quiet2.note?.words ?? "")")
        quiet2.close()
        let (photo, where2) = try await self.project(["photo.png"]), one = Editor(photo, folder: where2)
        one.addZoom()
        Checks.same(one.project.zooms.count, 0, "a picture has no zooms")
        one.close()

        // a file that is away for once: its sound is read the next time
        let there3 = room.appendingPathComponent("away.wav"), hidden = room.appendingPathComponent("hidden.wav")
        try FileManager.default.copyItem(at: film("tone.wav"), to: there3)
        let taken3 = try await Works.take(there3), home3 = try Works.folder("Away")
        var away = Studio.project([taken3], nil)
        away.sources[0].mark = nil
        try FileManager.default.moveItem(at: there3, to: hidden)
        for (n, least) in [(0, 0), (1, 100)] {
            let one = Editor(away, folder: home3)
            await wait(10, "it is read, or not") { !one.stuff.peaks(taken3.id).isEmpty }
            Checks.that(n == 0 ? one.stuff.peaks(taken3.id).count == 1 : one.stuff.peaks(taken3.id).count > least, "the sound of a file that was away: \(one.stuff.peaks(taken3.id).count)")
            one.close()
            await Studio.last?.value
            if n == 0 { try FileManager.default.moveItem(at: hidden, to: there3) }
        }

        // where the faces are is found once and kept
        let (upright, home) = try await self.project(["phone.mov"]), seen = Editor(upright, folder: home), face = upright.sources[0].id
        seen.followFaces()
        await wait(60, "it looked") { !seen.isBusy }
        Checks.that(seen.note?.words.contains("no faces") == true && Stuff(home).gaze(face) == [], "nobody there, and it says so: \(seen.note?.words ?? "")")
        seen.add([film("silent.mp4")])
        await wait(20, "it is added") { seen.project.sources.count == 2 && !seen.isBusy }
        Checks.that(seen.stuff.gaze(seen.project.sources.last!.id) == nil, "nobody looks for faces when the shape isn't filled")
        seen.undo()
        seen.change("") { ($0.frame.shape, $0.frame.fill) = ("9:16", true) }
        seen.add([film("silent.mp4")])
        await wait(60, "it looked at the new one too") { seen.project.sources.count == 2 && !seen.isBusy }
        Checks.that(seen.stuff.gaze(seen.project.sources.last!.id) != nil, "faces are followed in what is added too")
        seen.undo()
        seen.stuff.set(gaze: [Pointer.Move(at: 0, x: 0.2, y: 0.5)], for: face)
        Checks.near(Stuff(home).gaze(face)?.first?.x ?? -1, 0.2, "still known the next time")
        seen.close()
        // a video that is away for once: nothing is said about faces, and it is looked at when it is back
        let film2 = room.appendingPathComponent("moved.mp4"), aside = room.appendingPathComponent("aside.mp4")
        try FileManager.default.copyItem(at: film("silent.mp4"), to: film2)
        let taken4 = try await Works.take(film2), home4 = try Works.folder("Moved"), lost = Editor(Studio.project([taken4], nil), folder: home4)
        try FileManager.default.moveItem(at: film2, to: aside)
        lost.followFaces()
        await wait(20, "it tried") { !lost.isBusy }
        Checks.that(lost.note?.bad == true && Stuff(home4).gaze(taken4.id) == nil, "it can't be read, and that isn't kept: \(lost.note?.words ?? "")")
        try FileManager.default.moveItem(at: aside, to: film2)
        lost.followFaces()
        await wait(60, "it looked again") { !lost.isBusy }
        Checks.same(Stuff(home4).gaze(taken4.id), [], "looked at when it is back")
        lost.close()
        // two videos, one of them away: the other one is followed
        try FileManager.default.moveItem(at: film2, to: aside)
        let home6 = try Works.folder("Two"), two = Editor(Studio.project([taken4, try await Works.take(film("colors.mp4"))], nil), folder: home6)
        two.followFaces()
        await wait(60, "it looked at both") { !two.isBusy }
        Checks.that(two.note?.bad == true && two.stuff.gaze(two.project.sources[1].id) != nil && two.ripple > 0, "the other one is looked at: \(two.note?.words ?? "")")
        two.close()

        // a window that got half as wide: what is cropped is what is shown
        var (thin, home5) = try await self.project(["colors.mp4"])
        thin.sources[0].pointer = "pointer.jsonl"
        try Data(#"["p",0,0,0,0.5,1,0,0,500,1000]"#.utf8).write(to: home5.appendingPathComponent("pointer.jsonl"))
        let narrow = Editor(thin, folder: home5)
        let shown = try await Export.still(thin, narrow.stuff, Plan.size(thin, short: 900), at: 0)
        narrow.crop(true)
        await wait(10, "the picture to crop") { narrow.picture != nil }
        if let asked = narrow.picture { Checks.that(Self.differ(shown, asked) < 0.01, "cropping shows what is seen: \(Self.differ(shown, asked))") }
        narrow.crop(false)
        Checks.that(narrow.takesFiles, "files can be dropped on it")
        narrow.close()
        for (x, isSeen) in [(-200, false), (250, true)] {
            try Data("[\"p\",0,0,0,0.5,1,0,0,500,1000]\n[\"m\",0,\(x),500]".utf8).write(to: home5.appendingPathComponent("pointer.jsonl"))
            var without = thin
            without.hand.show = false
            let drawn = try await Export.still(thin, Stuff(home5), Plan.size(thin, short: 900), at: 0.2), bare = try await Export.still(without, Stuff(home5), Plan.size(thin, short: 900), at: 0.2)
            Checks.same(Self.differ(drawn, bare) > 0.0001, isSeen, "the pointer \(isSeen ? "in" : "far beside") a narrow window")
        }
        // no words to hear: the rest is done all the same
        let (hum, there2) = try await self.project(["colors.mp4"]), good = Editor(hum, folder: there2)
        if Hearing.can {
            good.makeItGood(captions: true)
            await wait(60, "made good") { !good.isBusy && good.note?.words.contains("captions") == true }
            Checks.that(good.project.sound.clean && !good.project.lines.show, "what could be done is done: \(good.note?.words ?? "")")
        }
        good.close()
        // Save asks for a sound when it is one, unless the user wants a video of it
        let ask = Save(), tone = try await self.project(["tone.wav"]).0
        ask.prepare(tone); Checks.same(ask.wish.kind, "sound", "a sound is saved as one")
        ask.turn(to: "video"); ask.prepare(tone); Checks.same(ask.wish.kind, "video", "or as was chosen")
        // a GIF, then a picture, or a sound, then a video again: as smooth as videos are
        let film1 = try await self.project(["silent.mp4"]).0, photo1 = try await self.project(["photo.png"]).0
        for between in [photo1, tone] {
            let ask = Save()
            ask.prepare(film1); ask.turn(to: "gif"); ask.prepare(between); ask.prepare(film1)
            Checks.same([ask.wish.kind, "\(ask.wish.short)", "\(ask.wish.rate)"], ["video", "1080", "60"], "a video after a GIF of another")
        }

        // a file that was moved is found again
        let there = room.appendingPathComponent("here.png"), then = room.appendingPathComponent("there.png")
        try FileManager.default.copyItem(at: film("photo.png"), to: there)
        let taken = try await Works.take(there)
        try FileManager.default.moveItem(at: there, to: then)
        Checks.same(Works.found(taken, folder).file.components(separatedBy: "/").last, "there.png", "a file that was renamed")

        // a recording that broke off
        let broken = try Works.folder("Broken")
        try FileManager.default.copyItem(at: film("screen.mp4"), to: broken.appendingPathComponent("screen.mov"))
        var take = project.sources[0]
        (take.file, take.length, take.mic, take.camera) = ("screen.mov", 0, nil, nil)
        try JSONEncoder().encode(take).write(to: broken.appendingPathComponent("take.json"))
        try Data("\(getpid())".utf8).write(to: broken.appendingPathComponent(Works.busy))
        await Works.recover()
        Checks.that((try? Works.open(broken)) == nil, "one that is going on is left alone")
        try Data("999999".utf8).write(to: broken.appendingPathComponent(Works.busy))
        try FileManager.default.copyItem(at: film("colors.mp4"), to: broken.appendingPathComponent("mic.mov"))
        try Data("[\"b\",0.42,\"mic.mov\"]\n".utf8).write(to: broken.appendingPathComponent(Log.file))
        await Works.recover()
        Checks.that(((try? Works.open(broken))?.long ?? 0) > 10, "what was recorded is there again")
        Checks.near((try? Works.open(broken))?.sources[0].mic?.late ?? -1, 0.42, "with the voice where it was")
        try Works.trash(broken)
        Checks.that(!FileManager.default.fileExists(atPath: broken.path), "a project in the Trash")
    }

    /// Which part of the picture is different.
    static func differ(_ a: CGImage, _ b: CGImage) -> Double {
        func bytes(_ image: CGImage) -> [UInt8] {
            var out = [UInt8](repeating: 0, count: 160 * 90 * 4)
            out.withUnsafeMutableBytes { CGContext(data: $0.baseAddress, width: 160, height: 90, bitsPerComponent: 8, bytesPerRow: 640, space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)?.draw(image, in: CGRect(x: 0, y: 0, width: 160, height: 90)) }
            return out
        }
        let (x, y) = (bytes(a), bytes(b))
        return Double(stride(from: 0, to: x.count, by: 4).filter { n in (0..<3).contains { abs(Int(x[n + $0]) - Int(y[n + $0])) > 24 } }.count) / Double(160 * 90)
    }

    // --- the windows

    private func shot(_ window: NSWindow, _ name: String) -> CGImage? {
        guard let view = window.contentView?.superview else { return nil }
        view.layoutSubtreeIfNeeded()
        guard let bits = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return nil }
        view.cacheDisplay(in: view.bounds, to: bits)
        if let pictures { try? bits.representation(using: .png, properties: [:])?.write(to: pictures.appendingPathComponent(name + ".png")) }
        return bits.cgImage
    }

    func looks() async throws {
        let studio = Studio(), (project, folder) = try await recording()
        studio.make()
        guard let window = studio.window else { return Checks.that(false, "no window") }
        try await Task.sleep(nanoseconds: 700_000_000)
        Checks.that(!window.isVisible, "the window isn't shown")
        let home = shot(window, "home")
        studio.open(project: folder)
        guard let e = studio.editor else { return Checks.that(false, "no editor") }
        await wait(20, "the footage is read") { !e.stuff.peaks(project.sources[0].id).isEmpty }
        e.change("") { $0.words[project.sources[0].id] = "Here is how you add a filter to the list".split(separator: " ").enumerated().map { Word(from: 0.5 + Double($0.offset) * 0.4, to: 0.8 + Double($0.offset) * 0.4, text: String($0.element)) } }
        var last = home
        for tab in e.tabs {
            e.tab = tab
            try await Task.sleep(nanoseconds: 250_000_000)
            let now = shot(window, "panel-\(tab)")
            if let now, let last { Checks.that(Self.differ(now, last) > 0.002, "the panel \(tab.title) is there") } else { Checks.that(false, "no picture of \(tab.title)") }
            last = now
        }
        // the row at the top can be clicked, although macOS has its own bar over it
        for x in [104.0, window.frame.width - 60] {
            let hit = window.contentView?.superview?.hitTest(NSPoint(x: x, y: window.frame.height - 26))
            Checks.that(hit.map { $0 === window.contentView || $0.isDescendant(of: window.contentView!) } ?? false, "a click at \(x) reaches the studio")
        }
        studio.openSave()
        try await Task.sleep(nanoseconds: 300_000_000)
        _ = shot(window, "save")
        Checks.that(studio.saving && studio.save.wish.kind == "video", "Save asks what is saved")
        studio.save.turn(to: "gif"); Checks.same(studio.save.wish.short, 480, "a GIF is small"); studio.save.turn(to: "video"); Checks.same(studio.save.wish.short, 1080, "a video isn't")
        var made: URL?
        studio.save.folder = room.appendingPathComponent("Out")
        studio.save.wish = Wish(short: 360, rate: 24)
        studio.save.go(e) { made = $0 }
        await wait(40, "it is saved") { made != nil || studio.save.wrong != nil }
        Checks.that(made.map { FileManager.default.fileExists(atPath: $0.path) } ?? false, "saved: \(studio.save.wrong ?? "")")
        Checks.same(made?.lastPathComponent, "How to add a filter.mp4", "with the project's name")
        try await Task.sleep(nanoseconds: 200_000_000)
        _ = shot(window, "saved")
        studio.home()
        await Studio.last?.value
        try await Task.sleep(nanoseconds: 300_000_000)
        _ = shot(window, "projects")
        Checks.that(studio.editor == nil && studio.entries.count == 1, "back to all projects")
        // each quick job opens something it can work on
        for quick in Quick.all where quick.id != "captions" {
            studio.open([film(["clean", "pauses", "sound"].contains(quick.id) ? "colors.mp4" : quick.takes.contains(.movie) ? "silent.mp4" : "photo.png")], for: quick.id)
            await wait(15, quick.id) { !studio.opening }
            Checks.that(studio.editor != nil && studio.trouble == nil, "\(quick.title): \(studio.trouble ?? "nothing opened")")
            await wait(30, "\(quick.id) works") { studio.editor?.isBusy != true }
            Checks.that(studio.editor?.note?.bad != true, "\(quick.title): \(studio.editor?.note?.words ?? "")")
            studio.home()
            await Studio.last?.value
        }
        // what a quick job makes is for its own video, also when Save is opened again
        for (quick, wish) in [("gif", ["gif", "480", "15"]), ("sound", ["sound", "1080", "60"])] {
            studio.save.wish = Wish(clear: true)
            studio.open([film("colors.mp4")], for: quick)
            await wait(15, quick) { !studio.opening }
            Checks.that(!studio.save.wish.clear, "nothing of an earlier video: \(quick)")
            studio.saving = false
            studio.openSave()
            Checks.same([studio.save.wish.kind, "\(studio.save.wish.short)", "\(studio.save.wish.rate)"], wish, "still \(quick)")
            studio.home()
            await Studio.last?.value
            studio.open([film("silent.mp4")])
            await wait(10, "a video") { !studio.opening }
            studio.openSave()
            Checks.same([studio.save.wish.kind, "\(studio.save.wish.short)", "\(studio.save.wish.rate)"], ["video", "1080", "60"], "a video after \(quick)")
            studio.home()
            await Studio.last?.value
        }
        // a picture, then the sound of a video, then all of it
        studio.save.prepare(try await self.project(["photo.png"]).0)
        studio.save.prepare(try await self.project(["colors.mp4"]).0, as: "sound"); studio.save.turn(to: "video")
        Checks.same(studio.save.wish.short, 1080, "a video isn't as large as a picture was")
        studio.save.wish.short = 0; studio.save.turn(to: "picture"); studio.save.turn(to: "video")
        Checks.same(studio.save.wish.short, 0, "its own size stays when it was chosen")
        // a GIF and a sound of others: the next video is as smooth as videos are
        for (name, quick) in [("silent.mp4", "gif"), ("colors.mp4", "sound"), ("silent.mp4", "crop")] {
            studio.open([film(name)], for: quick)
            await wait(15, quick) { !studio.opening }
            if quick != "crop" { studio.home(); await Studio.last?.value }
        }
        studio.editor?.crop(false)
        studio.openSave()
        Checks.same([studio.save.wish.kind, "\(studio.save.wish.short)", "\(studio.save.wish.rate)"], ["video", "1080", "60"], "a video after the quick jobs")
        studio.home()
        await Studio.last?.value
        // what it can't work on is refused before there is a project
        let many = Works.all().count
        for (name, quick) in [("photo.png", "gif"), ("silent.mp4", "clean"), ("silent.mp4", "pauses"), ("tone.wav", "cutout")] {
            studio.open([film(name)], for: quick)
            await wait(10, "\(quick) looks at it") { !studio.opening }
            Checks.that(studio.editor == nil && studio.trouble?.contains(name.components(separatedBy: ".")[0]) == true, "\(quick) with \(name): \(studio.trouble ?? "nothing said")")
        }
        Checks.same(Works.all().count, many, "and nothing is left of it")
        // Open makes a project of its own, also when one is open
        studio.open([film("photo.png")])
        await wait(10, "a picture") { !studio.opening }
        studio.open([film("silent.mp4")])
        await wait(10, "a video") { !studio.opening }
        Checks.same(studio.editor?.project.sources.map(\.name), ["silent"], "not added to the picture")
        studio.trouble = "Something went wrong"
        Checks.that(studio.editor?.note?.words == "Something went wrong" && studio.trouble == nil, "said where it is seen")
        studio.home()
        await Studio.last?.value
        studio.open([film("broken.mp4")])
        await wait(10, "a broken file") { !studio.opening }
        Checks.that(studio.trouble?.contains("broken") == true && studio.editor == nil, "a broken file is named")
    }

    // --- the background taken away: the bird of macOS's own pictures, still and in a video that moves

    func cut() async throws {
        let out = room.appendingPathComponent("Saved")
        var (still, folder) = try await project(["bird.png"])
        (still.cutout.what, still.frame.back) = ("thing", "clear")
        let url = try await Export.run(still, Stuff(folder), Wish(kind: "picture", short: 0), into: out) { _ in }
        guard let image = CGImageSourceCreateWithURL(url as CFURL, nil).flatMap({ CGImageSourceCreateImageAtIndex($0, 0, nil) }) else { return Checks.that(false, "no picture") }
        let whole = share(image)
        Checks.that(whole.edge < 0.02, "nothing is left at the top: \(whole.edge)"); Checks.that(whole.seen > 0.1 && whole.seen < 0.9, "the bird is there: \(whole.seen)")
        if let pictures { try? FileManager.default.removeItem(at: pictures.appendingPathComponent("cut.png")); try FileManager.default.copyItem(at: url, to: pictures.appendingPathComponent("cut.png")) }
        let was = CGImageSourceCreateWithURL(film("bird.png") as CFURL, nil).flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) }
        for (x, y) in [(0.3, 0.3), (0.74, 0.5), (0.5, 0.2), (0.12, 0.6)] {
            let now = Self.color(image, x, y), before = was.map { Self.color($0, x, y) } ?? []
            Checks.that(zip(now, before).allSatisfy { abs($0 - $1) <= 6 }, "its colours stay: \(before), now \(now)")
        }
        let bits = NSBitmapImageRep(cgImage: image)                        // (the wood behind the bird is green, its head is red)
        let green = (0..<200).flatMap { y in (256..<image.width).map { (x: $0, y: y) } }.filter { spot in
            guard let c = bits.colorAt(x: spot.x, y: spot.y), c.alphaComponent > 0.15 else { return false }
            return c.greenComponent > c.redComponent + 0.05
        }
        Checks.that(green.count < 12, "none of the old green along its edge: \(green.count) pixels")
        // in a video it goes along, and another background can be put behind it
        var (moving, place) = try await project(["bird.mp4"])
        (moving.cutout.what, moving.frame.back) = ("thing", "color:#ff0000")
        (moving.frame.space, moving.frame.shadow) = (0, 0)
        let film = try await Export.run(moving, Stuff(place), Wish(short: 360, rate: 15), into: out) { _ in }
        for time in [0.2, 1.0, 1.8] {
            let corner = try await color(film, time, 0.02, 0.03), old = try await color(self.film("bird.mp4"), time, 0.02, 0.03)
            Checks.that(corner[0] > 200 && corner[1] < 60, "red behind it at \(time) s: \(corner), it was \(old)")
        }
        // the colour of a green screen
        var keyable = try await project(["green.mp4"]).0
        (keyable.cutout.what, keyable.cutout.key, keyable.frame.back) = ("green", "#00b140", "color:#0000ff")
        (keyable.frame.space, keyable.frame.shadow) = (0, 0)
        let keyed = try await Export.run(keyable, Stuff(place), Wish(short: 360, rate: 15), into: out) { _ in }
        let back = try await color(keyed, 0.5, 0.05, 0.1), front = try await color(keyed, 0.5, 0.5, 0.5)
        Checks.that(back[2] > 200 && back[1] < 60, "the green is gone: \(back)"); Checks.that(front[0] > 180 && front[2] < 90, "what is in front stays: \(front)")
    }
    /// How much of a picture can be seen, and how much of its uppermost line.
    private func share(_ image: CGImage) -> (seen: Double, edge: Double) {
        let bits = NSBitmapImageRep(cgImage: image)
        func part(_ rows: [Int]) -> Double {
            var sum = 0.0, count = 0.0
            for y in rows { for x in stride(from: 0, to: image.width, by: max(1, image.width / 60)) { sum += Double(bits.colorAt(x: x, y: y)?.alphaComponent ?? 0); count += 1 } }
            return sum / max(1, count)
        }
        return (part(Array(stride(from: 0, to: image.height, by: max(1, image.height / 60)))), part([1, 3]))
    }

    // --- a long one: how much memory it takes to look at and to save

    static func memory() -> Double {
        var info = task_vm_info_data_t(), count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<natural_t>.size)
        _ = withUnsafeMutablePointer(to: &info) { $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) { task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count) } }
        return Double(info.phys_footprint) / 1_048_576
    }
    func long() async throws {
        let start = Self.memory(), (project, folder) = try await project(["long.mp4"]), studio = Studio()
        studio.make()
        studio.open(project: folder)
        guard let e = studio.editor else { return Checks.that(false, "no editor") }
        let began = Date()
        await wait(60, "the footage is read") { !e.stuff.peaks(project.sources[0].id).isEmpty }
        let read = Date().timeIntervalSince(began)
        for n in 0..<60 { e.go(Double(n * 37 % 110)); try await Task.sleep(nanoseconds: 30_000_000) }
        let looked = Self.memory()
        e.change("") { p in
            (p.frame.back, p.frame.space, p.frame.corner) = ("wash:mint", 0.07, 0.35)
            p.zooms = (0..<14).map { Zoom(source: p.sources[0].id, from: Double($0) * 8 + 1, to: Double($0) * 8 + 5) }
        }
        var most = 0.0, seen: [Double] = []
        let watch = Task { @MainActor in while !Task.isCancelled { let now = Self.memory(); most = max(most, now); seen.append(now); try? await Task.sleep(nanoseconds: 100_000_000) } }
        let go = Date()
        _ = try await Export.run(e.project, e.stuff, Wish(short: 1080, rate: 60), into: room.appendingPathComponent("Saved")) { _ in }
        watch.cancel()
        let took = Date().timeIntervalSince(go), third = seen.count / 3, early = seen.prefix(third * 2).suffix(third).max() ?? 0, late = seen.suffix(third).max() ?? 0
        print(String(format: "long: %.0f s of video; read in %.1f s, saved in %.1f s; memory %.0f MB, open %.0f MB, most while saving %.0f MB (middle %.0f, end %.0f)", project.long, read, took, start, looked, most, early, late))
        Checks.that(most < 900, "saving takes \(most) MB"); Checks.that(late < early * 1.25 + 30, "it doesn't grow with the length: \(early) MB, then \(late) MB")
    }

    // --- the recorder (only when asked for: macOS must allow it). It films one window of its own, which lies under the desktop.

    func record() async throws {
        guard CGPreflightScreenCaptureAccess() else { return print("(macOS doesn't let this program record the screen)") }
        let window = NSWindow(contentRect: NSRect(x: 200, y: 200, width: 480, height: 320), styleMask: [.borderless], backing: .buffered, defer: false)
        window.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopWindow)) - 1)
        window.isReleasedWhenClosed = false
        window.colorSpace = .sRGB
        window.backgroundColor = .red
        window.orderBack(nil)
        defer { window.close() }
        try await Task.sleep(nanoseconds: 400_000_000)
        let folder = try Works.folder("Recording"), target = CGWindowID(window.windowNumber)
        // a picture
        let (image, points) = try await Recorder.shot(Ask(what: .window(target)), ours: [])
        Checks.near(points, 480, "a picture of the window, in points", by: 1)
        let red = Self.color(image, 0.5, 0.5)
        Checks.that(red.count == 4 && red[0] > 200 && red[1] < 70, "it is red: \(red)")
        // two seconds, a pause of one, one more second
        let recorder = Recorder(Ask(what: .window(target), mic: nil, system: true, camera: nil, rate: 60), folder: folder)
        var began = false
        recorder.began = { began = true }
        recorder.broke = { Checks.that(false, "it broke: \($0)") }
        try await recorder.start(ours: [getpid()])
        await wait(5, "the first picture") { began }
        func pass(_ seconds: Double) async { for n in 0..<Int(seconds * 20) { window.contentView?.needsDisplay = true; window.backgroundColor = window.backgroundColor.withAlphaComponent(n % 2 == 0 ? 1 : 0.99); try? await Task.sleep(nanoseconds: 50_000_000) } }
        await pass(1); window.backgroundColor = NSColor(srgbRed: 0, green: 1, blue: 0, alpha: 1); await pass(1)
        recorder.pause(Watch.now)
        let stood = window.frame.origin
        window.setFrameOrigin(NSPoint(x: stood.x + 40, y: stood.y))
        await pass(0.5)
        window.backgroundColor = .white
        await pass(0.5)
        window.backgroundColor = NSColor(srgbRed: 0, green: 0, blue: 1, alpha: 1)
        try await Task.sleep(nanoseconds: 500_000_000)
        window.setFrameOrigin(NSPoint(x: stood.x + 60, y: stood.y))        // (and once more, without a new picture)
        try await Task.sleep(nanoseconds: 200_000_000)
        recorder.resume(Watch.now)
        try await Task.sleep(nanoseconds: 1_000_000_000)        // (nothing moves any more)
        let length = recorder.watch.length
        guard let source = await recorder.stop() else { return Checks.that(false, "nothing was recorded") }
        Checks.that(length > 2.9 && length < 4.2 && abs(source.length - length) < 0.3, "as long as it ran, without the pause: \(source.length)")
        let file = folder.appendingPathComponent(source.file), made = try await facts(file)
        Checks.near(made.long, source.length, "the file is as long", by: 0.05)
        Checks.same([Double(made.wide), Double(made.high)], [source.wide, source.high], "its size")
        Checks.that(source.system == nil, "its own sound is never recorded")
        let first = try await color(file, 0.4, 0.5, 0.5), last = try await color(file, source.length - 0.2, 0.5, 0.5)
        Checks.that(first[0] > 200 && first[1] < 70, "red at the beginning: \(first)"); Checks.that(last[2] > 200 && last[0] < 70, "blue at the end: \(last)")
        for n in 0..<Int(source.length * 10) { let c = try await color(file, Double(n) / 10, 0.5, 0.5); if c.prefix(3).allSatisfy({ $0 > 200 }) { Checks.that(false, "the pause is seen at \(Double(n) / 10) s") } }
        var project = Project(name: "Recording")
        (project.sources, project.clips) = ([source], [Works.clip(source)])
        let places = Stuff(folder).pointer(source)?.places ?? []
        Checks.that(places.count > 1 && (places.last?.screen[0] ?? 0) - (places.first?.screen[0] ?? 0) == 60, "it knows where the window was, also when it was moved in the pause: \(places.map(\.screen))")
        Checks.that((places.last?.at ?? 9) - length + 1 < 0.15, "from the moment it goes on: \(places.map(\.at)) of \(length)")
        Checks.that(Stuff(folder).pointer(source)?.moves.contains { abs($0.at - (places.last?.at ?? 9)) < 0.01 } == true, "and where the pointer was then")
        Checks.that(try await facts(try await Export.run(project, Stuff(folder), Wish(short: 360, rate: 30), into: room.appendingPathComponent("Out")) { _ in }).long > 2.8, "and it can be saved")
        try FileManager.default.removeItem(at: folder)

        // nothing moves for a while: what is on the disk goes on, in case the power goes
        let calm = Recorder(Ask(what: .window(target), mic: nil, system: false, camera: nil, rate: 60), folder: try Works.folder("Recording"))
        try await calm.start(ours: [getpid()])
        try await Task.sleep(nanoseconds: 7_000_000_000)
        let copy = room.appendingPathComponent("half.mov")
        try FileManager.default.copyItem(at: calm.folder.appendingPathComponent("screen.mov"), to: copy)
        let half = await Tape.readable(copy) ?? 0
        Checks.that(half > 3, "a still screen is on the disk too: \(half) s of 7")
        let rest = await calm.stop()
        Checks.that((rest?.length ?? 0) > 6 && rest!.length < 9, "all of it in the end: \(rest?.length ?? 0)")

        // another program's window, with its sound (which is silence here: nobody hears anything)
        let other = Process(), told = Pipe()
        (other.executableURL, other.standardOutput) = (Bundle.main.executableURL, told)
        other.environment = ProcessInfo.processInfo.environment.merging(["STUDIO_CHECK_PART": "stand"]) { $1 }
        try other.run()
        defer { other.terminate() }
        let line = String(decoding: await Task.detached { told.fileHandleForReading.availableData }.value, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        guard let there = CGWindowID(line) else { return Checks.that(false, "no other window: \(line)") }
        let second = Recorder(Ask(what: .window(there), mic: nil, system: true, camera: nil, rate: 30), folder: try Works.folder("Recording"))
        try await second.start(ours: [getpid()])
        try await Task.sleep(nanoseconds: 1_000_000_000)
        second.pause(Watch.now)
        try await Task.sleep(nanoseconds: 500_000_000)
        second.resume(Watch.now)
        try await Task.sleep(nanoseconds: 1_000_000_000)
        let heard = await second.stop()
        Checks.that(heard?.system != nil, "the Mac's sound is beside the picture")
        if let heard, let sound = heard.system {
            Checks.that(abs(sound.late) < 0.3, "from the beginning: \(sound.late)")
            Checks.near(try await AVURLAsset(url: second.folder.appendingPathComponent(sound.file)).load(.duration).seconds + sound.late, heard.length, "and as long, without the pause", by: 0.08)
        }
    }

    /// The other program of `record`.
    private var engine: AVAudioEngine?
    func stand() async throws {
        let window = NSWindow(contentRect: NSRect(x: 200, y: 200, width: 320, height: 240), styleMask: [.borderless], backing: .buffered, defer: false)
        window.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopWindow)) - 1)
        window.backgroundColor = .green
        window.orderBack(nil)
        let engine = AVAudioEngine(), player = AVAudioPlayerNode(), format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!, buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 48000)!
        buffer.frameLength = 48000
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: format)
        engine.mainMixerNode.outputVolume = 0
        try engine.start()
        player.scheduleBuffer(buffer, at: nil, options: .loops, completionHandler: nil)
        player.play()
        self.engine = engine
        try await Task.sleep(nanoseconds: 500_000_000)
        FileHandle.standardOutput.write(Data("\(window.windowNumber)\n".utf8))
        try await Task.sleep(nanoseconds: 15_000_000_000)
    }

    // --- the recorder without recording: what is written when something is in the way, and what the bar does

    private func beep(_ seconds: Double, _ at: Double) -> CMSampleBuffer {
        let count = Int(seconds * 48000), format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 1, interleaved: true)!
        let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count))!
        buffer.frameLength = AVAudioFrameCount(count)
        for n in 0..<count { buffer.floatChannelData![0][n] = 0.4 * sin(Float(n) * 0.06) }
        var made: CMSampleBuffer?, time = CMSampleTimingInfo(duration: CMTime(value: 1, timescale: 48000), presentationTimeStamp: Movie.time(at), decodeTimeStamp: .invalid)
        CMSampleBufferCreate(allocator: nil, dataBuffer: nil, dataReady: false, makeDataReadyCallback: nil, refcon: nil, formatDescription: format.formatDescription, sampleCount: count, sampleTimingEntryCount: 1, sampleTimingArray: &time, sampleSizeEntryCount: 0, sampleSizeArray: nil, sampleBufferOut: &made)
        CMSampleBufferSetDataBufferFromAudioBufferList(made!, blockBufferAllocator: nil, blockBufferMemoryAllocator: nil, flags: 0, bufferList: buffer.audioBufferList)
        return made!
    }

    final class Stand: Recorder, @unchecked Sendable {
        var slow = 0.0, breaks: String?, fails = false, films: URL?
        private(set) var stops = 0
        override func start(ours: [pid_t]) async throws {
            try await Task.sleep(nanoseconds: UInt64(slow * 1e9))
            if fails { throw Trouble("Not today.") }
            if let films { try FileManager.default.copyItem(at: films, to: folder.appendingPathComponent("screen.mov")) }
            watch.begin(Watch.now)
            if let breaks { await MainActor.run { broke?(breaks) } }
        }
        override func stop() async -> Source? {
            stops += 1
            try? await Task.sleep(nanoseconds: 200_000_000)
            return films == nil ? nil : Source(kind: "screen", name: "Recording", file: "screen.mov", length: 12, wide: 1280, high: 720)
        }
    }

    private func plain(_ red: Double, _ green: Double, _ blue: Double) -> CMSampleBuffer {
        var pixels: CVPixelBuffer?, about: CMVideoFormatDescription?, made: CMSampleBuffer?, time = CMSampleTimingInfo(duration: .invalid, presentationTimeStamp: .zero, decodeTimeStamp: .invalid)
        CVPixelBufferCreate(nil, 320, 180, kCVPixelFormatType_32BGRA, [kCVPixelBufferIOSurfacePropertiesKey: [:] as CFDictionary] as CFDictionary, &pixels)
        Painter.context.render(CIImage(color: CIColor(red: red, green: green, blue: blue)).cropped(to: CGRect(x: 0, y: 0, width: 320, height: 180)), to: pixels!)
        CMVideoFormatDescriptionCreateForImageBuffer(allocator: nil, imageBuffer: pixels!, formatDescriptionOut: &about)
        CMSampleBufferCreateReadyWithImageBuffer(allocator: nil, imageBuffer: pixels!, formatDescription: about!, sampleTiming: &time, sampleBufferOut: &made)
        return made!
    }

    func booth() async throws {
        // the sound stops coming for a second and a half, then comes twice: the file is as long as it took
        let voice: [String: Any] = [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 96000]
        try FileManager.default.createDirectory(at: room, withIntermediateDirectories: true)
        let url = room.appendingPathComponent("holes.mov"), tape = try Tape(url, .audio, voice)
        var late: Double?
        tape.began = { late = $0 }
        func give(_ at: Double) async { for _ in 0..<50 { if tape.add(beep(0.1, at), at: at) { return }; try? await Task.sleep(nanoseconds: 10_000_000) } }
        for n in 0..<10 { await give(0.3 + Double(n) / 10) }
        Checks.that(!tape.add(beep(0.1, 1.15), at: 1.15), "what was there already isn't written again")
        for n in 0..<10 { await give(2.8 + Double(n) / 10) }
        let side = await tape.finish(at: 3.8)
        Checks.near(late ?? -1, 0.3, "it tells how late it is"); Checks.near(side?.late ?? -1, 0.3, "in the end too")
        Checks.near(try await facts(url).sound, 3.5, "nothing is missing from its length", by: 0.06)
        let loud = await Peaks.read(url) ?? []
        Checks.that(loud.count > 320 && loud[50] > 0.2 && loud[170] < 0.01 && loud[300] > 0.2, "silence where nothing came, the voice after it at its time")
        // the screen stands still, then Pause, then something else is on it at once: that is in the video nowhere
        let still = Recorder(Ask(what: .screen(0), mic: nil, system: false, camera: nil, rate: 60), folder: room), now = Watch.now
        still.screen = try Tape(room.appendingPathComponent("still.mov"), .video, [AVVideoCodecKey: AVVideoCodecType.h264, AVVideoWidthKey: 320, AVVideoHeightKey: 180])
        if let at = still.take(plain(0, 1, 0), now - 3) { still.screen?.add(plain(0, 1, 0), at: at) }
        still.watch.pause(now - 0.1)
        Checks.that(still.take(plain(1, 0, 0), now - 0.05) == nil, "nothing is taken in a pause")
        still.hold()
        Checks.that((still.screen?.last ?? 0) > 2, "what stood still is written again")
        let calm = await still.stop()
        Checks.near(calm?.length ?? 0, 2.9, "until the pause", by: 0.05)
        for at in [0.5, 2.45, 2.55, 2.8] { let c = try await color(room.appendingPathComponent("still.mov"), at, 0.5, 0.5); Checks.that(c[1] > 180 && c[0] < 90, "only what was there before the pause, at \(at): \(c)") }

        // a long sound that is stopped ends at once
        var (hum, humAt) = try await self.project(["tone.wav"])
        hum.clips = (0..<150).map { _ in var one = Works.clip(hum.sources[0]); one.speed = 0.25; return one }
        let saves = Task { try await Export.run(hum, Stuff(humAt), Wish(kind: "sound"), into: self.room) { _ in } }
        try await Task.sleep(nanoseconds: 700_000_000)
        let asked = Date()
        saves.cancel()
        do { _ = try await saves.value; Checks.that(false, "it was saved before it could be stopped") } catch { Checks.that(error is CancellationError && Date().timeIntervalSince(asked) < 0.8, "stopped after \(Date().timeIntervalSince(asked)) s") }
        // the same when only silence is left to write
        var (rest, restAt) = try await self.project(["tone.wav"])
        rest.clips = (0..<900).map { n in var one = Works.clip(rest.sources[0]); if n > 0 { (one.speed, one.loud) = (0.25, 0) }; return one }
        let quiet = Task { try await Export.run(rest, Stuff(restAt), Wish(kind: "sound"), into: self.room) { _ in } }
        try await Task.sleep(nanoseconds: 1_500_000_000)
        let again = Date()
        quiet.cancel()
        do { _ = try await quiet.value; Checks.that(false, "it was saved before it could be stopped") } catch { Checks.that(error is CancellationError && Date().timeIntervalSince(again) < 0.8, "stopped in the silence after \(Date().timeIntervalSince(again)) s") }
        for folder in [humAt, restAt] { try FileManager.default.removeItem(at: folder) }

        let none = try Tape(room.appendingPathComponent("none.mov"), .audio, voice), nothing = await none.finish(at: 1)
        Checks.that(nothing == nil && !FileManager.default.fileExists(atPath: none.url.path), "no file without anything in it")

        // a disk that gets full: what is in the file counts
        let disk = Process(), image = room.appendingPathComponent("small.dmg"), mount = room.appendingPathComponent("small")
        func run(_ arguments: [String]) throws -> Int32 { let one = Process(); one.executableURL = URL(fileURLWithPath: "/usr/bin/hdiutil"); one.arguments = arguments; one.standardOutput = FileHandle.nullDevice; one.standardError = FileHandle.nullDevice; try one.run(); one.waitUntilExit(); return one.terminationStatus }
        _ = disk
        if try run(["create", "-size", "4m", "-fs", "HFS+", "-volname", "small", image.path]) == 0, try run(["attach", image.path, "-mountpoint", mount.path, "-nobrowse"]) == 0 {
            defer { _ = try? run(["detach", mount.path, "-force"]) }
            let full = try Tape(mount.appendingPathComponent("full.mov"), .audio, [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000, AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 32, AVLinearPCMIsFloatKey: true, AVLinearPCMIsNonInterleaved: false, AVLinearPCMIsBigEndianKey: false])
            var at = 0.0
            while full.trouble == nil, at < 60 { if full.add(beep(0.5, at), at: at) { at += 0.5 } else { try await Task.sleep(nanoseconds: 5_000_000) } }
            Checks.that(full.trouble != nil, "it notices that the disk is full")
            let left = await full.finish(at: at), isKept = FileManager.default.fileExists(atPath: full.url.path)
            try FileManager.default.removeItem(at: full.url)
            // the same while a video is saved: it ends, and says so
            let (made0, its) = try await self.project(["colors.mp4"])
            try FileManager.default.removeItem(at: its)
            var film = made0
            film.clips = (0..<4).map { _ in Works.clip(film.sources[0]) }
            var n = 0                                           // (nearly nothing is left)
            while ((try? FileManager.default.attributesOfFileSystem(forPath: mount.path))?[.systemFreeSize] as? Int ?? 0) > 500_000, n < 100 { try? Data(count: 100_000).write(to: mount.appendingPathComponent("much-\(n)")); n += 1 }
            let saving = Task { try await Export.run(film, Stuff(self.room), Wish(short: 1080, rate: 60, quality: "best", small: false), into: mount) { _ in } }
            let watch = Task { try await Task.sleep(nanoseconds: 90_000_000_000); saving.cancel(); Checks.that(false, "it hangs when the disk is full") }
            do { let made = try await saving.value; Checks.that(false, "saved on a full disk: \(made.path)") } catch { Checks.that(!(error is CancellationError), "it says why: \(error.localizedDescription)") }
            watch.cancel()
            Checks.that((left?.length ?? 0) > 3 && isKept, "what was written before is kept: \(left?.length ?? 0) s of \(at)")
        } else { print("(no small disk could be made)") }

        // the bar
        let studio = Studio(), booth = Booth(studio)
        studio.options = ["count": 0.0]
        studio.make()                                           // (without a window it ends itself, as it should)
        var stand: Stand?
        func ready(_ how: @escaping (Stand) -> Void) { booth.makes = { ask, folder in let made = Stand(ask, folder: folder); how(made); stand = made; return made } }
        func begin() { stand = nil; booth.open(video: true); (booth.what, booth.mic, booth.camera) = ("screen", "", ""); booth.go() }
        func folders() -> [String] { ((try? FileManager.default.contentsOfDirectory(atPath: Works.projects.path)) ?? []).filter { !$0.hasPrefix(".") } }
        guard NSScreen.main != nil else { return print("(no screen: the bar can't be checked)") }

        ready { $0.slow = 0.4 }                                 // Esc while macOS is still switching it on
        begin()
        await wait(5, "starting") { stand != nil }
        booth.close()
        Checks.that(booth.isOpen, "it waits until it can be switched off again")
        await wait(5, "gone") { !booth.isOpen }
        Checks.that(stand?.stops == 1 && folders().isEmpty, "switched off, and nothing is left: \(folders())")

        ready { $0.slow = 0.2; $0.fails = true }                // the same, when it can't begin at all
        begin()
        await wait(5, "starting") { stand != nil }
        booth.close()
        await wait(5, "gone") { !booth.isOpen }
        Checks.same(folders(), [], "nothing is left of that either")
        begin()
        await wait(5, "it says why") { booth.note == "Not today." }
        Checks.that(booth.isOpen && folders().isEmpty, "the bar is there again")
        booth.close()

        ready { $0.slow = 0.4 }                                 // the same keys once more, before it runs
        begin()
        await wait(5, "starting") { stand != nil }
        booth.open(video: true)
        await wait(5, "gone") { !booth.isOpen }
        Checks.same(folders(), [], "the shortcut stops it there too")

        ready { $0.films = self.film("screen.mp4") }            // Picture, and Esc at the end, don't end or lose it
        begin()
        await wait(5, "it runs") { booth.isRunning }
        booth.open(video: false)
        try await Task.sleep(nanoseconds: 500_000_000)
        Checks.that(booth.isRunning && booth.note.contains("Pictures"), "a picture waits: \(booth.note)")
        booth.stop()
        try await Task.sleep(nanoseconds: 60_000_000)
        booth.close()
        await wait(10, "it is there") { studio.editor != nil }
        Checks.that(!booth.isOpen && studio.editor?.project.sources.first?.kind == "screen" && folders().count == 1, "the recording opens")
        if let folder = studio.editor?.folder { Checks.that(!FileManager.default.fileExists(atPath: folder.appendingPathComponent("take.json").path) && FileManager.default.fileExists(atPath: folder.appendingPathComponent("project.json").path), "and is saved") }
        studio.home()
        await Studio.last?.value

        ready { $0.films = self.film("screen.mp4"); $0.breaks = "The screen went away." }        // it breaks before it runs
        begin()
        await wait(10, "it is there") { studio.editor != nil }
        Checks.that(studio.editor?.note?.words.contains("The screen went away.") == true, "it says why it ended: \(studio.editor?.note?.words ?? "")")
        studio.home()
        await Studio.last?.value
        Checks.that(!Booth.isFull(room), "this disk isn't full")
    }

    // --- people, words

    func voice() async throws {
        guard Hearing.can else { return print("(no words on this macOS)") }
        let (project, folder) = try await project(["voice.wav"]), e = Editor(project, folder: folder)
        await withCheckedContinuation { (done: CheckedContinuation<Void, Never>) in
            var told = false
            e.hear("en_US") { if !told { told = true; done.resume() } }
            Task { while e.isBusy { try? await Task.sleep(nanoseconds: 100_000_000) }; if !told { told = true; done.resume() } }
        }
        let words = e.project.words.values.first ?? [], text = words.map { $0.text.lowercased() }.joined(separator: " ")
        Checks.that(text.contains("filter") && text.contains("button"), "it heard: \(text)")
        Checks.that(zip(words, words.dropFirst()).allSatisfy { $0.from <= $1.from && $0.to <= $1.to + 0.01 }, "one word after the other")
        Checks.that(e.project.lines.show, "captions are on")
        Checks.that(Export.srt(e.project).contains("-->"), "and can be saved")
        e.close()
    }
}
