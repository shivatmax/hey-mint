// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// An archive back into files. It comes from anywhere, so nothing in it is trusted: not its names, not its links, not its size.

import Foundation
import zlib

enum Unpack {
    private static let double = ["tar.gz", "tar.bz2", "tar.xz", "tar.lzma", "tar.z", "tar.lz"]
    static let kinds: Set<String> = ["zip", "7z", "rar", "tar", "tgz", "tbz", "tbz2", "txz", "tlz", "gz", "bz2", "xz", "lzma", "lz", "z", "cab",
                                     "lha", "lzh", "cpio", "iso", "xar", "pkg", "cbz", "cbr", "cb7", "jar", "apk", "ipa", "xpi", "epub"]
    /// Archives by their name alone (an .epub or a .pkg is something people open with its own app, not unpack).
    static func isArchive(_ path: String) -> Bool {
        let name = path.lowercased(), end = (name as NSString).pathExtension
        if end == "001" { return isArchive((name as NSString).deletingPathExtension) }
        return kinds.contains(end) && !["epub", "pkg", "iso", "jar", "apk", "ipa"].contains(end)
    }

    /// What to open when these are picked: any parts of a set stand for the whole of it. nil: they are not all archives.
    static func archives(_ files: [String]) -> [String]? {
        var found: [String] = []
        for file in files {
            let base = (file as NSString).deletingPathExtension, end = (file as NSString).pathExtension
            var path = file
            if end.count == 3, end.allSatisfy({ "0"..."9" ~= $0 }), isArchive(base), FileManager.default.fileExists(atPath: base + ".001") { path = base + ".001" }
            guard isArchive(path) else { return nil }
            if !found.contains(path) { found.append(path) }
        }
        return found.isEmpty ? nil : found
    }

    /// "Holiday.tar.gz" and "Holiday.7z.001" are Holiday.
    static func stem(_ path: String) -> String {
        var name = (path as NSString).lastPathComponent
        if name.hasSuffix(".001") { name = String(name.dropLast(4)) }
        for end in double where name.lowercased().hasSuffix("." + end) && name.count > end.count + 1 { return String(name.dropLast(end.count + 1)) }
        let short = (name as NSString).deletingPathExtension
        return short.isEmpty ? name : short
    }

    /// name.zip.001, .002 … as far as they go.
    static func parts(_ path: String) -> [String] {
        guard path.hasSuffix(".001") else { return [path] }
        let base = String(path.dropLast(4))
        var found: [String] = []
        while found.count < 999 {
            let next = base + String(format: ".%03d", found.count + 1)
            guard FileManager.default.fileExists(atPath: next) else { break }
            found.append(next)
        }
        return found
    }

    /// A name from inside as a path that stays inside, or nil. "" is the archive's own top folder.
    static func safe(_ name: String) -> String? {
        guard !name.hasPrefix("/"), !name.contains("\0") else { return nil }
        let parts = name.split(separator: "/", omittingEmptySubsequences: true).filter { $0 != "." }
        return parts.contains("..") ? nil : parts.joined(separator: "/")
    }

    /// The name as it was meant: an old zip from Windows doesn't say how its letters are written.
    private static func text(_ eight: UnsafePointer<CChar>?, _ raw: UnsafePointer<CChar>?) -> String? {
        if let eight, let name = String(validatingUTF8: eight) { return name }
        guard let raw else { return nil }
        let data = Data(bytes: raw, count: strlen(raw))
        if let name = String(data: data, encoding: .utf8) { return name }
        var guess: NSString?
        NSString.stringEncoding(for: data, encodingOptions: nil, convertedString: &guess, usedLossyConversion: nil)
        return guess as String? ?? String(data: data, encoding: .isoLatin1)
    }

