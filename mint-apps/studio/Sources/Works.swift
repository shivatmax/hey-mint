// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Projects on the disk, and files that come into them. They are in Movies ▸ Mint Studio, not in Mint's own folder: they stay when the
// app is removed. The user's files are never copied, changed or moved; what is recorded or made here is in the project's folder.

import AVFoundation
import ImageIO
import UniformTypeIdentifiers

enum Works {
    static let home: URL = ProcessInfo.processInfo.environment["MINT_STUDIO_HOME"].map { URL(fileURLWithPath: $0, isDirectory: true) }
        ?? FileManager.default.urls(for: .moviesDirectory, in: .userDomainMask)[0].appendingPathComponent("Mint Studio", isDirectory: true)
    static var projects: URL { home.appendingPathComponent("Projects", isDirectory: true) }

    struct Entry: Identifiable, Equatable {
        var folder: URL, name: String, changed: Date, long: Double, kind: String
        var id: String { folder.path }
        var picture: URL { folder.appendingPathComponent("cover.jpg") }
    }

    /// A new empty folder for a project.
    static func folder(_ name: String) throws -> URL {
        let stamp = DateFormatter()
        stamp.locale = Locale(identifier: "en_US_POSIX")
        stamp.dateFormat = "yyyy-MM-dd HH.mm.ss"
        let base = stamp.string(from: Date())
        try FileManager.default.createDirectory(at: projects, withIntermediateDirectories: true)
        for n in 1..<1000 {
            let made = projects.appendingPathComponent(n == 1 ? base : "\(base) \(n)", isDirectory: true)
            do { try FileManager.default.createDirectory(at: made, withIntermediateDirectories: false); return made }
            catch let error as CocoaError where error.code == .fileWriteFileExists { continue }
        }
        throw Trouble("A folder for it couldn't be made.")
    }

    static func save(_ project: Project, in folder: URL) throws { try Paper.write(project).write(to: folder.appendingPathComponent("project.json"), options: .atomic) }

    static func open(_ folder: URL) throws -> Project {
        guard let data = try? Data(contentsOf: folder.appendingPathComponent("project.json")) else { throw Trouble("This project can't be read.") }
        var project = try Paper.read(data)
        for n in project.sources.indices { project.sources[n] = found(project.sources[n], folder) }
        return project
    }

    /// A file of the user's may have been moved or renamed since.
    static func found(_ source: Source, _ folder: URL) -> Source {
        guard source.file.hasPrefix("/"), !FileManager.default.fileExists(atPath: source.file), let mark = source.mark else { return source }
        var stale = false, out = source
        if let url = try? URL(resolvingBookmarkData: mark, options: [.withoutUI, .withoutMounting], relativeTo: nil, bookmarkDataIsStale: &stale), FileManager.default.fileExists(atPath: url.path) { out.file = url.path }
        return out
    }

