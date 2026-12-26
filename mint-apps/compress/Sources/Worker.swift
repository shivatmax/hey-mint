// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The work itself, in a process of its own (this program with --job): what it needed in memory is given back when it ends, and an archive
// that is made to break things breaks only this. One JSON object in, a line of JSON for each bit of progress out. When the input
// closes (Cancel, or Mint is gone) it cleans up and ends.

import Foundation

struct Order: Codable {
    var act = "pack"                         // or "open"
    var files: [String] = []
    var folder = ""                          // where the result goes
    var work = ""                            // an empty folder on the same disk, for what isn't finished
    var name = ""                            // of the archive, without its ending
    var kind = "zip"
    var password = ""
    var each: Int64 = 0                      // bytes a part, 0: in one piece
    var lighter = false
    var clean = true
    var check = false                        // read it back before saying that it is done
}

enum Worker {
    private static var last = 0.0
    private static let lock = NSLock(), settling = NSLock()

    static func say(_ message: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: message) else { return }
        line.append(0x0A)
        lock.lock(); defer { lock.unlock() }
        line.withUnsafeBytes { _ = Darwin.write(1, $0.baseAddress, $0.count) }
    }

    private static func tell(_ part: Double, _ name: String) {
        let now = ProcessInfo.processInfo.systemUptime
        lock.lock()
        let due = now - last > 0.1
        if due { last = now }
        lock.unlock()
        if due { say(["part": min(max(part, 0), 1), "name": name]) }
    }

    static func run() -> Never {
        setlocale(LC_CTYPE, "en_US.UTF-8")                 // (names that aren't plain letters)
        signal(SIGPIPE, SIG_IGN)
        guard let line = readLine(), let order = try? JSONDecoder().decode(Order.self, from: Data(line.utf8)) else { exit(2) }
        func tidy() {                                       // (more than once: when it is cancelled, the work itself may still add a file)
            for _ in 0..<100 where !order.work.isEmpty && there(order.work) {
                try? FileManager.default.removeItem(atPath: order.work)
                if there(order.work) { usleep(20_000) }
            }
        }
        Thread.detachNewThread {
            while readLine() != nil {}
            settling.lock()                                 // (not between two parts that are being put in their place)
            tidy()
            _exit(3)
        }
        do {
            guard Lib.there else { throw Failed("This macOS can't do it") }
            guard !order.work.isEmpty, chdir(order.work) == 0 else { throw Failed("Nothing can be saved here") }
            setenv("TMPDIR", order.work, 1)
            say(order.act == "open" ? try open(order) : try pack(order))
            tidy()
            exit(0)
        } catch {
            let failed = error as? Failed ?? Failed("It didn't work")
            tidy()
            say(["error": failed.words, "password": failed.password])
            exit(1)
        }
    }

    private static func pack(_ order: Order) throws -> [String: Any] {
        guard let kind = Kind(rawValue: order.kind), !order.files.isEmpty else { throw Failed("There is nothing to pack") }
        let picked = try Pack.items(order.files, clean: order.clean)
        var items = picked
        let before = items.reduce(0) { $0 + $1.size }
        var light = 0, done: Int64 = 0
        let media = order.lighter ? items.filter { Lighter.can($0.name) }.reduce(0) { $0 + $1.size } : 0
        let all = Double(max(1, media * 4 + before))      // (making a lighter copy takes longer than packing it)
        if media > 0 {
            let folder = order.work + "/lighter"
            try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: false)
            let safe = NSLock()
            (items, light) = try Lighter.items(items, in: folder) { size, name in
                safe.lock(); done += size * 4; let now = Double(done); safe.unlock()
                tell(now / all, name)
            }
            done = media * 4
        }
        let after = items.reduce(0) { $0 + $1.size }, scale = after > 0 ? Double(before) / Double(after) : 1
        var packed: Int64 = 0
        let out = Parts(order.work + "/archive", each: order.each, twice: kind == .sevenZip)
        let sums = try Pack.write(Pack.ordered(items, kind), to: out, kind: kind, password: order.password) { size, name in
            packed += size
            tell((Double(done) + Double(packed) * scale) / all, name)
        }
        if order.check {
            let read = try Unpack.read(out.files[0], password: order.password, clean: false, write: false) { _, name in tell(1, name) }
            guard read.sums == sums else { throw Failed("The archive isn't whole, so nothing was thrown away") }
        }
        let files = try settle(out, order.folder, order.name, "." + kind.rawValue)
        return ["done": files, "before": before, "after": out.bytes, "lighter": light, "forks": order.check ? picked.filter(\.fork).count : 0,
                "changed": order.check && !Pack.same(picked, order.files, clean: order.clean)]
    }

    /// Into its place under a name that is free: nothing is ever written over.
    private static func settle(_ out: Parts, _ folder: String, _ name: String, _ end: String) throws -> [String] {
        settling.lock()
        defer { settling.unlock() }
        // Any part that is there with the same name would be taken for one of these.
        let same = { (name: String) in name.precomposedStringWithCanonicalMapping.uppercased() }
        let taken = Set((Pack.list(folder) ?? []).map { file in
            let last = (file as NSString).pathExtension
            return same(last.count == 3 && last.allSatisfy { "0"..."9" ~= $0 } ? (file as NSString).deletingPathExtension : file)
        })
        for n in 1...9999 {
            let base = folder + "/" + name + (n > 1 ? " \(n)" : "") + end
            let wanted = out.files.map { base + $0.dropFirst(out.base.count) }
            if taken.contains(same((base as NSString).lastPathComponent)) || there(base) { continue }
            var moved: [String] = []
            for (from, to) in zip(out.files, wanted) {
                guard renamex_np(from, to, UInt32(RENAME_EXCL)) == 0 || (errno == ENOTSUP && !there(to) && rename(from, to) == 0) else {
                    moved.forEach { unlink($0) }
                    throw Failed("Nothing can be saved here")
                }
                moved.append(to)
            }
            return wanted
        }
        throw Failed("Nothing can be saved here")
    }

    private static func there(_ path: String) -> Bool { var facts = stat(); return lstat(path, &facts) == 0 }

    private static func open(_ order: Order) throws -> [String: Any] {
        guard let path = order.files.first else { throw Failed("There is nothing to open") }
        let inside = order.work + "/open"
        try FileManager.default.createDirectory(atPath: inside, withIntermediateDirectories: false)
        guard chdir(inside) == 0 else { throw Failed("Nothing can be saved here") }
        let read = try Unpack.read(path, password: order.password, clean: order.clean) { tell($0, $1) }
        let tops = Pack.list(inside) ?? []
        // One thing inside comes out as it is; more get a folder with the archive's name.
        let one = tops.count == 1, from = one ? inside + "/" + tops[0] : inside
        var facts = stat()
        lstat(from, &facts)
        let folder = facts.st_mode & S_IFMT == S_IFDIR
        let name = one ? tops[0] : Unpack.stem(path), end = one && !folder ? (name as NSString).pathExtension : ""
        let short = end.isEmpty ? name : (name as NSString).deletingPathExtension
        for n in 1...9999 {
            let to = order.folder + "/" + (n > 1 ? "\(short) \(n)" + (end.isEmpty ? "" : "." + end) : name)
            if there(to) { continue }
            _ = chdir("/")
            if folder { chmod(from, facts.st_mode & 0o777 | 0o700) }
            guard renamex_np(from, to, UInt32(RENAME_EXCL)) == 0 || (errno == ENOTSUP && rename(from, to) == 0) else { throw Failed("Nothing can be saved here") }
            return ["done": [to], "short": read.short, "left": read.left]
        }
        throw Failed("Nothing can be saved here")
    }
}
