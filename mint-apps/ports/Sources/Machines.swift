// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Virtual machines that run on this Mac, whoever made them, and the servers in ~/.ssh/config that people connect to.

import AppKit
import Darwin
import Foundation

struct Machine: Identifiable, Equatable {
    var program: Program, title: String, words: String, app: String?, use = Use(), docker = false
    var host: Program?                                      // the open app it belongs to
    var keeper: Program?                                    // Lima's and Colima's own program: it shuts the machine down properly when it is asked to end
    var id: String { "vm" + program.id }
}

enum Machines {
    /// (the program that is the machine, who makes it)
    private static let known: [(String, String)] = [
        ("com.apple.Virtualization.VirtualMachine", ""), ("vmware-vmx", "VMware"), ("prl_vm_app", "Parallels"), ("VirtualBoxVM", "VirtualBox"), ("VBoxHeadless", "VirtualBox"),
        ("krunkit", "krunkit"), ("vfkit", "vfkit"), ("com.docker.krun", "Docker")]
    /// Apps that are for virtual machines. Any other one above it, a terminal or an editor, only started it: quitting that is not the way.
    private static let makers: Set<String> = ["UTM", "UTM SE", "Docker", "OrbStack", "Rancher Desktop", "Podman Desktop", "Parallels Desktop", "VMware Fusion", "VirtualBox", "VirtualBoxVM", "VirtualBuddy", "Multipass", "Viable", "Lima"]
    private typealias Asked = @convention(c) (pid_t) -> pid_t
    private static let responsible = dlsym(UnsafeMutableRawPointer(bitPattern: -2), "responsibility_get_pid_responsible_for_pid").map { unsafeBitCast($0, to: Asked.self) }

    static func look() -> [Machine] {
        let all = Mac.programs(), me = getuid()
        var list: [Machine] = [], alone: [(at: Int, start: Double)] = []
        func isKeeper(_ one: Program) -> Bool { one.short == "limactl" && Mac.words(one.pid).dropFirst().first == "hostagent" || one.short == "tart" && Mac.words(one.pid).dropFirst().first == "run" }
        for var one in all.values where one.user == me && isOne(one.short) {
            one.path = Mac.path(one.pid)
            guard isOne(one.name) else { continue }
            let head = responsible?(one.pid) ?? one.pid
            var owner = head > 1 ? all[head] : nil, here = one, seen: Set<pid_t> = [one.pid]
            if owner.flatMap({ What.app(Mac.path($0.pid)) }).map({ makers.contains(What.appName($0)) }) != true {
                while here.parent > 1, seen.insert(here.parent).inserted, let up = all[here.parent] { here = up; if isKeeper(up) { owner = up; break } }
                if owner.map(isKeeper) != true, What.app(one.path).map({ !$0.hasPrefix("/System/") }) != true { alone.append((list.count, one.start)) }
            }
            var up = owner
            up?.path = owner.map { Mac.path($0.pid) } ?? ""
            list.append(machine(one, owner: up, words: Mac.words(one.pid), ownerWords: owner.map { Mac.words($0.pid) } ?? [], use: Mac.use(one.pid) ?? Use()))
        }
        // Apple's machines don't say who started them when that was done in a terminal. If there is one of each, they belong together.
        let keepers = all.values.filter { one in one.user == me && isKeeper(one) && !list.contains { $0.keeper?.pid == one.pid } }
        if alone.count == 1, keepers.count == 1, alone[0].start >= keepers[0].start {
            let old = list[alone[0].at]
            var up = keepers[0]
            up.path = Mac.path(up.pid)
            list[alone[0].at] = machine(old.program, owner: up, words: Mac.words(old.program.pid), ownerWords: Mac.words(up.pid), use: old.use)
        }
        return list.sorted { $0.program.start < $1.program.start }
    }
    /// (macOS keeps only 15 letters of a short name)
    static func isOne(_ name: String) -> Bool { name.hasPrefix("qemu-system-") || known.contains { name == $0.0 || name.count >= 15 && $0.0.hasPrefix(name) } }

