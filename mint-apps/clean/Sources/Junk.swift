// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What piles up by itself and comes back when it is needed: caches, logs, old installers, developer downloads, backups of iPhones.
//
// The list of developer folders, and which of them are not only copies, follows PureMac's DevToolCaches
// (https://github.com/momenbasel/PureMac), Copyright (c) 2026 PureMac Contributors, MIT.

import Foundation

struct Item: Identifiable, Equatable {
    var id: String, title: String, note = "", paths: [String], size: Int64 = 0, sizes: [Int64] = []       // sizes: of each path
    var on = true                       // ticked at first
    var again = true                    // a cache or a log: may be deleted without the Trash, if the user wants that
    var app = "", apps: [String] = []   // whose it is, as a bundle identifier (apps: of each path, if they are several apps')
    func owner(_ n: Int) -> String { n < apps.count ? apps[n] : app }
}

struct Heap: Identifiable, Equatable {
    enum Kind: String, CaseIterable { case caches, logs, installers, developer, backups }
    var kind: Kind, items: [Item]
    var id: String { kind.rawValue }
    var size: Int64 { items.reduce(0) { $0 + $1.size } }
    var title: String {
        switch kind {
        case .caches: "App caches"
        case .logs: "Logs"
        case .installers: "Old installers"
        case .developer: "Developer downloads"
        case .backups: "iPhone and iPad backups"
        }
    }
    var words: String {
        switch kind {
        case .caches: "Copies apps keep to be faster. They make new ones."
        case .logs: "Notes apps write about themselves."
        case .installers: "In Downloads for over a week. You can fetch them again."
        case .developer: "Packages and builds. Your tools fetch or make them again."
        case .backups: "Only here if you back up to this Mac. Keep the newest."
        }
    }
    /// What one click on the whole pile ticks: never what the user should look at first.
    var easy: [Item] {
        let sure = items.filter(\.on)
        return sure.isEmpty && kind == .installers ? items : sure
    }
    var symbol: String {
        switch kind {
        case .caches: "square.stack.3d.up.fill"
        case .logs: "text.alignleft"
        case .installers: "shippingbox.fill"
        case .developer: "hammer.fill"
        case .backups: "iphone"
        }
    }
}

/// An app that is on this Mac or runs, as much of it as is needed here.
struct Who: Equatable { var id: String, name: String, runs = false }

struct Junk {
    var rules: Rules
    let home: String
    var apps: [Who] = []
    var shut: Set<String> = []
    var now = Date()

    init(home: String = NSHomeDirectory(), apps: [Who] = [], shut: Set<String> = []) {
        (self.home, self.apps, self.shut) = (Rules.tidy(home), apps, shut)
        rules = Rules(home: home)
        rules.known = Set(Self.tools.map { Rules.tidy(home) + "/" + $0.path })
    }

