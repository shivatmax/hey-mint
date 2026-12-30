// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window: what runs on the left, everything about the one that is picked on the right.

import AppKit
import SwiftUI

struct Everything: View {
    @ObservedObject var model: Model
    @Environment(\.colorScheme) private var scheme
    var body: some View {
        ZStack {
            Color(nsColor: Tone.back)
            Clouds(tint: Tone.cloud(model.page, first: true), second: Tone.cloud(model.page, first: false), isLight: scheme == .light).allowsHitTesting(false)
            VStack(spacing: 0) {
                Top(model: model)
                HStack(spacing: 0) {
                    VStack(spacing: 0) { ListView(model: model); Foot(model: model) }
                    if model.isAdding || model.pick != nil {
                        Rectangle().fill(Tone.veil(0.07)).frame(width: 1)
                        side.frame(width: 350).background(Tone.side)
                    }
                }
            }
        }
        .foregroundStyle(Tone.ink).tint(Tone.main).ignoresSafeArea()
        .id(model.theme.key)
    }
    @ViewBuilder private var side: some View {
        if model.isAdding { AddServer(model: model) } else if let line = model.pick { Detail(model: model, line: line).id(line.id) }
    }
}

private struct Top: View {
    @ObservedObject var model: Model
    var body: some View {
        HStack(spacing: 14) {
            Choose(all: Model.Page.allCases.map { ($0, name($0)) }, now: $model.page)
            Spacer(minLength: 0)
            HStack(spacing: 7) {
                Image(systemName: "magnifyingglass").font(.system(size: 11.5, weight: .semibold)).foregroundStyle(Tone.soft)
                TextField("Search", text: $model.query, prompt: Hint.text(model.page == .ports ? "Port, project or program" : "Search")).textFieldStyle(.plain).font(.system(size: 13))
                if !model.query.isEmpty {
                    Button { model.query = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(Tone.soft) }.buttonStyle(.plain).accessibilityLabel("Clear the search")
                }
            }.padding(.horizontal, 11).frame(width: 230, height: 30).background { Capsule().fill(Tone.veil(0.07)) }
            Menu {
                Picker("Order", selection: $model.sort) { ForEach(Model.Sort.allCases, id: \.self) { Text($0.rawValue).tag($0) } }.pickerStyle(.inline).labelsHidden()
            } label: { Image(systemName: "arrow.up.arrow.down").font(.system(size: 12, weight: .semibold)) }
                .menuStyle(.borderlessButton).menuIndicator(.hidden).frame(width: 24).foregroundStyle(Tone.soft).help(model.sort.rawValue).accessibilityLabel("Order: \(model.sort.rawValue)")
        }.padding(.leading, 84).padding(.trailing, 16).frame(height: 54)
    }
    private func name(_ page: Model.Page) -> String {
        let count = model.count(page)
        return count > 0 ? "\(page.rawValue)  \(count)" : page.rawValue
    }
}

private struct Foot: View {
    @ObservedObject var model: Model
    var body: some View {
        HStack(spacing: 10) {
            Text(model.note.isEmpty ? model.sum : model.note).font(.system(size: 12, weight: model.note.isEmpty ? .regular : .medium)).foregroundStyle(model.note.isEmpty ? Tone.soft : Tone.ink).lineLimit(1).monospacedDigit()
            Spacer(minLength: 0)
            if model.page == .ports, model.macs > 0, model.query.isEmpty {
                Button(model.showsMac ? "Hide macOS's own" : "Show macOS's own (\(model.macs))") { model.showsMac.toggle() }.buttonStyle(.plain).font(.system(size: 12)).foregroundStyle(Tone.main)
            }
            if model.page == .machines { Button("Add a server") { model.picked = nil; model.isAdding = true }.buttonStyle(Pill(small: true)) }
        }.padding(.horizontal, 18).frame(height: 40)
    }
}