    /// Unpacks into the current folder (the job's own, empty). `write` false: only reads it all, to see that it is whole.
    /// -> a checksum of each file when they are only read; if it seems to stop too early (a tar can't say so itself); and how many
    /// things in it a Mac can't keep (devices and such).
    static func read(_ path: String, password: String, clean: Bool, write: Bool = true, moved: (Double, String) -> Void) throws -> (sums: [String: UInt], short: Bool, left: Int) {
        let files = parts(path)
        guard !files.isEmpty else { throw Failed("“\((path as NSString).lastPathComponent)” isn't there") }
        guard let source = Source(files) else { throw Failed("“\((path as NSString).lastPathComponent)” can't be read") }
        let total = source.size, zip = listed(source)
        if zip == .another { throw Failed("It is damaged, or not all of it is there") }
        let archive = Lib.readNew(), disk = write ? Lib.diskNew() : nil
        defer { _ = Lib.readFree(archive); if disk != nil { _ = Lib.writeFree(disk) }; withExtendedLifetime(source) {} }
        for add in Lib.readKinds { _ = add(archive) }
        _ = Lib.readRaw(archive)
        if !password.isEmpty { _ = Lib.readPassword(archive, password) }
        _ = Lib.readOptions(archive, "tar:!mac-ext")         // (or it swallows a real file whose name starts with "._")
        // time, mode; no "..", no way out through a link, no absolute names
        if write { _ = Lib.diskOptions(disk, 0x0004 | 0x0002 | 0x0200 | 0x0100 | 0x10000) }
        guard Lib.readOpen(archive, source) >= Lib.warn else { throw sorry(archive, password) }

        var names = Names(), left = 0
        var sums: [String: UInt] = [:], count = 0, seen: Int64 = 0, nextLook: Int64 = 64 << 20
        let room = Disk.free(), full = "There isn't enough free space on this disk"
        let mark = (try? Quarantine.of(files[0])) ?? nil
        while true {
            var entry: Ref?
            let code = Lib.readNext(archive, &entry)
            if code == Lib.end { break }
            guard code >= Lib.warn, let entry else { throw sorry(archive, password) }
            let single = Lib.readFormat(archive) == Lib.raw
            if single, Lib.readFilter(archive, 0) == 0 { throw Failed("This isn't an archive that can be opened here") }
            guard let given = single ? stem(path) : text(Lib.path8(entry), Lib.path(entry)), var name = safe(given.precomposedStringWithCanonicalMapping) else {
                throw Failed("It has a file that wants to go outside its folder, so it wasn't opened")
            }
            if name.isEmpty { continue }
            guard !write || name.utf8.count <= Int(PATH_MAX) - 4 else { throw Failed("It has folders in folders, too deep for a Mac") }
            let short = (name as NSString).lastPathComponent
            let kind = Lib.kind(entry), hard = text(Lib.hard8(entry), Lib.hard(entry))
            guard [S_IFREG, S_IFDIR, S_IFLNK].contains(kind) || (kind == 0 && (single || hard != nil)) else { left += 1; continue }
            if Lib.locked(entry) != 0 {
                guard Lib.readFormat(archive) & 0xFF0000 == 0x50000 else { throw Failed(foreign) }     // (macOS can open a locked zip only)
                if password.isEmpty { throw Failed("It has a password", password: true) }
            }
            if write {
                name = kind == S_IFDIR ? names.folder(name) : names.file(name)
                Lib.setPath(entry, name)
                if let hard {
                    guard let goal = safe(hard.precomposedStringWithCanonicalMapping), !goal.isEmpty else { throw Failed("It has a file that wants to go outside its folder, so it wasn't opened") }
                    Lib.setHard(entry, names.now(goal))
                }
                // What is unpacked is yours to open and to delete, and never runs as someone else.
                let mode = Lib.mode(entry) & 0o777
                Lib.setMode(entry, kind == S_IFDIR ? mode | 0o700 : single ? 0o644 : mode | 0o600)
                guard Lib.writeHeader(disk, entry) >= Lib.warn else { throw Failed(Pack.sorry(Lib.why(disk)).replacingOccurrences(of: "made", with: "opened")) }
            }
            if kind != S_IFDIR { count += 1 }
            var sum = crc32(0, nil, 0)
            let before = seen
            seen += 4096                                    // (what even an empty one takes, about)
            while true {
                var data: UnsafeRawPointer?, size = 0, at: Int64 = 0
                let code = Lib.readBlock(archive, &data, &size, &at)
                if code == Lib.end { break }
                guard code == Lib.ok else { throw sorry(archive, password) }      // (a wrong checksum is only a warning to the library)
                if write, let data, size > 0 {
                    seen += Int64(size)
                    guard seen < room else { throw Failed(full) }
                    guard Lib.diskBlock(disk, data, size, at) >= Int(Lib.warn) else { throw Failed(Lib.why(disk).contains("space") ? full : "“\(short)” couldn't be saved") }
                    if seen >= nextLook {                   // a small file can hold more than the disk: stop while the Mac still works
                        nextLook = seen + 64 << 20
                        guard Disk.free() > Disk.reserve(), room - seen > Disk.reserve() else { throw Failed(full) }
                    }
                }
                if !write, let data { sum = crc32_z(sum, data.assumingMemoryBound(to: UInt8.self), size) }
                moved(total > 0 ? Double(Lib.readBytes(archive, -1)) / Double(total) : 0, short)
            }
            if kind == S_IFREG { sums[name] = sum }
            if write {
                guard Lib.writeDone(disk) >= Lib.warn, seen - before < 8 << 20 || Disk.kept(name) else { throw Failed("“\(short)” couldn't be saved") }
            }
        }
        guard !write || Lib.writeClose(disk) >= Lib.warn else { throw Failed("It couldn't be saved") }
        if write { tidy(".", mark, clean) }
        guard count > 0 || !write || !(Pack.list(".") ?? []).isEmpty else { throw Failed("There is nothing in it") }
        if (0..<8).contains(where: { Lib.readFilter(archive, $0) == 1 }), !whole(source) { throw sorry(archive, password) }
        return (sums, Lib.readFormat(archive) & 0xFF0000 == 0x30000 && Lib.readFilter(archive, 0) == 0 && !ends(source)
                || zip == .missing, left)
    }

