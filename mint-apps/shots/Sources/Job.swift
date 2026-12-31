// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// Work that is done by this same program, started once more with --job. It ends with its work; a recording and a GIF
// also when the app does.

import AppKit

enum Job {
    /// For main.swift: does the job and never comes back.
    static func run(_ words: [String]) -> Never {
        signal(SIGPIPE, SIG_IGN)
        switch words.first {
        case "read":
            let correct = words.contains("--correct")
            guard let image = take() else { exit(2) }
            Task.detached {
                guard let reading = await Read.all(image, correct: correct) else { exit(1) }
                try? FileHandle.standardOutput.write(contentsOf: reading.json)          // (the app may have gone)
                exit(0)
            }
        case "film":
            guard let order = Film.Order(words) else { exit(2) }
            Film.start(order)
        case "gif":
            guard words.count == 3 else { exit(2) }
            Thread.detachNewThread { _ = FileHandle.standardInput.readDataToEndOfFile(); exit(3) }          // the app has gone, or doesn't want it any more
            Task.detached { exit(await Gif.make(from: URL(fileURLWithPath: words[1]), to: URL(fileURLWithPath: words[2])) ? 0 : 1) }
        case "save":
            guard let order = try? JSONDecoder().decode(Late.self, from: FileHandle.standardInput.readDataToEndOfFile()) else { exit(2) }
            Task { @MainActor in exit(await order.save() ? 0 : 1) }
        default: exit(2)
        }
        RunLoop.main.run()
        exit(0)
    }

    // A picture goes in as its width, its height and its bytes.
    private static func take() -> CGImage? {
        let data = FileHandle.standardInput.readDataToEndOfFile()
        guard data.count > 8 else { return nil }
        let (wide, high) = data.withUnsafeBytes { (Int($0.loadUnaligned(fromByteOffset: 0, as: UInt32.self)), Int($0.loadUnaligned(fromByteOffset: 4, as: UInt32.self))) }
        guard wide > 0, high > 0, wide < 40_000, high < 40_000, data.count == 8 + wide * high * 4, let provider = CGDataProvider(data: data.dropFirst(8) as CFData) else { return nil }
        return CGImage(width: wide, height: high, bitsPerComponent: 8, bitsPerPixel: 32, bytesPerRow: wide * 4, space: Bits.space, bitmapInfo: Bits.info, provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent)
    }

    private static func send(_ image: CGImage, _ to: FileHandle) {
        guard let bytes = Bits.bytes(image) else { return }                  // (a picture that isn't whole is not taken)
        var head = Data()
        for n in [UInt32(image.width), UInt32(image.height)] { withUnsafeBytes(of: n) { head.append(contentsOf: $0) } }
        try? to.write(contentsOf: head)
        bytes.withUnsafeBytes { all in
            var at = 0
            while at < all.count {
                let sent = Darwin.write(to.fileDescriptor, all.baseAddress! + at, min(1 << 20, all.count - at))
                if sent <= 0 { break }
                at += sent
            }
        }
    }

    /// How long reading may take: a long page has far more to read, the Mac may be busy, and the first time takes a minute (Ready).
    static func patience(_ image: CGImage) -> Double { 180 + Double(image.width * image.height) / 1_000_000 }

    /// The words in a picture. nil: it couldn't be read.
    static func read(_ image: CGImage, correct: Bool, seconds: Double? = nil) async -> Reading? {
        await withCheckedContinuation { done in
            DispatchQueue.global(qos: .userInitiated).async {
                let (process, input, output) = (Process(), Pipe(), Pipe())
                process.executableURL = Job.program
                process.arguments = ["--job", "read"] + (correct ? ["--correct"] : [])
                (process.standardInput, process.standardOutput, process.standardError) = (input, output, FileHandle.nullDevice)
                do { try process.run() } catch { return done.resume(returning: nil) }
                let late = DispatchWorkItem { process.terminate() }
                DispatchQueue.global().asyncAfter(deadline: .now() + (seconds ?? Job.patience(image)), execute: late)
                send(image, input.fileHandleForWriting)
                try? input.fileHandleForWriting.close()
                let data = output.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                late.cancel()
                let reading = Reading(data)
                if reading != nil { DispatchQueue.main.async { MainActor.assumeIsolated { Ready.done() } } }
                done.resume(returning: reading)
            }
        }
    }

    nonisolated(unsafe) static var program = Bundle.main.executableURL ?? URL(fileURLWithPath: CommandLine.arguments[0])        // (the checks put their own here)
}

