// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What the window and the small panels show, and what their buttons do. All of it on the main thread; the work itself is not.

import AppKit
import SwiftUI

enum Say {
    static func bytes(_ size: Int64) -> String { size < 1000 ? "0 KB" : ByteCountFormatter.string(fromByteCount: size, countStyle: .file) }
    static func memory(_ size: Int64) -> String { ByteCountFormatter.string(fromByteCount: size, countStyle: .memory) }
    static func ago(_ date: Date, now: Date = Date()) -> String {
        let minutes = Int(now.timeIntervalSince(date) / 60)
        if minutes < 2 { return "just now" }
        if minutes < 60 { return "\(minutes) minutes ago" }
        if minutes < 120 { return "an hour ago" }
        if minutes < 48 * 60 { return "\(minutes / 60) hours ago" }
        if minutes < 60 * 24 * 60 { return "\(minutes / 1440) days ago" }
        if minutes < 730 * 24 * 60 { return "\(minutes / 43200) months ago" }
        return "years ago"
    }
    /// A reason inside a sentence: "It is open" -> "it is open", but "macOS..." and "Mint..." as they are.
    static func inside(_ words: String) -> String { words.hasPrefix("macOS") || words.hasPrefix("Mint") ? words : words.prefix(1).lowercased() + words.dropFirst() }
    static func files(_ count: Int) -> String { count == 1 ? "1 file" : "\(count) files" }
    /// A path as people know it: "Documents ▸ Trip"
    static func place(_ path: String, home: String = NSHomeDirectory()) -> String {
        let folder = (path as NSString).deletingLastPathComponent
        let short = folder == home ? "Home" : folder.hasPrefix(home + "/") ? String(folder.dropFirst(home.count + 1)) : String(folder.dropFirst())
        return short.split(separator: "/").joined(separator: " ▸ ")
    }
}

/// Raised by the main thread to end a piece of work.
final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var up = false
    var isUp: Bool { lock.lock(); defer { lock.unlock() }; return up }
    func raise() { lock.lock(); up = true; lock.unlock() }
}

/// At most ten times a second to the main thread.
final class Ticker: @unchecked Sendable {
    private let lock = NSLock()
    private var last = 0.0
    func go(_ what: @escaping @MainActor () -> Void) {
        let now = ProcessInfo.processInfo.systemUptime
        lock.lock()
        let due = now - last > 0.1
        if due { last = now }
        lock.unlock()
        if due { DispatchQueue.main.async { MainActor.assumeIsolated(what) } }
    }
}

private func work<T>(_ job: @escaping () -> T, then: @escaping @MainActor (T) -> Void) {
    DispatchQueue.global(qos: .userInitiated).async {
        let done = job()
        DispatchQueue.main.async { MainActor.assumeIsolated { then(done) } }
    }
}

@MainActor
final class Model: ObservableObject {
    enum Page: String, CaseIterable, Identifiable {
        case home, clean, storage, apps, memory, trash
        var id: String { rawValue }
        var title: String { switch self { case .home: "Your Mac"; case .clean: "Clean up"; case .storage: "Storage"; case .apps: "Apps"; case .memory: "Memory"; case .trash: "Put back" } }
        var symbol: String { switch self { case .home: "laptopcomputer"; case .clean: "bubbles.and.sparkles.fill"; case .storage: "internaldrive.fill"; case .apps: "square.grid.2x2.fill"; case .memory: "memorychip.fill"; case .trash: "arrow.uturn.backward" } }
    }
    struct Note: Equatable { var words: String, receipt: String? = nil, id = UUID() }

    @Published var page = Page.home { didSet { if page != oldValue { opened() } } }
    @Published var room = Disk.room()
    @Published var memory = Memory.now()
    @Published var seesAll = Disk.seesAll
    @Published var back: Int64 = 0
    @Published var note: Note?
    @Published private(set) var open: [Receipt] = []              // what can still be put back
    @Published private(set) var busy = 0                          // while something is being moved: the window may close, the work goes on

    let bin: Bin, home: String, finder: ([String]) -> Bool
    let clean: Cleaning, storage: Storage, apps: Uninstall, eaters: Eaters
    var after = "trash", idle = 3.0, keep: Set<String> = [], used: [String: Date] = [:]
    var mine: (String) -> Void = { _ in }                        // the app with this identifier is taken away by us
    var free: () -> Void = {}                                    // nothing is being moved any more

    @Published var theme = Tone.theme.key
    private var light = ""

