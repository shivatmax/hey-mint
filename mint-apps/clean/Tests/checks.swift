// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit
import SwiftUI

/// A home folder that is made up.
final class House {
    let home: String
    init() {
        home = realpath(NSTemporaryDirectory(), nil).map { String(cString: $0) }! + "/clean-\(UUID().uuidString)/Homes/Alex"
        try! FileManager.default.createDirectory(atPath: home + "/.Trash", withIntermediateDirectories: true)
        Self.all.append(((home as NSString).deletingLastPathComponent as NSString).deletingLastPathComponent)
    }
    nonisolated(unsafe) private static var all: [String] = []
    static func sweep() { all.forEach { try? FileManager.default.removeItem(atPath: $0) } }
    @discardableResult func file(_ path: String, _ size: Int = 10_000, fill: UInt8 = 7, days: Double = 0) -> String {
        let whole = path.hasPrefix("/") ? path : home + "/" + path
        try! FileManager.default.createDirectory(atPath: (whole as NSString).deletingLastPathComponent, withIntermediateDirectories: true)
        FileManager.default.createFile(atPath: whole, contents: Data(repeating: fill, count: size))
        return whole
    }
    func plist(_ path: String, _ values: [String: Any]) { let whole = file(path, 1); (values as NSDictionary).write(toFile: whole, atomically: true) }
    func has(_ path: String) -> Bool { FileManager.default.fileExists(atPath: path.hasPrefix("/") ? path : home + "/" + path) }
    func trash(_ url: URL) throws -> URL? {
        let to = URL(fileURLWithPath: home + "/.Trash/" + UUID().uuidString + "-" + url.lastPathComponent)
        try FileManager.default.moveItem(at: url, to: to)
        return to
    }
    var folder: URL { URL(fileURLWithPath: home + "/data") }
    func bin() -> Bin { Bin(rules: Junk(home: home).rules, folder: folder, trash: trash) }
}

func rulesTests() {
    let house = House(), home = house.home, rules = Junk(home: home).rules
    let may = ["Library/Caches/com.example.app", "Library/Application Support/Example/Cache", "Library/Preferences/com.example.app.plist", "Documents/old.mov", "Downloads/App.dmg", "Projects", ".npm/_cacache",
               "Library/Caches/Homebrew", "Library/Developer/Xcode/DerivedData", "Library/Caches/com.apple.dt.Xcode", "Library/Containers/com.example.app", "Library/Preferences/Example Settings", "Library/Preferences/ByHost/com.example.app.ABC.plist"]
    let never = ["", "Library", "Documents", "Desktop", "Downloads", "Library/Caches", "Library/Application Support", "Library/Keychains/login.keychain-db", "Library/Mail/V10", "Library/Messages/chat.db", ".ssh/id_ed25519", ".ssh", ".zshrc", ".npm", ".config/app",
                 "Library/Mobile Documents/com~apple~CloudDocs/a.txt", "Library/CloudStorage/Dropbox/a", "Pictures/Photos Library.photoslibrary", "Pictures/Photos Library.photoslibrary/originals/1.heic", "Library/Caches/CloudKit", "Library/Caches/com.apple.bird", "library/keychains/x",
                 "Library/Caches/JetBrains/IntelliJ/LocalHistory", "Library/Application Support/Hey Mint", "Library/Application Support/AddressBook/x", "Library/Preferences/com.apple.dock.plist", "Library/Group Containers/group.com.apple.notes", "Library/Fonts/x.ttf", ".Trash/x", "Library/Group Containers/243LU875E5.groups.com.apple.podcasts", "Library/Group Containers/group.is.workflow.shortcuts", "Documents/../Library/Keychains/x", "Library/Application Support/Hey Mint/memory/x",
                 "Library/Application Support/CallHistoryDB/x", "Library/Application Support/SyncServices", "Library/Preferences/MobileMeAccounts.plist", "Library/Preferences/loginwindow.plist", "Library/Preferences/ByHost", "Library/Preferences/ByHost/com.apple.screensaver.ABC.plist", "Library/Preferences/ByHost/.GlobalPreferences.ABC.plist", "Library/Caches/Google/AndroidStudio2025.1", "Library/Caches/Other/LocalHistory/x"]
    for path in may { house.file(path + "/x", 1); check(rules.why(home + "/" + path) == nil, "may go: \(path): \(rules.why(home + "/" + path) ?? "")") }
    for path in never { check(rules.why(home + "/" + path) != nil, "never: \(path)") }
    for path in ["/", "/System/Library/x", "/usr/bin/ls", "/Library", "/Library/Fonts/x", "/Applications", "/Applications/Utilities", "/Applications/Safari.app", "/Applications/Hey Mint.app", "/Users", NSHomeDirectory() + "/Documents/x", "/etc/hosts", "/private/var/db/x", "/Volumes", "/Volumes/Disk", "/Volumes/Disk/.Trashes/501/x", "relative/x", "/Library/LaunchDaemons/com.apple.x.plist"] {
        check(rules.why(path) != nil, "never: \(path)")
    }
    // a link that leads somewhere closed
    try? FileManager.default.createDirectory(atPath: home + "/Library/Keychains", withIntermediateDirectories: true)
    house.file("Library/Keychains/login", 1)
    try? FileManager.default.createSymbolicLink(atPath: home + "/Documents/way", withDestinationPath: home + "/Library/Keychains")
    check(rules.why(home + "/Documents/way/login") != nil, "through a link into Keychains")
    check(rules.why(home + "/Documents/way") == nil, "the link itself may go")
    let locked = house.file("Documents/locked.txt", 1)
    chflags(locked, UInt32(UF_IMMUTABLE))
    check(rules.why(locked) != nil, "locked in Finder")
    chflags(locked, 0)
    // a folder with a library in it
    house.file("Movies/Archive/Old/Family.photoslibrary/originals/1.heic", 1)
    house.file("Movies/Trip/1.mov", 1)
    house.file("Library/Caches/Other/2025/LocalHistory/x", 1)
    check(rules.why(home + "/Movies/Archive") == nil && rules.hides(home + "/Movies/Archive")?.contains("Family.photoslibrary") == true && rules.hides(home + "/Movies/Trip") == nil, "a photo library somewhere in a folder")
    check(rules.hides(home + "/Library/Caches/Other") != nil, "an editor's history somewhere in a cache")
    house.file("Library/Containers/com.cam.app/Data/Pictures/Shots.photoslibrary/x", 1)
    check(rules.hides(home + "/Library/Containers/com.cam.app") != nil && rules.hides(home + "/Library/Containers/com.example.app") == nil, "or in what an app keeps")
    let bin = house.bin(), out = bin.take([Load(path: home + "/Movies/Archive", size: 1), Load(path: home + "/Library/Caches/Other", size: 1, atOnce: true), Load(path: home + "/Movies/Trip", size: 1)], title: "Folders")
    check(out.left.count == 2 && out.receipt.moved.count == 1 && house.has("Movies/Archive/Old/Family.photoslibrary/originals/1.heic") && house.has("Library/Caches/Other/2025/LocalHistory/x"), "both stay: \(out.left)")
}

func walkTests() {
    let house = House(), home = house.home
    house.file("Movies/big.mov", 3_000_000)
    house.file("Movies/deep/er/still/more/x.bin", 400_000)
    house.file("Documents/a.txt", 5000)
    let app = house.file("Things/Some.app/Contents/x", 2_500_000)
    house.file("Library/Caches/big.bin", 2_200_000)
    link(home + "/Movies/big.mov", home + "/Movies/same.mov")
    try? FileManager.default.createSymbolicLink(atPath: home + "/Documents/round", withDestinationPath: home)
    let walk = Walk(root: home)
    (walk.big, walk.twin) = (2_000_000, 1000)
    walk.all()
    check(walk.sizes[home + "/Movies"]! == Disk.size(home + "/Movies"), "a folder's size: \(walk.sizes[home + "/Movies"]!) \(Disk.size(home + "/Movies"))")
    check((3_400_000...3_500_000).contains(walk.sizes[home + "/Movies"]!), "a file with two names counts once: \(walk.sizes[home + "/Movies"]!)")
    check(walk.sizes[home] == walk.total && walk.total == Disk.size(home), "the whole is the sum: \(walk.sizes[home] ?? 0) \(walk.total) \(Disk.size(home))")
    check(walk.files.map(\.name).sorted() == ["Some.app", "big.bin", "big.mov"] || walk.files.map(\.name).sorted() == ["Some.app", "big.bin", "same.mov"], "big ones, an app as one: \(walk.files.map(\.name))")
    check(walk.sizes[home + "/Movies/deep/er"] != nil && !walk.alike.values.joined().contains(app), "nothing in an app is a copy")
    let before = walk.total
    walk.drop(home + "/Movies/deep", 400_000)
    check(walk.total == before - 400_000 && walk.sizes[home + "/Movies/deep"] == nil, "smaller after something went")
    let shut = Walk(root: home)
    shut.shut = [home + "/Library", home + "/Movies/deep"]
    shut.all()
    check(shut.sizes[home + "/Library"] == nil && Set(shut.unseen) == shut.shut, "what is shut is not looked into: \(shut.unseen)")
    let flag = Flag()
    flag.raise()
    let stopped = Walk(root: home)
    stopped.all(stop: { flag.isUp })
    check(stopped.total < before, "it stops")
    check(Disk.size(home + "/nothing") == 0, "nothing is nothing")
}