/// A drawing that wasn't in its file yet when the app had to end. Making the file of a long page takes longer than there is left then, so the other
/// program does all of it: it gets the place of the picture as it was, and what is drawn on it.
struct Late: Codable {
    let picture: URL, unit: Double, sheet: Sheet, folder: URL, over: URL?, after: String
    var hides = false, count: Int?                  // look for private things first; the clipboard's count: something newer stays on it

    /// false: it couldn't be handed over.
    @MainActor
    static func start(_ shot: Shot, _ sheet: Sheet, over: URL?, after: Shot.After, folder: URL, hides: Bool = false) -> Bool {
        guard let picture = shot.source, let order = try? JSONEncoder().encode(Late(picture: picture, unit: Double(shot.unit), sheet: sheet, folder: folder, over: over, after: after.rawValue, hides: hides, count: NSPasteboard.general.changeCount)) else { return false }
        let (process, input) = (Process(), Pipe())
        process.executableURL = Job.program
        process.arguments = ["--job", "save"]
        (process.standardInput, process.standardOutput, process.standardError) = (input, FileHandle.nullDevice, FileHandle.nullDevice)
        guard (try? process.run()) != nil else { return false }
        try? input.fileHandleForWriting.write(contentsOf: order)
        try? input.fileHandleForWriting.close()
        return true
    }

    @MainActor
    func save(_ board: NSPasteboard = .general, read: (CGImage) async -> Reading? = { await Read.all($0, correct: false) }) async -> Bool {
        guard let image = Keep.open(picture) else { return false }
        var sheet = sheet, isSafe = true
        if hides { if let reading = await read(image) { sheet = Editor.cover(reading.hide, on: sheet) } else { isSafe = false } }
        guard let after = Shot.After(rawValue: after), let done = Painter(image: image, unit: unit).result(sheet), let png = Keep.png(done, unit: unit) else { return false }
        var good = true
        if !isSafe {                                    // Nobody is there to be told: so the names say it, also that of the file there was. (It stays as it is.)
            let note = "nothing is hidden"
            if after != .copy || over != nil { _ = try? Keep.add(png, in: over?.deletingLastPathComponent() ?? folder, copied: false, note: note) }
            if let over { Keep.note(note, on: over) }
            return false
        }
        if after != .copy || over != nil {
            do { if let over { try Keep.write(png, to: over, over: true, copied: after != .save) } else { _ = try Keep.add(png, in: folder, copied: after != .save) } } catch { good = false }
        }
        if after != .save || !good, count == nil || count == board.changeCount { Keep.copy(png, to: board) }
        return good
    }
}

/// macOS makes its text reader ready for every new program, once: that takes up to a minute, or more on a busy Mac. So it is done right after the app
/// was installed or updated, in the background, and not when the user waits for it.
@MainActor
enum Ready {
    private static var mark: URL?, isOn = false
    /// This program, on this macOS.
    private static var name: String {
        let made = (try? FileManager.default.attributesOfItem(atPath: Job.program.path)[.modificationDate]) as? Date
        return "\(ProcessInfo.processInfo.operatingSystemVersionString) \(Int(made?.timeIntervalSince1970 ?? 0))"
    }
    static var isReady: Bool { mark.map { (try? String(contentsOf: $0, encoding: .utf8)) == name } ?? true }
    /// What to say while it reads.
    static func words(_ usual: String) -> String { isReady ? usual : "The first time takes about a minute…" }

    static func start(_ mark: URL, after seconds: Double = 15) {
        self.mark = mark
        guard !isReady else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { MainActor.assumeIsolated {
            guard !isReady, !isOn, let page = page() else { return }
            isOn = true
            Task { _ = await Job.read(page, correct: true); isOn = false }
        } }
    }
    static func done() { if let mark, !isReady { try? name.write(to: mark, atomically: true, encoding: .utf8) } }

    /// Something to read. (Without words on it macOS makes only half of it ready.)
    private static func page() -> CGImage? {
        guard let context = Bits.context(600, 120) else { return nil }
        context.setFillColor(gray: 1, alpha: 1)
        context.fill(CGRect(x: 0, y: 0, width: 600, height: 120))
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(cgContext: context, flipped: false)
        ("Hello, this is a page 123" as NSString).draw(at: NSPoint(x: 30, y: 40), withAttributes: [.font: NSFont.systemFont(ofSize: 32), .foregroundColor: NSColor.black])
        NSGraphicsContext.restoreGraphicsState()
        return context.makeImage()
    }
}
