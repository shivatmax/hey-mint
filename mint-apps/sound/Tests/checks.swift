// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What can go wrong quietly: the arithmetic of the sound, whose sound it is, what is remembered, and the window's layout.

import AppKit
import CoreAudio

private func near(_ a: Float, _ b: Float, _ by: Float = 0.001) -> Bool { abs(a - b) <= by }

/// Runs `mix` over a made-up sound. `outs`: how many channels each buffer of the device has. -> its buffers.
private func play(_ mix: Mix, _ sound: [Float], wide: Int = 2, outs: [Int] = [2], before: Int = 0, frames: Int? = nil) -> [[Float]] {
    let count = frames ?? sound.count / max(wide, 1)
    let into = AudioBufferList.allocate(maximumBuffers: outs.count), from = AudioBufferList.allocate(maximumBuffers: before + 1)
    var sound = sound, made = outs.map { [Float](repeating: 9, count: count * $0) }
    var mic = [Float](repeating: 0.7, count: count)
    return sound.withUnsafeMutableBufferPointer { data in
        mic.withUnsafeMutableBufferPointer { mic in
            for n in 0..<before { from[n] = AudioBuffer(mNumberChannels: 1, mDataByteSize: UInt32(count * 4), mData: UnsafeMutableRawPointer(mic.baseAddress!)) }
            from[before] = AudioBuffer(mNumberChannels: UInt32(wide), mDataByteSize: UInt32(data.count * 4), mData: UnsafeMutableRawPointer(data.baseAddress!))
            let rooms = made.map { UnsafeMutablePointer<Float>.allocate(capacity: max(1, $0.count)) }
            for (n, room) in rooms.enumerated() {
                room.initialize(repeating: 9, count: max(1, made[n].count))
                into[n] = AudioBuffer(mNumberChannels: UInt32(outs[n]), mDataByteSize: UInt32(made[n].count * 4), mData: UnsafeMutableRawPointer(room))
            }
            mix.render(UnsafePointer(from.unsafePointer), into.unsafeMutablePointer)
            for (n, room) in rooms.enumerated() { made[n] = Array(UnsafeBufferPointer(start: room, count: made[n].count)); room.deallocate() }
            free(into.unsafeMutablePointer)
            free(from.unsafeMutablePointer)
            return made
        }
    }
}
private func pairs(_ left: Float, _ right: Float, _ count: Int) -> [Float] { (0..<count * 2).map { $0 % 2 == 0 ? left : right } }

/// The same, without the 5 ms before the sound begins: `count` frames of a steady sound.
private func steady(_ mix: Mix, _ left: Float, _ right: Float, _ count: Int, outs: [Int] = [2], before: Int = 0) -> [[Float]] {
    _ = play(mix, pairs(left, right, 240), outs: outs, before: before)
    return play(mix, pairs(left, right, count), outs: outs, before: before)
}

func mixTests() {
    check(Loudness.gain(1) == 1 && Loudness.gain(0) == 0 && near(Loudness.gain(0.5), 0.25) && near(Loudness.gain(1.5), 2.25), "the curve")
    check(Loudness.gain(9) == Loudness.gain(1.5) && Loudness.gain(-1) == 0, "nothing beyond the ends")

    let late = Int(48000 * Mix.ahead)
    let some = (0..<2000).map { Float(sin(Double($0) * 0.7)) }, same = play(Mix(tapAt: 0, rate: 48000, from: 1, to: 1), some)[0]
    check(Array(same[(late * 2)...]) == Array(some[..<(2000 - late * 2)]) && same[..<(late * 2)].allSatisfy { $0 == 0 }, "at 100 % every sample is as it was, 5 ms later")

    let half = Mix(tapAt: 0, rate: 48000, from: 1, to: 0.5), faded = play(half, pairs(0.4, 0.4, 4800))[0]
    check(near(faded[late * 2], 0.4, 0.002) && near(faded[9598], 0.2), "a new volume comes softly and arrives")
    var most: Float = 0
    for n in stride(from: late * 2 + 2, to: faded.count, by: 2) { most = max(most, abs(faded[n] - faded[n - 2])) }
    check(most < 0.001, "no step that can be heard as a click: \(most)")
    half.go(to: 0)
    check(play(half, pairs(0.4, 0.4, 9600))[0].suffix(2).allSatisfy { abs($0) < 1e-5 }, "silent is silent")

    let loud = Mix(tapAt: 0, rate: 48000, from: 2.25, to: 2.25), high = play(loud, pairs(0.9, -0.5, 4800))[0]
    check(high.allSatisfy { abs($0) <= Mix.ceiling + 1e-6 }, "louder than it can be never clips")
    check(near(high[9000] / high[9001], 0.9 / -0.5, 0.01), "left and right keep their balance")
    let after = play(loud, pairs(0.1, 0.1, 48000))[0]
    check(near(after[95998], 0.225), "after a peak the volume comes back: \(after[95998])")
    check(loud.count == 2 && near(loud.peak(), 0.9) && loud.peak() == 0, "how often it was asked, and the loudest")

    check(steady(Mix(tapAt: 0, rate: 48000, from: 1, to: 1), 0.4, 0.2, 64, outs: [1])[0].allSatisfy { near($0, 0.3) }, "a device with one channel gets both")
    let split = steady(Mix(tapAt: 0, rate: 48000, from: 1, to: 1), 0.4, 0.2, 64, outs: [1, 1])
    check(split[0].allSatisfy { $0 == 0.4 } && split[1].allSatisfy { $0 == 0.2 }, "left and right in buffers of their own")
    let six = steady(Mix(tapAt: 0, pair: (2, 3), rate: 48000, from: 1, to: 1), 0.4, 0.2, 8, outs: [6])[0]
    check(Array(six.prefix(6)) == [0, 0, 0.4, 0.2, 0, 0], "a device whose left and right are its third and fourth")
    check(Array(steady(Mix(tapAt: 0, pair: (6, 7), rate: 48000, from: 1, to: 1), 0.4, 0.2, 8, outs: [4])[0].prefix(4)) == [0.4, 0.2, 0, 0], "a pair it doesn't have")
    check(Array(play(Mix(tapAt: 0, rate: 48000, from: 1, to: 1), [Float](repeating: 0.4, count: 304), wide: 1)[0].suffix(128)) == pairs(0.4, 0.4, 64), "an app with one channel plays on both sides")
    check(steady(Mix(tapAt: 1, rate: 48000, from: 1, to: 1), 0.4, 0.2, 64, before: 1)[0] == pairs(0.4, 0.2, 64), "never the microphone that comes first")
    check(play(Mix(tapAt: 3, rate: 48000, from: 1, to: 1), pairs(0.4, 0.2, 64))[0].allSatisfy { $0 == 0 }, "nothing came: silence, no noise")
    check(play(Mix(tapAt: 0, rate: 48000, from: 1, to: 1), pairs(0.4, 0.2, 32), frames: 304)[0].suffix(64).allSatisfy { $0 == 0 }, "less came than was asked for: the rest is silence")
}

