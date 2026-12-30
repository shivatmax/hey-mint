// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Docker's containers, straight from Docker on this Mac (Docker Desktop, OrbStack, Colima, Rancher, Podman): its socket is a file, so
// nothing goes over the network. Only asked while its page shows: a question wakes Docker's Linux machine, which rests when nobody needs it.

import Darwin
import Foundation

struct Box: Identifiable, Equatable {
    var id: String, name: String, image: String, state: String, note = "", project = "", engine: String
    var ports: [Port] = [], created = 0.0, began: Double?, ended: Double?, code: Int?, restarts = 0, policy = "", command = "", health = "", pod = "", space = ""
    var processor: Double?, memory: Int64?, limit: Int64?, tasks: Int?, received: Int64 = 0, sent: Int64 = 0
    struct Port: Hashable { var own: UInt16, inner: UInt16, address: String, kind: String }
    var isOn: Bool { state == "running" || state == "paused" || state == "restarting" }
}

struct Docker {
    var socket: String

    /// Every place a Docker may listen, the one that is set up first.
    static func sockets(home: String = NSHomeDirectory()) -> [String] {
        var all: [String] = []
        let folder = home + "/.docker/contexts/meta", files = FileManager.default
        for one in (try? files.contentsOfDirectory(atPath: folder)) ?? [] {
            guard let data = files.contents(atPath: folder + "/\(one)/meta.json"), let about = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let host = ((about["Endpoints"] as? [String: Any])?["docker"] as? [String: Any])?["Host"] as? String, host.hasPrefix("unix://") else { continue }
            all.append(String(host.dropFirst(7)))
        }
        all += [home + "/.docker/run/docker.sock", home + "/.orbstack/run/docker.sock", home + "/.rd/docker.sock", home + "/.colima/default/docker.sock", home + "/.colima/docker.sock",
                NSTemporaryDirectory() + "podman/podman-machine-default-api.sock", "/var/run/docker.sock"]
        var seen: Set<String> = []
        return all.filter { path in
            guard let real = realpath(path, nil) else { return false }
            defer { free(real) }
            return seen.insert(String(cString: real)).inserted
        }
    }