    /// All of them, the one last worked on first.
    static func all() -> [Entry] {
        let folders = (try? FileManager.default.contentsOfDirectory(at: projects, includingPropertiesForKeys: nil, options: .skipsHiddenFiles)) ?? []
        return folders.compactMap { folder in
            let file = folder.appendingPathComponent("project.json")
            guard let changed = (try? file.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate, let data = try? Data(contentsOf: file), let project = try? Paper.read(data), !project.clips.isEmpty else { return nil }
            return Entry(folder: folder, name: project.name, changed: changed, long: project.isPicture ? 0 : project.long, kind: project.isPicture ? "image" : project.isSound ? "sound" : project.sources.contains { $0.kind == "screen" } ? "screen" : "video")
        }.sorted { $0.changed > $1.changed }
    }

    /// Recordings that broke off (the Mac lost power, the program ended): what is there of them becomes a project.
    static func recover() async {
        let folders = (try? FileManager.default.contentsOfDirectory(at: projects, includingPropertiesForKeys: nil, options: .skipsHiddenFiles)) ?? []
        for folder in folders where !FileManager.default.fileExists(atPath: folder.appendingPathComponent("project.json").path) && !isBusy(folder) {
            let take = folder.appendingPathComponent("take.json")
            guard let data = try? Data(contentsOf: take), let about = try? JSONDecoder().decode(Source.self, from: data), FileManager.default.fileExists(atPath: folder.appendingPathComponent(about.file).path) else { continue }
            let late = (try? String(contentsOf: folder.appendingPathComponent(Log.file), encoding: .utf8)).map { Pointer($0).late } ?? [:]
            func side(_ name: String) async -> Side? {
                let url = folder.appendingPathComponent(name)
                guard FileManager.default.fileExists(atPath: url.path), let long = try? await AVURLAsset(url: url).load(.duration).seconds else { return nil }
                return long > 0.1 ? Side(file: name, late: late[name] ?? 0, length: long) : nil
            }
            var source = about
            guard let picture = await side(about.file) else {
                // (no picture can be read any more: at least what was said)
                guard let voice = await side("mic.mov"), voice.length > 1 else { continue }
                (source.kind, source.file, source.length, source.wide, source.high, source.pointer, source.sounds) = ("sound", "mic.mov", voice.length, 0, 0, nil, true)
                try? save(Studio.project([source], nil), in: folder)
                continue
            }
            (source.length, source.system, source.mic, source.camera) = (picture.length, await side("system.mov"), await side("mic.mov"), await side("camera.mov"))
            let project = Project(name: "Recovered recording", made: Date(), sources: [source], clips: [clip(source)])
            try? save(project, in: folder)
        }
    }
    /// Is in the folder of a recording that is going on.
    static let busy = ".recording"
    private static func isBusy(_ folder: URL) -> Bool {
        guard let words = try? String(contentsOf: folder.appendingPathComponent(busy), encoding: .utf8), let pid = pid_t(words), kill(pid, 0) == 0 else { return false }
        var path = [CChar](repeating: 0, count: 4096)
        return pid == getpid() || proc_pidpath(pid, &path, 4096) > 0 && String(cString: path).hasSuffix(ProcessInfo.processInfo.processName)
    }

    static func trash(_ folder: URL) throws {
        guard folder.deletingLastPathComponent().standardizedFileURL == projects.standardizedFileURL else { throw Trouble("That isn't a project.") }
        try FileManager.default.trashItem(at: folder, resultingItemURL: nil)
    }

    // --- files

    static let kinds: [UTType] = [.movie, .image, .audio]

    static func kind(_ url: URL) -> String? {
        guard let type = (try? url.resourceValues(forKeys: [.contentTypeKey]))?.contentType ?? UTType(filenameExtension: url.pathExtension) else { return nil }
        return type.conforms(to: .image) ? "image" : type.conforms(to: .audio) ? "sound" : type.conforms(to: .movie) || type.conforms(to: .audiovisualContent) ? "video" : nil
    }

    static func take(_ url: URL) async throws -> Source {
        let name = url.deletingPathExtension().lastPathComponent
        guard let kind = kind(url) else { throw Trouble("“\(url.lastPathComponent)” isn't a video, a picture or a sound.") }
        var out = Source(kind: kind, name: name, file: url.path)
        out.mark = try? url.bookmarkData(options: .minimalBookmark)
        if kind == "image" {
            guard let from = CGImageSourceCreateWithURL(url as CFURL, nil), let about = CGImageSourceCopyPropertiesAtIndex(from, 0, nil) as? [CFString: Any],
                  let w = about[kCGImagePropertyPixelWidth] as? Double, let h = about[kCGImagePropertyPixelHeight] as? Double, w > 0, h > 0 else { throw Trouble("“\(url.lastPathComponent)” can't be opened.") }
            let sideways = (about[kCGImagePropertyOrientation] as? Int ?? 1) >= 5, part = min(1, 8000 / max(w, h))
            (out.wide, out.high) = (((sideways ? h : w) * part).rounded(), ((sideways ? w : h) * part).rounded())
            return out
        }
        let asset = AVURLAsset(url: url, options: [AVURLAssetPreferPreciseDurationAndTimingKey: true])
        guard (try? await asset.load(.isReadable)) == true, let length = try? await asset.load(.duration).seconds, length.isFinite, length > 0 else {
            throw Trouble(kind == "video" ? "“\(url.lastPathComponent)” is a kind of video macOS can't open. Mint Video can turn it into one that works." : "“\(url.lastPathComponent)” can't be opened.")
        }
        out.length = length
        out.sounds = try await !heard(asset).isEmpty
        if let track = try await asset.loadTracks(withMediaType: .video).first {
            let (size, turn, rate, range) = try await track.load(.naturalSize, .preferredTransform, .nominalFrameRate, .timeRange)
            let upright = CGRect(origin: .zero, size: size).applying(turn)
            out.kind = "video"
            (out.wide, out.high) = (abs(upright.width).rounded(), abs(upright.height).rounded())
            out.turn = [turn.a, turn.b, turn.c, turn.d, 0, 0].map { Double($0) }
            out.rate = rate > 0 ? Double(rate) : 30
            out.length = min(length, max(0.05, range.end.seconds))
            guard out.wide >= 2, out.high >= 2 else { throw Trouble("“\(url.lastPathComponent)” has no picture.") }
        } else if out.sounds { out.kind = "sound" } else { throw Trouble("“\(url.lastPathComponent)” has nothing to see or hear.") }
        return out
    }

    static func clip(_ source: Source) -> Clip { Clip(source: source.id, from: 0, to: source.isPicture ? 5 : source.length) }

    // --- the voice

    /// The sound tracks a player plays: all that are switched on, or the first. (Others are the same in another language, or for special loudspeakers.)
    static func heard(_ asset: AVAsset) async throws -> [AVAssetTrack] {
        let all = try await asset.loadTracks(withMediaType: .audio)
        var on: [AVAssetTrack] = []
        for track in all where try await track.load(.isEnabled) { on.append(track) }
        return on.isEmpty ? Array(all.prefix(1)) : on
    }

    /// The file somebody speaks in, as it was recorded.
    static func rawVoice(_ source: Source, _ stuff: Stuff) -> (URL, Double)? {
        if let mic = source.mic { return (stuff.url(mic.file), mic.late) }
        return source.sounds ? (stuff.url(source.file), 0) : nil
    }

    static func cleaned(_ source: Source, _ sound: Sound, _ folder: URL) -> URL? {
        sound.clean || sound.even ? folder.appendingPathComponent("voice-\(source.id)-\(sound.clean ? "c" : "")\(sound.even ? "e" : "").wav") : nil
    }

    /// The one to use: the cleaned one when it is wanted and there.
    static func voice(_ project: Project, _ source: Source, _ stuff: Stuff) -> (URL, Double)? {
        guard let raw = rawVoice(source, stuff) else { return nil }
        if let better = cleaned(source, project.sound, stuff.folder), FileManager.default.fileExists(atPath: better.path) { return (better, raw.1) }
        return raw
    }

    /// Cleaned copies that no choice of now needs. (They are large, and made again in a moment.)
    static func sweep(_ project: Project, _ folder: URL) {
        let wanted = Set(project.sources.compactMap { cleaned($0, project.sound, folder)?.lastPathComponent })
        for file in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [] where (file.hasPrefix("voice-") && !wanted.contains(file)) || file.hasPrefix("raw-") || file.hasPrefix("part-") {
            try? FileManager.default.removeItem(at: folder.appendingPathComponent(file))
        }
    }

    /// The sound in the footage's own time: what is late is put where it belongs.
    static func shifted(_ peaks: [Float], late: Double) -> [Float] {
        let by = Int((late * Peaks.rate).rounded())
        return by > 0 ? [Float](repeating: 0, count: by) + peaks : by < 0 ? Array(peaks.dropFirst(-by)) : peaks
    }

    /// A small picture for the list of projects.
    static func cover(_ project: Project, _ stuff: Stuff) async {
        guard !project.clips.isEmpty, let made = try? await Export.still(project, stuff, Plan.size(project, short: 360, most: 900), at: project.long * 0.3) else { return }
        let to = stuff.folder.appendingPathComponent("cover.jpg")
        guard let file = CGImageDestinationCreateWithURL(to as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else { return }
        CGImageDestinationAddImage(file, made, [kCGImageDestinationLossyCompressionQuality: 0.8] as CFDictionary)
        CGImageDestinationFinalize(file)
    }
}