/// What isn't in the tone that went in, as a part of it: 0.01 is 1 %. Left channel, after a second in which everything settled.
private func bent(_ tone: Double, _ loud: Double, _ gain: Float, rate: Double = 48000) -> Double {
    let mix = Mix(tapAt: 0, rate: rate, from: gain, to: gain), count = 512, turn = 2 * Double.pi * tone / rate
    var heard: [Double] = []
    for block in 0..<Int(rate * 2) / count {
        let sound = (0..<count).flatMap { n -> [Float] in let x = Float(loud * sin(turn * Double(block * count + n))); return [x, x] }
        let made = play(mix, sound)[0]
        for n in 0..<count { heard.append(Double(made[n * 2])) }
    }
    let end = Array(heard.suffix(Int(rate)))                 // (one second: a whole number of turns)
    var (s, c, all) = (0.0, 0.0, 0.0)
    for (n, x) in end.enumerated() { s += x * sin(turn * Double(n)); c += x * cos(turn * Double(n)); all += x * x }
    let tone = (s * s + c * c) * 2 / Double(end.count)
    return (max(0, all - tone) / tone).squareRoot()
}

func boostTests() {
    for tone in [40.0, 60, 100, 440, 1000, 5000] {
        for gain in [Float(2), 4] {
            let bend = bent(tone, 0.8, gain)
            check(bend < 0.001, "\(Int(tone)) Hz at \(Int(gain * 100)) % stays clean: \(bend * 100) %")
        }
    }
    let quiet = steady(Mix(tapAt: 0, rate: 48000, from: 4, to: 4), 0.1, -0.05, 4800)[0]
    check(near(quiet[9000], 0.4) && near(quiet[9001], -0.2), "what is quiet gets all of it")

    var random = SystemRandomNumberGenerator(), most: Float = 0
    for rate in [16000.0, 44100, 48000, 96000] {
        let wild = Mix(tapAt: 0, rate: rate, from: 9, to: 9)
        for block in 0..<400 {
            let frames = [64, 480, 512, 1024, 1][block % 5], loud: Float = block % 7 == 0 ? 1.5 : 0.02
            most = max(most, play(wild, (0..<frames * 2).map { _ in Float.random(in: -loud...loud, using: &random) })[0].map(abs).max() ?? 0)
        }
    }
    check(most <= Mix.ceiling + 1e-5 && most > Mix.ceiling * 0.9, "never beyond the ceiling, however sudden: \(most)")

    let broken = Mix(tapAt: 0, rate: 48000, from: 4, to: 4)
    check(play(broken, pairs(.nan, .infinity, 600))[0].allSatisfy { $0 == 0 }, "no number at all is silence")
    check(near(steady(broken, 0.1, 0.1, 600)[0][1000], 0.4), "and the sound goes on after it")

    // two at once on one device: how loud they are together at most, and each of them at the end
    func both(_ one: Float, _ two: Float, _ by: (Float, Float) = (4, 4), _ room: Room? = Room()) -> (sum: Float, one: Float, two: Float) {
        let a = Mix(tapAt: 0, rate: 48000, from: by.0, to: by.0, in: room), b = Mix(tapAt: 0, rate: 48000, from: by.1, to: by.1, in: room)
        var made: (Float, Float, Float) = (0, 0, 0)
        for block in 0..<100 {
            let x = play(a, pairs(one, one, 512))[0], y = play(b, pairs(two, two, 512))[0]
            if block > 2 { for n in x.indices { made.0 = max(made.0, abs(x[n] + y[n])) } }
            (made.1, made.2) = (x[1000], y[1000])
        }
        return made
    }
    check(both(0.8, 0.8, (4, 4), nil).sum > 1.8, "alone each of them is as loud as can be")
    for (one, two, by) in [(Float(0.8), Float(0.8), (Float(4), Float(4))), (0.8, 0.1, (4, 4)), (0.1, 0.8, (4, 4)), (0.8, 0.2, (2, 2)), (0.9, 0.9, (1, 4)), (0.3, 0.2, (4, 2.25))] {
        check(both(one, two, by).sum <= Mix.ceiling + 1e-4, "\(one) and \(two) at \(by) fit together: \(both(one, two, by).sum)")
    }
    for (one, two, by) in [(Float(0.15), Float(0.15), (Float(4), Float(4))), (0.4, 0.4, (2, 1)), (0.5, 0.5, (1.5625, 1))] {
        check(both(one, two, by).sum <= Mix.ceiling + 1e-4, "each would fit alone, \(one) and \(two) at \(by): \(both(one, two, by).sum)")
    }
    var worst: Float = 0, least: Float = 9
    for _ in 0..<150 {                                       // (up to six at once, each as loud as it likes, one of them boosted)
        let room = Room(), many = Int.random(in: 2...6), loud = (0..<many).map { _ in Float.random(in: 0.01...1) }
        let all = loud.indices.map { n in Mix(tapAt: 0, rate: 48000, from: n == 0 ? 4 : 1, to: n == 0 ? 4 : 1, in: room) }
        var sum: Float = 0, want: Float = 0
        for _ in 0..<70 { sum = 0; for n in loud.indices { sum += play(all[n], pairs(loud[n], loud[n], 480))[0][900] } }
        for n in loud.indices { want += min(Mix.ceiling, loud[n] * (n == 0 ? 4 : 1)) }
        (worst, least) = (max(worst, sum), min(least, sum / min(want, Mix.ceiling)))
    }
    check(worst <= Mix.ceiling + 1e-3 && least > 0.98, "any number of them fits, and no room is wasted: \(worst), \(least)")
    check(near(both(0.05, 0.1).one, 0.2) && near(both(0.05, 0.1).two, 0.4), "two quiet ones are left alone")
    check(near(both(0.8, 0.05).two, 0.2) && near(both(0.8, 0.05).one, Mix.ceiling - 0.2, 0.01), "the loud one makes room for the quiet one")
    check(near(both(0.9, 0.9, (1, 1)).one, 0.9) && near(both(0.95, 0.95, (0.81, 0.81)).two, 0.95 * 0.81), "nothing is made louder: nothing is made quieter")
    let room = Room(), one = Mix(tapAt: 0, rate: 48000, from: 4, to: 4, in: room), old = Mix(tapAt: 0, rate: 48000, from: 4, to: 4, in: room)
    func together() -> Float { _ = play(old, pairs(0.8, 0.8, 512)); return play(one, pairs(0.8, 0.8, 512))[0][1000] }
    for _ in 0..<100 { _ = together() }
    check(near(together(), Mix.ceiling / 2, 0.01), "half for each")
    old.alone()
    for _ in 0..<100 { _ = together() }
    check(near(together(), Mix.ceiling, 0.01), "one that was replaced gives its part back, though it still fades")
    old.leave()
    old.leave()
    let usual = Room(), before = (0..<15).map { _ in Mix(tapAt: 0, rate: 48000, from: 4, to: 4, in: usual) }
    let fresh = before.map { old in old.alone(); return Mix(tapAt: 0, rate: 48000, from: 4, to: 4, in: usual) }
    var sum: Float = 0
    for _ in 0..<5 { sum = fresh.suffix(2).reduce(0) { $0 + play($1, pairs(0.8, 0.8, 512))[0][1000] } }
    check(sum <= Mix.ceiling + 1e-3, "fifteen made anew at once all have a place: \(sum)")
    check(!Engine.isReached(Want(), plays: false, routed: false) && !Engine.isReached(Want(kept: true), plays: false, routed: false), "a boost leaves silent apps alone")
    check(Engine.isReached(Want(), plays: true, routed: false) && Engine.isReached(Want(), plays: false, routed: true) && Engine.isReached(Want(level: 0.5), plays: false, routed: false), "but not those that play")
    let crowd = (0..<80).map { _ in Mix(tapAt: 0, rate: 48000, from: 1, to: 1, in: room) }
    check(crowd.count == 80 && near(steady(crowd[79], 0.3, 0.3, 64)[0][0], 0.3), "more than there are places")

    check(Boost.fit(9) == 4 && Boost.fit(0.2) == 1 && Boost.fit(.nan) == 1 && Boost.words(2.5) == "250 %", "nothing beyond the ends")
    func ends(_ device: Device, _ since: String = "speakers", quiet: Double = 0, _ on: Bool = true) -> Picture.Ended? { Engine.ended(on: device, since: since, quiet: quiet, on) }
    check(ends(speakers) == nil && ends(pods) == .output && ends(both_, "both") == .several, "it ends on another output")
    check(ends(speakers, quiet: 599) == nil && ends(speakers, quiet: 601) == .quiet && ends(speakers, quiet: 9999, false) == nil, "and after a long silence, if that is wanted")

    func whole(_ words: String) -> Meant.Whole? { Meant.whole(words) }
    func all(_ sentences: [String], _ right: Meant.Whole?) { for one in sentences { check(whole(one) == right, "\(one): \(String(describing: whole(one)))") } }
    all(["boost 200", "boost to 200 %", "the Mac to 200 percent", "boost the whole mac to 200", "boost 2", "boost 2x", "boost the mac 2 times", "double the Mac\u{2019}s volume", "boost the volume to 200"], .to(2))
    all(["boost off", "no boost", "boost 0", "stop the boost", "switch off the boost", "disable boost", "cancel the boost", "turn boost off", "boost back to normal", "boost 100"], .to(1))
    all(["boost", "boost on", "boost the mac", "turn on the boost", "boost please"], .usual)
    all(["boost max", "boost 900", "boost 4"], .to(4))
    all(["boost more", "more boost", "boost up", "boost louder", "boost a bit more"], .more)
    all(["less boost", "boost down", "lower the boost"], .less)
    check(whole("boost up by 50") == .by(0.5) && whole("boost down by 50 percent") == .by(-0.5) && whole("boost 1.5") == .to(1.5), "so much more or less")
    all(["the mac to 40", "mac full", "mac sound off", "turn the mac sound off", "mac volume to 100", "computer volume 100 percent", "turn the mac down", "the mac quieter", "computer volume down by 10",
         "mac volume up by 10", "make the mac louder", "the mac back to normal"], .notOurs)
    all(["Spotify 30", "boost Spotify", "MacWhisper 120", "", "mute the mac", "Spotify louder"], nil)
    check(Boost.next(1, up: true) == 1.5 && Boost.next(2, up: true) == 3 && Boost.next(4, up: true) == 4 && Boost.next(2.5, up: false) == 2 && Boost.next(1.5, up: false) == 1 && Boost.next(1, up: false) == 1, "more and less")
    check(Engine.boost(4, on: speakers, usual: speakers) == 4 && Engine.boost(4, on: pods, usual: speakers) == 1, "an app that was sent to the headphones isn't boosted there")
}

