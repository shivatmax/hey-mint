// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// A recording that is being made: the line round it, the time, and Stop. The work is done by a program of its own (Film.swift), so a
// recording is whole even if this one ends.

import AppKit

@MainActor
final class Rec {
    enum End { case done(URL, Double, whole: Bool), nothing(String) }
    static let most = 2 * 3600.0
    let screen: NSScreen
    private let outline: Outline?, panel = GlassPanel(), dot = CALayer(), time = label("0:00", size: 13, weight: .semibold)
    private let process = Process(), input = Pipe(), output = Pipe(), file: URL, began = Date()
    private var timer: Timer?, started: Date?, done: ((End) -> Void)?, stops = false
    private var stopButton: Soft?

    /// Where recordings are made, until they are whole.
    static func place(_ home: URL) -> URL { home.appendingPathComponent("film-\(UUID().uuidString.prefix(8)).mp4") }

    init(_ picked: Picked, home: URL, show: Bool = true) {
        screen = picked.still.screen
        let whole = picked.area.width >= screen.frame.width - 1 && picked.area.height >= screen.frame.height - 1
        outline = whole ? nil : Outline(screen.place(picked.area), color: Look.red)
        try? FileManager.default.createDirectory(at: home, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        file = Rec.place(home)
        layOut(picked.area, show)
    }

    var view: NSView { panel.glass }             // (for the checks)
    private func layOut(_ area: CGRect, _ show: Bool) {
        let glass = panel.glass, stop = Soft.make("Stop", symbol: "stop.fill", hint: "Stop recording") { [weak self] in self?.stop() }
        dot.frame = CGRect(x: 16, y: 16, width: 10, height: 10)
        (dot.cornerRadius, dot.backgroundColor) = (5, Look.red.cgColor)
        glass.layer?.addSublayer(dot)
        time.stringValue = "Starting…"
        time.font = .monospacedDigitSystemFont(ofSize: 13, weight: .semibold)
        time.frame = NSRect(x: 34, y: 12, width: 70, height: 17)
        stop.setFrameOrigin(NSPoint(x: 106, y: 7))
        glass.addSubview(time)
        glass.addSubview(stop)
        stopButton = stop
        glass.layer?.cornerRadius = 21
        let wide = stop.frame.maxX + 8, place = screen.place(area), room = screen.visibleFrame
        let y = place.minY - 52 > room.minY ? place.minY - 52 : room.minY + 14
        let frame = NSRect(x: min(max(place.midX - wide / 2, room.minX + 10), room.maxX - wide - 10).rounded(), y: y, width: wide, height: 42)
        guard show else { return panel.setFrame(frame, display: false) }
        outline?.orderFrontRegardless()
        panel.show(frame)
    }

    func start(area: CGRect, sound: Bool, pointer: Bool, _ done: @escaping (End) -> Void) {
        self.done = done
        process.executableURL = Job.program
        process.arguments = ["--job"] + Film.Order.words(file, display: screen.display, area: area, hiding: Grab.ours, sound: sound, pointer: pointer, seconds: Rec.most)
        (process.standardInput, process.standardOutput, process.standardError) = (input, output, FileHandle.nullDevice)
        let reading = output.fileHandleForReading
        do { try process.run() } catch { return end("The recording couldn't start") }
        try? output.fileHandleForWriting.close()
        Thread.detachNewThread { [weak self] in
            var said = ""
            while case let data = reading.availableData, !data.isEmpty {
                said += String(decoding: data, as: UTF8.self)
                while let cut = said.firstIndex(of: "\n") {
                    let line = String(said[..<cut])
                    said = String(said[said.index(after: cut)...])
                    DispatchQueue.main.async { MainActor.assumeIsolated { self?.heard(line) } }
                }
            }
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.heard("") } }
        }
    }

    private func heard(_ line: String) {
        switch line {
        case "started":
            started = Date()
            tick()
            let timer = Timer(timeInterval: 1, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.tick() } }
            timer.tolerance = 0.05
            RunLoop.main.add(timer, forMode: .common)
            self.timer = timer
        case "done": end(nil)
        case "nothing": end("Nothing was recorded")
        default: end("The recording ended with an error")                  // failed …, or its output closed without a word
        }
    }
    private func tick() {
        guard let started else { return }
        let seconds = Int(Date().timeIntervalSince(started))
        time.stringValue = seconds >= 3600 ? String(format: "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60) : Thumb.time(Double(seconds))
        if !Look.calm { dot.opacity = seconds % 2 == 0 ? 1 : 0.35 }
    }

    /// It stops when its input closes, and says when the file is whole.
    func stop() {
        guard !stops else { return }
        stops = true
        timer?.invalidate()
        time.stringValue = "Saving…"
        stopButton?.isEnabled = false
        try? input.fileHandleForWriting.close()
    }

    private func end(_ wrong: String?) {
        guard let done else { return }
        self.done = nil
        timer?.invalidate()
        outline?.orderOut(nil)
        panel.hide()
        panel.contentView = nil
        try? input.fileHandleForWriting.close()
        // It broke off: what is there is given all the same.
        let there = ((try? file.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0) > 4096
        done(wrong == nil || started != nil && there ? .done(file, Date().timeIntervalSince(started ?? began), whole: wrong == nil) : .nothing(wrong ?? ""))
    }

    /// Recordings whose app ended before they were put in their place.
    nonisolated static func rescue(_ home: URL, to folder: URL, before: Date = .distantFuture) -> Int {
        let all = ((try? FileManager.default.contentsOfDirectory(at: home, includingPropertiesForKeys: [.fileSizeKey, .creationDateKey])) ?? []).filter { ((try? $0.resourceValues(forKeys: [.creationDateKey]))?.creationDate ?? .distantPast) < before }
        let left = all.filter { $0.pathExtension == "mp4" && $0.lastPathComponent.hasPrefix("film-") }
        all.filter { !left.contains($0) }.forEach { try? FileManager.default.removeItem(at: $0) }
        return left.filter { url in
            guard ((try? url.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0) > 4096 else { try? FileManager.default.removeItem(at: url); return false }
            return (try? put(url, in: folder)) != nil
        }.count
    }
    /// Not on the main thread: to another disk it is copied, and that takes as long as it takes. Under a hidden name until it is whole.
    nonisolated static func put(_ film: URL, in folder: URL, ending: String = "mp4", name: String = Keep.name("Screen Recording")) throws -> URL {
        var from = film
        if disk(film) != disk(folder) {
            from = folder.appendingPathComponent(".mint-shot-\(UUID().uuidString.prefix(8)).\(ending)")
            do { try FileManager.default.copyItem(at: film, to: from) } catch { try? FileManager.default.removeItem(at: from); throw error }
        }
        defer { if from != film { try? FileManager.default.removeItem(at: from) } }
        for _ in 0..<5 {
            let to = Keep.free(name, ending, in: folder)
            do { try FileManager.default.moveItem(at: from, to: to) } catch CocoaError.fileWriteFileExists { continue }
            if from != film { try? FileManager.default.removeItem(at: film) }
            return to
        }
        throw CocoaError(.fileWriteUnknown)
    }
    nonisolated private static func disk(_ url: URL) -> dev_t? { var about = stat(); return stat(url.path, &about) == 0 ? about.st_dev : nil }
}