    /// What came out, without what only a Mac's Finder uses, and all of it with the mark of the download: also folders the archive doesn't list.
    private static func tidy(_ folder: String, _ mark: Data?, _ clean: Bool) {
        for name in Pack.list(folder) ?? [] {
            let path = folder + "/" + name
            if clean, Pack.leftover(name, at: path) { try? FileManager.default.removeItem(atPath: path); continue }
            var facts = stat()
            guard lstat(path, &facts) == 0 else { continue }
            if facts.st_mode & S_IFMT == S_IFDIR {
                tidy(path, mark, clean)
                if clean, name == "__MACOSX", rmdir(path) == 0 { continue }        // (only when nothing else was in it)
            }
            if let mark { Quarantine.put(mark, on: path) }
        }
        if let mark, folder == "." { Quarantine.put(mark, on: folder) }
    }

    /// A tar ends with a block of nothing. Most do: without it something may be missing.
    private static func ends(_ source: Source) -> Bool {
        _ = source.go(max(0, source.size - 512), SEEK_SET)
        while case let got = source.next(), got != 0 {
            if got < 0 || (0..<got).contains(where: { source.room[$0] != 0 }) { return false }
        }
        return true
    }

    /// The library doesn't look at the checksum at the end of a .gz. zlib does.
    private static func whole(_ source: Source) -> Bool {
        _ = source.go(0, SEEK_SET)
        var z = z_stream(), got = source.next(), over = false
        // (not a gzip on the outside: then it is inside something with a checksum of its own)
        guard got > 2, source.room[0] == 0x1F, source.room[1] == 0x8B else { return got >= 0 }
        guard inflateInit2_(&z, 15 + 16, ZLIB_VERSION, Int32(MemoryLayout<z_stream>.size)) == Z_OK else { return false }
        let size = 1 << 20, out = UnsafeMutablePointer<UInt8>.allocate(capacity: size)
        defer { inflateEnd(&z); out.deallocate() }
        while got > 0 {
            z.next_in = source.room
            z.avail_in = UInt32(got)
            repeat {
                if over {                                   // another one right behind it goes on; anything else at the end doesn't matter
                    guard z.next_in.pointee == 0x1F else { return true }
                    inflateReset(&z)
                    over = false
                }
                z.next_out = out
                z.avail_out = UInt32(size)
                let code = inflate(&z, Z_NO_FLUSH)
                if code == Z_STREAM_END { over = true } else if code != Z_OK && code != Z_BUF_ERROR { return false }
            } while z.avail_in > 0 || (!over && z.avail_out == 0)
            got = source.next()
        }
        return got == 0 && over
    }

    private enum List { case none, there, missing, another }