func engineTests() {
    var turns = Turns(at: 0), count: UInt32 = 0
    for second in 1...9 { count += 90; turns.see(count, at: Double(second)); check(!turns.stands(at: Double(second)), "paused, but its route is asked for sound: nothing is wrong") }
    turns.see(count, at: 11)
    check(!turns.stands(at: 11) && turns.stands(at: 12), "macOS stopped asking")
    turns.begin(at: 20)
    check(!turns.stands(at: 22), "it starts again")
    var tries = Tries()
    check(tries.may(at: 0), "a first try")
    tries.fail(at: 0)
    check(!tries.may(at: 0.05) && tries.may(at: 0.4), "news in between don't use up the tries")
    tries.fail(at: 0.4); tries.fail(at: 0.8)
    check(tries.isOver && !tries.may(at: 99), "three are enough")
}

func wantTests() {
    check(Want().isUsual && !Want(level: 0.99).isUsual && !Want(muted: true).isUsual && !Want(output: "x").isUsual, "what is as usual")
    check(Want(level: 0.5, muted: true).gain == 0 && near(Want(level: 0.5).gain, 0.25), "silent wins")
    check(Want().stepped(false).percent == 90 && Want(level: 0.33).stepped(false).percent == 30 && Want(level: 0.33).stepped(true).percent == 40, "steps go to the next tenth")
    check(Want(level: 0.1).stepped(false).level == 0 && Want(level: 0).stepped(false).level == 0 && Want(level: 1.5).stepped(true).level == 1.5, "the ends")
    check(Want(level: 0.9).stepped(true).isUsual, "back at 100 % it is as usual again")
    check(!Want(level: 0.5, muted: true).stepped(true).muted, "a step is heard")

    let file = FileManager.default.temporaryDirectory.appendingPathComponent("mint-sound-\(UUID().uuidString).json")
    defer { try? FileManager.default.removeItem(at: file) }
    check(Saved.read(file).isEmpty, "no file yet")
    let wants = ["a.b": Want(level: 0.3), "c": Want(level: 1.2, muted: true, output: "AirPods"), "d": Want(), "e": Want(kept: true)]
    try? Saved.write(wants, to: file)
    check(Saved.read(file) == wants.filter { $0.key != "d" }, "what was chosen comes back, and only that")
    try? Data(#"{"a": {"level": 7}, "b": {"level": "x", "muted": true}, "c": {}}"#.utf8).write(to: file)
    check(Saved.read(file) == ["a": Want(level: 1.5), "b": Want(muted: true)], "a strange file: \(Saved.read(file))")
    try? Data(#"{"a": {"level": 0.5}, "b": null, "c": 7, "d": "x"}"#.utf8).write(to: file)
    check(Saved.read(file) == ["a": Want(level: 0.5)], "one broken part doesn't cost the others: \(Saved.read(file))")
    check(Want(level: 0.3, muted: true, output: "pods", kept: true).loudAsUsual == Want(output: "pods", kept: true) && !Want(output: "pods").isChanged("a"), "100 % again, on the same headphones")
    try? Data("nonsense".utf8).write(to: file)
    check(Saved.read(file).isEmpty, "a broken file")

    try? Saved.write([Own.key: Want()], to: file)
    check(Saved.read(file) == [Own.key: Want()], "Mint's voice stays out of the list once it was taken out")
    let half = Want(level: 0.5, kept: true), silent = Want(level: 0.5, muted: true, kept: true)
    check(Own.heard(Voice(level: 0.5, silent: true), half) == silent && Own.heard(nil, half) == half && Own.heard(Voice(level: 0.8), Want()) == Want(level: 0.8), "Mint says how it speaks")
    check(half.isChanged(Own.key) && !Want(muted: true, kept: true).isChanged(Own.key) && !Want(level: 0.5).isChanged(Own.key), "silent is a choice about Mint, not a volume to put back")
    check(Want(muted: true).isChanged("a") && Want(level: 0.5).isChanged("a") && !Want(kept: true).isChanged("a"), "for an app it is")
}

func playerTests() {
    let chrome = Who(pid: 10, bundle: "com.google.Chrome", place: "/Applications/Google Chrome.app", name: "Google Chrome", isApp: true)
    let safari = Who(pid: 20, bundle: "com.apple.Safari", place: "/Applications/Safari.app", name: "Safari", isApp: true)
    let shell = Who(pid: 30, bundle: "com.apple.Terminal", place: "/System/Applications/Utilities/Terminal.app", name: "Terminal", isApp: true)
    func whose(_ pid: pid_t, _ bundle: String, _ path: String, _ itself: Who? = nil, _ owner: Who? = nil) -> Player? {
        Whose.player(pid: pid, bundle: bundle, path: path, itself: itself, owner: owner, family: 99)
    }
    check(whose(10, "com.google.Chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", chrome)?.name == "Google Chrome", "an app")
    check(whose(11, "com.google.Chrome.helper", "/Applications/Google Chrome.app/Contents/Frameworks/x/Helper", nil, chrome)?.key == "com.google.Chrome", "its helper")
    check(whose(21, "com.apple.WebKit.GPU", "/System/Library/Frameworks/WebKit.framework/x/GPU", nil, safari)?.key == "com.apple.Safari", "Safari's sound comes from macOS")
    check(whose(31, "", "/opt/homebrew/bin/mpv", nil, shell)?.key == "file:/opt/homebrew/bin/mpv", "a player in the Terminal isn't the Terminal")
    check(whose(31, "", "/opt/homebrew/bin/mpv", nil, shell)?.name == "mpv", "its name")
    check(whose(40, "com.apple.systemsoundserverd", "/usr/sbin/systemsoundserverd") == nil, "macOS's alerts have a volume of their own")
    check(whose(41, "com.apple.avconferenced", "/usr/libexec/avconferenced")?.isMacsCall == true, "FaceTime")
    let mint = Who(pid: 99, bundle: "io.github.shivatmax.heymint", place: "/Applications/Hey Mint.app", name: "Hey Mint", isApp: false)
    check(whose(98, "", "/Applications/Hey Mint.app/x/python", nil, mint) == nil && whose(99, "", "/Applications/Hey Mint.app/x", mint) == nil, "never Mint's own voice")
    check(whose(50, "", "") == nil, "one that has just ended")

    func program(_ id: UInt32, plays: Bool = false, listens: Bool = false) -> Program { Program(id: id, pid: pid_t(id), bundle: "", plays: plays, listens: listens) }
    let one = Player(key: "z", name: "Z", pid: 1), two = Player(key: "a", name: "A", pid: 2)
    let all = Whose.together([(one, program(9)), (two, program(3)), (one, program(4, plays: true)), (one, program(5, listens: true))])
    check(all.map(\.key) == ["a", "z"] && all[1].programs == [4, 5, 9] && all[1].plays && all[1].listens && !all[0].plays, "an app and its helpers are one row")
    let copies = Whose.together([(Player(key: "b", name: "B", pid: 7), program(1)), (Player(key: "b", name: "B", pid: 8), program(2, plays: true))])
    check(copies.count == 1 && copies[0].pid == 8, "of two copies of a browser, the one that plays is asked for its tabs")
}

func siteTests() {
    check(Sites.host("https://www.Example.com/watch?v=1") == "example.com" && Sites.host(" m.example.com ") == "example.com" && Sites.host("http://a.b:80/") == "a.b", "an address")
    check(["", "example", "two words.com", "file:///a.b", "https://", "example.", "chrome://settings"].allSatisfy { Sites.host($0) == nil }, "no address")
    check(Sites.host("m.com") == "m.com" && Sites.host("www.com") == "www.com", "short ones")
    check(Sites.key(typed: "https://meet.google.com/abc-defg-hij") == "site:meet.google.com" && Sites.key(typed: "teams.live.com") == "site:teams.microsoft.com", "one that is known")
    check(Sites.key(typed: "twitch.tv") == "site:twitch.tv" && Sites.named("site:twitch.tv").name == "twitch.tv", "one that isn't")
    let keys = ["site:youtube.com", "site:music.youtube.com"]
    check(Sites.of("music.youtube.com", among: keys) == keys[1] && Sites.of("youtube.com", among: keys) == keys[0], "the one that says it exactly")
    check(Sites.of("notyoutube.com", among: keys) == nil && Sites.of("youtube.com.evil.example", among: keys) == nil && Sites.of("", among: keys) == nil, "never one that only looks like it")

    let tube = "site:youtube.com", meet = "site:meet.google.com", both = [tube, meet]
    var choice = Choice()
    check(choice.see(Tabs(open: ["mail.example.com"], front: "mail.example.com"), both, microphone: false, at: 0) == nil, "another website plays")
    check(choice.see(Tabs(open: ["youtube.com", "a.b"], front: "youtube.com"), both, microphone: false, at: 2) == tube, "the one in front")
    check(choice.see(Tabs(open: ["youtube.com", "a.b"], front: "a.b"), both, microphone: false, at: 4) == tube, "it goes on in the background")
    check(choice.see(Tabs(open: ["youtube.com", "meet.google.com"], front: "youtube.com"), both, microphone: true, at: 6) == meet, "a call wins")
    check(choice.see(Tabs(open: ["youtube.com", "meet.google.com"], front: "a.b"), both, microphone: false, at: 8) == meet, "muted in the call")
    check(choice.see(Tabs(open: ["youtube.com"], front: "a.b"), both, microphone: false, at: 10) == nil, "its tab was closed")
    _ = choice.see(Tabs(open: ["youtube.com"], front: "youtube.com"), both, microphone: false, at: 12)
    check(choice.see(Tabs(open: ["youtube.com"], front: "a.b"), both, microphone: false, at: 14) == tube, "in the background")
    check(choice.see(Tabs(open: ["youtube.com"], front: "a.b"), both, microphone: false, at: 200) == tube, "paused for a while, and on")
    check(choice.goesOn(both, at: 230) == tube && choice.goesOn(both, at: 300) == nil && choice.goesOn([meet], at: 230) == nil, "the sound is back: the same website, until the browser answers")
    check(choice.see(Tabs(open: ["youtube.com"], front: "c.d"), both, microphone: false, at: 400) == nil, "long quiet and another page: no telling who plays now")
    check(choice.see(Tabs(open: ["youtube.com"], front: "a.b"), both, microphone: true, at: 201) == nil, "a call on a website that wasn't added")

    let queue = DispatchQueue(label: "test")
    let browsers = Browsers(on: queue) {}
    check(!browsers.see([Player(key: "com.google.Chrome", name: "Chrome", pid: 1, plays: true)], [], at: 0) && browsers.plays.isEmpty, "no website was added: no browser is asked")
    check(!browsers.see([Player(key: "music", name: "Music", pid: 1, plays: true), Player(key: "com.google.Chrome", name: "Chrome", pid: 1)], [tube], at: 0), "none plays: none is asked")
}

func callTests() {
    var calls = Calls()
    let zoom = Player(key: "zoom", name: "Zoom", pid: 1, programs: [1], plays: true, listens: true), music = Player(key: "music", name: "Music", pid: 2, programs: [2], plays: true)
    var quiet = zoom, silent = zoom
    quiet.listens = false
    (silent.listens, silent.plays) = (false, false)
    check(calls.see([zoom, music], at: 0).isEmpty && calls.isWaiting, "not at once")
    check(calls.see([zoom, music], at: 2) == ["zoom"], "a call, and the music isn't one")
    calls = Calls()
    for second in 0...10 { _ = calls.see([zoom], at: Double(second)) }
    for second in 11...100 { check(calls.see([quiet], at: Double(second)) == ["zoom"], "muted in the call, second \(second)") }
    check(calls.see([silent], at: 102) == ["zoom"], "a short silence")
    check(calls.see([silent], at: 106).isEmpty && !calls.isWaiting, "it is over")
    var short = Calls()
    _ = short.see([zoom], at: 0)
    _ = short.see([zoom], at: 1)
    check(short.see([quiet], at: 2).isEmpty && short.see([quiet], at: 3).isEmpty, "a short use of the microphone is no call")
}

private let speakers = Device(id: 1, uid: "speakers", name: "MacBook Air Speakers", transport: kAudioDeviceTransportTypeBuiltIn)
private let pods = Device(id: 2, uid: "pods", name: "Alex's AirPods Pro", transport: kAudioDeviceTransportTypeBluetooth)
private let both_ = Device(id: 3, uid: "both", name: "Multi-Output Device", transport: kAudioDeviceTransportTypeAggregate)
private func app(_ key: String, _ name: String, plays: Bool = true, call: Bool = false) -> Player {
    Player(key: key, name: name, pid: -5, programs: [1], plays: plays, listens: false, isMacsCall: call)
}

func lineTests() {
    var picture = Picture()
    picture.devices = [speakers, pods]
    picture.players = [app("m", "Music", plays: false), app("b", "Browser"), app("t", "TV", plays: false), app("s", "Studio"), app("f", "FaceTime", plays: false, call: true)]
    func keys(_ wants: [String: Want] = [:], heard: [String: Double] = [:], shown: [String] = [], now: Double = 1000) -> [String] {
        Lines.make(picture, wants, heard: heard, shown: shown, now: now, calm: false).map(\.key)
    }
    check(keys() == ["b", "s"], "only those that play")
    check(keys(heard: ["m": 900, "t": 100]) == ["b", "s", "m"], "and one that was heard a moment ago")
    check(keys(["t": Want(level: 0.3)]) == ["b", "s", "t"], "and one with another volume")
    check(keys(shown: ["t", "s"]) == ["t", "s", "b"], "nothing moves while the window is open")
    check(keys(["x": Want(level: 0.3)]) == ["b", "s"], "one that doesn't run isn't there")
    let kept = Lines.make(picture, ["x": Want(level: 0.3, kept: true), "gone": Want(kept: true), "t": Want(kept: true)], heard: [:], shown: [], now: 0, calm: false) { $0 == "x" ? "Extra" : nil }
    check(kept.map(\.name) == ["Browser", "Studio", "Extra", "TV"] && !kept[2].runs && kept[3].runs, "one that is kept is, but not one that was deleted: \(kept.map(\.name))")
    let meet = "site:meet.google.com"
    check(keys([meet: Want(level: 0.5)]) == ["b", "s", meet], "an added website is always there")
    picture.sites = ["b": meet]
    let row = Lines.make(picture, [meet: Want(level: 0.5), "b": Want(level: 0.2)], heard: [:], shown: [], now: 0, calm: false)
    check(row.map(\.key) == [meet, "s"] && row[0].plays && row[0].browser == "Browser" && row[0].name == "Google Meet", "while it plays it stands for its browser")
    picture.sites = [:]
    picture.blind = ["b"]
    check(Lines.make(picture, [meet: Want()], heard: [:], shown: [], now: 0, calm: false).last?.blind == true, "nobody may be asked")
    picture.players.append(app("com.google.Chrome", "Google Chrome"))
    check(!Lines.isBlind(picture), "another browser may be asked")
    picture.blind = ["com.google.Chrome"]
    check(Lines.isBlind(picture), "the only one that runs may not")
    picture.players.removeLast()
    picture.blind = []
    picture.inCall = ["b"]
    let calm = Lines.make(picture, ["s": Want(output: "pods")], heard: [:], shown: [], now: 0, calm: true)
    check(calm.map(\.calmed) == [false, true] && calm[1].output == "Alex's AirPods Pro", "quieter during a call, but not the call")
    check(Lines.make(picture, ["s": Want(output: "gone")], heard: [:], shown: [], now: 0, calm: false)[1].output == "", "headphones that aren't there")
    func mints(_ wants: [String: Want], own: String = "Mint\u{2019}s voice", shown: [String] = []) -> [Line] {
        Lines.make(picture, wants, heard: [:], shown: shown, now: 0, calm: true, own: own)
    }
    check(mints([:]).map(\.key) == ["mint", "b", "s"] && mints([:])[0].runs && !mints([:])[0].calmed, "Mint's voice is there from the start")
    check(mints([:], shown: ["s", "b"]).map(\.key) == ["mint", "s", "b"] && mints(["mint": Want(level: 0.4, kept: true)])[0].want.level == 0.4, "and first")
    check(mints(["mint": Want()]).map(\.key) == ["b", "s"] && mints(["mint": Want(level: 0.4, kept: true)], own: "").map(\.key) == ["b", "s"], "taken out, or Mint doesn't speak")
}

func meantTests() {
    let all = [app("m", "Music"), app("b", "Google Chrome", plays: false), app("s", "Spotify", plays: false), app("f", "FaceTime", call: true)]
    check(Meant.app(all, front: "b", heard: ["b": 5])?.key == "b", "the app in front")
    check(Meant.app(all, front: "b", heard: ["m": 9])?.key == "m", "it never made a sound: the one that plays")
    check(Meant.app(Array(all.dropFirst()), front: nil, heard: ["b": 5, "s": 9])?.key == "s", "nothing plays: the one that did last")
    check(Meant.app(Array(all.dropFirst()), front: "x", heard: [:]) == nil, "nobody")

    func said(_ words: String) -> String { Meant.order(words).map { "\($0.name)|\($0.order)" } ?? "?" }
    check(said("Spotify 30") == "spotify|to(0.3)" && said("Spotify to 30%") == "spotify|to(0.3)" && said("the volume of Spotify at 30 percent") == "spotify|to(0.3)", "a number")
    check(said("mute Google Chrome") == "google chrome|mute" && said("unmute zoom.us") == "zoom.us|unmute", "silent")
    check(said("turn Music down a bit") == "music|quieter" && said("Music half") == "music|to(0.5)" && said("Music back to normal") == "music|normal", "words")
    check(said("Music 900") == "music|to(1.5)" && said("1Password 20") == "1password|to(0.2)" && said("Music nan 20") == "music nan|to(0.2)", "strange numbers")
    check(said("Spotify") == "?" && said("30") == "?" && said("") == "?", "something is missing")
    check(Meant.named("google chrome", all)?.key == "b" && Meant.named("chrome", all)?.key == "b" && Meant.named("spotify app", all)?.key == "s", "its name")
    check(Meant.named("facetime", all) == nil && Meant.named("o", all) == nil && Meant.named("…", all) == nil, "no telling")
    check(Meant.named("o", [app("m", "Radio"), app("s", "Spotify", plays: false)])?.key == "m", "two are called so: the one that plays")
    let mint = Player(key: Own.key, name: Own.name("Mint"), pid: 0)
    check(["mint", "mint's voice", "Mint\u{2019}s voice"].allSatisfy { Meant.named($0, [mint] + all)?.key == Own.key }, "Mint itself")
    check(Meant.apply(.louder, to: Want(level: 0.5)).percent == 70 && Meant.apply(.quieter, to: Want(level: 0.1)).level == 0, "a word is two steps")
    check(Meant.apply(.to(0.4), to: Want(muted: true, output: "x")) == Want(level: 0.4, output: "x") && Meant.apply(.normal, to: Want(level: 0.4, muted: true, output: "x")) == Want(output: "x"), "orders")
    check(said("Spotify louder by 10") == "spotify|by(0.1)" && said("turn up Spotify by 20 percent") == "spotify|by(0.2)" && said("turn Spotify down 10 percent") == "spotify|by(-0.1)", "so much more or less")
    check(said("turn Spotify down to 30") == "spotify|to(0.3)" && said("Spotify by 10") == "?", "down to is no step; by without up or down is no telling")
    check(Meant.apply(.by(0.1), to: Want(level: 0.5)).percent == 60 && Meant.apply(.by(-0.3), to: Want(level: 0.2)).level == 0, "steps")

    let here = [Player(key: "slack", name: "Slack", pid: 0), Player(key: "zoom", name: "zoom.us", pid: 0), Player(key: "com.apple.FaceTime", name: "FaceTime", pid: 0)]
    let web = Player(key: "site:app.slack.com", name: "Slack on the web", pid: 0)
    func whom(_ name: String, _ known: [Player] = all) -> String? { Meant.whom(name, known: known) { here }?.key }
    check(whom("slack") == "slack" && whom("slack", all + [web]) == "slack" && whom("zoom") == "zoom", "a closed app, not its website")
    var loud = web
    loud.plays = true
    check(whom("slack", all + [loud]) == web.key, "but its website if that plays")
    check(whom("google meet") == "site:meet.google.com" && whom("youtube") == "site:youtube.com" && whom("slack on the web") == web.key && whom("twitch.tv") == "site:twitch.tv", "a website by its own name")
    check(whom("facetime") == nil && whom("facetime", all + [Player(key: "com.apple.FaceTime", name: "FaceTime", pid: 9, plays: true)]) == nil, "FaceTime's calls keep their volume")
    check(whom("discord") == nil && whom("discord web") == "site:discord.com" && whom("spotify") == "s", "never a website nobody spoke of")
}

// --- the window, never on the screen

@MainActor
private final class Owner: MixerOwner {
    var did: [String] = []
    func move(_ key: String, to level: Double) { did.append("move \(key) \(level)") }
    func mute(_ key: String) { did.append("mute \(key)") }
    func back(_ key: String) { did.append("back \(key)") }
    func allBack() { did.append("all") }
    func play(_ key: String, on output: String) { did.append("play \(key) \(output)") }
    func keep(_ key: String, _ on: Bool) { did.append("keep \(key) \(on)") }
    func add() -> NSMenu { NSMenu() }
    func main(_ level: Double) { did.append("main \(level)") }
    func mainMute() { did.append("mainMute") }
    func boost(_ by: Double) { did.append("boost \(by)") }
    func use(_ device: Device) { did.append("use \(device.uid)") }
    func options() {}
    func allow() {}
    func closed() {}
}

@MainActor
private func fits(_ view: NSView, _ what: String) {
    for sub in view.subviews where !sub.isHidden && !(sub is NSScrollView) && !(sub is NSScroller) && !(view is NSButton) {
        let inside = view.bounds.insetBy(dx: -0.6, dy: -0.6).contains(sub.frame)
        check(inside || view.enclosingScrollView != nil, "\(what): \(type(of: sub)) \(sub.frame) is outside \(view.bounds)")
        if let text = sub as? NSTextField, text.lineBreakMode == .byWordWrapping {
            let high = text.cell?.cellSize(forBounds: NSRect(x: 0, y: 0, width: text.frame.width, height: 900)).height ?? 0
            check(high <= text.frame.height + 1, "\(what): words are cut off: \(text.stringValue)")
        }
        fits(sub, what)
    }
}
@MainActor
private func picture(_ view: NSView, _ name: String) {
    guard let folder = ProcessInfo.processInfo.environment["MINT_SOUND_PICTURES"], let made = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return }
    view.layoutSubtreeIfNeeded()
    view.cacheDisplay(in: view.bounds, to: made)
    try? made.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: folder).appendingPathComponent(name + ".png"))
}

