// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What shouldn't be seen by others in a line of text: e-mail addresses, phone and card numbers, bank accounts, passwords and keys.

import Foundation

enum Private {
    struct Found: Equatable { let kind: String, range: Range<String.Index> }

    static let names = ["mail": "e-mail address", "phone": "phone number", "card": "card number", "bank": "bank account", "key": "password or key"]

    private static func rule(_ pattern: String, _ options: NSRegularExpression.Options = []) -> NSRegularExpression { try! NSRegularExpression(pattern: pattern, options: options) }
    private static let mail = rule("[\\p{L}\\p{N}._%+\\-]+@[\\p{L}\\p{N}\\-]+(?:\\.[\\p{L}\\p{N}\\-]+)*\\.(?!(?:png|jpe?g|gif|svg|webp|pdf|heic)\\b)\\p{L}{2,24}\\b", .caseInsensitive)
    // With a gap in it, as the reader may take it down: only with an ending that is well known.
    private static let loose = rule("[\\p{L}\\p{N}._%+\\-]+\\s?@\\s?[\\p{L}\\p{N}\\-]+(?:\\s?\\.\\s?[\\p{L}\\p{N}\\-]+)*\\s?\\.\\s?(?:com|org|net|edu|gov|io|ai|app|dev|info|example|co|uk|de|fr|es|it|nl|eu|ch|at|pl|pt|br|jp|cn|ru|ca|au|se|no|dk|fi)\\b")
    private static let card = rule("(?<!\\d)(?<!\\d[.,])\\d(?:[ \\-–]?\\d){12,47}")
    private static let bank = rule("\\b[A-Z]{2}\\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\\b")
    private static let keys = rule("(?:\\bsk-[A-Za-z0-9_\\-]{12,}|\\bAIza[0-9A-Za-z_\\-]{20,}|\\bA[KS]IA[0-9A-Z]{12,}|\\bSG\\.[\\w\\-]{12,}\\.[\\w\\-]{12,}|\\bshp(?:at|ca|pa|ss)_[A-Za-z0-9]{12,}|\\bdo[opr]_v1_[a-z0-9]{12,}|\\b\\d{8,10}:AA[\\w\\-]{30,}|\\b[MNO][\\w\\-]{22,26}\\.[\\w\\-]{6}\\.[\\w\\-]{25,}|\\bgh[pousr]_[A-Za-z0-9]{16,}|\\bgithub_pat_[A-Za-z0-9_]{16,}|\\bxox[abprs]-[A-Za-z0-9\\-]{8,}"
        + "|\\b[srp]k_(?:live|test)_[A-Za-z0-9]{8,}|\\bglpat-[A-Za-z0-9_\\-]{12,}|\\bhf_[A-Za-z0-9]{16,}|\\bnpm_[A-Za-z0-9]{16,}|\\bwhsec_[A-Za-z0-9+/=]{8,}|\\bya29\\.[A-Za-z0-9_\\-]{12,}|\\beyJ[\\w\\-]{10,}"
        + "|\\bhooks\\.slack\\.com/services/[\\w/]{6,}|\\bdiscord(?:app)?\\.com/api/webhooks/[\\w/\\-]{6,}"
        + "|-----BEGIN[A-Z ]*PRIVATE KEY-----)")
    // "Password: hunter2": only what is after it. In quotes only if it begins and ends with them: a password may have some in it.
    private static let pass = "pass(?:w\\s?ord|w[or¿]*¿|code|wd)|(?<=[_\\-])pass|\\bpass(?=\\s*=)|(?-i:\\b[Pp]ass(?=:))|\\bpin|(?<![A-Z])pwd|passwort|kennwort|mot de passe|contrase[nñ]a|\\bsenha|palavra-passe|пароль|密[码碼]|パスワード|비밀번호|पासवर्ड"
        + "|hasło|wachtwoord|lösenord|\\bşifre|passord|adgangskode|salasana|\\bheslo|parola d.ordine|كلمة المرور|סיסמה|mật khẩu|kata sandi"
    private static let token = "\\bcvv2?|\\bcvc|(?:api|access|private|encryption|signing|account|master|app|session|storage|shared)[_ \\-]?key|(?-i:\\b[A-Z][A-Z0-9_]*_(?:KEY|AUTH|CREDENTIALS?)(?=\\s*=))"
        + "|secr(?:et|e?¿+)(?:[_ \\-]?key)?|(?:access|auth|api|refresh)?[_ \\-]?toke\\s?n|bearer"
    // "password: str = …": what kind of thing it is stands between
    private static let kind = "(?::\\s*(?:str|string|secretstr|bytes|any|object|char|text|[\\w.]+(?:<[^>=]*>|\\[[^\\]=]*\\])|[\\w.]+(?=\\s+=\\s))\\??(?:\\s*\\|\\s*\\w+)*\\s*(?==))?"
    private static let end = "(?=[^\\p{L}\\p{N}\\s]*(?:\\s|$)|[,;)}\\]/>&])"
    private static let said = rule("(?:(\(pass))|\(token))((?:[_\\-][A-Z0-9]+){0,3})[\"'”’]?\\s*\(kind)(?:(?<=(?:word|code|pin) )is:?\\s+|(?::=|=>|[:=：])\\s*|(?<=\\s)[|–\\-]\\s+(?=\\S*\\d)|(?<=bearer)\\s+)"
        + "(?:[\"“”]((?:\\\\.|[^\"“”\\\\]){3,})[\"“”]\(end)|['‘’]((?:\\\\.|[^'‘’\\\\]){3,})['‘’]\(end)|[\"“”](.{3,})[\"“”]|['‘’](.{3,})['‘’]|[\"“”'‘’](.{3,})$|(\\S+))", .caseInsensitive)
    private static let sent = rule("\\bauthorization[\"'”’]?\\s*[:=]\\s*[\"'“‘]?(?:basic|bearer|token|digest)?\\s*([^\\s\"'“”‘’]{6,})", .caseInsensitive)
    // (¿ is what the reader writes for a letter it doesn't know.)
    // "apiKey‚ "9fJ2…": in quotes, with something between them that the reader didn't know.
    private static let odd = rule("[\"“”][\\w\\-]{0,20}?(?:\(pass)|\(token))[\"“”'’‚]?[^\\p{L}\\p{N},\"“”]{1,6}[\"“”]([^\"“”]{3,})", .caseInsensitive)
    // What is typed after a command
    private static let typed = [
        rule("(?:^|\\s)--(?:\\w+-)*(?:password|passwd|pass|token|api-?key|secret|access-?key)(?:=|\\s+)[\"'“‘]?(?![\\-$])([^\\s\"'“”‘’]{3,})", .caseInsensitive),
        rule("\\bcurl\\b.*?\\s(?:-u|--user)\\s*[\"'“‘]?[^\\s:\"'“‘]+:([^\\s\"'“”‘’]{3,})"), rule("\\bsshpass\\s+-p\\s*[\"'“‘]?([^\\s\"'“”‘’]{3,})"), rule("\\bdocker\\s+login\\b.*?\\s-p\\s*[\"'“‘]?([^\\s\"'“”‘’]{3,})"),
        // what a program takes if it wasn't given one
        rule("env\\w*\\W{1,3}\\w*(?:KEY|TOKEN|SECRET|PASS|PASSWORD|PWD)[\"'”’]?[\\])]*\\s*(?:,|\\|\\||\\?\\?|\\bor\\b)\\s*[\"'“‘]([^\"'“”‘’]{3,})"), rule("(?i)\\bcookie[\"'”’]?\\s*:\\s*[\"'“‘]?([\\w.\\-]+=[^\"'“”‘’]{4,})"),
        rule("(?i)x-amz-(?:signature|credential|security-token)=([^&\\s\"']{8,})"), rule("\\bmysql\\w*\\b.*?\\s-p([^\\s\"']{3,})"),
    ]
    private static let phrase = rule("(?:pass|seed|recovery|backup|secret)[ _\\-]?phrase[\"'”’]?\\s*(?:is\\s+|[:=]\\s*)[\"'“”‘’]?(.{3,}?)[\"'“”‘’]?\\s*$", .caseInsensitive)
    private static let inside = rule("://[^/\\s:@]*:([^/\\s@]+)@")
    private static let numbers = try? NSDataDetector(types: NSTextCheckingResult.CheckingType.phoneNumber.rawValue)
    private static let ordinary: Set<String> = ["required", "forgot", "forgotten", "reset", "change", "changed", "protected", "incorrect", "wrong", "invalid", "missing", "expired", "optional", "show", "hide",
                                                "strength", "manager", "null", "true", "false", "nil", "undefined", "string", "enter", "your", "the", "not", "and", "must", "too", "needed", "correct", "set",
                                                "about", "at", "be", "been", "being", "by", "can", "characters", "digits", "for", "from", "has", "in", "is", "it", "least", "letters", "long", "maximum",
                                                "minimum", "new", "now", "numbers", "of", "on", "only", "or", "please", "same", "saved", "short", "stored", "to", "used", "valid", "very", "visible", "weak",
                                                "what", "will", "with", "await", "async", "see", "click", "here", "below", "link", "none", "str", "int", "bool"]
    /// What is said of a password or a key, and isn't one: how long it may be, what it is called.
    private static let about: Set<String> = ["count", "len", "length", "min", "max", "limit", "type", "name", "url", "uri", "field", "label", "policy", "expiry", "ttl", "size", "enabled", "required"]
    private static let code = rule("^(?:process\\.|os\\.|env[.(\\[]|import\\.|self\\.|this\\.|config[.(\\[]|settings[.(\\[]|getenv|[\\w.]+\\(|\\$\\{[^}]*\\}|\\{\\{)|^[A-Za-z]*(?:Type|String|Token|Key|Secret|Credentials?)[?,;)]*$")

