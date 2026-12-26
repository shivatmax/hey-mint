// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Photos and videos are packed tight already: no archive makes them much smaller. This makes lighter copies of them for the archive,
// with a little less detail. The files themselves are never touched.

import AVFoundation
import ImageIO

enum Lighter {
    static let photos: Set<String> = ["jpg", "jpeg", "heic", "heif"], videos: Set<String> = ["mov", "mp4", "m4v"]
    /// What doesn't shrink in an archive, whatever the archive.
    static let tight = photos.union(videos).union(["png", "gif", "webp", "mp3", "m4a", "aac", "flac", "mkv", "webm", "avi", "zip", "7z", "rar", "gz",
                                                   "bz2", "xz", "dmg", "docx", "xlsx", "pptx", "pages", "numbers", "key", "epub", "jar", "ipa", "apk"])
    static let edge = 2560, quality = 0.6

    static func can(_ name: String) -> Bool {
        let end = (name as NSString).pathExtension.lowercased()
        return photos.contains(end) || videos.contains(end)
    }

    /// The same items, with lighter copies (in `folder`) where that saves at least a tenth. -> and how many.
    static func items(_ items: [Item], in folder: String, moved: @escaping (Int64, String) -> Void) throws -> ([Item], Int) {
        var out = items, count = 0
        let room = Disk.free() - Disk.reserve()
        var used: Int64 = 0, full = false                    // (a copy that is being made counts as big as its original)
        let lock = NSLock(), work = OperationQueue()
        work.maxConcurrentOperationCount = min(4, max(1, ProcessInfo.processInfo.activeProcessorCount / 2))
        let chosen = items.indices.filter { items[$0].size > 100_000 && can(items[$0].name) }
        func one(_ at: Int) {
            let item = items[at], end = (item.name as NSString).pathExtension.lowercased(), copy = "\(folder)/\(at).\(end)"
            lock.lock()
            if used + item.size > room { full = true }
            let stop = full
            used += item.size
            lock.unlock()
            if stop { return }
            let made = autoreleasepool { photos.contains(end) ? photo(item.path, copy) : video(item.path, copy) }
            var facts = stat()
            lock.lock()
            used -= item.size
            if made, stat(copy, &facts) == 0, facts.st_size > 0, Int64(facts.st_size) < item.size / 10 * 9, Disk.kept(copy) {
                used += Int64(facts.st_size)
                facts.st_mode = item.facts.st_mode
                facts.st_mtimespec = item.facts.st_mtimespec
                facts.st_birthtimespec = item.facts.st_birthtimespec
                out[at] = Item(path: copy, name: item.name, facts: facts)
                count += 1
            } else { unlink(copy) }
            lock.unlock()
            moved(item.size, (item.name as NSString).lastPathComponent)
        }
        for at in chosen where !videos.contains((items[at].name as NSString).pathExtension.lowercased()) { work.addOperation { one(at) } }
        work.waitUntilAllOperationsAreFinished()
        for at in chosen where videos.contains((items[at].name as NSString).pathExtension.lowercased()) { one(at) }     // (one at a time: they use the whole encoder)
        if full { throw Failed("There isn't enough free space on this disk for lighter copies") }
        return (out, count)
    }

    private static func photo(_ path: String, _ copy: String) -> Bool {
        guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL, nil), CGImageSourceGetCount(source) == 1,
              let type = CGImageSourceGetType(source),
              let facts = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let out = CGImageDestinationCreateWithURL(URL(fileURLWithPath: copy) as CFURL, type, 1, nil) else { return false }
        var how: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: quality]
        if max(facts[kCGImagePropertyPixelWidth] as? Int ?? 0, facts[kCGImagePropertyPixelHeight] as? Int ?? 0) > edge {
            how[kCGImageDestinationImageMaxPixelSize] = edge
        }
        // Its camera, date and place, handed over by name: macOS 26 drops the camera from a copy that is made smaller.
        for part in [kCGImagePropertyTIFFDictionary, kCGImagePropertyExifDictionary, kCGImagePropertyGPSDictionary, kCGImagePropertyIPTCDictionary] {
            guard var said = facts[part] as? [CFString: Any] else { continue }
            said[kCGImagePropertyExifPixelXDimension] = nil                            // (the size is the copy's own)
            said[kCGImagePropertyExifPixelYDimension] = nil
            how[part] = said
        }
        CGImageDestinationAddImageFromSource(out, source, 0, how as CFDictionary)      // (its turn and colours come along)
        return CGImageDestinationFinalize(out)
    }

    private static func video(_ path: String, _ copy: String) -> Bool {
        let film = AVURLAsset(url: URL(fileURLWithPath: path))
        let types: [String: AVFileType] = ["mov": .mov, "mp4": .mp4, "m4v": .m4v]
        guard !film.hasProtectedContent, let track = film.tracks(withMediaType: .video).first, track.estimatedDataRate > 6_000_000,
              film.tracks(withMediaType: .audio).count < 2,
              let type = types[(path as NSString).pathExtension.lowercased()],
              let work = AVAssetExportSession(asset: film, presetName: AVAssetExportPresetHEVC1920x1080),
              work.supportedFileTypes.contains(type) else { return false }
        work.outputURL = URL(fileURLWithPath: copy)
        work.outputFileType = type
        work.shouldOptimizeForNetworkUse = true
        let done = DispatchSemaphore(value: 0)
        work.exportAsynchronously { done.signal() }
        done.wait()
        guard work.status == .completed else { return false }
        let made = AVURLAsset(url: URL(fileURLWithPath: copy))            // (cut short is not lighter)
        return abs(made.duration.seconds - film.duration.seconds) < 0.5
    }
}
