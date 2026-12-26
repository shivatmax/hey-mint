// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit

@MainActor private func typed(_ keys: String) -> String {
    var sums = Sums()
    keys.forEach { sums.press($0) }
    return sums.shown
}

@MainActor private func day(_ key: String, _ hour: Double = 12) -> Date { Say.calendar.startOfDay(for: Say.day(key)!) + hour * 3600 }

/// Until what was put off to the next turn of the loop is done, however busy the Mac is.
@MainActor private func settle(_ time: Double = 0.05) {
    var done = false
    DispatchQueue.main.async { done = true }
    let late = Date() + 20
    while !done, Date() < late { RunLoop.main.run(mode: .default, before: Date() + 0.05) }
    RunLoop.main.run(until: Date() + time)
}

/// A card drawn into nothing: its words and buttons.
@MainActor func drawn(_ card: Card) -> Canvas {
    let canvas = Canvas(size: card.size.points, palette: Palette(Hue.of("mint")!, dark: false), hover: nil, down: nil)
    _ = NSImage(size: card.size.points, flipped: true) { _ in true }
    let raw = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 8, pixelsHigh: 8, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: raw)
    card.draw(canvas)
    NSGraphicsContext.restoreGraphicsState()
    return canvas
}

/// How well one colour reads on another (WCAG: 4.5 for text, 3 for big letters and signs).
private func contrast(_ a: NSColor, _ b: NSColor) -> Double {
    func light(_ color: NSColor) -> Double {
        let c = color.usingColorSpace(.sRGB)!
        func one(_ x: CGFloat) -> Double { x <= 0.04045 ? Double(x) / 12.92 : pow((Double(x) + 0.055) / 1.055, 2.4) }
        return 0.2126 * one(c.redComponent) + 0.7152 * one(c.greenComponent) + 0.0722 * one(c.blueComponent)
    }
    let (x, y) = (light(a), light(b))
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)
}

@MainActor func press(_ card: Card, _ label: String) {
    guard let hit = drawn(card).hits.first(where: { $0.label.hasPrefix(label) }) else { return check(false, "no button “\(label)” on \(card.kind.name)") }
    hit.act()
}

