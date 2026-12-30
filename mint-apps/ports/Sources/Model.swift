// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What the window shows: one kind of line for everything that runs, looked at again every two seconds while somebody can see it.

import AppKit
import Combine
import Foundation

/// A line of the list, whatever it is.
struct Line: Identifiable, Equatable {
    enum Thing: Equatable { case service(Service), box(Box), machine(Machine), host(Host) }
    var id: String, thing: Thing, section: String, title: String, words: String, symbol: String
    var icon: String?, ports: [String] = [], processor: Double?, memory: Int64?, since: Double?
    var isOn = true, verb: String?, why: String?

    /// Everything somebody may look for.
    var text: String {
        var all = [title, words, section] + ports
        switch thing {
        case .service(let one): all += [String(one.program.pid), one.folder, one.line, one.program.name]
        case .box(let one): all += [one.image, one.id, one.project, one.pod, one.command]
        case .machine(let one): all.append(String(one.program.pid))
        case .host(let one): all += [one.address, one.user]
        }
        return all.joined(separator: "\n").lowercased()
    }
}

/// What is going on with a line.
enum Act: Equatable {
    case sure(String)                                   // "stop", "force", "restart", "keeper": is that wanted?
    case busy(String)
    case stays(keeper: Bool)                                          // it was asked to end, and didn't
    case back(String, Program?)                         // something started it again
    case failed(String)
}
struct Point: Equatable { var processor: Double, memory: Int64 }

@MainActor
final class Model: ObservableObject {
    enum Page: String, CaseIterable { case ports = "Ports", docker = "Docker", machines = "VMs" }
    enum Sort: String, CaseIterable { case new = "Newest first", memory = "Most memory", processor = "Busiest", port = "Port" }
    enum Dock: Equatable { case asking, none, off(String?), on }

    @Published var page = Page.ports { didSet {
        guard page != oldValue else { return }
        (picked, isAdding) = (nil, false)
        if page == .docker { dockerAt = -1000 }
        look()
    } }
    @Published var query = "" { didSet { if query != oldValue { probe() } } }
    @Published var sort = Sort.new
    @Published var showsMac = false
    @Published var picked: String? { didSet { if picked != oldValue { if picked != nil { isAdding = false }; follow() } } }
    @Published private(set) var acts: [String: Act] = [:]
    @Published private(set) var past: [String: [Point]] = [:]
    @Published private(set) var services: [Service] = []
    @Published private(set) var boxes: [Box] = []
    @Published private(set) var machines: [Machine] = []
    @Published private(set) var hosts: [Host] = []
    @Published private(set) var dock = Dock.asking
    @Published private(set) var inPorts = false                         // a container has a port here now
    @Published private(set) var health: [String: Health] = [:]
    @Published private(set) var trouble: [String: String] = [:]
    @Published private(set) var asking: Set<String> = []
    @Published private(set) var didLook = false
    @Published private(set) var note = ""
    @Published private(set) var log = ""
    @Published var isPaused = false
    @Published var isAdding = false
    @Published private(set) var taken: (port: UInt16, yes: Bool)?
    @Published var theme = Theme.all[0]
    private let sockets: () -> [String]
    init(sockets: @escaping () -> [String] = { Docker.sockets() }) { self.sockets = sockets }
    var look_ = "mac", free: () -> Void = {}
    private(set) var busy = 0
    private var isStill = false                         // (what it shows is made up: nothing is asked)

    private let queue = DispatchQueue(label: "mint.ports.look", qos: .userInitiated), scanner = Scanner()
    private var shares: [String: (processor: Double, at: Double)] = [:], shareNow: [String: Double] = [:], samples: [String: Docker.Sample] = [:], known: [String: Box] = [:]
    private var timer: Timer?, looking = false, again = false, dockerAsked = false, dockerAgain = false, listener: Flag?, noteTurn = 0, dockerAt = -1000.0
    private var all: [Service] = [], deaf: [String: Double] = [:], slow: Double?, askedAt = -1000.0, stale: Set<String> = []

    // --- looking

    func take(_ settings: Settings) {
        theme = Theme.of(settings.choice("theme"))
        Tone.theme = theme
        look_ = settings.choice("look")
    }
    var appearance: NSAppearance? { look_ == "dark" ? NSAppearance(named: .darkAqua) : look_ == "light" ? NSAppearance(named: .aqua) : nil }