    /// "Up 2 hours", "Exited (0) 7 days ago": the most seconds that can be. Docker leaves out the rest.
    static func most(_ note: String) -> Double? {
        let words = note.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init)
        let units: [(String, Double)] = [("second", 1), ("minute", 60), ("hour", 3600), ("day", 86400), ("week", 604_800), ("month", 2_678_400), ("year", 31_622_400)]
        for (unit, long) in units {
            guard let at = words.firstIndex(where: { $0.hasPrefix(unit) }), at > 0 else { continue }
            let count: Double = Double(words[at - 1]) ?? 1
            return (count + 1) * long
        }
        return nil
    }

    // --- a very small part of HTTP: 1.0, so the answer simply ends when it is over

    private func connect(_ seconds: Int) -> Int32? {
        let file = Darwin.socket(AF_UNIX, SOCK_STREAM, 0)
        guard file >= 0 else { return nil }
        var place = sockaddr_un(), wait = timeval(tv_sec: seconds, tv_usec: 0), one: Int32 = 1
        place.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(socket.utf8)
        guard bytes.count < MemoryLayout.size(ofValue: place.sun_path) else { close(file); return nil }
        withUnsafeMutableBytes(of: &place.sun_path) { $0.copyBytes(from: bytes) }
        setsockopt(file, SOL_SOCKET, SO_RCVTIMEO, &wait, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(file, SOL_SOCKET, SO_SNDTIMEO, &wait, socklen_t(MemoryLayout<timeval>.size))
        setsockopt(file, SOL_SOCKET, SO_NOSIGPIPE, &one, 4)
        let went = withUnsafePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { Darwin.connect(file, $0, socklen_t(MemoryLayout<sockaddr_un>.size)) } }
        guard went == 0 else { close(file); return nil }
        return file
    }
    /// The answer's number (0: nobody answered) and what it says. `piece` hears it as it comes, and says whether to go on.
    @discardableResult
    func ask(_ way: String, _ path: String, seconds: Int = 6, piece: ((Data) -> Bool)? = nil) -> (code: Int, data: Data) {
        guard let file = connect(seconds) else { return (0, Data()) }
        defer { close(file) }
        let words = Array("\(way) \(path) HTTP/1.0\r\nHost: docker\r\nContent-Length: 0\r\n\r\n".utf8)
        guard write(file, words, words.count) == words.count else { return (0, Data()) }
        var data = Data(), room = [UInt8](repeating: 0, count: 32768), code = 0
        while true {
            let got = read(file, &room, room.count)
            if got <= 0 {
                if got < 0, code != 0, piece != nil, errno == EAGAIN || errno == EWOULDBLOCK { if piece?(Data()) == true { continue } }       // (quiet: nothing new in the log)
                break
            }
            data.append(contentsOf: room[0..<got])
            if code == 0 {
                guard let end = data.range(of: Data("\r\n\r\n".utf8)) else { if data.count > 65536 { return (0, Data()) }; continue }
                code = Int(String(decoding: data[..<end.lowerBound], as: UTF8.self).split(separator: " ").dropFirst().first ?? "") ?? 0
                if code == 0 { return (0, Data()) }
                data = Data(data[end.upperBound...])
            }
            if let piece, code == 200, !data.isEmpty { if !piece(data) { break }; data = Data() }
            if data.count > 64 << 20 { break }
        }
        return (code, data)
    }
    private func json(_ path: String, seconds: Int = 6) -> Any? {
        let answer = ask("GET", path, seconds: seconds)
        return answer.code == 200 ? try? JSONSerialization.jsonObject(with: answer.data) : nil
    }

    // --- what there is

    /// nil: nobody answers.
    func boxes() -> [Box]? {
        guard let all = json("/containers/json?all=1") as? [[String: Any]] else { return nil }
        return all.compactMap { Self.box($0, engine: socket) }
    }
    static func box(_ one: [String: Any], engine: String) -> Box? {
        guard let id = one["Id"] as? String else { return nil }
        let labels = one["Labels"] as? [String: String] ?? [:]
        if labels["io.kubernetes.docker.type"] == "podsandbox" || labels["io.cri-containerd.kind"] == "sandbox" { return nil }          // (the empty shell of a pod)
        let full = (one["Names"] as? [String])?.first.map { String($0.drop { $0 == "/" }) } ?? String(id.prefix(12))
        var box = Box(id: id, name: labels["io.kubernetes.container.name"] ?? full, image: one["Image"] as? String ?? "", state: one["State"] as? String ?? "", note: one["Status"] as? String ?? "", engine: engine)
        if box.image.hasPrefix("sha256:") { box.image = String(box.image.dropFirst(7).prefix(12)) }
        (box.project, box.pod, box.space) = (labels["com.docker.compose.project"] ?? "", labels["io.kubernetes.pod.name"] ?? "", labels["io.kubernetes.pod.namespace"] ?? "")
        if !box.project.isEmpty, let service = labels["com.docker.compose.service"], full.hasPrefix(box.project) { box.name = service }
        (box.created, box.command) = (one["Created"] as? Double ?? 0, What.line((one["Command"] as? String ?? "").split(separator: " ").map(String.init)))
        var seen: Set<Box.Port> = []
        for port in one["Ports"] as? [[String: Any]] ?? [] {
            guard let own = port["PublicPort"] as? Int, let inner = port["PrivatePort"] as? Int else { continue }
            let ip = port["IP"] as? String ?? ""
            let new = Box.Port(own: UInt16(truncatingIfNeeded: own), inner: UInt16(truncatingIfNeeded: inner), address: ["0.0.0.0", "::", ""].contains(ip) ? "*" : ip == "::1" ? "127.0.0.1" : ip, kind: port["Type"] as? String ?? "tcp")
            if seen.insert(new).inserted { box.ports.append(new) }
        }
        box.ports.sort { $0.own < $1.own }
        return box
    }
    /// Since when, how it ended, and whether it comes back by itself. (Its environment is in there, too: it is not read.)
    func more(_ box: Box) -> Box {
        guard let about = json("/containers/\(box.id)/json") as? [String: Any] else { return box }
        return Self.more(box, about)
    }
    static func more(_ box: Box, _ about: [String: Any]) -> Box {
        var box = box
        let state = about["State"] as? [String: Any] ?? [:]
        box.state = state["Status"] as? String ?? box.state
        box.began = time(state["StartedAt"] as? String)
        box.ended = box.isOn ? nil : time(state["FinishedAt"] as? String)
        box.code = box.isOn ? nil : state["ExitCode"] as? Int
        box.health = (state["Health"] as? [String: Any])?["Status"] as? String ?? ""
        box.restarts = about["RestartCount"] as? Int ?? 0
        box.policy = ((about["HostConfig"] as? [String: Any])?["RestartPolicy"] as? [String: Any])?["Name"] as? String ?? ""
        return box
    }
    static func time(_ text: String?) -> Double? {
        guard let text, !text.hasPrefix("0001"), text.count >= 19 else { return nil }
        let read = ISO8601DateFormatter()
        let zone = text.hasSuffix("Z") ? "Z" : String(text.suffix(6))
        return read.date(from: String(text.prefix(19)) + zone)?.timeIntervalSince1970
    }

    struct Sample { var processor: Double, at: Double, box: Box }
    /// What one uses now. The share of the processor comes from two looks.
    func use(_ box: Box, last: Sample?) -> Sample? {
        guard let about = json("/containers/\(box.id)/stats?stream=false&one-shot=true", seconds: 5) as? [String: Any] else { return nil }
        return Self.use(box, about, last: last, now: ProcessInfo.processInfo.systemUptime)
    }
    static func use(_ box: Box, _ about: [String: Any], last: Sample?, now: Double) -> Sample? {
        func number(_ any: Any?) -> Double { (any as? NSNumber)?.doubleValue ?? 0 }
        let memory = about["memory_stats"] as? [String: Any] ?? [:], more = memory["stats"] as? [String: Any] ?? [:]
        let spent = number(((about["cpu_stats"] as? [String: Any])?["cpu_usage"] as? [String: Any])?["total_usage"]) / 1e9
        guard memory["usage"] != nil else { return nil }
        var box = box
        box.memory = Int64(max(0, number(memory["usage"]) - number(more["inactive_file"] ?? more["total_inactive_file"])))        // (as `docker stats` counts)
        box.limit = Int64(clamping: Int(min(number(memory["limit"]), 1e15)))
        box.tasks = Int(number((about["pids_stats"] as? [String: Any])?["current"]))
        for case let net as [String: Any] in (about["networks"] as? [String: Any] ?? [:]).values { box.received += Int64(number(net["rx_bytes"])); box.sent += Int64(number(net["tx_bytes"])) }
        if let last, now - last.at > 0.5, spent >= last.processor { box.processor = (spent - last.processor) / (now - last.at) }
        return Sample(processor: spent, at: now, box: box)
    }

    // --- what one can do

    /// nil: done.
    func order(_ box: Box, _ what: String) -> String? {
        let answer = ask("POST", "/containers/\(box.id)/\(what)" + (what == "start" ? "" : "?t=10"), seconds: 40)
        if [204, 304, 200].contains(answer.code) { return nil }
        if answer.code == 0 { return "Docker doesn't answer." }
        let words = (try? JSONSerialization.jsonObject(with: answer.data) as? [String: Any])?["message"] as? String
        return words.map { Say.short($0) } ?? "Docker said no (\(answer.code))."
    }
    /// The last lines of its log, and then every new one until `on` says stop.
    func log(_ box: Box, lines: Int = 200, follow: Bool = true, on: @escaping (String) -> Bool) {
        var rest = Data(), plain: Bool?, ok = true
        let answer = ask("GET", "/containers/\(box.id)/logs?stdout=1&stderr=1&tail=\(lines)" + (follow ? "&follow=1" : ""), seconds: 2) { piece in
            if piece.isEmpty { ok = on(""); return ok }
            rest.append(piece)
            if plain == nil, rest.count >= 8 { plain = !Self.isFramed(rest) }
            guard let isPlain = plain else { return true }
            let text = isPlain ? String(decoding: rest, as: UTF8.self) : Self.unframe(&rest)
            if isPlain { rest = Data() }
            ok = text.isEmpty ? true : on(text)
            return ok
        }
        if answer.code != 200 { _ = on(answer.code == 0 ? "Docker doesn't answer.\n" : "Docker doesn't keep a log for this one.\n") } else if plain == nil, !rest.isEmpty { _ = on(String(decoding: rest, as: UTF8.self)) }
    }
    /// Without a terminal of its own, a container's log comes in pieces: one byte which stream, three zeros, four for how long.
    static func isFramed(_ data: Data) -> Bool { let head = [UInt8](data.prefix(4)); return head.count == 4 && head[0] <= 2 && head[1...] == [0, 0, 0] }
    static func unframe(_ data: inout Data) -> String {
        let bytes = [UInt8](data)
        var at = 0, text: [UInt8] = []
        while at + 8 <= bytes.count {
            let long = Int(bytes[at + 4]) << 24 | Int(bytes[at + 5]) << 16 | Int(bytes[at + 6]) << 8 | Int(bytes[at + 7])
            guard at + 8 + long <= bytes.count else { break }
            text += bytes[(at + 8)..<(at + 8 + long)]
            at += 8 + long
        }
        data = Data(bytes[at...])
        return String(decoding: text, as: UTF8.self)
    }
    /// Without the colours meant for a terminal.
    static func clean(_ text: String) -> String {
        text.replacingOccurrences(of: "\u{1B}\\[[0-9;?]*[A-Za-z]", with: "", options: .regularExpression).replacingOccurrences(of: "\r\n", with: "\n").replacingOccurrences(of: "\r", with: "\n")
    }
}
