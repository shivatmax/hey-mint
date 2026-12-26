// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What there is to sketch on: what was copied, the newest screenshot, or a file. And what comes out: files, and the clipboard.

import AppKit
import ImageIO
import UniformTypeIdentifiers

/// A picture that was opened.
struct Picture {
    let image: CGImage
    /// Dots per inch: 144 on a Retina screen. Apps show a pasted picture as big as this says.
    var dots: CGFloat = 72
    /// It was so big that it was made smaller.
    var isSmaller = false

    static let most = 60_000_000

    static func open(_ source: CGImageSource) -> Picture? {
        guard CGImageSourceGetCount(source) > 0, let about = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any],
              let wide = about[kCGImagePropertyPixelWidth] as? Int, let high = about[kCGImagePropertyPixelHeight] as? Int, wide > 0, high > 0 else { return nil }
        let dots = about[kCGImagePropertyDPIWidth] as? CGFloat ?? 72, pixels = Double(wide) * Double(high)
        let part = pixels > Double(most) ? (Double(most) / pixels).squareRoot() : 1
        // (this way round, as a phone was held, is done too)
        let how: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceShouldCacheImmediately: true,
                                    kCGImageSourceThumbnailMaxPixelSize: Int((Double(max(wide, high)) * part).rounded(.up))]
        guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, how as CFDictionary) else { return nil }
        return Picture(image: image, dots: (36...1200).contains(dots) ? dots : 72, isSmaller: part < 1)
    }
    static func open(_ url: URL) -> Picture? { CGImageSourceCreateWithURL(url as CFURL, nil).flatMap(open) }
    static func open(_ data: Data) -> Picture? { CGImageSourceCreateWithData(data as CFData, nil).flatMap(open) }

    static func data(_ image: CGImage, dots: CGFloat, as type: UTType = .png) -> Data? {
        let out = NSMutableData()
        guard let writer = CGImageDestinationCreateWithData(out, type.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(writer, image, [kCGImagePropertyDPIWidth: dots, kCGImagePropertyDPIHeight: dots, kCGImageDestinationLossyCompressionQuality: 0.92] as CFDictionary)
        return CGImageDestinationFinalize(writer) ? out as Data : nil
    }
}

/// Something to sketch on, before it is opened.
struct Found {
    enum What { case picture(Data), file(URL) }
    let what: What
    /// The new file is called after it.
    let name: String
    /// The same thing has the same mark.
    let key: String

    static let pictures: Set<String> = ["png", "jpg", "jpeg", "heic", "heif", "tif", "tiff", "gif", "webp", "bmp", "avif"], videos: Set<String> = ["mov", "mp4", "m4v"]
    static func isVideo(_ url: URL) -> Bool { videos.contains(url.pathExtension.lowercased()) }
    static func can(_ url: URL) -> Bool { url.isFileURL && (isVideo(url) || pictures.contains(url.pathExtension.lowercased())) }

    init?(_ url: URL) {
        guard Found.can(url), let about = try? url.resourceValues(forKeys: [.isRegularFileKey, .contentModificationDateKey]), about.isRegularFile == true else { return nil }
        (what, name) = (.file(url), url.deletingPathExtension().lastPathComponent)
        key = "file \(url.path) \(about.contentModificationDate?.timeIntervalSince1970 ?? 0)"
    }
    init(_ data: Data, key: String) { (what, name, self.key) = (.picture(data), "Sketch \(Found.now())", key) }

    static func now(_ date: Date = Date()) -> String {
        let words = DateFormatter()
        words.locale = Locale(identifier: "en_US_POSIX")
        words.dateFormat = "yyyy-MM-dd 'at' HH.mm.ss"
        return words.string(from: date)
    }

    static let kinds = ["public.png", "public.tiff", "public.jpeg", "public.heic", "com.compuserve.gif", "org.webmproject.webp"].map { NSPasteboard.PasteboardType($0) }

    /// What was copied, if it is a picture or a video. A copied file comes first: with it, the picture may only be its icon.
    @MainActor static func copied(_ board: NSPasteboard = .general) -> Found? {
        let files = board.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
        if !files.isEmpty { return files.lazy.compactMap { Found($0) }.first }
        guard board.string(forType: .string) == nil || board.availableType(from: [.png]) != nil else { return nil }      // (words from a text app bring a picture of them)
        for kind in kinds { if let data = board.data(forType: kind) { return Found(data, key: "copy \(board.changeCount)") } }
        return nil
    }

    // --- screenshots

    static func folder() -> String {
        let desktop = NSHomeDirectory() + "/Desktop"
        guard let set = UserDefaults(suiteName: "com.apple.screencapture")?.string(forKey: "location") else { return desktop }
        var isFolder: ObjCBool = false
        let place = (set as NSString).expandingTildeInPath
        return FileManager.default.fileExists(atPath: place, isDirectory: &isFolder) && isFolder.boolValue ? place : desktop
    }