@MainActor func checks() {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("widgets-check-\(UUID().uuidString)")
    try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    defer { try? FileManager.default.removeItem(at: folder) }

    // --- the calculator
    for (keys, want) in [("2+3×4=", ""), ("1+2=", "3"), ("0.1+0.2=", "0.3"), ("7÷2=", "3.5"), ("5÷0=", "Not possible"), ("5÷0=3", "3"), ("200+10%=", "220"), ("50%", "0.5"), ("200×10%=", "20"),
                         ("5n", "-5"), ("5nn", "5"), ("12<", "1"), ("1<", "0"), ("5+=", "10"), ("2×3==", "18"), ("1÷3×3=", "1"), ("9+×2=", "18"), ("1..5", "1.5"), ("0005", "5"),
                         ("3+4C", "0"), ("8−3=+2=", "7"), ("999999999999×999999999999=", ""), ("=", "0"), ("5n<", "0"), ("3+4=5", "5"), ("−5=", "-5"), ("10−2−3=", "5"), ("0.05", "0.05"), ("1.50<", "1.5"),
                         ("50%3", "3"), ("200+10%5=", "205"), ("50%<", "0.5"), ("5×n3=", "-15"), ("5+n3=", "2"), ("100+50+10%=", "165"), ("2+3×=", "11"), ("3+4=n", "-7"), ("n5", "-5")] {
        let want = want.isEmpty ? ["2+3×4=": "14"][keys] ?? "1e+24" : want.replacingOccurrences(of: "−", with: "-")
        same(typed(keys.replacingOccurrences(of: "-", with: "−")), want, keys)
    }
    check(!CalculatorCard.say("1284.5").isEmpty && CalculatorCard.say("1284.5", plain: true).filter(\.isNumber) == "12845", "a result with marks")
    same(CalculatorCard.say("Not possible"), "Not possible", "words stay words")

    // --- internet use: macOS counts from the start of the Mac
    let use = Usage(folder), one = Usage.Day.self
    use.count(["en0": one.init(down: 1000, up: 100)], boot: 5000, awake: 1000, day("2026-03-01"))
    same(use.days["2026-03-01"], one.init(down: 0, up: 0), "what was there before the first look is not today's")
    use.count(["en0": one.init(down: 1500, up: 150)], boot: 5030, awake: 1300, day("2026-03-01", 13))
    same(use.days["2026-03-01"], one.init(down: 500, up: 50), "what came since")
    use.count([:], boot: 5030, awake: 1400, day("2026-03-01", 13))
    use.count(["en0": one.init(down: 1700, up: 150), "en7": one.init(down: 40, up: 4)], boot: 5000, awake: 1600, day("2026-03-02"))
    same(use.days["2026-03-02"], one.init(down: 240, up: 4), "the Mac slept until the next day; a cable was plugged in; and once macOS gave no numbers")
    use.count(["en7": one.init(down: 40, up: 4)], boot: 5000, awake: 1700, day("2026-03-02"))
    use.count(["en0": one.init(down: 1701, up: 150)], boot: 5000, awake: 1800, day("2026-03-02"))
    same(use.days["2026-03-02"], one.init(down: 241, up: 4), "a connection that was away for a moment")
    use.count(["en0": one.init(down: 90, up: 9)], boot: 900_000, awake: 60, day("2026-03-02", 14))
    same(use.days["2026-03-02"], one.init(down: 331, up: 13), "after a restart the counters start again")
    let again = Usage(folder)
    again.count(["en0": one.init(down: 100, up: 9)], boot: 900_000, awake: 400, day("2026-03-02", 15))
    same(again.days["2026-03-02"], one.init(down: 341, up: 13), "it goes on after the app was closed for a moment")
    again.count(["en0": one.init(down: 9_000_000_000, up: 9)], boot: 900_000, awake: 400_000, day("2026-03-20"))
    same(again.days["2026-03-20"], one.init(down: 0, up: 0), "nobody counted for days: that is not today's")
    again.count(["en0": one.init(down: 9_000_000_005, up: 9)], boot: 900_000, awake: 400_300, day("2026-03-20"))
    same(again.days["2026-03-20"], one.init(down: 5, up: 0), "and from there on it counts again")
    again.count(["en0": one.init(down: 9_000_000_000, up: 9)], boot: 5_000_000, awake: 90_000, day("2026-03-25"))
    same(again.days["2026-03-25"], one.init(down: 0, up: 0), "a restart days ago, and nobody counted since")
    again.count(["en0": one.init(down: 4_294_000_000, up: 9)], boot: 5_000_000, awake: 90_100, day("2026-03-26"))
    let before = again.days["2026-03-26"]?.down ?? 0
    again.count(["en0": one.init(down: 1_000_000, up: 9)], boot: 5_000_000, awake: 90_200, day("2026-03-26"))
    same((again.days["2026-03-26"]?.down ?? 0) - before, 1_967_296, "a counter that ran over at 4 GB")
    again.count(["en0": one.init(down: 2_000_000, up: 9), "en7": one.init(down: 3_900_000_000, up: 0)], boot: 5_000_000, awake: 90_250, day("2026-03-27"))
    let plugged = again.days["2026-03-27"]?.down ?? 0
    again.count(["en0": one.init(down: 2_000_000, up: 9), "en7": one.init(down: 700, up: 0)], boot: 5_000_000, awake: 90_260, day("2026-03-27"))
    same((again.days["2026-03-27"]?.down ?? 0) - plugged, 700, "an adapter that was plugged in again starts from nothing")
    for n in 0..<80 { again.count(["en0": one.init(down: 1_000_000, up: 9)], boot: 5_000_000, awake: 90_300, day("2026-04-01") + Double(n) * 86400) }
    check(again.days.count <= 62, "old days go")

    let point = Locale.autoupdatingCurrent.decimalSeparator ?? "."
    for (count, want) in [(0, "0 MB"), (400_000_000, "400 MB"), (999_700_000, "1 GB"), (9_840_000_000, "9.8 GB"), (280_040_000_000, "280 GB"), (994_610_000_000, "995 GB"), (1_500_000_000_000, "1.5 TB")] as [(Int64, String)] {
        same(Say.bytes(count), want.replacingOccurrences(of: ".", with: point), "\(count) bytes")
    }
    // --- days
    same(Say.key(DaysCard.next(day("2020-05-10"), yearly: true, day("2026-05-09"))), "2026-05-10", "a birthday tomorrow")
    same(Say.key(DaysCard.next(day("2020-05-10"), yearly: true, day("2026-05-10", 20))), "2026-05-10", "a birthday today, in the evening")
    same(Say.key(DaysCard.next(day("2020-05-10"), yearly: true, day("2026-05-11"))), "2027-05-10", "a birthday yesterday")
    same(Say.key(DaysCard.next(day("2024-02-29"), yearly: true, day("2026-01-01"))), "2026-02-28", "29 February")
    same(Say.key(DaysCard.next(day("2020-05-10"), yearly: false, day("2026-05-11"))), "2020-05-10", "only once")
    same(DaysCard.long(45, "to go"), "6 weeks, 3 days to go", "weeks and days")
    same(DaysCard.long(1, "ago"), "1 day ago", "one day")
    for (from, to, want) in [("2026-03-28", "2026-03-30", 2), ("2026-10-24", "2026-10-26", 2), ("2026-12-31", "2027-01-01", 1)] { same(Say.days(from: day(from, 23), to: day(to, 1)), want, "\(from) to \(to)") }
    check(Say.day("rubbish") == nil && Say.day("") == nil, "no day")

    // --- a month in weeks
    var plain = Calendar(identifier: .gregorian)
    for first in [1, 2, 7] {
        plain.firstWeekday = first
        for month in 1...12 {
            let weeks = MonthCard.weeks(plain.date(from: DateComponents(year: 2026, month: month, day: 15))!, plain)
            check(weeks.count % 7 == 0 && plain.component(.weekday, from: weeks[0]) == first, "month \(month) starts on day \(first)")
            check(weeks.filter { plain.component(.month, from: $0) == month }.count == plain.range(of: .day, in: .month, for: weeks[10])!.count, "all days of month \(month)")
        }
    }

    // --- the moon (known times, UTC)
    let time = ISO8601DateFormatter()
    for (near, goal, want) in [("2026-12-10T00:00:00Z", 180.0, "2026-12-24T01:28:00Z"), ("2000-01-01T00:00:00Z", 0, "2000-01-06T18:14:00Z"), ("2024-04-01T00:00:00Z", 0, "2024-04-08T18:21:00Z"), ("2025-03-05T00:00:00Z", 180, "2025-03-14T06:55:00Z")] {
        let found = Moon.next(goal, after: time.date(from: near)!)
        check(abs(found.timeIntervalSince(time.date(from: want)!)) < 3 * 3600, "moon near \(near): \(found), not \(want)")
    }
    for n in 0..<60 {
        let now = day("2026-01-01") + Double(n) * 86400
        for goal in [0.0, 180] { let next = Moon.next(goal, after: now); check(next > now && next < now + 30.5 * 86400, "the next one lies ahead: \(goal) after \(now): \(next)") }
    }

    // --- where a widget lands
    let room = CGRect(x: 12, y: 40, width: 1400, height: 820), small = Size.small.points, big = Size.large.points
    var there: [CGRect] = []
    for n in 0..<40 {
        let size = n % 5 == 0 ? big : small, spot = Board.free(for: size, in: room, others: there, near: nil, gap: 16), box = CGRect(origin: spot, size: size)
        if n < 15 { check(room.contains(box) && !there.contains { $0.intersects(box) }, "widget \(n) has a place of its own: \(box)") }
        check(room.insetBy(dx: -1, dy: -1).contains(box), "widget \(n) stays on the screen")
        there.append(box)
    }
    let other = CGRect(x: 100, y: 100, width: 164, height: 164)
    same(Board.free(for: small, in: room, others: [other], near: CGPoint(x: 287, y: 95), gap: 16), CGPoint(x: 280, y: 100), "it snaps to its neighbour")
    same(Board.free(for: small, in: room, others: [other], near: CGPoint(x: 700, y: 500), gap: 16), CGPoint(x: 700, y: 500), "free places are left alone")
    let moved = CGRect(origin: Board.free(for: small, in: room, others: [other], near: CGPoint(x: 120, y: 110), gap: 16), size: small)
    check(!moved.intersects(other), "it doesn't lie on another one")

    // --- lists, habits, clocks
    let todo = card("todo")
    todo["list"] = TodoCard.write([Todo(text: "a"), Todo(text: "b, \"c\"\n✓", done: true)])
    same(TodoCard.read(todo["list"]).map(\.text), ["a", "b, \"c\"\n✓"], "a list comes back as it was")
    press(todo, "a")
    check(TodoCard.read(todo["list"]).allSatisfy(\.done), "a click ticks it off")
    check(TodoCard.read("rubbish").isEmpty, "a damaged list")
    for odd in [#"[{"text":"tax return","due":"soon"},{"text":null}]"#, #"[{"text":"tax return","due":"soon"},null,{"title":"x"}]"#] {
        let list = card("todo", .large, ["list": odd])
        same(TodoCard.read(list["list"]).map(\.text), ["tax return"], "what can be read of \(odd)")
        press(list, "tax return")
        check(TodoCard.read(list["list"]).first?.done == true && list["list"].contains("soon") && (list["list"].contains("null") || list["list"].contains("title")), "and the rest stays: \(list["list"])")
        press(list, "Remove tax return")
        check(!list["list"].contains("tax return"), "what is removed is gone: \(list["list"])")
    }
    same(TodoCard.write(TodoCard.read(#"[{"text":"a","done":"yes"}]"#)), #"[{"done":"yes","text":"a"}]"#, "a tick written another way stays")
    let rubbish = card("todo", .large, ["list": "tax return"]) as! TodoCard
    rubbish.add("milk")
    check(TodoCard.read(rubbish["list"]).map(\.text) == ["milk"] && rubbish["list"].contains("tax return"), "a list that isn't one is kept too: \(rubbish["list"])")
    same(TodoCard.read(#"[{"text":"milk"},{"text":"eggs","done":true}]"#), [Todo(text: "milk"), Todo(text: "eggs", done: true)], "a list without its ticks")
    let row = { (keys: [String]) in HabitCard.row(Set(keys), day("2026-03-10", 9)) }
    same(row(["2026-03-08", "2026-03-09"]), 2, "today can still be done")
    same(row(["2026-03-08", "2026-03-10"]), 1, "a day left out")
    same(row([]), 0, "none")
    same(row(["2026-03-08"]), 0, "it ended the day before yesterday")
    let habit = card("habit", nil, ["name": "Read"])
    press(habit, "Read")
    same(habit["days"], Say.key(Date()), "ticked today")
    press(habit, "Read")
    same(habit["days"], "", "and not any more")
    same(WorldCard.name("America/Argentina/Buenos_Aires"), "Buenos Aires", "a city's name")
    same(WorldCard.name("Asia/Kolkata=Mumbai"), "Mumbai", "its own name")
    check(Form.match("mumb").first?.1 == "Asia/Kolkata" && Form.match("sao").contains { $0.1 == "America/Sao_Paulo" } && Form.match("  ").isEmpty, "cities are found")
    check(Form.more.values.allSatisfy { TimeZone(identifier: $0) != nil } && !Form.more.keys.contains { $0.contains(",") || $0.contains("=") }, "each has a zone")

    // --- the timer
    let timer = card("timer", nil, ["minutes": "10"])
    press(timer, "Start")
    check(abs((Double(timer["ends"]) ?? 0) - Date().timeIntervalSince1970 - 600) < 2, "ten minutes from now")
    press(timer, "Pause")
    check(timer["ends"].isEmpty && abs((Double(timer["left"]) ?? 0) - 600) < 2, "it stands still")
    timer["rest"] = "10"
    timer.chose("rest")
    check(!timer["left"].isEmpty, "the length of the break is not this one's")
    timer["minutes"] = "15"
    timer.chose("minutes")
    check(drawn(timer).said.contains("15:00"), "a new length counts at once: \(drawn(timer).said)")
    var rang = 0
    timer.ring = { rang += 1 }
    timer["ends"] = String(Date().timeIntervalSince1970 - 1)
    timer.look()
    check(timer["ends"].isEmpty && timer["mode"] == "rest" && rang == 1, "after the work comes the break, with one sound")
    timer.look()
    same(rang, 1, "one sound only")
    timer["ends"] = String(Date().timeIntervalSince1970 - 4000)
    timer.look()
    check(timer["mode"].isEmpty && rang == 1, "no sound for what ended long ago")

    // --- answers from the internet, also bad ones
    let sky = #"{"timezone":"Asia/Tokyo","current":{"temperature_2m":4.5,"weather_code":3,"is_day":0},"hourly":{"time":[1000,4600],"temperature_2m":[4,null],"weather_code":[3,3]},"daily":{"time":[0,86400],"weather_code":[3,61],"temperature_2m_max":[9,8],"temperature_2m_min":[1,2]}}"#
    let weather = Weather.read(Data(sky.utf8), at: Date())
    check(weather?.hours.count == 1 && weather?.days.count == 2 && weather?.day == false && weather?.feels == 4.5, "the weather, with a gap in it")
    check(Weather.read(Data("[]".utf8), at: Date()) == nil && Weather.read(Data(), at: Date()) == nil && Weather.read(Data(#"{"error":true}"#.utf8), at: Date()) == nil, "no weather")
    let past = #"{"selected":[{"year":1900,"text":"A\nB","pages":[{"content_urls":{"desktop":{"page":"https://en.wikipedia.org/wiki/A"}}}]},{"year":1901,"text":"C","pages":[{"content_urls":{"desktop":{"page":"file:///etc/passwd"}}}]},{"text":"no year"}]}"#
    same(Past.read(Data(past.utf8))?.map(\.link), ["", "https://en.wikipedia.org/wiki/A"], "only links to Wikipedia")
    check(Past.read(Data("{}".utf8)) == nil && City.read(Data(#"{"generationtime_ms":1}"#.utf8))?.isEmpty == true && City.read("") == nil, "nothing found")
    let city = City(name: "Köln", region: "Germany", lat: 50.9, lon: 6.9)
    same(City.read(city.kept), city, "a city comes back as it was")

    // --- pictures
    let shot = folder.appendingPathComponent("x.png")
    save(NSImage(size: NSSize(width: 60, height: 30), flipped: false) { NSColor.red.setFill(); $0.fill(); return true }, shot)
    PhotoCard.folder = folder
    let kept = PhotoCard.keep(shot)
    check(kept.map { FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path) } == true, "a copy is kept")
    PhotoCard.forget("../x.png"); PhotoCard.forget("x.png")
    check(FileManager.default.fileExists(atPath: shot.path), "only its own copies are removed")
    kept.map(PhotoCard.forget)
    check(kept.map { FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path) } == false, "the copy goes")
    check(PhotoCard.keep(folder.appendingPathComponent("usage.json")) == nil, "no picture")
    let red = Wallpaper.hue(of: shot)
    check(red.map { (hue: Hue) -> Bool in let off: Double = (hue.degrees - 29 + 540).truncatingRemainder(dividingBy: 360); return abs(off - 180) < 8 } == true, "red gives red: \(String(describing: red))")

    // --- every card in every size, empty, with made-up things and with rubbish in its settings
    same(Set(Kind.all.map(\.key)).count, Kind.all.count, "no kind twice")
    for kind in Kind.all {
        check(Kind.groups.contains(kind.group) && !kind.sizes.isEmpty, "\(kind.name) is in a group")
        check(NSImage(systemSymbolName: kind.symbol, accessibilityDescription: nil) != nil, "\(kind.name) has a symbol")
        for size in kind.sizes {
            for (sample, set) in [(false, [:]), (true, [:]), (false, Dictionary(uniqueKeysWithValues: (kind.options.map(\.key) + ["list", "days", "text", "ends", "left", "mode"]).map { ($0, "rub=bish,/..") }))] {
                let card = kind.make(Item(kind: kind.key, size: size, set: set))
                card.sample = sample
                if !["weather", "history"].contains(kind.key) || sample { card.look() }
                let canvas = drawn(card)
                check(!canvas.said.isEmpty || !canvas.hits.isEmpty || ["photo", "note"].contains(kind.key), "\(kind.name), \(size), says something")
                check(canvas.hits.allSatisfy { canvas.rect.insetBy(dx: -4, dy: -4).contains($0.rect) && !$0.label.isEmpty }, "\(kind.name), \(size): its buttons are on it")
                if let next = card.next(Date()) { check(next > Date() || kind.key == "timer", "\(kind.name) is due later, not at once") }
            }
        }
    }
    // --- colours that can be read
    for degrees in stride(from: 0.0, to: 360, by: 15) {
        for dark in [false, true] {
            for plain in [false, true] {
                let colors = Palette(Hue(degrees: degrees, strength: 1), dark: dark, plain: plain)
                check(contrast(colors.ink, colors.card) > 7 && contrast(colors.faint, colors.card) > 4.5 && contrast(colors.accent, colors.card) > 4.2 && contrast(colors.onAccent, colors.accent) > 4.5,
                      "hue \(degrees), dark \(dark), plain \(plain) can be read")
            }
        }
    }
    // --- the desktop: widgets that are hidden, so nothing shows while this runs
    let desk = folder.appendingPathComponent("desk"), file = desk.appendingPathComponent("widgets.json")
    try? FileManager.default.createDirectory(at: desk, withIntermediateDirectories: true)
    func board() -> Board { Board(desk, settings: Settings(), openSettings: {}, status: { _, _ in }) }
    func onDisk() -> String { (try? String(contentsOf: file, encoding: .utf8)) ?? "" }
    try? #"{"hidden":true,"items":[{"id":"a","kind":"clock","size":"small","screen":"","x":40,"y":60,"color":"","set":{}},{"id":"b","kind":"from-the-future","size":"small","screen":"gone","x":4000,"y":60,"color":"","set":{"k":"v"}},{"id":"c","kind":"world","size":"medium","screen":"gone","x":99999,"y":-50,"color":"","set":{}}]}"#.write(to: file, atomically: true, encoding: .utf8)
    if let screen = NSScreen.screens.first {
        let one = board()
        check(!one.open(), "it isn't the first time")
        same(one.windows.count, 2, "the kinds it knows")
        check(one.windows.allSatisfy { screen.frame.contains($0.frame) && !$0.isVisible }, "on the screen that is there, and hidden")
        same(one.windows[1].view.card.item.x, 99999, "the place on the screen that is gone is kept")
        let clock = one.windows[0].view, menu = one.menu(for: clock)
        func pick(_ menu: NSMenu, _ path: [String]) {
            guard let item = menu.items.first(where: { $0.title == path[0] }) else { return check(false, "no “\(path[0])” in \(menu.items.map(\.title))") }
            if path.count > 1 { pick(item.submenu!, Array(path.dropFirst())) } else { (item.target as? Pick)?.act() }
        }
        one.choose(clock, "look", "stacked")
        pick(menu, ["Colour", "Rose"])
        pick(menu, ["Size", "Large"])
        same([clock.card["look"], clock.card.item.color, clock.card.item.size.rawValue], ["stacked", "rose", "large"], "what its menu does")
        same(clock.frame.size, Size.large.points, "it is large now")
        check(one.windows.count == 2 && clock.window != nil, "still in its window")
        one.windows[0].setFrame(NSRect(x: screen.frame.maxX - 200, y: screen.frame.maxY - 500, width: 344, height: 344), display: false)
        one.dropped(clock)
        check(clock.card.item.x + 344 <= screen.frame.width && clock.card.item.screen == Board.name(screen), "let go half off the screen, it comes back in")
        pick(one.menu(for: one.windows[1].view), ["Remove"])
        same(one.windows.count, 1, "removed")
        same(one.last?.kind, "world", "and can be put back")
        one.write()
        check(onDisk().contains("from-the-future") && onDisk().contains("rose") && onDisk().contains("\"last\""), "all of it is in the file, also a widget this version doesn't know")
        one.stop()
        try? "{ not json".write(to: file, atomically: true, encoding: .utf8)
        let two = board()
        check(!two.open() && two.windows.isEmpty, "a damaged file")
        two.stop()
        same(try? String(contentsOf: desk.appendingPathComponent(((try? FileManager.default.contentsOfDirectory(atPath: desk.path)) ?? []).first { $0.contains("damaged") } ?? "none"), encoding: .utf8), "{ not json", "is kept aside")
    }
    // Widgets as another version may have written them, and files that can't be read.
    let odd = folder.appendingPathComponent("odd"), oddFile = odd.appendingPathComponent("widgets.json")
    try? FileManager.default.createDirectory(at: odd, withIntermediateDirectories: true)
    func oddBoard() -> Board { Board(odd, settings: Settings(), openSettings: {}, status: { _, _ in }) }
    try? #"{"hidden":true,"version":7,"last":{"no":"kind"},"items":[{"id":"n","kind":"note","size":"xlarge","screen":"","x":4,"y":5,"tags":["a"],"set":{"text":"precious","pinned":true}},{"id":"m","what":"no kind"}]}"#.write(to: oddFile, atomically: true, encoding: .utf8)
    let three = oddBoard()
    _ = three.open()
    check(three.windows.first?.view.card["text"] == "precious", "a note with a size from the future is there")
    three.stop()
    let after = (try? String(contentsOf: oddFile, encoding: .utf8)) ?? ""
    for word in ["precious", "no kind", "xlarge", "tags", "pinned", "version", "\"no\""] { check(after.contains(word), "“\(word)” is still in the file: \(after)") }
    for words in ["{ one", #"{"items":{"a":1}}"#] {
        try? words.write(to: oddFile, atomically: true, encoding: .utf8)
        let again = oddBoard(); _ = again.open(); again.stop()
    }
    let aside = ((try? FileManager.default.contentsOfDirectory(atPath: odd.path)) ?? []).filter { $0.contains("damaged") }
    same(aside.count, 2, "each damaged file has its own copy")
    try? #"{"hidden":true,"items":[],"last":{"id":"n","kind":"note","size":"small","screen":"","x":4,"y":5,"color":"","set":{"text":"precious"}}}"#.write(to: oddFile, atomically: true, encoding: .utf8)
    chmod(oddFile.path, 0)
    let four = oddBoard(); _ = four.open(); four.stop()
    chmod(oddFile.path, 0o600)
    check(((try? String(contentsOf: oddFile, encoding: .utf8)) ?? "").contains("precious"), "a file that can't be read is left alone")

    // Two with one name, and a list written another way that then gets a line here.
    try? #"{"hidden":true,"items":[{"id":"n","kind":"note","set":{"text":"FIRST"}},{"id":"n","kind":"note","set":{"text":"SECOND"}},{"id":"t","kind":"todo","set":{"list":[{"text":"tax return"}],"list (before)":[{"text":"older"}],"list (before) (before)":["oldest"]}}]}"#.write(to: oddFile, atomically: true, encoding: .utf8)
    let six = oddBoard(); _ = six.open()
    (six.windows[2].view.card as? TodoCard)?.add("milk")
    six.stop()
    let seven = oddBoard(); _ = seven.open(); seven.stop()
    let both = (try? String(contentsOf: oddFile, encoding: .utf8)) ?? ""
    for word in ["FIRST", "SECOND", "tax return", "older", "oldest", "milk"] { check(both.contains(word), "“\(word)” is still there: \(both)") }

    // The length that is chosen already doesn't start a paused timer anew.
    try? #"{"hidden":true,"items":[{"id":"f","kind":"timer","set":{"minutes":"25","left":"192"}}]}"#.write(to: oddFile, atomically: true, encoding: .utf8)
    let eight = oddBoard(); _ = eight.open()
    let paused = eight.windows[0].view
    eight.choose(paused, "minutes", "25")
    same(paused.card["left"], "192", "the same length again changes nothing")
    eight.choose(paused, "minutes", "45")
    same([paused.card["left"], paused.card["minutes"]], ["", "45"], "another one does")
    eight.stop()

    // Hidden, then brought to the front: "hide" and "toggle" put them away again. (Nothing can be seen or clicked here.)
    let away = folder.appendingPathComponent("away")
    try? FileManager.default.createDirectory(at: away, withIntermediateDirectories: true)
    try? #"{"hidden":true,"items":[{"id":"i","kind":"internet","size":"small","screen":"","x":40,"y":60,"color":"","set":{}}]}"#.write(to: away.appendingPathComponent("widgets.json"), atomically: true, encoding: .utf8)
    let five = Board(away, settings: Settings(), openSettings: {}, status: { _, _ in }); _ = five.open()
    for window in five.windows { (window.alphaValue, window.ignoresMouseEvents) = (0, true) }
    five.front(true)
    check(five.windows[0].isVisible, "hidden widgets come to the front")
    five.hide(true)
    check(!five.windows[0].isVisible, "“hide” puts them away again")
    five.front(true)
    five.toggle()
    check(!five.windows[0].isVisible, "and so does “toggle”")
    let fires = five.timer?.fireDate
    RunLoop.main.run(until: Date() + 0.3)
    NotificationCenter.default.post(name: Agenda.changed, object: nil)
    check(fires != nil && five.timer?.fireDate == fires, "news of the calendar doesn't put the other widgets off")
    five.timer?.fire()
    check(five.timer?.isValid == true, "a timer that came early is set again")
    five.stop()

    // --- what is next
    let today = day("2026-03-10", 9), exam = Event(title: "Exam", start: day("2026-03-11", 0), end: day("2026-03-12", 0), allDay: true, color: .red)
    let meeting = Event(title: "Meeting", start: day("2026-03-20", 10), end: day("2026-03-20", 11), allDay: false, color: .red)
    let trip = Event(title: "Trip", start: day("2026-03-09", 0), end: day("2026-03-13", 0), allDay: true, color: .red), call = Event(title: "Call", start: day("2026-03-10", 15), end: day("2026-03-10", 16), allDay: false, color: .red)
    same(AgendaCard.order([meeting, exam], today).map(\.title), ["Exam", "Meeting"], "tomorrow before next week, all day or not")
    same(AgendaCard.order([exam, trip, meeting, call], today).map(\.title), ["Call", "Trip", "Exam", "Meeting"], "on one day, what has a time comes first")

    let dentist = Event(title: "Dentist", start: day("2026-03-11", 9.5), end: day("2026-03-11", 10), allDay: false, color: .red)
    check(DatedCard.line(dentist, today).hasPrefix("Tomorrow") && !DatedCard.line(call, today).contains("Today") && !DatedCard.line(trip, today).contains(","), "what isn't today says its day")
    check(DatedCard.line(meeting, today).contains("20"), "and later its date: \(DatedCard.line(meeting, today))")

    let soon = Event(title: "Soon", start: day("2026-03-10", 11), end: day("2026-03-10", 12), allDay: false, color: .red)
    let quarter = day("2026-03-10", 10.25)
    let wake = { (now: Date, size: Size) in AgendaCard.next([soon], now, size).timeIntervalSince(now) }
    check(wake(quarter, .small) > 0 && wake(quarter, .small) <= 61, "“In 45 min” counts on each minute: \(wake(quarter, .small))")
    check(wake(quarter, .medium) > 600, "a list with times doesn't need that: \(wake(quarter, .medium))")
    check(abs(wake(day("2026-03-10", 9.9), .small) - 361) < 2, "the first “In 59 min” comes in time: \(wake(day("2026-03-10", 9.9), .small))")

    // --- the calendar: one day's events, their colours, and the way through the months
    let morning = day("2026-03-10", 10), begun = Event(title: "Standup", start: day("2026-03-10", 9), end: day("2026-03-10", 9.5), allDay: false, color: .blue)
    let copy = Event(title: "Trip", start: trip.start, end: trip.end, allDay: true, color: .green), night = Event(title: "Night train", start: day("2026-03-10", 22), end: day("2026-03-11", 7), allDay: false, color: .orange)
    let all = [begun, call, trip, copy, night, meeting]
    same(MonthCard.list(day("2026-03-10"), all, morning).map(\.title), ["Trip", "Call", "Night train", "Standup"], "all day first, what is over last, the same thing once")
    same(MonthCard.list(day("2026-03-10"), all, day("2026-03-12")).map(\.title), ["Trip", "Standup", "Call", "Night train"], "another day by the clock")
    same(MonthCard.dots(day("2026-03-10"), all), [.red, .green, .blue], "three colours at most")
    same(MonthCard.dots(day("2026-03-20"), all).count + MonthCard.dots(day("2026-03-21"), all).count, 1, "and none on an empty day")
    check(MonthCard.time(night, day("2026-03-10")).contains("10") || MonthCard.time(night, day("2026-03-10")).contains("22"), "when it starts: \(MonthCard.time(night, day("2026-03-10")))")
    check(MonthCard.time(night, day("2026-03-11")).hasPrefix("to "), "on its last day until when: \(MonthCard.time(night, day("2026-03-11")))")
    same(MonthCard.time(Event(title: "", start: day("2026-03-09", 5), end: day("2026-03-12", 5), allDay: false, color: .red), day("2026-03-10")), "All day", "a day in the middle of it")
    same(MonthCard.next(all, morning), call.end + 1, "it is drawn again when something is over")
    same(MonthCard.next([], morning), Say.midnight(morning), "or at midnight")
    let fair = Event(title: "Fair", start: day("2026-03-09", 22), end: day("2026-03-11", 15), allDay: false, color: .red)
    let spans = ["2026-03-09", "2026-03-10", "2026-03-11"].map { DatedCard.span(fair, day($0)) }
    check(spans[0].hasPrefix("from ") && spans[1] == "All day" && spans[2].hasPrefix("to "), "over several days, each says its part: \(spans)")
    check(DatedCard.span(call, morning).contains("–"), "on one day from when to when: \(DatedCard.span(call, morning))")
    let mid = DatedCard.line(fair, morning), ahead = DatedCard.line(fair, day("2026-03-08"))
    check(mid.hasPrefix("to ") && mid.contains("11") && !mid.contains("–"), "Up next, in the middle of it: \(mid)")
    check(ahead.contains("Tomorrow") && ahead.contains("–") && ahead.contains("11"), "and before it: \(ahead)")
    func busy(_ source: String) -> Event { Event(title: "Busy", start: call.start, end: call.end, allDay: false, color: .red, source: source) }
    same([[busy("a"), busy("b")], [busy("a"), busy("a")], [busy("a"), busy("a"), busy("b")]].map { DatedCard.once($0).count }, [1, 2, 2], "the same in two calendars is one, twice in one is two")
    for (zone, date) in [("America/Santiago", DateComponents(year: 2026, month: 9, day: 6, hour: 12)), ("Africa/Cairo", DateComponents(year: 2026, month: 4, day: 24, hour: 12)), ("Asia/Kolkata", DateComponents(year: 2026, month: 4, day: 24, hour: 12))] {
        var there = Calendar(identifier: .gregorian); there.timeZone = TimeZone(identifier: zone)!
        let next = Say.midnight(there.date(from: date)!, there)
        check(there.component(.hour, from: next) == 0 && there.component(.day, from: next) == date.day! + 1, "\(zone): the day ends at midnight, not at \(next)")
    }
    let full = card("month", .large) as! MonthCard
    full.sample = true
    let twelve = (0..<12).map { Event(title: "Thing \($0)", start: day("2026-12-24", 9 + Double($0)), end: day("2026-12-24", 9.5 + Double($0)), allDay: false, color: .red) }
    Say.fixed = day("2026-12-24", 8)
    full.given = twelve
    press(full, "+8 events")
    check(drawn(full).said.first?.contains("24") == true, "the day is read before its events: \(drawn(full).said)")
    check(!drawn(full).said.contains("Thing 11"), "more than fit")
    press(full, "Further down"); press(full, "Further down")
    check(drawn(full).said.contains("Thing 11"), "the last ones by a button: \(drawn(full).said)")
    press(full, "Further up"); press(full, "Further up")
    check(drawn(full).said.contains("Thing 0"), "and the first ones again")
    Say.fixed = nil
    Say.fixed = day("2026-12-24", 10)
    let month = card("month", .large) as! MonthCard, name = { drawn(month).said.first ?? "" }
    month.sample = true
    let begin = name()
    check(begin.contains("2026"), "the month and its year: \(begin)")
    press(month, "Next month")
    check(name().contains("2027") && drawn(month).said.contains { $0.contains("Nothing on") }, "January, with its first day: \(drawn(month).said)")
    press(month, "Month before"); same(name(), begin, "and back")
    for _ in 0..<13 { press(month, "Month before") }
    check(name().contains("2025"), "a year back: \(name())")
    press(month, "Back to today"); same(name(), begin, "today again")
    check(drawn(month).hits.contains { $0.label.contains("24") && $0.label.contains("today, 5 events") }, "VoiceOver hears the days: \(drawn(month).hits.map(\.label))")
    press(month, "+1 event")
    check(drawn(month).said.contains("Plan the day"), "all events of the day: \(drawn(month).said)")
    press(month, "Back to the month"); same(name(), begin, "and back from there")
    press(month, "Next month")
    Say.fixed = day("2026-12-25", 0.1); month.look()
    same(name(), begin, "on a new day it is back at that day")
    press(month, "Next month")
    let home = NSTimeZone.default
    NSTimeZone.default = TimeZone(identifier: home.secondsFromGMT() > 0 ? "America/New_York" : "Asia/Tokyo")!
    Say.fixed = day("2026-12-25", 0.1); month.look()
    same(month.at, "nil, nil", "and in another time zone")
    NSTimeZone.default = home
    Say.fixed = nil

    // --- every choice of every widget changes something on it (what only acts later is checked elsewhere)
    Say.fixed = day("2026-12-24", 16)
    let later = ["goes", "sound", "minutes", "rest", "yearly", "ahead", "whole"], plainly = CardView.Tone(hue: Hue.of("mint")!, dark: false, glass: false)
    func seen(_ kind: Kind, _ size: Size, _ set: [String: String], _ tone: CardView.Tone) -> Data {
        let image = picture(kind.make(Item(kind: kind.key, size: size, set: GalleryPage.made(kind).merging(set) { $1 })), tone, scale: 0.5)
        let raw = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(image.size.width), pixelsHigh: Int(image.size.height), bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: raw)
        image.draw(in: NSRect(origin: .zero, size: image.size))
        NSGraphicsContext.restoreGraphicsState()
        return Data(bytes: raw.bitmapData!, count: raw.bytesPerRow * raw.pixelsHigh)
    }
    for kind in Kind.all {
        for size in kind.sizes {
            for option in kind.options where !later.contains(option.key) && option.choices.count > 1 && kind.make(Item(kind: kind.key, size: size)).offers(option) {
                let looks = Set(option.choices.filter { $0.key != "auto" }.map { seen(kind, size, [option.key: $0.key], plainly) })
                check(looks.count == option.choices.filter { $0.key != "auto" }.count, "\(kind.name), \(size.name): each “\(option.title)” looks different (\(looks.count) looks)")
            }
        }
    }

    // --- themes
    let paper = Hue.of("mint")!
    for part in Theme.parts {
        let looks = Set(part.choices.map { choice -> [Data] in
            let tone = Theme([part.key: choice.key]).tone(paper: Hue(degrees: 200, strength: 0.7), mac: false)
            return [.init(tone.glass ? [1] : [0])] + ["note", "timer"].map { seen(Kind.of($0)!, .small, [:], tone) }
        })
        check(looks.count == part.choices.count - (part.key == "look" ? 1 : 0), "each “\(part.title)” looks different: \(looks.count)")
    }
    same(Set(Theme.ready.map { "\($0.theme.set)" }).count, Theme.ready.count, "no two themes are the same")
    for (name, theme) in Theme.ready {
        for dark in [false, true] {
            let tone = theme.tone(paper: paper, mac: dark), palette = Palette(tone.hue, dark: tone.dark, plain: tone.quiet, accent: tone.accent)
            check(contrast(palette.ink, palette.card) > 7 && contrast(palette.faint, palette.card) > 4.4 && contrast(palette.accent, palette.card) > 3 && contrast(palette.onAccent, palette.accent) > 3,
                  "\(name) can be read: \([contrast(palette.ink, palette.card), contrast(palette.faint, palette.card), contrast(palette.accent, palette.card), contrast(palette.onAccent, palette.accent)])")
        }
    }
    same(Theme(["colors": "nonsense", "what": "ever", "letters": "serif"]).set, ["letters": "serif"], "a theme from elsewhere")
    let themed = folder.appendingPathComponent("themed"), themedFile = themed.appendingPathComponent("widgets.json")
    try? FileManager.default.createDirectory(at: themed, withIntermediateDirectories: true)
    try? #"{"hidden":true,"theme":{"look":"dark","new":"thing"},"items":[{"id":"n","kind":"note"},{"id":"t","kind":"clock","set":{"own.look":"light"}}]}"#.write(to: themedFile, atomically: true, encoding: .utf8)
    let nine = Board(themed, settings: Settings(), openSettings: {}, status: { _, _ in }); _ = nine.open()
    same(nine.windows.map(\.view.look.dark), [true, false], "the theme of all, and one with its own")
    nine.theme = Theme.ready[2].theme
    same(nine.windows.map(\.view.look.letters), [.serif, .serif], "another theme for all")
    nine.choose(nine.windows[0].view, "own.look", "dark")
    nine.choose(nine.windows[1].view, "own.look", "")
    same(nine.windows.map(\.view.look.dark), [true, false], "and one changes on its own")
    nine.stop()
    let ten = Board(themed, settings: Settings(), openSettings: {}, status: { _, _ in }); _ = ten.open()
    same(ten.theme, Theme.ready[2].theme, "it is kept")
    same(ten.windows.map(\.view.look.dark), [true, false], "all of it")
    check(((try? String(contentsOf: themedFile, encoding: .utf8)) ?? "").contains("thing"), "with what another version knows")
    ten.stop()

    // --- a file from a newer version: what this one can't show is still in it afterwards
    func reopen(_ json: String, _ act: (Board) -> Void = { _ in }) -> [String: Any] {
        try? json.write(to: themedFile, atomically: true, encoding: .utf8)
        let board = Board(themed, settings: Settings(), openSettings: {}, status: { _, _ in }); _ = board.open()
        act(board)
        board.stop()
        return (try? JSONSerialization.jsonObject(with: Data(contentsOf: themedFile)) as? [String: Any]) ?? [:]
    }
    let newer = #"{"hidden":true,"theme":{"look":"dark","colors":"teal","letters":"slab","radius":12},"items":[{"id":"c","kind":"countdown","size":"large","set":{"own.look":"auto"}}]}"#
    func theme(_ all: [String: Any]) -> NSDictionary { all["theme"] as? NSDictionary ?? [:] }
    func size(_ all: [String: Any]) -> String { ((all["items"] as? [[String: Any]])?.first?["size"] as? String) ?? "" }
    let same1 = reopen(newer) { board in
        same(board.theme.set, ["look": "dark"], "one odd part doesn't cost the others")
        same(board.windows[0].view.look.dark, true, "an unknown look of its own: like the others")
    }
    same(theme(same1), ["look": "dark", "colors": "teal", "letters": "slab", "radius": 12], "the theme of a newer version stays")
    same(size(same1), "large", "and its size")
    same(theme(reopen(newer) { $0.theme["colors"] = "blue" }), ["look": "dark", "colors": "blue", "letters": "slab", "radius": 12], "until something else is chosen for that part")
    same(theme(reopen(newer) { $0.theme["look"] = "auto" }), ["colors": "teal", "letters": "slab", "radius": 12], "the usual choice is not kept")
    same(theme(reopen(newer) { $0.mix("colors", "wallpaper") }), ["look": "dark", "letters": "slab", "radius": 12], "also the one that is shown as chosen")
    same(theme(reopen(newer) { $0.wear(Theme.ready[5].theme) }), ["colors": "blue", "look": "dark", "tones": "one", "radius": 12], "or a ready theme")
    same(size(reopen(newer) { $0.resize($0.windows[0].view, .medium) }), "medium", "until it gets another size here")

    // --- the settings of each widget can be built, at each size
    let every = folder.appendingPathComponent("every")
    try? FileManager.default.createDirectory(at: every, withIntermediateDirectories: true)
    let eleven = Board(every, settings: Settings(), openSettings: {}, status: { _, _ in }); _ = eleven.open()
    eleven.hide(true)
    for kind in Kind.all {
        for size in kind.sizes {
            let view = CardView(card(kind.key, size), look: plainly, board: eleven), form = Form(view, board: eleven)
            same(form.titles.count >= 4 + (kind.sizes.count > 1 ? 0 : -1), true, "\(kind.name): \(form.titles)")
        }
    }
    let evening = CardView(card("clock", .small, ["own.look": "light"]), look: plainly, board: eleven), form = Form(evening, board: eleven)
    let light = { form.window.appearance?.name == .aqua }
    check(light(), "the settings of a light widget are light")
    func controls(_ view: NSView) -> [NSView] { view.subviews.flatMap { [$0] + controls($0) } }
    func pick(_ title: String, _ at: Int) {
        guard let popup = controls(form.stack).first(where: { $0.accessibilityLabel() == title }) as? NSPopUpButton else { return check(false, "there is “\(title)”") }
        form.window.makeFirstResponder(popup)
        popup.selectItem(at: at)
        popup.sendAction(popup.action, to: popup.target)
        settle()
    }
    func shown(_ title: String) -> String { (controls(form.stack).first { $0.accessibilityLabel() == title } as? NSPopUpButton)?.titleOfSelectedItem ?? "?" }
    // (its menu does these while its settings are open; the board has it, but shows nothing)
    eleven.edits(form)
    eleven.paint(evening, "red")
    eleven.follow(evening)
    same([shown("Colour"), shown("Size")], ["Red", "Small"], "a colour from the menu shows in the settings")
    evening.card.item.size = .large
    eleven.follow(evening)
    settle()
    same(shown("Size"), "Large", "and a size")
    evening.card.item.size = .small
    eleven.follow(evening)
    settle()
    pick("Light or dark", 2)
    check(!light(), "and dark once it is dark")
    pick("Look", 2)
    check(form.titles.contains("Hours") && !form.titles.contains("Shape"), "another look, other options: \(form.titles)")
    same((form.window.firstResponder as? NSView)?.accessibilityLabel(), "Look", "the keyboard stays where it was")
    form.close()
    let cities = Form(CardView(card("world", .large, ["zones": "Asia/Tokyo,Asia/Dubai,Europe/Paris,Europe/London"]), look: plainly, board: eleven), board: eleven)
    func told(_ view: NSView) -> Bool { controls(view).contains { ($0 as? NSTextField)?.stringValue.contains("This size shows") == true } }
    let roomy = told(cities.stack)
    cities.view.card.item.size = .small
    cities.again()
    settle()
    same([roomy, told(cities.stack)], [false, true], "a small one shows fewer cities, and says so")
    cities.close()
    eleven.stop()

    // --- the rest of the choices
    same(["10", "90"].map { drawn(card("timer", .small, ["minutes": $0])).said.contains($0 + ":00") }, [true, true], "how long to focus")
    same(["3", "20"].map { drawn(card("timer", .small, ["mode": "rest", "rest": $0])).said.contains($0 == "3" ? "3:00" : "20:00") }, [true, true], "how long to rest")
    let now = day("2026-12-24", 16), plan = [(0.0, false), (0, true), (2, false), (6, true), (13, false)].map { days, whole in
        Event(title: "\(Int(days))\(whole ? "w" : "")", start: (whole ? day("2026-12-24", 0) : now + 3600) + days * 86400, end: (whole ? day("2026-12-24", 24) : now + 7200) + days * 86400, allDay: whole, color: .red)
    }
    same([1, 3, 7, 14].map { AgendaCard.chosen(plan, now, ahead: $0, whole: true).map(\.title) }, [["0", "0w"], ["0", "0w", "2"], ["0", "0w", "2", "6w"], ["0", "0w", "2", "6w", "13"]], "how far to look ahead")
    same(AgendaCard.chosen(plan, now, ahead: 14, whole: false).map(\.title), ["0", "2", "13"], "without whole days")
    Say.fixed = now
    let gone = ["on", "off"].map { drawn(card("countdown", .small, ["date": "2020-12-25", "yearly": $0])).said }
    check(gone[0].contains("1") && !gone[1].contains("1") && gone[0] != gone[1], "every year again: \(gone)")
    Say.fixed = nil

    Say.fixed = day("2026-12-24", 22)
    same(["analog", "plain", "stacked"].map { drawn(card("clock", .small, ["look": $0, "hours": "12"])).said[0].hasSuffix(Say.calendar.pmSymbol) }, [true, true, true], "in the evening, said aloud")
    same(drawn(card("clock", .small, ["hours": "24"])).said[0], "22:00", "and with 24 hours")
    Say.fixed = nil

    // --- a board that is gone hears nothing more about the battery
    var short: Board? = Board(folder.appendingPathComponent("short"), settings: Settings(), openSettings: {}, status: { _, _ in })
    _ = short?.open()
    short?.stop()
    let power = short?.power
    weak var left = short                                       // (var: "weak let" needs Swift 6.3)
    short = nil
    RunLoop.main.run(until: Date() + 0.6)                       // (what it had still planned)
    check(left == nil && power.map(CFRunLoopSourceIsValid) == false, "nothing holds it, and its listener is off")

    // --- a break that starts by itself
    let breaks = card("timer", .small, ["goes": "on", "ends": String(Date().timeIntervalSince1970 - 2)])
    var bells = 0; breaks.ring = { bells += 1 }
    breaks.look()
    check(breaks["mode"] == "rest" && !breaks["ends"].isEmpty && bells == 1, "the break runs: \(breaks.item.set)")
    let quietly = card("timer", .small, ["sound": "off", "ends": String(Date().timeIntervalSince1970 - 2)]); quietly.ring = { bells += 1 }
    quietly.look()
    check(quietly["ends"].isEmpty && bells == 1, "without a sound, and it waits")

    // --- the calendar changes while it is being read: the older answer doesn't count
    let agenda = Agenda.shared, first = agenda.ask("k")!
    check(agenda.ask("k") == nil, "asked once at a time")
    agenda.renew()
    let second = agenda.ask("k")!
    check(!agenda.take("k", first, []) && agenda.ask("k") == nil && agenda.take("k", second, []), "only the newest answer is taken")
    check(agenda.ask("k") != nil, "and it can be asked again")
    agenda.forget()

    // --- the way to the Calendar app
    var party = Event(title: "Party", start: Date(timeIntervalSince1970: 1_798_000_000), end: Date(timeIntervalSince1970: 1_798_003_600), allDay: false, color: .red)
    same(party.link, nil, "nothing to open")
    party.id = "AB-1:x/y"
    same(party.link?.absoluteString, "ical://ekevent/AB%2D1%3Ax%2Fy?method=show&options=more", "one event")
    party.series = true
    same(party.link?.absoluteString, "ical://ekevent/20261223T042640Z/AB%2D1%3Ax%2Fy?method=show&options=more", "one day of a series")
    Say.fixed = nil

    // --- menus offer only what does something, and VoiceOver can remove a line
    let offered = { (card: Card) in card.kind.options.filter(card.offers).map(\.key) }
    same(offered(card("clock")), ["look", "shape", "seconds"], "a clock with hands")
    same(offered(card("clock", .small, ["look": "stacked"])), ["look", "hours"], "a clock with digits")
    check(!offered(card("photo", .medium)).contains("shape") && offered(card("photo", .small)).contains("shape"), "a wide photo has no shape")
    let list = card("todo", .large, ["list": TodoCard.write([Todo(text: "a")])])
    press(list, "Remove a")
    same(list["list"], "", "a line can be removed without the pointer")
    // --- the blur is there only under a whole card
    let glassy = CardWindow(CardView(card("clock", .small, ["look": "stacked"]), look: CardView.Tone(hue: Hue.of("mint")!, dark: false, glass: true), board: nil))
    check(glassy.contentView is NSVisualEffectView, "blur under a card")
    glassy.view.card["look"] = "analog"
    glassy.fit()
    check(glassy.contentView === glassy.view, "none behind a clock with a shape")
    check(!card("photo", .small, ["file": "photo-gone.jpg"]).bare, "a picture that is gone has a card behind its words")
    // --- the file
    let item = Item(kind: "note", size: .medium, x: 5, y: 6, color: "rose", set: ["text": "é\n✓"])
    same(try? JSONDecoder().decode(Item.self, from: JSONEncoder().encode(item)), item, "a widget comes back as it was")
}
