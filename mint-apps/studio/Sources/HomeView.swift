// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What you see first: record, or drop something, or pick what you want done. Under it, what you made before.

import SwiftUI
import UniformTypeIdentifiers

/// One quick job. Each opens the same editor, at the right place, with the work already begun.
struct Quick: Identifiable {
    let id: String, symbol: String, title: String, note: String, takes: [UTType]

    /// Why it can't work with this. (Anything can be dropped on it.)
    func refuses(_ source: Source) -> String? {
        let kind: UTType = source.isPicture ? .image : source.kind == "sound" ? .audio : .movie
        if !takes.contains(kind) {
            let names = takes.map { $0 == .image ? "a picture" : $0 == .audio ? "a sound" : "a video" }
            return "“\(title)” needs \(names.joined(separator: " or ")), and “\(source.name)” is \(kind == .image ? "a picture" : kind == .audio ? "a sound" : "a video")."
        }
        if ["captions", "clean", "pauses", "sound"].contains(id), !source.sounds, source.kind != "sound" { return "There is no sound in “\(source.name)”." }
        return nil
    }
    static let all: [Quick] = [
        Quick(id: "cutout", symbol: "person.and.background.dotted", title: "Remove background", note: "Picture or video", takes: [.image, .movie]),
        Quick(id: "captions", symbol: "captions.bubble", title: "Add captions", note: "Video or sound", takes: [.movie, .audio]),
        Quick(id: "clean", symbol: "waveform.badge.minus", title: "Clean the sound", note: "Video or sound", takes: [.movie, .audio]),
        Quick(id: "pauses", symbol: "scissors", title: "Cut the pauses", note: "Video or sound", takes: [.movie, .audio]),
        Quick(id: "crop", symbol: "crop", title: "Crop", note: "Picture or video", takes: [.image, .movie]),
        Quick(id: "tall", symbol: "rectangle.portrait", title: "Make it tall", note: "For Reels and Shorts", takes: [.movie, .image]),
        Quick(id: "gif", symbol: "photo.stack", title: "Make a GIF", note: "From a video", takes: [.movie]),
        Quick(id: "hide", symbol: "eye.slash", title: "Hide something", note: "Picture or video", takes: [.image, .movie]),
        Quick(id: "frame", symbol: "photo.artframe", title: "Pretty screenshot", note: "Colour behind it", takes: [.image]),
        Quick(id: "sound", symbol: "music.note", title: "Take out the sound", note: "From a video", takes: [.movie]),
        Quick(id: "speed", symbol: "gauge.with.dots.needle.67percent", title: "Faster or slower", note: "A video", takes: [.movie]),
        Quick(id: "join", symbol: "rectangle.split.3x1", title: "Join videos", note: "One after the other", takes: [.movie, .image]),
    ]
}