func twinTests() {
    let house = House()
    let one = house.file("Documents/a.bin", 200_000), two = house.file("Desktop/b.bin", 200_000)
    house.file("Documents/c.bin", 200_000, fill: 8)
    var data = Data(repeating: 7, count: 200_000)
    data[199_999] = 1
    let end = house.file("Documents/d.bin", 1)
    try! data.write(to: URL(fileURLWithPath: end))
    let walk = Walk(root: house.home)
    walk.twin = 1000
    walk.all()
    let found = Twins.find(walk.alike)
    check(found.count == 1 && Set(found.first?.files ?? []) == [one, two], "only what is the same to the last byte: \(found)")
    link(one, house.home + "/Documents/second-name")
    check(Twins.find([200_000: [one, house.home + "/Documents/second-name"]]).isEmpty && Twins.still(one, [house.home + "/Documents/second-name"]).isEmpty, "one file with two names is not two")
    try? FileManager.default.removeItem(atPath: house.home + "/Documents/second-name")
    for (n, place) in ["Library/Application Support/A", "Library/Application Support/B"].enumerated() { house.file(place + "/db.bin", 300_000 + n * 0, fill: 9) }
    for root in [house.home, house.home + "/Library", (house.home as NSString).deletingLastPathComponent] {
        let walk = Walk(root: root, home: house.home)
        walk.twin = 1000
        walk.all()
        check(!walk.alike.values.joined().contains { $0.hasSuffix("db.bin") }, "what apps keep is never a copy, from \(root.suffix(12))")
    }
    check(found.first?.extra == 200_000, "one of them is extra")
    check(Twins.still(one, [two, end]) == [two], "looked at again before it goes")
    try! Data([1]).write(to: URL(fileURLWithPath: two))
    check(Twins.still(one, [two]).isEmpty, "changed since: it stays")
    try? FileManager.default.removeItem(atPath: one)
    check(Twins.still(one, [end]).isEmpty, "the one that stays has gone: nothing goes")
}

func junkTests() {
    let house = House(), home = house.home
    house.file("Library/Caches/com.example.photo/x", 6_000_000)
    house.file("Library/Caches/com.example.photo.ShipIt/x", 100_000)
    house.file("Library/Caches/com.apple.bird/x", 9_000_000)
    house.file("Library/Caches/com.open.now/x", 8_000_000)
    house.file("Library/Caches/Mystery/x", 7_000_000)
    house.file("Library/Caches/Homebrew/downloads/x", 5_500_000)
    for n in 0..<4 { house.file("Library/Caches/com.small.n\(n)/x", 20_000) }
    house.file("Library/Application Support/Chatty/Cache/x", 7_000_000)
    house.file("Library/Application Support/Chatty/Cookies", 100)
    house.file("Library/Application Support/Chatty/messages.db", 7_000_000)
    house.file("Library/Application Support/Game/Cache/level", 7_000_000)                 // not built on Chromium: who knows what this is
    house.file("Library/Application Support/Google/Chrome/Local State", 10)
    house.file("Library/Application Support/Google/Chrome/Default/Preferences", 10)
    house.file("Library/Application Support/Google/Chrome/Default/Code Cache/x", 6_500_000)
    house.file("Library/Application Support/Google/Chrome/Default/History", 6_500_000)
    house.file("Library/Containers/com.boxed.app/Data/Library/Caches/x/y", 6_100_000)
    house.file("Library/Containers/com.boxed.app/Data/Documents/mine", 6_100_000)
    house.file("Library/Logs/Example/x.log", 30_000)
    house.file("Library/Logs/Mint/x.log", 30_000)
    house.file("Library/Caches/io.github.shivatmax.heymint/x", 6_000_000)
    house.file("Library/Caches/Code/x", 6_200_000)
    house.file("Library/Caches/Google/Chrome/Default/Cache/x", 6_300_000)
    house.file("Library/Caches/Google/AndroidStudio2025.1/LocalHistory/x", 6_300_000)
    house.file("Library/Caches/Google/Something 2.1/x", 6_400_000)
    house.file("Library/Caches/Mozilla/updates/x", 6_600_000)
    house.file("Library/Caches/com.an.editor/LocalHistory/x", 6_600_000)
    house.file("Documents/Boxed/mine", 6_700_000)
    try! FileManager.default.createDirectory(atPath: home + "/Library/Containers/com.linked.app/Data/Library", withIntermediateDirectories: true)
    try! FileManager.default.createSymbolicLink(atPath: home + "/Library/Containers/com.linked.app/Data/Library/Caches", withDestinationPath: home + "/Documents/Boxed")
    house.file(".npm/_cacache/x", 50_000)
    house.file(".m2/repository/x", 50_000)
    let old = house.file("Downloads/Old.dmg", 50_000)
    house.file("Downloads/Letter.pdf", 50_000)
    var junk = Junk(home: home, apps: [Who(id: "com.example.photo", name: "Photo Booth Pro"), Who(id: "com.open.now", name: "Open Now", runs: true), Who(id: "com.chatty", name: "Chatty"), Who(id: "com.google.Chrome", name: "Google Chrome"), Who(id: "com.boxed.app", name: "Boxed"), Who(id: "com.microsoft.VSCode", name: "Visual Studio Code")])
    check(junk.look([.installers]).isEmpty, "a new installer may still be wanted")
    junk.now = Date().addingTimeInterval(9 * 86400)
    let heaps = junk.look(), all = heaps.flatMap(\.items)
    func item(_ title: String) -> Item? { all.first { $0.title == title } }
    let paths = all.flatMap(\.paths)
    check(item("Photo Booth Pro")?.on == true && item("Photo Booth Pro")?.paths.count == 2, "an app's caches together, with its name: \(all.map(\.title))")
    check(item("Open Now")?.on == false, "not ticked while the app is open")
    check(item("Mystery")?.on == false, "nobody's: not ticked")
    check(item("Chatty")?.paths == [home + "/Library/Application Support/Chatty/Cache"], "only the cache of it: \(item("Chatty")?.paths ?? [])")
    check(item("Google Chrome")?.paths == [home + "/Library/Caches/Google/Chrome", home + "/Library/Application Support/Google/Chrome/Default/Code Cache"] && item("Google Chrome")?.on == true, "of a browser's profile: \(item("Google Chrome")?.paths ?? [])")
    check(item("Boxed")?.paths == [home + "/Library/Containers/com.boxed.app/Data/Library/Caches/x"], "in its container: \(item("Boxed")?.paths ?? [])")
    check(item("Visual Studio Code")?.on == true, "a folder with another name than its app")
    check(item("4 small ones")?.owner(1) == "" && item("4 small ones")?.paths.count == 4, "small ones are one line")
    let two = Junk.together([Item(id: "a", title: "A", paths: ["/a", "/b"], size: 5, app: "one"), Item(id: "c", title: "C", paths: ["/c"], size: 5, app: "two"), Item(id: "d", title: "D", paths: ["/d"], size: 5)])
    check(two.count == 1 && (0..<4).map { two[0].owner($0) } == ["one", "one", "two", ""], "and still know whose each is")
    check(item("Google ▸ Something 2.1")?.on == false && item("Mozilla ▸ Updates")?.on == false, "a maker's folder: each by itself, and what nobody knows isn't ticked: \(all.map(\.title))")
    check(!paths.contains { $0.contains("AndroidStudio") || $0.contains("com.an.editor") || $0.hasSuffix("/Google") || $0.contains("com.linked.app") }, "no editor's history, no maker's whole folder, nothing behind a link")
    check(Junk.isIdentifier("com.example.app") && !Junk.isIdentifier("Something 2.1.3") && !Junk.isIdentifier("AndroidStudio2025.1.2"), "what an identifier is")
    check(!paths.contains { $0.contains("com.apple.bird") || $0.contains("Game") || $0.contains("History") || $0.contains("messages") || $0.contains("Documents/mine") || $0.contains("Logs/Mint") || $0.contains("heymint") || $0.contains("Letter") }, "never: \(paths)")
    check(item("npm")?.on == true && item("Maven")?.on == false && item("npm")?.again == false && item("Photo Booth Pro")?.again == true, "only caches and logs may be deleted at once")
    check(item("Photo Booth Pro")?.sizes.count == 2 && item("Photo Booth Pro")?.sizes.reduce(0, +) == item("Photo Booth Pro")?.size, "the size of each folder")
    check(all.first { $0.id == old }.map { !$0.on && !$0.again } == true, "an old installer is offered, not ticked")
    check(paths.filter { $0.contains("Homebrew") }.count == 1, "nothing twice")
    check(heaps.map(\.kind) == [.caches, .logs, .installers, .developer], "\(heaps.map(\.kind))")
    check(paths.allSatisfy { junk.rules.why($0) == nil }, "all of it may go")
    junk.shut = [home + "/Library/Containers"]
    check(!junk.look([.caches]).flatMap(\.items).contains { $0.title == "Boxed" }, "what macOS would ask about is left alone")
    check(Junk.words("com.example.photo-booth") == "Photo Booth" && Junk.words("Mystery") == "Mystery", "names: \(Junk.words("com.example.photo-booth"))")
}

