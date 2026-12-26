// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// How big things are. One walk through a folder finds the size of every folder in it, the biggest files, and the files that may be
// there twice. It reads names and sizes only, never opens a file, and never makes iCloud download one.

import Foundation

struct Found: Identifiable, Equatable {
    var path: String, size: Int64, date: Date?
    var id: String { path }
    var name: String { (path as NSString).lastPathComponent }
}

enum Disk {
    static let packages: Set<String> = ["app", "photoslibrary", "musiclibrary", "tvlibrary", "bundle", "framework", "utm", "vmwarevm", "pvm", "sparsebundle", "fcpbundle", "logicx",
                                        "band", "xcarchive", "imovielibrary", "rtfd", "pages", "numbers", "key", "backupbundle", "xcodeproj", "playground", "aplibrary"]

    /// A file that is only in the cloud stays there, whatever this program does.
    static func leaveCloudAlone() { _ = setiopolicy_np(IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, IOPOL_SCOPE_PROCESS, IOPOL_MATERIALIZE_DATALESS_FILES_OFF) }

    /// May this Mint see everything? macOS answers without asking the user.
    static var seesAll: Bool {
        let file = open("/Library/Application Support/com.apple.TCC/TCC.db", O_RDONLY)
        guard file >= 0 else { return false }
        close(file)
        return true
    }
    /// What macOS would ask about, one question for each: left out until the user let Mint see everything.
    static func shut(home: String) -> Set<String> {
        guard !seesAll else { return [] }
        return Set(["Library/Containers", "Library/Group Containers", "Library/Daemon Containers", "Library/Mobile Documents", "Library/CloudStorage", "Library/Mail", "Library/Messages",
                    "Library/Safari", "Library/Calendars", "Library/Reminders", "Library/Photos", "Library/Application Support/AddressBook", "Library/Application Support/MobileSync",
                    "Pictures/Photos Library.photoslibrary", "Music/Music", ".Trash"].map { home + "/" + $0 })
    }

    struct Room { var free: Int64, all: Int64, spare: Int64 }          // spare: what macOS gives back by itself when it is needed
    static func room(_ path: String = NSHomeDirectory()) -> Room? {
        guard let about = try? URL(fileURLWithPath: path).resourceValues(forKeys: [.volumeTotalCapacityKey, .volumeAvailableCapacityKey, .volumeAvailableCapacityForImportantUsageKey]),
              let all = about.volumeTotalCapacity, let now = about.volumeAvailableCapacity, all > 0 else { return nil }
        let free = max(Int64(now), about.volumeAvailableCapacityForImportantUsage ?? 0)                    // (what Finder says is free)
        return Room(free: free, all: Int64(all), spare: free - Int64(now))
    }

    static func size(_ path: String, shut: Set<String> = [], stop: () -> Bool = { false }) -> Int64 {
        let walk = Walk(root: path, deep: 0)
        walk.shut = shut
        return walk.part(path, stop)
    }
}

/// One use of it is one walk.
final class Walk: @unchecked Sendable {
    let began = Date()
    let root: String, home: String, deep: Int                             // folders this many levels down are remembered
    var shut: Set<String> = [], big: Int64 = 100_000_000, twin: Int64 = 1_000_000
    private(set) var sizes: [String: Int64] = [:], files: [Found] = [], unseen: [String] = []
    private(set) var alike: [Int64: [String]] = [:]         // size: files outside Library that could be the same
    private(set) var total: Int64 = 0
    private var links = Set<UInt64>()                       // files with several names count once
    private let lock = NSLock()

    init(root: String, home: String = NSHomeDirectory(), deep: Int = 4) { (self.root, self.home, self.deep) = (Rules.tidy(root), Rules.tidy(home), deep) }

