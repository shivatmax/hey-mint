// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What macOS tells about the programs that run: who started them and when, what they use, and which ports they listen on. All of it
// without a password, and nothing of it touches a file: a look into Documents or Downloads would make macOS ask for permission.

import Darwin
import Foundation

/// A program that runs. `start` tells two with the same number apart: numbers are used again.
struct Program: Equatable {
    var pid: pid_t, parent: pid_t, group: pid_t, user: uid_t, start: Double, path: String
    var name: String { path.isEmpty ? short : (path as NSString).lastPathComponent }
    var short = ""
    var id: String { "\(pid)@\(start)" }
}

struct Use: Equatable {
    var processor: Double = 0                       // seconds of it, since the start
    var memory: Int64 = 0, read: Int64 = 0, written: Int64 = 0
    static func + (a: Use, b: Use) -> Use {
        Use(processor: a.processor + b.processor, memory: a.memory + b.memory, read: a.read + b.read, written: a.written + b.written)
    }
}

/// One address somebody can connect to.
struct Door: Hashable {
    var port: UInt16, address: String               // "*": every network
    var isOpen: Bool { !(address.hasPrefix("127.") || address == "::1") }
}

enum Mac {
    private static func number(_ keys: [Int32]) -> [kinfo_proc] {
        var keys = keys, size = 0
        guard sysctl(&keys, UInt32(keys.count), nil, &size, nil, 0) == 0, size > 0 else { return [] }
        size += size / 8 + MemoryLayout<kinfo_proc>.stride * 16                 // (some may start meanwhile)
        var all = [kinfo_proc](repeating: kinfo_proc(), count: size / MemoryLayout<kinfo_proc>.stride)
        size = all.count * MemoryLayout<kinfo_proc>.stride
        guard sysctl(&keys, UInt32(keys.count), &all, &size, nil, 0) == 0 else { return [] }
        return Array(all.prefix(size / MemoryLayout<kinfo_proc>.stride))
    }
    private static func program(_ one: kinfo_proc) -> Program {
        var one = one
        let since = one.kp_proc.p_un.__p_starttime
        let short = withUnsafeBytes(of: &one.kp_proc.p_comm) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
        return Program(pid: one.kp_proc.p_pid, parent: one.kp_eproc.e_ppid, group: one.kp_eproc.e_pgid, user: one.kp_eproc.e_ucred.cr_uid,
                       start: Double(since.tv_sec) + Double(since.tv_usec) / 1e6, path: "", short: short)
    }
    /// Everything that runs. The paths come later: only a few are needed.
    static func programs() -> [pid_t: Program] {
        Dictionary(number([CTL_KERN, KERN_PROC, KERN_PROC_ALL]).filter { $0.kp_proc.p_stat != SZOMB }.map { ($0.kp_proc.p_pid, program($0)) }, uniquingKeysWith: { one, _ in one })
    }
    static func program(_ pid: pid_t) -> Program? {
        guard let one = number([CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]).first(where: { $0.kp_proc.p_pid == pid && $0.kp_proc.p_stat != SZOMB }) else { return nil }
        var found = program(one)
        found.path = path(pid)
        return found
    }
    static func path(_ pid: pid_t) -> String {
        var room = [CChar](repeating: 0, count: 4096)
        return proc_pidpath(pid, &room, 4096) > 0 ? String(cString: room) : ""
    }

