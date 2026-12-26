// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What is on the right side: one short panel for each thing. The most useful is on top.

import SwiftUI
import UniformTypeIdentifiers

struct Panels: View {
    @ObservedObject var editor: Editor
    var body: some View {
        if editor.tab == .words { WordsPanel(editor: editor) } else {
            ScrollView {
                Group {
                    switch editor.tab {
                    case .cut: CutPanel(editor: editor)
                    case .look: LookPanel(editor: editor)
                    case .zoom: ZoomPanel(editor: editor)
                    case .hand: HandPanel(editor: editor)
                    case .bubble: BubblePanel(editor: editor)
                    case .cutout: CutoutPanel(editor: editor)
                    case .sound: SoundPanel(editor: editor)
                    case .add: AddPanel(editor: editor)
                    case .tone: TonePanel(editor: editor)
                    case .words: EmptyView()
                    }
                }
                .padding(16)
            }
        }
    }
}

struct CutPanel: View {
    @ObservedObject var editor: Editor

    private var clip: Clip? { if case .clip(let id) = editor.pick { return editor.project.clips.first { $0.id == id } }; return nil }
    private func set(_ key: String, _ how: @escaping (inout Clip) -> Void) {
        guard let id = clip?.id else { return }
        editor.change("\(key)-\(id)") { project in if let n = project.clips.firstIndex(where: { $0.id == id }) { how(&project.clips[n]) } }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if clip != nil { picked } else {
                Part(title: "Shorter by itself") {
                    Tile(symbol: "scissors", title: "Cut pauses", note: "Where nobody speaks and nothing happens") { editor.whenHeard { editor.cutPauses() } }
                    Tile(symbol: "forward", title: "Hurry through pauses", note: "Long quiet parts go by at 4×") { editor.whenHeard { editor.hurryPauses() } }
                    if Hearing.can { Tile(symbol: "quote.bubble", title: "Cut every “um”", note: "It listens first") { if editor.project.words.isEmpty { editor.hear(nil, show: false) { editor.cutFillers() } } else { editor.cutFillers() } } }
                }
            }
            Part(title: "By hand", note: "Drag the ends of a piece to make it shorter. Drag it to another place to move it.") {
                HStack(spacing: 8) {
                    Button { editor.split() } label: { Label("Split here", systemImage: "square.split.2x1") }.buttonStyle(Soften(wide: true)).help("S")
                    Button { editor.delete() } label: { Label("Delete", systemImage: "trash") }.buttonStyle(Soften(wide: true)).disabled(clip == nil || editor.project.clips.count < 2).help("⌫")
                }
                HStack(spacing: 8) {
                    Button { editor.cutAll(before: true) } label: { Text("Cut all before") }.buttonStyle(Soften(wide: true))
                    Button { editor.cutAll(before: false) } label: { Text("Cut all after") }.buttonStyle(Soften(wide: true))
                }
                Button { Pickers.files("Add videos, pictures or sounds") { editor.add($0) } } label: { Label("Add a video, picture or sound", systemImage: "plus") }.buttonStyle(Soften(wide: true))
            }
            if editor.project.isShorter {
                Button("Bring back everything that was cut") { editor.change("") { $0.restore() } }.buttonStyle(Soften(kind: .link, small: true))
            }
        }
    }

    @ViewBuilder private var picked: some View {
        if let clip {
            Part(title: "This piece") {
                Slide(title: "Speed", value: Binding(get: { log2(clip.speed) }, set: { v in let s = pow(2, v), near = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 2, 3, 4, 6, 8].min { abs(log2($0) - v) < abs(log2($1) - v) } ?? 1; set("speed") { $0.speed = abs(log2(near) - v) < 0.12 ? near : (s * 100).rounded() / 100 } }), range: -2...3, usual: 0) { _ in Timeline.speed(clip.speed) }
                if editor.project.source(clip.source)?.isPicture == true {
                    Slide(title: "How long", value: Binding(get: { clip.to - clip.from }, set: { v in set("long") { $0.to = $0.from + (v * 10).rounded() / 10 } }), range: 0.5...30) { String(format: "%.1f s", $0) }
                } else {
                    Slide(title: "Volume", value: Binding(get: { clip.loud }, set: { v in set("loud") { $0.loud = v } }), range: 0...1, usual: 1)
                }
                Button("Done") { editor.pick = .none }.buttonStyle(Soften(kind: .plain, small: true))
            }
        }
    }
}

