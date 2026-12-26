// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One open project: what is changed, undone, saved, played and made by itself. The views only show it and call it.

import AppKit
import AVFoundation
import SwiftUI

enum Pick: Equatable { case none, clip(String), zoom(String), mark(String), bubble, lines }

enum Tab: String, CaseIterable {
    case cut, look, zoom, hand, bubble, cutout, words, sound, add, tone
    var title: String { ["cut": "Cut", "look": "Frame", "zoom": "Zoom", "hand": "Pointer", "bubble": "Camera", "cutout": "Cut out", "words": "Words", "sound": "Sound", "add": "Add", "tone": "Colour"][rawValue]! }
    var symbol: String { ["cut": "scissors", "look": "photo.artframe", "zoom": "plus.magnifyingglass", "hand": "cursorarrow", "bubble": "person.crop.circle", "cutout": "person.and.background.dotted", "words": "captions.bubble", "sound": "waveform", "add": "character.textbox", "tone": "slider.horizontal.3"][rawValue]! }
}

/// The moment that is shown. Apart from the rest: it changes 60 times a second while it plays.
@MainActor
final class Playhead: ObservableObject { @Published var time = 0.0 }

@MainActor
final class Editor: ObservableObject {
    let folder: URL, stuff: Stuff, head = Playhead(), player = AVPlayer()
    @Published private(set) var project: Project
    @Published var pick = Pick.none { didSet { if pick != oldValue { show(pick) } } }
    @Published var tab = Tab.look
    @Published private(set) var plays = false
    @Published private(set) var job: (words: String, part: Double?)?
    @Published var note: (words: String, bad: Bool)?
    @Published var cropping: Int?                       // the footage being cropped
    @Published private(set) var picture: CGImage?       // a project that is a picture, or a frame while cropping
    @Published private(set) var canUndo = false
    @Published private(set) var canRedo = false
    @Published private(set) var films: [String: [CGImage]] = [:]           // small pictures along each footage
    var takesFiles = true                               // not while something lies over it
    @Published var typing = false                       // the text on the picture was double-clicked
    @Published var ripple = 0                           // something the timeline draws was read
    var remembers: ((Project) -> Void)?
    var short: CGFloat = 1080 { didSet { if abs(short - oldValue) > 60 { changedLook() } } }

    private var undos: [Project] = [], redos: [Project] = [], lastKey = "", lastAt = Date.distantPast
    private var live: Live?, movie: Movie?, building: Task<Void, Never>?, working: Task<Void, Never>?, saving: DispatchWorkItem?, noteEnd: DispatchWorkItem?
    private var watching: Any?, ended: NSObjectProtocol?, seeking = false, next: Double?, drawing = false, drawAgain = false
    private var movieKey = "", readers: [Task<Void, Never>] = [], closed = false, look = CGSize.zero
    private let easel = Cutter(Painter.context)
    static let silent = ProcessInfo.processInfo.environment["MINT_STUDIO_SILENT"] != nil

