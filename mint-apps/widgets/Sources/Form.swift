// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The settings of one widget: what it needs to know (a name, a day, a city, a picture), its options, and its own look.

import AppKit
import UniformTypeIdentifiers

@MainActor
final class Form: NSObject, NSWindowDelegate, NSTextFieldDelegate {
    let view: CardView
    private let panel: FormPanel
    let stack = NSStackView()
    var window: NSPanel { panel }
    private var options: [Option] { card.kind.options.filter(card.offers) }
    private weak var board: Board?
    private var found = ""                              // the words the cities in the list belong to
    private var results: [String: NSStackView] = [:], picks: [Pick] = []
    private static let wide: CGFloat = 300

    init(_ view: CardView, board: Board) {
        (self.view, self.board) = (view, board)
        panel = FormPanel(contentRect: NSRect(x: 0, y: 0, width: Form.wide + 40, height: 100), styleMask: [.titled, .closable, .nonactivatingPanel, .fullSizeContentView], backing: .buffered, defer: true)
        super.init()
        panel.title = view.card.kind.name
        panel.titlebarAppearsTransparent = true
        panel.level = .floating
        panel.isReleasedWhenClosed = false
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.delegate = self
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 7
        stack.edgeInsets = NSEdgeInsets(top: 38, left: 20, bottom: 18, right: 20)
        panel.contentView = stack
        build()
    }

    private func build() {
        let focused = (panel.firstResponder as? NSView)?.accessibilityLabel()
        built = [card.size.rawValue] + options.map(\.key)
        dress()
        stack.arrangedSubviews.forEach { $0.removeFromSuperview() }
        (results, picks, titles, controls) = ([:], [], [], [:])
        for option in options { row(option) }
        calendars()
        if !stack.arrangedSubviews.isEmpty { line() }
        let sizes = card.kind.sizes
        if sizes.count > 1 {
            popup("Size", Size.allCases.filter(sizes.contains).map { ($0.rawValue, $0.name) }, card.size.rawValue) { [weak self] in
                guard let self, let size = Size(rawValue: $0) else { return }
                self.board?.resize(self.view, size)
                self.again()
            }
        }
        popup("Colour", [("", "Like the others")] + Hue.named.map { ($0.key, $0.name) }, card.item.color) { [weak self] in if let self { self.board?.paint(self.view, $0) } }
        for (key, title, choices) in [("look", "Light or dark", [("light", "Light"), ("dark", "Dark")]), ("style", "Background", [("solid", "Solid"), ("glass", "See-through")])] {
            popup(title, [("", "Like the others")] + choices, card[Card.own + key]) { [weak self] in if let self { self.board?.choose(self.view, Card.own + key, $0); self.dress() } }
        }
        let theme = button("Theme for All") { [weak self] in self?.close(); self?.board?.openGallery(.theme) }, done = button("Done") { [weak self] in self?.done() }
        done.keyEquivalent = "\r"
        let end = NSStackView(views: [theme, NSView(), done])
        end.widthAnchor.constraint(equalToConstant: Form.wide).isActive = true
        stack.addArrangedSubview(end)
        stack.setCustomSpacing(14, after: stack.arrangedSubviews.dropLast().last ?? end)
        fit()
        if let focused, let same = controls[focused] { panel.makeFirstResponder(same) }
    }
    /// Another choice can bring other options.
    func again() { DispatchQueue.main.async { [weak self] in MainActor.assumeIsolated { if let self, self.built != [self.card.size.rawValue] + self.options.map(\.key) { self.build() } } } }
    private var built: [String] = [], controls: [String: NSView] = [:]
    private func dress() { panel.appearance = NSAppearance(named: view.look.dark ? .darkAqua : .aqua) }

    private func line() {
        let new = NSBox()
        new.boxType = .separator
        new.widthAnchor.constraint(equalToConstant: Form.wide).isActive = true
        stack.addArrangedSubview(new)
    }

