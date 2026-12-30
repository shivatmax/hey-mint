// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Mint Compress: files into a small archive, and archives back into files.

import AppKit

@MainActor
final class Compress: MintApp {
    private var mint: Mint?
    private var settings = Settings()
    private lazy var panel = Panel()
    private var job: Job?
    private var files: [String] = []         // what the panel is about
    private var asking = 0                   // Finder's answer or a count that comes too late is not used

    func start(_ mint: Mint) {
        self.mint = mint
        settings = mint.settings
    }

    func changed(_ settings: Settings) { self.settings = settings }

    func run(_ command: String, keys: String) {
        if job != nil || panel.asks { panel.present(keys: true); return }  // one thing at a time: this is how far it is, or what it needs
        if command == "window" { choose([]); return }
        if panel.isVisible, panel.waits, !keys.isEmpty { panel.close(); return }
        asking += 1
        let now = asking
        Finder.selected { [weak self] files, refused in
            guard let self, self.asking == now, self.job == nil else { return }
            if refused {
                self.panel.sorry("Mint can't see what you picked", "Allow it in System Settings ▸ Privacy & Security ▸ Automation ▸ Mint ▸ Finder. "
                                 + "Or drop the files on this window.")
                self.panel.onFiles = { [weak self] in self?.choose($0) }
            } else if command == "now", !files.isEmpty, Unpack.archives(files) == nil {
                self.files = files
                self.pack(Choice(name: Compress.name(files), kind: Kind(rawValue: self.settings.choice("kind")) ?? .zip))
            } else { self.choose(files) }
        }
    }

    /// Dragged to the notch.
    func open(_ files: [URL], as key: String) {
        if job != nil || panel.asks { return panel.busy() }
        let paths = files.map(\.path)
        if key == "unpack", Unpack.archives(paths) == nil {
            return panel.sorry("That didn't work", "The first part of it is missing. All parts have to be in one folder.")
        }
        choose(paths, packs: key == "pack")
    }

    func stop() { job?.cancel() }

    // --- into an archive

    /// `packs`: they were let go on "Compress", so archives among them are packed, too, and not opened.
    private func choose(_ files: [String], packs: Bool = false) {
        guard job == nil else { return }
        asking += 1
        self.files = files
        if files.isEmpty {
            panel.drop()
            panel.onFiles = { [weak self] in self?.choose($0) }
            return
        }
        if !packs, let archives = Unpack.archives(files) { return open(archives) }
        let clean = settings.on("clean"), now = asking
        panel.choose(Choice(name: Compress.name(files), kind: Kind(rawValue: settings.choice("kind")) ?? .zip), more: settings.on("more"), files: files)
        panel.onFiles = { [weak self] in self?.choose($0) }
        panel.onGo = { [weak self] in self?.pack($0) }
        DispatchQueue.global(qos: .userInitiated).async {
            var items: [Item] = [], wrong: String?
            do { items = try Pack.items(files, clean: clean) } catch { wrong = (error as? Failed)?.words }
            let facts = Facts(count: items.filter { !$0.folder }.count, bytes: items.reduce(0) { $0 + $1.size },
                              media: items.filter { Lighter.can($0.name) }.count,
                              tight: items.filter { Lighter.tight.contains(($0.name as NSString).pathExtension.lowercased()) }.reduce(0) { $0 + $1.size }, wrong: wrong)
            DispatchQueue.main.async { MainActor.assumeIsolated { if self.asking == now, self.job == nil { self.panel.facts(facts) } } }
        }
    }

    /// One thing gives the archive its name; several do not.
    static func name(_ files: [String]) -> String {
        files.count == 1 ? Pack.fit((files[0] as NSString).lastPathComponent) : "Archive"
    }