    init(folder: URL, home: String = NSHomeDirectory(), trash: @escaping (URL) throws -> URL? = Bin.toTrash, finder: @escaping ([String]) -> Bool = Finder.trash) {
        self.finder = finder
        self.home = Rules.tidy(home)
        bin = Bin(rules: Junk(home: home).rules, folder: folder, trash: trash)
        (clean, storage, apps, eaters) = (Cleaning(), Storage(home: Rules.tidy(home)), Uninstall(), Eaters())
        (clean.model, storage.model, apps.model, eaters.model) = (self, self, self, self)
        back = bin.back
    }
    func take(_ settings: Settings) {
        after = settings.choice("after") == "now" ? "now" : "trash"
        idle = Double(settings.choice("idle")) ?? 3
        keep = Set(settings.apps("keep"))
        Tone.theme = Theme.of(settings.choice("theme"))
        theme = Tone.theme.key
        light = settings.choice("look")
        if let data = settings.choice("used").data(using: .utf8), let times = try? JSONDecoder().decode([String: Double].self, from: data) { used = times.mapValues { Date(timeIntervalSince1970: $0) } }
    }
    /// nil: as the Mac is.
    var appearance: NSAppearance? { light == "dark" ? NSAppearance(named: .darkAqua) : light == "light" ? NSAppearance(named: .aqua) : nil }
    var shut: Set<String> { seesAll ? [] : Disk.shut(home: home) }

    func look() {
        (memory, seesAll, back) = (Memory.now(), Disk.seesAll, bin.back)
        work({ Disk.room() }) { room in if let room { self.room = room } }
        if busy < 2 { list() }
        if page == .memory { eaters.watch() }
    }
    private func list() {
        let bin = bin; work({ bin.open() }) { open in
            if open != self.open { self.open = open }
            self.clean.sync()
        }
    }
    func opened() {
        note = nil
        if page == .apps, apps.all.isEmpty { apps.look() }
        look()
    }

    /// While something is on its way the window may close: this program stays until it is done.
    func hold() { busy += 1 }
    func letGo() {
        busy -= 1
        if busy == 0 { list(); free() }
    }

    /// Moves or deletes, off the main thread, and says how it went.
    func remove(_ loads: [Load], title: String, told: @escaping @MainActor (Double) -> Void = { _ in }, then: @escaping @MainActor (Outcome) -> Void) {
        hold()
        let ticker = Ticker(), bin = bin, finder = finder
        work({ () -> Outcome in
            var out = Outcome(receipt: Receipt(title: title)), done = 0
            for some in [loads.filter(\.after.isEmpty), loads.filter { !$0.after.isEmpty }] where !some.isEmpty {       // (an app first, then its files)
                var one = bin.take(some, title: title, more: out.receipt) { part in ticker.go { told((Double(done) + part * Double(some.count)) / Double(loads.count)) } }
                done += some.count
                if !one.locked.isEmpty {                          // (one question by macOS for all of them)
                    _ = finder(one.locked.map(\.path))
                    let went = one.locked.filter { access($0.path, F_OK) != 0 }
                    for load in one.locked where access(load.path, F_OK) == 0 { one.left.append((load.path, "It needs an administrator")) }
                    if !went.isEmpty {
                        one.byFinder = went.reduce(0) { $0 + $1.size }
                        one.receipt.finder = (one.receipt.finder ?? []) + went.map { ($0.path as NSString).lastPathComponent }
                        if !one.receipt.moved.isEmpty { bin.note(one.receipt) }
                    }
                }
                (out.receipt, out.left, out.byFinder) = (one.receipt, out.left + one.left, out.byFinder + one.byFinder)
            }
            return out
        }) { out in
            self.look()
            then(out)
            self.letGo()
        }
    }
    private var undoing: Set<String> = []
    func putBack(_ id: String, then: @escaping @MainActor (Bin.Back) -> Void = { _ in }) {
        guard undoing.insert(id).inserted else { return }             // (a second click)
        hold()
        let bin = bin
        work({ bin.putBack(id) }) { back in
            self.undoing.remove(id)
            self.look()
            self.note = Note(words: Self.words(back))
            if !self.apps.all.isEmpty { self.apps.look() }
            if self.apps.ghosts != nil { self.apps.haunt() }
            self.storage.returned(back.put)
            then(back)
            self.letGo()
        }
    }
    nonisolated static func words(_ back: Bin.Back) -> String {
        let new = back.put.filter { $0.place != $0.one.from }.map { ($0.place as NSString).lastPathComponent }
        let too = back.too.isEmpty ? "" : " The folder it was in came back, too: \(back.too.joined(separator: ", "))."
        let ways = [back.left.isEmpty ? nil : "\(Say.files(back.left.count)) stayed in the Trash: something new is there already, or its disk is away.",
                    new.first.map { new.count == 1 ? "Something new has its name, so it is next to it: \($0)." : "Something new has their names, so \(new.count) are next to it, like \($0)." },
                    back.finder.first.map { "\($0) is still in the Trash. macOS lets only you take it out there." },
                    back.lost == 0 ? nil : "\(Say.files(back.lost)) can't come back: not in the Trash any more."].compactMap { $0 }
        if ways.isEmpty { return (back.gone > 0 ? "Back where it was. What was deleted at once is made again when it is needed." : "Back where it was.") + too }
        return (back.done > new.count ? "The rest is back. " : "") + ways.joined(separator: " ") + too
    }
    func freeUp(_ id: String, then: @escaping @MainActor (Int64, Int) -> Void) {
        hold()
        let bin = bin
        work({ bin.free(id) }) { size, left in
            self.look()
            then(size, left)
            self.letGo()
        }
    }
    /// For good, all of these. From the page Put back.
    func freeAll(_ some: [Receipt]) {
        hold()
        let bin = bin
        work({ some.map { bin.free($0.id) } }) { all in
            self.look()
            let left = all.reduce(0) { $0 + $1.1 }
            self.note = Note(words: "\(Say.bytes(all.reduce(0) { $0 + $1.0 })) is free again." + (left > 0 ? " macOS kept some of it in the Trash: empty the Trash for that." : ""))
            self.letGo()
        }
    }
    func openAccess() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.settings.PrivacySecurity.extension?Privacy_AllFiles") { NSWorkspace.shared.open(url) }
    }
    nonisolated static func who() -> [Who] {
        let runs = Set(NSWorkspace.shared.runningApplications.compactMap(\.bundleIdentifier))
        let here = Apps().all().map { Who(id: $0.bundle, name: $0.name, runs: runs.contains($0.bundle)) }, ids = Set(here.map(\.id))
        // and what runs from somewhere else
        return here + NSWorkspace.shared.runningApplications.compactMap { app in app.bundleIdentifier.flatMap { ids.contains($0) ? nil : Who(id: $0, name: app.localizedName ?? $0, runs: true) } }
    }
}

