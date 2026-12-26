// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// macOS's own archive library (libarchive, the one behind its tar): nothing to bundle, and Apple keeps it up to date.
// It has no header in the SDK, so its functions are looked up by name.

import Foundation

struct Failed: Error {
    let words: String
    var password = false                     // it is locked, and the password is missing or wrong
    init(_ words: String, password: Bool = false) { self.words = words; self.password = password }
}

typealias Ref = OpaquePointer

enum Lib {
    static let ok: Int32 = 0, end: Int32 = 1, warn: Int32 = -20, fatal: Int32 = -30
    private static let handle = dlopen("/usr/lib/libarchive.2.dylib", RTLD_NOW)
    static var there: Bool { handle != nil }

    private static func find<T>(_ name: String, _ type: T.Type) -> T {
        guard let handle, let found = dlsym(handle, name) else { fatalError("this macOS has no \(name)") }
        return unsafeBitCast(found, to: type)
    }

    typealias New = @convention(c) () -> Ref?
    typealias Act = @convention(c) (Ref?) -> Int32
    typealias Text = @convention(c) (Ref?, UnsafePointer<CChar>?) -> Int32
    typealias Say = @convention(c) (Ref?) -> UnsafePointer<CChar>?
    typealias Next = @convention(c) (Ref?, UnsafeMutablePointer<Ref?>) -> Int32
    typealias Block = @convention(c) (Ref?, UnsafeMutablePointer<UnsafeRawPointer?>, UnsafeMutablePointer<Int>, UnsafeMutablePointer<Int64>) -> Int32
    typealias Opened = @convention(c) (Ref?, UnsafeMutableRawPointer?) -> Int32
    typealias Written = @convention(c) (Ref?, UnsafeMutableRawPointer?, UnsafeRawPointer?, Int) -> Int

    static let error = find("archive_error_string", Say.self)

    static let writeNew = find("archive_write_new", New.self)
    static let writeFree = find("archive_write_free", Act.self)
    static let writeClose = find("archive_write_close", Act.self)
    static let writeZip = find("archive_write_set_format_zip", Act.self)
    static let write7z = find("archive_write_set_format_7zip", Act.self)
    static let writeTar = find("archive_write_set_format_pax_restricted", Act.self)
    static let writeGzip = find("archive_write_add_filter_gzip", Act.self)
    static let writeXz = find("archive_write_add_filter_xz", Act.self)
    static let writeOptions = find("archive_write_set_options", Text.self)
    static let writePassword = find("archive_write_set_passphrase", Text.self)
    static let writeLast = find("archive_write_set_bytes_in_last_block", (@convention(c) (Ref?, Int32) -> Int32).self)
    static let writeOpen = find("archive_write_open", (@convention(c) (Ref?, UnsafeMutableRawPointer?, Opened?, Written?, Opened?) -> Int32).self)
    static let writeHeader = find("archive_write_header", (@convention(c) (Ref?, Ref?) -> Int32).self)
    static let writeData = find("archive_write_data", (@convention(c) (Ref?, UnsafeRawPointer?, Int) -> Int).self)
    static let writeDone = find("archive_write_finish_entry", Act.self)

    static let diskNew = find("archive_write_disk_new", New.self)
    static let diskOptions = find("archive_write_disk_set_options", (@convention(c) (Ref?, Int32) -> Int32).self)
    static let diskBlock = find("archive_write_data_block", (@convention(c) (Ref?, UnsafeRawPointer?, Int, Int64) -> Int).self)

    static let readNew = find("archive_read_new", New.self)
    static let readFree = find("archive_read_free", Act.self)
    static let readPassword = find("archive_read_add_passphrase", Text.self)
    typealias Give = @convention(c) (Ref?, UnsafeMutableRawPointer?, UnsafeMutablePointer<UnsafeRawPointer?>?) -> Int
    typealias Seek = @convention(c) (Ref?, UnsafeMutableRawPointer?, Int64, Int32) -> Int64
    private static let onRead = find("archive_read_set_read_callback", (@convention(c) (Ref?, Give?) -> Int32).self)
    private static let onSeek = find("archive_read_set_seek_callback", (@convention(c) (Ref?, Seek?) -> Int32).self)
    private static let withData = find("archive_read_set_callback_data", (@convention(c) (Ref?, UnsafeMutableRawPointer?) -> Int32).self)
    private static let readStart = find("archive_read_open1", Act.self)
    /// (Its own way to open several files as one, archive_read_open_filenames, crashes now and then in macOS's version.)
    static func readOpen(_ archive: Ref?, _ source: Source) -> Int32 {
        _ = withData(archive, Unmanaged.passUnretained(source).toOpaque())
        _ = onRead(archive) { _, source, give in
            let source = Unmanaged<Source>.fromOpaque(source!).takeUnretainedValue(), count = source.next()
            give?.pointee = UnsafeRawPointer(source.room)
            return count
        }
        _ = onSeek(archive) { _, source, by, from in Unmanaged<Source>.fromOpaque(source!).takeUnretainedValue().go(by, from) }
        return readStart(archive)
    }
    static let readOptions = find("archive_read_set_options", Text.self)
    static let readNext = find("archive_read_next_header", Next.self)
    static let readBlock = find("archive_read_data_block", Block.self)
    static let readBytes = find("archive_filter_bytes", (@convention(c) (Ref?, Int32) -> Int64).self)
    static let readFilter = find("archive_filter_code", (@convention(c) (Ref?, Int32) -> Int32).self)
    static let readFormat = find("archive_format", Act.self)
    /// Only what macOS unpacks by itself: the library would start other programs for the rest.
    static let readKinds = ["filter_gzip", "filter_bzip2", "filter_compress", "filter_lzma", "filter_xz", "filter_lzip",
                            "format_zip", "format_7zip", "format_rar", "format_rar5", "format_tar", "format_gnutar", "format_cpio",
                            "format_cab", "format_lha", "format_ar", "format_xar", "format_iso9660"].map { find("archive_read_support_\($0)", Act.self) }
    static let readRaw = find("archive_read_support_format_raw", Act.self)
    static let raw: Int32 = 0x90000

