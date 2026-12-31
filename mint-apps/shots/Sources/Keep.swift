// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Where a picture goes: a file as macOS makes them, and the clipboard.

import AppKit
import UniformTypeIdentifiers

enum Keep {
    /// The folder macOS saves screenshots to, unless the user chose another one there.
    static func folder(_ theirs: String? = UserDefaults(suiteName: "com.apple.screencapture")?.string(forKey: "location")) -> URL {
        let desktop = FileManager.default.urls(for: .desktopDirectory, in: .userDomainMask).first ?? URL(fileURLWithPath: NSHomeDirectory() + "/Desktop")
        guard let theirs, !theirs.isEmpty else { return desktop }
        var isFolder: ObjCBool = false
        let path = (theirs as NSString).expandingTildeInPath
        return FileManager.default.fileExists(atPath: path, isDirectory: &isFolder) && isFolder.boolValue ? URL(fileURLWithPath: path) : desktop
    }

    static func name(_ kind: String = "Screenshot", at date: Date = Date(), zone: TimeZone = .current) -> String {
        let format = DateFormatter()
        (format.locale, format.calendar, format.timeZone) = (Locale(identifier: "en_US_POSIX"), Calendar(identifier: .gregorian), zone)
        format.dateFormat = "yyyy-MM-dd 'at' HH.mm.ss"
        return "\(kind) \(format.string(from: date))"
    }

    /// A name that nothing has yet.
    static func free(_ name: String, _ ending: String, in folder: URL) -> URL {
        var url = folder.appendingPathComponent("\(name).\(ending)"), n = 2
        while (try? url.checkResourceIsReachable()) == true { url = folder.appendingPathComponent("\(name) \(n).\(ending)"); n += 1 }
        return url
    }

    /// The picture as a PNG that knows how fine it is, so that it is as big elsewhere as it was on the screen.
    static func png(_ image: CGImage, unit: CGFloat) -> Data? {
        autoreleasepool {
            let out = NSMutableData()
            guard let to = CGImageDestinationCreateWithData(out, UTType.png.identifier as CFString, 1, nil) else { return nil }
            CGImageDestinationAddImage(to, image, [kCGImagePropertyDPIWidth: 72 * unit, kCGImagePropertyDPIHeight: 72 * unit] as CFDictionary)
            return CGImageDestinationFinalize(to) ? out as Data : nil
        }
    }

    /// The picture as it is, without making it small: quick, for when there is no time.
    static func raw(_ image: CGImage, to url: URL) -> Bool {
        guard let to = CGImageDestinationCreateWithURL(url as CFURL, UTType.tiff.identifier as CFString, 1, nil) else { return false }
        CGImageDestinationAddImage(to, image, [kCGImagePropertyTIFFDictionary: [kCGImagePropertyTIFFCompression: 1]] as CFDictionary)
        return CGImageDestinationFinalize(to)
    }

    /// Mint's own mark on a file whose picture is on the clipboard too: so Mint Drops shows it once.
    static let copied = "app.heymint.copied"

    /// Written beside its place and moved there whole. It has macOS's mark of a screenshot, so that Finder, Spotlight and Mint know what it is.
    static func write(_ data: Data, to url: URL, over: Bool = false, copied: Bool) throws {
        let hidden = url.deletingLastPathComponent().appendingPathComponent(".mint-shot-\(getpid())-\(UInt32.random(in: 0...UInt32.max))")
        do {
            try data.write(to: hidden)
            mark(hidden, copied: copied)
            if over {
                guard rename(hidden.path, url.path) == 0 else { throw CocoaError(.fileWriteUnknown) }
            } else {
                if renamex_np(hidden.path, url.path, UInt32(RENAME_EXCL)) == 0 { return }
                guard errno != EEXIST else { throw CocoaError(.fileWriteFileExists) }
                // Some disks (ExFAT, some servers) can't do that: then straight to its place, but still never over another file.
                do { try data.write(to: url, options: .withoutOverwriting) } catch CocoaError.fileWriteFileExists { throw CocoaError(.fileWriteFileExists) } catch {
                    try? FileManager.default.removeItem(at: url)             // (half of it: the disk is full)
                    throw error
                }
                mark(url, copied: copied)
                try? FileManager.default.removeItem(at: hidden)
            }
        } catch {
            try? FileManager.default.removeItem(at: hidden)
            throw error
        }
    }

