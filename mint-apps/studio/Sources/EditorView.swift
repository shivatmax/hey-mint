// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The window with a project open: the picture, the timeline under it, one panel on the right, and Save.

import SwiftUI

struct EditorView: View {
    @ObservedObject var editor: Editor
    @ObservedObject var studio: Studio
    let stage: Stage, line: Timeline

    var body: some View {
        VStack(spacing: 0) {
            TopBar(editor: editor, studio: studio)
            HStack(spacing: 0) {
                VStack(spacing: 0) {
                    ZStack(alignment: .bottom) {
                        if editor.project.frame.back == "clear" { Checkers().padding(6) }
                        StageView(stage: stage)
                        Chip(editor: editor).padding(.bottom, 12)
                    }
                    if editor.cropping != nil { CropBar(editor: editor, stage: stage) } else if !editor.project.isPicture {
                        PlayBar(editor: editor, head: editor.head, line: line)
                        TimelineView(line: line).frame(height: Timeline.height(editor.project)).background(Ink.deep)
                    }
                }
                Rectangle().fill(Ink.line).frame(width: 1)
                Panels(editor: editor).frame(width: 296).frame(maxHeight: .infinity, alignment: .top).background(Ink.side).disabled(editor.cropping != nil)
                Rail(editor: editor)
            }
        }
        .background(Ink.ground)
        .onDrop(of: [.fileURL], isTargeted: nil) { given in studio.saving || editor.cropping != nil ? false : Drops.files(given) { editor.add($0) } }
        .overlay { if studio.saving { SaveSheet(editor: editor, studio: studio, save: studio.save) } }
    }
}

/// Little squares behind a picture that can be seen through.
struct Checkers: View {
    var body: some View {
        Canvas { context, size in
            for y in 0..<Int(size.height / 12 + 1) { for x in 0..<Int(size.width / 12 + 1) where (x + y) % 2 == 0 { context.fill(Path(CGRect(x: x * 12, y: y * 12, width: 12, height: 12)), with: .color(.white.opacity(0.05))) } }
        }
        .accessibilityHidden(true)
    }
}

struct TopBar: View {
    @ObservedObject var editor: Editor
    @ObservedObject var studio: Studio
    var body: some View {
        HStack(spacing: 9) {
            Button { studio.home() } label: { Image(systemName: "chevron.left") }.buttonStyle(Soften()).help("All projects").accessibilityLabel("All projects")
            TextField("Name", text: editor.binding(\.name, "name")).textFieldStyle(.plain).font(.system(size: 13.5, weight: .semibold)).foregroundColor(Ink.text).frame(minWidth: 90, maxWidth: 260)
            Spacer()
            Button { editor.undo() } label: { Image(systemName: "arrow.uturn.backward") }.buttonStyle(Soften(kind: .plain)).disabled(!editor.canUndo || editor.cropping != nil).help("Undo ⌘Z").accessibilityLabel("Undo")
            Button { editor.redo() } label: { Image(systemName: "arrow.uturn.forward") }.buttonStyle(Soften(kind: .plain)).disabled(!editor.canRedo || editor.cropping != nil).help("Redo ⇧⌘Z").accessibilityLabel("Redo")
            if !editor.project.isPicture { Magic(editor: editor) }
            Button { studio.openSave() } label: { Label("Save", systemImage: "square.and.arrow.down") }.buttonStyle(Soften(kind: .main)).help("⌘E").disabled(editor.project.clips.isEmpty || editor.cropping != nil)
        }
        .padding(.leading, 94).padding(.trailing, 14).frame(height: 52)
        .overlay(alignment: .bottom) { Rectangle().fill(Ink.line).frame(height: 1) }
    }
}

