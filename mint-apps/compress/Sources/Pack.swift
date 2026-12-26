// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Files and folders into one archive.

import Foundation
import zlib

enum Kind: String {
    case zip, sevenZip = "7z", tgz = "tar.gz", txz = "tar.xz"
}

/// One thing that goes in: where it is and what it is called in the archive.
struct Item {
    let path: String, name: String
    var facts: stat
    var folder: Bool { facts.st_mode & S_IFMT == S_IFDIR }
    var link: Bool { facts.st_mode & S_IFMT == S_IFLNK }
    var size: Int64 { folder || link ? 0 : Int64(facts.st_size) }
    /// A second part that only a Mac's disk can hold (old fonts, some old pictures). No archive here takes it along.
    var fork: Bool { !folder && !link && getxattr(path, "com.apple.ResourceFork", nil, 0, 0, XATTR_NOFOLLOW) > 0 }
}

enum Pack {
    /// What only a Mac's Finder uses, and what other people find in their zip and wonder about.
    static func leftover(_ name: String, at path: String) -> Bool {
        if name.hasPrefix("._") {                           // (only what macOS made: it starts with these four bytes)
            let file = open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
            guard file >= 0 else { return false }
            defer { close(file) }
            var first = [UInt8](repeating: 0, count: 4)
            return read(file, &first, 4) == 4 && first == [0, 5, 0x16, 7]
        }
        return [".DS_Store", ".localized", "Icon\r", ".Spotlight-V100", ".Trashes", ".fseventsd", ".TemporaryItems"].contains(name)
    }

    /// A name macOS and Windows both take, with room for an ending and a number.
    static func fit(_ name: String) -> String {
        var text = String(name.map { "/:\\*?\"<>|".contains($0) || $0.isNewline ? "-" : $0 }).trimmingCharacters(in: .whitespaces)
        while text.hasPrefix(".") { text.removeFirst() }
        while text.utf8.count > 200 { text.removeLast() }
        return text.isEmpty ? "Archive" : text
    }

    /// The folder itself, or the first one above it that isn't being packed.
    static func outside(_ folder: String, _ picked: [String]) -> String {
        var folder = folder
        while let hit = picked.first(where: { folder == $0 || folder.hasPrefix($0 + "/") }), hit != "/" { folder = (hit as NSString).deletingLastPathComponent }
        return folder
    }

    /// What is in a folder, or nil. (FileManager leaves out every name that starts with "._", also a real one.)
    static func list(_ path: String) -> [String]? {
        guard let folder = opendir(path) else { return nil }
        defer { closedir(folder) }
        var names: [String] = []
        errno = 0
        while let entry = readdir(folder) {
            let name = withUnsafePointer(to: &entry.pointee.d_name) { $0.withMemoryRebound(to: CChar.self, capacity: Int(entry.pointee.d_namlen) + 1) { String(cString: $0) } }
            if name != ".", name != ".." { names.append(name) }
            errno = 0
        }
        return errno == 0 ? names : nil
    }

    /// Everything in these files and folders. Two with the same name get a number.
    static func items(_ paths: [String], clean: Bool) throws -> [Item] {
        var found: [Item] = [], names: Set<String> = []
        for top in paths {
            let url = URL(fileURLWithPath: top)
            var name = url.lastPathComponent, n = 2
            while names.contains(name.uppercased()) {
                let end = url.pathExtension
                name = url.deletingPathExtension().lastPathComponent + " \(n)" + (end.isEmpty ? "" : "." + end)
                n += 1
            }
            names.insert(name.uppercased())
            try walk(url.path, name, clean, &found)
        }
        return found
    }

    /// Is everything on the disk as it was when `items` was made? What came or changed since is not in the archive.
    static func same(_ items: [Item], _ paths: [String], clean: Bool) -> Bool {
        guard let now = try? Pack.items(paths, clean: clean), now.count == items.count else { return false }
        return zip(items, now).allSatisfy { a, b in
            a.path == b.path && a.facts.st_ino == b.facts.st_ino && a.facts.st_mode == b.facts.st_mode && a.size == b.size
                && (a.folder || (a.facts.st_mtimespec.tv_sec == b.facts.st_mtimespec.tv_sec && a.facts.st_mtimespec.tv_nsec == b.facts.st_mtimespec.tv_nsec))
        }
    }