    /// All of it, in pieces that lap over each other: in one go a very long line would take minutes.
    static func find(_ line: String) -> [Found] {
        let all = NSRange(line.startIndex..., in: line), high = 500, step = 340
        guard all.length > high else { return find(line, all) }
        var found: [Found] = []
        for from in stride(from: 0, to: all.length, by: step) {
            for one in find(line, NSRange(location: from, length: min(high, all.length - from))) {
                if let same = found.firstIndex(where: { $0.range.overlaps(one.range) }) {
                    found[same] = Found(kind: found[same].kind, range: min(found[same].range.lowerBound, one.range.lowerBound)..<max(found[same].range.upperBound, one.range.upperBound))
                } else { found.append(one) }
            }
            if from + high >= all.length { break }
        }
        return found
    }

    private static func find(_ line: String, _ all: NSRange) -> [Found] {
        var found: [Found] = []
        func add(_ kind: String, _ range: Range<String.Index>) {
            guard !range.isEmpty, !found.contains(where: { $0.range.overlaps(range) }) else { return }
            found.append(Found(kind: kind, range: range))
        }
        func each(_ rule: NSRegularExpression, _ part: Int = 0, _ take: (Range<String.Index>) -> Void) {
            for match in rule.matches(in: line, options: .withTransparentBounds, range: all) { if let range = Range(match.range(at: part), in: line) { take(range) } }
        }
        each(keys) { add("key", whole(line, $0)) }
        each(inside, 1) { add("key", $0) }
        each(phrase, 1) { add("key", $0) }
        each(sent, 1) { if !ordinary.contains(bare(line[$0])) { add("key", whole(line, $0)) } }
        for one in typed { each(one, 1) { if !ordinary.contains(bare(line[$0])) { add("key", $0) } } }
        for match in said.matches(in: line, options: .withTransparentBounds, range: all) { if let range = secret(line, match) { add("key", range) } }
        each(odd, 1) { if !ordinary.contains(bare(line[$0])) { add("key", $0) } }
        each(mail) { add("mail", $0) }
        each(loose) { add("mail", $0) }
        each(bank) { if let one = account(line, $0) { add("bank", one) } }
        each(card) { for one in cards(line, $0) { add("card", one) } }
        for one in phones(line, all) {
            if let range = Range(one, in: line), isPhone(String(line[range])), !line[..<range.lowerBound].hasSuffix("x "), !line[..<range.lowerBound].hasSuffix("× ") { add("phone", range) }
        }
        return found.sorted { $0.range.lowerBound < $1.range.lowerBound }
    }

