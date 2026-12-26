// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The apps on this Mac, and what each keeps outside itself. A file counts as an app's only if it carries the app's whole identifier, or
// is called exactly like it in one of the folders where apps keep things; never because a part of a name fits.
//
// Which folders to look in, and that a leftover's maker may still be here with another app, follows PureMac
// (https://github.com/momenbasel/PureMac), Copyright (c) 2026 PureMac Contributors, MIT.

import AppKit

struct App: Identifiable, Equatable {
    var path: String, bundle: String, name: String, names: [String] = []
    var size: Int64 = 0, used: Date?
    var id: String { path }
}

struct Trace: Identifiable, Equatable {
    var path: String, size: Int64 = 0
    var id: String { path }
    /// Where it is, in words: "Settings", "Caches"...
    var kind: String {
        let path = path.lowercased()
        for (part, word) in [("/caches/", "Caches"), ("/logs/", "Logs"), ("/preferences/", "Settings"), ("/launch", "Starts with your Mac"), ("/privilegedhelper", "Helper"),
                             ("/saved application state/", "Open windows"), ("/httpstorages/", "Web data"), ("/webkit/", "Web data"), ("/application scripts/", "Scripts")] where path.contains(part) { return word }
        return "Its data"
    }
}

/// What an app that is gone has left.
struct Ghost: Identifiable, Equatable {
    var bundle: String, name: String, traces: [Trace]
    var id: String { bundle }
    var size: Int64 { traces.reduce(0) { $0 + $1.size } }
}

struct Apps {
    var home = Rules.tidy(NSHomeDirectory()), system = ""           // (system: "" is the real one; tests have their own)
    var rules = Rules()
    var shut: Set<String> = []

    static let mint: Set<String> = ["io.github.shivatmax.heymint"]

    /// All that could be uninstalled. Sizes come later.
    func all() -> [App] {
        var found: [App] = [], seen = Set<String>()
        for top in [system + "/Applications", home + "/Applications"] {
            for (path, about) in Walk.list(top) where about.st_mode & S_IFMT == S_IFDIR {
                let more = path.hasSuffix(".app") ? [path] : Walk.list(path).filter { $0.0.hasSuffix(".app") && $0.1.st_mode & S_IFMT == S_IFDIR }.map(\.0)
                for one in more where seen.insert(one).inserted { if let app = Self.read(one) { found.append(app) } }
            }
        }
        return found.sorted { $0.name.localizedCaseInsensitiveCompare($1.name) == .orderedAscending }
    }

    static func read(_ path: String) -> App? {
        guard let about = NSDictionary(contentsOfFile: path + "/Contents/Info.plist") ?? NSDictionary(contentsOfFile: path + "/WrappedBundle/Info.plist") else { return nil }
        let bundle = about["CFBundleIdentifier"] as? String ?? "", file = ((path as NSString).lastPathComponent as NSString).deletingPathExtension
        let names = [file, about["CFBundleName"] as? String, about["CFBundleDisplayName"] as? String].compactMap { $0 }.filter { !$0.isEmpty }
        return App(path: path, bundle: bundle, name: file, names: Array(NSOrderedSet(array: names)) as? [String] ?? names)
    }

    /// Which can go: not a part of macOS, and not Mint.
    func canGo(_ app: App) -> Bool { !Self.mint.contains(app.bundle) && app.bundle != "com.apple.Safari" && rules.why(app.path) == nil }

    static func used(_ path: String) -> Date? {
        guard let item = MDItemCreate(nil, path as CFString) else { return nil }
        return MDItemCopyAttribute(item, kMDItemLastUsedDate) as? Date
    }

    // --- what belongs to one app

    private static let byIdentifier = ["Application Support", "Caches", "Preferences", "Preferences/ByHost", "Saved Application State", "HTTPStorages", "WebKit", "Logs", "Containers",
                                       "Group Containers", "Application Scripts", "LaunchAgents"]
    private static let forAll = ["LaunchDaemons", "LaunchAgents", "PrivilegedHelperTools", "Application Support", "Preferences", "Caches", "Logs"]
    private static let byName = ["Application Support", "Caches", "Logs"]
    /// Names that are a folder's of macOS, or of everybody's.
    private static let common: Set<String> = ["app", "apple", "adobe", "microsoft", "google", "caches", "cache", "logs", "data", "default", "launcher", "helper", "update", "updater", "installer", "music", "notes",
                                              "photos", "mail", "messages", "preferences", "settings", "dock", "finder", "network", "system", "library", "temp", "tmp", "crashreporter", "diagnosticreports", "java", "python",
                                              "mint", "hey mint", "knowledge", "addressbook", "icloud", "siri", "animoji", "sesstorage", "cloudkit", "networkserviceproxy", "homebrew", "discrecording", "fileprovider"]
    static let special: [String: [String]] = [
        "com.google.Chrome": ["Google/Chrome"], "com.brave.Browser": ["BraveSoftware/Brave-Browser"], "com.microsoft.VSCode": ["Code"], "com.microsoft.edgemac": ["Microsoft Edge"],
        "us.zoom.xos": ["zoom.us"], "company.thebrowser.Browser": ["Arc"], "org.mozilla.firefox": ["Firefox", "Mozilla/Firefox"], "com.vivaldi.Vivaldi": ["Vivaldi"]]

