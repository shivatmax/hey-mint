// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The pages of the window.

import AppKit
import Combine
import SwiftUI

struct Everything: View {
    @ObservedObject var model: Model
    @Environment(\.colorScheme) private var scheme
    var body: some View {
        HStack(spacing: 0) {
            Side(model: model).frame(width: 178)
            ZStack(alignment: .bottom) {
                Group {
                    switch model.page {
                    case .home: HomePage(model: model, clean: model.clean)
                    case .clean: CleanPage(model: model, clean: model.clean)
                    case .storage: StoragePage(model: model, storage: model.storage)
                    case .apps: AppsPage(model: model, apps: model.apps)
                    case .memory: MemoryPage(model: model, eaters: model.eaters)
                    case .trash: BackPage(model: model)
                    }
                }.padding(.horizontal, 26).padding(.top, 26).padding(.bottom, 20).frame(maxWidth: .infinity, maxHeight: .infinity)
                if let note = model.note { Toast(model: model, note: note).padding(.bottom, 22).transition(.opacity) }
            }
        }
        .background { Clouds(tint: Tone.cloud(model.page, first: true), second: Tone.cloud(model.page, first: false), isLight: scheme == .light) }
        .background(Color(nsColor: Tone.back))
        .foregroundStyle(Tone.ink).tint(Tone.main).id(model.theme)
        .ignoresSafeArea()
        .frame(minWidth: 820, minHeight: 560)
    }
}

private struct Side: View {
    @ObservedObject var model: Model
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text("Mint Clean").font(.system(size: 15, weight: .semibold, design: .rounded)).padding(.leading, 12).padding(.top, 52).padding(.bottom, 14)
            ForEach(Model.Page.allCases) { page in
                Button { model.page = page } label: {
                    HStack(spacing: 10) {
                        Image(systemName: page.symbol).font(.system(size: 13, weight: .semibold)).frame(width: 22).foregroundStyle(model.page == page ? Tone.of(page) : Tone.soft)
                        Text(page.title).font(.system(size: 13, weight: .medium)).foregroundStyle(model.page == page ? Tone.ink : Tone.soft)
                        Spacer(minLength: 0)
                    }.padding(.horizontal, 10).frame(height: 34).background { RoundedRectangle(cornerRadius: 11, style: .continuous).fill(Tone.veil(model.page == page ? 0.09 : 0)) }
                        .contentShape(RoundedRectangle(cornerRadius: 11))
                }.buttonStyle(.plain).accessibilityAddTraits(model.page == page ? .isSelected : [])
            }
            Spacer()
            if model.back > 1_000_000 {
                VStack(alignment: .leading, spacing: 2) {
                    Text(Say.bytes(model.back)).font(.system(size: 15, weight: .semibold, design: .rounded))
                    Text("given back so far").font(.system(size: 11.5)).foregroundStyle(Tone.soft)
                }.padding(.leading, 12).padding(.bottom, 20).accessibilityElement(children: .combine)
            }
        }.padding(.horizontal, 10).frame(maxHeight: .infinity).background(Tone.side)
    }
}

/// What just happened, and the way back.
private struct Toast: View {
    @ObservedObject var model: Model
    var note: Model.Note
    var body: some View {
        HStack(spacing: 12) {
            Text(note.words).font(.system(size: 13)).lineLimit(2)
            if let receipt = note.receipt { Button("Put it back") { model.note = nil; model.putBack(receipt) }.buttonStyle(Pill()) }
            Button { model.note = nil } label: { Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(Tone.soft).frame(width: 22, height: 22).contentShape(Rectangle()) }
                .buttonStyle(.plain).accessibilityLabel("Close")
        }.padding(.leading, 18).padding(.trailing, 10).padding(.vertical, 8)
            .background { Capsule().fill(Tone.lift).shadow(color: .black.opacity(0.22), radius: 14, y: 5) }.padding(.horizontal, 20)
    }
}

/// macOS keeps parts of the disk to itself until the user lets Mint in. Everything else works without it.
struct Access: View {
    @ObservedObject var model: Model
    var body: some View {
        if !model.seesAll {
            HStack(spacing: 12) {
                Badge(symbol: "eye.slash.fill", tint: Tone.warn, size: 30)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Mint sees only a part of your Mac").font(.system(size: 12.5, weight: .medium))
                    Text("Switch on Hey Mint under Full Disk Access, then start Mint again. Without it, what some apps keep is left out.").font(.system(size: 11.5)).foregroundStyle(Tone.soft).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 8)
                Button("Show me where") { model.openAccess() }.buttonStyle(Pill())
            }.card(12)
        }
    }
}

// --- your Mac