func binTests() {
    let house = House(), bin = house.bin()
    let one = house.file("Library/Caches/com.a.b/x", 40_000), two = house.file("Documents/film.mov", 70_000), key = house.file("Library/Keychains/k", 10)
    let folder = (one as NSString).deletingLastPathComponent
    var out = bin.take([Load(path: folder, size: 40_000), Load(path: two, size: 70_000), Load(path: key, size: 10), Load(path: house.home + "/Documents/no", size: 1)], title: "Test")
    check(out.receipt.moved.count == 2 && out.left.map(\.path) == [key] && house.has(key), "what may go goes, a key stays: \(out.left)")
    check(!house.has(folder) && out.receipt.size == 110_000, "moved")
    check(house.bin().open().first?.id == out.receipt.id, "written down: another one knows it")
    house.file("Library/Caches/com.a.b/new", 10)
    var back = house.bin().putBack(out.receipt.id)
    check(back.done == 1 && back.left == [folder] && house.has(two) && house.has("Library/Caches/com.a.b/new"), "back, but never over something new: \(back)")
    try? FileManager.default.removeItem(atPath: folder)
    back = house.bin().putBack(out.receipt.id)
    check(back.done == 1 && house.has(one), "and later, when there is room")

    let other = house.file(".Trash/mine.txt", 10)
    out = bin.take([Load(path: two, size: 70_000)], title: "Film")
    let freed = bin.free(out.receipt.id)
    check(freed.size == 70_000 && freed.left == 0 && house.has(other), "frees only what it put there itself")
    check(!FileManager.default.fileExists(atPath: out.receipt.moved[0].to) && bin.back == 70_000 && house.bin().back == 70_000, "gone, and counted")
    check(bin.free(out.receipt.id).size == 0 && bin.back == 70_000, "not twice")

    // the Trash was emptied, or a disk is away
    let six = house.file("Documents/six", 100)
    out = bin.take([Load(path: six, size: 100)], title: "Six")
    try! FileManager.default.removeItem(atPath: out.receipt.moved[0].to)
    back = bin.putBack(out.receipt.id)
    check(back.done == 0 && back.lost == 1 && Model.words(back).contains("can't come back"), "not in the Trash any more: it says so: \(back)")
    var away = Receipt(title: "Away")
    away.moved = [Moved(from: "/Volumes/None-\(getpid())/a", to: "/Volumes/None-\(getpid())/.Trashes/501/a", size: 5, file: 1)]
    bin.note(away)
    back = bin.putBack(away.id)
    check(back.left.count == 1 && bin.open().contains { $0.id == away.id }, "its disk is away: kept for later")
    check(bin.free(away.id).left == 1 && bin.open().contains { $0.id == away.id }, "nor forgotten when freeing")

    // an app's files only once the app has gone
    let app = house.file("Apps/One.app/x", 100), files = house.file("Library/Application Support/One/x", 100)
    let bundle = (app as NSString).deletingLastPathComponent, data = (files as NSString).deletingLastPathComponent
    check(bin.take([Load(path: data, size: 100, after: bundle)], title: "One").left.count == 1 && house.has(files), "the app stays, so its data stays")
    out = bin.take([Load(path: bundle, size: 100)], title: "One")
    out = bin.take([Load(path: data, size: 100, after: bundle)], title: "One", more: out.receipt)
    check(out.receipt.moved.count == 2 && house.bin().open().filter { $0.title == "One" }.count == 1, "one receipt for both")
    try! FileManager.default.createSymbolicLink(atPath: house.home + "/Documents/link", withDestinationPath: six)
    check(bin.take([Load(path: house.home + "/Documents/link", size: 1, byFinder: true)], title: "Link").locked.isEmpty, "Finder never gets a link")

    // written down before something slow is deleted
    let slow = house.file("Library/Caches/com.slow/x", 100), quick = house.file("Documents/quick", 100)
    var known = 0
    out = bin.take([Load(path: (slow as NSString).deletingLastPathComponent, size: 1, atOnce: true), Load(path: quick, size: 100)], title: "Slow") { _ in
        if known == 0 { known = house.has(slow) && !house.has(quick) ? 1 : 2 }
    }
    check(known == 1, "what goes to the Trash goes first")

    // more than a few: all of them can come back
    let lots = House(), store = lots.bin()
    for n in 0..<20 { _ = store.take([Load(path: lots.file("Documents/lots/\(n)", 100), size: 100)], title: "\(n)") }
    check(lots.bin().open().count == 20 && lots.bin().open().last.map { lots.bin().putBack($0.id).done } == 1 && lots.has("Documents/lots/0"), "the first of twenty is still known")
    // a cache of which one file can't go
    let half = lots.file("Library/Caches/com.half.way/a", 40_960), stuck = lots.file("Library/Caches/com.half.way/keep/z", 40_960), top = (half as NSString).deletingLastPathComponent
    chflags(stuck, UInt32(UF_IMMUTABLE))
    let whole = Disk.size(top)
    out = store.take([Load(path: top, size: whole, atOnce: true)], title: "Half")
    check(out.locked.isEmpty && out.left.first?.why.contains("all of it") == true && out.receipt.gone == whole - Disk.size(top) && lots.has(stuck), "says that a part is still there: \(out.receipt.gone) of \(whole)")
    chflags(stuck, 0)
    // nothing goes that can't be written down
    let closed = Bin(rules: Junk(home: lots.home).rules, folder: URL(fileURLWithPath: stuck + "/no"), trash: lots.trash), kept = lots.file("Documents/kept", 10)
    out = closed.take([Load(path: kept, size: 10)], title: "Kept")
    check(out.left.count == 1 && lots.has(kept), "no way to remember it: it stays")

    // a file, then the folder it was in: put back in either order, all is as it was. In an app's data, too
    func toss(_ path: String, _ title: String) -> String { store.take([Load(path: lots.home + "/" + path, size: Disk.size(lots.home + "/" + path))], title: title).receipt.id }
    for place in ["Documents/Trip", "Library/Application Support/Bar"] {
        for fileFirst in [true, false] {
            lots.file(place + "/Day 1/a.mov", 100); lots.file(place + "/Day 1/b.mov", 100)
            let small = toss(place + "/Day 1/a.mov", "a"), middle = toss(place + "/Day 1", "Day 1"), big = toss(place, "Trip")
            for id in fileFirst ? [small, middle, big] : [big, middle, small] {
                back = store.putBack(id)
                if id == small, fileFirst { check(back.done == 1 && back.put.count == 3 && Model.words(back) == "Back where it was. The folder it was in came back, too: \((place as NSString).lastPathComponent), Day 1.", "with its folders: \(Model.words(back))") }
            }
            check(lots.has(place + "/Day 1/a.mov") && lots.has(place + "/Day 1/b.mov") && !lots.has(place + " (put back)") && !store.open().contains { [small, middle, big].contains($0.id) }, "as it was: \(place) \(fileFirst)")
        }
    }
    // the folder in between is gone for good: the one above it is still the real one
    for place in ["Documents/Tour", "Library/Application Support/Tour"] {
        lots.file(place + "/Day 1/a.mov", 100); lots.file(place + "/keep.mov", 100)
        let file = toss(place + "/Day 1/a.mov", "a"), day = toss(place + "/Day 1", "Day 1"), tour = toss(place, "Tour")
        _ = store.free(day)
        back = store.putBack(file)
        check(back.done == 1 && back.too == ["Tour"] && lots.has(place + "/Day 1/a.mov") && lots.has(place + "/keep.mov") && !store.open().contains { $0.id == tour }, "the real one, not a new one: \(back.too)")
    }
    // an older folder of the same name in the Trash has nothing to do with it
    lots.file("Projects/web/old", 100)
    let older = toss("Projects/web", "web")
    lots.file("Projects/web/big.zip", 100)
    let zip = toss("Projects/web/big.zip", "zip")
    try! FileManager.default.removeItem(atPath: lots.home + "/Projects/web")
    back = store.putBack(zip)
    check(back.done == 1 && back.too.isEmpty && lots.has("Projects/web/big.zip") && !lots.has("Projects/web/old") && store.open().contains { $0.id == older }, "only the very folder it was in")
    // its folder can't come back, because the app has a new one: the file still does
    lots.file("Library/Application Support/Baz/sub/f", 100)
    let f = toss("Library/Application Support/Baz/sub/f", "f"), baz = toss("Library/Application Support/Baz", "Baz")
    lots.file("Library/Application Support/Baz/new", 5)
    check(store.putBack(f).done == 1 && lots.has("Library/Application Support/Baz/sub/f") && store.putBack(baz).left.count == 1, "nothing waits for each other")
    // both on one receipt, in any order
    let inner = lots.file("Documents/Both/a", 100)
    lots.file("Documents/Both/b", 100)
    let both = store.take([Load(path: inner, size: 100), Load(path: lots.home + "/Documents/Both", size: 100)], title: "Both").receipt.id
    check(store.putBack(both).done == 2 && lots.has(inner) && lots.has("Documents/Both/b") && !lots.has("Documents/Both (put back)"), "the folder first")
    // the folder was emptied from the Trash: the file still comes back
    let alone = lots.file("Documents/Lone/a", 100)
    let lone = store.take([Load(path: alone, size: 100)], title: "a").receipt.id, away2 = store.take([Load(path: lots.home + "/Documents/Lone", size: 100)], title: "Lone").receipt
    try! FileManager.default.removeItem(atPath: away2.moved[0].to)
    check(store.putBack(lone).done == 1 && lots.has(alone), "nothing to wait for")
    // names
    let long = String(repeating: "n", count: 250), names = Bin(rules: Junk(home: lots.home).rules, folder: lots.folder.appendingPathComponent("names")) { url in
        let to = URL(fileURLWithPath: lots.home + "/.Trash/" + UUID().uuidString)
        try FileManager.default.moveItem(at: url, to: to)
        return to
    }
    for (name, new) in [("Backup 26.12.2026/x", "Backup 26.12.2026 (put back)/x"), ("Letter.rtfd/x", "Letter (put back).rtfd/x"), ("www.example.com/x", "www.example.com (put back)/x"), ("Mr. Fox/x", "Mr. Fox (put back)/x"), (long, String(repeating: "n", count: 235) + " (put back)")] {
        lots.file("Documents/" + name, 100)
        let top = String(name.split(separator: "/")[0]), old = names.take([Load(path: lots.home + "/Documents/" + top, size: 100)], title: "Name").receipt.id
        lots.file("Documents/" + name, 5)
        back = names.putBack(old)
        check(back.done == 1 && lots.has("Documents/" + new), "a name for it: \(back.put.map(\.place))")
        check(Model.words(back).hasPrefix("Something new has its name, so it is next to it: "), "\(Model.words(back))")
    }
    // a project thrown away and cloned again, twice
    for (n, name) in ["app (put back)", "app (put back 2)"].enumerated() {
        lots.file("Projects/app/.git/HEAD", 100 + n)
        let old = store.take([Load(path: lots.home + "/Projects/app", size: 300)], title: "app").receipt.id
        lots.file("Projects/app/new.swift", 5)
        check(lots.bin().putBack(old).done == 1 && lots.has("Projects/" + name + "/.git/HEAD") && !lots.has("Projects/app/.git") && lots.has("Projects/app/new.swift"), "two projects, not one: \(name)")
    }
    let photo = lots.file("Pictures/a.b.jpg", 100), pic = lots.bin().take([Load(path: photo, size: 100)], title: "a").receipt.id
    lots.file("Pictures/a.b.jpg", 5)
    check(lots.bin().putBack(pic).done == 1 && lots.has("Pictures/a.b (put back).jpg") && (try? Data(contentsOf: URL(fileURLWithPath: photo)))?.count == 5, "a file keeps its ending")
    // an app's data, and an app: a new one is there, so the old one waits in the Trash
    for path in ["Library/Application Support/Foo", "Applications/Foo.app", ".npm/_cacache"] {
        lots.file(path + "/old", 100)
        let old = lots.home + "/.Trash/old-\(path.count)"
        try! FileManager.default.moveItem(atPath: lots.home + "/" + path, toPath: old)
        var about = stat()
        lstat(old, &about)
        var receipt = Receipt(title: path)
        receipt.moved = [Moved(from: lots.home + "/" + path, to: old, size: 100, file: about.st_ino)]
        store.note(receipt)
        lots.file(path + "/new", 5)
        back = store.putBack(receipt.id)
        check(back.done == 0 && back.left.count == 1 && !lots.has(path + "/old") && lots.has(old + "/old"), "never mixed: \(path)")
        try! FileManager.default.removeItem(atPath: lots.home + "/" + path)
        check(store.putBack(receipt.id).done == 1 && lots.has(path + "/old"), "and back when there is room: \(path)")
    }

    // someone put something else in its place in the Trash
    let three = house.file("Documents/three", 100)
    out = bin.take([Load(path: three, size: 100)], title: "Three")
    let there = out.receipt.moved[0].to
    try! FileManager.default.moveItem(atPath: there, toPath: house.home + "/saved")
    house.file(there, 50)
    check(bin.free(out.receipt.id).size == 0 && house.has(there), "another file with that name in the Trash stays")

    let four = house.file("Library/Caches/com.c.d/x", 100)
    out = bin.take([Load(path: (four as NSString).deletingLastPathComponent, size: 100, atOnce: true)], title: "At once")
    check(out.receipt.gone == 100 && out.receipt.moved.isEmpty && !house.has(four), "deleted at once, if that was chosen")

    let many = (0..<30).map { house.file("Documents/many/\($0)", 100) }
    var cut: Bin!
    cut = Bin(rules: Junk(home: house.home).rules, folder: house.folder) { url in
        if url.lastPathComponent == "9" { DispatchQueue.global().async { cut.halt() }; usleep(50_000) }
        return try house.trash(url)
    }
    out = cut.take(many.map { Load(path: $0, size: 100) }, title: "Many")
    check(out.receipt.moved.count == 10 && house.bin().open().first?.moved.count == 10 && house.has(many[10]), "cut short: what went is written down: \(out.receipt.moved.count)")

    let locked = Bin(rules: Junk(home: house.home).rules, folder: house.folder) { _ in throw NSError(domain: NSCocoaErrorDomain, code: NSFileWriteNoPermissionError) }
    let five = house.file("Documents/five", 100)
    check(bin.take([Load(path: five, size: 100, byFinder: true), Load(path: key, size: 10, byFinder: true)], title: "Five").locked.map(\.path) == [five] && house.has(five), "what Finder must do is left for it, and only what may go")
    check(locked.take([Load(path: five, size: 100)], title: "Five").locked.map(\.path) == [five], "an administrator's: for Finder")
    try! Data("broken".utf8).write(to: house.folder.appendingPathComponent("receipts.json"))
    check(house.bin().receipts.isEmpty, "a broken list is an empty one")
}