    static func machine(_ one: Program, owner: Program?, words: [String], ownerWords: [String], use: Use) -> Machine {
        let maker = known.first { $0.0 == one.name }?.1 ?? "QEMU"
        let theirs = (owner?.path).flatMap(What.app).flatMap { makers.contains(What.appName($0)) ? $0 : nil }
        let app = theirs ?? What.app(one.path).flatMap { $0.hasPrefix("/System/") ? nil : $0 }
        var machine = Machine(program: one, title: "", words: "", app: app, use: use, host: theirs == nil ? one : owner)
        if app.map({ Safe.isDocker($0 + "/") }) == true {
            (machine.docker, machine.title, machine.words) = (true, "\(What.appName(app!))'s Linux", "Every container runs in it")
            return machine
        }
        for (own, theirs) in [(owner, ownerWords), (one, words)] {                  // limactl hostagent … colima
            guard let own, own.name == "limactl" || own.name == "tart" else { continue }
            let plain = theirs.dropFirst().filter { !$0.hasPrefix("-") }
            (machine.title, machine.words, machine.keeper) = (plain.last.map { ($0 as NSString).lastPathComponent } ?? own.name, own.name == "tart" ? "Tart" : "Lima", own)
            return machine
        }
        var name: String?
        if let at = words.firstIndex(of: "-name"), at + 1 < words.count { name = words[at + 1].split(separator: ",").first.map { String($0).replacingOccurrences(of: "guest=", with: "") } }
        if let at = words.firstIndex(of: "--comment"), at + 1 < words.count { name = words[at + 1] }                                              // (VirtualBox)
        if let file = words.last(where: { $0.hasSuffix(".vmx") || $0.contains(".pvm") }) { name = (file.components(separatedBy: file.contains(".pvm") ? ".pvm" : ".vmx")[0] as NSString).lastPathComponent }
        let by = app.map(What.appName) ?? (maker.isEmpty ? "macOS virtualization" : maker)
        (machine.title, machine.words) = (name ?? by, name == nil ? "A virtual machine" : by)
        return machine
    }

    /// Why it can't be switched off from here. nil: it can.
    static func why(_ one: Machine) -> String? { one.app == nil && one.keeper == nil ? "Shut it down from inside, or in the app it belongs to." : nil }
    /// The app is asked to quit, as with ⌘Q: it shuts its machine down properly, or asks. Lima and Tart do it when they are interrupted.
    static func stop(_ one: Machine, wait: Double = 25) -> Ending {
        guard Mac.program(one.program.pid)?.start == one.program.start else { return .gone }
        if let app = one.app {
            guard let running = Stopper.instance(of: app, with: one.host?.pid ?? one.program.pid, Mac.programs()), running.terminate() else { return .refused("\(What.appName(app)) can't be asked to quit.") }
        } else if let keeper = one.keeper {
            guard let now = Mac.program(keeper.pid), now.start == keeper.start, now.user == getuid() else { return .refused("It has changed since. Look again.") }
            kill(keeper.pid, SIGINT)
        } else { return .refused(why(one) ?? "") }
        let end = Date().addingTimeInterval(wait)
        while Mac.program(one.program.pid)?.start == one.program.start { if Date() > end { return .stays }; usleep(200_000) }
        return .gone
    }
}

// --- servers one connects to

struct Host: Identifiable, Equatable {
    var name: String, address = "", user = "", port = "", key = ""
    var id: String { "ssh" + name }
    var words: String { (user.isEmpty ? "" : user + "@") + (address.isEmpty ? name : address) + (port.isEmpty || port == "22" ? "" : ":" + port) }
}
struct Health: Equatable {
    var system = "", cores = 0, load = 0.0, memory: Int64 = 0, used: Int64 = 0, disk: Int64 = 0, full: Int64 = 0, up = 0.0, at = Date()
}

enum Servers {
    static var file: String { NSHomeDirectory() + "/.ssh/config" }