private struct HomePage: View {
    @ObservedObject var model: Model
    @ObservedObject var clean: Cleaning
    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Spacer(minLength: 0)
            HStack(spacing: 30) {
                ZStack {
                    Ring(part: used, wide: 17)
                    VStack(spacing: 2) {
                        Text(Say.bytes(model.room?.free ?? 0)).font(.system(size: 30, weight: .semibold, design: .rounded)).minimumScaleFactor(0.6).lineLimit(1)
                        Text("free of \(Say.bytes(model.room?.all ?? 0))").font(.system(size: 12)).foregroundStyle(Tone.soft)
                    }.padding(34)
                }.frame(width: 210, height: 210).accessibilityElement(children: .combine)
                VStack(alignment: .leading, spacing: 12) {
                    Text(title).font(.system(size: 25, weight: .semibold, design: .rounded)).fixedSize(horizontal: false, vertical: true)
                    Text("Mint Clean looks for copies and leftovers your Mac can do without. You see everything first, and it goes to the Trash.")
                        .font(.system(size: 13)).foregroundStyle(Tone.soft).fixedSize(horizontal: false, vertical: true)
                    Button("See what can go") { model.page = .clean; if clean.stage != .found { clean.look() } }.buttonStyle(Pill(main: true)).padding(.top, 4)
                }
                Spacer(minLength: 0)
            }.padding(.horizontal, 6)
            Spacer(minLength: 0)
            Access(model: model)
            HStack(spacing: 14) {
                Way(symbol: "memorychip.fill", tint: Tone.second, title: "Memory", words: model.memory.words) { model.page = .memory }
                Way(symbol: "internaldrive.fill", tint: Tone.main, title: "Storage", words: "What fills the disk") { model.page = .storage }
                Way(symbol: "square.grid.2x2.fill", tint: Tone.main, title: "Apps", words: "Uninstall all of it") { model.page = .apps }
            }
        }
    }
    private var used: Double { model.room.map { 1 - Double($0.free) / Double($0.all) } ?? 0 }
    private var title: String { used > 0.95 ? "Your disk is nearly full" : used > 0.85 ? "It's getting tight" : "There is room" }
}
private struct Way: View {
    var symbol: String, tint: Color, title: String, words: String, go: () -> Void
    @StateObject private var over = Held(false)
    var body: some View {
        Button(action: go) {
            HStack(spacing: 11) {
                Badge(symbol: symbol, tint: tint)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 13, weight: .semibold))
                    Text(words).font(.system(size: 11.5)).foregroundStyle(Tone.soft).lineLimit(1).minimumScaleFactor(0.85)
                }
                Spacer(minLength: 0)
            }.card(13).overlay { RoundedRectangle(cornerRadius: 18, style: .continuous).fill(Tone.veil(over.now ? 0.04 : 0)) }.contentShape(Rectangle())
        }.buttonStyle(.plain).onHover { over.now = $0 }
    }
}

// --- clean up

private struct CleanPage: View {
    @ObservedObject var model: Model
    @ObservedObject var clean: Cleaning
    var body: some View {
        switch clean.stage {
        case .idle:
            Hero(symbol: "bubbles.and.sparkles.fill", tint: Tone.main, title: "Clean up", words: "Caches, logs, old installers and developer downloads. Your own files stay where they are.") {
                Button("See what can go") { clean.look() }.buttonStyle(Pill(main: true))
            }
        case .looking:
            Hero(symbol: "bubbles.and.sparkles.fill", tint: Tone.main, title: "Looking", words: clean.now.isEmpty ? "One moment" : clean.now, busy: true) { Button("Stop") { clean.stop() }.buttonStyle(Pill()) }
        case .cleaning:
            Hero(symbol: "bubbles.and.sparkles.fill", tint: Tone.main, title: "Cleaning", words: clean.part < 1 ? "\(Int(clean.part * 100)) %" : "Almost done", busy: true) { EmptyView() }
        case .done: Done(model: model, clean: clean)
        case .found:
            if clean.heaps.isEmpty {
                VStack(spacing: 14) {
                    Hero(symbol: "checkmark", tint: Tone.good, title: "Nothing to clean", words: model.seesAll ? "Your Mac is tidy." : "What Mint can see is tidy.") { Button("Look again") { clean.look() }.buttonStyle(Pill()) }
                    Access(model: model)
                }
            } else { found }
        }
    }
    private var found: some View {
        VStack(alignment: .leading, spacing: 14) {
            Head(title: "\(Say.bytes(clean.all)) could go", words: "Ticked is what comes back by itself. Look through the rest.") { Button("Look again") { clean.look() }.buttonStyle(Pill()) }
            ScrollView {
                LazyVStack(spacing: 10) { ForEach(clean.heaps) { Pile(clean: clean, heap: $0) } }.padding(.bottom, 8)
            }.scrollIndicators(.automatic)
            Access(model: model)
            HStack {
                Text(clean.how).font(.system(size: 12)).foregroundStyle(Tone.soft)
                Spacer()
                Button(clean.chosen.isEmpty ? "Nothing ticked" : clean.forGood ? "Delete \(Say.bytes(clean.size))" : "Clean \(Say.bytes(clean.size))") { clean.go() }.buttonStyle(Pill(main: true)).disabled(clean.chosen.isEmpty)
            }
        }
    }
}