    struct Tool { var title: String, path: String, on = true, note = "" }
    static let tools: [Tool] = [
        Tool(title: "Homebrew downloads", path: "Library/Caches/Homebrew"),
        Tool(title: "npm", path: ".npm/_cacache"),
        Tool(title: "Yarn", path: "Library/Caches/Yarn"), Tool(title: "Yarn", path: ".cache/yarn"),
        Tool(title: "Bun", path: ".bun/install/cache"),
        Tool(title: "pip", path: "Library/Caches/pip"), Tool(title: "pip", path: ".cache/pip"),
        Tool(title: "uv", path: "Library/Caches/uv"), Tool(title: "uv", path: ".cache/uv"),
        Tool(title: "Poetry", path: "Library/Caches/pypoetry/cache"),
        Tool(title: "CocoaPods", path: "Library/Caches/CocoaPods"),
        Tool(title: "Swift packages", path: "Library/Caches/org.swift.swiftpm"),
        Tool(title: "Go builds", path: "Library/Caches/go-build"),
        Tool(title: "Deno", path: "Library/Caches/deno"),
        Tool(title: "node-gyp", path: "Library/Caches/node-gyp"),
        Tool(title: "Electron", path: "Library/Caches/electron"), Tool(title: "Electron Builder", path: "Library/Caches/electron-builder"),
        Tool(title: "Xcode builds", path: "Library/Developer/Xcode/DerivedData", note: "The next build takes longer."),
        Tool(title: "Xcode cache", path: "Library/Caches/com.apple.dt.Xcode"),
        Tool(title: "Xcode device files", path: "Library/Developer/Xcode/iOS DeviceSupport", on: false, note: "Copied again when you connect the iPhone."),
        Tool(title: "Xcode archives", path: "Library/Developer/Xcode/Archives", on: false, note: "Your finished builds. They don't come back."),
        Tool(title: "pnpm store", path: "Library/pnpm/store", on: false, note: "Shared by your projects."),
        Tool(title: "Gradle", path: ".gradle/caches", on: false, note: "Quit Android Studio first."),
        Tool(title: "Cargo packages", path: ".cargo/registry/cache", on: false),
        Tool(title: "Playwright browsers", path: "Library/Caches/ms-playwright", on: false, note: "Your tests need them fetched again."),
        Tool(title: "Puppeteer browsers", path: ".cache/puppeteer", on: false, note: "Your scripts need them fetched again."),
        Tool(title: "Hugging Face models", path: ".cache/huggingface", on: false, note: "Big downloads."),
        Tool(title: "Maven", path: ".m2/repository", on: false, note: "May hold packages you made."),
        Tool(title: "NuGet", path: ".nuget/packages", on: false, note: "May hold packages you made.")]

    /// What an app built on Chromium keeps beside its settings and makes again.
    private static let inner = ["Cache", "Code Cache", "GPUCache", "DawnCache", "DawnGraphiteCache", "DawnWebGPUCache", "CachedData", "CachedExtensionVSIXs", "ShaderCache", "GrShaderCache"]
    private static let profile = ["Local State", "Preferences", "Local Storage", "Cookies", "Network"]

    static let least: Int64 = 5_000_000                     // smaller ones are one line together

    private func names(_ folder: String) -> [String] {
        guard !shut.contains(home + "/" + folder) else { return [] }
        return ((try? FileManager.default.contentsOfDirectory(atPath: home + "/" + folder)) ?? []).filter { $0 != ".DS_Store" && $0 != ".localized" }.sorted()
    }
    private func isFolder(_ path: String) -> Bool {
        var about = stat()
        return lstat(path, &about) == 0 && about.st_mode & S_IFMT == S_IFDIR
    }

    /// Whose a folder is: by the app's identifier, or by its name. nil: nobody's we know.
    func whose(_ folder: String) -> Who? {
        let low = folder.lowercased()
        if let sure = apps.first(where: { low == $0.id.lowercased() }) { return sure }
        if let part = apps.filter({ !$0.id.isEmpty && low.hasPrefix($0.id.lowercased() + ".") }).max(by: { $0.id.count < $1.id.count }) { return part }
        if let known = Apps.special.first(where: { $0.value.contains { $0.lowercased() == low } }) { return apps.first { $0.id == known.key } }
        return apps.first { $0.name.lowercased() == low }
    }
    /// "com.example.photo-booth" -> "Photo Booth", when no app says how it is called.
    static func words(_ folder: String) -> String {
        var name = folder
        for end in [".ShipIt", ".plist", ".savedState", ".binarycookies"] where name.hasSuffix(end) { name.removeLast(end.count) }
        let parts = name.split(separator: ".")
        if parts.count > 2, parts[0].count < 5 { name = String(parts.last ?? "") }
        return name.split(whereSeparator: { "-_ ".contains($0) }).map { $0.prefix(1).uppercased() + $0.dropFirst() }.joined(separator: " ")
    }