private struct ListView: View {
    @ObservedObject var model: Model
    var body: some View {
        let sections = model.shown
        if sections.isEmpty { Empty(model: model) } else {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    if let taken = model.taken {
                        Label(Empty.port(taken) + (taken.yes ? ". " + Empty.whose : "."), systemImage: taken.yes ? "lock.fill" : "checkmark").font(.system(size: 12.5, weight: .medium)).fixedSize(horizontal: false, vertical: true).padding(.horizontal, 10).padding(.top, 12)
                    }
                    ForEach(sections, id: \.name) { section in
                        Text(section.name).font(.system(size: 11.5, weight: .semibold)).foregroundStyle(Tone.soft).padding(.leading, 10).padding(.top, 12).padding(.bottom, 4).accessibilityAddTraits(.isHeader)
                        ForEach(section.lines) { LineView(model: model, line: $0) }
                    }
                }.padding(.horizontal, 12).padding(.bottom, 10)
            }
        }
    }
}

private struct LineView: View {
    @ObservedObject var model: Model
    var line: Line
    @StateObject private var over = Held(false)
    private var chips: Int { model.isAdding || model.picked != nil ? 1 : 3 }
    private var tint: Color { line.isOn ? Tone.of(model.page) : Tone.soft }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 11) {
                sign
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 7) {
                        Text(line.title).font(.system(size: 13.5, weight: .semibold)).lineLimit(1).layoutPriority(1)
                        ForEach(line.ports.prefix(chips), id: \.self) { Chip(words: $0, tint: tint) }
                        if line.ports.count > chips { Text("+\(line.ports.count - chips)").font(.system(size: 11)).foregroundStyle(Tone.soft).fixedSize() }
                    }
                    Text(line.words).font(.system(size: 11.5)).foregroundStyle(Tone.soft).lineLimit(1).truncationMode(.middle)
                }
                Spacer(minLength: 8)
                numbers
                action.frame(width: 78, alignment: .trailing)
            }.frame(height: 50)
            if let act = model.acts[line.id], model.picked != line.id { ActView(model: model, line: line, act: act).padding(.leading, 41).padding(.bottom, 10) }
        }
        .padding(.horizontal, 10)
        .background { RoundedRectangle(cornerRadius: 13, style: .continuous).fill(model.picked == line.id ? Tone.veil(0.11) : over.now ? Tone.veil(0.05) : .clear) }
        .contentShape(Rectangle())
        .onTapGesture { model.isAdding = false; model.picked = model.picked == line.id ? nil : line.id }
        .onHover { over.now = $0 }
        .opacity(line.isOn || model.page == .machines ? 1 : 0.72)
        .accessibilityElement(children: .contain).accessibilityLabel(line.title)
        .accessibilityAction(named: "Details") { model.picked = line.id }
    }
    @ViewBuilder private var sign: some View {
        if let icon = line.icon { Icon(path: icon, size: 30) } else { Badge(symbol: line.symbol, tint: tint, size: 30) }
    }
    private var numbers: some View {
        HStack(spacing: 0) {
            Text(line.processor == nil ? "" : Say.share(line.processor)).frame(width: 46, alignment: .trailing).help("Processor: 100% is one core")
            Text(line.memory.map(Say.memory) ?? "").frame(width: 62, alignment: .trailing).help("Memory")
            Text(since).frame(width: 50, alignment: .trailing).foregroundStyle(Tone.soft).help(line.since.map { (line.isOn ? "Since " : "Ended ") + Say.date($0) } ?? "")
        }.font(.system(size: 12, design: .rounded)).monospacedDigit()
    }
    private var since: String { line.since.map { Say.brief(Date().timeIntervalSince1970 - $0) } ?? "" }

    @ViewBuilder private var action: some View {
        if case .host(let one) = line.thing {
            Button("Connect") { model.connect(one) }.buttonStyle(Pill(small: true))
        } else if case .busy = model.acts[line.id] { ProgressView().controlSize(.small) } else if let verb = line.verb {
            let word = verb.hasPrefix("Quit") ? "Quit" : verb
            Button(word) { if verb == "Start" { model.go(line, "start") } else { model.ask(line, "stop") } }.buttonStyle(Pill(small: true)).accessibilityLabel("\(word) \(line.title)")
        } else if let why = line.why { Image(systemName: "lock.fill").font(.system(size: 11)).foregroundStyle(Tone.soft).padding(.trailing, 12).help(why).accessibilityLabel(why) }
    }
}