    private func pack(_ choice: Choice) {
        let trash = settings.on("trash_files"), files = files
        var order = Order(act: "pack", files: files, name: choice.name, kind: choice.kind.rawValue, password: choice.kind == .zip ? choice.password : "",
                          each: choice.each, lighter: choice.lighter, clean: settings.on("clean"), check: trash)
        order.folder = place(files[0], outside: files)
        begin(order, "Packing \(choice.name)…", asked: true) { [weak self] done in
            guard let self else { return }
            let made = done["done"] as? [String] ?? []
            let before = done["before"] as? Int64 ?? 0, after = done["after"] as? Int64 ?? 0, light = done["lighter"] as? Int ?? 0
            // Only what is in the archive, all of it and as it was, may go.
            var stays = ""
            if trash {
                if light > 0 { stays = "Your files are still there: the archive has lighter copies" }
                else if done["forks"] as? Int ?? 0 > 0 { stays = "Your files are still there: some have a part that only a Mac can keep" }
                else if done["changed"] as? Bool ?? true { stays = "Your files are still there: something changed while they were packed" }
                else if !self.trash(files) { stays = "Not all of your files could be put in the Trash" }
            }
            self.finished(made, Compress.saved(before, after) + (light > 0 ? ". \(light) \(light == 1 ? "photo or video" : "photos and videos") lighter" : "")
                          + (made.count > 1 ? ". In \(made.count) parts: open the first one" : "") + (stays.isEmpty ? "" : ". " + stays), stays: !stays.isEmpty)
        }
    }

    static func saved(_ before: Int64, _ after: Int64) -> String {
        let size = { (n: Int64) in ByteCountFormatter.string(fromByteCount: n, countStyle: .file) }
        let less = before > 0 ? Int(((1 - Double(after) / Double(before)) * 100).rounded()) : 0
        return less > 0 ? "\(size(before)) is now \(size(after)): \(less)% smaller" : "\(size(after)). It was packed tight already"
    }

    // --- out of one

    private struct Opened { var made: [String] = [], missed: [(String, String)] = [], short: [String] = [], left: [String] = [], stuck: [String] = [] }

    private func open(_ archives: [String], password: String = "", so far: Opened = Opened(), asked: Bool = true) {
        guard let path = archives.first else { return opened(far) }
        let name = (path as NSString).lastPathComponent, rest = Array(archives.dropFirst())
        let order = Order(act: "open", files: [path], folder: place(path), password: password, clean: settings.on("clean"))
        begin(order, "Opening \(name)…", asked: asked, failed: { [weak self] words, locked in
            guard let self else { return false }
            var next = far
            next.missed.append((name, words))
            if locked {
                let skip = rest.isEmpty ? nil : { self.open(rest, so: next) }
                // Closing it ends the rest too, and what is open already is still told.
                let end = { far.made.isEmpty ? self.panel.close() : self.opened(Opened(made: far.made, missed: next.missed + rest.map { (($0 as NSString).lastPathComponent, "Not tried") },
                                                                                             short: far.short, left: far.left, stuck: far.stuck)) }
                self.panel.ask(name, password.isEmpty ? "It has a password" : words, skip: skip, end: end) { self.open(archives, password: $0, so: far) }
            } else { self.open(rest, so: next, asked: false) }           // (one that is broken doesn't stop the others)
            return true
        }) { [weak self] done in
            guard let self else { return }
            var next = far
            next.made += done["done"] as? [String] ?? []
            let short = done["short"] as? Bool ?? false, left = done["left"] as? Int ?? 0 > 0
            if short { next.short.append(name) }
            if left { next.left.append(name) }
            if self.settings.on("trash_archives"), short || left || !self.trash(Unpack.parts(path)) { next.stuck.append(name) }
            self.open(rest, so: next, asked: false)
        }
    }

