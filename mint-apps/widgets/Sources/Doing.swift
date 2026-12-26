// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The cards one writes or presses on: to do, note, habit, focus timer, calculator.

import AppKit

struct Todo: Equatable {
    var text: String, done = false
    /// The line as it was in the file: what this version doesn't know in it stays.
    var raw: [String: Any] = [:]
    static func == (a: Todo, b: Todo) -> Bool { (a.text, a.done) == (b.text, b.done) }
}

final class Field: NSTextField {
    var enter: (String) -> Void = { _ in }

    init(_ hint: String) {
        super.init(frame: .zero)
        placeholderString = hint
        isBordered = false
        drawsBackground = false
        focusRingType = .none
        cell?.usesSingleLineMode = true
        cell?.isScrollable = true
        target = self
        action = #selector(entered)
        (cell as? NSTextFieldCell)?.sendsActionOnEndEditing = false
        setAccessibilityLabel(hint)
    }
    required init?(coder: NSCoder) { fatalError("not used") }

    @objc private func entered() { enter(stringValue) }

    func dress(_ palette: Palette, _ size: CGFloat) {
        font = Canvas.font(size, .semibold)
        textColor = palette.ink
        placeholderAttributedString = NSAttributedString(string: placeholderString ?? placeholderAttributedString?.string ?? "",
                                                         attributes: [.font: Canvas.font(size, .medium), .foregroundColor: palette.faint])
    }
}

final class TodoCard: Card {
    private var field: Field?, first = 0

    override var typed: Bool { true }
    static func read(_ kept: String) -> [Todo] { rows(kept).compactMap(todo) }
    /// `kept`: what was there before. Its lines that can't be read go along at the end.
    static func write(_ list: [Todo], _ kept: String = "") -> String {
        let all = list.map { task -> Any in
            var row = task.raw
            row["text"] = task.text
            if task.done || row["done"] == nil || row["done"] is Bool { row["done"] = task.done }
            return row
        } + rows(kept).filter { todo($0) == nil }
        guard !all.isEmpty, let raw = try? JSONSerialization.data(withJSONObject: all, options: .sortedKeys) else { return "" }
        return String(decoding: raw, as: UTF8.self)
    }
    private static func todo(_ row: Any) -> Todo? {
        guard let row = row as? [String: Any], let text = row["text"] as? String else { return nil }
        return Todo(text: text, done: row["done"] as? Bool ?? false, raw: row)
    }
    private static func rows(_ kept: String) -> [Any] {
        kept.isEmpty ? [] : (try? JSONSerialization.jsonObject(with: Data(kept.utf8))) as? [Any] ?? [kept]
    }
    private var list: [Todo] {
        get { sample ? [Todo(text: "Water the plants"), Todo(text: "Call Alex"), Todo(text: "Buy oranges"), Todo(text: "Book the train", done: true), Todo(text: "Post the letter", done: true)] : TodoCard.read(self["list"]) }
        set { self["list"] = TodoCard.write(newValue, self["list"]); keep() }
    }

    override func attach(to view: NSView) {
        guard !sample else { return }
        let new = Field("Add something")
        new.enter = { [weak self, weak new] words in
            new?.stringValue = ""
            self?.add(words)
        }
        view.addSubview(new)
        field = new
    }

    func add(_ words: String) {
        let words = words.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !words.isEmpty else { return }
        first = 0
        list = [Todo(text: String(words.prefix(500)))] + list
    }

    private var line: CGRect { CGRect(x: 14, y: size.points.height - 42, width: size.points.width - 28, height: 30) }
    override func arrange(_ palette: Palette) {
        field?.dress(palette, 13)
        field?.frame = CGRect(x: line.minX + 32, y: line.minY + 6, width: line.width - 44, height: 18)
    }

    override var extras: [(String, @MainActor () -> Void)] {
        list.contains(where: \.done) ? [("Clear What Is Done", { [weak self] in self?.list.removeAll(where: \.done) })] : []
    }

    override func scroll(_ by: Int) { first += by; redraw() }

