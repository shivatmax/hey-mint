// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit
import SwiftUI

// --- a Docker made up: it answers what it was told to, on a socket in a temporary folder

final class Whale: @unchecked Sendable {
    let path: String
    private let file: Int32, lock = NSLock()
    private var answers: [(String, Int, Data)] = [], heard: [String] = []
    init(answers: Bool = true) {
        path = "/tmp/mp-\(UUID().uuidString.prefix(8)).sock"                    // (a socket's name is 103 letters at most)
        file = socket(AF_UNIX, SOCK_STREAM, 0)
        var place = sockaddr_un()
        place.sun_family = sa_family_t(AF_UNIX)
        withUnsafeMutableBytes(of: &place.sun_path) { $0.copyBytes(from: Array(path.utf8)) }
        _ = withUnsafePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(file, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) } }
        listen(file, 20)
        if answers { Thread.detachNewThread { [weak self] in while let self { if !self.one() { return } } } }
    }
    func end() { close(file); unlink(path) }
    func say(_ start: String, _ code: Int, _ words: String) { say(start, code, Data(words.utf8)) }
    func say(_ start: String, _ code: Int, _ words: Data) { lock.lock(); answers.insert((start, code, words), at: 0); lock.unlock() }
    var asked: [String] { lock.lock(); defer { lock.unlock() }; return heard }
    private func one() -> Bool {
        let guest = accept(file, nil, nil)
        guard guest >= 0 else { return false }
        var room = [UInt8](repeating: 0, count: 4096)
        let got = read(guest, &room, 4096), line = String(decoding: room[..<max(0, got)], as: UTF8.self).components(separatedBy: " HTTP/").first ?? ""
        lock.lock()
        heard.append(line)
        let answer = answers.first { line.hasPrefix($0.0) } ?? ("", 404, Data("{\"message\":\"No such thing\"}".utf8))
        lock.unlock()
        let all = Array("HTTP/1.0 \(answer.1) X\r\nContent-Type: application/json\r\n\r\n".utf8) + Array(answer.2)
        for start in stride(from: 0, to: all.count, by: 7) { _ = all[start..<min(all.count, start + 7)].withUnsafeBytes { write(guest, $0.baseAddress, $0.count) } }       // (in small pieces, as it may come)
        close(guest)
        return true
    }
}
private let listing = """
[{"Id":"aaaaaaaaaaaaaaaaaaaa","Names":["/shop-db-1"],"Image":"postgres:16","State":"running","Status":"Up 2 hours (healthy)","Created":1798034200,"Command":"docker-entrypoint.sh postgres --password hunter2","Ports":[{"IP":"127.0.0.1","PrivatePort":5432,"PublicPort":5433,"Type":"tcp"},{"PrivatePort":9999,"Type":"tcp"}],"Labels":{"com.docker.compose.project":"shop","com.docker.compose.service":"db"}},
{"Id":"bbbbbbbbbbbbbbbbbbbb","Names":["/lonely"],"Image":"sha256:0123456789abcdef","State":"exited","Status":"Exited (1) 7 days ago","Created":1798034200,"Command":"x","Ports":[],"Labels":{}},
{"Id":"cccccccccccccccccccc","Names":["/k8s_api_api-7f_default_1"],"Image":"api:1","State":"running","Status":"Up 3 minutes","Created":1798034200,"Command":"x","Ports":[{"IP":"0.0.0.0","PrivatePort":80,"PublicPort":8080,"Type":"tcp"},{"IP":"::","PrivatePort":80,"PublicPort":8080,"Type":"tcp"}],"Labels":{"io.kubernetes.container.name":"api","io.kubernetes.pod.name":"api-7f","io.kubernetes.pod.namespace":"staging","io.kubernetes.docker.type":"container"}},
{"Id":"dddddddddddddddddddd","Names":["/k8s_POD_api-7f"],"Image":"pause","State":"running","Status":"Up","Created":1,"Command":"/pause","Ports":[],"Labels":{"io.kubernetes.docker.type":"podsandbox"}}]
"""
private func stats(_ spent: Int, _ used: Int, _ cache: Int) -> [String: Any] {
    try! JSONSerialization.jsonObject(with: Data("{\"cpu_stats\":{\"cpu_usage\":{\"total_usage\":\(spent)}},\"memory_stats\":{\"usage\":\(used),\"limit\":8000000000,\"stats\":{\"inactive_file\":\(cache)}},\"pids_stats\":{\"current\":7},\"networks\":{\"eth0\":{\"rx_bytes\":1000,\"tx_bytes\":2000}}}".utf8)) as! [String: Any]
}