struct LookPanel: View {
    @ObservedObject var editor: Editor
    private static let shapes = [("auto", "Own", 1.4), ("16:9", "16:9", 1.6), ("9:16", "9:16", 0.6), ("1:1", "1:1", 1.0), ("4:5", "4:5", 0.8), ("4:3", "4:3", 1.33)]

    private var source: Int? { editor.project.spot(at: editor.head.time).flatMap { spot in editor.project.sources.firstIndex { $0.id == editor.project.clips[spot.clip].source } } }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Part(title: "Shape") {
                HStack(spacing: 6) { ForEach(Self.shapes, id: \.0) { shape($0.0, $0.1, $0.2) } }
                if editor.project.frame.shape != "auto", !editor.project.isSound {
                    Flip(title: "Fill it", note: editor.project.hasPointer ? "What the pointer does stays in view" : "The middle stays in view", on: editor.binding(\.frame.fill, "fill"))
                    if editor.project.frame.fill, !editor.project.hasPointer, !editor.project.isPicture { Button { editor.followFaces() } label: { Label("Follow the faces", systemImage: "face.dashed") }.buttonStyle(Soften(wide: true)) }
                }
            }
            if !editor.project.isSound {
                Part {
                    HStack(spacing: 8) {
                        Button { editor.crop(true) } label: { Label("Crop", systemImage: "crop") }.buttonStyle(Soften(wide: true))
                        Button { turn() } label: { Image(systemName: "rotate.right") }.buttonStyle(Soften()).help("Turn").accessibilityLabel("Turn")
                        Button { mirror() } label: { Image(systemName: "arrow.left.and.right.righttriangle.left.righttriangle.right") }.buttonStyle(Soften()).help("Mirror").accessibilityLabel("Mirror")
                    }
                }
            }
            Part(title: "Background") { backs }
            if !editor.project.isSound {
                Part {
                    Slide(title: "Space around it", value: editor.binding(\.frame.space, "space"), range: 0...0.25, usual: 0) { "\(Int(($0 * 400).rounded())) %" }
                    Slide(title: "Round corners", value: editor.binding(\.frame.corner, "corner"), range: 0...1, usual: 0)
                    Slide(title: "Shadow", value: editor.binding(\.frame.shadow, "shadow"), range: 0...1, usual: 0.5)
                }
            }
            if editor.project.sources.contains(where: { $0.kind == "screen" }) {
                Button("Use this look for new recordings") { editor.remembers?(editor.project); editor.say("New recordings will look like this") }.buttonStyle(Soften(kind: .link, small: true))
            }
        }
    }

    private func shape(_ id: String, _ words: String, _ ratio: Double) -> some View {
        let on = editor.project.frame.shape == id, wide = ratio >= 1 ? 22.0 : 22 * ratio, high = ratio >= 1 ? 22 / ratio : 22.0
        return Button { editor.change("") { $0.frame.shape = id } } label: {
            VStack(spacing: 5) {
                RoundedRectangle(cornerRadius: 3).strokeBorder(on ? Ink.mint : Ink.soft, lineWidth: 1.5).frame(width: wide, height: high).frame(height: 24)
                Text(words).font(.system(size: 10, weight: on ? .semibold : .regular)).foregroundColor(on ? Ink.text : Ink.soft)
            }
            .frame(maxWidth: .infinity).padding(.vertical, 6)
            .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(on ? Ink.mint.opacity(0.13) : Color.white.opacity(0.045)))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityAddTraits(on ? .isSelected : [])
    }

    private func back(_ id: String) {
        editor.change("") { project in
            project.frame.back = id
            // (a background nobody sees is no background)
            if id != "none", id != "clear", project.cutout.what == "none", !project.isSound, project.frame.space < 0.01, project.frame.shape == "auto" || project.frame.fill { project.frame.space = 0.07; if project.frame.corner == 0 { project.frame.corner = 0.35 } }
        }
    }

    private var backs: some View {
        VStack(alignment: .leading, spacing: 10) {
            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 7), count: 6), spacing: 7) {
                ForEach(Paint.washes, id: \.name) { wash in swatch("wash:\(wash.name)", wash.words) { Image(nsImage: Swatches.image(wash.name)).resizable() } }
            }
            HStack(spacing: 7) {
                small("none", "None")
                if !editor.project.isSound { small("blur", "Blurred") }
                Button { Pickers.files("Choose a picture", [.image], many: false) { urls in if let url = urls.first { back("file:\(url.path)") } } } label: { Text("Picture").foregroundColor(editor.project.frame.back.hasPrefix("file:") ? Ink.mint : Ink.text) }.buttonStyle(Soften(wide: true, small: true))
                ColorPicker("", selection: Binding(get: { Color(nsColor: Paint.color(editor.project.frame.back.hasPrefix("color:") ? String(editor.project.frame.back.dropFirst(6)) : "#2A3331")) }, set: { c in let hex = Paint.hex(NSColor(c)); if editor.project.frame.back.hasPrefix("color:") { editor.change("back") { $0.frame.back = "color:\(hex)" } } else { back("color:\(hex)") } }), supportsOpacity: false).labelsHidden().help("One colour").accessibilityLabel("One colour")
            }
        }
    }

    private func small(_ id: String, _ words: String) -> some View {
        Button { back(id) } label: { Text(words).foregroundColor(editor.project.frame.back == id ? Ink.mint : Ink.text) }.buttonStyle(Soften(wide: true, small: true))
    }

    private func swatch<V: View>(_ id: String, _ words: String, @ViewBuilder _ face: () -> V) -> some View {
        Button { back(id) } label: {
            face().frame(height: 34).frame(maxWidth: .infinity).clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(editor.project.frame.back == id ? Ink.mint : Color.white.opacity(0.1), lineWidth: editor.project.frame.back == id ? 2.5 : 1))
        }
        .buttonStyle(.plain).help(words).accessibilityLabel(words)
    }

    private func turn() { if let n = source { editor.change("") { Plan.turn(&$0.sources[n]) } } }
    private func mirror() { if let n = source { editor.change("") { $0.sources[n].mirror.toggle() } } }
}