    /// Where a phone number may be. A long row of digits and spaces is a table: only what is surely one counts in it (macOS sees them everywhere there, and takes long).
    private static func phones(_ line: String, _ all: NSRange) -> [NSRange] {
        guard let numbers else { return [] }
        var found: [NSRange] = [], from = all.location
        func look(to end: Int) { if end - from > 5 { found += numbers.matches(in: line, range: NSRange(location: from, length: end - from)).map(\.range) } }
        for row in rows.matches(in: line, range: all).map(\.range) {
            look(to: row.location)
            found += sure.matches(in: line, options: .withTransparentBounds, range: row).map(\.range)
            from = NSMaxRange(row)
        }
        look(to: NSMaxRange(all))
        return found
    }
    private static let rows = rule("\\+?\\d[\\d ]{59,}"), sure = rule("\\+\\d(?: ?\\d){8,14}|(?<!\\d)\\d{9,12}(?!\\d)")

    /// A key to its end, also when the reader saw a gap in it or a letter that no key has: what follows and looks like more of it is taken too.
    private static func whole(_ line: String, _ range: Range<String.Index>) -> Range<String.Index> {
        func end(_ from: String.Index) -> String.Index { line[from...].firstIndex { $0.isWhitespace || "\"'“”‘’,;)}]><&".contains($0) } ?? line.endIndex }
        var last = end(range.upperBound)
        while last > range.upperBound, ".:!?".contains(line[line.index(before: last)]) { last = line.index(before: last) }
        while last < line.endIndex, line[last] == " " {
            let from = line.index(after: last), to = end(from), more = line[from..<to]
            let hasBoth = more.contains(where: \.isNumber) && more.contains(where: \.isLetter), isMixed = more.count >= 12 && more.dropFirst().contains(where: \.isUppercase) && more.contains(where: \.isLowercase)
            guard more.count >= 5, hasBoth || isMixed, !more.hasPrefix("-"), !more.contains(where: { ":=@".contains($0) }) else { break }
            last = to
        }
        return range.lowerBound..<last
    }