func dockerTests() {
    let whale = Whale()
    defer { whale.end() }
    let docker = Docker(socket: whale.path)
    whale.say("GET /containers/json", 200, listing)
    guard let boxes = docker.boxes(), boxes.count == 3 else { return check(false, "the list") }
    check(boxes[0].name == "db" && boxes[0].project == "shop" && boxes[0].ports == [Box.Port(own: 5433, inner: 5432, address: "127.0.0.1", kind: "tcp")] && boxes[0].isOn, "one of a project: \(boxes[0])")
    check(!boxes[0].command.contains("hunter2"), "no password in it: \(boxes[0].command)")
    check(!boxes[1].isOn && boxes[1].name == "lonely" && boxes[1].image == "0123456789ab", "one that ended")
    check(boxes[2].name == "api" && boxes[2].pod == "api-7f" && boxes[2].space == "staging" && boxes[2].ports.count == 1 && boxes[2].ports[0].address == "*", "one of a pod, and its shell isn't shown: \(boxes[2])")
    let more = Docker.more(boxes[0], try! JSONSerialization.jsonObject(with: Data(#"{"RestartCount":2,"State":{"Status":"running","StartedAt":"2026-12-30T10:00:00.123456789Z","FinishedAt":"0001-01-01T00:00:00Z","ExitCode":0,"Health":{"Status":"healthy"}},"HostConfig":{"RestartPolicy":{"Name":"always"}},"Config":{"Env":["SECRET=1"]}}"#.utf8)) as! [String: Any])
    check(more.began == 1798624800 && more.ended == nil && more.restarts == 2 && more.policy == "always" && more.health == "healthy", "since when: \(more.began ?? 0)")
    check(Docker.time("2026-12-30T12:00:00+02:00") == 1798624800 && Docker.time("0001-01-01T00:00:00Z") == nil, "times")
    let first = Docker.use(boxes[0], stats(1_000_000_000, 90_000_000, 40_000_000), last: nil, now: 10)
    check(first?.box.memory == 50_000_000 && first?.box.processor == nil && first?.box.tasks == 7 && first?.box.sent == 2000, "what it uses")
    let next = Docker.use(boxes[0], stats(2_000_000_000, 90_000_000, 0), last: first, now: 12)
    check(abs((next?.box.processor ?? 0) - 0.5) < 0.001, "half a core: \(next?.box.processor ?? -1)")
    check(Docker.use(boxes[0], stats(5, 1, 0), last: first, now: 12)?.box.processor == nil && Docker.use(boxes[0], [:], last: nil, now: 1) == nil, "it was started again, or has ended meanwhile")

    whale.say("POST /containers/aaaaaaaaaaaaaaaaaaaa/stop", 204, "")
    whale.say("POST /containers/bbbbbbbbbbbbbbbbbbbb/start", 500, #"{"message":"driver failed: port is already allocated"}"#)
    check(docker.order(boxes[0], "stop") == nil && whale.asked.last == "POST /containers/aaaaaaaaaaaaaaaaaaaa/stop?t=10", "stop: \(whale.asked.last ?? "")")
    check(docker.order(boxes[1], "start")?.contains("already allocated") == true, "why it didn't start")
    check(Docker(socket: "/tmp/none.sock").boxes() == nil && Docker(socket: "/tmp/none.sock").order(boxes[0], "stop") == "Docker doesn't answer.", "nobody there")

    func frame(_ kind: UInt8, _ words: String) -> Data { let long = words.utf8.count; return Data([kind, 0, 0, 0, UInt8(long >> 24 & 255), UInt8(long >> 16 & 255), UInt8(long >> 8 & 255), UInt8(long & 255)] + Array(words.utf8)) }
    whale.say("GET /containers/aaaaaaaaaaaaaaaaaaaa/logs", 200, frame(1, "ready to accept ✓\n") + frame(2, "\u{1B}[31mwarning\u{1B}[0m\r\n"))
    var log = ""
    docker.log(boxes[0], follow: false) { log += $0; return true }
    check(Docker.clean(log) == "ready to accept ✓\nwarning\n", "a log in pieces: \(log)")
    whale.say("GET /containers/bbbbbbbbbbbbbbbbbbbb/logs", 200, "plain words\n")
    log = ""
    docker.log(boxes[1], follow: false) { log += $0; return true }
    check(log == "plain words\n", "and one of a terminal: \(log)")
    whale.say("GET /containers/bbbbbbbbbbbbbbbbbbbb/logs", 200, "ok\n")
    log = ""
    docker.log(boxes[1], follow: false) { log += $0; return true }
    check(log == "ok\n", "a very short one: \(log)")

    // Docker holds its containers' ports: they are shown in its place
    func service(_ path: String, _ ports: [UInt16]) -> Service { Service(program: Program(pid: 9, parent: 1, group: 9, user: getuid(), start: 1, path: path), kind: Kind(title: "Docker", symbol: "", group: .apps), title: "Docker", words: "", doors: ports.map { Door(port: $0, address: "*") }, carries: Safe.carries(path, [])) }
    let whole = "/Applications/Docker.app/Contents/MacOS/com.docker.backend"
    check(Model.without([service(whole, [5433, 8080])], boxes).isEmpty && Model.without([service(whole, [5433, 6443])], boxes).first?.ports == [6443] && Model.without([service("/opt/x", [5433])], boxes).count == 1, "Docker without what is its containers'")
    let folder = Pretend.folder()
    try! FileManager.default.createDirectory(atPath: folder + "/.docker/contexts/meta/a", withIntermediateDirectories: true)
    try! "{\"Endpoints\":{\"docker\":{\"Host\":\"unix://\(whale.path)\"}}}".write(toFile: folder + "/.docker/contexts/meta/a/meta.json", atomically: true, encoding: .utf8)
    check(Docker.sockets(home: folder).first.map { $0 == whale.path } == true, "where it listens")
}

func machineTests() {
    let me = getuid()
    func one(_ path: String) -> Program { Program(pid: 9, parent: 1, group: 9, user: me, start: 1, path: path) }
    let apple = one("/System/Library/Frameworks/Virtualization.framework/Versions/A/XPCServices/com.apple.Virtualization.VirtualMachine.xpc/Contents/MacOS/com.apple.Virtualization.VirtualMachine")
    let docker = Machines.machine(apple, owner: one("/Applications/Docker.app/Contents/MacOS/com.docker.backend"), words: [], ownerWords: [], use: Use())
    check(docker.docker && docker.app == "/Applications/Docker.app" && Machines.why(docker) == nil, "Docker's: \(docker)")
    let utm = Machines.machine(apple, owner: one("/Applications/UTM.app/Contents/MacOS/UTM"), words: [], ownerWords: [], use: Use())
    check(utm.title == "UTM" && !utm.docker && utm.app == "/Applications/UTM.app", "an app's: \(utm)")
    let lima = Machines.machine(apple, owner: one("/opt/homebrew/bin/limactl"), words: [], ownerWords: ["limactl", "hostagent", "--pidfile", "/x/ha.pid", "colima"], use: Use())
    check(lima.title == "colima" && lima.keeper != nil && lima.app == nil && Machines.why(lima) == nil, "Lima's: \(lima)")
    // a terminal or an editor that it was started from is not to be quit
    let term = one("/Applications/iTerm.app/Contents/MacOS/iTerm2")
    let far = Machines.machine(apple, owner: term, words: [], ownerWords: [], use: Use()), near = Machines.machine(one("/opt/homebrew/bin/qemu-system-aarch64"), owner: term, words: ["qemu"], ownerWords: ["iTerm2", "colima"], use: Use())
    check(far.app == nil && Machines.why(far) != nil && near.app == nil && near.title == "QEMU" && Machines.why(near) != nil, "a terminal's: \(far) \(near)")
    let parallels = Machines.machine(one("/Applications/Parallels Desktop.app/Contents/MacOS/prl_vm_app"), owner: nil, words: ["prl_vm_app", "--vm", "/x/Ubuntu 22.04.pvm/config.pvs"], ownerWords: [], use: Use())
    check(parallels.title == "Ubuntu 22.04", "its whole name: \(parallels.title)")
    let qemu = Machines.machine(one("/opt/homebrew/bin/qemu-system-aarch64"), owner: nil, words: ["qemu-system-aarch64", "-name", "guest=web,x=1"], ownerWords: [], use: Use())
    check(qemu.title == "web" && Machines.why(qemu) != nil, "one that nobody looks after can't be ended here: \(qemu)")
    if case .refused = Machines.stop(Machine(program: Mac.program(getpid())!, title: "", words: "", app: nil)) {} else { check(false, "and isn't") }
    check(Machines.isOne("com.apple.Virtu") && Machines.isOne("vmware-vmx") && !Machines.isOne("node") && !Machines.isOne("com.apple.finder"), "which programs are one")
}

func serverTests() {
    let text = """
    # mine
    Host web-01 web
      HostName 192.0.2.10
      User deploy   # not root
      Port 2222
      IdentityFile "~/.ssh/a key"
    Host=db
    HostName=db.example.com
    Host code
      HostName github.com
    Host other
      User git
    Host *.example.com !x *
      User nobody
    Match host x
      User y
    Include more
    """
    let all = Servers.read(text) { $0 == "more" ? [Host(name: "extra"), Host(name: "db")] : [] }
    check(all.map(\.name) == ["web-01", "web", "db", "extra"], "servers only: \(all.map(\.name))")
    check(all[0].address == "192.0.2.10" && all[0].user == "deploy" && all[0].port == "2222" && all[0].key == "~/.ssh/a key" && all[0].words == "deploy@192.0.2.10:2222", "\(all[0])")
    check(all.count > 2 && all[2].address == "db.example.com", "with =")
    let wide = Servers.read("Host web\n  HostName = 192.0.2.10\n  User = deploy\n  Port =2222\n  IdentityFile= ~/a=b\n")
    check(wide.first?.words == "deploy@192.0.2.10:2222" && wide.first?.key == "~/a=b", "with room around it: \(wide)")
    let folder = Pretend.folder(), path = folder + "/.ssh/config"
    let odd = folder + "/odd"
    FileManager.default.createFile(atPath: odd, contents: Data([0x23, 0x20, 0xE9, 0x0A]) + Data("Host web\n  HostName x\nHost work\n  HostName github.com\n  User git\n".utf8))
    check(Servers.all(odd).map(\.name) == ["web"] && Servers.add(Host(name: "web", address: "y"), to: odd) != nil, "not all of it is UTF-8")
    check(Servers.add(Host(name: "work", address: "y"), to: odd) != nil, "a name that ssh knows already, though it isn't shown")
    check(Servers.add(Host(name: "web", address: "192.0.2.10", user: "deploy", port: "22", key: "/x/a key"), to: path) == nil, "the first one")
    let mode = (try? FileManager.default.attributesOfItem(atPath: path)[.posixPermissions]) as? Int
    check(mode == 0o600, "for nobody else's eyes")
    let file = FileHandle(forWritingAtPath: path)!
    file.seekToEndOfFile(); file.write(Data("Host last\n  HostName 192.0.2.11".utf8)); file.closeFile()                     // (no new line at its end)
    check(Servers.add(Host(name: "db", address: "db.example.com"), to: path) == nil && Servers.all(path).map(\.name) == ["web", "last", "db"] && Servers.all(path)[1].address == "192.0.2.11", "and one more: \(Servers.all(path))")
    let before = try! String(contentsOfFile: path, encoding: .utf8)
    for bad in [Host(name: "WEB", address: "x"), Host(name: "a b", address: "x"), Host(name: "a", address: ""), Host(name: "a", address: "x\nProxyCommand evil"), Host(name: "-oProxyCommand", address: "x"), Host(name: "a", address: "x", user: "a b"), Host(name: "a", address: "x", port: "99999"), Host(name: "*", address: "x"), Host(name: "a", address: "x", key: "a\"b"), Host(name: "a", address: "x", key: "a\nb")] {
        check(Servers.add(bad, to: path) != nil, "not that: \(bad)")
    }
    check(try! String(contentsOfFile: path, encoding: .utf8) == before, "and nothing was written")
    check(Servers.health("Linux\n4\n==\n1 1 1\n==\nMemTotal: 9223372036854775807 kB\n==\n/dev/x 9223372036854775807 -5 1 1% /\n==\n1 1\n==\nx\n")?.memory == 1 << 60, "a server may say anything")
    let more = folder + "/more", before2 = "User top\nHost a\n  HostName a.example.com\n\n# for all\n# of them\nHost *\n  User old\n  Port 2222\n"
    try! before2.write(toFile: more, atomically: true, encoding: .utf8)
    chmod(more, 0o640)
    symlink(more, folder + "/link")
    check(Servers.add(Host(name: "db", address: "db.example.com", user: "deploy", port: "22"), to: folder + "/link") == nil, "before what counts for all")
    check(try! String(contentsOfFile: more, encoding: .utf8) == before2.replacingOccurrences(of: "# for all", with: "Host db\n  HostName db.example.com\n  User deploy\n  Port 22\n\n# for all"), "and nothing else has changed: \((try? String(contentsOfFile: more, encoding: .utf8)) ?? "")")
    check((try? FileManager.default.attributesOfItem(atPath: more)[.posixPermissions]) as? Int == 0o640 && (try? FileManager.default.destinationOfSymbolicLink(atPath: folder + "/link")) != nil && access(more + ".mint", F_OK) != 0, "nor who may read it")
    check(Servers.health("Linux\n4\n==\nnan 1 1\n==\n==\n/dev/x 1 1 1 1% /\n==\n1e300 1\n==\nx\n").map { $0.up == 1e10 && $0.load == 0 && !Say.long($0.up).isEmpty } == true, "nor for how long")
    chmod(more, 0o400)
    let whole = try! String(contentsOfFile: more, encoding: .utf8)
    check(Servers.add(Host(name: "no", address: "x"), to: more) != nil && (try! String(contentsOfFile: more, encoding: .utf8)) == whole, "one that is locked stays")
    chmod(more, 0o600)
    link(more, folder + "/twin")
    setxattr(more, "local.test", "x", 1, 0, 0)
    check(Servers.add(Host(name: "yes", address: "x"), to: more) == nil && Servers.all(folder + "/twin").map(\.name).contains("yes") && Servers.all(more).count == Servers.all(folder + "/twin").count, "one with two names")
    unlink(folder + "/twin")
    check(Servers.add(Host(name: "yes2", address: "x"), to: more) == nil && getxattr(more, "local.test", nil, 0, 0, 0) == 1 && Servers.all(more).map(\.name) == ["a", "db", "yes", "yes2"], "with all that belongs to it")
    _ = Tool.run("/bin/chmod", ["+a", "everyone deny delete", more], seconds: 3)
    check(Servers.add(Host(name: "yes3", address: "x"), to: more) == nil && Servers.all(more).map(\.name) == ["a", "db", "yes", "yes2", "yes3"] && access(more + ".mint", F_OK) != 0, "also one that can't be deleted")
    let shut = folder + "/shut"
    try! FileManager.default.createDirectory(atPath: shut, withIntermediateDirectories: true)
    try! "Host *\n  User a\n".write(toFile: shut + "/config", atomically: true, encoding: .utf8)
    chmod(shut, 0o500)
    check(Servers.add(Host(name: "in", address: "x"), to: shut + "/config") == nil && Servers.all(shut + "/config").map(\.name) == ["in"], "in a folder that takes nothing new")
    chmod(shut, 0o700)
    let full = try! String(contentsOfFile: more, encoding: .utf8)
    signal(SIGXFSZ, SIG_IGN)                                               // a disk with no room left, made up: no file may get longer than this
    var room = rlimit(), less = rlimit()
    getrlimit(RLIMIT_FSIZE, &room)
    less = rlimit(rlim_cur: rlim_t(full.utf8.count + 5), rlim_max: room.rlim_max)
    for isLocked in [true, false] {
        if !isLocked { _ = Tool.run("/bin/chmod", ["-N", more], seconds: 3) }
        if isLocked { link(more, folder + "/twin") } else { unlink(folder + "/twin") }
        setrlimit(RLIMIT_FSIZE, &less)
        let said = Servers.add(Host(name: "yes4", address: "x"), to: more)
        setrlimit(RLIMIT_FSIZE, &room)
        check(said != nil && (try? String(contentsOfFile: more, encoding: .utf8)) == full && access(more + ".mint", F_OK) != 0, "no room: nothing is lost")
    }
    let linux = Servers.health("Linux\n4\n==\n0.50 0.40 0.30 1/200 999\n==\nMemTotal:       8000000 kB\nMemAvailable:   6000000 kB\n==\n/dev/sda1 100000 25000 75000 25% /\n==\n86400.5 1000\n==\nUbuntu 24.04 LTS\n")
    check(linux?.cores == 4 && linux?.load == 0.5 && linux?.used == 2_000_000 * 1024 && linux?.full == 25_600_000 && linux?.up == 86400.5 && linux?.system == "Ubuntu 24.04 LTS", "how it is: \(String(describing: linux))")
    let mac = Servers.health("Darwin\n8\n==\n{ 1.50 1.40 1.30 }\n==\n==\n/dev/disk3s1 1000 500 500 50% /\n==\n==\n")
    check(mac?.load == 1.5 && mac?.memory == 0 && mac?.system == "Darwin", "a Mac: \(String(describing: mac))")
    check(Servers.health("Welcome!\n") == nil && Servers.why("Permission denied (publickey).", code: 255).contains("password") && Servers.why("Host key verification failed.", code: 255).contains("know"), "why not")

    // ssh itself, made up: it runs what it is given here
    let fake = folder + "/ssh"
    FileManager.default.createFile(atPath: fake, contents: Data("#!/bin/sh\nfor last; do :; done\nexec sh -c \"$last\"\n".utf8), attributes: [.posixPermissions: 0o700])
    let (health, why) = Servers.check(Host(name: "x"), ssh: fake)
    check(health != nil && health!.cores > 0 && health!.disk > 1_000_000_000, "the question works on a real system: \(String(describing: health)) \(why)")
    let link = Servers.connect(Host(name: "we'b"), folder: folder + "/")!
    check(try! String(contentsOfFile: link, encoding: .utf8).contains("ssh -- 'we'\\''b'") && Tool.run("/bin/sh", ["-n", link], seconds: 3).code == 0, "what the terminal opens")
}

func sayTests() {
    check(Say.memory(3_113_851_290) == "2.9 GB" && Say.memory(82 << 20) == "82 MB" && Say.memory(3 << 20) == "3.0 MB" && Say.memory(1020 << 20) == "1.0 GB", "memory")
    check(Say.share(0.004) == "0.4%" && Say.share(1.5) == "150%" && Say.share(nil) == "–" && Say.share(0.0001) == "0%", "shares")
    check(Say.long(45) == "45 s" && Say.long(3700) == "1 h 1 min" && Say.long(3600) == "1 h" && Say.long(90000) == "1 day 1 h" && Say.long(86400 * 5) == "5 days", "how long")
    check(Say.brief(90000) == "1 d" && Say.brief(7300) == "2 h", "and short")
    MainActor.assumeIsolated {
        check(Model.address("3000") == "http://localhost:3000" && Model.address("3000", "192.0.2.1") == "http://192.0.2.1:3000" && Model.address("80", "fe80::1") == "http://[fe80::1]:80", "addresses")
        check(Keeper.port("what is on port 3000") == 3000 && Keeper.port("8,080 please") == 8080 && Keeper.port("99999") == nil && Keeper.port("the web one") == nil && Keeper.port("5 000") == 5000, "a port in a sentence")
    }
}

// --- the window's lists

@MainActor
private func sample() -> (services: [Service], boxes: [Box], machines: [Machine], hosts: [Host], shares: [String: Double]) {
    let now = Date().timeIntervalSince1970, me = getuid(), home = NSHomeDirectory()
    func one(_ pid: pid_t, _ kind: Kind, _ title: String, _ words: String, _ ports: [UInt16], _ memory: Int64, _ ago: Double, open: Bool = false, path: String = "/opt/homebrew/bin/node", helpers: Int = 0, guests: Int = 0, folder: String = "", line: String = "", why: String? = nil) -> Service {
        Service(program: Program(pid: pid, parent: 1, group: pid, user: me, start: now - ago, path: path), kind: kind, title: title, words: words, doors: ports.map { Door(port: $0, address: open ? "*" : "127.0.0.1") }, guests: guests,
                use: Use(processor: 812, memory: memory << 20, read: 48_000_000, written: 9_000_000), helpers: helpers, threads: 12, folder: folder, line: line, by: "Terminal", why: why)
    }
    let vite = Kind(title: "Vite", symbol: "bolt.fill", group: .yours), base = "cylinder.split.1x2.fill"
    let services = [
        one(4218, vite, "shop / web", "Vite · node", [3000], 412, 4300, helpers: 3, guests: 2, folder: home + "/code/shop/web", line: "node ~/code/shop/web/node_modules/.bin/vite --port 3000"),
        one(4300, Kind(title: "Firebase emulators", symbol: "flame.fill", group: .yours), "orders", "Firebase emulators · node", [4000, 4400, 5001, 8080, 9099], 2967, 95000, helpers: 12),
        one(4401, Kind(title: "Uvicorn", symbol: "bolt.fill", group: .yours), "ml-api", "Uvicorn · python", [8000], 188, 700, open: true),
        one(510, Kind(title: "PostgreSQL", symbol: base, group: .data), "PostgreSQL", "shop", [5432], 64, 800_000, path: "/opt/homebrew/bin/postgres"),
        one(511, Kind(title: "Redis", symbol: base, group: .data), "Redis", "redis-server", [6379], 4, 800_000, open: true, path: "/opt/homebrew/bin/redis-server"),
        one(678, Kind(title: "macOS", symbol: "apple.logo", group: .system), "ControlCenter", What.known["ControlCenter"]!, [5000, 7000], 60, 900_000, open: true, path: "/System/Library/CoreServices/ControlCenter.app/Contents/MacOS/ControlCenter", why: "It is a part of macOS.")]
    func box(_ id: String, _ name: String, _ image: String, _ project: String, on: Bool = true, _ port: UInt16 = 0, _ inner: UInt16 = 0, _ memory: Int64 = 0, _ part: Double = 0, code: Int? = nil) -> Box {
        var box = Box(id: id + String(repeating: "0", count: 20), name: name, image: image, state: on ? "running" : "exited", project: project, engine: "")
        if port > 0 { box.ports = [Box.Port(own: port, inner: inner, address: "127.0.0.1", kind: "tcp")] }
        (box.began, box.ended, box.created, box.code) = (now - 7300, on ? nil : now - 86400 * 7, now - 86400 * 20, code)
        if on { (box.memory, box.processor, box.limit, box.tasks, box.received, box.sent) = (memory << 20, part, 8 << 30, 9, 41_000_000, 6_000_000) }
        (box.policy, box.health, box.command) = ("unless-stopped", on ? "healthy" : "", "docker-entrypoint.sh postgres")
        return box
    }
    let boxes = [box("a1", "api", "acme/api:2.4", "shop", 8081, 3000, 236, 0.021), box("a2", "db", "postgres:16", "shop", 5433, 5432, 88, 0.004), box("a3", "cache", "redis:7", "shop", 6380, 6379, 9, 0.002),
                 box("a4", "worker", "acme/api:2.4", "shop", on: false, code: 1), box("a5", "docs", "nginx:alpine", "", on: false, code: 0)]
    let machines = [Machine(program: Program(pid: 58061, parent: 1, group: 1, user: me, start: now - 7400, path: "/x"), title: "Docker's Linux", words: "Every container runs in it", app: nil, use: Use(processor: 340, memory: 2100 << 20), docker: true, keeper: nil),
                    Machine(program: Program(pid: 58062, parent: 1, group: 1, user: me, start: now - 740, path: "/x"), title: "ubuntu", words: "Lima", app: nil, use: Use(processor: 34, memory: 900 << 20), keeper: Program(pid: 5, parent: 1, group: 1, user: me, start: 1, path: "/opt/homebrew/bin/limactl"))]
    let hosts = [Host(name: "web-01", address: "192.0.2.10", user: "deploy"), Host(name: "db-01", address: "db.example.com", user: "deploy", port: "2222")]
    return (services, boxes, machines, hosts, [services[0].id: 0.034, services[1].id: 0.012, services[2].id: 1.2, services[3].id: 0, services[4].id: 0.003, services[5].id: 0.01, machines[0].id: 0.08, machines[1].id: 0.02])
}

@MainActor
func modelTests() {
    let model = Model(), all = sample()
    model.show(services: all.services, boxes: all.boxes, machines: all.machines, hosts: all.hosts, shares: all.shares)
    check(model.shown.map(\.name) == ["Servers", "Databases", "In Docker"] && model.shown[0].lines.map(\.title) == ["ml-api", "shop / web", "orders"], "macOS's own is apart: \(model.shown.map(\.name))")
    check(model.macs == 1 && model.sum.hasPrefix("8 running"), "what is counted: \(model.sum)")
    model.sort = .memory
    check(model.shown[0].lines.first?.title == "orders", "most memory first")
    model.sort = .port
    check(model.shown[0].lines.first?.title == "shop / web", "by port")
    model.showsMac = true
    check(model.shown.last?.name == "macOS" && model.shown.last?.lines[0].verb == nil && model.shown.last?.lines[0].why != nil, "shown, but not to be stopped")
    model.showsMac = false
    model.query = "5000"
    check(model.shown.map(\.name) == ["macOS"], "found when somebody looks for it: \(model.shown.map(\.name))")
    model.query = "shop 3000"
    check(model.shown.flatMap(\.lines).map(\.title).contains("shop / web"), "two words")
    let one = Pretend.server()
    model.query = String(one.port)
    check(until { model.taken != nil } && model.taken?.yes == true && model.taken?.port == one.port, "a port that isn't in the list, but taken")
    _ = Stopper.stop(Scanner().look().first { $0.program.pid == one.pid }!)
    model.query = ""
    model.query = String(one.port)
    check(until { model.taken != nil } && model.taken?.yes == false, "and free")
    model.query = ""
    model.page = .docker
    check(model.didLook, "looked")

    // for real: its own server, in the list and stopped
    let live = Model(sockets: { [] }), mine = Pretend.server()
    live.look()
    check(until { live.services.contains { $0.program.pid == mine.pid } }, "it is in the list")
    let line = live.lines.first { if case .service(let one) = $0.thing { one.program.pid == mine.pid } else { false } }!
    live.picked = line.id
    live.ask(line, "stop")
    check(live.acts[line.id] == .sure("stop") && mine.process.isRunning, "first a question")
    live.calm(line)
    check(live.acts[line.id] == nil && mine.process.isRunning, "no is no")
    live.go(line, "stop")
    check(live.acts[line.id] == .busy("Stopping"), "at it")
    live.go(line, "stop")
    check(live.busy == 1, "only once")
    check(until { live.busy == 0 } && !mine.process.isRunning && live.note.contains("Port \(mine.port) is free."), "done: \(live.note)")
    check(until { !live.services.contains { $0.program.pid == mine.pid } } && live.picked == nil, "and gone from the list")
    let back = Pretend.server("again")
    check(until { live.look(); return live.services.contains { $0.ports == [back.port] } }, "one that comes back")
    let first = live.lines.first { $0.ports == [String(back.port)] }!
    live.go(first, "stop")
    check(until { live.acts.values.contains { if case .back(_, let up) = $0 { up?.pid == back.pid } else { false } } }, "it says who started it: \(live.acts)")
    for _ in 0..<3 { live.look(); _ = until(0.3) { false } }
    let new = live.lines.first { $0.ports == [String(back.port)] }!
    if case .back = live.acts[new.id] {} else { check(false, "and goes on saying so: \(live.acts)") }
    live.go(new, "keeper")
    check(until { live.busy == 0 && !back.process.isRunning } && live.note.contains("is free"), "both are gone: \(live.note)")
    live.end()

    // what starts it doesn't want to end: at once means that one, not the server
    let tough = Pretend.server("again", "stubborn"), hard = Model(sockets: { [] })
    check(until { hard.look(); return hard.lines.contains { $0.ports == [String(tough.port)] } }, "its server")
    func its() -> Line { hard.lines.first { $0.ports == [String(tough.port)] }! }
    hard.go(its(), "stop")
    check(until { hard.acts.values.contains { if case .back = $0 { true } else { false } } }, "it came back")
    hard.go(its(), "keeper")
    check(until { hard.acts.values.contains(.stays(keeper: true)) }, "what starts it stays: \(hard.acts)")
    hard.go(its(), "keeper, at once")
    check(until { hard.busy == 0 } && !tough.process.isRunning, "and is ended at once: \(hard.acts) \(hard.note)")
    hard.end()
    // another one that is clicked while the first is being stopped stays clicked
    let third = Pretend.server("again"), other = Pretend.server()
    let quiet = Model(sockets: { [] })
    check(until { quiet.look(); return quiet.services.filter { $0.ports == [third.port] || $0.ports == [other.port] }.count == 2 }, "two more")
    let comes = quiet.lines.first { $0.ports == [String(third.port)] }!, stays = quiet.lines.first { $0.ports == [String(other.port)] }!
    quiet.picked = comes.id
    quiet.go(comes, "stop")
    quiet.picked = stays.id
    check(until { quiet.acts.values.contains { if case .back = $0 { true } else { false } } } && quiet.picked == stays.id, "what is looked at doesn't jump")
    // a port that is looked for before anything is known, and then stopped
    let early = Model(sockets: { [] })
    early.query = String(other.port)
    early.look()
    check(until { early.didLook } && early.taken == nil && early.shown.flatMap(\.lines).count == 1, "nothing is said before the first look: \(String(describing: early.taken))")
    early.go(early.lines.first { $0.ports == [String(other.port)] }!, "stop")
    check(until { early.taken?.yes == false }, "stopped, so it is free")
    let taker = Pretend.server("on", String(other.port))
    check(taker.port == other.port && until { early.look(); return early.shown.flatMap(\.lines).count == 1 && early.taken == nil }, "and taken again, by one in the list")
    (early.page, early.isAdding) = (.machines, true)
    early.page = .ports
    check(!early.isAdding, "the form is gone with its page")
    early.end(); quiet.end()

    // with a Docker, made up
    let whale = Whale()
    defer { whale.end() }
    func listed(_ state: String) -> String { "[{\"Id\":\"aaaaaaaaaaaaaaaaaaaa\",\"Names\":[\"/one\"],\"Image\":\"x\",\"State\":\"\(state)\",\"Status\":\"\(state == "running" ? "Up 2 seconds" : "Exited (0) 1 day ago")\",\"Created\":1,\"Command\":\"x\",\"Ports\":[],\"Labels\":{}}]" }
    func more(_ state: String) -> String { "{\"State\":{\"Status\":\"\(state)\",\"StartedAt\":\"2026-12-30T10:00:00Z\",\"FinishedAt\":\"2026-12-30T11:00:00Z\"}}" }
    whale.say("GET /containers/json", 200, listed("exited"))
    whale.say("GET /containers/aaaaaaaaaaaaaaaaaaaa/json", 200, more("exited"))
    whale.say("GET /containers/aaaaaaaaaaaaaaaaaaaa/logs", 200, "old words\n")
    whale.say("POST /containers/aaaaaaaaaaaaaaaaaaaa/start", 204, "")
    let docks = Model(sockets: { [whale.path] })
    docks.page = .docker
    docks.begin()
    check(until { docks.boxes.count == 1 }, "its container")
    docks.page = .ports
    check(until { docks.didLook } && docks.lines.allSatisfy { $0.section != "In Docker" }, "not on the page of ports")
    _ = until(0.5) { false }
    docks.page = .docker
    check(docks.shown.flatMap(\.lines).count == 1, "it is still there when one comes back")
    docks.picked = docks.lines[0].id
    check(until { docks.log == "old words\n" } && !whale.asked.contains { $0.contains("follow=1") }, "the log of one that has ended")
    whale.say("GET /containers/json", 200, listed("running"))
    whale.say("GET /containers/aaaaaaaaaaaaaaaaaaaa/json", 200, more("running"))
    docks.go(docks.lines[0], "start")
    check(until { whale.asked.contains { $0.contains("follow=1") } }, "and goes on when it runs again")
    let count = whale.asked.filter { $0.contains("/logs") }.count
    for _ in 0..<3 { docks.look(); _ = until(0.3) { false } }
    check(whale.asked.filter { $0.contains("/logs") }.count == count, "but isn't begun anew each time")
    docks.rest()
    whale.say("GET /containers/json", 200, listed("exited"))
    whale.say("GET /containers/aaaaaaaaaaaaaaaaaaaa/json", 200, more("exited"))
    docks.go(docks.lines[0], "stop")
    _ = until(1.5) { false }
    check(whale.asked.filter { $0.contains("/logs") }.count == count, "nor at all while nobody can see it")
    docks.begin()
    check(until { whale.asked.filter { $0.contains("/logs") }.count == count + 1 }, "but when somebody can")
    docks.end()
    // Docker has gone while another one hangs: its containers go, too
    let dumb = Whale(answers: false), brief = Whale()
    defer { dumb.end() }
    brief.say("GET /containers/json", 200, listed("running"))
    brief.say("GET /containers/aaaaaaaaaaaaaaaaaaaa/json", 200, more("running"))
    let both = Model(sockets: { [brief.path, dumb.path] })
    both.page = .docker
    check(until(12) { both.boxes.count == 1 }, "one of two answers")
    brief.end()
    check(until(12) { both.look(); return both.boxes.isEmpty && both.dock != .on }, "and has gone")
    // one that never answers: the list of ports doesn't wait for it
    let mute = Whale(answers: false)
    defer { mute.end() }
    let patient = Model(sockets: { [mute.path] })
    patient.page = .docker
    let began = Date()
    check(until { patient.didLook } && Date().timeIntervalSince(began) < 2, "it hangs, but nothing else does")
    patient.end()
    func note(_ words: String, on: Bool = true, _ ago: Double = 0) -> Box { Box(id: "", name: "", image: "", state: on ? "running" : "exited", note: words, engine: "", began: on ? 100_000 - ago : nil, ended: on ? nil : 100_000 - ago) }
    func younger(_ new: String, _ old: String, _ ago: Double, on: Bool = true) -> Bool { Model.isYounger(note(new, on: on), note(old, on: on, ago), now: 100_000) }
    check(younger("Up 2 seconds", "Up 2 hours", 7300) && younger("Up 2 minutes", "Up 2 hours", 7300) && younger("Up Less than a second", "Up 3 minutes", 200) && younger("Exited (1) 5 seconds ago", "Exited (0) 7 hours ago", 25300, on: false), "started again meanwhile")
    check(!younger("Up 3 hours", "Up 2 hours", 10900) && !younger("Up About an hour", "Up 59 minutes", 5300) && !younger("Up About a minute", "Up 59 seconds", 110) && !younger("Up 2 weeks", "Up 13 days", 1_800_000) && !younger("Exited (0) 7 hours ago", "Exited (0) 6 hours ago", 27000, on: false), "or only older")
    check(younger("Up 1 second", "Up 40 seconds", 40) && younger("Up 2 minutes", "Up 3 minutes", 200) && younger("Up 2 days", "Up 2 weeks", 1_300_000), "also soon after")
    check(younger("Up 3 minutes (healthy)", "Up 2 minutes (health: starting)", 180) && younger("Up 2 hours (unhealthy)", "Up 2 hours (healthy)", 7300) && !younger("Up 2 hours (healthy)", "Up 2 hours (healthy)", 7300), "and how it feels")
}

@MainActor
func pictures() {
    guard let folder = ProcessInfo.processInfo.environment["PORTS_PICTURES"] else { return }
    let all = sample(), model = Model()
    let wave = (0..<60).map { Point(processor: 0.03 + 0.02 * sin(Double($0) / 4) + ($0 % 17 == 0 ? 0.08 : 0), memory: Int64(400 + 12 * sin(Double($0) / 9)) << 20) }
    let ids = all.services.map(\.id) + all.boxes.map(\.id) + all.machines.map(\.id)
    let past = Dictionary(uniqueKeysWithValues: ids.map { ($0, wave) })
    var health = Health()
    (health.system, health.cores, health.load, health.memory, health.used, health.disk, health.full, health.up) = ("Ubuntu 24.04 LTS", 4, 0.62, 8 << 30, 3 << 30, 160_000_000_000, 71_000_000_000, 86400 * 41)
    let log = (0..<30).map { "2026-12-31 09:\(10 + $0):02 GET /orders/\(4000 + $0) 200 in \(3 + $0 % 9) ms" }.joined(separator: "\n") + "\n"
    func draw(_ name: String, theme: String = "mint", light: Bool = false, _ set: (Model) -> Void) {
        model.theme = Theme.of(theme)
        Tone.theme = model.theme
        model.show(services: all.services, boxes: all.boxes, machines: all.machines, hosts: all.hosts, shares: all.shares, past: past, health: ["web-01": health], log: log)
        (model.query, model.sort, model.showsMac, model.isAdding) = ("", .new, false, false)
        set(model)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 900, height: 580), styleMask: [.borderless], backing: .buffered, defer: false)
        window.appearance = NSAppearance(named: light ? .aqua : .darkAqua)
        let host = NSHostingView(rootView: Everything(model: model))
        window.contentView = host
        host.frame = NSRect(x: 0, y: 0, width: 900, height: 580)
        _ = until(0.5) { false }
        host.layoutSubtreeIfNeeded()
        guard let picture = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { return }
        host.cacheDisplay(in: host.bounds, to: picture)
        try? picture.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: folder + "/\(name).png"))
        window.contentView = nil
    }
    func pick(_ model: Model, _ title: String) { model.picked = model.lines.first { $0.title == title }?.id; model.end() ; model.show(services: all.services, boxes: all.boxes, machines: all.machines, hosts: all.hosts, shares: all.shares, past: past, health: ["web-01": health], log: log) }
    draw("ports") { $0.page = .ports }
    draw("ports-pick") { $0.page = .ports; pick($0, "shop / web") }
    draw("ports-ask", light: true) { $0.page = .ports; $0.picked = nil; $0.showsMac = true; let one = $0.lines.first { $0.title == "shop / web" }!, two = $0.lines.first { $0.title == "orders" }!; $0.ask(one, "stop"); $0.show(services: all.services, boxes: all.boxes, shares: all.shares, past: past, acts: [one.id: .sure("stop"), two.id: .stays(keeper: false)]) }
    draw("docker", theme: "sky") { $0.page = .docker; pick($0, "api") }
    draw("docker-ask", light: true) { $0.page = .docker; pick($0, "db"); let one = $0.lines.first { $0.title == "db" }!; $0.show(boxes: all.boxes, shares: all.shares, past: past, acts: [one.id: .sure("restart")]) }
    draw("docker-light", theme: "bubble", light: true) { $0.page = .docker; $0.picked = nil }
    draw("docker-off") { $0.page = .docker; $0.picked = nil; $0.show(dock: .off("/Applications/Docker.app")) }
    draw("vms", theme: "sunset") { $0.page = .machines; pick($0, "web-01") }
    draw("vms-add", theme: "rose", light: true) { $0.page = .machines; $0.picked = nil; $0.isAdding = true }
}