    /// A zip ends with a list of what is in it. Without it the library reads on as far as it gets. When a zip was cut right behind a zip that is
    /// in it (a .docx is one), the library takes that one's list: then what comes out is something else.
    private static func listed(_ source: Source) -> List {
        defer { _ = source.go(0, SEEK_SET) }
        guard source.next() > 4, source.room[0] == 0x50, source.room[1] == 0x4B, source.room[2] == 3, source.room[3] == 4 else { return .none }
        let start = max(0, source.size - 66_000)
        _ = source.go(start, SEEK_SET)
        var end: [UInt8] = []
        while case let got = source.next(), got > 0 { end.append(contentsOf: UnsafeBufferPointer(start: source.room, count: got)) }
        func number(_ at: Int, _ size: Int) -> Int64 { (0..<size).reduce(Int64(0)) { $0 | Int64(end[at + $1]) << (8 * $1) } }
        for at in stride(from: end.count - 22, through: 0, by: -1) where end[at] == 0x50 && end[at + 1] == 0x4B && end[at + 2] == 5 && end[at + 3] == 6 {
            let size = number(at + 12, 4), from = number(at + 16, 4), here = start + Int64(at)
            guard number(at + 4, 2) == number(at + 6, 2), from == 0xFFFF_FFFF || size == 0xFFFF_FFFF || from + size <= here else { continue }
            // (a big one has its real numbers in another record, just before)
            if at >= 20, number(at - 20, 4) == 0x0706_4B50 { return .there }
            return from + size == here ? .there : .another
        }
        return .missing
    }

    private static let foreign = "A 7z or rar with a password can't be opened here yet. Apps like Keka can"

    private static func sorry(_ archive: Ref?, _ password: String) -> Failed {
        let why = Lib.why(archive), low = why.lowercased()
        if low.contains("passphrase") { return Failed(password.isEmpty ? "It has a password" : "That isn't the password", password: true) }
        if low.contains("encrypt") { return Failed(foreign) }
        if low.contains("unsupported") || low.contains("not supported") { return Failed("It is packed in a way that can't be opened here yet. Apps like Keka can") }
        if low.contains("unrecognized") { return Failed("This isn't an archive that can be opened here") }
        return password.isEmpty ? Failed("It is damaged, or not all of it is there")
            : Failed("That isn't the password, or the archive is damaged", password: true)
    }
}

/// Names as they come out. "Note.txt" and "note.txt" are two files on Linux and one here (so are "ß" and "ss"): the disk knows, and the second
/// gets a number. Folders come together; one with the name of a file gets a number, and so does everything in it.
private struct Names {
    private var numbers: [String: Int] = [:], files: [String: String] = [:], folders: [String: String] = [:]

    private mutating func free(_ name: String, folder: Bool) -> String {
        var facts = stat(), found = name, n = numbers[name] ?? 2
        let end = folder ? "" : (name as NSString).pathExtension, start = end.isEmpty ? name : (name as NSString).deletingPathExtension
        while lstat(found, &facts) == 0, !(folder && facts.st_mode & S_IFMT == S_IFDIR) { found = "\(start) \(n)" + (end.isEmpty ? "" : "." + end); n += 1 }
        if found != name { numbers[name] = folder ? n - 1 : n }
        return found
    }

    mutating func folder(_ name: String) -> String {
        if name.isEmpty { return name }
        if let now = folders[name] { return now }
        let now = free(inside(name), folder: true)
        folders[name] = now
        return now
    }

    mutating func file(_ name: String) -> String {
        let now = free(inside(name), folder: false)
        files[name] = now
        return now
    }

    /// Where what the archive calls `name` is by now.
    mutating func now(_ name: String) -> String { files[name] ?? inside(name) }

    private mutating func inside(_ name: String) -> String {
        guard let cut = name.lastIndex(of: "/") else { return name }
        return folder(String(name[..<cut])) + name[cut...]
    }
}

/// macOS marks what came from the internet, and asks before such a program runs. What is unpacked keeps the mark.
enum Quarantine {
    private static let name = "com.apple.quarantine"

    static func of(_ path: String) throws -> Data? {
        let size = getxattr(path, name, nil, 0, 0, 0)
        guard size > 0 else { return nil }
        var data = Data(count: size)
        let got = data.withUnsafeMutableBytes { getxattr(path, name, $0.baseAddress, size, 0, 0) }
        return got == size ? data : nil
    }

    static func put(_ mark: Data, on path: String) {
        _ = mark.withUnsafeBytes { setxattr(path, name, $0.baseAddress, mark.count, 0, XATTR_NOFOLLOW) }
    }
}