    /// "Password", with nothing after it: what stands beside it is one.
    static func isLabel(_ words: String) -> Bool {
        guard words.count < 40, let match = label.firstMatch(in: words, range: NSRange(words.startIndex..., in: words)) else { return false }
        return match.range.length == words.utf16.count
    }
    /// What stands beside a label and is meant by it: a code, the digits of a PIN, or one word that isn't written as a heading or a button would be.
    static func isMeant(_ words: String) -> Bool {
        if isCode(words) { return true }
        if (3...8).contains(words.count), words.allSatisfy(\.isNumber) { return true }
        return words.count >= 5 && words.allSatisfy { $0.isLowercase } && !ordinary.contains(words) && !fields.contains(words)
    }
    private static let fields: Set<String> = ["string", "varchar", "nvarchar", "security", "documentation", "confirmation", "boolean", "integer", "hidden", "email", "username", "login", "settings", "default", "example", "never", "always", "active", "inactive", "enabled", "disabled", "unknown", "today", "yesterday"]
    /// Not an ordinary word or two: something in it that no word has.
    static func isCode(_ words: String) -> Bool {
        guard let first = words.split(separator: " ").first, first.count >= 4, first.range(of: "^\\d{1,4}[-/.]\\d{1,2}([-/.]\\d{1,4})?$", options: .regularExpression) == nil else { return false }
        let isOdd = first.dropLast().contains { !$0.isLetter && !"-'’/&.,•●*".contains($0) }
        return isOdd || first.contains(where: \.isNumber) || first.count >= 8 && first.contains(where: \.isLowercase) && first.dropFirst().filter(\.isUppercase).count > 1
    }
    private static let label = rule("^(?:\\w+ ){0,2}(?:\(pass)|\(token))$", .caseInsensitive)

    /// A key that goes to the very end of a line: it may go on in the next.
    static func runsOn(_ line: String) -> Bool {
        guard let last = find(line).last, last.kind == "key", line[last.range.upperBound...].allSatisfy({ $0.isWhitespace }) else { return false }
        return line[last.range].count >= 16 && !line[last.range].contains(" ")
    }
    /// The rest of one, by itself in a line.
    static func isRest(_ line: String) -> Bool {
        let all = line.filter { !$0.isWhitespace }, letters = all.filter(\.isLetter)
        guard all.count >= 6, all.allSatisfy({ $0.isLetter || $0.isNumber || "_-./+=¿\"',".contains($0) }), !line.contains(where: { $0 == "=" }) || line.hasSuffix("=") || line.hasSuffix("=\"") else { return false }
        return all.contains(where: \.isNumber) && letters.contains(where: \.isUppercase) && letters.contains(where: \.isLowercase) || all.count >= 24 && !line.contains(" ")
    }

    private static func bare(_ word: Substring) -> String { word.trimmingCharacters(in: .punctuationCharacters).lowercased() }