enum Hint { static func text(_ words: String) -> Text { Text(words).foregroundStyle(Tone.faint) } }
struct Chip: View {
    var words: String, tint: Color
    var body: some View {
        Text(words).font(.system(size: 11.5, weight: .semibold, design: .rounded)).monospacedDigit().foregroundStyle(tint).fixedSize()
            .padding(.horizontal, 7).frame(height: 18).background { Capsule().fill(tint.opacity(0.14)) }
    }
}

/// The question before something is stopped, and how it went.
private struct ActView: View {
    @ObservedObject var model: Model
    var line: Line, act: Act, isNarrow = false
    var body: some View {
        if isNarrow {
            VStack(alignment: .leading, spacing: 9) { text; HStack(spacing: 8) { buttons } }.frame(maxWidth: .infinity, alignment: .leading).card(12)
        } else {
            HStack(alignment: .center, spacing: 8) { text; Spacer(minLength: 6); buttons }
        }
    }
    private var text: some View {
            Text(words).font(.system(size: 12)).foregroundStyle(Tone.soft).fixedSize(horizontal: false, vertical: true)
    }
    private var words: String {
        switch act {
        case .sure("force"), .sure("keeper, at once"): return "End it at once? What it hasn't saved is lost."
        case .sure("restart"): return "Restart \(line.title)?"
        case .sure("keeper"): return "Stop what starts it, too?"
        case .sure: return question
        case .busy(let words): return words + "…"
        case .stays(let keeper): return keeper ? "What starts it was asked to end, and is still running." : "It was asked to end, and is still running."
        case .back(let name, let up): return up.map { "It came back: \($0.name) starts \(name) again." } ?? "It came back: something starts it again."
        case .failed(let why): return why
        }
    }
    private var question: String {
        switch line.thing {
        case .service(let one):
            if let app = one.app { return "Quit \(What.appName(app))? It closes as with ⌘Q." }
            let more = one.guests > 0 ? " \(Say.many(one.guests, "connection")) will drop." : ""
            if one.label != nil { return "Stop \(line.title)? macOS starts it again when you log in.\(more)" }
            return "Stop \(line.title)?\(more)"
        case .box(let one):
            if !one.pod.isEmpty { return "Stop \(line.title)? Kubernetes will start a new one." }
            return "Stop \(line.title)? You can start it again here."
        case .machine(let one): return one.docker ? "Quit \(one.app.map(What.appName) ?? "Docker")? Every container stops too." : one.app.map { "Quit \(What.appName($0))? Its virtual machines stop with it." } ?? "Shut \(line.title) down? What runs in it ends."
        case .host: return ""
        }
    }
    @ViewBuilder private var buttons: some View {
        switch act {
        case .sure(let what):
            Button("No") { model.calm(line) }.buttonStyle(Pill(small: true)).keyboardShortcut(.cancelAction)
            Button(what == "force" || what == "keeper, at once" ? "End it" : what == "restart" ? "Restart" : line.verb?.hasPrefix("Quit") == true ? "Quit" : "Stop") { model.go(line, what) }.buttonStyle(Pill(main: true, small: true))
        case .busy: EmptyView()
        case .stays(let keeper):
            Button("Leave it") { model.calm(line) }.buttonStyle(Pill(small: true))
            if canForce { Button("End it at once") { model.ask(line, keeper ? "keeper, at once" : "force") }.buttonStyle(Pill(small: true, bad: true)) }
        case .back(_, let up):
            Button("Leave it") { model.calm(line) }.buttonStyle(Pill(small: true))
            if let up { Button("Stop \(up.name)") { model.go(line, "keeper") }.buttonStyle(Pill(small: true, bad: true)) }
        case .failed: Button("OK") { model.calm(line) }.buttonStyle(Pill(small: true))
        }
    }
    /// (an app may be asking whether to save something)
    private var canForce: Bool { if case .service(let one) = line.thing { one.app == nil } else { false } }
}