private struct Pile: View {
    @ObservedObject var clean: Cleaning
    var heap: Heap
    private var isOpen: Bool { clean.open.contains(heap.id) }
    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 12) {
                tick(heap.title, heap.items.allSatisfy { clean.picked.contains($0.id) }, part: heap.items.contains { clean.picked.contains($0.id) }) { clean.tick(heap) }
                Button { withAnimation(.easeOut(duration: 0.18)) { if isOpen { clean.open.remove(heap.id) } else { clean.open.insert(heap.id) } } } label: {
                    HStack(spacing: 12) {
                        Badge(symbol: heap.symbol, tint: Tone.main)
                        VStack(alignment: .leading, spacing: 2) {
                            Text(heap.title).font(.system(size: 13.5, weight: .semibold))
                            Text(heap.words).font(.system(size: 12)).foregroundStyle(Tone.soft).lineLimit(1)
                        }
                        Spacer(minLength: 8)
                        VStack(alignment: .trailing, spacing: 2) {
                            Text(Say.bytes(heap.size)).font(.system(size: 13.5, weight: .semibold, design: .rounded)).monospacedDigit()
                            Text(part).font(.system(size: 11.5)).foregroundStyle(Tone.soft)
                        }
                        Image(systemName: "chevron.right").font(.system(size: 11, weight: .bold)).foregroundStyle(Tone.soft).rotationEffect(.degrees(isOpen ? 90 : 0))
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain).accessibilityHint(isOpen ? "Closes the list" : "Shows what is in it")
            }
            if isOpen { VStack(spacing: 0) { ForEach(heap.items) { Line(clean: clean, item: $0) } }.padding(.top, 10).padding(.leading, 30) }
        }.card(14)
    }
    private var part: String {
        let size = heap.items.filter { clean.picked.contains($0.id) }.reduce(0) { $0 + $1.size }
        return size == 0 ? "none ticked" : size == heap.size ? "all of it" : "\(Say.bytes(size)) ticked"
    }
}
private struct Line: View {
    @ObservedObject var clean: Cleaning
    var item: Item
    var body: some View {
        HStack(spacing: 11) {
            tick(item.title, clean.picked.contains(item.id)) { clean.tick(item.id) }
            Text(item.title).font(.system(size: 12.5)).lineLimit(1).truncationMode(.middle)
            if !item.note.isEmpty { Text(item.note).font(.system(size: 11.5)).foregroundStyle(Tone.soft).lineLimit(1) }
            Spacer(minLength: 8)
            Text(Say.bytes(item.size)).font(.system(size: 12, design: .rounded)).monospacedDigit().foregroundStyle(Tone.soft)
            Reveal(paths: item.paths)
        }.frame(height: 30)
    }
}
struct Reveal: View {
    var paths: [String]
    var body: some View {
        Button { NSWorkspace.shared.activateFileViewerSelecting(paths.prefix(20).map { URL(fileURLWithPath: $0) }) } label: {
            Image(systemName: "magnifyingglass").font(.system(size: 11, weight: .semibold)).foregroundStyle(Tone.soft).frame(width: 24, height: 24).contentShape(Rectangle())
        }.buttonStyle(.plain).help("Show in Finder").accessibilityLabel("Show in Finder")
    }
}

