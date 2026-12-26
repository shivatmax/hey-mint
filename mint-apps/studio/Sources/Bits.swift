// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The small pieces every panel is made of. (Without @State: the Command Line Tools can't build it. A small object does the same.)

import SwiftUI

enum Ink {
    static let ground = Color(red: 0.072, green: 0.086, blue: 0.086), side = Color(red: 0.098, green: 0.115, blue: 0.114), deep = Color(red: 0.05, green: 0.062, blue: 0.062)
    static let mint = Color(nsColor: Look.mint), text = Color.white.opacity(0.94), soft = Color.white.opacity(0.58), faint = Color.white.opacity(0.36), line = Color.white.opacity(0.08)
    static let onMint = Color(red: 0.02, green: 0.13, blue: 0.09)
}

/// One value a view keeps for itself.
final class Kept<T>: ObservableObject {
    @Published var it: T
    init(_ it: T) { self.it = it }
}

struct Soften: ButtonStyle {
    enum Kind { case main, quiet, plain, link }
    var kind = Kind.quiet, wide = false, small = false
    func makeBody(configuration: Configuration) -> some View { Face(kind: kind, wide: wide, small: small, down: configuration.isPressed, label: configuration.label) }

    struct Face<L: View>: View {
        let kind: Kind, wide: Bool, small: Bool, down: Bool, label: L
        @StateObject private var over = Kept(false)
        @Environment(\.isEnabled) private var on
        private var back: Color {
            switch kind {
            case .main: return over.it ? Color(red: 0.40, green: 0.92, blue: 0.75) : Ink.mint
            case .quiet: return Color.white.opacity(over.it ? 0.16 : 0.09)
            case .plain: return Color.white.opacity(over.it ? 0.08 : 0)
            case .link: return .clear
            }
        }
        var body: some View {
            label.font(.system(size: small ? 11.5 : 12.5, weight: .medium)).lineLimit(1)
                .foregroundColor(kind == .main ? Ink.onMint : kind == .link ? Ink.mint : Ink.text)
                .padding(.horizontal, kind == .link ? 0 : small ? 10 : 13).frame(height: small ? 24 : 30)
                .frame(maxWidth: wide ? .infinity : nil)
                .background(RoundedRectangle(cornerRadius: small ? 8 : 10, style: .continuous).fill(back))
                .opacity(on ? (down ? 0.75 : 1) : 0.4)
                .contentShape(Rectangle())
                .onHover { over.it = $0 }
        }
    }
}

struct Head: View {
    let title: String
    var note = ""
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(title).font(.system(size: 12.5, weight: .semibold)).foregroundColor(Ink.text)
            if !note.isEmpty { Text(note).font(.system(size: 11)).foregroundColor(Ink.soft).fixedSize(horizontal: false, vertical: true) }
        }
    }
}

struct Part<Content: View>: View {
    var title = "", note = ""
    @ViewBuilder let content: () -> Content
    var body: some View {
        VStack(alignment: .leading, spacing: 11) {
            if !title.isEmpty { Head(title: title, note: note) }
            content()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.bottom, 18)
    }
}

struct Slide: View {
    let title: String
    @Binding var value: Double
    let range: ClosedRange<Double>
    var usual: Double?
    var shown: (Double) -> String = { "\(Int(($0 * 100).rounded())) %" }
    var body: some View {
        VStack(spacing: 5) {
            HStack {
                Text(title).font(.system(size: 12)).foregroundColor(Ink.text)
                Spacer()
                Text(shown(value)).font(.system(size: 11).monospacedDigit()).foregroundColor(Ink.soft)
            }
            Slider(value: $value, in: range).controlSize(.small).tint(Ink.mint).accessibilityLabel(title)
        }
        .contentShape(Rectangle())
        .onTapGesture(count: 2) { if let usual { value = usual } }
        .help(usual == nil ? "" : "Double-click the name to set it back")
    }
}

struct Flip: View {
    let title: String
    var note = ""
    @Binding var on: Bool
    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 12)).foregroundColor(Ink.text)
                if !note.isEmpty { Text(note).font(.system(size: 10.5)).foregroundColor(Ink.faint).fixedSize(horizontal: false, vertical: true) }
            }
            Spacer(minLength: 4)
            Toggle("", isOn: $on).toggleStyle(.switch).controlSize(.mini).labelsHidden().tint(Ink.mint).accessibilityLabel(title)
        }
    }
}