private struct Empty: View {
    @ObservedObject var model: Model
    static func port(_ taken: (port: UInt16, yes: Bool)) -> String { taken.yes ? "Port \(taken.port) is taken" : "Port \(taken.port) is free" }
    static let whose = "By macOS, or by a program of another user. macOS doesn't tell which one."
    var body: some View {
        VStack(spacing: 12) {
            Badge(symbol: sign, tint: Tone.of(model.page), size: 58)
            Text(title).font(.system(size: 17, weight: .semibold, design: .rounded))
            if !words.isEmpty { Text(words).font(.system(size: 12.5)).foregroundStyle(Tone.soft).multilineTextAlignment(.center).frame(maxWidth: 340).fixedSize(horizontal: false, vertical: true) }
            if case .off(let app?) = model.dock, model.page == .docker, model.query.isEmpty { Button("Open \(What.appName(app))") { model.open(app: app) }.buttonStyle(Pill(main: true)).padding(.top, 4) }
        }.frame(maxWidth: .infinity, maxHeight: .infinity).padding(20)
    }
    private var sign: String {
        if model.taken?.yes == true { return "lock.fill" }
        return model.taken != nil ? "checkmark" : !model.query.isEmpty ? "magnifyingglass" : model.page == .docker ? "shippingbox.fill" : model.page == .machines ? "desktopcomputer" : "moon.zzz.fill"
    }
    private var title: String {
        if let taken = model.taken { return Self.port(taken) }
        if !model.query.isEmpty { return "Nothing found" }
        switch model.page {
        case .ports: return model.didLook ? "Nothing is running" : "Looking"
        case .docker: return model.dock == .asking ? "Asking Docker" : model.dock == .on ? "No containers" : model.dock == .none ? "No Docker on this Mac" : "Docker is not running"
        case .machines: return "No virtual machines"
        }
    }
    private var words: String {
        if let taken = model.taken { return taken.yes ? Self.whose : "Nobody uses it." }
        if !model.query.isEmpty { return "" }
        switch model.page {
        case .ports: return model.didLook ? "Servers and databases show up here when they start." : ""
        case .docker: return model.dock == .none ? "Docker Desktop, OrbStack, Colima, Rancher and Podman show up here." : model.dock == .on ? "They show up here when you make one." : ""
        case .machines: return "Those that run on this Mac show up here, and servers you add, too."
        }
    }
}

// --- one of them