    /// All of `root`, several folders at a time. `told` hears, from any thread, how much was found and where it is.
    func all(told: @escaping (Int64, String) -> Void = { _, _ in }, stop: @escaping () -> Bool = { false }) {
        var jobs: [String] = [], tops: [String] = [root]
        for level in 0..<4 {                                // the folders four levels down are the pieces of work: one big folder is shared by all
            var next: [String] = []
            for folder in tops {
                var here: Int64 = 0
                for (path, about) in Self.list(folder) {
                    if about.st_mode & S_IFMT == S_IFDIR {
                        if about.st_flags & Self.dataless != 0 { continue }
                        if path == "/System/Volumes" { continue }                        // (the same files under a second name)
                        if shut.contains(path) { unseen.append(path); continue }
                        let name = (path as NSString).lastPathComponent
                        if level == 3 || Self.isPackage(path) || name.hasPrefix(".") || name == "node_modules" { jobs.append(path) } else { next.append(path) }
                    } else { here += count(path, about, inPackage: false) }
                }
                add(here, to: folder)
            }
            tops = next
        }
        let queue = jobs
        var at = 0
        DispatchQueue.concurrentPerform(iterations: min(6, max(2, ProcessInfo.processInfo.activeProcessorCount - 2))) { _ in
            while !stop() {
                lock.lock()
                guard at < queue.count else { return lock.unlock() }
                let job = queue[at]
                at += 1
                lock.unlock()
                let size = part(job, stop)
                add(size, to: (job as NSString).deletingLastPathComponent)
                lock.lock(); let now = total; lock.unlock()
                told(now, job)
            }
        }
        files.sort { $0.size > $1.size }
        alike = alike.filter { $0.value.count > 1 }
    }

    private static let dataless: UInt32 = 0x4000_0000
    private static func isPackage(_ path: String) -> Bool { Disk.packages.contains((path as NSString).pathExtension.lowercased()) }

    static func list(_ folder: String) -> [(String, stat)] {
        guard let open = opendir(folder) else { return [] }
        defer { closedir(open) }
        var all: [(String, stat)] = []
        while let entry = readdir(open) {
            let name = withUnsafePointer(to: &entry.pointee.d_name) { $0.withMemoryRebound(to: CChar.self, capacity: 1024) { String(cString: $0) } }
            if name == "." || name == ".." { continue }
            var about = stat()
            let path = folder == "/" ? "/" + name : folder + "/" + name
            if lstat(path, &about) == 0 { all.append((path, about)) }
        }
        return all
    }

    /// A folder and all folders above it, up to the root, are bigger by this.
    private func add(_ size: Int64, to folder: String) {
        lock.lock()
        defer { lock.unlock() }
        total += size
        var place = folder
        while Rules.inside(place, root) || root == "/" {
            sizes[place, default: 0] += size
            if place == root || place == "/" { break }
            place = (place as NSString).deletingLastPathComponent
        }
    }

    /// What was found in `old` is in `new` now. -> the big files in it
    func moved(_ old: String, _ new: String) -> [Found] {
        lock.lock()
        defer { lock.unlock() }
        var all: [Found] = []
        for n in files.indices where Rules.inside(files[n].path, old) {
            files[n].path = new + files[n].path.dropFirst(old.count)
            all.append(files[n])
        }
        return all
    }

    /// Something was taken away: every folder it was in is smaller. (Those too far down to be known stay unknown, and are measured when shown.)
    func drop(_ path: String, _ size: Int64) {
        lock.lock()
        defer { lock.unlock() }
        total -= size
        if sizes.removeValue(forKey: path) != nil {         // (a new one of that name has nothing to do with what was in the old one)
            let below = path + "/"
            sizes = sizes.filter { !$0.key.hasPrefix(below) }
        }
        var place = path
        while place != root, place.count > 1 {
            place = (place as NSString).deletingLastPathComponent
            if let old = sizes[place] { sizes[place] = old - size }
        }
    }

    /// What apps keep, whoever's it is: two of the same there are both needed.
    private func isLibrary(_ path: String) -> Bool {
        if path.hasPrefix(home + "/Library/") || path.hasPrefix("/Library/") || path.hasPrefix("/System/") { return true }
        let parts = path.split(separator: "/", maxSplits: 3)
        return parts.count > 3 && parts[0] == "Users" && parts[2] == "Library"
    }

