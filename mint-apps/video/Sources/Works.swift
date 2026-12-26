// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The videos in the window, and the work on them: looking into each, making the new ones a few at a time, and saving them. The new video
// is made in a hidden folder beside its place and moved there when it is whole. Nothing is ever written over.

import AppKit

@MainActor
final class Item {
    enum State: Equatable { case looking, ready, waiting, working, done, failed }
    let path: String
    let bytes: Int64
    var films: [Film] = [], which = 0
    var plan: Plan?
    var name = ""                           // of the new file, without its ending
    var state = State.looking
    var far = Far(part: 0)
    var made: String?, size: Int64 = 0      // what came of it
    var wrong = "", log: [String] = []
    var picture: NSImage?, hasNoPicture = false
    var guess: Int64 = 0                    // how big it may become
    fileprivate var run: Run?, room: URL?, papers: URL?

    init(_ path: String) {
        self.path = path
        bytes = Videos.size(path)
    }
    var film: Film? { films.indices.contains(which) ? films[which] : nil }
    var title: String { (path as NSString).lastPathComponent }
    var isBusy: Bool { state == .waiting || state == .working }
    var isPaused: Bool { run?.paused ?? false }
}

@MainActor
final class Works {
    private(set) var items: [Item] = []
    private(set) var paused = false
    var settings = Settings()
    /// `nil`: the list itself changed.
    var changed: ((Item?) -> Void)?
    /// A video was looked into and has no settings yet.
    var needsPlan: ((Item) -> Void)?
    /// All that was asked for is done: how many, and how many of them went wrong.
    var finished: (([Item]) -> Void)?
    private var round: [Item] = [], awake: NSObjectProtocol?, looking: [Item] = []
    private var pids: URL { Engine.home.appendingPathComponent("running") }
    static let hidden = ".mint-video-"

    // --- in and out of the list

    func add(_ paths: [String]) {
        let have = Set(items.filter { $0.state != .done }.map(\.path)), new = paths.filter { !have.contains($0) }.map(Item.init)
        guard !new.isEmpty else { return }
        items += new
        looking += new
        changed?(nil)
        look()
    }

    func remove(_ item: Item) { remove([item]) }
    func remove(_ gone: [Item]) {
        let ids = Set(gone.map(ObjectIdentifier.init))
        gone.forEach(end)
        looking.removeAll { ids.contains(ObjectIdentifier($0)) }
        items.removeAll { ids.contains(ObjectIdentifier($0)) }
        round.removeAll { ids.contains(ObjectIdentifier($0)) }
        if working.isEmpty, waiting.isEmpty { paused = false }
        changed?(nil)
        next()
    }

    func move(_ item: Item, to place: Int) {
        guard let at = items.firstIndex(where: { $0 === item }) else { return }
        items.remove(at: at)
        items.insert(item, at: min(max(0, place > at ? place - 1 : place), items.count))
        changed?(nil)
    }

    // --- looking into them, two at a time

    private var eyes = 0
    private func look() {
        while eyes < 2, !looking.isEmpty {
            let item = looking.removeFirst()
            eyes += 1
            Works.look(into: item.path) { [weak self] found, log in
                guard let self else { return }
                self.eyes -= 1
                self.look()
                guard self.items.contains(where: { $0 === item }), item.state == .looking else { return }
                guard let found, !found.films.isEmpty else {
                    item.state = .failed
                    item.wrong = Works.why(log, item.path)
                    item.log = log
                    self.changed?(item)
                    return
                }
                (item.films, item.which, item.state) = (found.films, found.main, .ready)
                item.name = Works.named(item)
                self.needsPlan?(item)
                self.changed?(item)
            }
        }
    }

    @discardableResult
    static func look(into path: String, _ then: @escaping (Found?, [String]) -> Void) -> Run {
        var found: Found?
        let disc = Videos.isDisc(path) || (path as NSString).pathExtension.lowercased() == "iso"
        return Run(["--scan", "-t", "0", "--previews", "\(disc ? 4 : 10):0", "--min-duration", disc ? "10" : "0", "-i", path], block: { name, body in
            guard name == "JSON Title Set" else { return }
            var all = Found()
            for one in body["TitleList"] as? [[String: Any]] ?? [] { if let film = Film(one) { all.films.append(film) } }
            let main = body["MainFeature"] as? Int ?? 0, longest = all.films.indices.max { all.films[$0].seconds < all.films[$1].seconds } ?? 0
            all.main = all.films.firstIndex { $0.number == main } ?? longest
            found = all
        }, done: { _, log in then(found, log) })
    }