    override func draw(_ c: Canvas) {
        // Open ones first, each group in its own order.
        let all = list, order = all.indices.filter { !all[$0].done } + (self["done"] == "hide" ? [] : all.indices.filter { all[$0].done }), open = all.filter { !$0.done }.count
        let room = c.head("checkmark", self["title"].isEmpty ? "To do" : self["title"], shape: .gem, note: all.isEmpty ? "" : open == 0 ? "All done" : "\(open) open")
        let high: CGFloat = size == .large ? 32 : 26, space = CGRect(x: room.minX, y: room.minY, width: room.width, height: line.minY - room.minY - 4)
        let count = max(1, Int((space.height + 4) / high))
        first = min(max(0, first), max(0, order.count - count))
        if all.isEmpty { c.text(size == .small ? "Nothing yet" : "Nothing yet. Write the first one below.", 12.5, .medium, c.palette.faint, in: space, lines: 2) }
        for (n, index) in order.dropFirst(first).prefix(count).enumerated() {
            let task = all[index], row = CGRect(x: space.minX - 4, y: space.minY + CGFloat(n) * high, width: space.width + 8, height: high)
            let key = "task\(index)", gone = "gone\(index)", over = c.hover == key || c.hover == gone, side: CGFloat = 18
            if over { c.pill(row, c.palette.soft.withAlphaComponent(0.6), corner: 9) }
            let box = CGRect(x: row.minX + 4, y: row.midY - side / 2, width: side, height: side), shape = Shape.cookie6.path(in: box)
            if task.done { c.fill(shape, c.palette.accent); c.symbol("checkmark", 9, c.palette.onAccent, center: NSPoint(x: box.midX, y: box.midY), weight: .black) } else {
                c.line(Shape.cookie6.path(in: box.insetBy(dx: 1, dy: 1)), c.palette.accent, 2)
            }
            c.text(task.text, 13, .semibold, task.done ? c.palette.faint : c.palette.ink, in: CGRect(x: box.maxX + 8, y: row.minY, width: row.width - side - 18 - (over ? 24 : 0), height: high), middle: true, struck: task.done)
            c.hit(key, row, task.text, on: task.done) { [weak self] in
                guard let self, self.list.indices.contains(index) else { return }
                self.list[index].done.toggle()
            }
            let x = CGRect(x: row.maxX - 24, y: row.midY - 10, width: 20, height: 20)
            if over { c.symbol("xmark", 9, c.hover == gone ? c.palette.ink : c.palette.faint, center: NSPoint(x: x.midX, y: x.midY), weight: .heavy) }
            c.hit(gone, x, "Remove \(task.text)", unseen: !over) { [weak self] in
                guard let self, self.list.indices.contains(index) else { return }
                self.list.remove(at: index)
            }
        }
        if order.count > count {                        // how far it is scrolled
            let track = CGRect(x: c.size.width - 7, y: space.minY, width: 3, height: space.height - 4), long = track.height * CGFloat(count) / CGFloat(order.count)
            c.pill(CGRect(x: track.minX, y: track.minY + (track.height - long) * CGFloat(first) / CGFloat(max(1, order.count - count)), width: 3, height: long), c.palette.track)
        }
        c.pill(line, c.palette.soft)
        c.symbol("plus", 12, c.palette.accent, center: NSPoint(x: line.minX + 17, y: line.midY), weight: .heavy)
        if sample { c.text("Add something", 13, .medium, c.palette.faint, in: CGRect(x: line.minX + 34, y: line.minY, width: line.width - 40, height: 30), middle: true, silent: true) }
    }
}

final class NoteCard: Card, NSTextViewDelegate {
    private var points: CGFloat { (size == .large ? 16 : 14) + (self["letters"] == "small" ? -2 : self["letters"] == "big" ? 6 : 0) }
    private var text: NSTextView?, scroll: NSScrollView?

    override var typed: Bool { true }