private struct Detail: View {
    @ObservedObject var model: Model
    var line: Line

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    head
                    if let past = model.past[line.id], line.isOn { Charts(past: past, line: line) }
                    if case .host(let one) = line.thing { HealthView(model: model, one: one) }
                    doors
                    facts
                }.padding(18)
            }
            if case .box(let one) = line.thing { LogView(model: model, one: one) }
        }
    }
    private var head: some View {
        VStack(alignment: .leading, spacing: 11) {
            HStack(alignment: .top, spacing: 11) {
                if let icon = line.icon { Icon(path: icon, size: 38) } else { Badge(symbol: line.symbol, tint: line.isOn ? Tone.of(model.page) : Tone.soft, size: 38) }
                VStack(alignment: .leading, spacing: 2) {
                    Text(line.title).font(.system(size: 17, weight: .semibold, design: .rounded)).lineLimit(2).textSelection(.enabled)
                    Text(line.words).font(.system(size: 12)).foregroundStyle(Tone.soft).lineLimit(3).textSelection(.enabled)
                }
                Spacer(minLength: 0)
                Button { model.picked = nil } label: { Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(Tone.soft).frame(width: 22, height: 22).contentShape(Rectangle()) }.buttonStyle(.plain).accessibilityLabel("Close the details")
            }
            buttons
            if let act = model.acts[line.id] { ActView(model: model, line: line, act: act, isNarrow: true) }
            if let why = line.why { Label(why, systemImage: "lock.fill").font(.system(size: 12)).foregroundStyle(Tone.soft).fixedSize(horizontal: false, vertical: true) }
        }
    }
    @ViewBuilder private var buttons: some View {
        let isBusy = if case .busy = model.acts[line.id] { true } else { false }
        HStack(spacing: 7) {
            switch line.thing {
            case .service(let one):
                if one.kind.group == .yours, let port = one.ports.first { Button("Open in browser") { model.browse(Model.address(String(port), one.doors.first { $0.port == port }?.address ?? "*")) }.buttonStyle(Pill(small: true)) }
                if What.project(one.folder) != nil { Button("Show folder") { NSWorkspace.shared.open(URL(fileURLWithPath: one.folder)) }.buttonStyle(Pill(small: true)) }
            case .box(let one):
                if one.isOn { Button("Restart") { model.ask(line, "restart") }.buttonStyle(Pill(small: true)) }
                if one.isOn, let port = one.ports.first(where: { $0.kind == "tcp" && !What.quiet.contains($0.inner) }) { Button("Open in browser") { model.browse(Model.address(String(port.own), port.address)) }.buttonStyle(Pill(small: true)) }
            case .machine: EmptyView()
            case .host(let one):
                Button("Connect") { model.connect(one) }.buttonStyle(Pill(main: true, small: true))
                Button(model.asking.contains(one.name) ? "Asking" : "How is it doing?") { model.check(one) }.buttonStyle(Pill(small: true)).disabled(model.asking.contains(one.name))
            }
            if let verb = line.verb { Button(verb) { if verb == "Start" { model.go(line, "start") } else { model.ask(line, "stop") } }.buttonStyle(Pill(small: true, bad: verb != "Start")).disabled(isBusy) }
        }
    }

    @ViewBuilder private var doors: some View {
        let all = places
        if !all.isEmpty {
            VStack(alignment: .leading, spacing: 0) {
                ForEach(all.prefix(24), id: \.self) { one in
                    HStack(spacing: 9) {
                        Chip(words: one.port, tint: Tone.of(model.page))
                        Text(one.words).font(.system(size: 12)).foregroundStyle(one.isOpen ? Tone.warn : Tone.soft).lineLimit(1)
                        Spacer(minLength: 0)
                        Button { model.copy("localhost:\(one.port)") } label: { Image(systemName: "doc.on.doc").font(.system(size: 11)).foregroundStyle(Tone.soft).frame(width: 22, height: 22).contentShape(Rectangle()) }.buttonStyle(.plain).help("Copy localhost:\(one.port)").accessibilityLabel("Copy localhost:\(one.port)")
                    }.frame(height: 27)
                }
            }.card(11)
        }
    }
    private struct Place: Hashable { var port: String, words: String, isOpen: Bool }
    private var places: [Place] {
        switch line.thing {
        case .service(let one):
            return one.ports.map { port in
                let open = one.doors.contains { $0.port == port && $0.isOpen }
                return Place(port: String(port), words: open ? "Your whole network can connect" : "Only this Mac can connect", isOpen: open)
            }
        case .box(let one):
            var seen: Set<UInt16> = []
            return one.ports.filter { seen.insert($0.own).inserted }.map { port in
                let open = one.ports.contains { $0.own == port.own && $0.address != "127.0.0.1" }
                return Place(port: String(port.own), words: "to \(port.inner) inside, " + (open ? "for the whole network" : "only this Mac"), isOpen: open)
            }
        default: return []
        }
    }

    private var facts: some View {
        VStack(alignment: .leading, spacing: 8) { ForEach(rows, id: \.0) { Fact(name: $0.0, words: $0.1) } }
    }
    private func ago(_ at: Double) -> String { Say.date(at) + "\n" + Say.long(Date().timeIntervalSince1970 - at) }
    private var rows: [(String, String)] {
        var all: [(String, String)] = []
        func add(_ name: String, _ words: String?) { if let words, !words.isEmpty { all.append((name, words)) } }
        switch line.thing {
        case .service(let one):
            add("Running since", ago(one.program.start))
            add("Started by", one.by)
            if one.guests > 0 { add("Connected now", Say.many(one.guests, "connection")) }
            if one.program.user == getuid() {
                add("Processor so far", Say.long(one.use.processor))
                add("Programs", one.helpers > 0 ? "1 and \(Say.many(one.helpers, "helper")), counted together" : nil)
                add("Read and written", "\(Say.bytes(one.use.read)) and \(Say.bytes(one.use.written))")
            }
            if What.project(one.folder) != nil { add("Folder", (one.folder as NSString).abbreviatingWithTildeInPath) }
            add("Program", (one.program.path as NSString).abbreviatingWithTildeInPath)
            add("Number", String(one.program.pid))
            add("Service", one.label)
            add("Started with", one.app == nil ? one.line : nil)
        case .box(let one):
            add(one.isOn ? "Running since" : "Stopped", (one.isOn ? one.began : one.ended).map(ago))
            add("Ended", !one.isOn && (one.code ?? 0) != 0 ? "With an error (\(one.code!))" : nil)
            add("Health", ["healthy": "Good", "unhealthy": "Not good", "starting": "Starting"][one.health])
            add("Restarted", one.restarts > 0 ? "\(one.restarts) times" : nil)
            add("Comes back", ["always": "Always, by itself", "unless-stopped": "By itself, until you stop it", "on-failure": "By itself, after an error"][one.policy])
            if one.isOn {
                add("Memory limit", one.limit.flatMap { $0 > 0 ? Say.memory($0) : nil })
                add("Programs", one.tasks.map(String.init))
                add("Network", one.received + one.sent > 0 ? "\(Say.bytes(one.received)) in, \(Say.bytes(one.sent)) out" : nil)
            }
            add("Made", one.created > 0 ? Say.date(one.created) : nil)
            add("Image", one.image)
            add("Number", String(one.id.prefix(12)))
            add("Started with", one.command)
        case .machine(let one):
            add("Running since", ago(one.program.start))
            add("Processor so far", Say.long(one.use.processor))
            add("Read and written", "\(Say.bytes(one.use.read)) and \(Say.bytes(one.use.written))")
            add("Number", String(one.program.pid))
        case .host(let one):
            add("Address", one.address)
            add("User", one.user)
            add("Port", one.port)
            add("Key", one.key)
        }
        return all
    }
}