    static func named(_ item: Item) -> String {
        var name = Videos.isDisc(item.path) ? (item.path as NSString).lastPathComponent : ((item.path as NSString).lastPathComponent as NSString).deletingPathExtension
        if ["VIDEO_TS", "BDMV"].contains(name) { name = (((item.path as NSString).deletingLastPathComponent) as NSString).lastPathComponent }
        if item.films.count > 1, let film = item.film { name += " \(film.number)" }
        return clean(name)
    }

    /// A name a file can have, with room for an ending.
    static func clean(_ name: String) -> String {
        var out = name.replacingOccurrences(of: "/", with: "-").replacingOccurrences(of: ":", with: "-").components(separatedBy: .controlCharacters).joined()
            .trimmingCharacters(in: .whitespaces)
        while out.hasPrefix(".") { out.removeFirst() }
        while out.utf8.count > 220 { out.removeLast() }
        return out.isEmpty ? "Video" : out
    }

    // --- making them

    /// Everything that is ready, or just this one.
    func start(_ only: Item? = nil) {
        for item in items where item.state == .ready && item.plan != nil && (only == nil || item === only) {
            item.state = .waiting
            item.far = Far(part: 0)
            if !round.contains(where: { $0 === item }) { round.append(item) }
            changed?(item)
        }
        if paused { pause(false) }
        next()
    }

    /// One that is done or went wrong, once more.
    func again(_ item: Item) {
        guard item.state == .failed || item.state == .done else { return }
        if item.films.isEmpty {
            item.state = .looking
            looking.append(item)
            changed?(item)
            return look()
        }
        (item.state, item.made, item.wrong, item.log) = (.ready, nil, "", [])
        if item.plan == nil { needsPlan?(item) }                      // (the engine didn't answer the last time)
        changed?(item)
    }

    var working: [Item] { items.filter { $0.state == .working } }
    var waiting: [Item] { items.filter { $0.state == .waiting } }
    var ready: [Item] { items.filter { $0.state == .ready && $0.plan != nil } }

    lazy var many: () -> Int = { [unowned self] in max(1, Int(settings.choice("many")) ?? 1) }
    func next() {
        let most = many()
        while !paused, working.count < most, let item = waiting.first { begin(item) }
        let busy = !working.isEmpty
        if busy, awake == nil {
            awake = ProcessInfo.processInfo.beginActivity(options: [.userInitiatedAllowingIdleSystemSleep, .idleSystemSleepDisabled], reason: "Converting a video")
        } else if !busy, let was = awake {
            ProcessInfo.processInfo.endActivity(was)
            awake = nil
        }
        if !busy, waiting.isEmpty, !round.isEmpty {
            let all = round
            round = []
            if all.contains(where: { $0.state == .done || $0.state == .failed }) { finished?(all.filter { $0.state == .done || $0.state == .failed }) }
        }
        note()
    }

    /// How far all of it is.
    var far: Double {
        let all = round.isEmpty ? [] : round
        guard !all.isEmpty else { return 0 }
        let weights = all.map { item in max(1, item.film.map { item.plan?.length($0) ?? $0.seconds } ?? 1) }
        var sum = 0.0
        for (item, weight) in zip(all, weights) {
            switch item.state {
            case .done, .failed, .ready: sum += weight
            case .working: sum += weight * item.far.part
            default: break
            }
        }
        return sum / weights.reduce(0, +)
    }