    override func attach(to view: NSView) {
        guard !sample else { return }
        let box = NSScrollView(), new = NSTextView()
        box.drawsBackground = false
        box.hasVerticalScroller = true
        box.scrollerStyle = .overlay
        box.autohidesScrollers = true
        new.drawsBackground = false
        new.isRichText = false
        new.allowsUndo = true
        new.isAutomaticQuoteSubstitutionEnabled = false
        new.isAutomaticDashSubstitutionEnabled = false
        new.textContainerInset = NSSize(width: 0, height: 0)
        new.isVerticallyResizable = true
        new.autoresizingMask = .width
        new.textContainer?.widthTracksTextView = true
        new.string = self["text"]
        new.delegate = self
        new.setAccessibilityLabel("Note")
        box.documentView = new
        view.addSubview(box)
        (text, scroll) = (new, box)
    }

    func textDidChange(_ notification: Notification) {
        self["text"] = text?.string ?? ""
        save()
        redraw()
    }

    override func arrange(_ palette: Palette) {
        let whole = size.points
        scroll?.frame = CGRect(x: 12, y: 24, width: whole.width - 24, height: whole.height - 38)
        text?.font = Canvas.font(points, .semibold)
        text?.textColor = palette.ink
        text?.insertionPointColor = palette.accent
        text?.selectedTextAttributes = [.backgroundColor: palette.track]
    }

    override func draw(_ c: Canvas) {
        // A folded corner, bottom right.
        let far = NSPoint(x: c.size.width, y: c.size.height), fold = NSBezierPath(), side: CGFloat = 26
        fold.move(to: NSPoint(x: far.x - side - 8, y: far.y))
        fold.curve(to: NSPoint(x: far.x, y: far.y - side - 8), controlPoint1: NSPoint(x: far.x - side, y: far.y - 4), controlPoint2: NSPoint(x: far.x - side + 2, y: far.y - side))
        fold.line(to: NSPoint(x: far.x, y: far.y))
        fold.close()
        c.fill(fold, c.palette.soft)
        if sample || self["text"].isEmpty {
            c.text(sample ? "Mum's soup: carrots, ginger, a little orange. Ask about the lemon." : "Write here", points, .semibold, sample ? c.palette.ink : c.palette.faint,
                   in: CGRect(x: 17, y: 24, width: c.size.width - 34, height: c.size.height - 50), lines: 0)
        }
    }
}

final class HabitCard: Card {
    /// The days it was done, as keys.
    private var days: Set<String> {
        get {
            if sample { return Set([0, 1, 2, 3, 5, 6, 8, 9, 10, 12, 13, 15, 16, 17, 20, 21, 22, 24, 27].compactMap { Say.calendar.date(byAdding: .day, value: -$0, to: Say.now).map(Say.key) }) }
            return Set(self["days"].split(separator: ",").map(String.init))
        }
        set { self["days"] = newValue.sorted().suffix(4000).joined(separator: ","); keep() }
    }

    /// Days in a row up to today. Today not done yet doesn't end it.
    static func row(_ days: Set<String>, _ now: Date) -> Int {
        var count = 0, day = Say.calendar.startOfDay(for: now)
        if !days.contains(Say.key(day)) { day = Say.calendar.date(byAdding: .day, value: -1, to: day) ?? day }
        while days.contains(Say.key(day)), let before = Say.calendar.date(byAdding: .day, value: -1, to: day) { count += 1; day = before }
        return count
    }

    override func next(_ now: Date) -> Date? { Say.midnight(now) }

    private func press(_ key: String) { if days.contains(key) { days.remove(key) } else { days.insert(key) } }