private struct Fact: View {
    var name: String, words: String
    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Text(name).font(.system(size: 12)).foregroundStyle(Tone.soft).frame(width: 104, alignment: .leading)
            Text(words).font(.system(size: 12)).textSelection(.enabled).lineLimit(6).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }.accessibilityElement(children: .combine)
    }
}

/// The last two minutes.
private struct Charts: View {
    var past: [Point], line: Line
    var body: some View {
        HStack(spacing: 10) {
            one("Processor", Say.share(line.processor), past.map(\.processor), floor: 0.05, tint: Tone.main)
            one("Memory", line.memory.map(Say.memory) ?? "", past.map { Double($0.memory) }, floor: 1_000_000, tint: Tone.second)
        }
    }
    private func one(_ name: String, _ now: String, _ all: [Double], floor: Double, tint: Color) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(name).font(.system(size: 11)).foregroundStyle(Tone.soft)
            Text(now).font(.system(size: 17, weight: .semibold, design: .rounded)).monospacedDigit()
            Curve(all: all, top: max(floor, (all.max() ?? 0) * 1.25)).stroke(tint, style: StrokeStyle(lineWidth: 1.7, lineCap: .round, lineJoin: .round)).frame(height: 26)
        }.frame(maxWidth: .infinity, alignment: .leading).card(12).accessibilityElement(children: .ignore).accessibilityLabel("\(name) \(now)")
    }
}
struct Curve: Shape {
    var all: [Double], top: Double
    func path(in box: CGRect) -> Path {
        var path = Path()
        let step = box.width / 59, first = box.maxX - step * CGFloat(max(1, all.count) - 1)
        for (n, one) in all.enumerated() {
            let point = CGPoint(x: first + step * CGFloat(n), y: box.maxY - box.height * CGFloat(min(1, max(0, one / top))))
            if n == 0 { path.move(to: point) } else { path.addLine(to: point) }
        }
        return path
    }
}