    /// Everything, with its size. `told`: what is being looked at.
    func look(_ kinds: [Heap.Kind] = Heap.Kind.allCases, told: (Heap.Kind, String) -> Void = { _, _ in }, stop: @escaping () -> Bool = { false }) -> [Heap] {
        var all: [Heap] = []
        for kind in kinds where !stop() {
            told(kind, "")
            var items: [Item]
            switch kind {
            case .caches: items = caches()
            case .logs: items = logs()
            case .installers: items = installers()
            case .developer: items = developer()
            case .backups: items = backups()
            }
            for n in items.indices { items[n].paths = items[n].paths.filter { rules.why($0) == nil } }
            items.removeAll { $0.paths.isEmpty }
            let sizes = Sizes(items.count), found = items
            DispatchQueue.concurrentPerform(iterations: found.count) { n in
                if stop() { return }
                sizes.set(n, found[n].paths.map { rules.hides($0) == nil ? Disk.size($0, shut: shut, stop: stop) : -1 })
            }
            for n in items.indices {                                // (-1: something in it has to stay)
                let good = zip(items[n].paths, sizes.all[n]).filter { $0.1 >= 0 }
                (items[n].paths, items[n].sizes) = (good.map(\.0), good.map(\.1))
                items[n].size = items[n].sizes.reduce(0, +)
            }
            items.removeAll { $0.size < 4096 }
            if kind == .caches { items = Self.together(items) }
            items.sort { $0.size > $1.size }
            if !items.isEmpty { all.append(Heap(kind: kind, items: items)) }
        }
        return all
    }
    private final class Sizes: @unchecked Sendable {
        private let lock = NSLock()
        private(set) var all: [[Int64]]
        init(_ count: Int) { all = Array(repeating: [], count: count) }
        func set(_ n: Int, _ size: [Int64]) { lock.lock(); all[n] = size; lock.unlock() }
    }
    static func together(_ items: [Item]) -> [Item] {
        let small = items.filter { $0.size < least && $0.on }
        guard small.count > 2 else { return items }
        let one = Item(id: "small", title: "\(small.count) small ones", note: "", paths: small.flatMap(\.paths), size: small.reduce(0) { $0 + $1.size }, sizes: small.flatMap(\.sizes),
                       apps: small.flatMap { one in one.paths.map { _ in one.app } })
        return items.filter { !($0.size < least && $0.on) } + [one]
    }