    override func draw(_ c: Canvas) {
        let name = sample ? "Read a book" : self["name"], now = Say.now, today = Say.key(now), done = days.contains(today), row = HabitCard.row(days, now)
        guard !name.isEmpty else { return c.empty("leaf.fill", "What do you want to do every day?", button: "Choose") { [weak self] in self?.edit() } }
        let words = row == 0 ? "Start today" : "\(row) \(row == 1 ? "day" : "days") in a row"
        func tick(_ box: CGRect) {
            c.fill((done ? Shape.sun : .cookie9).path(in: box), done ? c.shade("today", c.palette.accent) : c.shade("today", c.palette.soft))
            c.symbol(done ? "checkmark" : "plus", box.width * 0.36, done ? c.palette.onAccent : c.palette.accent, center: NSPoint(x: box.midX, y: box.midY), weight: .heavy)
            c.hit("today", box, "\(name), done today", on: done) { [weak self] in self?.press(today) }
        }
        if size == .small {
            tick(CGRect(x: c.size.width / 2 - 43, y: 17, width: 86, height: 86))
            c.text(name, 14, .heavy, in: CGRect(x: 10, y: 111, width: c.size.width - 20, height: 19), align: .center)
            c.text(words, 12, .semibold, c.palette.faint, in: CGRect(x: 10, y: 130, width: c.size.width - 20, height: 17), align: .center)
            return
        }
        let large = size == .large
        tick(CGRect(x: 16, y: 16, width: 54, height: 54))
        c.text(name, 17, .heavy, in: CGRect(x: 82, y: 22, width: c.size.width - 98, height: 23))
        c.text(words, 12.5, .semibold, c.palette.faint, in: CGRect(x: 82, y: 44, width: c.size.width - 98, height: 18))
        // The last weeks, a week in a column (large: a week in a row, with its days to press).
        let calendar = Say.calendar, start = calendar.dateInterval(of: .weekOfYear, for: now)?.start ?? now
        if large {
            let wide = (c.size.width - 32) / 7, names = calendar.veryShortStandaloneWeekdaySymbols
            for n in 0..<7 { c.text(names[(n + calendar.firstWeekday - 1) % 7], 11, .bold, c.palette.faint, in: CGRect(x: 16 + CGFloat(n) * wide, y: 84, width: wide, height: 16), align: .center, silent: true) }
            for n in 0..<35 {
                guard let day = calendar.date(byAdding: .day, value: n - 28, to: start) else { continue }
                let key = Say.key(day), ticked = days.contains(key), box = CGRect(x: 16 + CGFloat(n % 7) * wide, y: 102 + CGFloat(n / 7) * 45, width: wide, height: 45), later = key > today
                let spot = CGRect(x: box.midX - 18, y: box.midY - 18, width: 36, height: 36)
                if !later { c.fill((ticked ? Shape.cookie9 : .circle).path(in: spot), c.shade(key, ticked ? c.palette.accent : c.palette.track.withAlphaComponent(0.55))) }
                c.text(String(calendar.component(.day, from: day)), 12.5, key == today ? .black : .semibold, ticked ? c.palette.onAccent : later ? c.palette.faint.withAlphaComponent(0.5) : c.palette.ink, in: spot, align: .center, middle: true, silent: true)
                if !later { c.hit(key, box, Say.date(day, "EEEEdMMMM"), on: ticked) { [weak self] in self?.press(key) } }
            }
            return
        }
        let weeks = 22, step = (c.size.width - 32) / CGFloat(weeks), dot = min(step, 10.4) * 0.8
        for n in 0..<(weeks * 7) {
            guard let day = calendar.date(byAdding: .day, value: n - (weeks - 1) * 7, to: start) else { continue }
            let key = Say.key(day)
            if key > today { break }
            let box = CGRect(x: 16 + CGFloat(n / 7) * step + (step - dot) / 2, y: 80 + CGFloat(n % 7) * 10.4, width: dot, height: dot)
            c.pill(box, days.contains(key) ? c.palette.accent : c.palette.track, corner: 2.6)
        }
    }
}

final class TimerCard: Card {
    private var minutes: Int { Int(self[rest ? "rest" : "minutes"]) ?? 25 }
    private var rest: Bool { self["mode"] == "rest" }
    private var ends: Date? { Double(self["ends"]).map { Date(timeIntervalSince1970: $0) } }
    /// Seconds left while it stands still ("" = it hasn't started).
    private var held: Double? { Double(self["left"]) }

    static func words(_ seconds: Double) -> String {
        let left = Int(max(0, seconds).rounded(.up))
        return String(format: "%d:%02d", left / 60, left % 60)
    }