    /// How it was started, word by word. (Only one's own.)
    static func words(_ pid: pid_t) -> [String] {
        var keys = [CTL_KERN, KERN_PROCARGS2, pid], size = 0
        guard sysctl(&keys, 3, nil, &size, nil, 0) == 0, size > 4 else { return [] }
        var raw = [UInt8](repeating: 0, count: size)
        guard sysctl(&keys, 3, &raw, &size, nil, 0) == 0, size > 4 else { return [] }
        return Self.words(Array(raw.prefix(size)))
    }
    /// count, path, zeros, the words; after them is the environment, which is nobody's business.
    static func words(_ raw: [UInt8]) -> [String] {
        guard raw.count > 4 else { return [] }
        let count = raw.withUnsafeBytes { Int($0.loadUnaligned(as: Int32.self)) }
        guard var at = raw[4...].firstIndex(of: 0), count > 0 else { return [] }
        let path = String(decoding: raw[4..<at], as: UTF8.self)
        while at < raw.count, raw[at] == 0 { at += 1 }
        var all: [String] = []
        while all.count < count, at < raw.count {
            let end = raw[at...].firstIndex(of: 0) ?? raw.count
            // (a program that wrote a new name over its words, as node does, may leave fewer of them: then the environment comes early)
            if let first = all.first, (first as NSString).lastPathComponent != (path as NSString).lastPathComponent, String(decoding: raw[at..<end], as: UTF8.self).range(of: #"^(?:[A-Z_][A-Z0-9_]*|npm_\w+|[a-z]+_proxy)="#, options: .regularExpression) != nil { break }
            all.append(String(decoding: raw[at..<end], as: UTF8.self))
            at = end + 1
        }
        return all
    }
    /// The folder it works in: only its name, the folder itself isn't looked into.
    static func folder(_ pid: pid_t) -> String {
        var about = proc_vnodepathinfo()
        guard proc_pidinfo(pid, PROC_PIDVNODEPATHINFO, 0, &about, Int32(MemoryLayout<proc_vnodepathinfo>.size)) > 0 else { return "" }
        return withUnsafeBytes(of: &about.pvi_cdir.vip_path) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }

    private static let tick: Double = {
        var base = mach_timebase_info_data_t()
        mach_timebase_info(&base)
        return Double(base.numer) / Double(base.denom) / 1e9
    }()
    static func use(_ pid: pid_t) -> Use? {
        var info = rusage_info_v4()
        let went = withUnsafeMutablePointer(to: &info) { $0.withMemoryRebound(to: rusage_info_t?.self, capacity: 1) { proc_pid_rusage(pid, RUSAGE_INFO_V4, $0) } }
        guard went == 0 else { return nil }
        return Use(processor: Double(info.ri_user_time + info.ri_system_time) * tick, memory: Int64(info.ri_phys_footprint), read: Int64(info.ri_diskio_bytesread), written: Int64(info.ri_diskio_byteswritten))
    }
    static func threads(_ pid: pid_t) -> Int {
        var info = proc_taskinfo()
        return proc_pidinfo(pid, PROC_PIDTASKINFO, 0, &info, Int32(MemoryLayout<proc_taskinfo>.size)) > 0 ? Int(info.pti_threadnum) : 0
    }

    /// The addresses one of the user's programs listens on, and how many are connected to them now.
    static func doors(_ pid: pid_t) -> (listens: [Door], guests: Int) {
        let one = MemoryLayout<proc_fdinfo>.stride, need = Int(proc_pidinfo(pid, PROC_PIDLISTFDS, 0, nil, 0))
        guard need > 0 else { return ([], 0) }
        var files = [proc_fdinfo](repeating: proc_fdinfo(), count: need / one + 16)
        let got = Int(proc_pidinfo(pid, PROC_PIDLISTFDS, 0, &files, Int32(files.count * one))) / one
        var doors: [Door] = [], talks: [UInt16] = []
        for file in files.prefix(max(0, got)) where file.proc_fdtype == UInt32(PROX_FDTYPE_SOCKET) {
            var about = socket_fdinfo()
            guard proc_pidfdinfo(pid, file.proc_fd, PROC_PIDFDSOCKETINFO, &about, Int32(MemoryLayout<socket_fdinfo>.size)) > 0, about.psi.soi_kind == SOCKINFO_TCP else { continue }
            let tcp = about.psi.soi_proto.pri_tcp, port = UInt16(truncatingIfNeeded: tcp.tcpsi_ini.insi_lport).byteSwapped
            if tcp.tcpsi_state == TSI_S_LISTEN {
                let door = Door(port: port, address: address(tcp.tcpsi_ini))
                if port > 0, !doors.contains(door) { doors.append(door) }
            } else if tcp.tcpsi_state == TSI_S_ESTABLISHED { talks.append(port) }
        }
        let ports = Set(doors.map(\.port))
        return (doors, talks.filter(ports.contains).count)
    }
    private static func address(_ info: in_sockinfo) -> String {
        var info = info, words = [CChar](repeating: 0, count: Int(INET6_ADDRSTRLEN))
        if info.insi_vflag & 1 != 0 {                                           // (INI_IPV4)
            var four = info.insi_laddr.ina_46.i46a_addr4
            if four.s_addr == 0 { return "*" }
            inet_ntop(AF_INET, &four, &words, socklen_t(words.count))
        } else {
            var six = info.insi_laddr.ina_6
            inet_ntop(AF_INET6, &six, &words, socklen_t(words.count))
        }
        let text = String(cString: words)
        return text == "::" ? "*" : text
    }

    /// Is something there, whoever's it is? Asked by trying to take the port for a moment: nobody is connected to,
    /// except where macOS lets only an administrator try (one address of a port below 1024).
    /// (Each address by itself, and with SO_REUSEADDR: else one that has just ended seems to be there for a while.)
    static func isTaken(_ port: UInt16) -> Bool {
        var places: [sockaddr_storage] = [], first: UnsafeMutablePointer<ifaddrs>?
        func add(_ from: UnsafePointer<sockaddr>) {
            var place = sockaddr_storage()
            memcpy(&place, from, min(Int(from.pointee.sa_len), MemoryLayout<sockaddr_storage>.size))
            places.append(place)
        }
        for word in ["0.0.0.0", "127.0.0.1"] {
            var place = sockaddr_in()
            (place.sin_len, place.sin_family) = (UInt8(MemoryLayout<sockaddr_in>.size), sa_family_t(AF_INET))
            inet_pton(AF_INET, word, &place.sin_addr)
            withUnsafePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { add($0) } }
        }
        for word in ["::", "::1"] {
            var place = sockaddr_in6()
            (place.sin6_len, place.sin6_family) = (UInt8(MemoryLayout<sockaddr_in6>.size), sa_family_t(AF_INET6))
            inet_pton(AF_INET6, word, &place.sin6_addr)
            withUnsafePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { add($0) } }
        }
        if getifaddrs(&first) == 0 {                                                      // the Mac's own addresses: on Wi-Fi, a VPN and so on
            defer { freeifaddrs(first) }
            var next = first
            while let one = next {
                next = one.pointee.ifa_next
                if let place = one.pointee.ifa_addr, [AF_INET, AF_INET6].contains(Int32(place.pointee.sa_family)) { add(place) }
            }
        }
        var closed: [sockaddr_storage] = []
        let isHeld = places.contains { place in
            var place = place
            let family = Int32(place.ss_family), file = socket(family, SOCK_STREAM, 0)
            guard file >= 0 else { return false }
            defer { close(file) }
            var one: Int32 = 1
            setsockopt(file, SOL_SOCKET, SO_REUSEADDR, &one, 4)
            if family == AF_INET6 { setsockopt(file, IPPROTO_IPV6, IPV6_V6ONLY, &one, 4) }
            let long = socklen_t(place.ss_len)
            let went = withUnsafeMutablePointer(to: &place) { all -> Int32 in
                if family == AF_INET { all.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { $0.pointee.sin_port = port.bigEndian } } else { all.withMemoryRebound(to: sockaddr_in6.self, capacity: 1) { $0.pointee.sin6_port = port.bigEndian } }
                return all.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(file, $0, long) }
            }
            if went != 0, errno == EACCES { closed.append(place) }
            return went != 0 && errno == EADDRINUSE
        }
        return isHeld || answers(closed)
    }
    /// Does somebody take connections at one of these? All are asked at once: a few of the Mac's own addresses never say anything.
    static func answers(_ places: [sockaddr_storage]) -> Bool {
        var all: [pollfd] = [], files: [Int32] = []
        defer { for file in files { close(file) } }
        for var place in places {
            let file = socket(Int32(place.ss_family), SOCK_STREAM, 0), long = socklen_t(place.ss_len)
            guard file >= 0 else { continue }
            files.append(file)
            _ = fcntl(file, F_SETFL, O_NONBLOCK)
            let went = withUnsafePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(file, $0, long) } }
            if went == 0 || errno == EINPROGRESS { all.append(pollfd(fd: file, events: Int16(POLLOUT), revents: 0)) }
        }
        let end = ProcessInfo.processInfo.systemUptime + 0.2
        while !all.isEmpty, poll(&all, nfds_t(all.count), Int32(max(0, end - ProcessInfo.processInfo.systemUptime) * 1000)) > 0 {
            for one in all where one.revents != 0 {
                var wrong: Int32 = 0, size = socklen_t(4)
                if getsockopt(one.fd, SOL_SOCKET, SO_ERROR, &wrong, &size) == 0, wrong == 0 { return true }
            }
            all.removeAll { $0.revents != 0 }
        }
        return false
    }

    /// Who listens on what, the ones of other users too: macOS's own netstat knows. (Since macOS 27 it only tells Apple's programs: then this is empty.)
    static func others() -> [(pid: pid_t, name: String, door: Door)] {
        netstat(Tool.run("/usr/sbin/netstat", ["-anv", "-p", "tcp"], seconds: 3).text)
    }
    static func netstat(_ text: String) -> [(pid: pid_t, name: String, door: Door)] {
        text.split(separator: "\n").compactMap { line in
            guard let state = line.range(of: " LISTEN ") else { return nil }
            let left = line[..<state.lowerBound].split(separator: " "), right = line[state.upperBound...]
            guard left.count >= 5, let dot = left[3].lastIndex(of: "."), let port = UInt16(left[3][left[3].index(after: dot)...]) else { return nil }
            let door = Door(port: port, address: String(left[3][..<dot]))
            let parts = right.split(separator: " ", omittingEmptySubsequences: true)
            // macOS 15 and later: "… 131072 131072 Some Name:670 00100 …"
            if let end = right.range(of: #":\d+ "#, options: .regularExpression), parts.count > 5, let pid = pid_t(right[end].dropFirst().dropLast()) {
                let name = right[..<end.lowerBound].split(separator: " ").dropFirst(4).joined(separator: " ")
                return (pid, name, door)
            }
            // macOS 14: "131072 131072 670 0 00100 …"
            if parts.count > 3, let pid = pid_t(parts[2]) { return (pid, "", door) }
            return nil
        }
    }
}

