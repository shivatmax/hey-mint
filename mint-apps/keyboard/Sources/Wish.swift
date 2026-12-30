// SPDX-License-Identifier: GPL-3.0-or-later
import Foundation

/// What a sentence asks for: a keyboard by its name, a volume, silence. nil is "none of these", and then Mint says what there is.
enum Wish: Equatable {
    case board(Board), level(Double), by(Double), silent(Bool), mouse

    /// Words as they are compared: small letters, no accents, no "s" at the end ("clicks" is Click, "clickety" isn't).
    private static func parts(_ words: String) -> [String] {
        let low = words.lowercased().folding(options: .diacriticInsensitive, locale: nil).replacingOccurrences(of: "'", with: "").replacingOccurrences(of: "’", with: "")
        return low.split { !$0.isLetter && !$0.isNumber }.map { one in one.count > 3 && one.hasSuffix("s") && !one.hasSuffix("ss") ? String(one.dropLast()) : String(one) }
    }
    /// The one whose whole name was said and where, the longest first: "music box" before "box".
    private static func named(_ boards: [Board], _ heard: [String]) -> (board: Board, at: Range<Int>)? {
        var best: (board: Board, at: Range<Int>)?
        for board in boards {
            let name = parts(board.name)
            guard !name.isEmpty, name.count <= heard.count, !(name.count == 1 && orders.contains(name[0])),
                  let from = (0...(heard.count - name.count)).first(where: { heard[$0...].starts(with: name) }) else { continue }
            if board.name.count > best?.board.name.count ?? 0 { best = (board, from ..< from + name.count) }
        }
        return best
    }

    private static func good(_ heard: [String]) -> [String] { heard.filter { $0.count >= 4 && !filler.contains($0) } }
    private static func begun(_ boards: [Board], _ heard: [String]) -> Board? {
        let good = good(heard)
        return boards.first { board in parts(board.name).contains { name in good.contains { name.hasPrefix($0) } } }
    }

    private static let mode = "(silent|quiet|mute) mode"
    private static let loudAgain = "\\b(turn|switch) off (the )?(keyboard |• )?(\(mode)|mute|silence|silent(?! (key|keyboard|one|switch|switche|sound|click|clicking|typing)\\b))\\b|\\b(turn|switch) (the )?(\(mode)|mute|silence) off\\b|\\b\(mode) (off|disable)\\b|\\b(disable|stop) (the )?(\(mode)|mute)\\b|\\bno more silence\\b|^mute off$"

    /// A keyboard called only this can't be asked for by voice: the word means what it says.
    private static let orders: Set<String> = ["on", "off", "no", "not", "stop", "mute", "unmute", "quiet", "silent", "silence", "up", "down", "louder", "quieter", "softer", "lower", "the", "a"]
    private static let not: Set<String> = ["not", "dont", "never", "isnt", "without", "wont", "doesnt"], choose: Set<String> = ["use", "switch", "change", "set", "play", "choose", "pick", "want", "give", "try", "take", "like", "instead"]
    private static let filler: Set<String> = ["like", "with", "some", "something", "sound", "that", "this", "them", "then", "please", "keyboard", "make", "want", "play", "each", "every", "from", "there", "when", "isnt", "dont", "your", "have", "turn"]