    private var left: Double { ends.map { max(0, $0.timeIntervalSince(Say.now)) } ?? held ?? Double(minutes * 60) }

    override func next(_ now: Date) -> Date? {
        guard let ends else { return nil }
        let seen = view?.window?.occlusionState.contains(.visible) ?? false, left = ends.timeIntervalSince(now)
        return seen && left > 0 ? min(ends, ends - (left.rounded(.up) - 1) + 0.02) : ends
    }

    override func look() {
        guard let ends, ends <= Date() else { return }
        self["ends"] = ""
        self["left"] = ""
        let now = Date().timeIntervalSince(ends) < 60                // (else it ran out while the Mac slept: too late to ring)
        self["mode"] = rest ? "" : "rest"
        if now, rest, self["goes"] == "on" { self["ends"] = String(ends.timeIntervalSince1970 + Double(minutes * 60)) }
        save()
        if now, self["sound"] == "on" { ring() }
    }

    private func start() { self["ends"] = String(Date().timeIntervalSince1970 + left); self["left"] = ""; keep(); replan() }
    private func hold() { self["left"] = String(left); self["ends"] = ""; keep(); replan() }
    private func reset() { self["left"] = ""; self["ends"] = ""; self["mode"] = ""; keep(); replan() }

    /// Another length for what stands still now: it starts from there.
    override func chose(_ key: String) { if key == (rest ? "rest" : "minutes") { self["left"] = "" } }

    override func draw(_ c: Canvas) {
        let runs = ends != nil, whole = Double(minutes * 60), left = sample ? 17 * 60 + 42 : left, part = sample ? 0.29 : 1 - left / max(1, whole), small = size == .small
        let center = NSPoint(x: small ? c.size.width / 2 : 82, y: small ? 66 : 82), radius: CGFloat = small ? 47 : 58, title = rest ? "Break" : "Focus"
        c.ring(part, center: center, radius: radius, thick: 8, phase: left)
        c.text(TimerCard.words(left), small ? 24 : 30, .black, c.palette.accent, in: CGRect(x: center.x - radius + 10, y: center.y - 26, width: radius * 2 - 20, height: 44), align: .center, fit: true, middle: true)
        c.text(title, 11, .bold, c.palette.faint, in: CGRect(x: center.x - 40, y: center.y + 13, width: 80, height: 15), align: .center)
        let go: @MainActor () -> Void = { [weak self] in runs ? self?.hold() : self?.start() }
        if small {
            c.button("go", runs || sample ? "pause.fill" : "play.fill", runs ? "Pause" : "Start", CGRect(x: c.size.width / 2 - 38, y: 124, width: 46, height: 28), main: true, go)
            c.button("reset", "arrow.counterclockwise", "Start again", CGRect(x: c.size.width / 2 + 14, y: 124, width: 28, height: 28)) { [weak self] in self?.reset() }
            return
        }
        let x: CGFloat = 166, wide = c.size.width - x - 16
        c.text(rest ? "Take a break" : "Time to focus", 18, .heavy, in: CGRect(x: x, y: 26, width: wide, height: 24), fit: true)
        c.text(runs ? "Until \(Say.date(ends ?? Say.now, "jmm"))" : "\(self["minutes"]) min, then \(self["rest"]) min break", 12, .semibold, c.palette.faint, in: CGRect(x: x, y: 50, width: wide, height: 18), fit: true)
        c.button("go", runs || sample ? "pause.fill" : "play.fill", runs ? "Pause" : "Start", CGRect(x: x, y: 92, width: 84, height: 46), main: true, size: 18, go)
        c.button("reset", "arrow.counterclockwise", "Start again", CGRect(x: x + 94, y: 92, width: 46, height: 46), size: 16) { [weak self] in self?.reset() }
    }
}

/// The sums of a pocket calculator, with × and ÷ before + and −.
struct Sums {
    /// What the next digit does: go on writing, or start a new number (after a result; after a sign, whose number is awaited).
    private enum At { case writing, result, waiting }
    private(set) var shown = "0"
    private var numbers: [Decimal] = [], signs: [Character] = []
    private var at = At.writing, wrong = false
    private var again: (Character, Decimal)?                // "=" pressed again repeats the last step
    /// The sign that waits for its number, to show it pressed.
    var waiting: Character? { at == .waiting ? signs.last : nil }