enum Swatches {
    private static var made: [String: NSImage] = [:]
    @MainActor static func image(_ name: String, large: Bool = false) -> NSImage {
        if let known = made[name + (large ? "+" : "")] { return known }
        let part = large ? 12 : 1
        let image = Paint.wash(name, 96 * part, 64 * part).map { NSImage(cgImage: $0, size: NSSize(width: 48 * part, height: 32 * part)) } ?? NSImage()
        made[name + (large ? "+" : "")] = image
        return image
    }
}

struct ZoomPanel: View {
    @ObservedObject var editor: Editor
    private var zoom: Zoom? { if case .zoom(let id) = editor.pick { return editor.project.zooms.first { $0.id == id } }; return nil }
    private func set(_ how: @escaping (inout Zoom) -> Void) {
        guard let id = zoom?.id else { return }
        editor.change("zoom-\(id)") { project in if let n = project.zooms.firstIndex(where: { $0.id == id }) { how(&project.zooms[n]); project.zooms[n].auto = false } }
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let zoom {
                Part(title: "This zoom") {
                    Slide(title: "How close", value: Binding(get: { zoom.scale }, set: { v in set { $0.scale = (v * 20).rounded() / 20 } }), range: 1.1...5, usual: 1.8) { String(format: "%.1f×", $0) }
                    if editor.project.source(zoom.source)?.pointer != nil { Flip(title: "Follow the pointer", on: Binding(get: { zoom.follow }, set: { v in set { $0.follow = v } })) }
                    if !zoom.follow { Head(title: "", note: "Drag the circle in the picture to where it should look.") }
                    HStack(spacing: 8) {
                        Button("Done") { editor.pick = .none }.buttonStyle(Soften(wide: true))
                        Button { editor.delete() } label: { Label("Delete", systemImage: "trash") }.buttonStyle(Soften(wide: true))
                    }
                }
            } else {
                Part {
                    if editor.project.hasPointer { Tile(symbol: "wand.and.stars", title: "Zoom by itself", note: "In where you clicked or typed, out again after") { editor.autoZoom() } }
                    Tile(symbol: "plus.magnifyingglass", title: "Zoom in here", note: "At the white line. Or click the row under the video") { editor.addZoom() }
                }
            }
            Part(title: "How it moves") { Choose(options: [("slow", "Slow"), ("calm", "Calm"), ("quick", "Quick")], value: editor.binding(\.pace, "pace")) }
            if !editor.project.zooms.isEmpty { Button("Remove all zooms") { editor.change("") { $0.zooms = [] } }.buttonStyle(Soften(kind: .link, small: true)) }
        }
    }
}