func appTests() {
    let house = House(), home = house.home, root = String(home.dropLast("/Homes/Alex".count))
    func app(_ name: String, _ id: String, in folder: String = "/Applications", called: String? = nil) { house.plist(root + folder + "/\(name).app/Contents/Info.plist", ["CFBundleIdentifier": id, "CFBundleName": called ?? name]) }
    app("Notely", "com.example.notely")
    app("Notely Beta", "com.example.notely.beta")
    app("Tool", "org.tool.app", in: "/Applications/Utilities")
    app("Code Maker", "dev.code.maker", called: "Maker")
    let mine = ["Library/Application Support/Notely/x", "Library/Caches/com.example.notely/x", "Library/Caches/com.example.notely.ShipIt/x", "Library/Preferences/com.example.notely.plist", "Library/Containers/com.example.notely/x",
                "Library/Group Containers/ABCDE12345.com.example.notely/x", "Library/Group Containers/group.com.example.notely/x", "Library/Saved Application State/com.example.notely.savedState/x", "Library/LaunchAgents/com.example.notely.helper.plist",
                "Library/HTTPStorages/com.example.notely.binarycookies"]
    let not = ["Library/Caches/com.example.notely.beta/x", "Library/Preferences/com.example.notely.beta.plist", "Library/Preferences/com.example.notelyextra.plist", "Library/Application Support/Notely Beta/x", "Library/Application Support/Notely Backup/x",
               "Library/Application Support/com.example/x", "Documents/Notely/mine.txt", "Library/Preferences/com.apple.dock.plist"]
    (mine + not).forEach { house.file($0, 9000) }
    house.file(root + "/Library/LaunchDaemons/com.example.notely.daemon.plist", 10)
    var tool = Apps(home: home, system: root)
    tool.rules = Junk(home: home).rules
    let all = tool.all()
    check(all.map(\.name) == ["Code Maker", "Notely", "Notely Beta", "Tool"], "apps, also one folder down: \(all.map(\.name))")
    let notely = all.first { $0.name == "Notely" }!
    let traces = tool.traces(bundle: notely.bundle, names: notely.names, others: all.filter { $0 != notely })
    let found = Set(traces.map { String($0.path.dropFirst(home.count + 1)) })
    for path in mine { check(found.contains { path == $0 || path.hasPrefix($0 + "/") }, "belongs to it: \(path)") }
    for path in not { check(!found.contains { path == $0 || path.hasPrefix($0 + "/") }, "not its: \(path)") }
    check(traces.first { $0.path.contains("LaunchAgents") }?.kind == "Starts with your Mac" && traces.first { $0.path.contains("Caches") }?.kind == "Caches", "in words")
    check(tool.traces(bundle: "com.example.notely", names: ["Notely"], others: all).isEmpty, "another copy still needs them")
    for (bundle, names) in [("", ["Notely"]), ("notely", ["Notely"]), ("com.apple.TextEdit", ["TextEdit"])] { check(tool.traces(bundle: bundle, names: names, others: []).isEmpty, "no whole identifier: nothing") }
    house.file("Library/Application Support/Google/x", 10)
    check(!tool.traces(bundle: "com.google.thing", names: ["Google", "Music"], others: []).contains { $0.path.hasSuffix("/Google") }, "a maker's folder is not one app's")
    house.file("Library/Application Support/Firefox/Profiles/x", 10)
    let fox = App(path: "/x", bundle: "org.mozilla.firefox", name: "Firefox", names: ["Firefox"]), dev = App(path: "/y", bundle: "org.mozilla.firefoxdeveloperedition", name: "Firefox Developer Edition")
    check(tool.traces(bundle: fox.bundle, names: fox.names, others: []).contains { $0.path.hasSuffix("/Firefox") }, "Firefox alone: its profiles")
    check(!tool.traces(bundle: fox.bundle, names: fox.names, others: [dev]).contains { $0.path.hasSuffix("/Firefox") }, "with its Developer Edition: they share them")
    check(!tool.canGo(App(path: "/Applications/Hey Mint.app", bundle: "io.github.shivatmax.heymint", name: "Hey Mint")), "not Mint")

    for path in ["Library/Caches/com.gone.app/x", "Library/Application Support/com.gone.app/x", "Library/Preferences/com.gone.app.plist", "Library/Caches/org.tool.other/x", "Library/Caches/com.elsewhere.app/x", "Library/Preferences/com.elsewhere.app.plist", "Library/Caches/com.gone.app.helper/x", "Library/Caches/com.only.cache/x", "Library/Preferences/com.electron.code-maker.plist", "Library/Preferences/org.sparkle-project.Sparkle.plist", "Library/Caches/com.apple.gone/x", "Library/Application Support/Plain/x"] { house.file(path, 9000) }
    let ghosts = tool.ghosts(all) { $0 == "com.elsewhere.app" }
    check(ghosts.map(\.bundle) == ["com.gone.app"] && ghosts.first?.traces.count == 4, "left behind: only what surely has no app: \(ghosts.map(\.bundle))")
    house.plist("Library/LaunchAgents/com.gone.app.agent.plist", ["Label": "com.gone.app.agent", "ProgramArguments": [home + "/nowhere"]])
    check(tool.ghosts(all) { $0 == "com.elsewhere.app" }.map(\.bundle) == ["com.gone.app"], "what starts nothing doesn't count")
    house.plist("Library/LaunchAgents/com.gone.app.agent.plist", ["Label": "com.gone.app.agent", "ProgramArguments": [house.file("bin/tool", 1)]])
    check(tool.ghosts(all) { $0 == "com.elsewhere.app" }.isEmpty, "a tool without an app that macOS starts is still here")
    let there = house.file("bin/tool", 1)
    for (words, alive) in [(["/bin/sh", there], true), (["/bin/sh", "/gone/tool"], false), (["/usr/bin/open", "/gone/Old Tool.app"], false), (["/bin/sh", "-c", "/gone/tool --x > /dev/null"], false), (["/bin/sh", "-c", "\"/gone/a tool\""], true),
                           (["/bin/sh", "-c", "sleep 5"], true), (["/bin/sh", "-c", there + " --daemon"], true), (["/bin/zsh", "-lc", there + " >/dev/null 2>&1"], true), (["/bin/bash", "--norc", "-c", there + " --daemon"], true), (["/bin/sh", "-c", "exec " + there + ";exit"], true), (["/usr/bin/open", "-a", "Something"], true), ([there, "/gone/x"], true)] { check(Apps.leads(words[0], words) == alive, "starts something that is there: \(words)") }
    try! FileManager.default.removeItem(atPath: home + "/Library/LaunchAgents/com.gone.app.agent.plist")
    check(tool.ghosts(all, running: ["com.gone.helper"]) { _ in false }.contains { $0.bundle == "com.gone.app" } == false, "something of its maker runs")
}