// --- clean up

@MainActor
final class Cleaning: ObservableObject {
    enum Stage { case idle, looking, found, cleaning, done }
    @Published var stage = Stage.idle
    @Published var heaps: [Heap] = []
    @Published var picked: Set<String> = []
    @Published var open: Set<String> = []
    @Published var now = ""
    @Published var part = 0.0
    @Published var receipt = ""
    @Published var inTrash: Int64 = 0
    @Published var gone: Int64 = 0
    @Published var left = 0
    private(set) var why = ""                         // what stayed, stayed for this reason
    @Published var helped = false
    private(set) var opened: [String] = []
    private var listed = ""                         // this receipt was on the page Put back
    weak var model: Model!
    private var flag = Flag()

    var all: Int64 { heaps.reduce(0) { $0 + $1.size } }
    var chosen: [Item] { heaps.flatMap(\.items).filter { picked.contains($0.id) } }
    var size: Int64 { chosen.reduce(0) { $0 + $1.size } }
    /// How much of what is picked is deleted at once, and how much goes to the Trash.
    var atOnce: Int64 { model.after == "now" ? chosen.filter(\.again).reduce(0) { $0 + $1.size } : 0 }
    var forGood: Bool { atOnce > 0 && atOnce == size }
    var how: String {
        if chosen.isEmpty { return "" }
        if forGood { return "Deleted at once, as you chose in Settings." }
        return atOnce > 0 ? "\(Say.bytes(atOnce)) is deleted at once, as you chose in Settings. \(Say.bytes(size - atOnce)) goes to the Trash." : "It goes to the Trash first."
    }

    func look(_ kinds: [Heap.Kind] = Heap.Kind.allCases) {
        guard stage != .looking, stage != .cleaning else { return }
        flag = Flag()
        (stage, heaps, picked, now, open, helped) = (.looking, [], [], "", [], false)
        let flag = flag, ticker = Ticker(), home = model.home, shut = model.shut
        work({ Junk(home: home, apps: Model.who(), shut: shut).look(kinds, told: { kind, _ in ticker.go { self.now = Heap(kind: kind, items: []).title } }, stop: { flag.isUp }) }) { heaps in
            guard flag === self.flag else { return }
            self.show(flag.isUp ? [] : heaps)
        }
    }
    func show(_ heaps: [Heap]) {
        self.heaps = heaps
        picked = Set(heaps.flatMap(\.items).filter(\.on).map(\.id))
        stage = flag.isUp ? .idle : .found
    }
    func stop(ifLooking only: Bool = false) { if !only || stage == .looking { flag.raise(); stage = .idle } }

    func tick(_ heap: Heap) {
        let easy = heap.easy.map(\.id)
        if easy.isEmpty, picked.isDisjoint(with: heap.items.map(\.id)) { open.insert(heap.id); return }      // (nothing here is sure: look and choose)
        if easy.allSatisfy(picked.contains) { picked.subtract(heap.items.map(\.id)) } else { picked.formUnion(easy) }
    }
    /// Another panel took some of it: that isn't offered twice.
    func refresh() {
        guard stage == .found else { return }
        heaps = heaps.compactMap { heap in
            let items = heap.items.filter { $0.paths.contains { access($0, F_OK) == 0 } }
            return items.isEmpty ? nil : Heap(kind: heap.kind, items: items)
        }
        picked.formIntersection(heaps.flatMap(\.items).map(\.id))
    }
    func tick(_ id: String) { if picked.contains(id) { picked.remove(id) } else { picked.insert(id) } }