    static func all(_ path: String = file, hidden: Bool = false, depth: Int = 0) -> [Host] {
        guard depth < 5, let data = FileManager.default.contents(atPath: path) else { return [] }
        return read(String(decoding: data, as: UTF8.self), hidden: hidden) { include in
            let base = (path as NSString).deletingLastPathComponent
            let full = include.hasPrefix("~/") ? NSHomeDirectory() + include.dropFirst(1) : include.hasPrefix("/") ? include : base + "/" + include
            var found = glob_t()
            defer { globfree(&found) }
            guard glob(full, 0, nil, &found) == 0 else { return [] }
            return (0..<Int(found.gl_matchc)).compactMap { found.gl_pathv[$0].map { String(cString: $0) } }.flatMap { all($0, hidden: hidden, depth: depth + 1) }
        }
    }
    /// The hosts in it that are servers: no patterns, and no GitHub. `hidden`: that too.
    static func read(_ text: String, hidden: Bool = false, include: (String) -> [Host] = { _ in [] }) -> [Host] {
        var all: [Host] = [], now: [Host] = []
        func done() { all += now.filter { (hidden || !isCode($0)) && !all.map(\.name).contains($0.name) }; now = [] }
        for line in text.components(separatedBy: .newlines) {
            let words = split(line)
            guard words.count > 1 else { continue }
            let value = words[1]
            switch words[0].lowercased() {
            case "host": done(); now = words.dropFirst().filter { !$0.contains { "*?!".contains($0) } && !$0.hasPrefix("-") }.map { Host(name: $0) }
            case "match": done()
            case "include": let more = words.dropFirst().flatMap(include); all += more.filter { new in !all.map(\.name).contains(new.name) }
            case "hostname": for n in now.indices where now[n].address.isEmpty { now[n].address = value.replacingOccurrences(of: "%h", with: now[n].name) }
            case "user": for n in now.indices where now[n].user.isEmpty { now[n].user = value }
            case "port": for n in now.indices where now[n].port.isEmpty { now[n].port = value }
            case "identityfile": for n in now.indices where now[n].key.isEmpty { now[n].key = value }
            default: break
            }
        }
        done()
        return all
    }
    /// `Key value`, `Key=value`, `Key "a value"`, and what is after a # is said to nobody.
    private static func split(_ line: String) -> [String] {
        var words: [String] = [], word = "", quoted = false, any = false, equal = false
        for letter in line.trimmingCharacters(in: .whitespaces) {
            if letter == "\"" { quoted.toggle(); any = true; continue }
            if !quoted, letter == "#", word.isEmpty, !any { break }
            if !quoted, letter == "=", !equal, words.isEmpty || words.count == 1 && word.isEmpty && !any {                    // (Key=value, Key = value)
                equal = true
                if !word.isEmpty { words.append(word) }
                word = ""
                continue
            }
            if !quoted, letter == " " || letter == "\t" { if !word.isEmpty || any { words.append(word) }; (word, any) = ("", false); continue }
            word.append(letter)
        }
        if !word.isEmpty || any { words.append(word) }
        return words.filter { !$0.isEmpty }
    }
    private static func isCode(_ one: Host) -> Bool {
        let place = (one.address.isEmpty ? one.name : one.address).lowercased()
        return one.user == "git" || ["github.com", "gitlab.com", "bitbucket.org", "ssh.dev.azure.com", "ssh.github.com", "codeberg.org"].contains(place)
    }