    /// `again`: a tighter plan, because what came of the first was over the size it has to fit in, which is `first`'s.
    private func begin(_ item: Item, again: Plan? = nil, first: Plan? = nil, tries: Int = 0) {
        guard let film = item.film, let asked = first ?? item.plan else { return }
        let plan = again ?? asked
        item.state = .working
        item.far = Far(part: 0)
        changed?(item)
        let folder = place(item), ending = plan.recipe.home
        sweep(folder)
        let room = URL(fileURLWithPath: folder).appendingPathComponent(Works.hidden + UUID().uuidString.prefix(8))
        guard mkdir(room.path, 0o700) == 0 else { return over(item, wrong: "Nothing can be saved in “\((folder as NSString).lastPathComponent)”") }
        // (what the engine reads: in a place whose name has no comma, as its lists have commas)
        let papers = FileManager.default.temporaryDirectory.appendingPathComponent("mint-video-\(UUID().uuidString)")
        (item.room, item.papers) = (room, papers)
        try? FileManager.default.createDirectory(at: papers, withIntermediateDirectories: true)
        let out = room.appendingPathComponent("video.\(ending)")
        let words: [String]
        do { words = try plan.words(item.path, film, room: papers) } catch { return over(item, wrong: (error as? Failed)?.words ?? "It couldn't be started") }
        item.run = Run(words + ["-o", out.path], quiet: settings.on("quiet"), block: { [weak self] _, body in
            guard let far = Far(body) else { return }
            item.far = far
            self?.changed?(item)
        }, done: { [weak self] well, log in
            guard let self else { return }
            let size = Videos.size(out.path)
            guard well, size > 0 else { return self.over(item, wrong: Works.why(log, item.path, saving: folder), log: log) }
            // A file that has to fit in a size and is a little over: once more, a little smaller.
            if asked.send > 0, size > asked.send, tries < 3 {
                self.tidy(item)
                var tighter = plan
                tighter.send = Int64(Double(plan.send) * Double(asked.send) / Double(size) * 0.97)
                return self.begin(item, again: tighter, first: asked, tries: tries + 1)
            }
            if asked.send > 0, size > asked.send { return self.over(item, wrong: "It is too long for a file that small", log: log) }
            self.save(item, out, asked, in: folder, ending, log)
        })
        if paused { item.run?.pause(true) }
        note()
    }

    /// The old video, once the new one was looked at. (apart, so that the checks don't fill the user's Trash)
    lazy var throwsAway: () -> Bool = { [unowned self] in settings.on("trash") }
    var throwAway: (URL) -> Bool = { (try? FileManager.default.trashItem(at: $0, resultingItemURL: nil)) != nil }

    private func save(_ item: Item, _ out: URL, _ plan: Plan, in folder: String, _ ending: String, _ log: [String]) {
        guard let place = Works.put(out.path, in: folder, item.name, ending) else {
            return over(item, wrong: "Nothing can be saved in “\((folder as NSString).lastPathComponent)”", log: log)
        }
        (item.made, item.size) = (place, Videos.size(place))
        guard throwsAway(), let film = item.film, item.films.count == 1, !Videos.isDisc(item.path), !item.path.lowercased().hasSuffix(".iso"), plan.from == 0, plan.to == 0 else {
            return over(item, log: log)
        }
        // Only when the new one can be read, is as long as the old one, and has all of its sound tracks and subtitles. (Stop ends the look too.)
        tidy(item)
        item.run = Works.look(into: place) { [weak self] found, _ in
            guard let self else { return }
            let new = found?.films.first
            if new == nil || abs((new?.seconds ?? 0) - film.seconds) > 2 {
                item.wrong = "The old video is still there: the new one isn't as long"
            } else if let new, let lost = plan.lost(film, new) {
                item.wrong = "The old video is still there: it has \(lost) that the new one hasn't"
            } else if Videos.size(item.path) != item.bytes {
                item.wrong = "The old video is still there: it changed in the meantime"
            } else if !self.throwAway(URL(fileURLWithPath: item.path)) { item.wrong = "The old video is still there" } else { item.wrong = "" }
            self.over(item, log: log, kept: true)
        }
    }

    /// Moves it to its name, or the next one that is free. Never over another file.
    static func put(_ path: String, in folder: String, _ name: String, _ ending: String) -> String? {
        for n in 0..<1000 {
            let to = "\(folder)/\(name)\(n == 0 ? "" : n == 1 ? " (converted)" : " (converted \(n))").\(ending)"
            if renamex_np(path, to, UInt32(RENAME_EXCL)) == 0 { return to }
            if errno == ENOTSUP || errno == EINVAL {                      // (a disk that can't promise it: look first)
                var facts = stat()
                if lstat(to, &facts) == 0 { continue }
                return rename(path, to) == 0 ? to : nil
            }
            if errno != EEXIST { return nil }
        }
        return nil
    }