    /// An identifier without what is put round it: "ABCDE12345.com.example.app" and "group.com.example.app" are com.example.app's.
    static func core(_ file: String) -> String {
        var name = file.lowercased()
        for end in [".plist", ".savedstate", ".binarycookies"] where name.hasSuffix(end) { name.removeLast(end.count) }
        let first = name.split(separator: ".", maxSplits: 1)
        if first.count == 2, first[0].count == 10, first[0].allSatisfy({ $0.isASCII && ($0.isNumber || $0.isLetter) }), first[1].contains(".") { name = String(first[1]) }
        if name.hasPrefix("group.") { name.removeFirst(6) }
        return name
    }
    private static func fits(_ core: String, _ bundle: String) -> Bool { core == bundle || core.hasPrefix(bundle + ".") }

    /// The files of an app that is here (or just went: `path` may be gone). `others`: every other app on this Mac.
    func traces(bundle: String, names: [String], others: [App]) -> [Trace] {
        let own = bundle.lowercased(), rest = others.map { $0.bundle.lowercased() }
        guard own.split(separator: ".").count > 1, !own.hasPrefix("com.apple."), !rest.contains(own) else { return [] }      // (another copy still needs them)
        let near = rest.filter { $0.hasPrefix(own + ".") }                  // com.example.app.beta is an app of its own
        var found: [String] = []
        func look(_ folder: String, _ fits: (String) -> Bool) {
            guard !shut.contains(folder) else { return }
            for name in ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).sorted() where fits(name) { found.append(folder + "/" + name) }
        }
        let mine: (String) -> Bool = { file in
            let core = Self.core(file)
            return Self.fits(core, own) && !near.contains { Self.fits(core, $0) }
        }
        for folder in Self.byIdentifier { look(home + "/Library/" + folder, mine) }
        for folder in Self.forAll { look(system + "/Library/" + folder, mine) }