/// One button that does the usual things.
struct Magic: View {
    @ObservedObject var editor: Editor
    @StateObject private var open = Kept(false)
    @StateObject private var captions = Kept(false)
    private var list: [(String, String)] {
        var out: [(String, String)] = []
        if editor.project.hasPointer { out.append(("plus.magnifyingglass", "Zooms in where you clicked")) }
        if editor.project.sources.contains(where: { $0.mic != nil || $0.sounds }) { out += [("waveform.badge.minus", "Takes the noise away, evens out the voice"), ("scissors", "Cuts the pauses")] }
        return out
    }
    var body: some View {
        Button { open.it.toggle() } label: { Label("Make it good", systemImage: "wand.and.stars") }.buttonStyle(Soften()).disabled(editor.isBusy || list.isEmpty || editor.cropping != nil)
            .popover(isPresented: $open.it, arrowEdge: .bottom) {
                VStack(alignment: .leading, spacing: 11) {
                    ForEach(list, id: \.1) { one in Label { Text(one.1).font(.system(size: 12)) } icon: { Image(systemName: one.0).foregroundColor(Ink.mint).frame(width: 18) } }
                    if Hearing.can, list.count > 1 { Flip(title: "Captions too", on: $captions.it) }
                    Button("Do it") { open.it = false; editor.makeItGood(captions: captions.it) }.buttonStyle(Soften(kind: .main, wide: true))
                    Text("⌘Z takes it back, step by step.").font(.system(size: 10.5)).foregroundColor(Ink.soft)
                }
                .padding(16).frame(width: 290).environment(\.colorScheme, .dark)
            }
    }
}

struct Rail: View {
    @ObservedObject var editor: Editor
    var body: some View {
        VStack(spacing: 3) {
            ForEach(editor.tabs, id: \.self) { tab in
                let on = editor.tab == tab
                Button { if editor.tab != tab { editor.pick = .none }; editor.tab = tab } label: {
                    VStack(spacing: 3) {
                        Image(systemName: tab.symbol).font(.system(size: 15, weight: .medium)).frame(height: 19)
                        Text(tab.title).font(.system(size: 9.5, weight: .medium))
                    }
                    .foregroundColor(on ? Ink.mint : Ink.soft).frame(width: 58, height: 45)
                    .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.white.opacity(on ? 0.08 : 0)))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain).accessibilityAddTraits(on ? .isSelected : [])
            }
            Spacer()
        }
        .padding(.vertical, 8).frame(width: 70).background(Ink.side).overlay(alignment: .leading) { Rectangle().fill(Ink.line).frame(width: 1) }.disabled(editor.cropping != nil)
    }
}

struct PlayBar: View {
    @ObservedObject var editor: Editor
    @ObservedObject var head: Playhead
    let line: Timeline
    var body: some View {
        HStack(spacing: 8) {
            Text("\(Clock.words(head.time, tenths: true))  /  \(Clock.words(editor.project.long, tenths: true))").font(.system(size: 11.5).monospacedDigit()).foregroundColor(Ink.soft).frame(width: 130, alignment: .leading)
            Spacer()
            Button { editor.go(0) } label: { Image(systemName: "backward.end.fill") }.buttonStyle(Soften(kind: .plain)).accessibilityLabel("To the beginning")
            Button { editor.toggle() } label: { Image(systemName: editor.plays ? "pause.fill" : "play.fill").font(.system(size: 14)).frame(width: 18) }.buttonStyle(Soften()).help("Space").accessibilityLabel(editor.plays ? "Pause" : "Play")
            Button { editor.split() } label: { Image(systemName: "scissors") }.buttonStyle(Soften(kind: .plain)).help("Split here (S)").accessibilityLabel("Split here")
            Spacer()
            HStack(spacing: 0) {
                Button { line.zoom(1 / 1.5) } label: { Image(systemName: "minus.magnifyingglass") }.buttonStyle(Soften(kind: .plain, small: true)).accessibilityLabel("Show more of the timeline")
                Button { line.zoom(1.5) } label: { Image(systemName: "plus.magnifyingglass") }.buttonStyle(Soften(kind: .plain, small: true)).accessibilityLabel("Show the timeline closer")
            }
            .frame(width: 130, alignment: .trailing)
        }
        .padding(.horizontal, 14).frame(height: 42).background(Ink.deep)
    }
}

struct CropBar: View {
    @ObservedObject var editor: Editor
    let stage: Stage
    private static let shapes: [(String, CGFloat?)] = [("Free", nil), ("16:9", 16 / 9), ("9:16", 9 / 16), ("1:1", 1), ("4:5", 4 / 5), ("4:3", 4 / 3)]
    var body: some View {
        HStack(spacing: 7) {
            ForEach(Self.shapes, id: \.0) { shape in Button(shape.0) { stage.shape(shape.1) }.buttonStyle(Soften(small: true)) }
            Button("All of it") { stage.whole() }.buttonStyle(Soften(kind: .plain, small: true))
            Spacer()
            Button("Cancel") { editor.crop(false) }.buttonStyle(Soften())
            Button("Crop") { stage.applyCrop() }.buttonStyle(Soften(kind: .main))
        }
        .padding(.horizontal, 14).frame(height: 54).background(Ink.deep)
    }
}