    static let entryNew = find("archive_entry_new", New.self)
    static let entryFree = find("archive_entry_free", (@convention(c) (Ref?) -> Void).self)
    static let entryStat = find("archive_entry_copy_stat", (@convention(c) (Ref?, UnsafePointer<stat>) -> Void).self)
    // (not the "_utf8" ones: on a Mac those take an ü apart into u and dots, which looks wrong on Windows)
    static let setPath = find("archive_entry_copy_pathname", (@convention(c) (Ref?, UnsafePointer<CChar>?) -> Void).self)
    static let setLink = find("archive_entry_copy_symlink", (@convention(c) (Ref?, UnsafePointer<CChar>?) -> Void).self)
    static let setHard = find("archive_entry_copy_hardlink", (@convention(c) (Ref?, UnsafePointer<CChar>?) -> Void).self)
    static let setMode = find("archive_entry_set_perm", (@convention(c) (Ref?, mode_t) -> Void).self)
    static let setSize = find("archive_entry_set_size", (@convention(c) (Ref?, Int64) -> Void).self)
    static let path8 = find("archive_entry_pathname_utf8", Say.self)
    static let path = find("archive_entry_pathname", Say.self)
    static let hard8 = find("archive_entry_hardlink_utf8", Say.self)
    static let hard = find("archive_entry_hardlink", Say.self)
    static let kind = find("archive_entry_filetype", (@convention(c) (Ref?) -> mode_t).self)
    static let mode = find("archive_entry_perm", (@convention(c) (Ref?) -> mode_t).self)
    static let locked = find("archive_entry_is_encrypted", Act.self)

    static func why(_ archive: Ref?) -> String { error(archive).map { String(cString: $0) } ?? "" }
}

/// Free space. A disk that is almost full takes what is written and says so only later, or never (APFS): the file has its size and nothing in it.
/// So what is written is counted against what was free, and bigger files are asked for at once.
enum Disk {
    /// Bytes for this job in the current folder's disk.
    static func free() -> Int64 {
        var facts = statfs()
        return statfs(".", &facts) == 0 ? Int64(facts.f_bavail) * Int64(facts.f_bsize) : .max
    }

    /// Room for the Mac to go on working: 512 MB, on a small disk a twentieth.
    static func reserve() -> Int64 {
        var facts = statfs()
        return statfs(".", &facts) == 0 ? min(512 << 20, Int64(facts.f_blocks) * Int64(facts.f_bsize) / 20) : 0
    }

    /// Is it really on the disk?
    static func kept(_ file: Int32) -> Bool { fsync(file) == 0 || errno == EINVAL || errno == ENOTSUP }

    static func kept(_ path: String) -> Bool {
        let file = open(path, O_RDONLY | O_NOFOLLOW)
        guard file >= 0 else { return false }
        defer { close(file) }
        return kept(file)
    }
}

/// One file, or the parts of one, read as if they were one.
final class Source {
    let room = UnsafeMutablePointer<UInt8>.allocate(capacity: 1 << 18)
    let size: Int64
    private(set) var at: Int64 = 0
    private var parts: [(file: Int32, start: Int64, size: Int64)] = []

    init?(_ paths: [String]) {
        var all: Int64 = 0, fine = true
        for path in paths {
            let file = open(path, O_RDONLY)
            var facts = stat()
            guard file >= 0, fstat(file, &facts) == 0, facts.st_mode & S_IFMT == S_IFREG else { fine = false; if file >= 0 { close(file) }; break }
            parts.append((file, all, Int64(facts.st_size)))
            all += Int64(facts.st_size)
        }
        size = all
        if !fine { return nil }
    }

    deinit { parts.forEach { close($0.file) }; room.deallocate() }

    /// The next bytes, in `room`. -> how many; 0: the end, -1: they can't be read.
    func next() -> Int {
        guard let part = parts.first(where: { at < $0.start + $0.size }) else { return 0 }
        let got = pread(part.file, room, Int(min(1 << 18, part.start + part.size - at)), off_t(at - part.start))
        guard got > 0 else { return -1 }
        at += Int64(got)
        return got
    }

    func go(_ by: Int64, _ from: Int32) -> Int64 {
        let to = by + (from == SEEK_SET ? 0 : from == SEEK_CUR ? at : size)
        guard to >= 0 else { return Int64(Lib.fatal) }
        at = min(to, size)
        return at
    }
}