    func go() {
        guard stage == .found, !chosen.isEmpty else { return }
        let now = model.after == "now", running = Set(NSWorkspace.shared.runningApplications.compactMap(\.bundleIdentifier))
        var loads: [Load] = [], opened: [String] = []
        for item in chosen {
            for (n, path) in item.paths.enumerated() {
                let owner = item.owner(n)
                if item.on, !owner.isEmpty, running.contains(owner) {                                            // (started since it was looked at)
                    let name = item.apps.isEmpty ? item.title : NSRunningApplication.runningApplications(withBundleIdentifier: owner).first?.localizedName ?? owner
                    if !opened.contains(name) { opened.append(name) }
                    continue
                }
                loads.append(Load(path: path, size: n < item.sizes.count ? item.sizes[n] : n == 0 ? item.size : 0, atOnce: now && item.again))
            }
        }
        self.opened = opened
        (stage, part, helped) = (.cleaning, 0, false)
        model.remove(loads, title: "Clean up", told: { self.part = $0 }) { out in
            (self.receipt, self.inTrash, self.gone, self.left) = (out.receipt.id, out.receipt.moved.isEmpty ? 0 : max(out.receipt.size, 1), out.receipt.gone, out.left.count)
            self.why = Set(out.left.map(\.why)).count == 1 ? out.left[0].why : ""
            self.stage = .done
        }
    }
    func free() {
        guard inTrash > 0 else { return }
        (stage, part) = (.cleaning, 1)
        model.freeUp(receipt) { size, left in
            (self.gone, self.inTrash, self.helped) = (self.gone + size, 0, left > 0)
            self.stage = .done
        }
    }
    /// What was cleaned was put back or freed on another page or panel.
    func sync() {
        guard stage == .done, inTrash > 0 else { return }
        if let one = model.open.first(where: { $0.id == receipt }) { (listed, inTrash) = (receipt, max(one.size, 1)) } else if listed == receipt { (stage, inTrash) = (.idle, 0) }
    }
    func undo(then: @escaping @MainActor () -> Void = {}) { model.putBack(receipt) { _ in self.stage = .idle; then() } }
}

// --- storage

@MainActor
final class Storage: ObservableObject {
    enum Stage { case idle, looking, done }
    enum Tab: String, CaseIterable { case folders = "Folders", big = "Big files", twins = "Copies" }
    struct Row: Identifiable, Equatable { var path: String, name: String, size: Int64, isFolder: Bool; var id: String { path } }

    @Published var stage = Stage.idle
    @Published var tab = Tab.folders { didSet { if tab == .twins { compare() } } }
    @Published var total: Int64 = 0
    @Published var now = ""
    @Published var root: String
    @Published var folder = ""
    @Published var rows: [Row] = []
    @Published var filling = false
    @Published var big: [Found] = []
    @Published var unseen = 0
    @Published var twins: [Twins] = []
    @Published var compared = 0.0
    @Published var comparing = false
    @Published var didCompare = false
    @Published private var picks: [Tab: Set<String>] = [:]       // (each list has its own ticks)
    var picked: Set<String> { get { picks[tab] ?? [] } set { picks[tab] = newValue } }
    @Published var moreTwins = false
    weak var model: Model!
    private var walk: Walk?, flag = Flag(), turn = 0
    private var taken: Set<String> = []                          // taken off this walk since

    init(home: String) { root = home }

    func look(_ place: String? = nil) {
        guard stage != .looking else { return }
        if let place { root = Rules.tidy(place) }
        flag.raise()
        flag = Flag()
        if tab == .twins { tab = .folders }
        (stage, total, now, picks, twins, didCompare, comparing, compared) = (.looking, 0, "", [:], [], false, false, 0)
        let walk = Walk(root: root, home: model.home), flag = flag, ticker = Ticker()
        walk.shut = model.shut
        work({ walk.all(told: { size, path in ticker.go { (self.total, self.now) = (size, path) } }, stop: { flag.isUp }) }) {
            guard flag === self.flag else { return }
            guard !flag.isUp else { self.stage = .idle; return }
            self.took(walk)
        }
    }
    func took(_ walk: Walk) {
        (self.walk, total, unseen, taken) = (walk, walk.total, walk.unseen.count, [])
        big = Array(walk.files.prefix(300))
        (stage, rows) = (.done, [])
        open(root)
    }
    func stop(ifLooking only: Bool = false) {
        if comparing { flag.raise(); (comparing, tab) = (false, .folders) }
        if !only || stage == .looking { flag.raise(); stage = .idle }
    }

    func open(_ folder: String) {
        if folder != self.folder { rows = [] }
        self.folder = folder
        turn += 1
        let mine = turn, sizes = walk?.sizes ?? [:], shut = model.shut
        filling = true
        work({
            Walk.list(folder).compactMap { path, about -> Row? in
                let isFolder = about.st_mode & S_IFMT == S_IFDIR, name = (path as NSString).lastPathComponent
                if shut.contains(path) || about.st_flags & 0x4000_0000 != 0 { return nil }
                let size = isFolder ? sizes[path] ?? Disk.size(path, shut: shut) : Int64(about.st_blocks) * 512
                return size < 1000 ? nil : Row(path: path, name: name, size: size, isFolder: isFolder && !Disk.packages.contains((path as NSString).pathExtension.lowercased()))
            }.sorted { $0.size > $1.size }
        }) { rows in
            guard mine == self.turn else { return }
            (self.rows, self.filling) = (rows, false)
        }
    }
    /// The way from the top to here.
    var trail: [(name: String, path: String)] {
        guard Rules.inside(folder, root) else { return [] }
        var all = [(name: root == model.home ? "Home" : (root as NSString).lastPathComponent, path: root)], path = root
        for part in folder.dropFirst(root.count).split(separator: "/") { path = (path == "/" ? "" : path) + "/" + part; all.append((String(part), path)) }
        return all
    }

