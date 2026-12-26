// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What may be moved to the Trash at all. Everything Mint Clean removes goes through `Rules.why` right before it goes, whoever asked:
// a mistake somewhere else must not reach a photo library, a mailbox or a password.
//
// That caches of cloud drives are live databases, and that a folder's name alone never proves whose it is, was learned from PureMac
// (https://github.com/momenbasel/PureMac), Copyright (c) 2026 PureMac Contributors, MIT.

import Foundation

struct Rules {
    let home: String
    /// Folders in the home folder that only Junk's own list may name, such as .npm/_cacache.
    var known: Set<String> = []

    init(home: String = NSHomeDirectory()) { self.home = Self.tidy(home) }

    static func tidy(_ path: String) -> String {
        var parts: [Substring] = []
        for part in path.split(separator: "/", omittingEmptySubsequences: true) where part != "." { parts.append(part) }
        return "/" + parts.joined(separator: "/")
    }
    static func inside(_ path: String, _ folder: String) -> Bool { path == folder || path.hasPrefix(folder + "/") }

    /// Never, and nothing in them. Below the home folder.
    private static let closed = [
        "Library/Keychains", "Library/Mail", "Library/Messages", "Library/Accounts", "Library/Calendars", "Library/Reminders", "Library/Photos",
        "Library/Safari", "Library/Cookies", "Library/IdentityServices", "Library/Mobile Documents", "Library/CloudStorage", "Library/Daemon Containers",
        "Library/Biome", "Library/Passes", "Library/HomeKit", "Library/Health", "Library/Suggestions", "Library/Metadata", "Library/Contacts",
        "Library/Application Support/AddressBook", "Library/Application Support/CloudDocs", "Library/Application Support/FileProvider",
        "Library/Application Support/Hey Mint", "Library/Application Support/Mint", "Library/Application Support/Dock", "Library/Application Support/Knowledge",
        "Library/Application Support/CallHistoryDB", "Library/Application Support/CallHistoryTransactions", "Library/Application Support/SyncServices",
        "Library/Application Support/iCloud", "Library/Application Support/DifferentialPrivacy", "Library/Preferences/MobileMeAccounts.plist",
        "Library/Caches/CloudKit", "Library/Caches/FamilyCircle", "Library/Caches/GeoServices", "Library/Caches/PassKit", "Library/Caches/JetBrains",
        "Library/Logs/Mint", "Library/Logs/Hey Mint", ".Trash", ".ssh", ".gnupg", ".aws", ".kube", ".password-store"]
    /// macOS's own caches that are only downloads or builds.
    private static let opened = ["Library/Caches/com.apple.dt.Xcode"]
    /// The folders in Library in which apps have one of their own.
    static let shelves: Set<String> = [
        "Application Scripts", "Application Support", "Caches", "Containers", "Group Containers", "HTTPStorages", "Internet Plug-Ins", "LaunchAgents",
        "LaunchDaemons", "Logs", "PreferencePanes", "Preferences", "PrivilegedHelperTools", "Saved Application State", "WebKit", "Developer"]
    private static let libraries: Set<String> = ["photoslibrary", "photolibrary", "musiclibrary", "tvlibrary", "aplibrary", "migratedphotolibrary"]

    /// nil: it may go. Else why not, in words for the user.
    func why(_ path: String) -> String? {
        guard path.hasPrefix("/"), !path.utf8.contains(0), !path.contains("/../"), !path.hasSuffix("/..") else { return "Not a file" }
        let path = Self.tidy(path)
        if let no = judge(path) { return no }
        // the same file by its real name: a link on the way must not lead somewhere closed. (The link itself may go; what it points to stays.)
        let folder = (path as NSString).deletingLastPathComponent
        guard let real = realpath(folder, nil) else { return "It isn't there any more" }
        defer { free(real) }
        let whole = Self.tidy(String(cString: real) + "/" + (path as NSString).lastPathComponent)
        if whole != path {
            let house = realpath(home, nil).map { place -> String in defer { free(place) }; return String(cString: place) } ?? home
            var same = Rules(home: house)
            same.known = known
            if let no = same.judge(whole) { return no }
        }
        return Self.held(path) ? "macOS protects it" : nil
    }