    mutating func press(_ key: Character) {
        if wrong, key != "C" { self = Sums() }
        switch key {
        case "0"..."9":
            if at != .writing || shown == "0" { shown = String(key) } else if shown == "-0" { shown = "-" + String(key) } else if shown.filter(\.isNumber).count < 12 { shown.append(key) }
            at = .writing
        case ".":
            if at != .writing { shown = "0." } else if !shown.contains(".") { shown.append(".") }
            at = .writing
        case "C": self = Sums()
        case "<":
            guard at == .writing else { return }
            shown.removeLast()
            if shown.isEmpty || shown == "-" { shown = "0" }
        case "n":
            if at == .waiting { (shown, at) = ("-0", .writing) } else { shown = shown.hasPrefix("-") ? String(shown.dropFirst()) : "-" + shown }
        case "%":
            // 200 + 10 %: ten per cent of the 200, as pocket calculators do.
            let base = signs.last.map { "+−".contains($0) } == true ? Sums.work(numbers, Array(signs.dropLast())) ?? 1 : 1
            show(value * base / 100)
            if !wrong { at = .result }
        case "+", "−", "×", "÷":
            again = nil
            if at == .waiting { signs[signs.count - 1] = key; return }
            numbers.append(value)
            signs.append(key)
            if let sum = Sums.work(numbers, Array(signs.dropLast())) { show(sum) } else { fail() }
            if !wrong { at = .waiting }
        case "=":
            if signs.isEmpty {
                if let (sign, number) = again {
                    if let sum = Sums.work([value, number], [sign]) { show(sum) } else { fail() }
                }
            } else {
                let last = at == .waiting ? numbers.last ?? value : value
                again = signs.last.map { ($0, last) }
                if let sum = Sums.work(numbers + [last], signs) { show(sum) } else { fail() }
                numbers = []
                signs = []
            }
            if !wrong { at = .result }
        default: break
        }
    }

    private var value: Decimal { Decimal(string: shown, locale: Locale(identifier: "en_US_POSIX")) ?? 0 }
    private mutating func fail() { self = Sums(); shown = "Not possible"; wrong = true }
    private mutating func show(_ sum: Decimal) {
        var sum = sum, short = Decimal()
        if sum.isNaN { return fail() }
        let whole = max(0, NSDecimalNumber(decimal: sum.magnitude).doubleValue), digits = whole < 1 ? 0 : Int(log10(whole)) + 1
        if digits > 15 { shown = String(format: "%.8g", locale: Locale(identifier: "en_US_POSIX"), NSDecimalNumber(decimal: sum).doubleValue).lowercased(); return }
        NSDecimalRound(&short, &sum, max(0, 12 - digits), .plain)
        shown = NSDecimalNumber(decimal: short).description(withLocale: Locale(identifier: "en_US_POSIX"))
    }

    /// nil: divided by nothing.
    static func work(_ numbers: [Decimal], _ signs: [Character]) -> Decimal? {
        guard var last = numbers.first else { return 0 }
        var sum = Decimal(0)
        for (sign, number) in zip(signs, numbers.dropFirst()) {
            switch sign {
            case "×": last *= number
            case "÷": if number == 0 { return nil }; last /= number
            case "+": sum += last; last = number
            default: sum += last; last = -number
            }
        }
        return sum + last
    }
}

final class CalculatorCard: Card {
    private var sums = Sums()
    static let keys: [[Character]] = [["C", "n", "%", "÷"], ["7", "8", "9", "×"], ["4", "5", "6", "−"], ["1", "2", "3", "+"], ["0", ".", "<", "="]]
    private static let names: [Character: String] = ["C": "Clear", "n": "Plus or minus", "%": "Per cent", "÷": "Divided by", "×": "Times", "−": "Minus", "+": "Plus", "=": "Equals", "<": "Delete", ".": "Point"]
    private static let signs: [Character: String] = ["n": "plus.forwardslash.minus", "%": "percent", "÷": "divide", "×": "multiply", "−": "minus", "+": "plus", "=": "equal", "<": "delete.left"]