    private static func walk(_ path: String, _ name: String, _ clean: Bool, _ found: inout [Item]) throws {
        var facts = stat()
        guard lstat(path, &facts) == 0 else { throw Failed("“\((path as NSString).lastPathComponent)” can't be read") }
        guard [S_IFREG, S_IFDIR, S_IFLNK].contains(facts.st_mode & S_IFMT) else { return }      // (a socket, a pipe: nothing to keep)
        let item = Item(path: path, name: name, facts: facts)
        found.append(item)
        guard item.folder else { return }
        guard let inside = list(path) else {
            throw Failed("The folder “\((path as NSString).lastPathComponent)” can't be read")
        }
        for next in inside.sorted() where !next.hasPrefix(".mint-compress-") && !(clean && leftover(next, at: path + "/" + next)) { try walk(path + "/" + next, name + "/" + next, clean, &found) }
    }

    /// Files that look alike next to each other: 7z finds more to share between them.
    static func ordered(_ items: [Item], _ kind: Kind) -> [Item] {
        guard kind == .sevenZip || kind == .txz else { return items }
        let folders = items.filter(\.folder)
        let files = items.filter { !$0.folder }.map { ($0, ($0.name as NSString).pathExtension.lowercased(), ($0.name as NSString).lastPathComponent) }
        return folders + files.sorted { ($0.1, $0.2, $0.0.name) < ($1.1, $1.2, $1.0.name) }.map(\.0)
    }

    /// How far back it looks for the same again. It costs memory (about eleven times this), so a small Mac gets less.
    static func level(memory: UInt64 = ProcessInfo.processInfo.physicalMemory) -> Int {
        memory > 12 << 30 ? 9 : memory > 6 << 30 ? 8 : 7
    }

    /// -> a checksum of what went in for each file, to compare with what comes out again.
    @discardableResult
    static func write(_ items: [Item], to out: Parts, kind: Kind, password: String, moved: (Int64, String) -> Void) throws -> [String: UInt] {
        var sums: [String: UInt] = [:]
        let archive = Lib.writeNew()
        defer { _ = Lib.writeFree(archive) }
        func must(_ code: Int32) throws { if code < Lib.warn { throw Failed(out.failure ?? sorry(Lib.why(archive))) } }
        let options: String
        switch kind {
        case .zip:
            try must(Lib.writeZip(archive))
            options = "zip:compression=deflate,zip:compression-level=9" + (password.isEmpty ? "" : ",zip:encryption=aes256")
        case .sevenZip:
            try must(Lib.write7z(archive))
            options = "7zip:compression=lzma2,7zip:compression-level=\(level())"
        case .tgz:
            try must(Lib.writeTar(archive)); try must(Lib.writeGzip(archive))
            options = "gzip:compression-level=9"
        case .txz:
            try must(Lib.writeTar(archive)); try must(Lib.writeXz(archive))
            options = "xz:compression-level=\(level())"
        }
        guard Lib.writeOptions(archive, options) == Lib.ok else { throw Failed(sorry(Lib.why(archive))) }
        if !password.isEmpty {
            guard kind == .zip else { throw Failed("Only a zip can have a password") }
            guard Lib.writePassword(archive, password) == Lib.ok else { throw Failed(sorry(Lib.why(archive))) }
        }
        _ = Lib.writeLast(archive, 1)                       // (no padding at the end)
        try must(Lib.writeOpen(archive, Unmanaged.passUnretained(out).toOpaque(), nil, { _, out, bytes, count in
            Unmanaged<Parts>.fromOpaque(out!).takeUnretainedValue().write(bytes!, count)
        }, nil))
        let room = 1 << 20, buffer = UnsafeMutableRawPointer.allocate(byteCount: room, alignment: 16)
        defer { buffer.deallocate() }
        for item in items {
            let one = Lib.entryNew()                        // (a fresh one each: nothing of the last one stays)
            defer { Lib.entryFree(one) }
            let short = (item.name as NSString).lastPathComponent
            var facts = item.facts, file: Int32 = -1
            if !item.folder, !item.link {
                file = open(item.path, O_RDONLY | O_NOFOLLOW)
                guard file >= 0, fstat(file, &facts) == 0 else { throw Failed("“\(short)” can't be read") }
            }
            defer { if file >= 0 { close(file) } }
            facts.st_uid = 0; facts.st_gid = 0              // (who has it on this Mac is nobody's business)
            facts.st_flags = 0
            Lib.entryStat(one, &facts)
            let name = item.name.precomposedStringWithCanonicalMapping
            Lib.setPath(one, item.folder ? name + "/" : name)
            if item.link {
                guard let goal = try? FileManager.default.destinationOfSymbolicLink(atPath: item.path) else { throw Failed("“\(short)” can't be read") }
                Lib.setLink(one, goal)
                Lib.setSize(one, 0)
            }
            try must(Lib.writeHeader(archive, one))
            if file >= 0 {
                var left = Int64(facts.st_size), sum = crc32(0, nil, 0)
                while left > 0 {
                    let got = read(file, buffer, min(room, Int(min(left, Int64(room)))))
                    guard got > 0 else { throw Failed("“\(short)” changed or couldn't be read to its end") }
                    var at = 0
                    while at < got {
                        let took = Lib.writeData(archive, buffer + at, got - at)
                        guard took > 0 else { throw Failed(out.failure ?? sorry(Lib.why(archive))) }
                        at += took
                    }
                    sum = crc32_z(sum, buffer.assumingMemoryBound(to: UInt8.self), got)
                    left -= Int64(got)
                    moved(Int64(got), short)
                }
                sums[name] = sum
            }
            try must(Lib.writeDone(archive))
        }
        try must(Lib.writeClose(archive))
        try out.finish()
        return sums
    }