private struct HealthView: View {
    @ObservedObject var model: Model
    var one: Host
    var body: some View {
        if let health = model.health[one.name] {
            VStack(alignment: .leading, spacing: 10) {
                if health.cores > 0 { row("Load", String(format: "%.2f on %d cores", health.load, health.cores), health.load / Double(health.cores)) }
                if health.memory > 0 { row("Memory", "\(Say.memory(health.used)) of \(Say.memory(health.memory))", Double(health.used) / Double(health.memory)) }
                if health.disk > 0 { row("Disk", "\(Say.bytes(health.full)) of \(Say.bytes(health.disk))", Double(health.full) / Double(health.disk)) }
                Text([health.system, health.up > 0 ? "running for \(Say.long(health.up))" : ""].filter { !$0.isEmpty }.joined(separator: ", ")).font(.system(size: 12)).foregroundStyle(Tone.soft)
            }.card(13)
        } else if let why = model.trouble[one.name] {
            Label(why, systemImage: "exclamationmark.circle").font(.system(size: 12)).foregroundStyle(Tone.warn).fixedSize(horizontal: false, vertical: true)
        }
    }
    private func row(_ name: String, _ words: String, _ part: Double) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack { Text(name).foregroundStyle(Tone.soft); Spacer(); Text(words).monospacedDigit() }.font(.system(size: 12))
            Bar(part: part, tint: part > 0.9 ? Tone.warn : Tone.main)
        }.accessibilityElement(children: .combine)
    }
}

private struct LogView: View {
    @ObservedObject var model: Model
    var one: Box
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Rectangle().fill(Tone.veil(0.07)).frame(height: 1)
            HStack(spacing: 8) {
                Text("Log").font(.system(size: 12, weight: .semibold)).foregroundStyle(Tone.soft)
                Spacer()
                if one.isOn { Button(model.isPaused ? "Go on" : "Pause") { model.pause() }.buttonStyle(.plain).font(.system(size: 12)).foregroundStyle(Tone.main) }
                Button("Copy") { model.copy(model.log) }.buttonStyle(.plain).font(.system(size: 12)).foregroundStyle(Tone.main).disabled(model.log.isEmpty)
            }.padding(.horizontal, 18).frame(height: 32)
            Lines(text: model.log.isEmpty ? "Nothing yet." : model.log, isLight: false).frame(height: 190)
        }
    }
}
/// Long text that stays at its end, unless somebody has scrolled up to read.
private struct Lines: NSViewRepresentable {
    var text: String, isLight: Bool
    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSTextView.scrollableTextView()
        (scroll.drawsBackground, scroll.hasHorizontalScroller, scroll.autohidesScrollers) = (false, false, true)
        guard let view = scroll.documentView as? NSTextView else { return scroll }
        (view.isEditable, view.drawsBackground, view.isRichText) = (false, false, false)
        view.font = .monospacedSystemFont(ofSize: 10.5, weight: .regular)
        view.textContainerInset = NSSize(width: 13, height: 4)
        view.setAccessibilityLabel("Log")
        return scroll
    }
    func updateNSView(_ scroll: NSScrollView, context: Context) {
        guard let view = scroll.documentView as? NSTextView, view.string != text else { return }
        let atEnd = view.string.isEmpty || scroll.contentView.bounds.maxY >= view.frame.height - 30
        view.string = text
        view.textColor = Tone.log
        if atEnd { view.layoutManager?.ensureLayout(for: view.textContainer!); view.scrollToEndOfDocument(nil) }
    }
}