    /// Says something in the name of a file that is there. It never takes the place of another one.
    static func note(_ words: String, on url: URL) {
        let new = Keep.free("\(url.deletingPathExtension().lastPathComponent) (\(words))", url.pathExtension, in: url.deletingLastPathComponent())
        if renamex_np(url.path, new.path, UInt32(RENAME_EXCL)) != 0, errno != EEXIST, (try? new.checkResourceIsReachable()) != true { rename(url.path, new.path) }     // (ExFAT can't do the first)
    }

    /// A new file with a name of its own, also when others are made at the same moment.
    static func add(_ png: Data, in folder: URL, copied: Bool, note: String? = nil) throws -> URL {
        let name = Keep.name() + (note.map { " (\($0))" } ?? "")
        for _ in 0..<5 {
            let url = Keep.free(name, "png", in: folder)
            do { try Keep.write(png, to: url, copied: copied); return url } catch CocoaError.fileWriteFileExists { continue }
        }
        throw CocoaError(.fileWriteUnknown)
    }

    static func mark(_ url: URL, copied: Bool) {
        func set(_ name: String, _ value: Any) {
            guard let data = try? PropertyListSerialization.data(fromPropertyList: value, format: .binary, options: 0) else { return }
            _ = data.withUnsafeBytes { setxattr(url.path, name, $0.baseAddress, data.count, 0, 0) }
        }
        set("com.apple.metadata:kMDItemIsScreenCapture", true)
        if copied { set(Keep.copied, true) }
    }

    /// Onto the clipboard. macOS makes the other kinds from the PNG by itself, as for its own screenshots.
    @MainActor
    static func copy(_ png: Data, to board: NSPasteboard = .general) {
        board.clearContents()
        board.setData(png, forType: .png)
    }
    @MainActor
    static func copy(words: String, to board: NSPasteboard = .general) {
        board.clearContents()
        board.setString(words, forType: .string)
    }
    @MainActor
    static func copy(file: URL, to board: NSPasteboard = .general) {
        board.clearContents()
        board.writeObjects([file as NSURL])
    }

    /// A small version, without ever unpacking the whole.
    static func small(_ url: URL, most: Int) -> CGImage? {
        CGImageSourceCreateWithURL(url as CFURL, nil).flatMap { CGImageSourceCreateThumbnailAtIndex($0, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: most, kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary) }
    }
    static func small(_ image: CGImage, most: Int) -> CGImage? {
        let part = min(1, Double(most) / Double(max(image.width, image.height)))
        guard let context = Bits.context(max(1, Int(Double(image.width) * part)), max(1, Int(Double(image.height) * part))) else { return nil }
        context.interpolationQuality = .high
        context.draw(image, in: CGRect(x: 0, y: 0, width: context.width, height: context.height))
        return context.makeImage()
    }
    static func open(_ url: URL) -> CGImage? { CGImageSourceCreateWithURL(url as CFURL, nil).flatMap { CGImageSourceCreateImageAtIndex($0, 0, nil) } }
    /// A picture from elsewhere, the right way up.
    static func upright(_ source: CGImageSource) -> CGImage? {
        let about = CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any], way = (about?[kCGImagePropertyOrientation] as? Int) ?? 1
        guard way > 1, let wide = about?[kCGImagePropertyPixelWidth] as? Int, let high = about?[kCGImagePropertyPixelHeight] as? Int else { return CGImageSourceCreateImageAtIndex(source, 0, nil) }
        return CGImageSourceCreateThumbnailAtIndex(source, 0, [kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceThumbnailMaxPixelSize: max(wide, high), kCGImageSourceCreateThumbnailWithTransform: true] as CFDictionary)
    }
    /// How fine it is: 2 for a picture of a Retina screen.
    static func unit(_ source: CGImageSource) -> CGFloat {
        let fine = (CGImageSourceCopyPropertiesAtIndex(source, 0, nil) as? [CFString: Any])?[kCGImagePropertyDPIWidth] as? Double ?? 72
        return fine >= 140 && fine <= 150 ? 2 : 1
    }
}
