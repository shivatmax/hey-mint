// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Taking things away, and back. Everything goes to the Trash and is written down (`receipts.json` in the app's folder), so that it can
// be put back where it was, and so that "Free the space" deletes only what Mint Clean itself put there, never the rest of the Trash.

import Foundation
import UniformTypeIdentifiers

/// file: its number on the disk, whatever it is called. folders: the same of the folder it was in, and of those above.
struct Moved: Codable, Equatable { var from: String, to: String, size: Int64, file: UInt64, folders: [UInt64]? = nil }

struct Receipt: Codable, Identifiable, Equatable {
    var id = UUID().uuidString
    var when = Date()
    var title: String
    var moved: [Moved] = []
    var gone: Int64 = 0                              // deleted for good
    var finder: [String]? = nil                      // what Finder moved: only Finder can take it out of the Trash again
    var size: Int64 { moved.reduce(0) { $0 + $1.size } }
}

/// One thing that is to go. `known`: how big it is, if somebody looked.
/// `byFinder`: what only Finder takes out properly. `after`: only once this has gone (an app's files, after the app).
struct Load { var path: String, size: Int64, atOnce = false, byFinder = false, after = "" }

struct Outcome {
    var receipt: Receipt
    var left: [(path: String, why: String)] = []     // still there
    var locked: [Load] = []                          // still there: for Finder, which can ask for the password
    var byFinder: Int64 = 0                          // what Finder then put into the Trash
    var all: Int64 { receipt.size + receipt.gone + byFinder }
}

final class Bin: @unchecked Sendable {
    let rules: Rules
    private let store: URL, trash: (URL) throws -> URL?
    private let lock = NSLock()
    private(set) var receipts: [Receipt] = []
    /// All that Mint Clean ever gave back.
    private(set) var back: Int64 = 0

    private struct Kept: Codable { var receipts: [Receipt], back: Int64 }

    init(rules: Rules, folder: URL, trash: @escaping (URL) throws -> URL? = Bin.toTrash) {
        (self.rules, self.trash) = (rules, trash)
        store = folder.appendingPathComponent("receipts.json")
        if let data = try? Data(contentsOf: store), let kept = try? JSONDecoder().decode(Kept.self, from: data) { (receipts, back) = (kept.receipts, kept.back) }
    }
    static func toTrash(_ url: URL) throws -> URL? {
        var out: NSURL?
        try FileManager.default.trashItem(at: url, resultingItemURL: &out)
        return out as URL?
    }

    /// Every receipt with something still in the Trash stays, however many.
    @discardableResult private func save() -> Bool {
        let last = Set(receipts.filter(\.moved.isEmpty).suffix(12).map(\.id))
        receipts.removeAll { $0.moved.isEmpty && !last.contains($0.id) }
        guard let data = try? JSONEncoder().encode(Kept(receipts: receipts, back: back)) else { return false }
        try? FileManager.default.createDirectory(at: store.deletingLastPathComponent(), withIntermediateDirectories: true)
        return (try? data.write(to: store, options: .atomic)) != nil
    }
    @discardableResult private func keep(_ receipt: Receipt) -> Bool {
        if let n = receipts.firstIndex(where: { $0.id == receipt.id }) { receipts[n] = receipt } else { receipts.append(receipt) }
        return save()
    }

    private static func about(_ path: String) -> stat? {
        var about = stat()
        return lstat(path, &about) == 0 ? about : nil
    }

    /// Mint ends: whatever goes on stops after the thing it is at, and what went is written down.
    func halt() {
        ended = true
        lock.lock()
        lock.unlock()
    }
    private var ended = false