    /// Its name on the left, what there is to choose on the right.
    private func side(_ title: String, _ control: NSView) {
        let name = NSTextField(labelWithString: title), row = NSStackView(views: [name, NSView(), control])
        name.font = .systemFont(ofSize: 13)
        titles.append(title)
        control.setAccessibilityLabel(title)
        controls[title] = control
        row.widthAnchor.constraint(equalToConstant: Form.wide).isActive = true
        stack.addArrangedSubview(row)
    }

    private func popup(_ title: String, _ choices: [(String, String)], _ now: String, _ act: @escaping @MainActor (String) -> Void) {
        let new = NSPopUpButton()
        new.addItems(withTitles: choices.map(\.1))
        new.selectItem(at: choices.firstIndex { $0.0 == now } ?? 0)
        let pick = Pick { [weak new] in if let at = new?.indexOfSelectedItem, choices.indices.contains(at) { act(choices[at].0) } }
        picks.append(pick)
        (new.target, new.action) = (pick, #selector(Pick.act))
        side(title, new)
    }

    /// The widget changed in another way, by its menu or with the theme.
    func follow() {
        dress()
        for (title, now) in [("Size", card.size.name), ("Colour", Hue.named.first { $0.key == card.item.color }?.name ?? "Like the others")] {
            (controls[title] as? NSPopUpButton)?.selectItem(withTitle: now)
        }
        again()
    }

    private func toggle(_ title: String, _ on: Bool, _ act: @escaping @MainActor (Bool) -> Void) {
        let new = NSSwitch()
        new.controlSize = .small
        new.state = on ? .on : .off
        let pick = Pick { [weak new] in if let new { act(new.state == .on) } }
        picks.append(pick)
        (new.target, new.action) = (pick, #selector(Pick.act))
        side(title, new)
    }

    /// Which calendars it shows: one line for each, to scroll if there are many.
    private func calendars() {
        guard let ticks = card.ticks, !ticks.lines.isEmpty else { return }
        head(ticks.title)
        let list = NSStackView()
        list.orientation = .vertical
        list.alignment = .leading
        list.spacing = 5
        for one in ticks.lines {
            let pick = Pick { [weak self] in one.act(); self?.card.keep(); self?.board?.plan() }, new = NSButton(checkboxWithTitle: one.name, target: pick, action: #selector(Pick.act))
            picks.append(pick)
            new.state = one.on ? .on : .off
            new.lineBreakMode = .byTruncatingTail
            new.widthAnchor.constraint(lessThanOrEqualToConstant: Form.wide - 16).isActive = true
            list.addArrangedSubview(new)
        }
        guard ticks.lines.count > 6 else { return stack.addArrangedSubview(list) }
        let scroll = NSScrollView(), page = Flipped()
        page.addSubview(list)
        list.setFrameSize(list.fittingSize)
        page.setFrameSize(NSSize(width: Form.wide - 16, height: list.fittingSize.height))
        list.autoresizingMask = []
        list.translatesAutoresizingMaskIntoConstraints = true
        scroll.documentView = page
        scroll.hasVerticalScroller = true
        scroll.drawsBackground = false
        scroll.widthAnchor.constraint(equalToConstant: Form.wide).isActive = true
        scroll.heightAnchor.constraint(equalToConstant: 132).isActive = true
        stack.addArrangedSubview(scroll)
    }

    /// (for the checks)
    private(set) var titles: [String] = []
    private func head(_ words: String) {
        titles.append(words)
        let title = NSTextField(labelWithString: words)
        title.font = .systemFont(ofSize: 11, weight: .semibold)
        title.textColor = .secondaryLabelColor
        stack.addArrangedSubview(title)
    }

    private var card: Card { view.card }

    func open() {
        let near = view.window?.frame ?? .zero, room = (view.window?.screen ?? NSScreen.main)?.visibleFrame ?? .zero, size = panel.frame.size
        let right = near.maxX + 12 + size.width < room.maxX
        panel.setFrameOrigin(NSPoint(x: right ? near.maxX + 12 : max(room.minX, near.minX - 12 - size.width), y: min(max(room.minY, near.maxY - size.height), room.maxY - size.height)))
        panel.makeKeyAndOrderFront(nil)
        panel.makeFirstResponder(stack.arrangedSubviews.first { $0 is NSTextField && ($0 as? NSTextField)?.isEditable == true })
    }

    func close() { panel.close() }

    /// The day that is shown is the day that is meant, also when nobody clicked it.
    private func done() {
        for case let picker as NSDatePicker in stack.arrangedSubviews {
            if let key = picker.identifier?.rawValue, card[key].isEmpty { set(key, Say.key(picker.dateValue)) }
        }
        close()
    }

    /// Return: look for the city now, or take the first one that fits; anywhere else it is "Done".
    func control(_ control: NSControl, textView: NSTextView, doCommandBy command: Selector) -> Bool {
        guard command == #selector(NSResponder.insertNewline(_:)), let field = control as? NSTextField, let key = field.identifier?.rawValue,
              let option = options.first(where: { $0.key == key }), !field.stringValue.trimmingCharacters(in: .whitespaces).isEmpty else { return false }
        switch option.sort {
        case .city where field.stringValue != City.read(card[key])?.name:
            NSObject.cancelPreviousPerformRequests(withTarget: self)
            if let one = first(key), found == field.stringValue.trimmingCharacters(in: .whitespaces) { one.performClick(nil) } else { search(field) }
        case .cities: first(key)?.performClick(nil)
        default: done()
        }
        return true
    }
    private func first(_ key: String) -> NSButton? { results[key]?.arrangedSubviews.lazy.compactMap { $0 as? NSButton }.first }
    func windowWillClose(_ notification: Notification) { board?.formClosed(self) }

    private func set(_ key: String, _ value: String) { board?.choose(view, key, value) }

    /// As high as what is in it; the top edge stays.
    private func fit() {
        let size = stack.fittingSize, old = panel.frame
        let new = panel.frameRect(forContentRect: NSRect(x: 0, y: 0, width: Form.wide + 40, height: size.height))
        // (as long as it fits on the screen)
        var y = old.maxY - new.height
        if panel.isVisible, let room = panel.screen?.visibleFrame { y = min(max(room.minY, y), room.maxY - new.height) }
        panel.setFrame(NSRect(x: old.minX, y: y, width: new.width, height: new.height), display: true)
    }

    private func button(_ title: String, _ act: @escaping @MainActor () -> Void) -> NSButton {
        let pick = Pick(act), new = NSButton(title: title, target: pick, action: #selector(Pick.act))
        picks.append(pick)
        return new
    }

    private func field(_ option: Option, _ hint: String, _ text: String) -> NSTextField {
        let new = NSTextField(string: text)
        new.placeholderString = hint
        new.identifier = NSUserInterfaceItemIdentifier(option.key)
        new.setAccessibilityLabel(option.title)
        new.widthAnchor.constraint(equalToConstant: Form.wide).isActive = true
        new.delegate = self
        return new
    }

    private func row(_ option: Option) {
        switch option.sort {
        case .choice, .amount:
            let choices = option.choices
            if choices.map(\.key) == ["off", "on"] { return toggle(option.title, card[option.key] == "on") { [weak self] in self?.set(option.key, $0 ? "on" : "off"); self?.again() } }
            return popup(option.title, choices.map { ($0.key, $0.name) }, card[option.key]) { [weak self] in self?.set(option.key, $0); self?.again() }
        default: head(option.title)
        }
        switch option.sort {
        case .text(let hint): stack.addArrangedSubview(field(option, hint, card[option.key]))
        case .date:
            let picker = NSDatePicker()
            picker.datePickerElements = .yearMonthDay
            picker.datePickerStyle = .clockAndCalendar
            picker.dateValue = Say.day(card[option.key]) ?? Date()
            picker.target = self
            picker.action = #selector(dated(_:))
            picker.identifier = NSUserInterfaceItemIdentifier(option.key)
            picker.setAccessibilityLabel(option.title)
            let typed = NSDatePicker()                  // (years ago: quicker typed than clicked)
            typed.datePickerElements = .yearMonthDay
            typed.datePickerStyle = .textFieldAndStepper
            typed.dateValue = picker.dateValue
            typed.target = self
            typed.action = #selector(dated(_:))
            typed.identifier = picker.identifier
            typed.setAccessibilityLabel(option.title)
            stack.addArrangedSubview(typed)
            stack.addArrangedSubview(picker)
        case .city, .cities:
            let have = City.read(card[option.key])?.name ?? ""
            stack.addArrangedSubview(field(option, "Type a city", have))
            let list = NSStackView()
            list.orientation = .vertical
            list.alignment = .leading
            list.spacing = 4
            results[option.key] = list
            stack.addArrangedSubview(list)
            if case .cities = option.sort { zones(option.key, "") }
        case .picture:
            stack.addArrangedSubview(button("Choose a picture") { [weak self] in self?.picture(option.key) })
        default: break
        }
    }

    @objc private func dated(_ picker: NSDatePicker) {
        guard let key = picker.identifier?.rawValue else { return }
        for case let other as NSDatePicker in stack.arrangedSubviews where other !== picker && other.identifier == picker.identifier { other.dateValue = picker.dateValue }
        set(key, Say.key(picker.dateValue))
    }

    func controlTextDidChange(_ note: Notification) {
        guard let field = note.object as? NSTextField, let key = field.identifier?.rawValue, let option = options.first(where: { $0.key == key }) else { return }
        switch option.sort {
        case .text: set(key, String(field.stringValue.prefix(80)))
        case .cities: zones(key, field.stringValue)
        case .city:
            NSObject.cancelPreviousPerformRequests(withTarget: self)
            perform(#selector(search(_:)), with: field, afterDelay: 0.6)
        default: break
        }
    }

    // --- a city for the weather

    @objc private func search(_ field: NSTextField) {
        let words = field.stringValue.trimmingCharacters(in: .whitespaces)
        guard words.count > 1, let key = field.identifier?.rawValue else { return }
        City.find(words) { [weak self, weak field] cities in
            guard let self, field?.stringValue.trimmingCharacters(in: .whitespaces) == words else { return }
            let list = cities ?? []
            self.found = words
            self.fill(key, list.prefix(6).map { city in
                (city.region.isEmpty ? city.name : "\(city.name), \(city.region)", { [weak self] in
                    field?.stringValue = city.name
                    self?.set(key, city.kept)
                    self?.fill(key, [], note: "Weather for \(city.name)")
                })
            }, note: cities == nil ? "No answer. Is the internet on?" : list.isEmpty ? "No such place" : "")
        }
    }

    private func fill(_ key: String, _ rows: [(String, @MainActor () -> Void)], note: String = "") {
        guard let list = results[key] else { return }
        list.arrangedSubviews.forEach { $0.removeFromSuperview() }
        if !note.isEmpty {
            let line = NSTextField(labelWithString: note)
            line.textColor = .secondaryLabelColor
            list.addArrangedSubview(line)
        }
        for (title, act) in rows {
            let new = button(title, act)
            new.bezelStyle = .accessoryBarAction
            new.lineBreakMode = .byTruncatingTail
            new.widthAnchor.constraint(lessThanOrEqualToConstant: Form.wide).isActive = true
            list.addArrangedSubview(new)
        }
        fit()
    }

    // --- cities for the clock

    /// Big cities that macOS knows only by another one in the same zone.
    static let more = ["Bengaluru": "Asia/Kolkata", "Mumbai": "Asia/Kolkata", "Delhi": "Asia/Kolkata", "Chennai": "Asia/Kolkata", "Hyderabad": "Asia/Kolkata", "Pune": "Asia/Kolkata",
                       "San Francisco": "America/Los_Angeles", "Seattle": "America/Los_Angeles", "Las Vegas": "America/Los_Angeles", "San Diego": "America/Los_Angeles",
                       "Boston": "America/New_York", "Washington": "America/New_York", "Miami": "America/New_York", "Atlanta": "America/New_York", "Philadelphia": "America/New_York",
                       "Montreal": "America/Toronto", "Ottawa": "America/Toronto", "Dallas": "America/Chicago", "Houston": "America/Chicago", "Austin": "America/Chicago",
                       "Rio de Janeiro": "America/Sao_Paulo", "Beijing": "Asia/Shanghai", "Shenzhen": "Asia/Shanghai", "Osaka": "Asia/Tokyo", "Kyoto": "Asia/Tokyo", "Abu Dhabi": "Asia/Dubai",
                       "Islamabad": "Asia/Karachi", "Lahore": "Asia/Karachi", "Hanoi": "Asia/Bangkok", "Tel Aviv": "Asia/Jerusalem", "Munich": "Europe/Berlin", "Hamburg": "Europe/Berlin",
                       "Frankfurt": "Europe/Berlin", "Cologne": "Europe/Berlin", "Barcelona": "Europe/Madrid", "Milan": "Europe/Rome", "Geneva": "Europe/Zurich", "Edinburgh": "Europe/London",
                       "Manchester": "Europe/London", "Kyiv": "Europe/Kiev", "Cape Town": "Africa/Johannesburg", "Canberra": "Australia/Sydney", "Wellington": "Pacific/Auckland"]

    static func match(_ words: String) -> [(String, String)] {
        func plain(_ text: String) -> String { text.folding(options: [.diacriticInsensitive, .caseInsensitive], locale: nil) }
        let words = plain(words.trimmingCharacters(in: .whitespaces))
        guard !words.isEmpty else { return [] }
        let known = TimeZone.knownTimeZoneIdentifiers.filter { $0.contains("/") }.map { (WorldCard.name($0), $0) } + more.map { ($0.key, $0.value) }
        let hits = known.filter { plain($0.0).contains(words) }
        return hits.sorted { (plain($0.0).hasPrefix(words) ? 0 : 1, $0.0) < (plain($1.0).hasPrefix(words) ? 0 : 1, $1.0) }
    }

    /// Without words: the chosen ones, to take away. With words: what fits, to add.
    private func zones(_ key: String, _ words: String) {
        let have = card[key].split(separator: ",").map(String.init), room = card.size == .small ? 3 : card.size == .medium ? 4 : 6
        if words.trimmingCharacters(in: .whitespaces).isEmpty {
            return fill(key, have.enumerated().map { n, zone in
                ("✕  \(WorldCard.name(zone))", { [weak self] in
                    self?.set(key, have.enumerated().filter { $0.offset != n }.map(\.element).joined(separator: ","))
                    self?.zones(key, "")
                })
            }, note: have.isEmpty ? "" : have.count > room ? "Click one to take it away. This size shows \(room)" : "Click one to take it away")
        }
        if have.count >= 6 { return fill(key, [], note: "Six are the most. Empty this field to take one away") }
        let found = Form.match(words).prefix(6)
        fill(key, found.map { name, zone in
            ("＋  \(name)", { [weak self] in
                let new = WorldCard.name(zone) == name ? zone : "\(zone)=\(name)"
                self?.set(key, (have.filter { $0 != new } + [new]).joined(separator: ","))
                (self?.stack.arrangedSubviews.first { $0.identifier?.rawValue == key } as? NSTextField)?.stringValue = ""
                self?.zones(key, "")
            })
        }, note: found.isEmpty ? "No such city. Try a bigger one near it" : "")
    }

    // --- a picture

    private func picture(_ key: String) {
        NSApp.activate(ignoringOtherApps: true)
        let open = NSOpenPanel()
        open.allowedContentTypes = [.image]
        open.level = .floating
        open.begin { answer in                                 // (it waits for the answer, also when this window was closed meanwhile)
            MainActor.assumeIsolated {
                guard answer == .OK, let url = open.url, self.board?.has(self.view) == true else { return }
                guard let name = PhotoCard.keep(url) else { return self.note("macOS can't read this picture") }
                PhotoCard.forget(self.card[key])
                self.set(key, name)
                self.close()
            }
        }
    }

    private func note(_ words: String) {
        let ask = NSAlert()
        ask.messageText = words
        ask.runModal()
    }
}

private final class Flipped: NSView { override var isFlipped: Bool { true } }

final class FormPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override func cancelOperation(_ sender: Any?) { close() }
    override func performKeyEquivalent(with event: NSEvent) -> Bool { editKeys(event, in: self) || super.performKeyEquivalent(with: event) }
}