private struct AddServer: View {
    @ObservedObject var model: Model
    @StateObject private var one = Held(Host(name: ""))
    @StateObject private var wrong = Held("")
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 13) {
                Text("Add a server").font(.system(size: 17, weight: .semibold, design: .rounded))
                Text("It goes into ~/.ssh/config, so ssh and other apps know it too. Nothing connects yet.").font(.system(size: 12)).foregroundStyle(Tone.soft).fixedSize(horizontal: false, vertical: true)
                field("Address", "192.0.2.10 or web.example.com", $one.now.address)
                field("Name", "web", $one.now.name)
                field("User", "Only if it isn't yours", $one.now.user)
                field("Port", "22", $one.now.port)
                VStack(alignment: .leading, spacing: 4) {
                    Text("Key").font(.system(size: 12)).foregroundStyle(Tone.soft)
                    HStack {
                        Text(one.now.key.isEmpty ? "Your usual one" : (one.now.key as NSString).abbreviatingWithTildeInPath).font(.system(size: 12.5)).lineLimit(1).truncationMode(.middle)
                        Spacer()
                        Button("Choose") { choose() }.buttonStyle(Pill(small: true))
                    }
                }
                if !wrong.now.isEmpty { Text(wrong.now).font(.system(size: 12)).foregroundStyle(Tone.warn).fixedSize(horizontal: false, vertical: true) }
                HStack(spacing: 8) {
                    Spacer()
                    Button("Cancel") { model.isAdding = false }.buttonStyle(Pill()).keyboardShortcut(.cancelAction)
                    Button("Add") { add() }.buttonStyle(Pill(main: true)).keyboardShortcut(.defaultAction)
                }.padding(.top, 4)
            }.padding(18)
        }
    }
    private func field(_ name: String, _ hint: String, _ words: Binding<String>) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(name).font(.system(size: 12)).foregroundStyle(Tone.soft)
            TextField(name, text: words, prompt: Hint.text(hint)).textFieldStyle(.plain).font(.system(size: 13)).padding(.horizontal, 10).frame(height: 30)
                .background { RoundedRectangle(cornerRadius: 9, style: .continuous).fill(Tone.veil(0.07)) }.accessibilityLabel(name)
        }
    }
    private func add() {
        var host = one.now
        func trim(_ path: WritableKeyPath<Host, String>) { host[keyPath: path] = host[keyPath: path].trimmingCharacters(in: .whitespacesAndNewlines) }
        for path in [\Host.address, \Host.name, \Host.user, \Host.port] { trim(path) }
        if host.name.isEmpty { host.name = host.address.replacingOccurrences(of: ":", with: "-") }
        if let no = model.add(host) { wrong.now = no } else { model.isAdding = false; model.say("\(host.name) is in the list.") }
    }
    private func choose() {
        let panel = NSOpenPanel()
        (panel.showsHiddenFiles, panel.canChooseDirectories, panel.allowsMultipleSelection) = (true, false, false)
        panel.directoryURL = URL(fileURLWithPath: NSHomeDirectory() + "/.ssh")
        panel.prompt = "Use this key"
        if panel.runModal() == .OK, let file = panel.url { one.now.key = file.path }
    }
}