@MainActor func memoryTests() {
    let memory = Memory.now()
    check(memory.all > 4_000_000_000 && memory.used > 0 && memory.used < memory.all && (1...4).contains(memory.level), "\(memory)")
    check(Eater.size(getpid()) > 1_000_000, "this program's own")
    let now = Date(), old = now.addingTimeInterval(-4 * 3600)
    func one(_ pid: pid_t, _ bundle: String, used: Date?, size: Int64 = 500_000_000, isApp: Bool = true, front: Bool = false, sounds: Bool = false) -> Eater { Eater(pid: pid, bundle: bundle, name: bundle, size: size, used: used, isApp: isApp, front: front, sounds: sounds) }
    let all = [one(1, "a", used: old), one(2, "b", used: now), one(3, "c", used: nil), one(4, "d", used: old, front: true), one(5, "e", used: old, sounds: true), one(6, "f", used: old, isApp: false), one(7, "g", used: old, size: 1000),
               one(8, "com.apple.finder", used: old), one(9, "kept", used: old)]
    check(Eater.idle(all, hours: 3, keep: ["kept"], now: now).map(\.pid) == [1], "only what nobody would miss: \(Eater.idle(all, hours: 3, keep: ["kept"], now: now).map(\.pid))")
    check(Eater.idle(all, hours: 8, keep: [], now: now).isEmpty, "not yet")
    check(all[0].mayQuit && !all[7].mayQuit && !one(1, "com.apple.dock", used: nil, isApp: false).mayQuit && one(1, "com.apple.Notes", used: nil).mayQuit, "macOS itself has no Quit button")
    let began = Date(), real = Eater.all()
    check(Date().timeIntervalSince(began) < 1.5, "quick enough to look every few seconds: \(Date().timeIntervalSince(began))")
    check(!real.contains { $0.pid == getpid() }, "not itself")
    let open = NSWorkspace.shared.runningApplications.filter { $0.activationPolicy == .regular && Eater.size($0.processIdentifier) > 0 }.count
    check(real.filter(\.isApp).count >= open - 2 && real.allSatisfy { $0.size > 0 && $0.parts > 0 }, "every open app is there: \(real.count) of \(open)")
}

@MainActor func goneTests() {
    let house = House(), folder = house.home + "/Applications"
    func app(_ name: String, _ id: String) { house.plist("Applications/\(name).app/Contents/Info.plist", ["CFBundleIdentifier": id]) }
    app("One", "com.one"); app("Two", "com.two"); app("Three", "com.three"); app("Four", "com.four")
    var said: [String] = []
    let place = house.home + "/elsewhere"
    let gone = Gone(folders: [folder], wait: 0.3, known: { $0 == "com.three" ? URL(fileURLWithPath: place) : URL(fileURLWithPath: house.home + "/.Trash/One.app") }, found: { id, name in said.append(id + " " + name) })
    func wait(_ seconds: Double) { RunLoop.main.run(until: Date().addingTimeInterval(seconds)) }
    try! FileManager.default.moveItem(atPath: folder + "/One.app", toPath: house.home + "/.Trash/One.app")
    wait(1)
    check(said == ["com.one One"], "thrown away: \(said)")
    // an update: away, and there again
    try! FileManager.default.removeItem(atPath: folder + "/Two.app")
    wait(0.1)
    app("Two", "com.two")
    wait(0.8)
    try! FileManager.default.moveItem(atPath: folder + "/Two.app", toPath: folder + "/Two New.app")
    wait(0.8)
    try! FileManager.default.moveItem(atPath: folder + "/Three.app", toPath: place)
    wait(0.8)
    gone.expect("com.four")
    try! FileManager.default.removeItem(atPath: folder + "/Four.app")
    wait(0.8)
    check(said == ["com.one One"], "an update, a new name, another place, or by us: nothing to say: \(said)")
}

@MainActor func until(_ seconds: Double = 10, _ what: () -> Bool) -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while !what() { if Date() > end { return false }; RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
    return true
}

@MainActor func modelTests() {
    let house = House(), model = Model(folder: house.folder, home: house.home, trash: house.trash, finder: { _ in false })
    let cache = house.file("Library/Caches/com.some.thing/x", 6_000_000)
    let clean = model.clean
    clean.look([.caches])
    check(until { clean.stage == .found }, "looked")
    check(clean.size >= 6_000_000 && !clean.forGood, "ticked: \(clean.size)")
    clean.tick(clean.heaps[0])
    check(clean.size == 0, "all off")
    clean.go()
    check(clean.stage == .found && house.has(cache), "nothing ticked, nothing goes")
    clean.tick(clean.heaps[0])
    clean.go()
    check(until { clean.stage == .done } && !house.has(cache) && clean.inTrash >= 6_000_000, "in the Trash")
    clean.undo()
    check(until { clean.stage == .idle } && house.has(cache), "and back")
    clean.look([.caches])
    _ = until { clean.stage == .found }
    model.after = "now"
    check(clean.forGood, "the button says that it deletes")
    clean.go()
    check(until { clean.stage == .done } && clean.gone >= 6_000_000 && clean.inTrash == 0 && !house.has(cache), "deleted at once")
    check(((try? FileManager.default.contentsOfDirectory(atPath: house.home + "/.Trash")) ?? ["?"]).isEmpty, "not in the Trash")
    model.after = "trash"

    let one = house.file("Documents/a.bin", 1_500_000), two = house.file("Desktop/b.bin", 1_500_000)
    let storage = model.storage
    storage.look()
    check(until { storage.stage == .done && !storage.filling }, "walked")
    check(Set(storage.rows.map(\.name)).isSuperset(of: ["Documents", "Desktop"]), "\(storage.rows.map(\.name))")
    storage.open(house.home + "/Documents")
    check(until { !storage.filling } && storage.rows.map(\.name) == ["a.bin"] && storage.trail.map(\.name) == ["Home", "Documents"], "into a folder: \(storage.trail)")
    storage.tab = .twins
    check(until { storage.didCompare } && storage.twins.count == 1, "copies")
    storage.pickExtras()
    check(storage.picked.count == 1, "one is ticked")
    let last = storage.picked == [one] ? two : one
    storage.tick(last)
    check(storage.picked.count == 1, "the last one can't be ticked")
    model.note = nil
    storage.removePicked()
    check(until { model.note != nil } && storage.twins.isEmpty && house.has(last) && house.has(one) != house.has(two), "one stays: \(model.note?.words ?? "")")
    check(model.note?.receipt != nil, "and there is a way back")
    check(Say.ago(Date().addingTimeInterval(-7300)) == "2 hours ago" && Say.place("/Homes/Alex/Documents/Trip/a.jpg", home: "/Homes/Alex") == "Documents ▸ Trip", "words")
}