    private func over(_ item: Item, wrong: String? = nil, log: [String] = [], kept: Bool = false) {
        tidy(item)
        item.run = nil
        item.log = log
        if let wrong { item.wrong = wrong } else if !kept { item.wrong = "" }
        item.state = wrong == nil ? .done : .failed
        changed?(item)
        next()
    }

    private func tidy(_ item: Item) {
        for place in [item.room, item.papers] { if let place { try? FileManager.default.removeItem(at: place) } }
        (item.room, item.papers) = (nil, nil)
    }

    func pause(_ on: Bool) {
        paused = on
        for item in working { item.run?.pause(on); changed?(item) }
        if !on { next() }
    }

    /// Back to where it was before it was started.
    func stop(_ item: Item) {
        guard item.isBusy else { return }
        end(item)
        round.removeAll { $0 === item }
        if working.isEmpty, waiting.isEmpty { paused = false }
        changed?(item)
        next()
    }

    private func end(_ item: Item) {
        guard item.isBusy else { return }
        item.run?.cancel()
        item.run = nil
        tidy(item)
        item.state = .ready
    }

    func stopAll() {
        let all = waiting + working
        round = []
        paused = false
        all.forEach(end)
        changed?(nil)
        next()
    }

    /// Beside the video; in Movies when nothing can be saved there (a DVD, someone else's folder), or when the user likes that better.
    func place(_ item: Item) -> String {
        let files = FileManager.default, beside = (item.path as NSString).deletingLastPathComponent
        let choice = settings.choice("save")
        if choice != "downloads", choice != "movies", files.isWritableFile(atPath: beside) { return beside }
        return files.urls(for: choice == "downloads" ? .downloadsDirectory : .moviesDirectory, in: .userDomainMask)[0].path
    }

    /// Why it went wrong, in words.
    static func why(_ log: [String], _ path: String, saving folder: String? = nil) -> String {
        if !FileManager.default.fileExists(atPath: path) { return "The video isn't there any more" }
        if !FileManager.default.isReadableFile(atPath: path) { return "Mint may not read it" }
        if let folder, let free = try? URL(fileURLWithPath: folder).resourceValues(forKeys: [.volumeAvailableCapacityKey]).volumeAvailableCapacity, free < 200_000_000 {
            return "There isn't enough free space on this disk"
        }
        if folder != nil { return "The engine stopped before it was done" }
        if Videos.isDisc(path) || path.lowercased().hasSuffix(".iso") { return "It can't be read. Bought DVDs are often locked against copying" }
        return "No video could be read in it"
    }

    // --- after a crash

    /// Which engines are running, for the next start: if this app was ended the hard way, they would go on for nobody.
    private func note() {
        let all = items.compactMap { item in item.run.map { "\($0.pid) \(item.room?.path ?? "")" } }
        if all.isEmpty { try? FileManager.default.removeItem(at: pids) } else { try? all.joined(separator: "\n").write(to: pids, atomically: true, encoding: .utf8) }
    }

    func cleanUp() {
        for line in ((try? String(contentsOf: pids, encoding: .utf8)) ?? "").split(separator: "\n") {
            let parts = line.split(separator: " ", maxSplits: 1).map(String.init)
            guard let pid = Int32(parts[0]), pid > 1 else { continue }
            var place = [CChar](repeating: 0, count: 4096)
            if proc_pidpath(pid, &place, 4096) > 0, String(cString: place).hasSuffix("/HandBrakeCLI"), String(cString: place).contains("/engine-") { kill(pid, SIGKILL) }
            if parts.count > 1, (parts[1] as NSString).lastPathComponent.hasPrefix(Works.hidden) { try? FileManager.default.removeItem(atPath: parts[1]) }
        }
        try? FileManager.default.removeItem(at: pids)
        Engine.sweep()
    }

    /// Half made videos of a day ago.
    func sweep(_ folder: String) {
        let mine = Set(items.compactMap { $0.room?.lastPathComponent })
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? [] where name.hasPrefix(Works.hidden) && !mine.contains(name) {
            var facts = stat()
            if lstat(folder + "/" + name, &facts) == 0, time(nil) - facts.st_mtimespec.tv_sec > 86_400 { try? FileManager.default.removeItem(atPath: folder + "/" + name) }
        }
    }
}