    func compare() {
        guard let walk, !comparing, !didCompare else { return }
        if flag.isUp { flag = Flag() }
        (comparing, compared) = (true, 0)
        let flag = flag, ticker = Ticker(), alike = walk.alike
        work({ Twins.find(alike, told: { part in ticker.go { self.compared = part } }, stop: { flag.isUp }) }) { twins in
            guard flag === self.flag else { return }
            self.comparing = false
            guard !flag.isUp else { return }
            // (what isn't listed can't be ticked)
            (self.twins, self.moreTwins, self.didCompare) = (twins.prefix(200).map { Twins(size: $0.size, files: Array($0.files.prefix(50))) }, twins.count > 200, true)
        }
    }
    /// Put back: it counts again, if the walk doesn't count it anyway.
    func returned(_ some: [Bin.Put]) {
        guard stage == .done, let walk else { return }
        let here = some.filter { Rules.inside($0.place, root) && ($0.when < walk.began || taken.contains($0.one.from)) }
        guard !here.isEmpty else { return }
        for put in here.sorted(by: { $0.place.utf8.count > $1.place.utf8.count }) {                             // (from the inside out: a folder is measured anew)
            let (one, place) = (put.one, put.place)
            walk.drop(place, -one.size)
            var again: [Found] = []                                                                             // the big ones in it: they are listed again
            if taken.remove(one.from) != nil {
                again = walk.moved(one.from, place)
            } else if walk.sizes[(one.to as NSString).deletingLastPathComponent] != nil {                        // (the walk saw it in the Trash)
                walk.drop(one.to, one.size)
                big.removeAll { Rules.inside($0.path, one.to) }
                again = walk.moved(one.to, place)
            }
            for found in again where access(found.path, F_OK) == 0 && !big.contains(where: { $0.path == found.path }) { big.append(found) }
            var about = stat()
            if one.size >= walk.big, !big.contains(where: { $0.path == place }), lstat(place, &about) == 0, about.st_mode & S_IFMT == S_IFREG { big.append(Found(path: place, size: one.size, date: Date(timeIntervalSince1970: Double(about.st_mtimespec.tv_sec)))) }
        }
        big.sort { $0.size > $1.size }
        total = walk.total
        open(folder)
    }
    /// One of each always stays.
    func mayPick(_ path: String) -> Bool {
        guard let same = twins.first(where: { $0.files.contains(path) }) else { return true }
        return picked.contains(path) || same.files.filter { !picked.contains($0) }.count > 1
    }
    func tick(_ path: String) { if picked.contains(path) { picked.remove(path) } else if mayPick(path) { picked.insert(path) } }
    func pickExtras() {
        let extras: [String] = twins.flatMap { Array($0.files.dropFirst()) }
        picked = Set(extras.filter { model.bin.rules.why($0) == nil })
    }
    var pickedSize: Int64 {
        let sizes = Dictionary(big.map { ($0.path, $0.size) } + twins.flatMap { twin in twin.files.map { ($0, twin.size) } }, uniquingKeysWith: { one, _ in one })
        return picked.reduce(0) { $0 + (sizes[$1] ?? 0) }
    }

    func removePicked() {
        let paths = picked, sizes = Dictionary(big.map { ($0.path, $0.size) } + twins.flatMap { twin in twin.files.map { ($0, twin.size) } }, uniquingKeysWith: { one, _ in one })
        let groups = tab == .twins ? twins.map { twin in (twin.files.filter { !paths.contains($0) }, twin.files.filter(paths.contains)) }.filter { !$0.1.isEmpty } : []
        picked = []
        guard tab == .twins else { return remove(paths.map { Load(path: $0, size: sizes[$0] ?? 0) }) }
        model.hold()
        work({ groups.flatMap { keep, others in keep.first.map { Twins.still($0, others) } ?? [] } }) { sure in
            self.remove(sure.map { Load(path: $0, size: sizes[$0] ?? 0) })
            self.model.letGo()
        }
    }
    /// What Finder moved, only the user can take out.
    static let byHand = " Changed your mind? Take it out there."
    func remove(_ loads: [Load]) {
        guard !loads.isEmpty else { model.note = .init(words: "They have changed since. Look again."); return }
        model.remove(loads, title: loads.count == 1 ? (loads[0].path as NSString).lastPathComponent : Say.files(loads.count)) { out in
            let went = Set(loads.map(\.path)).subtracting(out.left.map(\.path))
            func isGone(_ path: String) -> Bool {                 // (it, or a folder it was in)
                var place = path
                while place.count > 1 { if went.contains(place) { return true }; place = (place as NSString).deletingLastPathComponent }
                return false
            }
            for load in loads where went.contains(load.path) {
                self.walk?.drop(load.path, load.size)
                self.taken.insert(Rules.tidy(load.path))
            }
            self.total = self.walk?.total ?? self.total
            self.rows.removeAll { isGone($0.path) }
            self.big.removeAll { isGone($0.path) }
            self.twins = self.twins.compactMap { twin in
                let files = twin.files.filter { !isGone($0) }
                return files.count > 1 ? Twins(size: twin.size, files: files) : nil
            }
            self.picks = self.picks.mapValues { $0.filter { !isGone($0) } }
            if self.stage == .done, !went.isEmpty {              // (the folders shown are smaller now)
                var here = self.folder
                while isGone(here), here != self.root, here.count > 1 { here = (here as NSString).deletingLastPathComponent }
                self.open(here)
            }
            let receipt = out.receipt.moved.isEmpty ? nil : out.receipt.id
            if let one = out.left.first { self.model.note = .init(words: "\((one.path as NSString).lastPathComponent) stays: \(Say.inside(one.why)).", receipt: receipt) } else {
                self.model.note = .init(words: out.all > 0 || receipt != nil ? "\(Say.bytes(out.all)) in the Trash." + (out.byFinder > 0 ? Self.byHand : "") : "It was gone already.", receipt: receipt)
            }
        }
    }
}

