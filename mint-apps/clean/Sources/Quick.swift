// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small panel under the notch: one question, one button.

import AppKit
import SwiftUI

@MainActor
final class Quick: ObservableObject {
    enum Kind: String { case quick, free, low, gone }
    let kind: Kind, name: String
    private(set) var bundle = ""
    @Published var size: Int64 = 0
    @Published var done = ""
    @Published var receipt: String?
    var close: () -> Void = {}
    var more: (Model.Page) -> Void = { _ in }
    var later: (Double) -> Void = { _ in }
    private let model: Model
    let clean = Cleaning(), apps = Uninstall()                   // (its own: the window's lists and ticks stay as they are)

    init(_ kind: Kind, name: String, model: Model) {
        (self.kind, self.name, self.model) = (kind, name, model)
        (clean.model, apps.model) = (model, model)
    }

    func start(bundle: String = "", then: @escaping @MainActor (Int64) -> Void = { _ in }) {
        self.bundle = bundle
        switch kind {
        case .quick:
            clean.look([.caches, .logs, .developer])
        case .free: model.eaters.fresh()
        case .low: model.room = Disk.room() ?? model.room
        case .gone: apps.review(gone: bundle, name: name) { self.size = $0; then($0) }
        }
    }
    func uninstall() {
        apps.go { [self] out in
            (done, receipt) = (model.note?.words ?? "", out.receipt.moved.isEmpty ? nil : out.receipt.id)
            later(12)
        }
    }
    /// Back, and how that went.
    func undo(_ id: String) {
        model.putBack(id) { [self] _ in
            (done, receipt) = (model.note?.words ?? "", nil)
            later(8)
        }
    }
}