    /// `more`: the receipt of what went before it, to add to.
    func take(_ loads: [Load], title: String, more: Receipt? = nil, told: (Double) -> Void = { _ in }) -> Outcome {
        lock.lock()
        defer { lock.unlock() }
        var out = Outcome(receipt: more ?? Receipt(title: title)), saved = Date.distantPast, fresh = false
        var writes = loads.allSatisfy(\.atOnce) || self.save()                             // what can't be written down could not be put back
        func save(_ now: Bool) {
            guard fresh, now || Date().timeIntervalSince(saved) > 0.3 else { return }
            writes = keep(out.receipt)
            (saved, fresh) = (Date(), false)
        }
        let sorted = loads.filter { !$0.atOnce } + loads.filter(\.atOnce)                  // (deleting can take long: what can be put back is written down before)
        for (n, load) in sorted.enumerated() where !ended {
            defer { told(Double(n + 1) / Double(sorted.count)) }
            guard let about = Self.about(load.path) else { continue }                      // (it went by itself: fine)
            if let why = rules.why(load.path) { out.left.append((load.path, why)); continue }
            if !load.after.isEmpty, Self.about(load.after) != nil { out.left.append((load.path, "The app is still there")); continue }
            if !load.atOnce, !writes { out.left.append((load.path, "Mint Clean couldn't write down where it was")); continue }
            if about.st_mode & S_IFMT == S_IFDIR, let why = rules.hides(load.path) { out.left.append((load.path, why)); continue }
            let isLink = about.st_mode & S_IFMT == S_IFLNK                                 // (Finder would take what it leads to)
            if load.byFinder { if isLink { out.left.append((load.path, "It is only a link")) } else { out.locked.append(load) }; continue }
            do {
                if load.atOnce {
                    save(true)
                    try FileManager.default.removeItem(atPath: load.path)
                    out.receipt.gone += load.size
                    back += load.size
                    fresh = true
                } else if case let folders = Self.folders(load.path), let to = try trash(URL(fileURLWithPath: load.path)) {
                    out.receipt.moved.append(Moved(from: Rules.tidy(load.path), to: to.path, size: load.size, file: about.st_ino, folders: folders))
                    fresh = true
                    save(false)
                }
            } catch {
                if load.atOnce {                                                           // (a part of it may be gone)
                    guard Self.about(load.path) != nil else { continue }
                    let went = max(0, load.size - Disk.size(load.path))
                    out.receipt.gone += went
                    back += went
                    fresh = true
                    out.left.append((load.path, "macOS couldn't delete all of it"))
                    continue
                }
                if Self.isRefused(error), !isLink { out.locked.append(load) } else { out.left.append((load.path, "macOS couldn't move it")) }
            }
        }
        save(true)
        return out
    }
    /// What Finder took for us, on the same receipt.
    func note(_ receipt: Receipt) {
        lock.lock()
        defer { lock.unlock() }
        keep(receipt)
    }
    private static func isRefused(_ error: Error) -> Bool {
        var one: NSError? = error as NSError
        while let now = one {
            if now.domain == NSPOSIXErrorDomain, [Int(EPERM), Int(EACCES)].contains(now.code) { return true }
            if now.domain == NSCocoaErrorDomain, [NSFileWriteNoPermissionError, NSFileReadNoPermissionError].contains(now.code) { return true }
            one = now.userInfo[NSUnderlyingErrorKey] as? NSError
        }
        return false
    }

    /// Is what we put into the Trash still that, and still there?
    private func isOurs(_ one: Moved) -> Bool {
        guard one.to.split(separator: "/").contains(where: { $0 == ".Trash" || $0 == ".Trashes" }), let about = Self.about(one.to) else { return false }
        return about.st_ino == one.file
    }

    /// It surely isn't there any more. (macOS may also just not let us look.)
    private func isLost(_ one: Moved) -> Bool {
        if Self.isAway(one.to) || isOurs(one) { return false }
        errno = 0
        return Self.about(one.to) != nil || errno == ENOENT || errno == ENOTDIR
    }
    /// Is the disk it was on away for now?
    private static func isAway(_ path: String) -> Bool {
        let parts = path.split(separator: "/")
        return parts.count > 1 && parts[0] == "Volumes" && about("/Volumes/" + parts[1]) == nil
    }