/// An app let go on Mint Clean's tile in the notch: what goes with it shows, and nothing goes by itself.
@MainActor func dropTests() {
    let house = House(), model = Model(folder: house.folder, home: house.home, trash: house.trash, finder: { _ in false }), apps = model.apps
    house.plist("Downloads/One.app/Contents/Info.plist", ["CFBundleIdentifier": "com.one.app", "CFBundleName": "One"])
    house.plist("Applications/Mint.app/Contents/Info.plist", ["CFBundleIdentifier": "com.apple.Safari", "CFBundleName": "Mint"])
    let kept = house.file("Library/Caches/com.one.app/x", 5_000), one = house.home + "/Downloads/One.app"
    apps.elsewhere = { _ in [one] }
    apps.review(at: [one])
    apps.review(at: [house.home + "/Applications/Mint.app"])
    check(model.note != nil, "a second one that comes too early is told so")
    model.note = nil
    check(until { apps.stage == .review }, "looked at")
    check(apps.plans.map(\.name) == ["One"] && apps.plans[0].traces.map(\.path) == [house.home + "/Library/Caches/com.one.app"], "what goes with it: \(apps.plans)")
    check(house.has(one) && house.has(kept) && model.note == nil, "nothing went")
    apps.review(at: [house.home + "/Applications/Mint.app"])
    check(apps.stage == .list && model.note?.words == "Mint stays: Mint Clean doesn't remove it.", "one that stays says so: \(model.note?.words ?? "")")
    model.note = nil
    apps.review(at: [house.home + "/Downloads/nothing.app"])
    check(apps.stage == .list && model.note != nil && apps.picked.isEmpty, "one that isn't there")
    model.note = nil
    house.plist("Desktop/One.app/Contents/Info.plist", ["CFBundleIdentifier": "com.one.app", "CFBundleName": "One"])
    apps.elsewhere = { _ in [one, house.home + "/Desktop/One.app"] }
    apps.review(at: [one])
    check(until { apps.stage == .review } && apps.plans[0].traces.isEmpty && apps.ticked == [one], "another copy is still there: its files stay: \(apps.plans)")
    check(model.note?.words == "Another One is in Desktop, so its files stay.", "and it says why: \(model.note?.words ?? "")")
    model.note = nil
    apps.stage = .list
    check(apps.picked.isEmpty, "after Cancel nothing is ticked that isn't in the list")
    apps.review(at: [house.home + "/Applications/Mint.app", one])
    check(until { apps.stage == .review } && apps.plans.map(\.name) == ["One"] && model.note != nil, "the one that can go")
}