struct QuickView: View {
    @ObservedObject var quick: Quick
    @ObservedObject var model: Model
    @ObservedObject var clean: Cleaning
    @ObservedObject var eaters: Eaters
    @ObservedObject var apps: Uninstall
    var sized: (CGSize) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            HStack(spacing: 11) {
                Badge(symbol: sign.0, tint: sign.1)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 14.5, weight: .semibold, design: .rounded)).lineLimit(4).fixedSize(horizontal: false, vertical: true)
                    if !words.isEmpty { Text(words).font(.system(size: 12)).foregroundStyle(Tone.soft).fixedSize(horizontal: false, vertical: true) }
                }
                Spacer(minLength: 6)
                if working { ProgressView().controlSize(.small) }
                Button { quick.close() } label: { Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(Tone.soft).frame(width: 22, height: 22).contentShape(Rectangle()) }.buttonStyle(.plain).accessibilityLabel("Close")
            }
            if quick.kind == .free, eaters.freed == nil, !eaters.idle.isEmpty { idle }
            HStack(spacing: 8) { Spacer(minLength: 0); buttons }
        }
        .padding(15).frame(width: 370).foregroundStyle(Tone.ink).tint(Tone.main).environment(\.colorScheme, .dark)
        .background { GeometryReader { room in Color.clear.onAppear { sized(room.size) }.onChange(of: room.size) { _, size in sized(size) } } }
        .onChange(of: clean.stage) { _, stage in if quick.kind == .quick, stage == .done { quick.later(clean.inTrash > 0 ? 20 : 6) } }
        .onChange(of: model.open) { if quick.kind == .quick, clean.stage == .done { clean.sync(); if clean.stage == .idle, quick.done.isEmpty { quick.close() } } }      // (put back or freed in the window)
        .onChange(of: eaters.freed) { _, freed in if quick.kind == .free, freed != nil { quick.later(6) } }
    }

    private var working: Bool {
        switch quick.kind {
        case .quick: clean.stage == .looking || clean.stage == .cleaning
        case .free: !eaters.going.isEmpty
        case .gone: apps.stage == .going
        case .low: false
        }
    }
    private var sign: (String, Color) {
        switch quick.kind { case .quick: ("bubbles.and.sparkles.fill", Tone.main); case .free: ("memorychip.fill", Tone.main); case .low: ("internaldrive.fill", Tone.warn); case .gone: ("shippingbox.fill", Tone.main) }
    }
    private var title: String {
        if quick.kind != .gone, !quick.done.isEmpty { return quick.done }
        switch quick.kind {
        case .quick:
            switch clean.stage {
            case .idle, .looking: return "Looking what can go"
            case .found: return clean.size > 0 ? "\(Say.bytes(clean.size)) can go" : clean.all > 0 ? "Nothing to clean right now" : "Nothing to clean"
            case .cleaning: return "Cleaning"
            case .done: return clean.title
            }
        case .free:
            if let freed = eaters.freed { return freed > 0 ? "\(Say.memory(freed)) came back" : "Nothing was quit" }
            return eaters.idle.isEmpty ? "Nothing to free up" : "\(Say.memory(eaters.size)) in apps you don't use"
        case .low: return "Only \(Say.bytes(model.room?.free ?? 0)) left on your disk"
        case .gone: return quick.done.isEmpty ? "\(quick.name) is gone. Its files are still here" : quick.done
        }
    }
    private var words: String {
        if !quick.done.isEmpty { return "" }
        switch quick.kind {
        case .quick:
            if clean.stage == .done { return clean.words }
            guard clean.stage == .found else { return "" }
            if clean.size > 0 { return "Caches, logs and downloads that come back by themselves. " + clean.how }
            return clean.all > 0 ? "\(Say.bytes(clean.all)) belongs to apps that are open, or needs a look first." : ""
        case .free:
            if eaters.freed != nil { return eaters.stayed.isEmpty ? "" : "\(eaters.stayed.joined(separator: ", ")) stayed open. Look if it asks something." }
            return "\(model.memory.words). " + (eaters.idle.isEmpty ? "No app was left unused for \(model.idle == 1 ? "an hour" : "\(Int(model.idle)) hours")." : "They quit as with ⌘Q, and ask if something isn't saved.")
        case .low: return "Mint Clean can show you what may go."
        case .gone: return quick.done.isEmpty ? "\(Say.bytes(quick.size)) of settings and data it kept." : ""
        }
    }
    @ViewBuilder private var buttons: some View {
        switch quick.kind {
        case _ where !quick.done.isEmpty:
            if let receipt = quick.receipt { Button("Put it back") { quick.undo(receipt) }.buttonStyle(Pill()).disabled(model.busy > 0) }
            Button("OK") { quick.close() }.buttonStyle(Pill())
        case .quick:
            if clean.stage == .found {
                Button("See all") { quick.more(.clean); if [.idle, .done].contains(model.clean.stage) { model.clean.look() } }.buttonStyle(Pill())
                if clean.size > 0 { Button(clean.forGood ? "Delete" : "Clean") { clean.go() }.buttonStyle(Pill(main: true)) }
            } else if clean.stage == .done, clean.inTrash > 0 {
                Button("Put it back") { quick.undo(clean.receipt) }.buttonStyle(Pill()).disabled(model.busy > 0)
                Button("Free the space now") { clean.free() }.buttonStyle(Pill(main: true)).disabled(model.busy > 0)
            } else if clean.stage == .done { Button("OK") { quick.close() }.buttonStyle(Pill()) }
        case .free:
            if eaters.freed == nil {
                Button("All apps") { quick.more(.memory) }.buttonStyle(Pill())
                if !eaters.idle.isEmpty { Button(eaters.idle.count == 1 ? "Quit it" : "Quit them") { eaters.quit(eaters.idle.filter { eaters.picked.contains($0.pid) }) }.buttonStyle(Pill(main: true)).disabled(eaters.size == 0 || working) }
            } else { Button("OK") { quick.close() }.buttonStyle(Pill()) }
        case .low:
            Button("Not now") { quick.close() }.buttonStyle(Pill())
            Button("See what can go") { quick.more(.clean); if [.idle, .done].contains(model.clean.stage) { model.clean.look() } }.buttonStyle(Pill(main: true))
        case .gone:
            Button("See them") { let plans = apps.plans; quick.more(.apps); if model.apps.stage == .list { model.apps.see(plans) } }.buttonStyle(Pill()).disabled(working)
            Button("Move to the Trash") { quick.uninstall() }.buttonStyle(Pill(main: true)).disabled(working)
        }
    }
    private var idle: some View {
        ScrollView {
            VStack(spacing: 0) { ForEach(eaters.idle) { one in
                HStack(spacing: 10) {
                    tick(one.name, eaters.picked.contains(one.pid)) { eaters.tick(one.pid) }
                    Icon(path: NSRunningApplication(processIdentifier: one.pid)?.bundleURL?.path ?? "/", size: 20)
                    Text(one.name).font(.system(size: 12.5)).lineLimit(1)
                    Spacer(minLength: 6)
                    Text(one.used.map { Say.ago($0) } ?? "").font(.system(size: 11.5)).foregroundStyle(Tone.soft)
                    Text(Say.memory(one.size)).font(.system(size: 12, design: .rounded)).monospacedDigit().frame(width: 62, alignment: .trailing)
                }.frame(height: 28)
            } }
        }.frame(height: CGFloat(min(6.5, Double(eaters.idle.count))) * 28)
    }
}
