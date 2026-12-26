// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// One picture or recording that was taken, for as long as its card or its window is there.

import AppKit

@MainActor
final class Shot {
    enum After: String { case both, copy, save }
    let isFilm: Bool, unit: CGFloat, screen: NSScreen?
    private(set) var file: URL?                      // where the user finds it; nil: only copied
    private(set) var first: URL?                     // the picture as it was taken, in our own folder: once it was changed, or was never saved
    var sheet = Sheet(), small: CGImage?, words = "", seconds = 0.0, size = CGSize.zero
    private let home: URL
    private var fresh: CGImage?
    private(set) var isSaving = false                // what was drawn isn't in its file yet
    var seeks = false                                // private things are looked for in it
    private(set) var began = -1                      // the clipboard's count when saving began; -1: it isn't for the clipboard
    private var order = 0                            // which one was taken later
    private static var count = 0, ours: (board: NSPasteboard.Name, count: Int, order: Int)?         // what Mint put on the clipboard by itself, and for which picture
    private var copied: Int?                         // the clipboard's count when this picture was put on it
    static let linger = 60.0                         // s; a picture that was dragged somewhere may still be on its way there

    init(unit: CGFloat, screen: NSScreen?, home: URL) { (isFilm, self.unit, self.screen, self.home) = (false, max(1, unit), screen, home) }
    init(film: URL, screen: NSScreen?, home: URL, seconds: Double) { (isFilm, unit, self.screen, self.home, file, self.seconds) = (true, 1, screen, home, film, seconds) }

    /// The file to drag, to open, to show.
    var now: URL? { behind ? edited : file ?? edited ?? first }
    private var edited: URL?
    private(set) var behind = false                         // the file couldn't be changed: it isn't what the user sees any more

    /// Is it still the newest thing on the clipboard?
    func isOn(_ board: NSPasteboard = .general) -> Bool { copied == board.changeCount }
    /// Onto the clipboard. If it changes while it is still there, the new one takes its place: an older one may show what is hidden by now.
    func copy(_ png: Data, to board: NSPasteboard = .general) {
        Keep.copy(png, to: board)
        copied = board.changeCount
        Shot.ours = nil
    }
    /// Nothing was copied since this picture was taken, but an older picture of ours.
    func mayCopy(_ board: NSPasteboard = .general) -> Bool {
        guard began >= 0, began != board.changeCount else { return began >= 0 }
        return Shot.ours.map { $0.board == board.name && $0.count == board.changeCount && $0.order < order } ?? false
    }

    /// Into the clipboard, into a file, or both. -> what to say, and whether it worked.
    /// `copies`: not onto the clipboard if it is false, whatever `after` says: there is something newer on it.
    func keep(_ image: CGImage, _ after: After, copies: Bool = true, folder: URL? = nil, board: NSPasteboard = .general) async -> (String, Bool) {
        (isSaving, fresh) = (true, image)
        defer { (isSaving, fresh) = (false, nil) }
        let unit = unit
        // (what was copied while the picture was made is newer)
        began = copies ? board.changeCount : -1
        if copies { Shot.count += 1; order = Shot.count }                       // (what is hidden in an older one doesn't make it newer)
        let order = order
        func goesOn() -> Bool { after != .save && mayCopy(board) || isOn(board) }
        size = CGSize(width: image.width, height: image.height)
        small = Keep.small(image, most: 480)
        guard let png = await Task.detached(priority: .userInitiated, operation: { Keep.png(image, unit: unit) }).value else { return ("The picture couldn't be made", false) }
        var said = "", good = true
        if after != .copy || file != nil {
            do {
                try write(png, copied: goesOn(), folder: folder)
                (said, behind) = ("Saved", false)
            } catch {
                (behind, good) = (file != nil, false)
                said = file != nil ? "The saved file couldn't be changed: it is as it was" : "Couldn't save it in \((folder ?? Keep.folder()).lastPathComponent)"
            }
        }
        if file == nil || behind {
            do { try park(png); if file == nil { behind = false } } catch {
                // (then there is nothing to drag: the picture as it was may show what is hidden by now)
                (edited, behind, good) = (nil, true, false)
                if said.isEmpty { said = "The picture couldn't be kept" }
            }
        }
        if goesOn() || copies && !good { copy(png, to: board); Shot.ours = (board.name, board.changeCount, order); said = good ? (said.isEmpty ? "Copied" : "Copied and saved") : said + ". It is copied" }
        if said.isEmpty { said = "Not copied: there is something newer" }
        return (said, good)
    }

    private func write(_ png: Data, copied: Bool, folder: URL?) throws {
        if let file, FileManager.default.fileExists(atPath: file.path) {
            if first == nil {                        // the first change: the picture as it was stays with us until its card has gone
                let kept = place()
                try FileManager.default.copyItem(at: file, to: kept)
                first = kept
            }
            return try Keep.write(png, to: file, over: true, copied: copied)
        }
        file = try Keep.add(png, in: folder ?? file?.deletingLastPathComponent() ?? Keep.folder(), copied: copied)
    }

    /// Never saved for the user: a copy of ours, to drag and to mark up.
    private func park(_ png: Data) throws {
        let url = place()
        try png.write(to: url, options: .atomic)
        if first == nil, file == nil { first = url } else {
            if let edited { try? FileManager.default.removeItem(at: edited) }
            edited = url
        }
    }
    /// A picture from somewhere else, to be marked up: nothing is saved for the user yet.
    func hold(_ image: CGImage) -> Bool {
        size = CGSize(width: image.width, height: image.height)
        guard let png = Keep.png(image, unit: unit) else { return false }
        return (try? park(png)) != nil
    }
    private func place() -> URL {
        try? FileManager.default.createDirectory(at: home, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        return Keep.free("Screenshot \(UUID().uuidString.prefix(8))", "png", in: home)
    }

    /// The app has to end while a new picture is on its way: it is put down as it is, for the program that saves it.
    func hurry() {
        guard source == nil, let fresh else { return }
        let url = place().deletingPathExtension().appendingPathExtension("tiff")
        if Keep.raw(fresh, to: url) { first = url }
    }

    /// The picture before anything was drawn on it.
    func original() -> CGImage? { source.flatMap(Keep.open) }
    var source: URL? { first ?? file }

    /// Its card has gone: what we kept for it goes too.
    func forget() {
        let ours = [first, edited].compactMap { $0 }
        (first, edited) = (nil, nil)
        guard !ours.isEmpty else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + Shot.linger) { ours.forEach { try? FileManager.default.removeItem(at: $0) } }
    }
    func moved(to url: URL) { file = url }
}