        // Firefox and its Developer Edition and Nightly share one folder with all profiles.
        let shared = own.hasPrefix("org.mozilla.") && rest.contains { $0.hasPrefix("org.mozilla.") && $0 != "org.mozilla.thunderbird" }
        if shared { return found.filter { rules.why($0) == nil }.map { Trace(path: $0) } }
        let taken = Set(others.flatMap { [$0.name] + $0.names }.map { $0.lowercased() })
        let good = Set(names.map { $0.lowercased() }).filter { $0.count > 2 && !Self.common.contains($0) && !taken.contains($0) }
        for folder in Self.byName {
            look(home + "/Library/" + folder) { good.contains($0.lowercased()) }
            for path in Self.special[bundle] ?? [] {
                let whole = home + "/Library/" + folder + "/" + path
                if !taken.contains((path as NSString).lastPathComponent.lowercased()), FileManager.default.fileExists(atPath: whole) { found.append(whole) }
            }
        }
        var seen = Set<String>()
        return found.filter { rules.why($0) == nil && seen.insert($0.lowercased()).inserted }.map { Trace(path: $0) }
    }

    // --- what is left of apps that are gone

    private static let tops: Set<String> = ["com", "org", "net", "io", "co", "app", "dev", "me", "us", "eu", "de", "uk", "fr", "ai", "tv", "ch", "at", "jp", "cn", "in", "nl", "se", "it", "es", "ru", "br", "ca", "cc", "so", "xyz", "company", "pl"]
    private static let whereGhosts = ["Application Support", "Caches", "Logs", "HTTPStorages", "WebKit", "Saved Application State", "Containers", "Preferences"]

    /// `known`: does macOS know an app with this identifier, wherever it is?
    func ghosts(_ apps: [App], running: Set<String> = [], known: (String) -> Bool) -> [Ghost] {
        func maker(_ bundle: String) -> String { bundle.lowercased().split(separator: ".").prefix(2).joined(separator: ".") }
        let here = Set((apps.map(\.bundle) + running + services()).map(maker))
        func plain(_ name: String) -> String { String(name.lowercased().filter { $0.isLetter || $0.isNumber }) }
        let called = Set(apps.flatMap { [$0.name] + $0.names }.map(plain))       // (some apps keep things under another identifier than their own)
        var all: [String: [Trace]] = [:], alive = Set<String>(), asked = Set<String>()
        for folder in Self.whereGhosts {
            let whole = home + "/Library/" + folder
            guard !shut.contains(whole) else { continue }
            for file in (try? FileManager.default.contentsOfDirectory(atPath: whole)) ?? [] {
                let core = Self.core(file), parts = core.split(separator: ".")
                guard parts.count > 2, Self.tops.contains(String(parts[0])), !here.contains(maker(core)), rules.why(whole + "/" + file) == nil else { continue }
                let bundle = parts.prefix(3).joined(separator: ".")               // (its helpers and add-ons are called after it)
                if called.contains(plain(String(parts[2]))) || called.contains(plain(String(parts[1]))) || Self.parts.contains(maker(core)) || Self.parts.contains(bundle) { continue }
                if asked.insert(core).inserted, known(core) || known(bundle) { alive.insert(bundle) }
                all[bundle, default: []].append(Trace(path: whole + "/" + file))
            }
        }
        // A cache alone may be a program's in the Terminal, or a part of some app: an app that was here left settings or data too.
        return all.filter { bundle, traces in !alive.contains(bundle) && traces.contains { Self.sure.contains((($0.path as NSString).deletingLastPathComponent as NSString).lastPathComponent) } }
            .map { Ghost(bundle: $0.key, name: Junk.words($0.key), traces: $0.value.sorted { $0.path < $1.path }) }.sorted { $0.name < $1.name }
    }
    /// Whose programs macOS starts by itself, and that are there: a tool may have no app at all. (A helper alone is often a leftover.)
    private func services() -> [String] {
        [home + "/Library/LaunchAgents", system + "/Library/LaunchAgents", system + "/Library/LaunchDaemons"].flatMap { folder in
            ((try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasSuffix(".plist") }.flatMap { file -> [String] in
                let about = NSDictionary(contentsOfFile: folder + "/" + file)
                let words = about?["ProgramArguments"] as? [String] ?? []
                guard let program = about?["Program"] as? String ?? words.first, !program.contains("/PrivilegedHelperTools/"), access(program, F_OK) == 0, Self.leads(program, words) else { return [] }
                return [Self.core(file), about?["Label"] as? String].compactMap { $0 }
            }
        }
    }
    /// A shell, open or env starts something else: is that still there? Yes, if it can't be told.
    static func leads(_ program: String, _ words: [String]) -> Bool {
        guard ["sh", "bash", "zsh", "open", "env"].contains((program as NSString).lastPathComponent), program.hasPrefix("/bin/") || program.hasPrefix("/usr/bin/") else { return true }
        let rest = words.dropFirst()
        if rest.contains(where: { access($0, F_OK) == 0 }) { return true }
        if rest.contains(where: { word in word.contains { "\"'\\$~`".contains($0) } }) { return true }
        let command = words.firstIndex { $0.hasPrefix("-") && !$0.hasPrefix("--") && $0.hasSuffix("c") }.map { $0 + 1 }              // (sh -c "/path/tool --word": words in one)
        var places: [String] = []
        for n in words.indices.dropFirst() {
            if n != command, words[n].hasPrefix("/") { places.append(words[n]); continue }
            places += words[n].split(whereSeparator: { " \t\n;&|()<>".contains($0) }).map(String.init)
        }
        places.removeAll { place in !place.hasPrefix("/") || ["/bin/", "/usr/bin/", "/dev/"].contains { place.hasPrefix($0) } }
        return places.isEmpty || places.contains { access($0, F_OK) == 0 }
    }
    private static let sure: Set<String> = ["Application Support", "Containers", "Preferences", "Saved Application State"]
    /// Parts that many apps are made of, and tools: their folders are nobody's in particular.
    private static let parts: Set<String> = ["org.sparkle-project", "com.firebase", "com.crashlytics", "io.branch", "com.onevcat", "com.zoho", "org.swift", "com.install4j", "com.android", "com.vercel", "com.google",
                                             "com.microsoft", "com.adobe", "com.facebook", "com.segment", "com.amplitude", "com.mixpanel", "com.bugsnag", "io.sentry", "com.oracle", "org.python", "org.nodejs", "org.gnu",
                                             "org.libreoffice.script", "com.electron.app", "com.github.electron", "org.cocoapods", "com.revenuecat", "com.launchdarkly", "com.plausiblelabs", "org.alamofire", "com.tencent"]

    /// Apps that brought a part for macOS itself: only Finder takes that out with them.
    static func isDeep(_ app: App) -> Bool { FileManager.default.fileExists(atPath: app.path + "/Contents/Library/SystemExtensions") }

    /// What it starts by itself, stopped before its file goes.
    static func stopAgents(_ traces: [Trace], home: String = NSHomeDirectory()) {
        for trace in traces where trace.path.hasPrefix(home + "/Library/LaunchAgents/") {
            let run = Process()
            run.executableURL = URL(fileURLWithPath: "/bin/launchctl")
            run.arguments = ["bootout", "gui/\(getuid())", trace.path]
            (run.standardOutput, run.standardError) = (FileHandle.nullDevice, FileHandle.nullDevice)
            if (try? run.run()) != nil { run.waitUntilExit() }
        }
    }
}
