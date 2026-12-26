// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What is said, word by word, with Apple's speech model on this Mac. It needs macOS 26; the model for a language comes from Apple, once.

import AVFoundation
import Speech

enum Hearing {
    static var can: Bool {
        #if compiler(>=6.2)
        if #available(macOS 26, *) { return SpeechTranscriber.isAvailable }
        #endif
        return false
    }

    /// The languages it knows: ("en_US", "English (United States)").
    static func languages() async -> [(String, String)] {
        #if compiler(>=6.2)
        if #available(macOS 26, *) {
            return await SpeechTranscriber.supportedLocales.map { ($0.identifier, Locale.current.localizedString(forIdentifier: $0.identifier) ?? $0.identifier) }.sorted { $0.1 < $1.1 }
        }
        #endif
        return []
    }

    static func usual() async -> String {
        #if compiler(>=6.2)
        if #available(macOS 26, *) {
            if let own = await SpeechTranscriber.supportedLocale(equivalentTo: Locale.current) { return own.identifier }
            let known = await SpeechTranscriber.supportedLocales.map(\.identifier), speaks = Locale.preferredLanguages.first.map { String($0.prefix(2)) } ?? "en"
            return known.first { $0.hasPrefix(speaks) } ?? "en_US"
        }
        #endif
        return "en_US"
    }

    /// `far`: how much is done, or nil while the model is fetched.
    static func words(_ url: URL, language: String, far: @escaping @Sendable (Double?) -> Void) async throws -> [Word] {
        #if compiler(>=6.2)
        if #available(macOS 26, *) {
            let temp = FileManager.default.temporaryDirectory.appendingPathComponent("mint-studio-words-\(UUID().uuidString).wav")
            defer { try? FileManager.default.removeItem(at: temp) }
            try await Pcm.write(url, to: temp, channels: 1)
            guard let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale(identifier: language)) else { throw Trouble("This language isn't there yet.") }
            let model = SpeechTranscriber(locale: locale, transcriptionOptions: [], reportingOptions: [], attributeOptions: [.audioTimeRange])
            if let fetch = try await AssetInventory.assetInstallationRequest(supporting: [model]) {
                far(nil)
                do { try await fetch.downloadAndInstall() } catch { throw Trouble("Apple's model for this language couldn't be fetched. Are you online?") }
            }
            let file = try AVAudioFile(forReading: temp), long = Double(file.length) / file.processingFormat.sampleRate, hearing = SpeechAnalyzer(modules: [model])
            let listening = Task { () throws -> [Word] in
                var out: [Word] = []
                for try await said in model.results {
                    for run in said.text.runs {
                        guard let range = run.audioTimeRange else { continue }
                        out += Self.apart(String(said.text[run.range].characters), from: range.start.seconds, to: range.end.seconds)
                    }
                    far(min(0.99, (out.last?.to ?? 0) / max(long, 0.1)))
                }
                return out
            }
            do {
                try await withTaskCancellationHandler {
                    if let last = try await hearing.analyzeSequence(from: file) { try await hearing.finalizeAndFinish(through: last) } else { await hearing.cancelAndFinishNow() }
                } onCancel: { listening.cancel(); Task { await hearing.cancelAndFinishNow() } }
            } catch { listening.cancel(); throw error }
            let words = try await listening.value
            try Task.checkCancellation()
            return tidy(words)
        }
        #endif
        throw Trouble("Captions need macOS 26 or newer.")
    }

    /// One piece may hold several words, or a full stop alone.
    static func apart(_ text: String, from: Double, to: Double) -> [Word] {
        let parts = text.split(whereSeparator: \.isWhitespace).map(String.init), all = max(1, parts.reduce(0) { $0 + $1.count })
        var at = from
        return parts.map { part in
            let long = (to - from) * Double(part.count) / Double(all)
            defer { at += long }
            return Word(from: at, to: at + long, text: part)
        }
    }

    static func tidy(_ words: [Word]) -> [Word] {
        var out: [Word] = []
        for word in words.sorted(by: { $0.from < $1.from }) {
            if let last = out.last, word.text.allSatisfy({ $0.isPunctuation }) { out[out.count - 1].text = last.text + word.text; continue }
            out.append(word)
        }
        for n in out.indices.dropLast() where out[n].to > out[n + 1].from { out[n].to = max(out[n].from + 0.02, out[n + 1].from) }
        return out
    }

    private static let empties: Set<String> = ["um", "uh", "umm", "uhh", "uhm", "erm", "er", "hmm", "mhm", "mm", "eh", "äh", "ähm", "öh", "euh", "ehm", "अं", "उम"]

    static func isEmpty(_ word: Word) -> Bool { empties.contains(word.text.lowercased().trimmingCharacters(in: .punctuationCharacters)) }

    /// The moments of the "um"s, up to the next word.
    static func fillers(_ words: [Word]) -> [Stretch] {
        words.indices.filter { isEmpty(words[$0]) }.map { n in
            let from = n > 0 ? max(words[n - 1].to, words[n].from - 0.03) : words[n].from
            let to = n + 1 < words.count ? min(words[n + 1].from, words[n].to + 0.12) : words[n].to
            return from...max(from, to)
        }
    }
}