    private func judge(_ path: String) -> String? {
        let parts = path.split(separator: "/").map(String.init)
        if parts.contains(where: { Self.libraries.contains(($0 as NSString).pathExtension.lowercased()) }) { return "A library of photos, music or films" }
        if parts.contains(where: { $0.hasPrefix("com~apple~") }) { return "It belongs to iCloud" }
        guard Self.inside(path, home) else { return outside(parts) }
        let own = path == home ? "" : String(path.dropFirst(home.count + 1)), mine = own.split(separator: "/").map(String.init)
        guard mine.count > 0 else { return "Your home folder" }
        for name in Self.closed where Self.inside(own.lowercased(), name.lowercased()) || Self.inside(name.lowercased(), own.lowercased()) { return "Mint Clean never touches this" }
        if mine[0].lowercased() == "library" {
            guard mine.count > 2, Self.shelves.contains(where: { $0.lowercased() == mine[1].lowercased() }) else { return "macOS needs it" }
            let name = mine[2].lowercased()
            if name.contains("com.apple.") || name.hasPrefix("group.is.workflow.") || name == ".globalpreferences.plist" {
                return Self.opened.contains(where: { Self.inside(own, $0) }) ? nil : "It belongs to macOS"
            }
            if mine[1].lowercased() == "preferences" {              // (macOS's own often have no identifier in their names: loginwindow.plist)
                let last = mine[mine.count - 1].lowercased(), inHost = name == "byhost"
                if inHost, mine.count == 3 || last.hasPrefix("com.apple.") || last.hasPrefix(".globalpreferences") { return "It belongs to macOS" }
                if mine.count == 3, name.hasSuffix(".plist"), !name.dropLast(6).contains(".") { return "It belongs to macOS" }
            }
            if own.lowercased().hasPrefix("library/caches/google/androidstudio") || mine.contains(where: { $0.lowercased() == "localhistory" }) { return "An editor keeps the history of your files there" }
            return nil
        }
        if known.contains(path) { return nil }
        if mine.count == 1 { return mine[0].hasPrefix(".") || Self.standard.contains(mine[0].lowercased()) ? "macOS needs it" : nil }
        if mine[0].hasPrefix(".") { return "Settings of a program" }
        return nil
    }
    /// What is in a folder that must not go with it. Looks into all of a folder of the user's or of an app's data, and into the top of a cache.
    func hides(_ path: String) -> String? {
        let path = Self.tidy(path), isCache = Self.inside(path, home + "/Library/Caches")
        let isData = ["Application Support", "Containers", "Group Containers"].contains { Self.inside(path, home + "/Library/" + $0) }
        guard isCache || isData || !Self.inside(path, home + "/Library") && !path.lowercased().hasSuffix(".app"), !known.contains(path), let name = strdup(path) else { return nil }
        defer { free(name) }
        var names: [UnsafeMutablePointer<CChar>?] = [name, nil]
        guard let tree = fts_open(&names, FTS_PHYSICAL | FTS_NOCHDIR | FTS_XDEV | FTS_NOSTAT, nil) else { return nil }
        defer { fts_close(tree) }
        while let entry = fts_read(tree) {
            guard Int32(entry.pointee.fts_info) == FTS_D else { continue }
            let leaf = withUnsafePointer(to: &entry.pointee.fts_name) { $0.withMemoryRebound(to: CChar.self, capacity: 1024) { String(cString: $0) } }
            if Self.libraries.contains((leaf as NSString).pathExtension.lowercased()) { return "A library of photos, music or films is in it: \(leaf)" }
            if isCache, leaf.lowercased() == "localhistory" { return "An editor keeps the history of your files there" }
            if leaf == "node_modules" || isCache && entry.pointee.fts_level > 3 { fts_set(tree, entry, FTS_SKIP) }
        }
        return nil
    }
    private static let standard: Set<String> = ["desktop", "documents", "downloads", "library", "movies", "music", "pictures", "public", "applications", "sites"]

    /// Not in the home folder: apps, what an app left in /Library, and other disks.
    private func outside(_ parts: [String]) -> String? {
        guard let first = parts.first else { return "The whole disk" }
        let name = parts.last ?? ""
        switch first.lowercased() {
        case "applications":
            guard parts.count > 1, parts.count < 4, name.lowercased().hasSuffix(".app"), !parts.dropLast().contains(where: { $0.lowercased().hasSuffix(".app") }) else { return "macOS needs it" }
            return ["safari.app", "hey mint.app"].contains(name.lowercased()) ? "It has to stay" : nil
        case "library":
            guard parts.count == 3, Self.shelves.contains(parts[1]) else { return "macOS needs it" }
            return name.lowercased().hasPrefix("com.apple.") || name.lowercased() == "apple" ? "It belongs to macOS" : nil
        case "volumes":
            guard parts.count > 2, !name.hasPrefix("."), !parts[2].hasPrefix("."), !["system", "library"].contains(parts[2].lowercased()), !parts[2].hasSuffix(".backupdb") else { return "It belongs to that disk" }
            return nil
        default: return "macOS needs it"
        }
    }

    /// Locked by macOS (or in Finder): even an administrator can't remove it.
    static func held(_ path: String) -> Bool {
        var about = stat()
        guard lstat(path, &about) == 0 else { return false }
        return about.st_flags & (0x0008_0000 | UInt32(SF_IMMUTABLE) | UInt32(UF_IMMUTABLE)) != 0           // (0x80000: SF_RESTRICTED)
    }
}