    /// What is wrong with it, or nil.
    static func wrong(_ one: Host, there: [Host]) -> String? {
        func isPlain(_ text: String, _ more: String) -> Bool { text.unicodeScalars.allSatisfy { ("a"..."z").contains($0) || ("A"..."Z").contains($0) || ("0"..."9").contains($0) || more.unicodeScalars.contains($0) } }
        if one.address.isEmpty { return "It needs an address, such as 192.0.2.10 or web.example.com." }
        if !isPlain(one.address, ".-_:") || one.address.hasPrefix("-") { return "That address has something in it that doesn't belong there." }
        if one.name.isEmpty || !isPlain(one.name, ".-_") || one.name.hasPrefix("-") { return "The name can have letters, digits, dots and dashes." }
        if there.contains(where: { $0.name.lowercased() == one.name.lowercased() }) { return "There is one with this name already." }
        if !isPlain(one.user, ".-_@\\") || one.user.hasPrefix("-") { return "That user name has something in it that doesn't belong there." }
        if !one.port.isEmpty, UInt16(one.port).map({ $0 == 0 }) ?? true { return "The port is a number up to 65535." }
        if one.key.contains(where: { $0.isNewline || $0 == "\"" }) { return "That key's path can't be used." }
        return nil
    }
    static func text(_ one: Host) -> String {
        var lines = ["Host \(one.name)", "  HostName \(one.address)"]
        if !one.user.isEmpty { lines.append("  User \(one.user)") }
        if !one.port.isEmpty { lines.append("  Port \(one.port)") }
        if !one.key.isEmpty { lines += ["  IdentityFile \"\(one.key)\"", "  IdentitiesOnly yes"] }
        return lines.joined(separator: "\n") + "\n"
    }
    /// Where a new one goes: at the end, but before what counts for all ("Host *"), since ssh takes the first word it finds. nil: at the end.
    static func place(_ data: Data) -> Int? {
        var at = 0, note: Int?
        for line in data.split(separator: 10, omittingEmptySubsequences: false) {
            let text = String(decoding: line, as: UTF8.self), words = split(text), key = words.first?.lowercased()
            if key == "match" || key == "host" && words.dropFirst().contains(where: { $0.contains("*") || $0.contains("?") }) { return note ?? at }
            note = text.trimmingCharacters(in: .whitespaces).hasPrefix("#") ? note ?? at : nil                         // (with the words that are written above it)
            at += line.count + 1
        }
        return nil
    }
    /// Put into the file; what is in it stays as it is.
    static func add(_ one: Host, to path: String = file) -> String? {
        if FileManager.default.fileExists(atPath: path), FileManager.default.contents(atPath: path) == nil { return "~/.ssh/config can't be read." }
        if let wrong = wrong(one, there: all(path, hidden: true)) { return wrong }
        let folder = (path as NSString).deletingLastPathComponent
        try? FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        if let data = FileManager.default.contents(atPath: path), let at = place(data), let real = realpath(path, nil) {
            defer { free(real) }
            let whole = String(cString: real), new = whole + ".mint", mode = (try? FileManager.default.attributesOfItem(atPath: whole)[.posixPermissions]) ?? 0o600
            guard access(whole, W_OK) == 0 else { return "~/.ssh/config can't be changed." }
            var about = stat()
            // (it has a second name somewhere, and both stay the same file; or nothing may be added to its folder)
            let isMany = stat(whole, &about) == 0 && about.st_nlink > 1 || access((whole as NSString).deletingLastPathComponent, W_OK) != 0
            unlink(new)
            if !isMany {
                guard FileManager.default.createFile(atPath: new, contents: data.prefix(at) + Data((text(one) + "\n").utf8) + data.dropFirst(at), attributes: [.posixPermissions: mode]) else {
                    unlink(new)
                    return "~/.ssh/config can't be changed."
                }
                copyfile(whole, new, nil, copyfile_flags_t(COPYFILE_XATTR))                       // (its tags and so on: macOS keeps some to itself, which is no reason to stop)
                if copyfile(whole, new, nil, copyfile_flags_t(COPYFILE_ACL)) == 0, rename(new, whole) == 0 { return nil }
                if let none = acl_init(0) { acl_set_file(new, ACL_TYPE_EXTENDED, none); acl_free(UnsafeMutableRawPointer(none)) }          // (it may say that nobody deletes it)
                unlink(new)
            }
            // in its place; when the disk is full, all is put back
            let file = open(whole, O_RDWR | O_CLOEXEC), rest = Array(Data((text(one) + "\n").utf8) + data.dropFirst(at)), old = Array(data)
            defer { if file >= 0 { close(file) } }
            guard file >= 0 else { return "~/.ssh/config can't be changed." }
            guard ftruncate(file, off_t(at + rest.count)) == 0, pwrite(file, rest, rest.count, off_t(at)) == rest.count else {
                pwrite(file, old, old.count, 0)
                ftruncate(file, off_t(old.count))
                return "~/.ssh/config can't be changed."
            }
            return nil
        }
        let file = open(path, O_RDWR | O_CREAT | O_APPEND | O_CLOEXEC, 0o600)
        guard file >= 0 else { return "~/.ssh/config can't be changed." }
        defer { close(file) }
        let long = lseek(file, 0, SEEK_END)
        var last: UInt8 = 10
        if long > 0 { pread(file, &last, 1, long - 1) }
        let words = Array(((last == 10 ? "" : "\n") + (long > 0 ? "\n" : "") + text(one)).utf8)
        return write(file, words, words.count) == words.count ? nil : "~/.ssh/config can't be changed."
    }