private struct Done: View {
    @ObservedObject var model: Model
    @ObservedObject var clean: Cleaning
    var body: some View {
        Hero(symbol: "checkmark", tint: Tone.good, title: clean.title, words: clean.words) {
            if clean.inTrash > 0 {
                Button("Free the space now") { clean.free() }.buttonStyle(Pill(main: true)).disabled(model.busy > 0)
                Button("Put it back") { clean.undo() }.buttonStyle(Pill()).disabled(model.busy > 0)
                Button("Look again") { clean.look() }.buttonStyle(Pill())
            } else {
                if clean.helped { Button("Open the Trash") { DispatchQueue.global().async { Finder.showTrash() } }.buttonStyle(Pill(main: true)) }
                Button("Look again") { clean.look() }.buttonStyle(Pill())
            }
        }
    }
}
extension Cleaning {
    var title: String { inTrash > 0 ? "\(Say.bytes(inTrash)) is in the Trash" : gone > 0 ? "\(Say.bytes(gone)) is free again" : helped ? "It is still in the Trash" : "Nothing was moved" }
    var words: String {
        if helped { return "macOS kept some of it in the Trash. Empty the Trash to get the rest." }
        var all: [String] = []
        if inTrash > 0, gone > 0 { all.append("\(Say.bytes(gone)) was deleted at once.") }
        if inTrash > 0 { all.append("The space comes back when you free it. Only this is deleted, and then it can't be put back.") } else if gone > 0 { all.append("Apps make new caches as they need them.") }
        if left > 0 { all.append("\(Say.files(left)) stayed: \(why.isEmpty ? "macOS or an app holds on to \(left == 1 ? "it" : "them")" : Say.inside(why)).") }
        if let one = opened.first { all.append(opened.count == 1 ? "\(one) was opened meanwhile, so its cache stayed." : "\(opened.count) apps were opened meanwhile, so their caches stayed.") }
        return all.joined(separator: " ")
    }
}

// --- storage

private struct StoragePage: View {
    @ObservedObject var model: Model
    @ObservedObject var storage: Storage
    @StateObject private var asking = Held<Storage.Row?>(nil)
    @StateObject private var sure = Held(false)
    var body: some View {
        switch storage.stage {
        case .idle:
            Hero(symbol: "internaldrive.fill", tint: Tone.second, title: "What fills the disk?", words: "Every folder by its size, your biggest files, and files that are there twice.") {
                Button("Look through my files") { storage.look(model.home) }.buttonStyle(Pill(main: true))
                Button("Choose a folder") { choose() }.buttonStyle(Pill())
            }
        case .looking:
            Hero(symbol: "internaldrive.fill", tint: Tone.second, title: Say.bytes(storage.total), words: storage.now.isEmpty ? "One moment" : Say.place(storage.now + "/x", home: model.home), busy: true) { Button("Stop") { storage.stop() }.buttonStyle(Pill()) }
        case .done:
            VStack(alignment: .leading, spacing: 14) {
                Head(title: Say.bytes(storage.total), words: storage.unseen > 0 ? "\(storage.unseen == 1 ? "1 folder is" : "\(storage.unseen) folders are") closed to Mint and not counted." : "in \(storage.root == model.home ? "your home folder" : (storage.root as NSString).lastPathComponent)") {
                    Choose(all: Storage.Tab.allCases.map { ($0, $0.rawValue) }, now: $storage.tab)
                    Button("Another folder") { choose() }.buttonStyle(Pill())
                }
                switch storage.tab {
                case .folders: folders
                case .big: big
                case .twins: twins
                }
            }
            .confirmationDialog("Move “\(asking.now?.name ?? "")” to the Trash?", isPresented: Binding(get: { asking.now != nil }, set: { if !$0 { asking.now = nil } }), presenting: asking.now) { row in
                Button("Move to the Trash") { storage.remove([Load(path: row.path, size: row.size)]) }
                Button("Cancel", role: .cancel) {}
            } message: { row in Text("\(Say.bytes(row.size)). You can put it back.") }
            .confirmationDialog("Move \(Say.files(storage.picked.count)) to the Trash?", isPresented: $sure.now) {
                Button("Move to the Trash") { storage.removePicked() }
                Button("Cancel", role: .cancel) {}
            } message: { Text("\(Say.bytes(storage.pickedSize)). You can put them back.") }
        }
    }
    private func choose() {
        let panel = NSOpenPanel()
        (panel.canChooseDirectories, panel.canChooseFiles, panel.prompt) = (true, false, "Look here")
        guard let window = NSApp.keyWindow else { return }
        panel.beginSheetModal(for: window) { answer in if answer == .OK, let url = panel.url { storage.look(url.path) } }
    }