/// A command line tool of macOS, with an end: one that hangs is stopped.
enum Tool {
    static func run(_ path: String, _ words: [String], seconds: Double, more: [String: String] = [:]) -> (code: Int32, text: String, wrong: String) {
        let process = Process(), out = Pipe(), bad = Pipe()
        process.executableURL = URL(fileURLWithPath: path)
        process.arguments = words
        process.environment = ProcessInfo.processInfo.environment.merging(more.merging(["LC_ALL": "C"]) { one, _ in one }) { _, new in new }
        (process.standardInput, process.standardOutput, process.standardError) = (FileHandle.nullDevice, out, bad)
        guard (try? process.run()) != nil else { return (-1, "", "") }
        let late = DispatchWorkItem { process.terminate(); usleep(300_000); if process.isRunning { kill(process.processIdentifier, SIGKILL) } }
        DispatchQueue.global().asyncAfter(deadline: .now() + seconds, execute: late)
        let both = DispatchGroup()
        nonisolated(unsafe) var wrong = Data()
        DispatchQueue.global().async(group: both) { wrong = bad.fileHandleForReading.readDataToEndOfFile() }
        let text = out.fileHandleForReading.readDataToEndOfFile()
        both.wait()
        process.waitUntilExit()
        late.cancel()
        return (process.terminationStatus, String(decoding: text, as: UTF8.self), String(decoding: wrong, as: UTF8.self))
    }
}