    /// What one file takes; the big ones and possible twins are noted.
    private func count(_ path: @autoclosure () -> String, _ about: stat, inPackage: Bool, forTwins: Bool = true) -> Int64 {
        let size = Int64(about.st_blocks) * 512
        guard about.st_mode & S_IFMT == S_IFREG else { return size }
        if about.st_nlink > 1 {
            lock.lock()
            defer { lock.unlock() }
            guard links.insert(about.st_ino ^ (UInt64(UInt32(bitPattern: about.st_dev)) << 48)).inserted else { return 0 }
        }
        guard deep > 0, !inPackage, size > 0 else { return size }
        let long = Int64(about.st_size)
        if size >= big {
            let date = Date(timeIntervalSince1970: Double(max(about.st_mtimespec.tv_sec, about.st_atimespec.tv_sec)))
            let one = Found(path: path(), size: size, date: date)
            lock.lock(); files.append(one); lock.unlock()
        }
        if forTwins, long >= twin, about.st_nlink == 1 {
            let name = path()
            if !isLibrary(name) { lock.lock(); alike[long, default: []].append(name); lock.unlock() }
        }
        return size
    }

    /// One folder (or file) with all that is in it, on this thread.
    func part(_ top: String, _ stop: () -> Bool = { false }) -> Int64 {
        guard let name = strdup(top) else { return 0 }
        defer { free(name) }
        var names: [UnsafeMutablePointer<CChar>?] = [name, nil]
        guard let tree = fts_open(&names, FTS_PHYSICAL | FTS_NOCHDIR | FTS_XDEV, nil) else { return 0 }
        defer { fts_close(tree) }
        let above = root == "/" ? 0 : root.utf8.reduce(0) { $0 + ($1 == 47 ? 1 : 0) }
        let base = top.utf8.reduce(0) { $0 + ($1 == 47 ? 1 : 0) } - above               // how far down `top` is
        var totals: [Int64] = [], packages = 0, hidden = 0, all: Int64 = 0, seen = 0
        while let entry = fts_read(tree) {
            seen += 1
            if seen & 1023 == 0, stop() { break }
            let level = base + Int(entry.pointee.fts_level)
            func path() -> String { String(cString: entry.pointee.fts_path) }
            func leaf() -> String { withUnsafePointer(to: &entry.pointee.fts_name) { $0.withMemoryRebound(to: CChar.self, capacity: 1024) { String(cString: $0) } } }
            switch Int32(entry.pointee.fts_info) {
            case FTS_D:
                if let about = entry.pointee.fts_statp, about.pointee.st_flags & Self.dataless != 0 { fts_set(tree, entry, FTS_SKIP); totals.append(0); continue }
                if !shut.isEmpty, level < 5, shut.contains(path()) {
                    lock.lock(); unseen.append(path()); lock.unlock()
                    fts_set(tree, entry, FTS_SKIP)
                }
                totals.append(0)
                let short = deep > 0 ? leaf() : ""
                if packages > 0 || Self.isPackage(short) { packages += 1 }
                if hidden > 0 || short.hasPrefix(".") || short == "node_modules" { hidden += 1 }
            case FTS_DP, FTS_DNR:
                if Int32(entry.pointee.fts_info) == FTS_DNR { lock.lock(); unseen.append(path()); lock.unlock() }
                let size = totals.popLast() ?? 0
                if totals.isEmpty { all += size } else { totals[totals.count - 1] += size }
                if deep > 0, level <= deep, size > 0 { let place = path(); lock.lock(); sizes[place, default: 0] += size; lock.unlock() }
                if packages == 1, size >= big {
                    let one = Found(path: path(), size: size, date: entry.pointee.fts_statp.map { Date(timeIntervalSince1970: Double($0.pointee.st_mtimespec.tv_sec)) })
                    lock.lock(); files.append(one); lock.unlock()
                }
                if packages > 0 { packages -= 1 }
                if hidden > 0 { hidden -= 1 }
            case FTS_F, FTS_SL, FTS_SLNONE, FTS_DEFAULT:
                guard let about = entry.pointee.fts_statp else { continue }
                let size = count(path(), about.pointee, inPackage: packages > 0, forTwins: hidden == 0)
                if totals.isEmpty { all += size } else { totals[totals.count - 1] += size }
            default: continue
            }
        }
        while let size = totals.popLast() { if totals.isEmpty { all += size } else { totals[totals.count - 1] += size } }      // (stopped on the way)
        return all
    }
}