// --- apps

@MainActor
final class Uninstall: ObservableObject {
    enum Stage { case list, reading, review, going }
    enum Tab: String, CaseIterable { case apps = "Apps", ghosts = "Left behind" }
    enum Order: String, CaseIterable { case name = "Name", size = "Size", used = "Not used for longest" }
    struct Plan: Identifiable, Equatable {
        var app: App?
        var name: String, bundle: String, traces: [Trace]
        var id: String { app?.path ?? bundle }
    }

    @Published var stage = Stage.list
    @Published var tab = Tab.apps { didSet { if tab == .ghosts, ghosts == nil { haunt() } } }
    @Published var all: [App] = []
    @Published var search = ""
    @Published var order = Order.name
    @Published var picked: Set<String> = []
    @Published var ghosts: [Ghost]?
    @Published var plans: [Plan] = []
    @Published var ticked: Set<String> = []
    weak var model: Model!
    private var turn = 0

    private var tool: Apps {
        var apps = Apps()
        (apps.home, apps.rules, apps.shut) = (model.home, model.bin.rules, model.shut)
        return apps
    }
    var shown: [App] {
        let some = search.isEmpty ? all : all.filter { $0.name.localizedCaseInsensitiveContains(search) }
        switch order {
        case .name: return some
        case .size: return some.sorted { $0.size > $1.size }
        case .used: return some.sorted { ($0.used ?? .distantPast) < ($1.used ?? .distantPast) }
        }
    }
    func look() {
        turn += 1
        let tool = tool, mine = turn
        work({ tool.all().filter(tool.canGo).map { app in var app = app; app.used = Apps.used(app.path); return app } }) { apps in
            guard mine == self.turn else { return }
            let sizes = Dictionary(self.all.map { ($0.path, $0.size) }, uniquingKeysWith: { one, _ in one })
            self.all = apps.map { app in var app = app; app.size = sizes[app.path] ?? 0; return app }
            let paths = apps.map(\.path).filter { sizes[$0] ?? 0 == 0 }
            DispatchQueue.global(qos: .utility).async {
                for path in paths {                        // (one after the other: nobody waits for it)
                    let size = Disk.size(path)
                    DispatchQueue.main.async { MainActor.assumeIsolated { if mine == self.turn, let n = self.all.firstIndex(where: { $0.path == path }) { self.all[n].size = size } } }
                }
            }
        }
    }
    func tick(_ path: String) { if picked.contains(path) { picked.remove(path) } else { picked.insert(path) } }
    func tickFile(_ path: String) { if ticked.contains(path) { ticked.remove(path) } else { ticked.insert(path) } }

    func haunt() {
        let tool = tool, running = Set(NSWorkspace.shared.runningApplications.compactMap(\.bundleIdentifier))
        work({ () -> [Ghost] in
            tool.ghosts(tool.all(), running: running) { NSWorkspace.shared.urlForApplication(withBundleIdentifier: $0) != nil }.map { ghost in
                var ghost = ghost
                for n in ghost.traces.indices { ghost.traces[n].size = Disk.size(ghost.traces[n].path) }
                return ghost
            }.filter { $0.size > 100_000 }.sorted { $0.size > $1.size }
        }) { self.ghosts = $0 }
    }