    private var folders: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 4) {
                ForEach(Array(storage.trail.enumerated()), id: \.element.path) { n, step in
                    if n > 0 { Image(systemName: "chevron.right").font(.system(size: 9, weight: .bold)).foregroundStyle(Tone.soft).accessibilityHidden(true) }
                    Button(step.name) { storage.open(step.path) }.buttonStyle(.plain).font(.system(size: 12.5, weight: .medium)).foregroundStyle(step.path == storage.folder ? Tone.ink : Tone.soft).lineLimit(1)
                }
                Spacer(minLength: 0)
                if storage.filling { ProgressView().controlSize(.small) }
            }.frame(height: 22)
            ScrollView {
                LazyVStack(spacing: 2) {
                    ForEach(storage.rows) { row in
                        FileRow(path: row.path, name: row.name, words: "", size: row.size, part: Double(row.size) / Double(max(1, storage.rows.first?.size ?? 1)),
                                into: row.isFolder ? { storage.open(row.path) } : nil, trash: model.bin.rules.why(row.path) == nil ? { asking.now = row } : nil)
                    }
                }.padding(.bottom, 8)
            }
        }
    }
    private var big: some View {
        VStack(spacing: 10) {
            if storage.big.isEmpty { empty("No file over 100 MB.") }
            ScrollView {
                LazyVStack(spacing: 2) {
                    ForEach(storage.big) { file in
                        let why = model.bin.rules.why(file.path)
                        HStack(spacing: 10) {
                            if why == nil { tick(file.name, storage.picked.contains(file.path)) { storage.tick(file.path) } } else { Image(systemName: "lock.fill").font(.system(size: 10)).foregroundStyle(Tone.soft).frame(width: 18).help(why ?? "").accessibilityLabel(why ?? "") }
                            FileRow(path: file.path, name: file.name, words: Say.place(file.path, home: model.home) + (file.date.map { ", used " + Say.ago($0) } ?? ""), size: file.size, part: Double(file.size) / Double(max(1, storage.big.first?.size ?? 1)))
                        }
                    }
                }.padding(.bottom, 8)
            }
            bottom
        }
    }
    @ViewBuilder private var twins: some View {
        if storage.comparing || !storage.didCompare {
            Hero(symbol: "doc.on.doc.fill", tint: Tone.second, title: "Comparing", words: "\(Int(storage.compared * 100)) %. Files count as the same only if every byte is.", busy: true) { EmptyView() }
        } else if storage.twins.isEmpty { empty("No file over 1 MB is there twice.") } else {
            VStack(spacing: 10) {
                HStack {
                    Text("\(Say.bytes(storage.twins.reduce(0) { $0 + $1.extra })) in extra copies" + (storage.moreTwins ? ", the 200 biggest" : "") + ". The oldest comes first; one always stays.").font(.system(size: 12.5)).foregroundStyle(Tone.soft)
                    Spacer()
                    Button("Tick all but the oldest") { storage.pickExtras() }.buttonStyle(Pill())
                }
                ScrollView {
                    LazyVStack(spacing: 10) {
                        ForEach(storage.twins) { twin in
                            VStack(spacing: 4) {
                                ForEach(twin.files, id: \.self) { path in
                                    HStack(spacing: 10) {
                                        tick((path as NSString).lastPathComponent, storage.picked.contains(path)) { storage.tick(path) }.disabled(!storage.mayPick(path) || model.bin.rules.why(path) != nil).opacity(storage.mayPick(path) ? 1 : 0.35)
                                        FileRow(path: path, name: (path as NSString).lastPathComponent, words: Say.place(path, home: model.home), size: twin.size, part: nil)
                                    }
                                }
                            }.card(8)
                        }
                    }.padding(.bottom, 8)
                }
                bottom
            }
        }
    }
    private var bottom: some View {
        HStack {
            Spacer()
            Button(storage.picked.isEmpty ? "Nothing ticked" : "Move \(Say.bytes(storage.pickedSize)) to the Trash") { sure.now = true }.buttonStyle(Pill(main: true)).disabled(storage.picked.isEmpty)
        }
    }
    private func empty(_ words: String) -> some View { Text(words).font(.system(size: 13)).foregroundStyle(Tone.soft).frame(maxWidth: .infinity, maxHeight: .infinity) }
}

private struct FileRow: View {
    var path: String, name: String, words: String, size: Int64, part: Double?
    var into: (() -> Void)?, trash: (() -> Void)?
    @StateObject private var over = Held(false)
    var body: some View {
        HStack(spacing: 11) {
            Icon(path: path)
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    if let into { Button(name, action: into).buttonStyle(.plain).font(.system(size: 12.5, weight: .medium)).lineLimit(1).truncationMode(.middle) } else { Text(name).font(.system(size: 12.5, weight: .medium)).lineLimit(1).truncationMode(.middle) }
                    if into != nil { Image(systemName: "chevron.right").font(.system(size: 9, weight: .bold)).foregroundStyle(Tone.soft) }
                }
                if !words.isEmpty { Text(words).font(.system(size: 11.5)).foregroundStyle(Tone.soft).lineLimit(1).truncationMode(.head) }
                if let part, words.isEmpty { Bar(part: part, tint: Tone.second) }
            }
            Spacer(minLength: 8)
            Text(Say.bytes(size)).font(.system(size: 12.5, weight: .medium, design: .rounded)).monospacedDigit().frame(minWidth: 70, alignment: .trailing)
            Reveal(paths: [path])
            if let trash {
                Button(action: trash) { Image(systemName: "trash").font(.system(size: 11, weight: .semibold)).foregroundStyle(Tone.soft).frame(width: 24, height: 24).contentShape(Rectangle()) }
                    .buttonStyle(.plain).help("Move to the Trash").accessibilityLabel("Move \(name) to the Trash")
            } else if into != nil || part != nil && words.isEmpty { Color.clear.frame(width: 24, height: 24) }
        }
        .padding(.horizontal, 8).frame(height: 42).background { RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Tone.veil(over.now ? 0.05 : 0)) }
        .contentShape(Rectangle()).onHover { over.now = $0 }.onTapGesture { into?() }
    }
}