/// What is being done now, or what was.
struct Chip: View {
    @ObservedObject var editor: Editor
    var body: some View {
        VStack(spacing: 8) {
            if let note = editor.note { row { Image(systemName: note.bad ? "exclamationmark.triangle.fill" : "checkmark.circle.fill").foregroundColor(note.bad ? Color(nsColor: Look.mark) : Ink.mint); Text(note.words).font(.system(size: 12, weight: .medium)).fixedSize(horizontal: false, vertical: true) } }
            if let job = editor.job {
                row {
                    if let part = job.part { ProgressView(value: part).frame(width: 90).tint(Ink.mint) } else { ProgressView().controlSize(.small) }
                    Text(job.words).font(.system(size: 12, weight: .medium))
                    Button("Stop") { editor.stopWork() }.buttonStyle(Soften(small: true))
                }
            }
        }
        .foregroundColor(Ink.text)
        .animation(Look.calm ? nil : .easeOut(duration: 0.18), value: editor.note?.words)
    }
    private func row<V: View>(@ViewBuilder _ content: () -> V) -> some View {
        HStack(spacing: 9) { content() }.padding(.horizontal, 14).padding(.vertical, 9).frame(maxWidth: 460).fixedSize(horizontal: true, vertical: false)
            .background(RoundedRectangle(cornerRadius: 13, style: .continuous).fill(Color(red: 0.13, green: 0.15, blue: 0.15).opacity(0.97)).shadow(color: .black.opacity(0.4), radius: 14, y: 4))
    }
}

// --- saving the finished file

@MainActor
final class Save: ObservableObject {
    @Published var wish = Wish()
    @Published var part: Double?
    @Published var done: URL?
    @Published var wrong: String?
    @Published var folder = Works.home
    private var task: Task<Void, Never>?
    private var began = Date(), wasSound = false, wasPicture = false, quick = ""             // quick: the footage of a quick job. What it makes isn't for the next one
    var works: Bool { task != nil }

    /// How long it takes from here on.
    var left: String {
        guard let part, part > 0.04 else { return "" }
        let s = Date().timeIntervalSince(began) * (1 - part) / part
        return s < 5 ? "a few seconds" : s < 90 ? "\(Int((s / 5).rounded(.up)) * 5) seconds" : "\(Int((s / 60).rounded(.up))) minutes"
    }

    func prepare(_ project: Project, as kind: String = "") {
        let first = project.sources.first?.id ?? "", wasQuick = !quick.isEmpty && quick != first
        (done, wrong) = (nil, nil)
        if wasPicture, !project.isPicture, wish.short == 0 { wish.short = 1080 }          // (a picture is saved as large as it is)
        if !kind.isEmpty { turn(to: kind); if kind == "gif" { (wish.short, wish.rate) = (480, 15) } } else if project.isPicture { turn(to: "picture"); wish.short = 0 } else if project.isSound { if !wasSound || !["sound", "video", "captions"].contains(wish.kind) { turn(to: "sound") } } else if wish.kind == "picture" || wish.kind == "sound" && quick != first || wasQuick { turn(to: "video") }
        wish.clear = project.frame.back == "clear" && !project.isPicture
        (wasSound, wasPicture) = (project.isSound, project.isPicture)
        if !kind.isEmpty { quick = first } else if quick != first { quick = "" }
    }

    /// A GIF is small and slow, a video isn't.
    func turn(to kind: String) {
        if kind == "gif", wish.kind != "gif" { (wish.short, wish.rate) = (480, 15) } else if wish.kind == "gif", kind != "gif" { (wish.short, wish.rate) = (1080, 60) }
        wish.kind = kind
    }

    func go(_ editor: Editor, then: @escaping @MainActor (URL) -> Void) {
        guard task == nil else { return }
        editor.pause()
        editor.save()
        let (project, stuff, folder, at) = (editor.project, editor.stuff, folder, editor.head.time)
        var wish = wish
        if wish.kind == "video", !wish.clear, project.frame.back == "clear" { wish.clear = true }
        let asked = wish
        (part, done, wrong, began) = (0, nil, nil, Date())
        // (the Mac doesn't go to sleep on it)
        let awake = ProcessInfo.processInfo.beginActivity(options: [.userInitiated, .idleSystemSleepDisabled], reason: "Saving a video")
        task = Task { [weak self] in
            defer { ProcessInfo.processInfo.endActivity(awake) }
            do {
                let url = try await Export.run(project, stuff, asked, into: folder, at: at) { part in DispatchQueue.main.async { MainActor.assumeIsolated { if self?.task != nil { self?.part = part } } } }
                self?.task = nil
                self?.done = url
                self?.part = nil
                then(url)
            } catch {
                self?.task = nil
                self?.part = nil
                if !(error is CancellationError) { self?.wrong = error.localizedDescription }
            }
        }
    }
    func stop() { task?.cancel() }
}