    /// The newest screenshots and screen recordings, and how many seconds old they are.
    static func shots(_ folder: String = folder(), most: Int = 5, within: Double = 7 * 86400) -> [(found: Found, age: Double)] {
        let keys: [URLResourceKey] = [.creationDateKey, .isRegularFileKey]
        let all = (try? FileManager.default.contentsOfDirectory(at: URL(fileURLWithPath: folder), includingPropertiesForKeys: keys, options: [.skipsHiddenFiles])) ?? []
        let dated = all.filter(can).compactMap { url -> (URL, Double)? in
            guard let born = (try? url.resourceValues(forKeys: Set(keys)))?.creationDate else { return nil }
            let age = Date().timeIntervalSince(born)
            return age < within ? (url, age) : nil
        }
        var out: [(found: Found, age: Double)] = []
        for (url, age) in dated.sorted(by: { $0.1 < $1.1 }) where isShot(url) {
            if let found = Found(url) { out.append((found, age)) }
            if out.count == most { break }
        }
        return out
    }

    /// macOS marks its own, whatever they are called in the user's language; other apps' go by their name.
    static func isShot(_ url: URL) -> Bool {
        if getxattr(url.path, "com.apple.metadata:kMDItemIsScreenCapture", nil, 0, 0, 0) > 0 { return true }
        return url.lastPathComponent.range(of: "^(Screenshot|Screen Shot|Screen Recording|CleanShot|Shottr|SCR-)", options: .regularExpression) != nil
    }

    /// Which one is meant, when nothing else was said: a screenshot that was just saved, then what was copied, then a screenshot of the last
    /// minutes. What was opened before (`seen`) is not meant again, unless there is nothing newer.
    static func meant(copied: Found?, shots: [(found: Found, age: Double)], seen: Set<String>) -> Found? {
        let fresh = shots.first.flatMap { !seen.contains($0.found.key) && $0.age < 600 ? $0 : nil }
        if let fresh, fresh.age < 60 { return fresh.found }
        if let copied, !seen.contains(copied.key) { return copied }
        return fresh?.found ?? copied
    }
}

enum Out {
    /// A name that nothing has yet.
    static func free(_ folder: URL, _ name: String, _ ending: String) -> URL {
        var n = 1
        while true {
            let url = folder.appendingPathComponent(n == 1 ? "\(name).\(ending)" : "\(name) \(n).\(ending)")
            if (try? FileManager.default.attributesOfItem(atPath: url.path)) == nil { return url }
            n += 1
        }
    }

    /// Sketching on a sketch doesn't make its name longer.
    static func name(_ old: String) -> String {
        if old.hasPrefix("Sketch ") { return old }
        let plain = old.replacingOccurrences(of: " sketch( [0-9]+)?$", with: "", options: .regularExpression)
        return String(plain.prefix(180)) + " sketch"
    }

    /// Never over another file.
    static func save(_ data: Data, _ folder: URL, _ name: String, _ ending: String) throws -> URL {
        for _ in 0..<50 {
            let url = free(folder, name, ending)
            do { try data.write(to: url, options: .withoutOverwriting) } catch CocoaError.fileWriteFileExists { continue }
            return url
        }
        throw CocoaError(.fileWriteUnknown)
    }
    /// What was made to be pasted or dragged stays two days: an app may still be fetching it.
    static func tidy(_ folder: URL, older: Double = 2 * 86400) {
        for url in (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.contentModificationDateKey])) ?? [] {
            let made = (try? url.resourceValues(forKeys: [.contentModificationDateKey]))?.contentModificationDate ?? .distantPast
            if Date().timeIntervalSince(made) > older { try? FileManager.default.removeItem(at: url) }
        }
    }

    // --- the clipboard

    @MainActor static func copy(_ image: CGImage, dots: CGFloat, to board: NSPasteboard = .general) -> Bool {
        guard let png = Picture.data(image, dots: dots) else { return false }
        let item = NSPasteboardItem()
        item.setData(png, forType: .png)
        if let tiff = NSBitmapImageRep(data: png)?.tiffRepresentation(using: .lzw, factor: 0) { item.setData(tiff, forType: .tiff) }    // (some apps only take this)
        board.clearContents()
        return board.writeObjects([item])
    }
    @MainActor static func copy(_ file: URL, to board: NSPasteboard = .general) -> Bool {
        board.clearContents()
        return board.writeObjects([file as NSURL])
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

    /// The files that are picked in it.
    static func selected(_ then: @escaping @MainActor ([String]) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            let ask = Process(), out = Pipe()
            ask.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
            ask.arguments = ["-e", script]
            ask.standardOutput = out
            ask.standardError = FileHandle.nullDevice
            ask.standardInput = FileHandle.nullDevice
            var said = Data()
            if (try? ask.run()) != nil {
                DispatchQueue.global().asyncAfter(deadline: .now() + 60) { if ask.isRunning { ask.terminate() } }     // (the first time macOS asks the user)
                said = out.fileHandleForReading.readDataToEndOfFile()
                ask.waitUntilExit()
            }
            let files = String(decoding: said, as: UTF8.self).split(separator: "\0").filter { $0 != "\n" }.map(String.init)
            DispatchQueue.main.async { MainActor.assumeIsolated { then(files) } }
        }
    }
}