// --- apps

private struct AppsPage: View {
    @ObservedObject var model: Model
    @ObservedObject var apps: Uninstall
    var body: some View {
        switch apps.stage {
        case .reading: Hero(symbol: "square.grid.2x2.fill", tint: Tone.main, title: "Looking", words: "What belongs to it", busy: true) { EmptyView() }
        case .going: Hero(symbol: "square.grid.2x2.fill", tint: Tone.main, title: "Taking it away", words: "An app that is open is asked to quit first. If your Mac's administrator put it there, macOS asks for the password.", busy: true) { EmptyView() }
        case .review: Review(apps: apps)
        case .list:
            VStack(alignment: .leading, spacing: 14) {
                Head(title: apps.tab == .apps ? apps.all.isEmpty ? "Apps" : "\(apps.all.count) apps" : "Left behind", words: apps.tab == .apps ? "Tick what you don't need. Its files go with it." : "Files of apps that aren't here any more, as far as Mint can tell.") {
                    Choose(all: Uninstall.Tab.allCases.map { ($0, $0.rawValue) }, now: $apps.tab)
                }
                if apps.tab == .apps { list } else { ghosts }
            }
        }
    }
    private var list: some View {
        VStack(spacing: 10) {
            HStack(spacing: 10) {
                HStack(spacing: 7) {
                    Image(systemName: "magnifyingglass").font(.system(size: 11, weight: .semibold)).foregroundStyle(Tone.soft)
                    TextField("Find an app", text: $apps.search).textFieldStyle(.plain).font(.system(size: 13))
                }.padding(.horizontal, 12).frame(height: 30).background { Capsule().fill(Tone.veil(0.07)) }
                Menu { ForEach(Uninstall.Order.allCases, id: \.self) { order in Button(order.rawValue) { apps.order = order } } } label: { Text(apps.order.rawValue).font(.system(size: 12.5)) }.fixedSize().accessibilityLabel("Sorted by \(apps.order.rawValue)")
            }
            ScrollView {
                LazyVStack(spacing: 2) {
                    ForEach(apps.shown) { app in
                        HStack(spacing: 12) {
                            tick(app.name, apps.picked.contains(app.path)) { apps.tick(app.path) }
                            Icon(path: app.path, size: 30)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(app.name).font(.system(size: 13, weight: .medium)).lineLimit(1)
                                Text(app.used.map { "Opened " + Say.ago($0) } ?? "Not opened, as far as macOS knows").font(.system(size: 11.5)).foregroundStyle(Tone.soft)
                            }
                            Spacer()
                            Text(app.size > 0 ? Say.bytes(app.size) : "").font(.system(size: 12.5, weight: .medium, design: .rounded)).monospacedDigit()
                        }.padding(.horizontal, 8).frame(height: 46).contentShape(Rectangle()).onTapGesture { apps.tick(app.path) }
                    }
                }.padding(.bottom, 8)
            }
            HStack {
                Spacer()
                Button(apps.picked.isEmpty ? "Nothing ticked" : apps.picked.count == 1 ? "Uninstall 1 app" : "Uninstall \(apps.picked.count) apps") { apps.review() }.buttonStyle(Pill(main: true)).disabled(apps.picked.isEmpty)
            }
        }
    }
    @ViewBuilder private var ghosts: some View {
        if let all = apps.ghosts {
            if all.isEmpty { Text("Nothing was left behind.").font(.system(size: 13)).foregroundStyle(Tone.soft).frame(maxWidth: .infinity, maxHeight: .infinity) }
            ScrollView {
                LazyVStack(spacing: 2) {
                    ForEach(all) { ghost in
                        HStack(spacing: 12) {
                            Badge(symbol: "questionmark.app.dashed", tint: Tone.main, size: 30)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(ghost.name).font(.system(size: 13, weight: .medium)).lineLimit(1)
                                Text(ghost.bundle).font(.system(size: 11.5)).foregroundStyle(Tone.soft).lineLimit(1)
                            }
                            Spacer()
                            Text(Say.bytes(ghost.size)).font(.system(size: 12.5, weight: .medium, design: .rounded)).monospacedDigit()
                            Button("Look") { apps.review([ghost]) }.buttonStyle(Pill()).accessibilityLabel("Look at what \(ghost.name) left")
                        }.padding(.horizontal, 8).frame(height: 46)
                    }
                }.padding(.bottom, 8)
            }
        } else { ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity) }
    }
}