struct HandPanel: View {
    @ObservedObject var editor: Editor
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Part { Flip(title: "Show the pointer", on: editor.binding(\.hand.show, "")) }
            if editor.project.hand.show {
                Part {
                    Slide(title: "Size", value: editor.binding(\.hand.size, "hand-size"), range: 0.8...4, usual: 1.6) { String(format: "%.1f×", $0) }
                    Slide(title: "Smooth", value: editor.binding(\.hand.smooth, "hand-smooth"), range: 0...1, usual: 0.6)
                    Flip(title: "Hide it when it rests", on: editor.binding(\.hand.rests, ""))
                }
                Part(title: "A click") { Choose(options: [("ring", "Ring"), ("press", "Press"), ("none", "Nothing")], value: editor.binding(\.hand.click, "")) }
            }
            Part { Flip(title: "Show shortcuts", note: "Such as ⌘ K, when you press them. What you type is never shown or kept.", on: editor.binding(\.hand.keys, "")) }
        }
    }
}

struct BubblePanel: View {
    @ObservedObject var editor: Editor
    private static let places: [(String, Double, Double)] = [("arrow.up.left", 0.12, 0.16), ("arrow.up.right", 0.88, 0.16), ("arrow.down.left", 0.12, 0.84), ("arrow.down.right", 0.88, 0.84)]
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Part { Flip(title: "Show the camera", on: editor.binding(\.bubble.show, "")) }
            if editor.project.bubble.show {
                Part(title: "Form") {
                    Choose(options: [("round", "Round"), ("soft", "Square"), ("wide", "Wide")], value: editor.binding(\.bubble.form, ""))
                    Slide(title: "Size", value: editor.binding(\.bubble.size, "bubble-size"), range: 0.1...0.8, usual: 0.24)
                }
                Part(title: "Place", note: "Or drag it in the picture.") {
                    HStack(spacing: 7) { ForEach(Self.places, id: \.0) { place in Button { editor.change("") { ($0.bubble.x, $0.bubble.y) = (place.1, place.2) } } label: { Image(systemName: place.0) }.buttonStyle(Soften(wide: true)).accessibilityLabel("\(place.2 < 0.5 ? "Top" : "Bottom") \(place.1 < 0.5 ? "left" : "right")") } }
                }
                Part {
                    Flip(title: "Without the room behind you", on: editor.binding(\.bubble.cut, ""))
                    Flip(title: "Smaller during a zoom", on: editor.binding(\.bubble.shy, ""))
                    Flip(title: "Mirror", on: editor.binding(\.bubble.mirror, ""))
                }
            }
        }
    }
}

struct CutoutPanel: View {
    @ObservedObject var editor: Editor
    private func pick(_ what: String) {
        editor.change("") { project in
            let first = project.cutout.what == "none" && what != "none"
            project.cutout.what = what
            if first, project.frame.back == "none" { project.frame.back = "clear" }
            if what == "none", project.frame.back == "clear" { project.frame.back = "none" }
        }
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Part(title: "Take the background away", note: "It is found on your Mac. Nothing is sent anywhere.") {
                Tile(symbol: "photo", title: "Keep it", on: editor.project.cutout.what == "none") { pick("none") }
                Tile(symbol: "person.fill", title: "Only people", on: editor.project.cutout.what == "person") { pick("person") }
                Tile(symbol: "cube.fill", title: "Only the main thing", note: editor.project.isPicture ? "A product, an animal, a person" : "A product or an animal. Saving takes longer", on: editor.project.cutout.what == "thing") { pick("thing") }
                Tile(symbol: "paintbrush.fill", title: "Remove one colour", note: "A green screen, for example", on: editor.project.cutout.what == "green") { pick("green") }
            }
            if editor.project.cutout.what == "green" {
                Part {
                    HStack {
                        Text("The colour").font(.system(size: 12)).foregroundColor(Ink.text)
                        Spacer()
                        Button("Pick from the picture") { Pickers.color { hex in editor.change("") { $0.cutout.key = hex } } }.buttonStyle(Soften(small: true))
                        RoundedRectangle(cornerRadius: 5).fill(Color(nsColor: Paint.color(editor.project.cutout.key))).frame(width: 24, height: 24)
                    }
                    Slide(title: "How much of it", value: editor.binding(\.cutout.near, "near"), range: 0...1, usual: 0.3)
                }
            }
            if editor.project.cutout.what == "person", !editor.project.isPicture { Part { Flip(title: "Finer edges", note: "For hair. Saving takes about three times as long.", on: editor.binding(\.cutout.fine, "")) } }
            if editor.project.cutout.what != "none" {
                Part(title: "Behind it") {
                    Tile(symbol: "checkerboard.rectangle", title: "Nothing", note: editor.project.isPicture ? "A PNG you can put on anything" : "Save it as a see-through video", on: editor.project.frame.back == "clear") { editor.change("") { $0.frame.back = "clear" } }
                    Tile(symbol: "drop.halffull", title: "The old one, blurred", on: editor.project.frame.back == "blur") { editor.change("") { $0.frame.back = "blur" } }
                    Tile(symbol: "paintpalette", title: "A colour or a picture", note: "Under Frame", on: !["clear", "blur", "none"].contains(editor.project.frame.back)) { editor.tab = .look }
                }
            }
        }
    }
}