    /// What comes after "password:" and the like, if it is one.
    private static func secret(_ line: String, _ match: NSTextCheckingResult) -> Range<String.Index>? {
        func part(_ n: Int) -> Range<String.Index>? { Range(match.range(at: n), in: line) }
        guard let range = (3...8).lazy.compactMap(part).first, !line[range].allSatisfy({ "•*●.".contains($0) }) else { return nil }
        if let more = part(2), let word = line[more].split(whereSeparator: { "_-".contains($0) }).last, about.contains(word.lowercased()) { return nil }
        guard part(8) != nil else { return ordinary.contains(bare(line[range])) ? nil : range }                 // in quotes
        let isPass = part(1) != nil, all = NSRange(range, in: line)
        if !isPass {
            let before = line[..<Range(match.range, in: line)!.lowerBound].lowercased()
            if code.firstMatch(in: line, range: all) != nil || before.hasSuffix("max") && line[range].allSatisfy({ $0.isNumber || ",;".contains($0) }) { return nil }
            if line[range].count < 3 || ordinary.contains(bare(line[range])) { return nil }
            return line[range].count >= 12 ? whole(line, range) : range
        }
        // Without quotes it may still be several words: those that follow, as long as nothing else begins there.
        if line[range].hasPrefix("/"), line[Range(match.range, in: line)!].lowercased().hasPrefix("pwd") { return nil }        // (the folder a command runs in)
        var words = [range], at = range.upperBound
        while words.count < 7, at < line.endIndex, line[at] == " " {
            let from = line.index(after: at), end = line[from...].firstIndex(of: " ") ?? line.endIndex, word = line[from..<end]
            guard let first = word.first, first.isLetter || first.isNumber, word.allSatisfy({ $0.isLetter || $0.isNumber || "-'’.,!?".contains($0) }) else { break }
            words.append(from..<end)
            at = end
        }
        let plain = words.map { ordinary.contains(bare(line[$0])) }, isWord = line[range].allSatisfy(\.isLetter)
        if plain[0], words.count == 1 || plain.dropFirst().contains(true) { return nil }
        if !isWord, let first = plain.firstIndex(of: true) { words = Array(words[..<first]) }                    // "hunter2 for the guests"
        let whole = range.lowerBound..<words.last!.upperBound
        return line[whole].count < 3 ? nil : whole
    }

    /// The cards in a run of digits: its date or its three numbers may follow it, and only whole groups count.
    private static func cards(_ line: String, _ run: Range<String.Index>) -> [Range<String.Index>] {
        let places = line[run].indices.filter { line[$0].isNumber }, end = places.count
        func isEnd(_ n: Int) -> Bool { n == end || line.index(after: places[n - 1]) != places[n] }              // nothing, or a gap, after so many digits
        var found: [Range<String.Index>] = [], n = 0
        while n + 13 <= end {
            if n == 0 || isEnd(n), let long = (13...19).reversed().first(where: { n + $0 <= end && isEnd(n + $0) && isCard(String(places[n..<n + $0].map { line[$0] })) }) {
                found.append(places[n]..<line.index(after: places[n + long - 1]))
                n += long
            } else { n += 1 }
        }
        return found
    }

    /// The bank account in it: a word or a currency may follow, and only whole groups count.
    private static func account(_ line: String, _ run: Range<String.Index>) -> Range<String.Index>? {
        var end = run.upperBound
        while end > run.lowerBound {
            if isBank(line[run.lowerBound..<end].filter { $0 != " " }) { return run.lowerBound..<end }
            guard let gap = line[run.lowerBound..<end].lastIndex(of: " ") else { return nil }
            end = gap
        }
        return nil
    }

    /// A code that opens something: the secret of a second factor, or the password of a Wi-Fi.
    static func isSecret(code: String) -> Bool { ["otpauth", "wifi:"].contains { code.lowercased().hasPrefix($0) } }

    static func isCard(_ digits: String) -> Bool {
        let digits = digits.compactMap(\.wholeNumberValue)
        guard (13...19).contains(digits.count), (2...6).contains(digits[0]), Set(digits).count > 1 else { return false }
        var sum = 0
        for (n, digit) in digits.reversed().enumerated() { sum += n % 2 == 0 ? digit : digit > 4 ? digit * 2 - 9 : digit * 2 }
        return sum % 10 == 0
    }

    static func isBank(_ text: String) -> Bool {
        guard (15...34).contains(text.count) else { return false }
        var rest = 0
        for letter in text.dropFirst(4) + text.prefix(4) {
            guard let value = letter.isNumber ? letter.wholeNumberValue : letter.isASCII && letter.isUppercase ? Int(letter.asciiValue!) - 55 : nil else { return false }
            rest = (rest * (value > 9 ? 100 : 10) + value) % 97
        }
        return rest == 1
    }

    /// Not a date, a time, a price or a number of a version.
    static func isPhone(_ text: String) -> Bool {
        let digits = text.filter(\.isNumber).count
        guard (7...15).contains(digits) else { return false }
        if text.hasPrefix("+") || text.contains("(") { return true }
        if digits == 10, text.count == 10, text.hasPrefix("1") { return false }                              // seconds since 1970
        if text.range(of: "^\\d{1,3}(?: \\d{3})* 000$|^\\d{1,2}(?: \\d{3}){2,}$", options: .regularExpression) != nil { return false }
        if text.range(of: "^\\d{4}[-./]\\d{1,2}[-./]\\d{1,2}|^\\d{1,2}[-./]\\d{1,2}[-./]\\d{2,4}\\b|\\d[:]\\d", options: .regularExpression) != nil { return false }
        return digits >= 10 || text.contains(where: { "- .".contains($0) })
    }
}