struct HomeView: View {
    @ObservedObject var studio: Studio
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                HStack(alignment: .firstTextBaseline) {
                    Text("Mint Studio").font(.system(size: 22, weight: .semibold))
                    Spacer()
                    Button { studio.settings() } label: { Image(systemName: "gearshape") }.buttonStyle(Soften(kind: .plain)).help("Settings").accessibilityLabel("Settings")
                }
                HStack(spacing: 14) { Record(studio: studio); Drop(studio: studio) }.frame(height: 168)
                VStack(alignment: .leading, spacing: 12) {
                    Text("Quick jobs").font(.system(size: 14, weight: .semibold))
                    LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 10), count: 4), spacing: 10) { ForEach(Quick.all.filter { $0.id != "captions" || Hearing.can }) { Job(studio: studio, quick: $0) } }
                }
                if !studio.entries.isEmpty {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("Your projects").font(.system(size: 14, weight: .semibold))
                        LazyVGrid(columns: [GridItem(.adaptive(minimum: 196), spacing: 14)], spacing: 16) { ForEach(studio.entries) { Made(studio: studio, entry: $0) } }
                    }
                }
            }
            .padding(.horizontal, 34).padding(.top, 44).padding(.bottom, 34).frame(maxWidth: 1120).frame(maxWidth: .infinity)
        }
        .foregroundColor(Ink.text).background(Ink.ground)
        .onDrop(of: [.fileURL], isTargeted: nil) { Drops.files($0) { studio.open($0) } }
        .overlay(alignment: .bottom) { if let words = studio.trouble { Text(words).font(.system(size: 12, weight: .medium)).foregroundColor(Ink.text).padding(.horizontal, 16).padding(.vertical, 11).frame(maxWidth: 560).background(RoundedRectangle(cornerRadius: 13, style: .continuous).fill(Color(red: 0.22, green: 0.15, blue: 0.11))).padding(20).onTapGesture { studio.trouble = nil } } }
        .overlay { if studio.opening { ZStack { Color.black.opacity(0.35); ProgressView() } } }
    }

    struct Record: View {
        @ObservedObject var studio: Studio
        @StateObject private var over = Kept(false)
        var body: some View {
            HStack(spacing: 0) {
                Button { studio.record() } label: {
                    HStack(spacing: 18) {
                        ZStack { Circle().fill(Color.white.opacity(0.18)).frame(width: 66, height: 66); Circle().fill(Color(red: 1, green: 0.35, blue: 0.33)).frame(width: over.it ? 42 : 36, height: over.it ? 42 : 36) }
                        VStack(alignment: .leading, spacing: 4) {
                            Text("Record the screen").font(.system(size: 17, weight: .semibold))
                            Text("Zooms in where you click, with a\nsmooth pointer. Camera and voice too.").font(.system(size: 12)).opacity(0.85).fixedSize()
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, 24).frame(maxWidth: .infinity, maxHeight: .infinity).contentShape(Rectangle())
                }
                .buttonStyle(.plain).onHover { over.it = $0 }
                Button { studio.picture() } label: { VStack(spacing: 7) { Image(systemName: "camera.viewfinder").font(.system(size: 20)); Text("Picture").font(.system(size: 11.5, weight: .medium)) }.frame(width: 84).frame(maxHeight: .infinity).background(Color.black.opacity(0.14)).contentShape(Rectangle()) }
                    .buttonStyle(.plain).help("A picture of the screen, with a background")
            }
            .foregroundColor(.white)
            .background(Image(nsImage: Swatches.image("mint", large: true)).resizable())
            .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
        }
    }

    struct Drop: View {
        @ObservedObject var studio: Studio
        @StateObject private var over = Kept(false)
        var body: some View {
            Button { Pickers.files("A video, a picture or a sound") { studio.open($0) } } label: {
                VStack(spacing: 8) {
                    Image(systemName: "square.and.arrow.down.on.square").font(.system(size: 24, weight: .light)).foregroundColor(Ink.mint)
                    Text("Drop a video, picture or sound").font(.system(size: 14, weight: .medium))
                    Text("Or click to choose. Your file stays as it is.").font(.system(size: 11.5)).foregroundColor(Ink.soft)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Color.white.opacity(over.it ? 0.08 : 0.035)))
                .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Ink.mint.opacity(over.it ? 0.9 : 0.35), style: StrokeStyle(lineWidth: 1.5, dash: [7, 6])))
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .onDrop(of: [.fileURL], isTargeted: $over.it) { Drops.files($0) { studio.open($0) } }
        }
    }

    struct Job: View {
        @ObservedObject var studio: Studio
        let quick: Quick
        @StateObject private var over = Kept(false)
        @StateObject private var aimed = Kept(false)
        var body: some View {
            Button { Pickers.files(quick.title, quick.takes, many: quick.id == "join") { studio.open($0, for: quick.id) } } label: {
                HStack(spacing: 12) {
                    Image(systemName: quick.symbol).font(.system(size: 16, weight: .medium)).foregroundColor(Ink.mint).frame(width: 36, height: 36).background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Ink.mint.opacity(0.12)))
                    VStack(alignment: .leading, spacing: 2) { Text(quick.title).font(.system(size: 12.5, weight: .medium)); Text(quick.note).font(.system(size: 11)).foregroundColor(Ink.soft) }
                    Spacer(minLength: 0)
                }
                .padding(10).background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.white.opacity(over.it || aimed.it ? 0.1 : 0.045)))
                .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(aimed.it ? Ink.mint : .clear, lineWidth: 1.5)).contentShape(Rectangle())
            }
            .buttonStyle(.plain).onHover { over.it = $0 }
            .onDrop(of: [.fileURL], isTargeted: $aimed.it) { Drops.files($0) { studio.open($0, for: quick.id) } }
        }
    }

    struct Made: View {
        @ObservedObject var studio: Studio
        let entry: Works.Entry
        @StateObject private var over = Kept(false)
        var body: some View {
            Button { studio.open(project: entry.folder) } label: {
                VStack(alignment: .leading, spacing: 7) {
                    ZStack(alignment: .bottomTrailing) {
                        Rectangle().fill(Color.white.opacity(0.05))
                        if let image = studio.cover(entry) { Image(nsImage: image).resizable().aspectRatio(contentMode: .fit) } else { Image(systemName: entry.kind == "sound" ? "waveform" : "film").font(.system(size: 24)).foregroundColor(Ink.faint).frame(maxWidth: .infinity, maxHeight: .infinity) }
                        if entry.long > 0 { Text(Clock.words(entry.long)).font(.system(size: 10, weight: .semibold).monospacedDigit()).padding(.horizontal, 6).padding(.vertical, 2).background(Capsule().fill(Color.black.opacity(0.65))).padding(6) }
                    }
                    .frame(height: 116).clipShape(RoundedRectangle(cornerRadius: 12, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(over.it ? Ink.mint.opacity(0.8) : Ink.line, lineWidth: over.it ? 1.5 : 1))
                    Text(entry.name).font(.system(size: 12, weight: .medium)).lineLimit(1).truncationMode(.middle)
                    Text(entry.changed.formatted(.relative(presentation: .named))).font(.system(size: 10.5)).foregroundColor(Ink.soft)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain).onHover { over.it = $0 }
            .contextMenu {
                Button("Open") { studio.open(project: entry.folder) }
                Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([entry.folder]) }
                Divider()
                Button("Move to Trash") { studio.trash(entry) }
            }
        }
    }
}

enum Drops {
    static func files(_ given: [NSItemProvider], _ then: @escaping @MainActor ([URL]) -> Void) -> Bool {
        guard !given.isEmpty else { return false }
        Task {
            var out: [URL] = []
            for one in given {
                let url: URL? = await withCheckedContinuation { done in _ = one.loadObject(ofClass: URL.self) { url, _ in done.resume(returning: url) } }
                if let url, url.isFileURL { out.append(url) }
            }
            let urls = out
            if !urls.isEmpty { await then(urls) }
        }
        return true
    }
}