struct SoundPanel: View {
    @ObservedObject var editor: Editor
    private var hasVoice: Bool { editor.project.sources.contains { $0.mic != nil || $0.sounds } }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if hasVoice {
                Part(title: "The voice") {
                    Tile(symbol: "waveform.badge.minus", title: "Take the noise away", note: "Fans, streets, keyboards, echo", on: editor.project.sound.clean) { editor.voice(clean: !editor.project.sound.clean) }
                    Tile(symbol: "speaker.wave.2.bubble", title: "Evenly loud", note: "Quiet parts louder, as loud as other videos", on: editor.project.sound.even) { editor.voice(even: !editor.project.sound.even) }
                    Slide(title: "Volume", value: editor.binding(\.sound.voice, "voice"), range: 0...1, usual: 1)
                }
            } else if editor.project.sources.allSatisfy({ $0.system == nil }) { Part { Head(title: "There is no sound in it", note: "You can add music.") } }
            if editor.project.sources.contains(where: { $0.system != nil }) { Part(title: "The Mac's sound") { Slide(title: "Volume", value: editor.binding(\.sound.system, "system"), range: 0...1, usual: 0.8) } }
            if !editor.project.isPicture {
                Part(title: "Music") {
                    if editor.project.sound.music.isEmpty {
                        Tile(symbol: "music.note", title: "Add music", note: "A file of yours. It goes on until the end") { Pickers.files("Choose music", [.audio], many: false) { urls in if let url = urls.first { editor.change("") { $0.sound.music = url.path } } } }
                    } else {
                        HStack {
                            Image(systemName: "music.note").foregroundColor(Ink.mint)
                            Text(URL(fileURLWithPath: editor.project.sound.music).deletingPathExtension().lastPathComponent).font(.system(size: 12)).lineLimit(1).truncationMode(.middle)
                            Spacer()
                            Button { editor.change("") { $0.sound.music = "" } } label: { Image(systemName: "xmark") }.buttonStyle(Soften(kind: .plain, small: true)).accessibilityLabel("Remove the music")
                        }
                        Slide(title: "Volume", value: editor.binding(\.sound.loud, "music"), range: 0...1, usual: 0.18)
                        Flip(title: "Softer while somebody speaks", on: editor.binding(\.sound.duck, ""))
                    }
                }
            }
        }
    }
}