    init(_ project: Project, folder: URL) {
        (self.project, self.folder, stuff) = (project, folder, Stuff(folder))
        tab = project.isSound ? .sound : project.isPicture ? .look : .cut
        player.actionAtItemEnd = .pause
        player.isMuted = Self.silent
        watching = player.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 60), queue: .main) { [weak self] time in
            MainActor.assumeIsolated { if let self, self.plays { self.head.time = min(time.seconds, self.project.long) } }
        }
        ended = NotificationCenter.default.addObserver(forName: AVPlayerItem.didPlayToEndTimeNotification, object: nil, queue: .main) { [weak self] note in
            let item = note.object as? AVPlayerItem
            MainActor.assumeIsolated { if let self, item === self.player.currentItem { self.plays = false } }
        }
        read()
        rebuild()
    }

    func close() {
        guard !closed else { return }
        closed = true
        working?.cancel()
        building?.cancel()
        readers.forEach { $0.cancel() }
        if let watching { player.removeTimeObserver(watching) }
        if let ended { NotificationCenter.default.removeObserver(ended) }
        player.replaceCurrentItem(with: nil)
        save()
        Works.sweep(project, folder)
        let (project, stuff) = (project, stuff)
        Studio.last = Task { await Works.cover(project, stuff) }
    }

    var tabs: [Tab] {
        var out: [Tab] = project.isPicture ? [.look, .add, .cutout, .tone] : project.isSound ? [.cut, .sound, .words, .look, .add] : [.cut, .look, .zoom, .hand, .bubble, .words, .sound, .add, .cutout, .tone]
        if !project.hasPointer { out.removeAll { $0 == .hand } }
        if !project.hasCamera { out.removeAll { $0 == .bubble } }
        return out
    }

    // --- changes

    /// Everything that changes the project goes through here. Changes with the same `key` in a row are one step back.
    func change(_ key: String, _ how: (inout Project) -> Void) {
        var new = project
        how(&new)
        guard new != project else { return }
        if key != lastKey || Date().timeIntervalSince(lastAt) > 1.2 || key.isEmpty { undos.append(project); if undos.count > 120 { undos.removeFirst() } }
        (lastKey, lastAt) = (key, Date())
        redos = []
        set(new)
    }

    private func set(_ new: Project) {
        let old = project
        project = new
        (canUndo, canRedo) = (!undos.isEmpty, !redos.isEmpty)
        if old.sources.map(\.id) != new.sources.map(\.id) { read() }
        switch pick {
        case .clip(let id) where !new.clips.contains { $0.id == id }, .zoom(let id) where !new.zooms.contains { $0.id == id }, .mark(let id) where !new.marks.contains { $0.id == id }: pick = .none
        default: break
        }
        if head.time > new.long { head.time = max(0, new.long) }
        if Self.key(new, stuff) != movieKey { rebuild() } else { changedLook() }
        saving?.cancel()
        let job = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.save() } }
        saving = job
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.8, execute: job)
    }

    func undo() { guard cropping == nil, let last = undos.popLast() else { return }; redos.append(project); lastKey = ""; set(last) }
    func redo() { guard cropping == nil, let last = redos.popLast() else { return }; undos.append(project); lastKey = ""; set(last) }

    func save() {
        saving?.cancel()
        saving = nil
        do { try Works.save(project, in: folder) } catch { say("It couldn't be saved: \(error.localizedDescription)", bad: true) }
    }

    func say(_ words: String, bad: Bool = false) {
        note = (words, bad)
        noteEnd?.cancel()
        let job = DispatchWorkItem { [weak self] in MainActor.assumeIsolated { self?.note = nil } }
        noteEnd = job
        DispatchQueue.main.asyncAfter(deadline: .now() + (bad ? 8 : 3.5), execute: job)
    }

    // --- showing it

    /// What the movie is made of. The rest is only how a frame is drawn.
    private static func key(_ project: Project, _ stuff: Stuff) -> String {
        let files = project.sources.map { "\($0.id)\($0.file)\(Works.voice(project, $0, stuff)?.0.lastPathComponent ?? "")" }.joined()
        return files + project.clips.map { "\($0.source),\($0.from),\($0.to),\($0.speed),\($0.loud)" }.joined(separator: ";") + "\(project.sound)\(project.bubble.show)"
    }

    var size: CGSize { Plan.size(project, short: min(short, max(360, min(Plan.natural(project).width, Plan.natural(project).height) * 1.5)), most: 3000) }

    private func rebuild() {
        movieKey = Self.key(project, stuff)
        if project.isPicture || project.clips.isEmpty { player.replaceCurrentItem(with: nil); movie = nil; return draw() }
        building?.cancel()
        let (project, stuff, key) = (project, stuff, movieKey)
        building = Task { [weak self] in
            do {
                let made = try await Movie.make(project, stuff)
                guard let self, !Task.isCancelled, key == self.movieKey, !self.closed else { return }
                self.movie = made
                let live = Live(Scene(self.project, stuff, size: self.size)), item = AVPlayerItem(asset: made.asset), played = self.plays
                self.live = live
                self.look = self.size
                item.videoComposition = made.look(live, size: self.size, rate: 60)
                item.audioMix = made.mix
                item.audioTimePitchAlgorithm = .spectral
                self.player.replaceCurrentItem(with: item)
                self.picture = nil
                await self.player.seek(to: Movie.time(self.head.time), toleranceBefore: .zero, toleranceAfter: .zero)
                if played { self.player.play() }
            } catch is CancellationError {} catch { self?.say(error.localizedDescription, bad: true) }
        }
    }

    /// The same footage, drawn another way.
    private func changedLook() {
        guard !project.isPicture, let live, let movie, let item = player.currentItem else { return draw() }
        live.scene = Scene(project, stuff, size: size)
        if look != size { look = size; item.videoComposition = movie.look(live, size: size, rate: 60) }
        else if !plays { item.videoComposition = item.videoComposition?.mutableCopy() as? AVMutableVideoComposition }
    }

    /// Footage was read that the scene needs (where faces are, how loud it is).
    func refresh() { ripple += 1; changedLook() }

    private func draw() {
        guard project.isPicture || cropping != nil, !closed else { return }
        if drawing { drawAgain = true; return }
        drawing = true
        let (project, stuff, size, at, easel) = (cropping == nil ? project : bare, stuff, size, head.time, easel)
        Task.detached(priority: .userInitiated) { [weak self] in
            var made: CGImage?
            if project.isPicture { made = try? Export.shot(Scene(project, stuff, size: Plan.size(project, short: min(size.width, size.height))).draw(at, main: nil, cutter: easel), Plan.size(project, short: min(size.width, size.height))) }
            else { made = try? await Export.still(project, stuff, Plan.size(project, short: 900), at: 0) }
            await self?.drew(made)
        }
    }
    private func drew(_ made: CGImage?) {
        drawing = false
        if let made { picture = made }
        if drawAgain { drawAgain = false; draw() }
    }

    /// Only the footage that is cropped, all of it. (With its log: a window that changed its shape is where it is shown, too.)
    private var bare: Project {
        var out = Project()
        guard let n = cropping, project.sources.indices.contains(n) else { return out }
        var source = project.sources[n]
        source.crop = [0, 0, 1, 1]
        source.camera = nil
        (out.sources, out.hand.show, out.hand.keys) = ([source], false, false)
        let moment = project.spot(at: head.time).flatMap { project.clips[$0.clip].source == source.id ? $0.time : nil } ?? 0
        out.clips = [Clip(source: source.id, from: source.isPicture ? 0 : moment, to: source.isPicture ? 5 : moment + 1)]
        return out
    }

    func crop(_ on: Bool) {
        pause()
        if on {
            guard let spot = project.spot(at: head.time), let n = project.sources.firstIndex(where: { $0.id == project.clips[spot.clip].source }), project.sources[n].seen else { return }
            picture = nil
            cropping = n
            draw()
        } else {
            cropping = nil
            picture = nil
            if project.isPicture { draw() } else { changedLook() }
        }
    }

    // --- playing

    func toggle() { plays ? pause() : play() }
    func play() {
        guard player.currentItem != nil, cropping == nil else { return }
        if head.time >= project.long - 0.05 { go(0) }
        plays = true
        player.play()
    }
    func pause() { guard plays else { return }; plays = false; player.pause() }

    func go(_ time: Double) {
        let to = min(max(0, time), max(0, project.long - 0.001))
        head.time = to
        guard player.currentItem != nil else { return draw() }
        if seeking { next = to; return }
        seeking = true
        player.seek(to: Movie.time(to), toleranceBefore: .zero, toleranceAfter: .zero) { [weak self] _ in
            DispatchQueue.main.async { MainActor.assumeIsolated {
                guard let self else { return }
                self.seeking = false
                if let next = self.next { self.next = nil; self.go(next) }
            } }
        }
    }

    var scene: Scene { live.map(\.scene) ?? Scene(project, stuff, size: size) }

    private func show(_ pick: Pick) {
        switch pick {
        case .clip: if tab != .sound { tab = .cut }
        case .zoom: tab = .zoom
        case .mark: tab = .add
        case .bubble: tab = .bubble
        case .lines: tab = .words
        case .none: break
        }
    }

    // --- what is read from the footage, in the background

    private func read() {
        for source in project.sources where films[source.id] == nil {
            films[source.id] = []
            let stuff = stuff, folder = folder
            if let voice = Works.rawVoice(source, stuff) ?? source.system.map({ (stuff.url($0.file), $0.late) }) {
                readers.append(Task.detached(priority: .utility) { [weak self] in
                    let kept = folder.appendingPathComponent("loud-\(source.id).bin")
                    var peaks = (try? Data(contentsOf: kept)).map { data in data.withUnsafeBytes { Array($0.bindMemory(to: Float.self)) } } ?? []
                    if peaks.isEmpty {
                        let read = await Peaks.read(voice.0)
                        if Task.isCancelled { return }
                        guard let read else { stuff.set(peaks: [0], for: source.id); return }       // (its file isn't there now: next time)
                        peaks = Works.shifted(read, late: voice.1)
                        if peaks.isEmpty { peaks = [0] }                    // (it was read, and there is nothing in it)
                        try? peaks.withUnsafeBytes { Data($0) }.write(to: kept)
                    }
                    stuff.set(peaks: peaks, for: source.id)
                    await self?.refresh()
                })
            }
            if let system = source.system, Works.rawVoice(source, stuff) != nil {
                readers.append(Task.detached(priority: .utility) {
                    let peaks = Works.shifted(await Peaks.read(stuff.url(system.file)) ?? [], late: system.late)
                    if !Task.isCancelled { stuff.set(peaks: peaks.isEmpty ? [0] : peaks, for: source.id + Stuff.system) }
                })
            }
            if source.kind == "video" || source.kind == "screen" {
                readers.append(Task.detached(priority: .utility) { [weak self] in
                    let make = AVAssetImageGenerator(asset: AVURLAsset(url: stuff.url(source.file)))
                    make.maximumSize = CGSize(width: 200, height: 112)
                    make.appliesPreferredTrackTransform = true
                    (make.requestedTimeToleranceBefore, make.requestedTimeToleranceAfter) = (CMTime(seconds: 1, preferredTimescale: 600), CMTime(seconds: 1, preferredTimescale: 600))
                    let count = min(48, max(4, Int(source.length / 2)))
                    var out: [CGImage] = []
                    for n in 0..<count {
                        if Task.isCancelled { return }
                        if let made = try? await make.image(at: Movie.time((Double(n) + 0.5) * source.length / Double(count))).image { out.append(made) }
                        if out.count % 8 == 0 || n == count - 1 { let now = out; await MainActor.run { [weak self] in self?.films[source.id] = now } }
                    }
                })
            } else if source.isPicture, let small = Stuff.load(stuff.url(source.file), most: 200) { films[source.id] = [small] }
        }
    }

    // --- work that takes a while

    /// One thing at a time; it can be stopped. `then` is told on the main thread.
    func work<T: Sendable>(_ words: String, _ how: @escaping @Sendable (@escaping @Sendable (Double?) -> Void) async throws -> T, fails: (@MainActor (String) -> Void)? = nil, then: @escaping @MainActor (T) -> Void) {
        guard working == nil else { return say("One thing after the other: “\(job?.words ?? "")” isn't done yet.") }
        job = (words, nil)
        let task = Task { [weak self] in
            do {
                let made = try await how { part in DispatchQueue.main.async { MainActor.assumeIsolated { if let self, self.working != nil { self.job = (words, part) } } } }
                guard let self, !self.closed else { return }
                self.finished()
                then(made)
            } catch {
                self?.finished()
                if !(error is CancellationError), !Task.isCancelled, let self, !self.closed { if let fails { fails(error.localizedDescription) } else { self.say(error.localizedDescription, bad: true) } }
            }
        }
        working = task
    }
    private func finished() { working = nil; job = nil }
    func stopWork() { working?.cancel() }
    var isBusy: Bool { working != nil }

    // --- files

    func add(_ urls: [URL]) {
        work("Opening…", { _ in
            var out: [Source] = [], wrong: String?
            for url in urls { do { out.append(try await Works.take(url)) } catch { wrong = error.localizedDescription } }
            return (out, wrong)
        }) { [weak self] (found: ([Source], String?)) in
            guard let self else { return }
            if !found.0.isEmpty {
                // (are faces followed? Then in this one too)
                let films = self.project.sources.filter { $0.kind == "video" }, follows = Scene.fills(self.project) && films.contains { self.stuff.gaze($0.id) != nil } && found.0.contains { $0.kind == "video" }
                let look: @MainActor () -> Void = { [weak self] in if follows { self?.followFaces(quiet: true) } }
                self.change("") { project in
                    for source in found.0 { project.sources.append(source); project.clips.append(Works.clip(source)) }
                }
                self.pick = self.project.clips.last.map { .clip($0.id) } ?? .none
                let sound = self.project.sound
                if sound.clean || sound.even, found.0.contains(where: { $0.sounds }) { self.voice(then: look) } else { look() }
            }
            if let wrong = found.1 { self.say(wrong, bad: true) }
        }
    }

    // --- things it does by itself

    /// Zooms where clicks and typing were. For videos without a pointer: none, and it says so.
    @discardableResult
    func autoZoom(quiet: Bool = false) -> Int {
        var count = 0
        change("") { project in
            project.zooms.removeAll { $0.auto }
            for source in project.sources {
                guard let pointer = stuff.pointer(source) else { continue }
                let made = AutoZoom.zooms(pointer, source: source.id, length: source.length).filter { new in !project.zooms.contains { $0.source == source.id && $0.from < new.to && $0.to > new.from } }
                count += made.count
                project.zooms += made
            }
        }
        if !quiet { say(count == 0 ? "There were no clicks to zoom to" : count == 1 ? "Added one zoom" : "Added \(count) zooms") }
        return count
    }

    /// Where nobody speaks, and nothing is done on the screen.
    func pauses(_ project: Project, least: Double = 0.7) -> [(String, [Stretch])] {
        project.sources.compactMap { source in
            let peaks = stuff.peaks(source.id)
            var quiet = Pauses.find(peaks, least: least)
            if source.kind == "screen", let pointer = stuff.pointer(source) {
                let still = AutoZoom.still(pointer, length: source.length, least: least)
                quiet = source.mic == nil ? still.filter { $0.upperBound - $0.lowerBound > 2 } : Pauses.both(quiet, still, least: 0.35)
            }
            if source.system != nil, project.sound.system > 0 {
                quiet = Pauses.both(quiet, Pauses.silent(source.mic == nil ? peaks : stuff.peaks(source.id + Stuff.system), length: source.length, least: 0.35), least: 0.35)
            }
            return quiet.isEmpty ? nil : (source.id, quiet)
        }
    }

    @discardableResult
    func cutPauses(quiet: Bool = false) -> Double {
        let before = project.long, found = pauses(project)
        change("") { project in for (id, moments) in found { project.cut(moments, in: id) } }
        let less = before - project.long
        if !quiet { say(less < 0.1 ? "There are no pauses to cut" : "\(Clock.words(less, tenths: true)) of pauses cut") }
        return less
    }

    /// As soon as it is known how loud everything is.
    func whenHeard(_ then: @escaping @MainActor () -> Void) {
        let stuff = self.stuff                                               // (in small steps: an older Swift gives up on one long line)
        var ids: [String] = []
        for source in project.sources where Works.rawVoice(source, stuff) != nil { ids.append(source.id) }
        for source in project.sources where source.system != nil {
            ids.append(Works.rawVoice(source, stuff) != nil ? source.id + Stuff.system : source.id)
        }
        let wanted = ids
        guard wanted.contains(where: { stuff.peaks($0).isEmpty }) else { return then() }
        work("Listening…", { _ in for _ in 0..<1200 where wanted.contains(where: { stuff.peaks($0).isEmpty }) { try await Task.sleep(nanoseconds: 100_000_000) } }) { (_: Void) in then() }
    }

    func hurryPauses() {
        let before = project.long, found = pauses(project, least: 1.6)
        change("") { project in for (id, moments) in found { project.hurry(moments, in: id, speed: 4) } }
        say(before - project.long < 0.1 ? (project.clips.contains(where: \.isHurried) ? "All long pauses go by fast already" : "There are no long pauses") : "Pauses go by four times as fast: \(Clock.words(before - project.long, tenths: true)) less")
    }

    func cutFillers() {
        let before = project.long
        change("") { project in for (id, words) in project.words { project.cut(Hearing.fillers(words), in: id) } }
        say(before - project.long < 0.05 ? "There was no “um” to cut" : "Cut every “um”")
    }

    /// Everything before or after a moment goes.
    func cutAll(before: Bool) {
        let (at, long) = (head.time, project.long)
        guard before ? at > 0.001 : at < long - 0.001 else { return say(before ? "There is nothing before this" : "There is nothing after this") }
        change("") { $0.cut(before ? 0...at : at...long) }
        if project.long == long { return say("Something has to stay: first go to where it should \(before ? "begin" : "end")") }
        if before { go(0) }
    }

    /// The voice with less noise, or evenly loud. The copy is made once.
    func voice(clean: Bool? = nil, even: Bool? = nil, then: @escaping @MainActor () -> Void = {}) {
        var wanted = project.sound
        if let clean { wanted.clean = clean }
        if let even { wanted.even = even }
        let (stuff, folder) = (stuff, folder)
        guard project.sources.contains(where: { Works.rawVoice($0, stuff) != nil }) else {
            return say(project.sources.contains { $0.system != nil } ? "Only a voice can be cleaned, and no microphone was recorded" : "There is no sound in it to clean", bad: true)
        }
        let jobs = project.sources.compactMap { source -> (URL, URL)? in
            guard let raw = Works.rawVoice(source, stuff), let to = Works.cleaned(source, wanted, folder), !FileManager.default.fileExists(atPath: to.path) else { return nil }
            return (raw.0, to)
        }
        let use: @MainActor () -> Void = { [weak self] in
            guard let self else { return }
            self.change("") { ($0.sound.clean, $0.sound.even) = (wanted.clean, wanted.even) }
            if Self.key(self.project, self.stuff) != self.movieKey { self.rebuild() }       // (for footage that was added later)
            then()
        }
        guard !jobs.isEmpty else { return use() }
        let (isClean, isEven) = (wanted.clean, wanted.even)
        work(isClean ? "Cleaning the sound…" : "Evening out the sound…", { far in
            for (n, one) in jobs.enumerated() {
                let part = one.1.deletingLastPathComponent().appendingPathComponent("part-\(UUID().uuidString).wav")
                defer { try? FileManager.default.removeItem(at: part) }
                try await VoiceWork.make(one.0, to: part, clean: isClean, even: isEven) { far((Double(n) + $0) / Double(jobs.count)) }
                try? FileManager.default.removeItem(at: one.1)
                try FileManager.default.moveItem(at: part, to: one.1)
            }
        }) { (_: Void) in use() }
    }

    /// What is said becomes words: for captions, and to cut by.
    /// `fails`: what to do when there are none, instead of saying why.
    func hear(_ language: String?, show: Bool = true, fails: (@MainActor (String) -> Void)? = nil, then: @escaping @MainActor () -> Void = {}) {
        let (stuff, sources) = (stuff, project.sources), now = project
        let files = sources.compactMap { source in (Works.voice(now, source, stuff) ?? source.system.map { (stuff.url($0.file), $0.late) }).map { (source.id, $0.0, $0.1) } }
        let fails = fails ?? { [weak self] in self?.say($0, bad: true) }
        guard !files.isEmpty else { return fails("There is no sound to listen to") }
        work("Listening…", { far in
            var out: [String: [Word]] = [:], known = language
            if known == nil { known = await Hearing.usual() }
            for (n, file) in files.enumerated() {
                let words = try await Hearing.words(file.1, language: known ?? "en_US") { part in far(part.map { (Double(n) + $0) / Double(files.count) }) }
                out[file.0] = words.map { Word(from: $0.from + file.2, to: $0.to + file.2, text: $0.text) }
            }
            return out
        }, fails: fails) { [weak self] (found: [String: [Word]]) in
            guard let self else { return }
            guard found.values.contains(where: { !$0.isEmpty }) else { return fails("It didn't hear any words") }
            self.change("") { $0.words = found; if show { $0.lines.show = true } }
            then()
        }
    }

    /// Finds faces, so the picture can be cut to another shape around them.
    func followFaces(quiet: Bool = false) {
        let films = project.sources.filter { $0.kind == "video" }, stuff = stuff, sources = films.filter { stuff.gaze($0.id) == nil }
        let tell: @MainActor () -> Void = { [weak self] in if !quiet { self?.say(films.contains { stuff.gaze($0.id)?.isEmpty == false } ? "It follows the faces" : "There are no faces in it: the middle is shown") } }
        guard !films.isEmpty else { return say("Only faces in a video can be followed", bad: true) }
        guard !sources.isEmpty else { return tell() }
        work("Looking for faces…", { far in
            var wrong: String?                                  // (one that is away doesn't stop the others)
            for (n, source) in sources.enumerated() {
                do { stuff.set(gaze: try await Gaze.find(stuff.url(source.file), source) { far((Double(n) + $0) / Double(sources.count)) }, for: source.id) }
                catch { if error is CancellationError { throw error }; wrong = error.localizedDescription }
            }
            return wrong
        }) { [weak self] (wrong: String?) in self?.refresh(); if let wrong { self?.say(wrong, bad: true) } else { tell() } }
    }

    /// All of the usual, one after the other.
    func makeItGood(captions: Bool) {
        let zooms = project.hasPointer ? autoZoom(quiet: true) : 0
        var wrong = ""
        let finish: @MainActor () -> Void = { [weak self] in self?.whenHeard {
            guard let self else { return }
            let less = self.cutPauses(quiet: true)
            self.say([zooms > 0 ? "\(zooms) zoom\(zooms == 1 ? "" : "s")" : "", less > 0.1 ? "\(Clock.words(less, tenths: true)) of pauses cut" : "", self.project.sound.clean ? "clean sound" : "", self.project.lines.show ? "captions" : ""].filter { !$0.isEmpty }.joined(separator: ", ").capitalizedFirst + (zooms == 0 && less <= 0.1 && !self.project.sound.clean ? "It is good as it is" : "") + (wrong.isEmpty ? "" : ". No captions: \(wrong)"), bad: !wrong.isEmpty)
        } }
        guard project.sources.contains(where: { Works.rawVoice($0, stuff) != nil }) else { return finish() }
        voice(clean: true, even: true) { [weak self] in
            if captions, Hearing.can { self?.hear(nil, fails: { wrong = $0; finish() }) { finish() } } else { finish() }
        }
    }

    // --- one thing on the timeline

    var now: (source: String, time: Double)? { project.spot(at: head.time).map { (project.clips[$0.clip].source, $0.time) } }

    func addZoom(at time: Double? = nil) {
        let at = time ?? head.time
        guard !project.isPicture, let spot = project.spot(at: at), let source = project.source(project.clips[spot.clip].source), source.seen else { return }
        let end = source.isPicture ? 5 : source.length
        if let there = project.zooms.first(where: { $0.source == source.id && spot.time >= $0.from && spot.time < $0.to }) { pick = .zoom(there.id); return }
        let next = project.zooms.filter { $0.source == source.id && $0.from > spot.time }.map(\.from).min() ?? end
        var zoom = Zoom(source: source.id, from: spot.time, to: min(next, spot.time + 3, end), follow: source.pointer != nil)
        if zoom.to - zoom.from < 0.4 { zoom.from = max(0, zoom.to - 0.4) }
        if let way = stuff.way(source, smooth: project.hand.smooth), !way.isEmpty { let p = way.at(spot.time); (zoom.x, zoom.y) = (min(1, max(0, p.x)), min(1, max(0, p.y))) }
        change("") { $0.zooms.append(zoom) }
        pick = .zoom(zoom.id)
    }

    func addMark(_ kind: String, file: String = "") {
        guard let spot = project.spot(at: head.time), let source = project.source(project.clips[spot.clip].source) else { return }
        let end = source.isPicture ? 3600 : source.length
        var mark = Mark(source: source.id, kind: kind, from: source.isPicture ? 0 : spot.time, to: source.isPicture ? 3600 : min(end, spot.time + (kind == "hide" ? end : 3)), file: file)
        switch kind {
        case "arrow": (mark.x, mark.y, mark.w, mark.h, mark.color) = (0.42, 0.42, 0.16, -0.16, "#FF5A52")
        case "box": (mark.w, mark.h, mark.color) = (0.26, 0.2, "#FF5A52")
        case "light": (mark.w, mark.h) = (0.3, 0.24)
        case "hide": (mark.w, mark.h, mark.style, mark.color) = (0.24, 0.1, "blur", "#101314")
        case "image": (mark.w, mark.x, mark.y) = (0.2, 0.86, 0.14)
        default: (mark.y, mark.style) = (0.16, "card")
        }
        if mark.to - mark.from < 0.3 { mark.from = max(0, mark.to - 0.3) }
        change("") { $0.marks.append(mark) }
        pick = .mark(mark.id)
    }

    func split() {
        var made: Int?
        change("") { made = $0.split(at: head.time) }
        if let made { pick = .clip(project.clips[made].id) } else { say("There is nothing to split here") }
    }

    func delete() {
        switch pick {
        case .clip(let id):
            guard project.clips.count > 1, let n = project.clips.firstIndex(where: { $0.id == id }) else { return say("This is the only piece. Drag its ends to make it shorter.") }
            change("") { $0.remove(n) }
        case .zoom(let id): change("") { $0.zooms.removeAll { $0.id == id } }
        case .mark(let id): change("") { $0.marks.removeAll { $0.id == id } }
        case .bubble: change("") { $0.bubble.show = false }; pick = .none
        case .lines: change("") { $0.lines.show = false }; pick = .none
        case .none: break
        }
    }

    func binding<T>(_ path: WritableKeyPath<Project, T>, _ key: String) -> Binding<T> {
        Binding(get: { self.project[keyPath: path] }, set: { value in self.change(key) { $0[keyPath: path] = value } })
    }
}

extension String {
    var capitalizedFirst: String { prefix(1).uppercased() + dropFirst() }
}