    private func opened(_ all: Opened) {
        let missed = all.missed.map { "“\($0.0)”: \($0.1)" }
        if all.made.isEmpty { return panel.sorry("That didn't work", Compress.some(missed).joined(separator: ".\n") + ".") }
        let words = all.made.count == 1 ? "Opened" : "\(all.made.count) archives opened"
        func note(_ names: [String], _ one: String, _ many: String) -> [String] {
            let shown = names.prefix(3).map { "“\($0)”" }.joined(separator: ", ") + (names.count > 3 ? " and \(names.count - 3) more" : "")
            return names.isEmpty ? [] : ["\(shown) \(names.count == 1 ? one : many)"]
        }
        let notes = note(all.short, "seems to stop early, so something may be missing", "seem to stop early, so something may be missing")
            + note(all.left, "has something in it that a Mac can't keep", "have something in them that a Mac can't keep")
            + note(all.stuck, "is not in the Trash", "are not in the Trash")
        let more = notes + (missed.isEmpty ? [] : ["\(missed.count) couldn't be opened"]) + Compress.some(missed)     // (the notes are never left out)
        finished(all.made, ([words] + more).joined(separator: ".\n") + (more.isEmpty ? "" : "."), stays: !more.isEmpty)
    }

    /// A few lines, and how many more there are.
    private static func some(_ lines: [String]) -> [String] { lines.count > 4 ? Array(lines.prefix(3)) + ["And \(lines.count - 3) more"] : lines }

    // --- both

    /// Beside the files, or in Downloads; also when beside them nothing can be saved (a disk image, someone else's folder). Never inside a
    /// folder that is being packed: it would go to the Trash with it.
    private func place(_ path: String, outside picked: [String] = []) -> String {
        let downloads = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask)[0].path
        let beside = Pack.outside((path as NSString).deletingLastPathComponent, picked)
        return settings.choice("save") != "downloads" && FileManager.default.isWritableFile(atPath: beside) ? beside : Pack.outside(downloads, picked)
    }

    private func begin(_ order: Order, _ title: String, asked: Bool, failed: ((String, Bool) -> Bool)? = nil, _ done: @escaping ([String: Any]) -> Void) {
        asking += 1
        panel.working(title, asked: asked) { [weak self] in
            self?.job?.cancel()
            self?.job = nil
            self?.panel.close()
        }
        let over: ([String: Any]) -> Void = { [weak self] message in
            guard let self else { return }
            self.job = nil
            if message["done"] != nil { return done(message) }
            let words = message["error"] as? String ?? "It stopped before it was done"
            if failed?(words, message["password"] as? Bool ?? false) != true { self.panel.sorry("That didn't work", words + ".") }
        }
        job = Job(order, part: { [weak self] part, name in self?.panel.part(part, name) }, done: over)
        if job?.started != true { over(["error": "Nothing can be saved in “\((order.folder as NSString).lastPathComponent)”"]) }
    }

    private func finished(_ made: [String], _ words: String, stays: Bool) {
        let urls = made.map { URL(fileURLWithPath: $0) }
        panel.done(made.count == 1 ? urls[0].lastPathComponent : made.first.map { ($0 as NSString).lastPathComponent } ?? "Done", words, stays: stays) {
            NSWorkspace.shared.activateFileViewerSelecting(urls)
        }
        if settings.on("show") { NSWorkspace.shared.activateFileViewerSelecting(urls) }
    }

    /// -> did all of it go there?
    private func trash(_ paths: [String]) -> Bool {
        paths.filter { path in !paths.contains { path.hasPrefix($0 + "/") } }        // (what is in a picked folder goes with it)
            .reduce(true) { all, path in (try? FileManager.default.trashItem(at: URL(fileURLWithPath: path), resultingItemURL: nil)) != nil && all }
    }
}

struct Choice {
    var name: String, kind: Kind
    var password = "", each: Int64 = 0, lighter = false
}

struct Facts { let count: Int, bytes: Int64, media: Int, tight: Int64, wrong: String? }

/// One run of the worker (Worker.swift).
@MainActor
final class Job {
    private let process = Process(), input = Pipe(), output = Pipe()
    private(set) var started = false
    private var over = false, last: [String: Any] = [:]