@MainActor
func windowTests() {
    let owner = Owner()
    let slide = Slide(main: false)
    slide.setFrameSize(NSSize(width: 220, height: 20))
    slide.onMove = { owner.did.append("slide \($0)") }
    check(slide.level(at: 0) == 0 && slide.level(at: 220) == 1.5 && slide.level(at: -50) == 0 && slide.level(at: 999) == 1.5, "the slider's ends")
    let whole = 10 + 200 / 1.5
    check(slide.level(at: whole) == 1 && slide.level(at: whole + 3) == 1 && slide.level(at: whole - 3) == 1 && slide.level(at: whole + 9) > 1, "it holds on at 100 %")
    slide.set(0.5)
    check(slide.accessibilityPerformIncrement() && slide.level == 0.55 && owner.did == ["slide 0.55"], "VoiceOver moves it: \(owner.did)")
    check(slide.accessibilityValueDescription() == "55 percent", "and says it")
    slide.isEnabled = false
    check(!slide.accessibilityPerformDecrement() && slide.level == 0.55, "one that can't be moved")
    let main = Slide(main: true)
    main.setFrameSize(NSSize(width: 220, height: 20))
    check(main.level(at: 999) == 1 && main.level(at: 110) == 0.5, "the Mac's own ends at 100 %")

    let mixer = Mixer(owner)
    func sight(_ lines: [Line], _ state: Picture.State = .fine, level: Double? = 0.6, output: Device = speakers) -> Sight {
        Sight(output: output, devices: [speakers, pods, both_], level: level, lines: lines, state: state)
    }
    func line(_ key: String, _ name: String, _ want: Want = Want(), plays: Bool = true) -> Line { Line(key: key, name: name, pid: -5, want: want, plays: plays) }
    var strong = sight([line("m", "Music", Want(level: 0.45))])
    fits(mixer.view(strong), "no boost")
    check(mixer.chips.map(\.isOn) == [true, false, false, false, false] && mixer.chips.map(\.title) == ["Off", "150 %", "200 %", "300 %", "400 %"], "the boost is off: \(mixer.chips.map(\.title))")
    strong.lines = []
    check(!strong.changed, "nothing to put back")
    mixer.chips[4].performClick(nil)
    check(owner.did.last == "boost 4.0", "a boost is one click")
    strong.boost = 2
    let boosted = mixer.view(strong)
    fits(boosted, "a boost")
    picture(boosted, "boost")
    check(mixer.chips.map(\.isOn) == [false, false, true, false, false] && strong.changed, "200 %")
    strong.boost = 2.6
    _ = mixer.view(strong)
    check(mixer.chips.map(\.title) == ["Off", "150 %", "200 %", "260 %", "400 %"] && mixer.chips[3].isOn, "one that was asked for by voice")
    (strong.boost, strong.output) = (1, both_)
    _ = mixer.view(strong)
    check(mixer.chips.allSatisfy { !$0.isEnabled }, "several outputs can't")
    let none = mixer.view(sight([]))
    fits(none, "nothing plays")
    picture(none, "empty")
    var long = line("l", "An app whose name is far too long for this window", Want(level: 0.35)), call = line("f", "FaceTime"), lost = line("x", "Player")
    long.output = "Alex's AirPods Pro"
    call.isCall = true
    lost.failed = true
    let some = [line("m", "Music", Want(level: 0.45)), line("b", "Browser"), line("v", "Video", Want(level: 1.3)), line("q", "Chat", Want(level: 0.8, muted: true)), long, call, lost]
    let view = mixer.view(sight(some))
    fits(view, "seven apps")
    picture(view, "apps")
    check(mixer.keysShown == ["m", "b", "v", "q", "l", "f", "x"], "every app has a row")
    check(mixer.row("m")?.number.stringValue == "45 %" && mixer.row("q")?.number.stringValue == "Silent" && mixer.row("v")?.slide.level == 1.3, "what they say")
    check(mixer.row("f")?.slide.isEnabled == false && mixer.row("x")?.slide.isEnabled == false && mixer.row("m")?.slide.isEnabled == true, "those that can't change")
    if let row = mixer.row("m"), let first = some.first {
        let menu = row.menu(first)
        check(menu.items.map(\.title) == ["Back to 100 %", "Keep in the list", "", "Play Music on", "The Mac's output (MacBook Air Speakers)", "MacBook Air Speakers", "Alex's AirPods Pro"], "its menu: \(menu.items.map(\.title))")
        menu.performActionForItem(at: 6)
        menu.performActionForItem(at: 0)
        check(owner.did.suffix(2) == ["play m pods", "back m"], "and what it does")
        menu.performActionForItem(at: 1)
        check(owner.did.last == "keep m true", "it stays in the list")
        row.silence.performClick(nil)
        check(owner.did.last == "mute m", "the speaker makes it silent")
        let same = mixer.view(sight([line("m", "Music", Want(level: 0.2)), line("n", "News")]))
        check(mixer.row("m") === row && row.slide.level == 0.2 && mixer.row("b") == nil, "a row stays the same one, and those that are gone are gone")
        fits(same, "two apps")
    }
    var meet = line("site:meet.google.com", "Google Meet", Want(level: 1.2, kept: true)), blind = line("site:twitch.tv", "twitch.tv", plays: false)
    (meet.browser, blind.blind) = ("Google Chrome", true)
    let logos = Sites.known.dropFirst().map { line($0.key, $0.name, Want(level: 0.6, kept: true), plays: false) }
    let sites = mixer.view(sight([meet, blind] + logos.prefix(5)))
    fits(sites, "websites")
    picture(sites, "sites")
    check(Sites.known.allSatisfy { site in Bundle.main.resourceURL.map { NSImage(contentsOf: $0.appendingPathComponent(site.logo + ".svg"))?.isValid == true } ?? false }, "every known website has its logo")
    check(mixer.row("site:twitch.tv")?.number.stringValue == "not allowed yet", "a browser that may not be asked")
    let own = Line(key: Own.key, name: Own.name("Mint"), pid: 0, want: Want(level: 0.8, kept: true))
    let alone = mixer.view(sight([own]))
    fits(alone, "Mint alone")
    picture(alone, "mint")
    check(mixer.row(Own.key)?.icon.image != nil && mixer.row(Own.key)?.slide.isEnabled == true, "Mint's own row")
    check(mixer.row(Own.key)?.menu(own).items.map(\.title) == ["Back to 100 %", "Remove from the list"], "its menu has no outputs")
    let pair = mixer.view(sight([own, line("m", "Music", Want(level: 0.45))]))
    fits(pair, "Mint and an app")
    picture(pair, "mint-and-app")
    check(pair.frame.height < alone.frame.height + Mixer.row, "the words about apps go when there is one")
    for (state, name) in [(Picture.State.asking, "asking"), (.refused, "refused"), (.several, "several")] {
        let view = mixer.view(sight([line("m", "Music", Want(level: 0.45))], state, output: state == .several ? both_ : speakers))
        fits(view, name)
        picture(view, name)
    }
    let many = mixer.view(sight((0..<14).map { line("k\($0)", "App \($0)") }, level: nil, output: Device(id: 9, uid: "tv", name: "TV", transport: kAudioDeviceTransportTypeHDMI)))
    check(many.frame.height < 560, "many apps scroll: \(many.frame.height)")
    fits(many, "fourteen apps")
    picture(many, "many")
}