struct AddPanel: View {
    @ObservedObject var editor: Editor
    private var mark: Mark? { if case .mark(let id) = editor.pick { return editor.project.marks.first { $0.id == id } }; return nil }
    private func set<T>(_ path: WritableKeyPath<Mark, T>) -> Binding<T> {
        let id = mark?.id ?? "", old = mark ?? Mark()
        return Binding(get: { (editor.project.marks.first { $0.id == id } ?? old)[keyPath: path] }, set: { v in editor.change("mark-\(id)") { project in if let n = project.marks.firstIndex(where: { $0.id == id }) { project.marks[n][keyPath: path] = v } } })
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let mark { picked(mark) } else {
                Part(title: "Put on the picture", note: editor.project.isPicture ? "" : "It is there from the white line on, for as long as its bar under the video.") {
                    Tile(symbol: "textformat", title: "Text", note: "A title or a note") { editor.addMark("text") }
                    if !editor.project.isSound {
                        Tile(symbol: "arrow.up.right", title: "Arrow", note: "Look here") { editor.addMark("arrow") }
                        Tile(symbol: "rectangle", title: "Box", note: "Around something") { editor.addMark("box") }
                        Tile(symbol: "lightbulb.max", title: "Spotlight", note: "Everything else gets darker") { editor.addMark("light") }
                        Tile(symbol: "eye.slash", title: "Hide something", note: "Names, numbers, faces") { editor.addMark("hide") }
                    }
                    Tile(symbol: "photo", title: "Picture", note: "A logo, for example") { Pickers.files("Choose a picture", [.image], many: false) { urls in if let url = urls.first { editor.addMark("image", file: url.path) } } }
                }
            }
        }
    }

    @ViewBuilder private func picked(_ mark: Mark) -> some View {
        Part(title: Timeline.name(mark.kind)) {
            if mark.kind == "text" {
                Field(hint: "Your text", text: set(\.text), asked: $editor.typing)
                Choose(options: [("card", "Card"), ("plain", "Plain"), ("big", "Big")], value: set(\.style))
            }
            if mark.kind == "hide" { Choose(options: [("blur", "Blur"), ("blocks", "Blocks"), ("fill", "Colour")], value: set(\.style)) }
            if ["text", "arrow", "box"].contains(mark.kind) || mark.kind == "hide" && mark.style == "fill" { Dots(value: set(\.color)) }
            if ["text", "arrow", "box"].contains(mark.kind) { Slide(title: mark.kind == "text" ? "Size" : "Thickness", value: set(\.size), range: 0.4...3, usual: 1) }
            if mark.kind == "image" { Slide(title: "Size", value: set(\.w), range: 0.03...1, usual: 0.2) }
            if !editor.project.isPicture { Button("There the whole time") { always(mark) }.buttonStyle(Soften(kind: .link, small: true)) }
            HStack(spacing: 8) {
                Button("Done") { editor.pick = .none }.buttonStyle(Soften(wide: true))
                Button { editor.delete() } label: { Label("Delete", systemImage: "trash") }.buttonStyle(Soften(wide: true))
            }
        }
    }

    private func always(_ mark: Mark) {
        editor.change("") { project in
            guard let n = project.marks.firstIndex(where: { $0.id == mark.id }), let source = project.source(mark.source) else { return }
            (project.marks[n].from, project.marks[n].to) = (0, source.isPicture ? 3600 : source.length)
        }
    }
}

struct TonePanel: View {
    @ObservedObject var editor: Editor
    private func shown(_ v: Double) -> String { let n = Int((v * 100).rounded()); return n > 0 ? "+\(n)" : "\(n)" }
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Part(title: "Colour and light") {
                Slide(title: "Light", value: editor.binding(\.tone.light, "light"), range: -1...1, usual: 0, shown: shown)
                Slide(title: "Contrast", value: editor.binding(\.tone.contrast, "contrast"), range: -1...1, usual: 0, shown: shown)
                Slide(title: "Colour", value: editor.binding(\.tone.color, "color"), range: -1...1, usual: 0, shown: shown)
                Slide(title: "Warmth", value: editor.binding(\.tone.warm, "warm"), range: -1...1, usual: 0, shown: shown)
                Slide(title: "Sharpness", value: editor.binding(\.tone.sharp, "sharp"), range: 0...1, usual: 0, shown: shown)
            }
            if !editor.project.tone.isPlain { Button("Set it all back") { editor.change("") { $0.tone = Tone() } }.buttonStyle(Soften(kind: .link, small: true)) }
        }
    }
}

@MainActor
enum Pickers {
    static func files(_ message: String, _ types: [UTType] = Works.kinds, many: Bool = true, _ then: @escaping ([URL]) -> Void) {
        let panel = NSOpenPanel()
        (panel.allowedContentTypes, panel.allowsMultipleSelection, panel.message, panel.prompt) = (types, many, message, "Choose")
        let done: (NSApplication.ModalResponse) -> Void = { if $0 == .OK { then(panel.urls) } }
        if let window = NSApp.keyWindow, window.attachedSheet == nil { panel.beginSheetModal(for: window, completionHandler: done) } else { panel.begin(completionHandler: done) }
    }

    static func color(_ then: @escaping (String) -> Void) {
        let sampler = NSColorSampler()
        sampler.show { color in _ = sampler; if let color { then(Paint.hex(color)) } }
    }
}