private struct Review: View {
    @ObservedObject var apps: Uninstall
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            Head(title: apps.plans.count == 1 ? apps.plans[0].name : "\(apps.plans.count) apps", words: "Everything ticked goes to the Trash. Untick what you want to keep, such as your data in it.") { EmptyView() }
            ScrollView {
                LazyVStack(spacing: 10) {
                    ForEach(apps.plans) { plan in
                        VStack(spacing: 0) {
                            if let app = plan.app { row(app.path, app.name, "The app", app.size) }
                            ForEach(plan.traces) { trace in row(trace.path, (trace.path as NSString).lastPathComponent, trace.kind, trace.size) }
                            if plan.traces.isEmpty { Text(plan.app == nil ? "Nothing is left of it." : "It keeps nothing else, as far as Mint can see.").font(.system(size: 12)).foregroundStyle(Tone.soft).frame(maxWidth: .infinity, alignment: .leading).padding(8) }
                        }.card(8)
                    }
                }.padding(.bottom, 8)
            }
            HStack(spacing: 10) {
                Spacer()
                Button("Cancel") { apps.cancel() }.buttonStyle(Pill())
                Button(apps.ticked.isEmpty ? "Nothing ticked" : "Move \(Say.bytes(apps.size)) to the Trash") { apps.go() }.buttonStyle(Pill(main: true)).disabled(apps.ticked.isEmpty)
            }
        }
    }
    private func row(_ path: String, _ name: String, _ kind: String, _ size: Int64) -> some View {
        HStack(spacing: 11) {
            tick(name, apps.ticked.contains(path)) { apps.tickFile(path) }
            Icon(path: path, size: 24)
            VStack(alignment: .leading, spacing: 1) {
                Text(name).font(.system(size: 12.5, weight: .medium)).lineLimit(1).truncationMode(.middle)
                Text(kind + " · " + Say.place(path)).font(.system(size: 11.5)).foregroundStyle(Tone.soft).lineLimit(1).truncationMode(.middle)
            }
            Spacer(minLength: 8)
            Text(Say.bytes(size)).font(.system(size: 12, design: .rounded)).monospacedDigit().foregroundStyle(Tone.soft)
            Reveal(paths: [path])
        }.padding(.horizontal, 6).frame(height: 40)
    }
}

// --- memory