    init?(_ words: String, _ boards: [Board]) {
        // (a comma or a full stop ends a thought: it stays, as a word of its own)
        let thoughts: [[String]] = words.split { ",;.!?:\n".contains($0) }.map { Self.parts(String($0)) }.filter { !$0.isEmpty }
        var heard: [String] = Array(thoughts.joined(separator: [","]))
        guard !heard.isEmpty else { return nil }
        if let same = boards.first(where: { Self.parts($0.name).joined() == Self.parts(words).joined() }), !(heard.count == 1 && Self.orders.contains(heard[0])) { self = .board(same); return }

        // a name someone gave may contain any word ("My keyboard", "Quiet work"): it is one word from here on
        let own = Self.named(boards.filter(\.isOwn), heard)
        if let own { heard.replaceSubrange(own.at, with: ["•"]) }
        func name(in some: [String]) -> Board? { some.contains("•") ? own?.board : Self.named(boards.filter { !$0.isOwn }, some)?.board }
        // "turn off silent mode": the opposite of silence. Only when it is said in one go: with any doubt, silence counts.
        if let found = try? NSRegularExpression(pattern: Self.loudAgain) {
            let said = heard.joined(separator: " ")
            heard = found.stringByReplacingMatches(in: said, range: NSRange(said.startIndex..., in: said), withTemplate: "unmute").split(separator: " ").map(String.init)
        }
        // "change my keyboard to typewriter": the one it should become
        let target = heard.indices.reversed().first { ["to", "like", "with", "into"].contains(heard[$0]) && name(in: Array(heard[$0...])) != nil }
        let board = target.flatMap { name(in: Array(heard[$0...])) } ?? name(in: heard)
        func has(_ some: String...) -> Bool { !Set(heard).isDisjoint(with: some) }
        func before(_ n: Int) -> String { n > 0 ? heard[n - 1] : "" }
        func after(_ n: Int) -> String { n + 1 < heard.count ? heard[n + 1] : "" }

        if has("mouse", "trackpad") { self = .mouse; return }

        /// "there is no sound" is a complaint and no wish.
        func isMissed(_ n: Int) -> Bool {
            let from = heard[..<n].lastIndex(of: ",") ?? 0, to = heard[n...].firstIndex(of: ",") ?? heard.count, thought = Set(heard[from..<to])
            return !thought.isDisjoint(with: ["there", "hear", "why", "have", "get", "got"]) && thought.isDisjoint(with: ["should", "want"])
        }
        /// "don't turn it off", "not so quiet": a word that turns the next into its opposite, with nothing but small words between.
        func turner(_ n: Int) -> Int? {
            let small: Set<String> = ["turn", "switch", "it", "them", "the", "that", "this", "be", "being", "so", "too", "very", "sound", "keyboard", "key", "go", "me", "want", "•", "make", "a", "any", "to", "put", "volume", "typing", "click", "clicking"]
            var at = n - 1
            while at >= 0, small.contains(heard[at]) { at -= 1 }
            return at >= 0 && (Self.not.contains(heard[at]) && before(at) != "why" || heard[at] == "stop" && at < n - 1 && heard[at + 1] == "being") ? at : nil
        }
        func isTurned(_ n: Int) -> Bool { turner(n) != nil }
        /// "don't make a sound" asks for silence; "it doesn't make a sound" is a complaint.
        func isForbidden(_ n: Int) -> Bool {
            guard let at = turner(n), !isMissed(n) else { return false }
            let isDo = heard[at] == "not" && before(at) == "do", who = before(isDo ? at - 1 : at)
            return (isDo || ["dont", "never", "without"].contains(heard[at])) && !["it", "they", "key", "keyboard", "sound", "that", "this", "•"].contains(who)
        }
        /// "why is it silent" asks for nothing; "why is it still on, mute it" does.
        func isAsked(_ n: Int) -> Bool {
            guard let why = heard[..<n].lastIndex(of: "why") else { return false }
            return heard[(why + 1)..<n].allSatisfy { ["is", "are", "it", "the", "this", "still", "so", "sound", "key", "keyboard", "now", "suddenly", "•"].contains($0) }
        }
        let noises: Set<String> = ["more", "sound", "click", "clicking", "clacking", "noise", "typing", "key", "keyboard", "music", "•"]
        let thing: Set<String> = ["one", "board", "keyboard", "switch", "switche", "sound", "key", "click", "clicking", "typing", "typewriter", "piano"]
        /// Whether the word at n asks for silence (true), for the opposite (false) or for neither.
        func silence(_ n: Int) -> Bool? {
            if isAsked(n) { return nil }
            switch heard[n] {
            case "off", "mute", "muted", "silence", "kill", "disable", "hush", "shh", "shush", "quieten", "pause": return !isTurned(n)
            case "shut": return after(n) == "up" ? true : nil
            case "sound", "noise", "hear": return isForbidden(n) ? true : nil
            case "stop": return isTurned(n) || after(n) == "being" ? nil : true
            case "no": return !isMissed(n) && (heard.count == 1 || noises.contains(after(n))) ? true : nil
            case "quiet", "silent":
                if ["too", "so", "les", "less", "more", "very", "enough", "something", "a", "an"].contains(before(n)) || after(n) == "enough" || thing.contains(after(n)) && before(n) != "be" { return nil }
                if isTurned(n) { return before(n) == "being" ? false : nil }
                return true                              // (unless it describes a keyboard, it is a request)
            default: return nil
            }
        }
        var isOn = false
        for n in heard.indices {
            guard let silent = silence(n) else { continue }
            if !silent { isOn = true; continue }
            // "turn it off and use the piano": the later wish counts
            if let from = heard.indices.first(where: { $0 > n && Self.choose.contains(heard[$0]) && !isTurned($0) }) {
                let rest = Array(heard[from...])
                if let next = name(in: rest) ?? Self.begun(boards, rest) { self = .board(next); return }
            }
            self = .silent(true)
            return
        }

        var isRefused = false                                    // "don't turn it up"
        func change() -> Double? {
            // what to do counts before how it is: "it's not loud, turn it up"
            for (n, word) in heard.enumerated() {
                var way: Double?
                switch word {
                case "louder", "increase", "raise": way = 1
                case "quieter", "softer", "lower", "down", "decrease", "reduce": way = -1
                case "up": way = has("set") ? nil : 1
                default: continue
                }
                if let way { if isTurned(n) { isRefused = true } else { return way } }
            }
            for (n, word) in heard.enumerated() {
                let isEnough = after(n) == "enough", isLess = ["les", "less", "too", "so"].contains(before(n)) || isTurned(n), isMuch = before(n) == "more"
                guard isEnough ? isTurned(n) : isLess || isMuch else { continue }
                let more = isEnough || !isLess ? 1.0 : -1.0
                switch word {
                case "loud", "noisy": return more
                case "quiet", "silent", "soft": return -more
                default: continue
                }
            }
            return nil
        }
        let spoken = has("full", "maximum", "max") ? 1 : has("half") ? 0.5 : nil
        let isToWord = heard.indices.contains { heard[$0] == "to" && ["full", "maximum", "max", "half", "zero"].contains(after($0)) }
        let number = heard.lazy.compactMap { Int($0) }.first.map { min(1, max(0, Double($0) / 100)) } ?? (has("zero") ? 0 : has("volume") || heard.count == 1 || isToWord ? spoken : nil)
        let isTo = heard.indices.contains { heard[$0] == "to" && (Int(after($0)) != nil || isToWord) }
        if let up = change() {
            if let number, has("to", "at") { self = .level(number) } else { self = .by(up * (number ?? 0.15)) }
            return
        }
        if isRefused, !has("use", "switch", "change", "choose", "play") { return nil }
        if let number, board == nil || isTo || has("volume", "percent", "level") { self = .level(number); return }
        if has("on") && has("back") { self = .silent(false); return }
        if let board { self = .board(board); return }
        let isLastOn = heard.indices.contains { n in
            heard[n] == "on" && !isTurned(n) && (n == heard.count - 1 || ["turn", "switch"].contains(before(n)) || ["again", "please", "now"].contains(after(n)))
        }
        if isOn || has("unmute", "enable", "start") || isLastOn { self = .silent(false); return }

        // the beginning of a name is enough, "type" for the typewriter; then a word of what is said about one
        guard let near = Self.begun(boards, heard) ?? boards.first(where: { !Set(Self.parts($0.about)).isDisjoint(with: Self.good(heard)) }) else { return nil }
        self = .board(near)
    }
}