    // --- how one is doing

    static let question = "uname -s; (nproc || sysctl -n hw.ncpu) 2>/dev/null; echo ==; cat /proc/loadavg 2>/dev/null || sysctl -n vm.loadavg; echo ==; grep -E '^(MemTotal|MemAvailable)' /proc/meminfo 2>/dev/null; echo ==; df -Pk / | tail -1; echo ==; cat /proc/uptime 2>/dev/null; echo ==; (. /etc/os-release && echo \"$PRETTY_NAME\") 2>/dev/null"
    static func check(_ one: Host, ssh: String = "/usr/bin/ssh") -> (Health?, String) {
        let out = Tool.run(ssh, ["-o", "BatchMode=yes", "-o", "ConnectTimeout=7", "-o", "ClearAllForwardings=yes", "-o", "RemoteCommand=none", "-o", "LogLevel=ERROR", "-T", "--", one.name, "sh -c '" + question.replacingOccurrences(of: "'", with: "'\\''") + "'"], seconds: 15)
        if let health = health(out.text) { return (health, "") }
        return (nil, why(out.wrong, code: out.code))
    }
    static func why(_ wrong: String, code: Int32) -> String {
        let low = wrong.lowercased()
        if low.contains("identification has changed") { return "This server isn't the one it was: its fingerprint changed. Connect in Terminal and read what ssh says." }
        if low.contains("host key verification") { return "Your Mac doesn't know this server yet. Connect once in Terminal." }
        if low.contains("permission denied") { return "It wants a password, or another key. Connect in Terminal." }
        if low.contains("could not resolve") { return "There is no server with this address." }
        if low.contains("refused") { return "It is there, but doesn't take ssh connections." }
        if low.contains("timed out") || low.contains("unreachable") || code == 15 || code == 9 { return "It doesn't answer." }
        return "It couldn't be asked. Connect in Terminal."
    }
    static func health(_ text: String) -> Health? {
        let parts = text.components(separatedBy: "==\n")
        guard parts.count >= 5 else { return nil }
        func bytes(_ words: Substring?) -> Int64 { max(0, min(words.flatMap { Int64($0) } ?? 0, 1 << 50)) * 1024 }                 // (a server may say anything)
        func plain(_ words: Substring?) -> Double { let number = words.flatMap { Double($0) } ?? 0; return number.isFinite ? max(0, min(number, 1e10)) : 0 }
        var health = Health()
        let first = parts[0].split(separator: "\n")
        (health.system, health.cores) = (first.first.map(String.init) ?? "", first.dropFirst().first.flatMap { Int($0) } ?? 0)
        health.load = plain(parts[1].split { " {}".contains($0) || $0.isNewline }.first)
        var free: Int64 = 0
        for line in parts[2].split(separator: "\n") {
            let number = bytes(line.split(separator: " ").dropFirst().first)
            if line.hasPrefix("MemTotal") { health.memory = number } else { free = number }
        }
        health.used = health.memory > 0 ? max(0, health.memory - free) : 0
        let disk = parts[3].split(separator: " ")
        if disk.count >= 4 { (health.disk, health.full) = (bytes(disk[1]), bytes(disk[2])) }
        health.up = plain(parts[4].split(separator: " ").first)
        if parts.count > 5, let name = parts[5].split(separator: "\n").first { health.system = String(name) }
        return health
    }