    static func sorry(_ why: String) -> String {
        why.contains("No space") || why.contains("fwrite") ? "The disk is full" : "It couldn't be made" + (why.isEmpty ? "" : " (\(why))")
    }
}

/// Where the archive goes: one file, or parts of at most `each` bytes (name.zip.001, .002 …).
final class Parts {
    let base: String, each: Int64
    private(set) var files: [String] = []
    private(set) var bytes: Int64 = 0
    private(set) var failure: String?
    private var file: Int32 = -1, inThis: Int64 = 0
    private let room: Int64

    /// `twice`: a 7z is first made whole in a file beside it.
    init(_ base: String, each: Int64, twice: Bool) { self.base = base; self.each = each; room = Disk.free() / (twice ? 2 : 1) }

    private func next() -> Bool {
        if file >= 0 {
            let kept = Disk.kept(file)
            close(file); file = -1
            guard kept else { failure = "The disk is full"; return false }
        }
        guard files.count < 999 else { failure = "That makes too many parts. Choose bigger ones"; return false }
        let path = each > 0 ? base + String(format: ".%03d", files.count + 1) : base
        file = open(path, O_WRONLY | O_CREAT | O_EXCL, 0o644)
        inThis = 0
        guard file >= 0 else { failure = errno == ENOSPC ? "The disk is full" : "Nothing can be saved here"; return false }
        files.append(path)
        return true
    }

    func write(_ data: UnsafeRawPointer, _ count: Int) -> Int {
        var done = 0
        guard bytes + Int64(count) < room else { failure = "The disk is full"; return -1 }
        while done < count {
            if file < 0 || (each > 0 && inThis >= each) { guard next() else { return -1 } }
            let most = each > 0 ? Int(min(Int64(count - done), each - inThis)) : count - done
            let wrote = Darwin.write(file, data + done, most)
            if wrote < 0, errno == EINTR { continue }
            guard wrote > 0 else { failure = errno == ENOSPC ? "The disk is full" : "The file couldn't be saved"; return -1 }
            done += wrote; inThis += Int64(wrote); bytes += Int64(wrote)
        }
        return count
    }

    func finish() throws {
        if file >= 0 {
            let kept = Disk.kept(file)
            close(file); file = -1
            guard kept else { throw Failed("The disk is full") }
        }
        if let failure { throw Failed(failure) }
        if files.count == 1, each > 0 {                     // it fits in one: an ordinary file then
            guard rename(files[0], base) == 0 else { throw Failed("The file couldn't be saved") }
            files = [base]
        }
    }
}