/// One of a few, side by side.
struct Choose: View {
    let options: [(String, String)]
    @Binding var value: String
    var body: some View {
        HStack(spacing: 2) {
            ForEach(options, id: \.0) { option in
                let on = option.0 == value
                Button { value = option.0 } label: {
                    Text(option.1).font(.system(size: 11.5, weight: on ? .semibold : .regular)).foregroundColor(on ? Ink.text : Ink.soft).lineLimit(1).minimumScaleFactor(0.8)
                        .frame(maxWidth: .infinity).frame(height: 24)
                        .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(Color.white.opacity(on ? 0.15 : 0)))
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(2)
        .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(Color.white.opacity(0.06)))
    }
}

/// A large choice with a sign and a word.
struct Tile: View {
    let symbol: String, title: String
    var note = "", on = false
    let act: () -> Void
    @StateObject private var over = Kept(false)
    var body: some View {
        Button(action: act) {
            HStack(spacing: 10) {
                Image(systemName: symbol).font(.system(size: 14, weight: .medium)).foregroundColor(on ? Ink.mint : Ink.text).frame(width: 20)
                VStack(alignment: .leading, spacing: 1) {
                    Text(title).font(.system(size: 12, weight: .medium)).foregroundColor(Ink.text)
                    if !note.isEmpty { Text(note).font(.system(size: 10.5)).foregroundColor(Ink.soft).fixedSize(horizontal: false, vertical: true).multilineTextAlignment(.leading) }
                }
                Spacer(minLength: 0)
                if on { Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).foregroundColor(Ink.mint) }
            }
            .padding(.horizontal, 11).padding(.vertical, 9)
            .background(RoundedRectangle(cornerRadius: 11, style: .continuous).fill(on ? Ink.mint.opacity(0.13) : Color.white.opacity(over.it ? 0.11 : 0.055)))
            .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).strokeBorder(on ? Ink.mint.opacity(0.7) : .clear, lineWidth: 1))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .onHover { over.it = $0 }
        .accessibilityAddTraits(on ? .isSelected : [])
    }
}

struct Dots: View {
    static let inks = ["#FFFFFF", "#101314", "#FF5A52", "#FF9F45", "#FFD84D", "#3DDBA8", "#4AA3FF", "#B07CFF"]
    static let names = ["White", "Black", "Red", "Orange", "Yellow", "Green", "Blue", "Purple"]
    @Binding var value: String
    var body: some View {
        HStack(spacing: 7) {
            ForEach(Self.inks, id: \.self) { ink in
                Button { value = ink } label: {
                    Circle().fill(Color(nsColor: Paint.color(ink))).frame(width: 20, height: 20)
                        .overlay(Circle().strokeBorder(value == ink ? Ink.mint : Color.white.opacity(0.22), lineWidth: value == ink ? 2.5 : 1))
                }
                .buttonStyle(.plain).accessibilityLabel(Self.names[Self.inks.firstIndex(of: ink) ?? 0]).accessibilityAddTraits(value == ink ? .isSelected : [])
            }
            ColorPicker("", selection: Binding(get: { Color(nsColor: Paint.color(value)) }, set: { value = Paint.hex(NSColor($0)) }), supportsOpacity: false).labelsHidden().controlSize(.mini).accessibilityLabel("Another colour")
        }
    }
}

/// A line of text to type. It counts as one change until it is left.
struct Field: View {
    let hint: String
    @Binding var text: String
    /// True when the user wants to type here now.
    @Binding var asked: Bool
    @FocusState private var types: Bool
    var body: some View {
        TextField(hint, text: $text, axis: .vertical).focused($types).onChange(of: asked) { take() }.onAppear { take() }.textFieldStyle(.plain).font(.system(size: 12.5)).lineLimit(1...4).padding(9)
            .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(Color.white.opacity(0.07)))
    }
    private func take() { if asked { DispatchQueue.main.async { (types, asked) = (true, false) } } }
}