    private func caches() -> [Item] {
        var all: [String: Item] = [:]
        let tools = Set(Self.tools.map { ($0.path as NSString).pathComponents }.filter { $0.count > 2 && $0[1] == "Caches" }.map { $0[2].lowercased() })
        func put(_ folder: String, _ paths: [String]) {
            guard !paths.isEmpty else { return }
            let last = folder.split(separator: "/").last.map(String.init) ?? folder
            let who = whose(folder) ?? Self.browsers[last].flatMap(whose), key = who?.id ?? folder
            let called = folder.split(separator: "/").map { Self.words(String($0)) }.joined(separator: " ▸ ")
            var item = all[key] ?? Item(id: "cache." + key, title: who?.name ?? called, paths: [], app: who?.id ?? "")
            item.paths += paths
            if who == nil, !Self.isIdentifier(folder) { (item.on, item.note) = (false, "Mint doesn't know whose this is.") }
            if who?.runs == true { (item.on, item.note) = (false, "Open now. Quit it first.") }
            all[key] = item
        }
        for name in names("Library/Caches") where !tools.contains(name.lowercased()) && !Self.isMint(name) {
            let path = home + "/Library/Caches/" + name
            if name.lowercased().hasPrefix("com.apple.") || !isFolder(path) || shut.contains(path) { continue }
            if Self.makers.contains(name.lowercased()) { inside(path).sorted().forEach { put(name + "/" + ($0 as NSString).lastPathComponent, [$0]) } } else { put(name, [path]) }
        }
        for name in names("Library/Containers") where !name.lowercased().hasPrefix("com.apple.") {
            let folder = "Library/Containers/\(name)/Data/Library/Caches"
            guard ["", "/Data", "/Data/Library", "/Data/Library/Caches"].allSatisfy({ isFolder(home + "/Library/Containers/" + name + $0) }) else { continue }      // (no link that leads out of it)
            put(name, names(folder).filter { !$0.lowercased().hasPrefix("com.apple.") }.map { home + "/" + folder + "/" + $0 })
        }
        for name in names("Library/Application Support") where !name.lowercased().hasPrefix("com.apple.") && !Self.isMint(name) {
            let top = home + "/Library/Application Support/" + name
            guard isFolder(top), rules.why(top) == nil else { continue }
            var folders = [top]                                 // the app's folder, a maker's folder with apps in it, and the profiles in both
            for _ in 0..<2 { folders += folders.flatMap { folder in Self.maker.contains(name) || folder == top ? inside(folder) : [] } }
            let found = Set(folders).filter { folder in Self.profile.contains { FileManager.default.fileExists(atPath: folder + "/" + $0) } }
                .flatMap { folder in Self.inner.map { folder + "/" + $0 }.filter(isFolder) }
            if Self.maker.contains(name) {
                for (one, paths) in Dictionary(grouping: found, by: { $0.dropFirst(top.count + 1).split(separator: "/").first.map(String.init) ?? "" }) { put(Self.browsers[one] ?? one, paths.sorted()) }
            } else { put(name, found.sorted()) }
        }
        return Array(all.values)
    }
    /// Mint looks after its own.
    private static func isMint(_ name: String) -> Bool { ["mint", "hey mint"].contains(name.lowercased()) || name.lowercased().hasPrefix("io.github.shivatmax.heymint") }
    private static let maker: Set<String> = ["Google", "BraveSoftware", "Microsoft", "Arc"]
    /// In Caches: one folder for several apps of a maker. Each of them is looked at by itself.
    private static let makers: Set<String> = ["google", "bravesoftware", "microsoft", "mozilla", "adobe"]
    /// "com.example.app", not "Something 2.1"
    static func isIdentifier(_ folder: String) -> Bool {
        let parts = folder.split(separator: ".")
        return parts.count > 2 && !folder.contains("/") && !folder.contains(" ") && (2...8).contains(parts[0].count) && parts[0].allSatisfy { $0.isLetter && $0.isASCII }
    }
    private static let browsers = ["Chrome": "Google Chrome", "Chrome Beta": "Google Chrome Beta", "Chrome Canary": "Google Chrome Canary", "Brave-Browser": "Brave Browser", "User Data": "Arc"]
    private func inside(_ folder: String) -> [String] {
        ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).map { folder + "/" + $0 }.filter(isFolder)
    }

    private func logs() -> [Item] {
        let paths = names("Library/Logs").filter { !["mint", "hey mint"].contains($0.lowercased()) }.map { home + "/Library/Logs/" + $0 }
        return paths.isEmpty ? [] : [Item(id: "logs", title: "Logs of your apps", paths: paths)]
    }

    static let endings: Set<String> = ["dmg", "pkg", "mpkg", "xip", "iso"]
    private func installers() -> [Item] {
        names("Downloads").compactMap { name in
            let path = home + "/Downloads/" + name
            guard Self.endings.contains((name as NSString).pathExtension.lowercased()) else { return nil }
            var about = stat()
            guard lstat(path, &about) == 0, about.st_flags & 0x4000_0000 == 0 else { return nil }
            let came = max(about.st_mtimespec.tv_sec, about.st_ctimespec.tv_sec, about.st_birthtimespec.tv_sec)
            guard now.timeIntervalSince1970 - Double(came) > 7 * 86400 else { return nil }
            return Item(id: path, title: name, paths: [path], on: false, again: false)
        }
    }

    private func developer() -> [Item] {
        Self.tools.compactMap { tool in
            let path = home + "/" + tool.path
            guard isFolder(path) else { return nil }
            return Item(id: path, title: tool.title, note: tool.note, paths: [path], on: tool.on, again: false)
        }
    }

    private func backups() -> [Item] {
        let folder = "Library/Application Support/MobileSync/Backup"
        guard !shut.contains(home + "/Library/Application Support/MobileSync") else { return [] }
        return names(folder).compactMap { name in
            let path = home + "/" + folder + "/" + name
            guard let about = NSDictionary(contentsOfFile: path + "/Info.plist") else { return nil }
            let device = about["Device Name"] as? String ?? "A device", date = about["Last Backup Date"] as? Date
            return Item(id: path, title: device, note: date.map { "From " + $0.formatted(date: .abbreviated, time: .omitted) } ?? "", paths: [path], on: false, again: false)
        }
    }
}