    /// put: where each is now. too: folders that came back because something was in them. left: something new is there, or its disk is away. lost: no longer in the Trash. finder: in the Trash, but only Finder can take it out.
    struct Back { var done = 0, put: [Put] = [], left: [String] = [], lost = 0, finder: [String] = [], gone: Int64 = 0, too: [String] = [] }

    struct Put { var one: Moved, place: String, when: Date }

    /// Back where they were.
    func putBack(_ id: String) -> Back {
        lock.lock()
        defer { lock.unlock() }
        guard var receipt = receipts.first(where: { $0.id == id }) else { return Back(lost: 1) }
        var out = Back(finder: receipt.finder ?? [], gone: receipt.gone), left: [Moved] = []
        for one in receipt.moved.sorted(by: { $0.from.utf8.count < $1.from.utf8.count }) {                   // (a folder before what was in it)
            if isLost(one) { out.lost += 1; continue }
            guard isOurs(one), !Self.isAway(one.from) else { left.append(one); continue }
            let folder = (one.from as NSString).deletingLastPathComponent
            bringFolder(of: one, &out)
            try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)
            guard let place = ([one.from] + beside(one)).first(where: Self.isFree), renamex_np(one.to, place, UInt32(RENAME_EXCL)) == 0 else { left.append(one); continue }
            out.done += 1
            out.put.append(Put(one: one, place: place, when: receipt.when))
        }
        receipt.moved = left
        out.left = left.map(\.from)
        if left.isEmpty { receipts.removeAll { $0.id == id }; save() } else { keep(receipt) }
        return out
    }

    /// The folder it was in, or one above that, went to the Trash later, by us: that very folder comes back first, if its place is free.
    /// (Made anew, it would be in the way of the real one.)
    private func bringFolder(of one: Moved, _ out: inout Back) {
        var folder = (one.from as NSString).deletingLastPathComponent
        for number in one.folders ?? [] {
            guard Self.about(folder) == nil else { return }
            if bring(folder, number, &out) { return }
            folder = (folder as NSString).deletingLastPathComponent
        }
    }
    /// Is this very folder in the Trash, or in something there? -> then there is nothing more to look for.
    private func bring(_ folder: String, _ number: UInt64, _ out: inout Back) -> Bool {
        for n in receipts.indices {
            guard let outer = receipts[n].moved.first(where: { outer in
                guard Rules.inside(folder, outer.from), isOurs(outer), let about = Self.about(outer.to + folder.dropFirst(outer.from.count)) else { return false }
                return about.st_ino == number
            }) else { continue }
            guard Self.isFree(outer.from) else { return true }
            bringFolder(of: outer, &out)
            try? FileManager.default.createDirectory(atPath: (outer.from as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
            guard renamex_np(outer.to, outer.from, UInt32(RENAME_EXCL)) == 0 else { return true }
            receipts[n].moved.removeAll { $0 == outer }
            out.put.append(Put(one: outer, place: outer.from, when: receipts[n].when))
            out.too.append((outer.from as NSString).lastPathComponent)
            return true
        }
        return false
    }
    /// The numbers of the folder something is in, and of all above it.
    private static func folders(_ path: String) -> [UInt64] {
        var all: [UInt64] = [], place = (Rules.tidy(path) as NSString).deletingLastPathComponent
        while place.count > 1, let about = about(place) { all.append(about.st_ino); place = (place as NSString).deletingLastPathComponent }
        return all
    }

    /// Something new is there: in the user's own folders the old one comes back next to it, as "Trip (put back)". Nothing is ever replaced
    /// or mixed. An app's data has no use beside it, so that stays in the Trash.
    private func beside(_ one: Moved) -> [String] {
        let path = one.from
        let parts = path.dropFirst(Rules.inside(path, rules.home) ? rules.home.count + 1 : 1).split(separator: "/")
        guard let first = parts.first, !first.hasPrefix("."), !["library", "applications"].contains(first.lowercased()) else { return [] }
        let folder = (path as NSString).deletingLastPathComponent, name = (path as NSString).lastPathComponent
        let isFolder = Self.about(one.to).map { $0.st_mode & S_IFMT == S_IFDIR } ?? false
        var end = (name as NSString).pathExtension                                                          // ("Backup 26.12" is a folder's whole name, "Letter.rtfd" isn't)
        if isFolder, !Disk.packages.contains(end.lowercased()), UTType(filenameExtension: end, conformingTo: .package)?.isDynamic ?? true { end = "" }
        var start = end.isEmpty ? name : (name as NSString).deletingPathExtension
        while start.utf8.count + end.utf8.count > 235, !start.isEmpty { start.removeLast() }                 // (a name has 255 at most)
        return (1...50).map { folder + "/" + start + ($0 == 1 ? " (put back)" : " (put back \($0))") + (end.isEmpty ? "" : "." + end) }
    }
    private static func isFree(_ path: String) -> Bool {
        errno = 0
        return about(path) == nil && errno == ENOENT
    }

    /// Deletes for good what this receipt put into the Trash: only that. -> how much, and is any of it still there?
    func free(_ id: String, told: (Double) -> Void = { _ in }) -> (size: Int64, left: Int) {
        lock.lock()
        defer { lock.unlock() }
        guard var receipt = receipts.first(where: { $0.id == id }) else { return (0, 0) }
        var size: Int64 = 0, left: [Moved] = []
        for (n, one) in receipt.moved.enumerated() {
            if ended { left.append(one); continue }
            defer { told(Double(n + 1) / Double(receipt.moved.count)) }
            if isLost(one) { continue }
            guard isOurs(one) else { left.append(one); continue }                                            // (the user emptied the Trash, or took it out)
            try? FileManager.default.removeItem(atPath: one.to)
            if Self.about(one.to) == nil { size += one.size; continue }
            var rest = one                                                                                   // (a part of it may be gone)
            rest.size = min(one.size, Disk.size(one.to))
            size += one.size - rest.size
            left.append(rest)
        }
        receipt.moved = left
        receipt.gone += size
        back += size
        keep(receipt)
        return (size, left.count)
    }

    /// All that can still be put back or freed, the newest first. What the user took out of the Trash or emptied is forgotten.
    func open() -> [Receipt] {
        lock.lock()
        defer { lock.unlock() }
        let all = receipts.map { receipt -> Receipt in
            var receipt = receipt
            receipt.moved.removeAll(where: isLost)
            return receipt
        }.filter { !$0.moved.isEmpty }
        if all != receipts { receipts = all; save() }
        return all.reversed()
    }
}

/// What only an administrator may remove: Finder does it, and asks for the password itself. Mint never sees it.
enum Finder {
    static func trash(_ paths: [String]) -> Bool {
        let script = "on run all\nset these to {}\nrepeat with one in all\nset end of these to (POSIX file (one as text)) as alias\nend repeat\ntell application \"Finder\" to delete these\nend run"
        return ask(["-e", script, "--"] + paths, seconds: 180)
    }
    static func showTrash() { _ = ask(["-e", "tell application \"Finder\"\nopen trash\nactivate\nend tell"], seconds: 10) }

    private static func ask(_ words: [String], seconds: Double) -> Bool {
        let ask = Process()
        ask.executableURL = URL(fileURLWithPath: "/usr/bin/osascript")
        ask.arguments = words
        (ask.standardInput, ask.standardOutput, ask.standardError) = (FileHandle.nullDevice, FileHandle.nullDevice, FileHandle.nullDevice)
        guard (try? ask.run()) != nil else { return false }
        let late = DispatchWorkItem { if ask.isRunning { ask.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + seconds, execute: late)
        ask.waitUntilExit()
        late.cancel()
        return ask.terminationStatus == 0
    }
}