    /// What goes with the picked apps, to look at first.
    func review() { review(all.filter { picked.contains($0.path) }) }
    /// The same for apps that were dragged to the notch, wherever they are.
    func review(at paths: [String]) {
        guard stage != .going, stage != .reading else { model.note = .init(words: "It is still at the last one. Drop it again in a moment."); return }
        let found = paths.compactMap(Apps.read), can = found.filter(tool.canGo)
        if can.isEmpty { stage = .list }
        tab = .apps
        if let stays = found.first(where: { !can.contains($0) }) { model.note = .init(words: "\(stays.name) stays: Mint Clean doesn't remove it.") }
        else if found.isEmpty { model.note = .init(words: "That isn't an app Mint Clean can remove.") }
        review(can, elsewhere: elsewhere)
    }
    /// Where macOS knows apps with this identifier. An old copy in Downloads must not take the files of the one on the Desktop along.
    var elsewhere: @Sendable (String) -> [String] = { NSWorkspace.shared.urlsForApplications(withBundleIdentifier: $0).map(\.path).filter { !$0.contains("/.Trash") } }
    nonisolated private static func real(_ path: String) -> String { URL(fileURLWithPath: path).resolvingSymlinksInPath().path }
    private func review(_ some: [App], elsewhere: (@Sendable (String) -> [String])? = nil) {
        let tool = tool, going = Set(some.map { Self.real($0.path) })
        guard !some.isEmpty else { return }
        stage = .reading
        work({ () -> [(Plan, String?)] in
            let every = tool.all()
            return some.map { app in
                let copies = (elsewhere?(app.bundle) ?? []).filter { !going.contains(Self.real($0)) }.compactMap(Apps.read)
                let traces = tool.traces(bundle: app.bundle, names: app.names, others: every.filter { $0.path != app.path } + copies)
                var app = app
                if app.size == 0 { app.size = Disk.size(app.path) }
                return (Plan(app: app, name: app.name, bundle: app.bundle, traces: traces.map { Trace(path: $0.path, size: Disk.size($0.path)) }),
                        copies.first { $0.bundle.lowercased() == app.bundle.lowercased() }?.path)
            }
        }) { found in
            self.see(found.map(\.0))
            let stay = found.compactMap { plan, copy in copy.map { "Another \(plan.name) is in \(Say.place($0, home: tool.home)), so its files stay." } }
            if !stay.isEmpty { self.model.note = .init(words: ([self.model.note?.words].compactMap { $0 } + stay.prefix(2)).joined(separator: " "), receipt: self.model.note?.receipt) }
        }
    }
    /// The same for an app that was thrown away already.
    func review(gone bundle: String, name: String, then: @escaping @MainActor (Int64) -> Void) {
        let tool = tool
        work({ () -> Plan in
            let traces = tool.traces(bundle: bundle, names: [name], others: tool.all())
            return Plan(app: nil, name: name, bundle: bundle, traces: traces.map { Trace(path: $0.path, size: Disk.size($0.path)) })
        }) { plan in
            self.see([plan])
            then(self.size)
        }
    }
    func review(_ ghosts: [Ghost]) { see(ghosts.map { Plan(app: nil, name: $0.name, bundle: $0.bundle, traces: $0.traces) }) }
    func see(_ plans: [Plan]) {
        (self.plans, stage) = (plans, .review)
        ticked = Set(plans.flatMap { ($0.app.map { [$0.path] } ?? []) + $0.traces.map(\.path) })
    }
    var size: Int64 { plans.reduce(0) { sum, plan in sum + (plan.app.map { ticked.contains($0.path) ? $0.size : 0 } ?? 0) + plan.traces.filter { ticked.contains($0.path) }.reduce(0) { $0 + $1.size } } }

    func go(then: @escaping @MainActor (Outcome) -> Void = { _ in }) {
        guard stage == .review, !ticked.isEmpty else { return }
        let ticked = ticked, plans = plans
        stage = .going
        model.hold()                                              // (until finish() has told how it went)
        let going = plans.compactMap(\.app).filter { ticked.contains($0.path) }
        going.forEach { model.mine($0.bundle) }
        let open = NSWorkspace.shared.runningApplications.filter { one in going.contains { $0.path == one.bundleURL?.path } }
        open.forEach { $0.terminate() }
        let tool = tool
        wait(open, 20) { still in
            let stay = Set(still.compactMap(\.bundleURL?.path)), rest = plans.filter { !stay.contains($0.app?.path ?? "") }
            work({ Self.sort(rest, ticked, tool) }) { loads, some, again in self.finish(loads, still.first?.localizedName, again, some.map(\.name), then) }
        }
    }
    /// What goes, and which apps were installed again since they were looked at: their files stay.
    nonisolated private static func sort(_ plans: [Plan], _ ticked: Set<String>, _ tool: Apps) -> (loads: [Load], plans: [Plan], again: String?) {
        let here = plans.contains { $0.app == nil } ? Set(tool.all().map { $0.bundle.lowercased() }) : []
        func isBack(_ plan: Plan) -> Bool {
            guard plan.app == nil else { return false }
            if here.contains(plan.bundle.lowercased()) { return true }
            return NSWorkspace.shared.urlForApplication(withBundleIdentifier: plan.bundle).map { !$0.path.contains("/.Trash") } ?? false
        }
        let again = plans.filter(isBack), some = plans.filter { plan in !again.contains(plan) }
        let loads = some.flatMap { plan -> [Load] in
            let app = plan.app.flatMap { ticked.contains($0.path) ? $0 : nil }
            return (app.map { [Load(path: $0.path, size: $0.size, byFinder: Apps.isDeep($0))] } ?? []) + plan.traces.filter { ticked.contains($0.path) }.map { Load(path: $0.path, size: $0.size, after: app?.path ?? "") }
        }
        Apps.stopAgents(some.flatMap(\.traces).filter { ticked.contains($0.path) })
        return (loads, some, again.first?.name)
    }
    private func finish(_ loads: [Load], _ stays: String?, _ again: String?, _ names: [String], _ then: @escaping @MainActor (Outcome) -> Void) {
        model.remove(loads, title: names.count == 1 ? names[0] : "\(names.count) apps") { out in
            (self.stage, self.plans, self.picked) = (.list, [], [])
            if self.ghosts != nil { self.haunt() }
            self.look()
            var words = out.all > 0 || !out.receipt.moved.isEmpty ? "\(Say.bytes(out.all)) in the Trash." + (out.byFinder > 0 ? Storage.byHand : "") : "It was gone already."
            if let stays { words = "\(stays) is still open, so it stays." } else if let again { words = "\(again) is here again, so its files stay." } else if let one = out.left.first { words = "\((one.path as NSString).lastPathComponent) stays: \(Say.inside(one.why))." }
            self.model.note = .init(words: words, receipt: out.receipt.moved.isEmpty ? nil : out.receipt.id)
            then(out)
            self.model.letGo()
        }
    }
    private func wait(_ apps: [NSRunningApplication], _ tries: Int, _ then: @escaping @MainActor ([NSRunningApplication]) -> Void) {
        let still = apps.filter { !$0.isTerminated }
        if still.isEmpty || tries == 0 { return then(still) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { self.wait(still, tries - 1, then) } }
    }
    func cancel() { if stage == .review { (stage, plans) = (.list, []) } }
}