    func begin() {
        guard timer == nil else { return }
        look()
        let new = Timer(timeInterval: 2, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.look() } }
        new.tolerance = 0.3
        RunLoop.main.add(new, forMode: .common)
        timer = new
        if !isPaused { follow() }
    }
    /// Nobody can see it: nothing is asked.
    func rest() {
        timer?.invalidate()
        listener?.raise()
        (timer, listener, followed) = (nil, nil, nil)
    }

    func look() {
        guard !isStill else { return }
        guard !looking else { return again = true }
        looking = true
        let scanner = scanner, wantsHosts = page == .machines
        queue.async {
            let services = scanner.look(), machines = Machines.look(), hosts = wantsHosts ? Servers.all() : nil
            DispatchQueue.main.async { MainActor.assumeIsolated { self.took(services, machines, hosts) } }
        }
    }
    private func took(_ services: [Service], _ machines: [Machine], _ hosts: [Host]?) {
        let now = ProcessInfo.processInfo.systemUptime
        var next: [String: (processor: Double, at: Double)] = [:]
        func share(_ id: String, _ use: Use) {
            next[id] = (use.processor, now)
            if let old = shares[id], now - old.at > 0.5 { shareNow[id] = max(0, use.processor - old.processor) / (now - old.at) }
            if let part = shareNow[id] { remember(id, part, use.memory) }
        }
        for one in services { share(one.id, one.use) }
        for one in machines { share(one.id, one.use) }
        shares = next
        shareNow = shareNow.filter { next[$0.key] != nil }
        all = services
        if self.machines != machines { self.machines = machines }
        if let hosts, hosts != self.hosts { self.hosts = hosts }
        let holds = services.contains { $0.carries && !$0.doors.isEmpty }                       // (a container has a port here: then Docker is awake anyway)
        let ended = inPorts && !holds                                                            // (its last port is gone, or all of it: asked once more)
        if inPorts != holds { inPorts = holds }
        // Docker's Linux rests when nothing runs in it, and every question wakes it
        let idle = dock == .on && !boxes.contains(where: \.isOn) && busy == 0
        if page == .docker && now - dockerAt > (idle ? 45 : 1) || page == .ports && holds || ended { askDocker() }
        (looking, didLook) = (false, true)
        sort(out: true)
        if again { again = false; look() }
    }
    /// On a line of its own: one that is slow to answer holds up nothing else.
    private func askDocker() {
        guard !dockerAsked else { return dockerAgain = true }
        let asked = ProcessInfo.processInfo.systemUptime
        if asked - askedAt > 60 { slow = nil }                                                   // (nobody asked for a while: it counts from now)
        (dockerAsked, dockerAgain, dockerAt, askedAt) = (true, false, asked, asked)
        let samples = samples, known = known.filter { !stale.contains($0.key) }, sockets = sockets, now = dockerAt, deaf = deaf.filter { now - $0.value < 60 }
        stale = []
        DispatchQueue.global(qos: .userInitiated).async {
            let found = Model.docker(sockets(), deaf, samples, known)
            DispatchQueue.main.async { MainActor.assumeIsolated {
                (self.deaf, self.dockerAsked) = (found.deaf.merging(deaf) { new, _ in new }, false)
                let since = self.slow ?? now, isSlow = found.dock != .on && self.dock == .on && self.boxes.contains { self.deaf[$0.engine] != nil }
                self.slow = isSlow ? since : nil
                if isSlow, now - since < 100 { return }                                                  // (such as on a Mac that is very busy: what was known stays for a while)
                (self.dock, self.boxes, self.samples) = (found.dock, found.boxes, found.samples)
                self.known = Dictionary(found.boxes.map { ($0.id, $0) }, uniquingKeysWith: { one, _ in one })
                for box in found.boxes { if let part = box.processor, let memory = box.memory { self.remember(box.id, part, memory) } }
                self.sort(out: false)
                if self.dockerAgain { self.askDocker() }
            } }
        }
    }
    /// What is shown, after something new is known; `out`: what has gone is forgotten.
    private func sort(out: Bool) {
        let services = inPorts ? Self.without(all, boxes) : all
        if self.services != services { self.services = services }
        if out {
            let here = Set(services.map(\.id) + machines.map(\.id) + boxes.map(\.id) + hosts.map(\.id))
            if !acts.isEmpty { acts = acts.filter { here.contains($0.key) || { if case .busy = $0 { true } else { false } }($0.value) } }
            past = past.filter { here.contains($0.key) }
            kept = kept.filter { here.contains($0.key) }
            if let picked, !here.contains(picked) { self.picked = nil }
        }
        probe()
        if case .box(let one)? = pick?.thing, let was = followed, was != Followed(one) { follow() }         // (it was started or stopped: its log goes on, or is over)
    }
    private func remember(_ id: String, _ part: Double, _ memory: Int64) {
        past[id, default: []].append(Point(processor: part, memory: memory))
        if past[id]!.count > 60 { past[id]!.removeFirst(past[id]!.count - 60) }
    }

    nonisolated private static func docker(_ sockets: [String], _ silent: [String: Double], _ old: [String: Docker.Sample], _ known: [String: Box]) -> (dock: Dock, boxes: [Box], samples: [String: Docker.Sample], deaf: [String: Double]) {
        var all: [Box] = [], samples: [String: Docker.Sample] = [:], answers = false, deaf: [String: Double] = [:]
        for socket in sockets where silent[socket] == nil {
            let docker = Docker(socket: socket)
            let since = ProcessInfo.processInfo.systemUptime
            guard let boxes = docker.boxes() else {
                let now = ProcessInfo.processInfo.systemUptime
                if now - since > 3 { deaf[socket] = now }                      // (it hangs: not asked again for a minute)
                continue
            }
            answers = true
            let lock = NSLock()
            var done = boxes
            DispatchQueue.concurrentPerform(iterations: boxes.count) { n in
                var box = boxes[n]
                if let was = known[box.id], was.state == box.state, was.note.hasPrefix("Up") == box.note.hasPrefix("Up"), was.began != nil || was.ended != nil, !Self.isYounger(box, was) {
                    (box.began, box.ended, box.code, box.restarts, box.policy, box.health) = (was.began, was.ended, was.code, was.restarts, was.policy, was.health)
                } else { box = docker.more(box) }
                var sample: Docker.Sample?
                if box.state == "running" { sample = docker.use(box, last: old[box.id]); if let new = sample { box = new.box } }
                if box.processor == nil, let was = known[box.id], was.state == box.state { box.processor = was.processor }
                lock.lock()
                done[n] = box
                if let sample { samples[box.id] = sample }
                lock.unlock()
            }
            all += done.filter { new in !all.contains { $0.id == new.id } }
        }
        if answers { return (.on, all, samples, deaf) }
        let app = ["/Applications/Docker.app", "/Applications/OrbStack.app", "/Applications/Rancher Desktop.app", "/Applications/Podman Desktop.app"].first { FileManager.default.fileExists(atPath: $0) }
        return (app == nil && sockets.isEmpty ? .none : .off(app), [], [:], deaf)
    }
    /// Docker's own words say that it was started or ended again since ("Up 2 minutes" after two hours), or feels different now.
    nonisolated static func isYounger(_ box: Box, _ was: Box, now: Double = Date().timeIntervalSince1970) -> Bool {
        func health(_ note: String) -> String? { ["unhealthy", "healthy", "starting"].first { note.contains($0) } }
        if health(box.note) != health(was.note) { return true }
        if let new = Docker.most(box.note), let old = Docker.most(was.note), new < old { return true }
        guard let since = box.isOn ? was.began : was.ended, let most = Docker.most(box.note) else { return box.note != was.note }
        return now - since > most + 90
    }

    /// Docker holds the ports of its containers: the containers are shown instead of it.
    nonisolated static func without(_ services: [Service], _ boxes: [Box]) -> [Service] {
        let theirs = Set(boxes.filter(\.isOn).flatMap { $0.ports.map(\.own) })
        return services.compactMap { one in
            guard one.carries else { return one }
            var one = one
            one.doors.removeAll { theirs.contains($0.port) }
            return one.doors.isEmpty ? nil : one
        }
    }

    // --- the lines

    private var ported: [Box] { inPorts ? boxes.filter { $0.isOn && !$0.ports.isEmpty } : [] }
    var lines: [Line] {
        switch page {
        case .ports: services.map(line) + ported.map { line($0, section: "In Docker") }
        case .docker: boxes.map { line($0, section: Self.section($0)) }
        case .machines: machines.map(line) + hosts.map(line)
        }
    }
    func line(_ one: Service) -> Line {
        let section = [Kind.Group.yours: "Servers", .data: "Databases", .apps: "Apps", .system: "macOS"][one.kind.group]!
        return Line(id: one.id, thing: .service(one), section: section, title: one.title, words: one.words, symbol: one.kind.symbol, icon: one.app, ports: one.ports.map(String.init),
                    processor: shareNow[one.id], memory: one.program.user == getuid() ? one.use.memory : nil, since: one.program.start, verb: one.why == nil ? one.app == nil ? "Stop" : "Quit" : nil, why: one.why)
    }
    static func section(_ one: Box) -> String { !one.pod.isEmpty ? "Pod \(one.pod)" + (one.space.isEmpty || one.space == "default" ? "" : " in \(one.space)") : one.project.isEmpty ? "Containers" : one.project }
    func line(_ one: Box, section: String) -> Line {
        Line(id: one.id, thing: .box(one), section: section, title: one.name, words: one.image, symbol: "shippingbox.fill", ports: one.ports.map { String($0.own) }.reduce(into: []) { if !$0.contains($1) { $0.append($1) } },
             processor: one.state == "running" ? one.processor : nil, memory: one.state == "running" ? one.memory : nil, since: one.isOn ? one.began : one.ended, isOn: one.isOn, verb: one.isOn ? "Stop" : "Start")
    }
    func line(_ one: Machine) -> Line {
        let why = Machines.why(one)
        return Line(id: one.id, thing: .machine(one), section: "On this Mac", title: one.title, words: one.words, symbol: "desktopcomputer", icon: one.app, processor: shareNow[one.id], memory: one.use.memory, since: one.program.start,
                    verb: why == nil ? one.app.map { "Quit " + What.appName($0) } ?? "Shut down" : nil, why: why)
    }
    func line(_ one: Host) -> Line {
        let health = health[one.name]
        return Line(id: one.id, thing: .host(one), section: "Servers you connect to", title: one.name, words: one.words, symbol: "server.rack", memory: health.flatMap { $0.memory > 0 ? $0.used : nil }, since: health.flatMap { $0.up > 0 ? $0.at.timeIntervalSince1970 - $0.up : nil }, isOn: health != nil)
    }

    /// The sections to show, with what is looked for, in the order that was chosen.
    var shown: [(name: String, lines: [Line])] {
        let words = query.lowercased().split(separator: " ").map(String.init), all = lines.filter { line in words.allSatisfy { line.text.contains($0) } }
        var groups: [String: [Line]] = [:]
        for line in all where line.section != "macOS" || showsMac || !words.isEmpty { groups[line.section, default: []].append(line) }
        let order = ["Servers", "Databases", "In Docker", "Apps", "On this Mac", "Servers you connect to"]
        func place(_ name: String) -> (Int, Int, String) { (name == "macOS" ? 99 : name == "Containers" ? 98 : order.firstIndex(of: name) ?? 50, page == .docker && groups[name]!.contains(where: \.isOn) ? 0 : 1, name) }
        return groups.keys.sorted { place($0) < place($1) }.map { ($0, sorted(groups[$0]!)) }
    }
    private func sorted(_ lines: [Line]) -> [Line] {
        func first(_ a: Line, _ b: Line) -> Bool {
            if a.isOn != b.isOn, page == .docker { return a.isOn }
            switch sort {
            case .memory where a.memory != b.memory: return (a.memory ?? -1) > (b.memory ?? -1)
            case .processor where Say.share(a.processor) != Say.share(b.processor): return (a.processor ?? -1) > (b.processor ?? -1)
            case .port where a.ports.first != b.ports.first: return (a.ports.first.flatMap { Int($0) } ?? 99999) < (b.ports.first.flatMap { Int($0) } ?? 99999)
            case .new where a.since != b.since: return (a.since ?? 0) > (b.since ?? 0)
            default: return (a.title.lowercased(), a.id) < (b.title.lowercased(), b.id)
            }
        }
        return lines.sorted(by: first)
    }
    /// How many run, for the page's name.
    func count(_ page: Page) -> Int {
        switch page {
        case .ports: services.filter { $0.kind.group != .system }.count + ported.count
        case .docker: boxes.filter(\.isOn).count
        case .machines: machines.count
        }
    }
    var macs: Int { page == .ports ? services.filter { $0.kind.group == .system }.count : 0 }
    var pick: Line? { picked.flatMap { id in lines.first { $0.id == id } } }
    /// "6 running · 3.4 GB · 1.2%"
    var sum: String {
        let all = lines.filter { $0.isOn && $0.section != "macOS" && $0.section != "Servers you connect to" }
        guard !all.isEmpty else { return "" }
        let memory = all.compactMap(\.memory).reduce(0, +), part = all.compactMap(\.processor).reduce(0, +)
        return "\(all.count) running · \(Say.memory(memory)) · \(Say.share(part)) processor"
    }

    /// A port that nobody in the list has: is it free?
    private func probe() {
        guard didLook, page == .ports, let port = UInt16(query.trimmingCharacters(in: .whitespaces)), port > 0, !services.contains(where: { $0.ports.contains(port) }), !ported.contains(where: { $0.ports.contains { $0.own == port } }) else { return taken = nil }
        if taken?.port != port { taken = nil }
        queue.async { let yes = Mac.isTaken(port); DispatchQueue.main.async { MainActor.assumeIsolated { if UInt16(self.query.trimmingCharacters(in: .whitespaces)) == port, self.page == .ports, self.taken?.yes != yes { self.taken = (port, yes) } } } }
    }

    // --- doing

    func ask(_ line: Line, _ what: String) { acts[line.id] = .sure(what) }
    func calm(_ line: Line) { acts[line.id] = nil }
    func say(_ words: String) {
        (note, noteTurn) = (words, noteTurn + 1)
        let mine = noteTurn
        DispatchQueue.main.asyncAfter(deadline: .now() + 6) { MainActor.assumeIsolated { if self.noteTurn == mine { self.note = "" } } }
    }
    private func work<T>(_ id: String, _ words: String, _ job: @escaping () -> T, then: @escaping @MainActor (T) -> Void) {
        (acts[id], busy) = (.busy(words), busy + 1)
        DispatchQueue.global(qos: .userInitiated).async {
            let out = job()
            DispatchQueue.main.async { MainActor.assumeIsolated {
                (self.acts[id], self.busy) = (nil, self.busy - 1)
                then(out)
                self.dockerAt = -1000
                self.stale.insert(id)
                if self.dockerAsked { self.dockerAgain = true }
                self.look()
                self.free()
            } }
        }
    }
    /// The answer to "sure?" was yes, or it needs no question.
    func go(_ line: Line, _ what: String) {
        if case .busy = acts[line.id] { return }
        let wasPicked = picked == line.id
        switch line.thing {
        case .service(let one):
            let keeper: Program? = if case .back(_, let up) = acts[line.id] { up } else { kept[line.id] }
            let ports = Set(one.ports)
            work(line.id, "Stopping", { what.hasPrefix("keeper") ? keeper.map { Stopper.stop(keeper: $0, ports: ports, force: what == "keeper, at once") } ?? .gone : Stopper.stop(one, force: what == "force") }) { self.ended(line, $0, wasPicked, what) }
        case .machine(let one): work(line.id, "Shutting down", { Machines.stop(one) }) { self.ended(line, $0, wasPicked, what) }
        case .box(let one):
            let words = ["stop": "Stopping", "start": "Starting", "restart": "Restarting"][what] ?? "Working"
            work(line.id, words, { Docker(socket: one.engine).order(one, what) }) { wrong in
                if let wrong { self.acts[line.id] = .failed(wrong) } else { self.say("\(one.name) \(what == "stop" ? "stopped" : what == "start" ? "started" : "started again").") }
            }
        case .host(let one): check(one)
        }
    }
    private var kept: [String: Program] = [:]
    private func ended(_ line: Line, _ how: Ending, _ wasPicked: Bool, _ what: String) {
        switch how {
        case .gone:
            let free = line.ports.isEmpty ? "" : line.ports.count == 1 ? " Port \(line.ports[0]) is free." : line.ports.count < 4 ? " Ports \(line.ports.joined(separator: ", ")) are free." : " Its \(line.ports.count) ports are free."
            say("\(line.title) stopped." + free)
            if picked == line.id { picked = nil }
        case .partly(let name, let ports):
            say("\(line.title) stopped, but \(name) still has port \(ports.prefix(3).map(String.init).joined(separator: ", ")).")
            if picked == line.id { picked = nil }
        case .stays: acts[line.id] = .stays(keeper: what.hasPrefix("keeper"))
        case .refused(let why): acts[line.id] = .failed(why)
        case .back(let name, let up):
            // (the new one has a line of its own: the words go there)
            say("\(line.title) was started again by \(up?.name ?? "something else").")
            let scanner = scanner
            queue.async { let new = scanner.look(); DispatchQueue.main.async { MainActor.assumeIsolated {
                self.all = new
                self.sort(out: false)
                if let same = new.first(where: { !Set($0.ports.map(String.init)).isDisjoint(with: line.ports) }) {
                    (self.acts[same.id], self.kept[same.id]) = (.back(name, up), up)
                    if wasPicked, self.picked == nil || self.picked == line.id { self.picked = same.id }         // (unless another one was clicked meanwhile)
                }
            } } }
        }
    }

    func check(_ one: Host) {
        guard asking.insert(one.name).inserted else { return }
        trouble[one.name] = nil
        busy += 1
        DispatchQueue.global(qos: .userInitiated).async {
            let (health, why) = Servers.check(one)
            DispatchQueue.main.async { MainActor.assumeIsolated {
                self.asking.remove(one.name)
                (self.health[one.name], self.trouble[one.name], self.busy) = (health, health == nil ? why : nil, self.busy - 1)
                self.free()
            } }
        }
    }
    func connect(_ one: Host) {
        guard let path = Servers.connect(one), NSWorkspace.shared.open(URL(fileURLWithPath: path)) else { return say("No terminal could be opened.") }
    }
    /// nil: it is in the list now.
    func add(_ one: Host) -> String? {
        if let wrong = Servers.add(one) { return wrong }
        hosts = Servers.all()
        picked = one.id
        return nil
    }
    func open(app: String) { NSWorkspace.shared.open(URL(fileURLWithPath: app)); dock = .asking; dockerAt = -1000 }

    static func address(_ port: String, _ address: String = "*") -> String {
        let place = ["*", "127.0.0.1", "::1"].contains(address) ? "localhost" : address.contains(":") ? "[\(address)]" : address
        return "http://\(place):\(port)"
    }
    func browse(_ address: String) { if let url = URL(string: address) { NSWorkspace.shared.open(url) } }
    func copy(_ words: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(words, forType: .string)
        say("Copied.")
    }

    // --- a container's log, while it is looked at

    private struct Followed: Equatable {
        var isOn: Bool, began: Double?
        init(_ box: Box) { (isOn, began) = (box.isOn, box.isOn ? box.began : nil) }
    }
    private var followed: Followed?
    func follow() {
        listener?.raise()
        (listener, log, held, isPaused, followed) = (nil, "", "", false, nil)
        guard timer != nil, case .box(let box)? = pick?.thing else { return }
        followed = Followed(box)
        let flag = Flag(), docker = Docker(socket: box.engine)
        listener = flag
        DispatchQueue.global(qos: .utility).async {
            var waiting = "", last = Date.distantPast
            docker.log(box, follow: box.isOn) { piece in
                waiting += piece
                if !waiting.isEmpty, Date().timeIntervalSince(last) > 0.25 || waiting.count > 20000 {
                    let words = Docker.clean(String(waiting.suffix(60000)))
                    (waiting, last) = ("", Date())
                    DispatchQueue.main.async { MainActor.assumeIsolated { if self.listener === flag { self.write(words) } } }
                }
                return !flag.isUp
            }
            let words = Docker.clean(waiting)
            DispatchQueue.main.async { MainActor.assumeIsolated { if self.listener === flag, !words.isEmpty { self.write(words) } } }
        }
    }
    private var held = ""
    private func write(_ words: String) {
        if isPaused { held = String((held + words).suffix(40000)); return }
        log = String((log + held + words).suffix(40000))
        held = ""
    }
    func pause() { isPaused.toggle(); if !isPaused { if listener == nil { follow() } else { write("") } } }

    func end() { rest(); (log, held) = ("", "") }
    /// For the pictures and the checks.
    func show(services: [Service] = [], boxes: [Box] = [], machines: [Machine] = [], hosts: [Host] = [], shares: [String: Double] = [:], past: [String: [Point]] = [:], health: [String: Health] = [:], dock: Dock = .on, log: String = "", acts: [String: Act] = [:]) {
        (self.services, self.boxes, self.machines, self.hosts, shareNow, self.past, self.health, self.dock, self.log, self.acts, didLook) = (services, boxes, machines, hosts, shares, past, health, dock, log, acts, true)
        isStill = true
        inPorts = true
    }
}

/// Up once, from any thread: whoever sees it stops.
final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var up = false
    var isUp: Bool { lock.lock(); defer { lock.unlock() }; return up }
    func raise() { lock.lock(); up = true; lock.unlock() }
}
