// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Files that are there more than once: the same size, then the same beginning, then the same all through (SHA-256).

import CryptoKit
import Foundation

struct Twins: Identifiable, Equatable {
    var id: String { files.first ?? "" }
    var size: Int64, files: [String]                     // the oldest first: usually the one that was there before
    var extra: Int64 { size * Int64(max(0, files.count - 1)) }

    static func print(_ path: String, only first: Int? = nil) -> Data? {
        let file = open(path, O_RDONLY | O_NOFOLLOW)
        guard file >= 0 else { return nil }
        defer { close(file) }
        _ = fcntl(file, F_NOCACHE, 1)                    // (reading many big files must not push everything else out of memory)
        var hash = SHA256(), left = first ?? .max
        let room = 1 << 20, bytes = UnsafeMutableRawPointer.allocate(byteCount: room, alignment: 4096)
        defer { bytes.deallocate() }
        while left > 0 {
            let got = read(file, bytes, min(room, left))
            if got < 0 { return nil }
            if got == 0 { break }
            hash.update(bufferPointer: UnsafeRawBufferPointer(start: bytes, count: got))
            left -= got
        }
        return Data(hash.finalize())
    }

    static func find(_ alike: [Int64: [String]], told: (Double) -> Void = { _ in }, stop: () -> Bool = { false }) -> [Twins] {
        let whole = Double(max(1, alike.reduce(0) { $0 + $1.key * Int64($1.value.count) }))
        var done = 0.0, all: [Twins] = []
        for (size, paths) in alike.sorted(by: { $0.key > $1.key }) {
            if stop() { break }
            for some in groups(once(paths), { print($0, only: 65536) }) {
                for same in groups(some, { stop() ? nil : print($0) }) {
                    let born = Dictionary(uniqueKeysWithValues: same.map { ($0, Self.born($0)) })
                    let files = same.sorted { (one: String, two: String) -> Bool in
                        let first = born[one] ?? 0, second = born[two] ?? 0
                        return first == second ? one < two : first < second
                    }
                    all.append(Twins(size: size, files: files))
                }
            }
            done += Double(size) * Double(paths.count)
            told(done / whole)
        }
        return all.sorted { $0.extra > $1.extra }
    }
    /// Which file a name leads to: two names of one file are not two files.
    private static func itself(_ path: String) -> String? {
        var about = stat()
        return lstat(path, &about) == 0 ? "\(about.st_dev).\(about.st_ino)" : nil
    }
    private static func once(_ paths: [String]) -> [String] {
        var seen = Set<String>()
        return paths.filter { path in itself(path).map { seen.insert($0).inserted } ?? false }
    }

    /// Those that have the same `mark`, together; what has no mark, or is alone with it, is left out.
    private static func groups(_ paths: [String], _ mark: (String) -> Data?) -> [[String]] {
        var all: [Data: [String]] = [:]
        for path in paths { if let one = mark(path) { all[one, default: []].append(path) } }
        return all.values.filter { $0.count > 1 }
    }
    private static func born(_ path: String) -> Int {
        var about = stat()
        return lstat(path, &about) == 0 ? about.st_birthtimespec.tv_sec : .max
    }

    /// Right before the others go: the one that stays is there, and each of them is still the same as it.
    static func still(_ keep: String, _ others: [String]) -> [String] {
        guard let one = print(keep), let which = itself(keep) else { return [] }
        return once(others).filter { itself($0) != which && print($0) == one }
    }
}