// --- memory

@MainActor
final class Eaters: ObservableObject {
    @Published var all: [Eater] = []
    @Published var idle: [Eater] = []
    @Published var picked: Set<pid_t> = []
    @Published var going: Set<pid_t> = []
    @Published var freed: Int64?
    @Published var stayed: [String] = []
    weak var model: Model!
    private var asked = false

    /// For a panel that opens: what was quit last time is old news.
    func fresh() {
        guard going.isEmpty else { return }
        (freed, stayed, asked) = (nil, [], false)
        look()
    }
    func look() {
        turn += 1
        show(Eater.all(used: model.used))
    }
    /// The same every few seconds, measured beside the main thread.
    func watch() {
        guard !all.isEmpty else { return look() }
        guard !measuring else { return }
        turn += 1
        measuring = true
        let heads = Eater.heads(model.used), mine = turn
        work({ Eater.measure(heads) }) { all in
            self.measuring = false
            if mine == self.turn { self.show(all) }
        }
    }
    private var turn = 0, measuring = false
    private func show(_ some: [Eater]) {
        all = some
        idle = Eater.idle(all, hours: model.idle, keep: model.keep)
        if !asked { (picked, asked) = (Set(idle.map(\.pid)), true) }
    }
    var size: Int64 { idle.filter { picked.contains($0.pid) }.reduce(0) { $0 + $1.size } }
    func tick(_ pid: pid_t) { if picked.contains(pid) { picked.remove(pid) } else { picked.insert(pid) } }

    func quit(_ some: [Eater], then: @escaping @MainActor () -> Void = {}) {
        guard !some.isEmpty else { return }
        (freed, stayed) = (nil, [])
        going.formUnion(some.map(\.pid))
        Eater.quit(some)
        wait(some, 16, then)
    }
    private func wait(_ some: [Eater], _ tries: Int, _ then: @escaping @MainActor () -> Void) {
        let still = some.filter(Eater.runs)
        guard still.isEmpty || tries == 0 else {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { self.wait(some, tries - 1, then) } }
            return
        }
        going.subtract(some.map(\.pid))
        stayed = still.map(\.name)
        freed = some.filter { one in !still.contains { $0.pid == one.pid } }.reduce(0) { $0 + $1.size }
        (asked, picked) = (true, [])
        model.look()
        look()
        then()
    }
    /// Quit and open again: gives back what an app piled up over days.
    func again(_ one: Eater) {
        guard let place = NSRunningApplication(processIdentifier: one.pid)?.bundleURL else { return }
        model.hold()
        going.insert(one.pid)
        Eater.quit([one])
        reopen(one, place, 136)
    }
    /// It may ask about something unsaved first. For the first 8 seconds the list shows that it is on its way.
    private func reopen(_ one: Eater, _ place: URL, _ tries: Int) {
        let runs = Eater.runs(one)
        if !runs || tries == 120 { going.remove(one.pid); look() }
        if runs, tries > 0 { DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { MainActor.assumeIsolated { self.reopen(one, place, tries - 1) } }; return }
        guard !runs else { return model.letGo() }
        NSWorkspace.shared.openApplication(at: place, configuration: .init()) { _, _ in DispatchQueue.main.async { MainActor.assumeIsolated { self.model.letGo() } } }
    }
}