    override var typed: Bool { true }

    private func press(_ key: Character) { sums.press(key); redraw() }

    override func key(_ event: NSEvent) -> Bool {
        guard event.modifierFlags.intersection([.command, .control]).isEmpty, let key = event.charactersIgnoringModifiers?.first else { return false }
        let point = Locale.autoupdatingCurrent.decimalSeparator?.first ?? "."
        switch key {
        case _ where key.isASCII && key.isNumber: press(key)
        case ".", point: press(".")
        case ",": break                                     // (between thousands)
        case "+", "%", "=": press(key)
        case "-": press("−")
        case "*", "x": press("×")
        case "/": press("÷")
        case "\r", "\u{3}": press("=")
        case "\u{7F}": press("<")
        case "c", "\u{1B}": press("C")
        default: return false
        }
        return true
    }

    override var extras: [(String, @MainActor () -> Void)] {
        [("Copy the Result", { [weak self] in
            guard let self else { return }
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(CalculatorCard.say(self.sums.shown, plain: true), forType: .string)
        })]
    }

    /// With the user's own point, and marks between the thousands.
    static func say(_ shown: String, plain: Bool = false) -> String {
        guard let first = shown.last, first.isNumber || first == ".", !shown.contains("e") else { return shown }
        let parts = shown.split(separator: ".", omittingEmptySubsequences: false), locale = Locale.autoupdatingCurrent
        var whole = String(parts[0])
        if !plain, let number = Decimal(string: whole) {
            let format = NumberFormatter()
            format.numberStyle = .decimal
            whole = (whole.hasPrefix("-") && number == 0 ? "-" : "") + (format.string(from: number as NSDecimalNumber) ?? whole)
        }
        return parts.count > 1 ? whole + (locale.decimalSeparator ?? ".") + parts[1] : whole
    }

    override func draw(_ c: Canvas) {
        let small = size == .small, edge: CGFloat = small ? 9 : 16, gap: CGFloat = small ? 4 : 8, top: CGFloat = small ? 34 : 78
        let shown = sample ? "1284.5" : sums.shown
        c.text(CalculatorCard.say(shown), small ? 21 : 46, .heavy, c.palette.ink, in: CGRect(x: edge + 6, y: small ? 9 : 18, width: c.size.width - edge * 2 - 12, height: top - (small ? 14 : 22)), align: .right, fit: true, middle: true)
        let wide = (c.size.width - edge * 2 - gap * 3) / 4, high = (c.size.height - top - edge - gap * 4) / 5
        for (y, row) in CalculatorCard.keys.enumerated() {
            for (x, key) in row.enumerated() {
                let box = CGRect(x: edge + CGFloat(x) * (wide + gap), y: top + CGFloat(y) * (high + gap), width: wide, height: high), name = "key\(key)"
                let sign = x == 3, number = key.isNumber || key == "."
                let color = key == "=" ? c.palette.accent : sign ? (sums.waiting == key ? c.palette.accent : c.palette.soft) : number ? c.palette.track.withAlphaComponent(0.55) : c.palette.track
                let ink = key == "=" || sums.waiting == key && sign ? c.palette.onAccent : c.palette.ink
                c.pill(box, c.shade(name, color), corner: c.down == name ? high * 0.25 : nil)
                if let symbol = CalculatorCard.signs[key] { c.symbol(symbol, small ? 10 : 16, ink, center: NSPoint(x: box.midX, y: box.midY), weight: .bold) } else {
                    c.text(key == "." ? Locale.autoupdatingCurrent.decimalSeparator ?? "." : String(key), small ? 13 : 20, .bold, ink, in: box, align: .center, middle: true, silent: true)
                }
                c.hit(name, box, CalculatorCard.names[key] ?? String(key)) { [weak self] in self?.press(key) }
            }
        }
    }
}