@MainActor func flowTests() {
    let house = House(), model = Model(folder: house.folder, home: house.home, trash: house.trash, finder: { _ in false })
    // deleted at once and to the Trash, both ticked
    let cache = house.file("Library/Caches/com.some.thing/x", 6_000_000), npm = house.file(".npm/_cacache/x", 3_000_000)
    model.after = "now"
    let clean = model.clean
    clean.look([.caches, .developer])
    _ = until { clean.stage == .found }
    check(!clean.forGood && clean.atOnce >= 6_000_000 && clean.how.contains("deleted at once") && clean.how.contains("goes to the Trash"), "says both: \(clean.how)")
    clean.go()
    _ = until { clean.stage == .done }
    check(!house.has(cache) && clean.gone >= 6_000_000 && clean.inTrash >= 3_000_000 && clean.words.contains("was deleted at once"), "and did both: \(clean.words)")
    // the window was closed since: another start still knows the way back
    let later = Model(folder: house.folder, home: house.home, trash: house.trash, finder: { _ in false })
    later.look()
    check(until { later.open.count == 1 } && later.open.first?.title == "Clean up", "it can be put back later, too")
    later.putBack(later.open[0].id)
    check(until { later.open.isEmpty && later.note != nil } && house.has(npm), "and it was: \(later.note?.words ?? "")")
    model.after = "trash"

    // the first of two folders of one app went by itself
    let one = house.file("Library/Caches/com.two.parts/x", 5_000_000), two = house.file("Library/Caches/com.two.parts.ShipIt/x", 7_000_000)
    clean.show([Heap(kind: .caches, items: [Item(id: "t", title: "Two", paths: [one, two].map { ($0 as NSString).deletingLastPathComponent }, size: 12_000_000, sizes: [5_000_000, 7_000_000])])])
    try! FileManager.default.removeItem(atPath: (one as NSString).deletingLastPathComponent)
    clean.go()
    _ = until { clean.stage == .done }
    check(clean.inTrash == 7_000_000, "what went counts for itself: \(clean.inTrash)")

    // only something empty went to the Trash, or is left of it there: it can still be put back
    let bare = house.home + "/Library/Caches/com.bare.app"
    try! FileManager.default.createDirectory(atPath: bare, withIntermediateDirectories: true)
    clean.show([Heap(kind: .caches, items: [Item(id: "e", title: "Bare", paths: [bare], size: 0, sizes: [0])])])
    clean.go()
    check(until { clean.stage == .done } && clean.inTrash > 0 && access(bare, F_OK) != 0, "it says so: \(clean.inTrash) \(clean.why)")
    let nothing = model.bin.take([Load(path: house.file("Library/Caches/com.nil.app/x", 1), size: 0)], title: "Nil").receipt
    (clean.receipt, clean.inTrash) = (nothing.id, 5)
    model.look()
    check(until { model.open.contains { $0.id == nothing.id } } && { clean.sync(); return clean.stage == .done && clean.inTrash > 0 }(), "empty, but there: \(clean.stage) \(clean.inTrash)")

    // a pile: the easy ones first, never what is open now
    let heap = Heap(kind: .caches, items: [Item(id: "a", title: "A", paths: ["/a"], size: 5), Item(id: "b", title: "B", paths: ["/b"], size: 5, on: false)])
    clean.show([heap])
    clean.tick(heap)
    check(clean.picked.isEmpty, "all off")
    clean.tick(heap)
    check(clean.picked == ["a"], "one click never ticks what is open or unknown")
    let unsure = Heap(kind: .developer, items: [Item(id: "x", title: "Xcode archives", paths: ["/x"], size: 5, on: false)])
    clean.show([unsure])
    clean.open = []
    clean.tick(unsure)
    check(clean.picked.isEmpty && clean.open == ["developer"], "a pile with nothing sure in it opens instead")
    let backup = Heap(kind: .backups, items: [Item(id: "p", title: "Phone", paths: ["/p"], size: 5, on: false)])
    clean.show([backup])
    clean.tick(backup)
    check(clean.picked.isEmpty, "nor a backup")

    // freed on the page Put back: Clean up doesn't offer it again
    house.file("Library/Caches/com.some.thing/x", 6_000_000)
    clean.stop()
    clean.look([.caches])
    _ = until { clean.stage == .found }
    clean.go()
    _ = until { clean.stage == .done && model.open.contains { $0.id == clean.receipt } }
    check(clean.inTrash > 0, "in the Trash first")
    model.freeAll(model.open)
    check(until { clean.stage == .idle } && clean.inTrash == 0, "old news: \(clean.title)")
    // why something stayed
    clean.left = 2
    check(clean.words.contains("2 files stayed: macOS or an app holds on to them."), "for different reasons: \(clean.words)")
    let library = house.file("Library/Application Support/Cam/x.photoslibrary/y", 100)
    clean.show([Heap(kind: .caches, items: [Item(id: "cam", title: "Cam", paths: [house.home + "/Library/Application Support/Cam"], size: 100)])])
    clean.go()
    check(until { clean.stage == .done } && clean.words.contains("1 file stayed: a library of photos") && house.has(library), "for one: \(clean.words)")
    // macOS kept a part once: the next time is another story
    clean.helped = true
    house.file("Library/Caches/com.some.thing/x", 6_000_000)
    clean.look([.caches])
    _ = until { clean.stage == .found }
    check(!clean.helped, "old news, too")
    // two clicks
    let click = house.file("Documents/click", 100), clicked = model.bin.take([Load(path: click, size: 100)], title: "Click").receipt.id
    var answers: [Int] = []
    model.putBack(clicked) { answers.append($0.lost) }
    model.putBack(clicked) { answers.append($0.lost) }
    check(until { model.busy == 0 } && answers == [0] && house.has(click) && model.note?.words == "Back where it was.", "the second click is nothing: \(answers)")
    check(Say.inside("macOS couldn't move it") == "macOS couldn't move it" && Say.inside("It is only a link") == "it is only a link", "a reason in a sentence")

    // each list has its own ticks; a folder that goes takes its files with it
    let big = house.file("Movies/Trip/big.mov", 2_000_000), a = house.file("Documents/a.bin", 1_500_000), b = house.file("Desktop/b.bin", 1_500_000)
    let storage = model.storage, walk = Walk(root: house.home, home: house.home)
    walk.big = 1_800_000
    walk.all()
    storage.took(walk)
    storage.tab = .big
    storage.tick(big)
    storage.tab = .twins
    check(until { storage.didCompare } && storage.picked.isEmpty, "no tick from the other list")
    storage.pickExtras()
    storage.tab = .big
    check(storage.picked == [big], "and it is still there")
    model.note = nil
    storage.remove([Load(path: house.home + "/Movies/Trip", size: 2_000_000)])
    check(until { model.note != nil } && storage.picked.isEmpty && !storage.big.contains { $0.path == big }, "its files went with the folder")
    storage.tab = .twins
    check(storage.picked.count == 1 && (house.has(a) && house.has(b)), "the copies are untouched")
    let before = storage.total
    model.putBack(model.note?.receipt ?? "")
    check(until { model.busy == 0 && !storage.filling } && storage.tab == .twins && storage.big.filter { $0.path == big }.count <= 1 && storage.picked.count == 1 && storage.total == before + 2_000_000, "put back: it counts again, and the ticks stay")
    // cleaned on another page: this list never took it off, so putting it back adds nothing
    let dmg = house.file("Downloads/Big.dmg", 2_500_000)
    storage.look()
    _ = until { storage.stage == .done && !storage.filling }
    let (sum, rows) = (storage.total, storage.big.count)
    let other = model.bin.take([Load(path: dmg, size: 2_500_000)], title: "Clean up").receipt.id
    model.putBack(other)
    check(until { model.busy == 0 && !storage.filling } && storage.total == sum && storage.big.count == rows, "counted once: \(storage.total) \(sum)")
    // gone before this list was made: it does, unless the list has it in the Trash
    for sees in [false, true] {
        let size = Disk.size(dmg), early = model.bin.take([Load(path: dmg, size: size)], title: "Clean up").receipt.id
        model.seesAll = sees
        storage.look()
        _ = until { storage.stage == .done && !storage.filling }
        let less = storage.total
        model.putBack(early)
        check(until { model.busy == 0 && !storage.filling } && storage.total == less + (sees ? 0 : size) && storage.big.filter { $0.path.hasSuffix("Big.dmg") }.count < 2, "counted again: \(storage.total) \(less) \(sees)")
    }
    // a folder with a big file in it, seen in the Trash and put back
    house.file("Documents/V/huge.mov", 2_500_000)
    let film = model.bin.take([Load(path: house.home + "/Documents/V", size: 2_500_000)], title: "V").receipt.id
    let seen = Walk(root: house.home, home: house.home)
    seen.big = 2_400_000
    seen.all()
    storage.took(seen)
    check(storage.big.contains { $0.path.contains(".Trash/") && $0.path.hasSuffix("huge.mov") }, "in the Trash")
    model.putBack(film)
    check(until { model.busy == 0 && !storage.filling } && storage.big.filter { $0.path.hasSuffix("huge.mov") }.map(\.path) == [house.home + "/Documents/V/huge.mov"], "and where it was: \(storage.big.map(\.path))")
    // the same, but it went after the walk; and a new folder with the name of one that went
    storage.remove([Load(path: house.home + "/Documents/V", size: Disk.size(house.home + "/Documents/V"))])
    check(until { model.busy == 0 && !house.has("Documents/V") && !storage.filling } && !storage.big.contains { $0.path.hasSuffix("huge.mov") }, "went with its folder")
    model.putBack(model.bin.open().first { $0.title == "V" }?.id ?? "")
    check(until { model.busy == 0 && !storage.filling } && storage.big.filter { $0.path.hasSuffix("huge.mov") }.map(\.path) == [house.home + "/Documents/V/huge.mov"], "and is listed again with it: \(storage.big.map(\.path))")
    house.file("Documents/U/sub/x", 3_000_000); house.file("Documents/U2/sub/x", 1_000_000)
    storage.look()
    _ = until { storage.stage == .done && !storage.filling }
    storage.remove([Load(path: house.home + "/Documents/U", size: Disk.size(house.home + "/Documents/U"))])
    _ = until { model.busy == 0 && !house.has("Documents/U") && !storage.filling }
    house.file("Documents/U/sub/x", 20_000)
    storage.open(house.home + "/Documents/U")
    check(until { !storage.filling } && storage.rows.map(\.size) == [Disk.size(house.home + "/Documents/U/sub")], "a new folder has its own size: \(storage.rows.map(\.size))")
    // looked again: nothing of the last time is shown
    storage.open(house.home)
    _ = until { !storage.filling }
    let anew = Walk(root: house.home, home: house.home)
    anew.all()
    storage.took(anew)
    check(storage.filling && storage.rows.isEmpty, "old rows don't stay")
    _ = until { !storage.filling }
    // a file, then its folder, and the file back: the folder's size is right
    house.file("Documents/W/a.mov", 3_000_000); house.file("Documents/W/b.mov", 2_000_000)
    storage.look()
    _ = until { storage.stage == .done && !storage.filling }
    let full = storage.total, whole = Disk.size(house.home + "/Documents/W")
    for path in ["Documents/W/a.mov", "Documents/W"] { storage.remove([Load(path: house.home + "/" + path, size: Disk.size(house.home + "/" + path))]); _ = until { model.busy == 0 && !house.has(path) } }
    check(until { storage.total == full - whole }, "less: \(storage.total) \(full) \(whole)")
    model.putBack(model.bin.open().first { $0.title == "a.mov" }?.id ?? "")
    _ = until { model.busy == 0 && !storage.filling }
    storage.open(house.home + "/Documents")
    check(until { !storage.filling } && storage.total == full && storage.rows.first { $0.name == "W" }?.size == whole, "all of it again: \(storage.total) \(full), \(storage.rows.map(\.size)) \(whole)")
    // far down, where the walk keeps no sizes; and another tab takes something from the folder shown
    let deep = "Documents/D/e/e/p/er"
    for name in ["a.bin", "b.bin", "c.bin"] { house.file(deep + "/in/" + name, 1_000_000) }
    house.file("Documents/D/top.bin", 500_000)
    storage.look()
    _ = until { storage.stage == .done && !storage.filling }
    func take(_ path: String) { storage.remove([Load(path: house.home + "/" + path, size: Disk.size(house.home + "/" + path))]); _ = until { model.busy == 0 && !house.has(path) && !storage.filling } }
    func shown(_ folder: String, _ name: String) -> Bool {
        storage.open(house.home + "/" + folder)
        return until { !storage.filling } && storage.rows.first { $0.name == name }?.size == Disk.size(house.home + "/" + folder + "/" + name)
    }
    take(deep + "/in/a.bin")
    check(shown(deep, "in") && shown("Documents", "D"), "smaller, and still listed: \(storage.rows)")
    take(deep + "/in/b.bin")
    check(storage.folder == house.home + "/Documents" && storage.rows.first { $0.name == "D" }?.size == Disk.size(house.home + "/Documents/D"), "the folder shown is counted anew: \(storage.rows)")
    for title in ["a.bin", "b.bin"] { model.putBack(model.bin.open().first { $0.title == title }?.id ?? ""); _ = until { model.busy == 0 && !storage.filling } }
    check(shown(deep, "in") && shown("Documents", "D"), "and again when they are back: \(storage.rows)")
    storage.open(house.home + "/" + deep)
    take("Documents/D/e")
    check(storage.folder == house.home + "/Documents/D" && storage.rows.map(\.name) == ["top.bin"], "the folder shown went: the one above it is shown: \(storage.folder)")
    // two things at a time: the list of what can be put back is right in the end
    model.hold()
    let twice = model.bin.take([Load(path: dmg, size: 2_500_000)], title: "Twice").receipt.id
    model.look()
    _ = until { model.open.contains { $0.id == twice } }
    model.putBack(twice)
    _ = until { model.busy == 1 }
    model.letGo()
    check(until { !model.open.contains { $0.id == twice } }, "not listed any more")
    storage.remove([Load(path: house.home + "/Documents/never", size: 5)])
    check(until { model.busy == 0 && model.note?.words == "It was gone already." }, "nothing went: \(model.note?.words ?? "")")
    // another folder while it compares
    storage.look()
    _ = until { storage.stage == .done }
    storage.tab = .twins
    storage.look(house.home + "/Documents")
    _ = until { storage.stage == .done }
    storage.tab = .twins
    check(until(5) { storage.didCompare }, "comparing starts again")

    // an app only an administrator may remove, and the question for the password was cancelled
    let app = house.file("Apps/Deep.app/Contents/Library/SystemExtensions/x", 100), data = house.file("Library/Application Support/Deep/x", 100)
    let place = house.home + "/Apps/Deep.app"
    let apps = Uninstall()
    apps.model = model
    apps.see([.init(app: App(path: place, bundle: "com.deep.app", name: "Deep", size: 100), name: "Deep", bundle: "com.deep.app", traces: [Trace(path: (data as NSString).deletingLastPathComponent, size: 100)])])
    var ended = false
    apps.go { _ in ended = true }
    check(model.busy > 0, "the window may close: it goes on")
    check(until { ended && model.busy == 0 } && house.has(app) && house.has(data), "the app stayed, and so did its data: \(model.note?.words ?? "")")

    // thrown away, offered, and installed again before the click
    house.plist("Applications/Back.app/Contents/Info.plist", ["CFBundleIdentifier": "com.back.app"])
    let again = house.file("Library/Application Support/com.back.app/x", 100), orphan = house.file("Library/Application Support/com.orphan.app/x", 100)
    func plan(_ name: String, _ bundle: String, _ file: String) -> Uninstall.Plan { .init(app: nil, name: name, bundle: bundle, traces: [Trace(path: (file as NSString).deletingLastPathComponent, size: 100)]) }
    apps.see([plan("Back", "com.back.app", again), plan("Orphan", "com.orphan.app", orphan)])
    ended = false
    apps.go { _ in ended = true }
    check(until { ended && model.busy == 0 } && house.has(again) && !house.has(orphan) && model.note?.words.hasPrefix("Back is here again") == true, "its files stay, the other's go: \(model.note?.words ?? "")")

    // two apps thrown away: each panel has its own
    let first = Quick(.gone, name: "Small", model: model), second = Quick(.gone, name: "Deep", model: model)
    first.apps.see([.init(app: nil, name: "Small", bundle: "com.small.app", traces: [])])
    second.apps.see([.init(app: nil, name: "Deep", bundle: "com.deep.app", traces: [Trace(path: data, size: 100)])])
    check(first.apps.plans[0].name == "Small" && second.apps.plans[0].name == "Deep" && model.apps.plans.isEmpty, "never each other's files")
    // the panel leaves the window's ticks alone, and never has a backup
    clean.show([backup])
    clean.tick("p")
    let quick = Quick(.quick, name: "", model: model)
    quick.start()
    _ = until { quick.clean.stage == .found }
    check(clean.picked == ["p"] && !quick.clean.heaps.contains { $0.kind == .backups || $0.kind == .installers }, "its own list")
    // only caches of open apps were found
    quick.clean.show([Heap(kind: .caches, items: [Item(id: "o", title: "Open", paths: ["/o"], size: 2_000_000_000, on: false)])])
    check(quick.clean.size == 0 && quick.clean.all > 0, "nothing sure, but something")
    model.eaters.freed = 5
    model.eaters.fresh()
    let measured = model.eaters.all.count
    model.eaters.all = Array(model.eaters.all.prefix(1))
    model.eaters.watch()
    check(until { model.eaters.all.count >= measured - 3 && model.eaters.all.count > 1 }, "measured beside the main thread, too")
    check(model.eaters.freed == nil, "what was freed last time is old news")
}