    init(_ order: Order, part: @escaping (Double, String) -> Void, done: @escaping ([String: Any]) -> Void) {
        var order = order
        Job.sweep(order.folder)
        order.work = "\(order.folder)/.mint-compress-\(UUID().uuidString.prefix(8))"
        guard mkdir(order.work, 0o700) == 0, let me = Bundle.main.executableURL, var line = try? JSONEncoder().encode(order) else { return }
        let work = order.work
        line.append(0x0A)
        process.executableURL = me
        process.arguments = ["--job"]
        process.standardInput = input
        process.standardOutput = output
        process.standardError = FileHandle.nullDevice
        process.qualityOfService = .userInitiated
        do { try process.run() } catch { rmdir(work); return }
        started = true
        let reader = output.fileHandleForReading, process = process
        Thread.detachNewThread {
            var rest = Data()
            while case let piece = reader.availableData, !piece.isEmpty {
                rest.append(piece)
                while let cut = rest.firstIndex(of: 0x0A) {
                    let line = rest[rest.startIndex..<cut]
                    rest = Data(rest[(cut + 1)...])
                    guard let message = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { continue }
                    DispatchQueue.main.async { MainActor.assumeIsolated {
                        guard !self.over else { return }
                        if let now = message["part"] as? Double { part(now, message["name"] as? String ?? "") } else { self.last = message }
                    } }
                }
            }
            process.waitUntilExit()
            DispatchQueue.main.async { MainActor.assumeIsolated {
                try? FileManager.default.removeItem(atPath: work)            // (it does so itself, unless it crashed)
                guard !self.over else { return }
                self.over = true
                try? self.input.fileHandleForWriting.close()
                done(self.last)
            } }
        }
        try? input.fileHandleForWriting.write(contentsOf: line)
    }

    func cancel() {
        guard !over else { return }
        over = true
        try? input.fileHandleForWriting.close()
    }

    /// What a crash or a power cut left behind.
    private static func sweep(_ folder: String) {
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? [] where name.hasPrefix(".mint-compress-") {
            var facts = stat()
            if lstat(folder + "/" + name, &facts) == 0, time(nil) - facts.st_mtimespec.tv_sec > 86_400 { try? FileManager.default.removeItem(atPath: folder + "/" + name) }
        }
    }
}

enum Finder {
    private static let script = """
    tell application "Finder"
    set out to ""
    repeat with i in (get selection)
    set out to out & POSIX path of (i as alias) & (ASCII character 0)
    end repeat
    return out
    end tell
    """

    /// The files selected in Finder. `refused`: Mint may not ask it.
    static func selected(_ then: @escaping @MainActor ([String], Bool) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let ask = Process(), out = Pipe(), wrong = Pipe()
            ask.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
            ask.arguments = ["-e", script]
            ask.standardOutput = out
            ask.standardError = wrong
            ask.standardInput = FileHandle.nullDevice
            var said = Data(), sorry = Data()
            if (try? ask.run()) != nil {
                DispatchQueue.global().asyncAfter(deadline: .now() + 60) { if ask.isRunning { ask.terminate() } }     // (the first time macOS asks the user)
                said = out.fileHandleForReading.readDataToEndOfFile()
                sorry = wrong.fileHandleForReading.readDataToEndOfFile()
                ask.waitUntilExit()
            }
            let text = String(decoding: said, as: UTF8.self)
            var files: [String] = []                            // (one long line of this was too much for older Swift compilers)
            for part in text.split(separator: "\0") where part != "\n" {
                files.append(part.count > 1 && part.hasSuffix("/") ? String(part.dropLast()) : String(part))
            }
            let refused = String(decoding: sorry, as: UTF8.self).contains("-1743")
            DispatchQueue.main.async { MainActor.assumeIsolated { then(files, refused) } }
        }
    }
}