struct SaveSheet: View {
    @ObservedObject var editor: Editor
    @ObservedObject var studio: Studio
    @ObservedObject var save: Save

    private var kinds: [(String, String)] { editor.project.isPicture ? [("picture", "Picture")] : editor.project.isSound ? [("sound", "Sound"), ("video", "Video"), ("captions", "Captions")] : [("video", "Video"), ("gif", "GIF"), ("picture", "This moment"), ("sound", "Sound"), ("captions", "Captions")] }

    var body: some View {
        ZStack {
            Color.black.opacity(0.5).contentShape(Rectangle()).onTapGesture { if !save.works { studio.saving = false } }
            VStack(alignment: .leading, spacing: 16) {
                if let done = save.done { finished(done) } else if save.part != nil { working } else { asking }
            }
            .padding(22).frame(width: 430)
            .background(RoundedRectangle(cornerRadius: 20, style: .continuous).fill(Ink.side).shadow(color: .black.opacity(0.5), radius: 30, y: 10))
            .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).strokeBorder(Ink.line))
        }
    }

    private var asking: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Save").font(.system(size: 17, weight: .semibold))
            if kinds.count > 1 { Choose(options: kinds, value: Binding(get: { save.wish.kind }, set: { save.turn(to: $0) })) }
            options
            if let wrong = save.wrong { Label(wrong, systemImage: "exclamationmark.triangle.fill").font(.system(size: 12)).foregroundColor(Color(nsColor: Look.mark)).fixedSize(horizontal: false, vertical: true) }
            HStack(spacing: 8) {
                Image(systemName: "folder").foregroundColor(Ink.soft)
                Text(save.folder.path.replacingOccurrences(of: NSHomeDirectory(), with: "~")).font(.system(size: 11.5)).foregroundColor(Ink.soft).lineLimit(1).truncationMode(.middle)
                Button("Change…") { chooseFolder() }.buttonStyle(Soften(kind: .plain, small: true))
            }
            HStack {
                Text(about).font(.system(size: 11.5)).foregroundColor(Ink.soft)
                Spacer()
                Button("Cancel") { studio.saving = false }.buttonStyle(Soften()).keyboardShortcut(.cancelAction)
                Button("Save") { save.go(editor) { studio.finished($0) } }.buttonStyle(Soften(kind: .main)).keyboardShortcut(.defaultAction)
            }
        }
        .foregroundColor(Ink.text)
    }

    @ViewBuilder private var options: some View {
        switch save.wish.kind {
        case "video":
            VStack(alignment: .leading, spacing: 12) {
                line("Size") { Choose(options: [("720", "720p"), ("1080", "1080p"), ("1440", "1440p"), ("2160", "4K"), ("0", "Own")], value: number(\.short)) }
                if !save.wish.clear {
                    line("Quality") { Choose(options: [("small", "Small"), ("good", "Good"), ("best", "Best"), ("fit", "Fit in…")], value: $save.wish.quality) }
                    if save.wish.quality == "fit" { line("At most") { Choose(options: [("8", "8 MB"), ("10", "10"), ("25", "25"), ("50", "50"), ("100", "100")], value: Binding(get: { "\(Int(save.wish.megabytes))" }, set: { save.wish.megabytes = Double($0) ?? 25 })) } }
                }
                line("Pictures") { Choose(options: [("24", "24"), ("30", "30"), ("60", "60 a second")], value: number(\.rate)) }
                if save.wish.clear { Text("It is saved so that the background can be seen through (HEVC with alpha), for Final Cut, Keynote and other Mac apps.").font(.system(size: 11)).foregroundColor(Ink.soft).fixedSize(horizontal: false, vertical: true) }
                else { Flip(title: "For old devices too", note: "H.264: plays everywhere, the file is larger", on: Binding(get: { !save.wish.small }, set: { save.wish.small = !$0 })) }
            }
        case "gif":
            VStack(alignment: .leading, spacing: 12) {
                line("Size") { Choose(options: [("320", "Small"), ("480", "Medium"), ("720", "Large")], value: Binding(get: { ["320", "480", "720"].contains("\(save.wish.short)") ? "\(save.wish.short)" : "480" }, set: { save.wish.short = Int($0) ?? 480 })) }
                if editor.project.long > 30 { Text("This is long for a GIF: the file gets very large. A video is smaller and looks better.").font(.system(size: 11)).foregroundColor(Color(nsColor: Look.mark)).fixedSize(horizontal: false, vertical: true) }
            }
        case "picture": line("Size") { Choose(options: [("1080", "1080"), ("2160", "2160"), ("0", "Own size")], value: number(\.short)) }
        case "captions": Text("An .srt file with every line and its time, for YouTube and other players.").font(.system(size: 12)).foregroundColor(Ink.soft)
        default: Text("Only the sound, as an .m4a file.").font(.system(size: 12)).foregroundColor(Ink.soft)
        }
    }

    private func number(_ path: WritableKeyPath<Wish, Int>) -> Binding<String> { Binding(get: { "\(save.wish[keyPath: path])" }, set: { save.wish[keyPath: path] = Int($0) ?? 0 }) }
    private func line<V: View>(_ words: String, @ViewBuilder _ content: () -> V) -> some View { HStack(spacing: 10) { Text(words).font(.system(size: 12)).foregroundColor(Ink.soft).frame(width: 62, alignment: .leading); content() } }

    private var about: String {
        let size = Wish.size(editor.project, save.wish), mb = Wish.megabytes(editor.project, save.wish)
        if Wish.isTooLong(editor.project, save.wish) { return "Too long for \(Int(save.wish.megabytes)) MB: it gets about \(Int(mb.rounded(.up))) MB" }
        let pixels = ["video", "gif", "picture"].contains(save.wish.kind) ? "\(Int(size.width)) × \(Int(size.height))" : ""
        return [pixels, mb > 0 ? "about \(mb < 10 ? String(format: "%.1f", mb) : "\(Int(mb))") MB" : ""].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    private var working: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("Saving…").font(.system(size: 17, weight: .semibold))
            ProgressView(value: save.part ?? 0).tint(Ink.mint)
            HStack { Text(save.left.isEmpty ? " " : "Still \(save.left)").font(.system(size: 12)).foregroundColor(Ink.soft); Spacer(); Button("Stop") { save.stop() }.buttonStyle(Soften()) }
        }
        .foregroundColor(Ink.text)
    }

    private func finished(_ url: URL) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(spacing: 12) {
                Image(systemName: "checkmark.circle.fill").font(.system(size: 26)).foregroundColor(Ink.mint)
                VStack(alignment: .leading, spacing: 2) {
                    Text("Saved").font(.system(size: 15, weight: .semibold))
                    Text("\(url.lastPathComponent) · \(ByteCountFormatter.string(fromByteCount: Int64((try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0), countStyle: .file))").font(.system(size: 11.5)).foregroundColor(Ink.soft).lineLimit(1).truncationMode(.middle)
                }
                Spacer()
                Image(nsImage: NSWorkspace.shared.icon(forFile: url.path)).resizable().frame(width: 44, height: 44).onDrag { NSItemProvider(contentsOf: url) ?? NSItemProvider() }.help("Drag it into any app")
            }
            HStack(spacing: 8) {
                Button("Show") { NSWorkspace.shared.activateFileViewerSelecting([url]) }.buttonStyle(Soften(wide: true)).help("In Finder")
                Button("Copy") { NSPasteboard.general.clearContents(); NSPasteboard.general.writeObjects([url as NSURL]); editor.say("Copied: paste it anywhere") }.buttonStyle(Soften(wide: true))
                Button("Open") { NSWorkspace.shared.open(url) }.buttonStyle(Soften(wide: true))
                Button("Done") { studio.saving = false }.buttonStyle(Soften(kind: .main, wide: true)).keyboardShortcut(.defaultAction)
            }
        }
        .foregroundColor(Ink.text)
    }

    private func chooseFolder() {
        let panel = NSOpenPanel()
        (panel.canChooseDirectories, panel.canChooseFiles, panel.canCreateDirectories, panel.prompt) = (true, false, true, "Choose")
        panel.begin { if $0 == .OK, let url = panel.url { save.folder = url } }
    }
}