private struct MemoryPage: View {
    @ObservedObject var model: Model
    @ObservedObject var eaters: Eaters
    private let clock = Timer.publish(every: 3, on: .main, in: .common).autoconnect()
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 22) {
                ZStack {
                    Ring(part: model.memory.part, wide: 11)
                    Text("\(Int(model.memory.part * 100)) %").font(.system(size: 21, weight: .semibold, design: .rounded)).monospacedDigit()
                }.frame(width: 112, height: 112).accessibilityElement(children: .combine)
                VStack(alignment: .leading, spacing: 5) {
                    Text(model.memory.words).font(.system(size: 22, weight: .semibold, design: .rounded))
                    Text("\(Say.memory(model.memory.used)) of \(Say.memory(model.memory.all)) in use" + (model.memory.swap > 1_000_000 ? ", \(Say.memory(model.memory.swap)) more on the disk" : "")).font(.system(size: 13)).foregroundStyle(Tone.soft)
                    Text("\(Say.memory(model.memory.files)) holds files that were just used. macOS gives that away when it is needed.").font(.system(size: 12)).foregroundStyle(Tone.soft).fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            if !eaters.idle.isEmpty { offer }
            ScrollView {
                LazyVStack(spacing: 2) { ForEach(eaters.all.prefix(40)) { EaterRow(eaters: eaters, one: $0) } }.padding(.bottom, 8)
            }
            Button("What starts with your Mac") { if let url = URL(string: "x-apple.systempreferences:com.apple.LoginItems-Settings.extension") { NSWorkspace.shared.open(url) } }.buttonStyle(Pill())
        }
        .onAppear { eaters.look() }
        .onReceive(clock) { _ in if NSApp.isActive { model.look() } }
    }
    private var offer: some View {
        let count = eaters.idle.count, size = eaters.idle.reduce(0) { $0 + $1.size }
        return HStack(spacing: 12) {
            Badge(symbol: "moon.zzz.fill", tint: Tone.main, size: 30)
            Text(count == 1 ? "\(eaters.idle[0].name) wasn't used for a while and holds \(Say.memory(size))." : "\(count) apps weren't used for a while. They hold \(Say.memory(size)).").font(.system(size: 13)).lineLimit(2)
            Spacer(minLength: 8)
            Button(count == 1 ? "Quit it" : "Quit them") { eaters.quit(eaters.idle) }.buttonStyle(Pill(main: true)).disabled(!eaters.going.isEmpty)
        }.card(12)
    }
}
private struct EaterRow: View {
    @ObservedObject var eaters: Eaters
    var one: Eater
    var body: some View {
        HStack(spacing: 11) {
            Icon(path: NSRunningApplication(processIdentifier: one.pid)?.bundleURL?.path ?? "/", size: 26)
            VStack(alignment: .leading, spacing: 4) {
                Text(one.name).font(.system(size: 12.5, weight: .medium)).lineLimit(1)
                Bar(part: Double(one.size) / Double(max(1, eaters.all.first?.size ?? 1)), tint: Tone.main)
            }
            Spacer(minLength: 8)
            Text(state).font(.system(size: 11.5)).foregroundStyle(Tone.soft).frame(width: 118, alignment: .trailing).lineLimit(1)
            Text(Say.memory(one.size)).font(.system(size: 12.5, weight: .medium, design: .rounded)).monospacedDigit().frame(width: 72, alignment: .trailing)
            if eaters.going.contains(one.pid) { ProgressView().controlSize(.small).frame(width: 84) } else if one.mayQuit {
                Menu("Quit") { Button("Quit") { eaters.quit([one]) }; Button("Quit and open again") { eaters.again(one) } } primaryAction: { eaters.quit([one]) }.frame(width: 84).accessibilityLabel("Quit \(one.name)")
            } else { Color.clear.frame(width: 84, height: 1) }
        }.padding(.horizontal, 8).frame(height: 42)
    }
    private var state: String { one.front ? "in front" : one.sounds ? "plays or listens" : one.used.map { Say.ago($0) } ?? "" }
}

// --- put back

/// All that Mint Clean moved to the Trash and that is still there, also from days ago.
private struct BackPage: View {
    @ObservedObject var model: Model
    @StateObject private var sure = Held<[Receipt]>([])
    var body: some View {
        if model.open.isEmpty {
            Hero(symbol: "arrow.uturn.backward", tint: Tone.main, title: "Nothing to put back", words: "What Mint Clean moves to the Trash is listed here until the Trash is emptied.") { EmptyView() }
        } else {
            VStack(alignment: .leading, spacing: 14) {
                Head(title: "\(Say.bytes(model.open.reduce(0) { $0 + $1.size })) in the Trash", words: "What Mint Clean put there. Everything else in the Trash stays as it is.") {
                    Button("Free the space") { sure.now = model.open }.buttonStyle(Pill(main: true)).disabled(model.busy > 0)
                }
                ScrollView { LazyVStack(spacing: 8) { ForEach(model.open) { row($0) } }.padding(.bottom, 8) }
            }
            .confirmationDialog("Delete \(Say.bytes(sure.now.reduce(0) { $0 + $1.size })) for good?", isPresented: Binding(get: { !sure.now.isEmpty }, set: { if !$0 { sure.now = [] } }), presenting: sure.now) { some in
                Button("Delete", role: .destructive) { model.freeAll(some) }
                Button("Cancel", role: .cancel) {}
            } message: { _ in Text("It can't be put back after that.") }
        }
    }
    private func row(_ receipt: Receipt) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(receipt.title).font(.system(size: 13, weight: .medium)).lineLimit(1).truncationMode(.middle)
                Text("\(Say.files(receipt.moved.count)), \(Say.ago(receipt.when))").font(.system(size: 11.5)).foregroundStyle(Tone.soft)
            }
            Spacer(minLength: 8)
            Text(Say.bytes(receipt.size)).font(.system(size: 12.5, weight: .medium, design: .rounded)).monospacedDigit()
            Button("Put it back") { model.putBack(receipt.id) }.buttonStyle(Pill()).disabled(model.busy > 0).accessibilityLabel("Put \(receipt.title) back")
            Button { sure.now = [receipt] } label: { Image(systemName: "trash").font(.system(size: 11, weight: .semibold)).foregroundStyle(Tone.soft).frame(width: 24, height: 24).contentShape(Rectangle()) }
                .buttonStyle(.plain).disabled(model.busy > 0).help("Delete for good").accessibilityLabel("Delete \(receipt.title) for good")
        }.card(12)
    }
}