    /// A small file that the Mac's terminal opens (Terminal, or whichever app opens .command files), and that throws itself away.
    static func connect(_ one: Host, folder: String = NSTemporaryDirectory()) -> String? {
        let path = folder + "mint-ports-\(UUID().uuidString.prefix(8)).command"
        let words = "#!/bin/sh\nrm -f -- \"$0\"\nclear\nexec /usr/bin/ssh -- '" + one.name.replacingOccurrences(of: "'", with: "'\\''") + "'\n"
        return FileManager.default.createFile(atPath: path, contents: Data(words.utf8), attributes: [.posixPermissions: 0o700]) ? path : nil
    }
}

enum Say {
    /// Memory, as Activity Monitor counts it: 1024.
    static func memory(_ size: Int64) -> String {
        let much = Double(size) / 1_048_576
        return much >= 1000 ? String(format: "%.1f GB", much / 1024) : much >= 10 || much == 0 ? String(format: "%.0f MB", much) : String(format: "%.1f MB", much)
    }
    static func bytes(_ size: Int64) -> String {
        let much = Double(size)
        return much >= 1e9 ? String(format: "%.1f GB", much / 1e9) : much >= 1e6 ? String(format: "%.0f MB", much / 1e6) : String(format: "%.0f KB", much / 1e3)
    }
    /// 100% is one whole core.
    static func share(_ part: Double?) -> String {
        guard let part else { return "–" }
        let much = max(0, part * 100)
        return much < 0.05 ? "0%" : much < 10 ? String(format: "%.1f%%", much) : String(format: "%.0f%%", much)
    }
    /// "12 s", "5 min", "3 h 20 min", "6 days"
    static func long(_ seconds: Double) -> String {
        let s = Int(max(0, seconds))
        if s < 60 { return "\(s) s" }
        if s < 3600 { return "\(s / 60) min" }
        if s < 86400 { return s % 3600 < 60 ? "\(s / 3600) h" : "\(s / 3600) h \(s % 3600 / 60) min" }
        let days = s / 86400
        if days < 14 { return days == 1 ? s % 86400 < 3600 ? "1 day" : "1 day \(s % 86400 / 3600) h" : "\(days) days" }
        return days < 60 ? "\(days / 7) weeks" : days < 730 ? "\(days / 30) months" : "\(days / 365) years"
    }
    /// The same for a narrow column: "3 h", "6 d".
    static func brief(_ seconds: Double) -> String {
        let s = Int(max(0, seconds))
        return s < 60 ? "\(s) s" : s < 3600 ? "\(s / 60) min" : s < 86400 ? "\(s / 3600) h" : s < 86400 * 60 ? "\(s / 86400) d" : "\(s / (86400 * 30)) mo"
    }
    static func date(_ at: Double, now: Date = Date()) -> String {
        let day = Date(timeIntervalSince1970: at), form = DateFormatter()
        form.locale = Locale(identifier: "en_GB")
        form.dateFormat = Calendar.current.isDate(day, inSameDayAs: now) ? "'today,' HH:mm" : Calendar.current.isDate(day, equalTo: now, toGranularity: .year) ? "EEE d MMM, HH:mm" : "d MMM yyyy, HH:mm"
        return form.string(from: day)
    }
    static func short(_ words: String) -> String { let one = words.split(separator: "\n").first.map(String.init) ?? words; return one.count > 160 ? one.prefix(157) + "…" : one }
    static func many(_ n: Int, _ one: String, _ more: String? = nil) -> String { n == 1 ? "1 \(one)" : "\(n) \(more ?? one + "s")" }
}
