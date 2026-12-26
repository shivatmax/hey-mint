// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Pictures of what will come out: one frame, or a few seconds with the real settings. The engine makes both, so they show exactly what the
// new video will look like, whatever kind of file the old one is.

import AVFoundation
import AppKit

/// The last question counts: a new one ends the one before.
@MainActor
final class Pictures {
    private var run: Run?, room: URL?, asked = 0
    private(set) var isBusy = false

    func cancel() {
        asked += 1
        run?.cancel()
        run = nil
        clean()
        isBusy = false
    }

    private func clean() {
        if let room { try? FileManager.default.removeItem(at: room) }
        room = nil
    }

    private static func quick(_ plan: Plan, wide: Int) -> Plan {
        var out = plan
        out.send = 0
        out.recipe.home = "mp4"
        out.recipe.coderID = "vt_h264"                       // (another one first, so that x264 starts afresh)
        out.recipe.coderID = "x264"
        (out.recipe.speed, out.recipe.quality, out.recipe.byQuality, out.recipe.twice) = ("ultrafast", 20, true, false)
        (out.recipe.rate, out.recipe.steady, out.recipe.telecine) = ("", false, false)
        let most = out.recipe.most
        out.recipe.most = (most.wide > 0 ? min(most.wide, wide) : wide, most.high > 0 ? min(most.high, wide) : wide)
        out.sounds = []
        out.lines = out.lines.filter(\.burned)
        out.chapters = nil
        return out
    }

    /// The frame at `at` seconds, as the new video will show it.
    func still(_ item: Item, at: Double, wide: Int, _ then: @escaping (NSImage?) -> Void) {
        guard let film = item.film, let plan = item.plan else { return }
        var bright = Pictures.quick(plan, wide: wide)
        if film.bright { bright.recipe.plain = true }        // (a still of HDR on a normal picture)
        let spot = min(max(0, at), max(0, film.seconds - 0.3))
        make(item, bright, film, at: spot - plan.from, long: 0.25) { file in
            guard let file else { return then(nil) }
            Pictures.first(file, then)
        }
    }

    /// A few seconds from `at`: with the real settings, or as it is now (`before`). -> a file macOS can play, and how big the real one was.
    func piece(_ item: Item, at: Double, long: Double, before: Bool, _ then: @escaping (URL?, Int64) -> Void) {
        guard let film = item.film, var plan = item.plan else { return }
        if before {
            plan = Pictures.quick(plan, wide: 1920)
            (plan.recipe.quality, plan.recipe.noise, plan.recipe.sharp, plan.recipe.blocks, plan.recipe.edges) = (14, "off", "off", "off", "off")
            (plan.recipe.bands, plan.recipe.gray, plan.recipe.stripes, plan.recipe.plain, plan.lines) = (false, false, "off", false, [])
            (plan.recipe.turn, plan.recipe.mirror, plan.recipe.cut, plan.frame) = (0, false, 2, 0)
            let track = item.plan?.picks(film).first?.number ?? film.sounds.first?.number
            plan.sounds = track.map { [Pick(number: $0)] } ?? []
        } else if plan.send > 0 {
            guard let ready = plan.ready(film) else { return then(nil, 0) }
            plan.recipe = ready
            plan.recipe.twice = false
            plan.send = 0
        }
        let plays = ["mp4", "mov"].contains(plan.recipe.home) && ["x264", "x265", "x265_10bit", "vt_h264", "vt_h265", "vt_h265_10bit", "vt_prores"].contains(plan.recipe.coderID)
        make(item, plan, film, at: at - plan.from, long: long) { [weak self] file in
            guard let self, let file else { return then(nil, 0) }
            let size = Videos.size(file.path)
            plays ? then(file, size) : self.playable(file) { then($0, size) }
        }
    }

    /// The same in a kind that macOS plays.
    private func playable(_ file: URL, _ then: @escaping (URL?) -> Void) {
        let now = asked, out = FileManager.default.temporaryDirectory.appendingPathComponent("mint-video-piece-\(UUID().uuidString).mp4")
        isBusy = true
        run = Run(["-i", file.path, "-o", out.path, "-e", "x264", "--encoder-preset", "ultrafast", "-q", "14", "--crop", "0:0:0:0", "--min-duration", "0",
                   "--previews", "2:0", "-E", "ca_aac", "-s", "none"], block: { _, _ in }, done: { [weak self] well, _ in
            try? FileManager.default.removeItem(at: file)
            guard let self, self.asked == now else { return }
            self.run = nil
            self.isBusy = false
            then(well ? out : nil)
        })
    }

    private func make(_ item: Item, _ plan: Plan, _ film: Film, at: Double, long: Double, _ then: @escaping (URL?) -> Void) {
        cancel()
        let now = asked, room = FileManager.default.temporaryDirectory.appendingPathComponent("mint-video-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: room, withIntermediateDirectories: true)
        let out = room.appendingPathComponent("piece.\(plan.recipe.home)")
        guard let words = try? plan.words(item.path, film, room: room, sample: (at, long)) else {
            try? FileManager.default.removeItem(at: room)
            return then(nil)
        }
        self.room = room
        isBusy = true
        run = Run(words + ["-o", out.path], block: { _, _ in }, done: { [weak self] well, _ in
            guard let self, self.asked == now else { return }
            self.run = nil
            self.isBusy = false
            guard well, Videos.size(out.path) > 0 else { self.clean(); return then(nil) }
            let kept = FileManager.default.temporaryDirectory.appendingPathComponent("mint-video-piece-\(UUID().uuidString).\(plan.recipe.home)")
            let moved = (try? FileManager.default.moveItem(at: out, to: kept)) != nil
            self.clean()
            then(moved ? kept : nil)
        })
    }

    /// The first picture of a small file, which is thrown away.
    private static func first(_ file: URL, _ then: @escaping (NSImage?) -> Void) {
        let maker = AVAssetImageGenerator(asset: AVURLAsset(url: file))
        maker.appliesPreferredTrackTransform = true
        maker.requestedTimeToleranceAfter = .positiveInfinity
        maker.generateCGImageAsynchronously(for: .zero) { image, _, _ in
            try? FileManager.default.removeItem(at: file)
            DispatchQueue.main.async { MainActor.assumeIsolated { then(image.map { NSImage(cgImage: $0, size: NSSize(width: $0.width, height: $0.height)) }) } }
        }
    }

    /// For the list, so that a long one doesn't hold a big picture of every video.
    static func small(_ image: NSImage) -> NSImage {
        guard image.size.width > 0, image.size.height > 0 else { return image }
        let part = min(1, 160 / image.size.width, 160 / image.size.height), box = NSSize(width: image.size.width * part, height: image.size.height * part)
        guard let bits = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: max(1, Int(box.width)), pixelsHigh: max(1, Int(box.height)), bitsPerSample: 8, samplesPerPixel: 4,
                                          hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return image }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bits)
        image.draw(in: NSRect(origin: .zero, size: box))
        NSGraphicsContext.restoreGraphicsState()
        let out = NSImage(size: box)
        out.addRepresentation(bits)
        return out
    }

    /// What a crash left.
    static func sweep() {
        let place = FileManager.default.temporaryDirectory
        for name in (try? FileManager.default.contentsOfDirectory(atPath: place.path)) ?? [] where name.hasPrefix("mint-video-") {
            try? FileManager.default.removeItem(at: place.appendingPathComponent(name))
        }
    }
}