/// To look at: made-up things on every page, drawn without a window on the screen.
@MainActor func pictures() {
    guard let folder = ProcessInfo.processInfo.environment["CLEAN_PICTURES"] else { return }
    let house = House(), model = Model(folder: house.folder, home: house.home, trash: house.trash)
    var light = false
    func draw(_ name: String, _ view: some View, _ size: NSSize, then: () -> Void = {}) {
        let window = NSWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: .borderless, backing: .buffered, defer: true)
        window.appearance = NSAppearance(named: light ? .aqua : .darkAqua)
        let host = NSHostingView(rootView: view)
        window.contentView = host
        window.setContentSize(size)
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        then()
        RunLoop.main.run(until: Date().addingTimeInterval(0.2))
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: picture)
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: folder + "/\(name).png"))
    }
    let size = NSSize(width: 900, height: 620)
    (model.seesAll, model.back) = (false, 12_400_000_000)
    draw("home", Everything(model: model), size)
    for (title, count) in [("Clean up", 34), ("Holiday.mov", 1), ("Notely", 9)] {
        let load = (0..<count).map { house.file("Things/\(title)\($0)", 1000) }.map { Load(path: $0, size: 1_300_000_000 / Int64(count)) }
        _ = model.bin.take(load, title: title)
    }
    model.page = .trash
    model.look()
    _ = until { model.open.count == 3 }
    draw("back", Everything(model: model), size)
    model.page = .home
    model.page = .clean
    draw("clean-idle", Everything(model: model), size)
    model.clean.stage = .looking
    model.clean.now = "App caches"
    draw("clean-looking", Everything(model: model), size)
    model.clean.show([
        Heap(kind: .caches, items: [Item(id: "1", title: "Google Chrome", note: "Open now. Quit it first.", paths: ["/"], size: 2_100_000_000, on: false), Item(id: "2", title: "Spotify", paths: ["/"], size: 1_300_000_000), Item(id: "3", title: "Mystery", note: "Mint doesn't know whose this is.", paths: ["/"], size: 80_000_000, on: false), Item(id: "small", title: "24 small ones", paths: ["/"], size: 31_000_000)]),
        Heap(kind: .logs, items: [Item(id: "4", title: "Logs of your apps", paths: ["/"], size: 240_000_000)]),
        Heap(kind: .installers, items: [Item(id: "5", title: "Something-4.2.dmg", paths: ["/"], size: 510_000_000, on: false, again: false)]),
        Heap(kind: .developer, items: [Item(id: "6", title: "Xcode builds", note: "The next build takes longer.", paths: ["/"], size: 8_300_000_000)])])
    model.clean.stage = .found
    model.clean.open = ["caches"]
    draw("clean-found", Everything(model: model), size)
    (model.clean.stage, model.clean.inTrash) = (.done, 9_800_000_000)
    draw("clean-done", Everything(model: model), size)
    model.page = .storage
    draw("storage-idle", Everything(model: model), size)
    for (name, big) in [("Movies/Holiday.mov", 9_000_000), ("Documents/Work/plan.pdf", 2_000_000), ("Downloads/thing.zip", 5_000_000), ("Desktop/copy.zip", 5_000_000), ("Library/Caches/com.a.b/x", 1_000_000), ("Projects/x/y", 700_000)] { house.file(name, big) }
    let walk = Walk(root: house.home)
    walk.big = 1_500_000
    walk.all()
    model.storage.took(walk)
    _ = until { !model.storage.filling }
    draw("storage-folders", Everything(model: model), size)
    model.storage.tab = .big
    model.storage.tick(house.home + "/Movies/Holiday.mov")
    draw("storage-big", Everything(model: model), size)
    model.storage.tab = .twins
    _ = until { model.storage.didCompare }
    model.storage.pickExtras()
    draw("storage-copies", Everything(model: model), size)
    model.page = .apps
    _ = until { !model.apps.all.isEmpty }
    let icon = "/System/Applications/Calculator.app"
    let some = [App(path: icon, bundle: "com.a", name: "Calculator", size: 14_000_000, used: Date().addingTimeInterval(-86400 * 3)), App(path: "/System/Applications/Chess.app", bundle: "com.b", name: "Chess", size: 9_000_000), App(path: "/System/Applications/Maps.app", bundle: "com.c", name: "Maps", size: 98_000_000, used: Date())]
    model.apps.all = some
    model.apps.picked = [icon]
    model.note = .init(words: "1.2 GB in the Trash.", receipt: "x")
    draw("apps", Everything(model: model), size)
    model.note = nil
    model.apps.see([.init(app: some[0], name: "Calculator", bundle: "com.a", traces: [Trace(path: house.home + "/Library/Application Support/Calculator", size: 210_000_000), Trace(path: house.home + "/Library/Preferences/com.a.plist", size: 4000)])])
    draw("apps-review", Everything(model: model), size)
    model.apps.cancel()
    (model.apps.ghosts, model.apps.tab) = ([Ghost(bundle: "com.gone.app", name: "Gone App", traces: [Trace(path: "/x", size: 340_000_000)])], .ghosts)
    draw("apps-ghosts", Everything(model: model), size)
    model.page = .memory
    let eaters = [Eater(pid: 1, bundle: "a", name: "Browser", size: 3_900_000_000, used: Date(), front: true), Eater(pid: 2, bundle: "b", name: "Chat", size: 1_200_000_000, used: Date().addingTimeInterval(-5 * 3600)), Eater(pid: 3, bundle: "c", name: "Music", size: 400_000_000, used: Date(), sounds: true)]
    draw("memory", Everything(model: model), size)
    draw("memory-idle", Everything(model: model), size) { (model.eaters.all, model.eaters.idle, model.eaters.picked) = (eaters, [eaters[1]], [2]) }
    for theme in Theme.all {
        (Tone.theme, model.theme) = (theme, theme.key)
        for isLight in [false, true] {
            light = isLight
            let end = theme.key + (light ? "-light" : "-dark")
            model.page = .home
            draw("theme-home-" + end, Everything(model: model), size)
            (model.page, model.clean.stage) = (.clean, .found)
            draw("theme-clean-" + end, Everything(model: model), size)
            guard theme.key == "mint", light else { continue }
            (model.page, model.storage.tab) = (.storage, .folders)
            draw("light-storage", Everything(model: model), size)
            model.page = .memory
            draw("light-memory", Everything(model: model), size)
            model.page = .apps
            (model.apps.tab, model.note) = (.apps, .init(words: "1.2 GB in the Trash.", receipt: "x"))
            draw("light-apps", Everything(model: model), size)
            model.note = nil
        }
    }
    (Tone.theme, model.theme, light) = (Theme.all[0], "mint", false)
    for kind in [Quick.Kind.quick, .free, .low, .gone] {
        let quick = Quick(kind, name: "Notely", model: model)
        quick.size = 45_000_000
        model.clean.stage = .found
        quick.clean.show(model.clean.heaps)
        let view = QuickView(quick: quick, model: model, clean: quick.clean, eaters: model.eaters, apps: quick.apps, sized: { _ in }).background(Color(nsColor: Tone.back))
        draw("panel-\(kind.rawValue)", view, NSHostingView(rootView: view).fittingSize)
        guard kind == .quick else { continue }
        (quick.clean.stage, quick.clean.inTrash, quick.clean.gone, quick.clean.left) = (.done, 9_800_000_000, 1_300_000_000, 3)
        draw("panel-done", view, NSHostingView(rootView: view).fittingSize)
        quick.clean.show([Heap(kind: .caches, items: [Item(id: "o", title: "Open", paths: ["/o"], size: 2_000_000_000, on: false)])])
        draw("panel-open", view, NSHostingView(rootView: view).fittingSize)
    }
}
