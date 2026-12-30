// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What can go wrong quietly: what is remembered, which key it was, when it must be silent, the sounds' loudness, files from strangers, and the window.

import AppKit
import AVFoundation
import CoreAudio
import SwiftUI

private let nowhere = URL(fileURLWithPath: "/nowhere")
private func bank(_ state: State, packs: URL = nowhere, sounds: URL = nowhere, clicks: Bool = false) -> Bank { Bank(state, packs: packs, sounds: sounds, clicks: clicks) }
private func state(_ board: String, _ keys: [String: Own] = [:]) -> State { var one = State(); (one.board, one.keys) = (board, keys); return one }

func stateTests() {
    let same = State(said: State().said)
    check(same == State(), "what is said is what is heard")
    let odd = #"{"board": 7, "level": 9, "silent": "yes", "own": [{"id": "own-1", "name": "A", "parts": {"key": "magnetic", "foam": -3, "oil": 2}, "tone": -5}, {"name": "no id"}, 4, {"id": "thock", "name": "Not own"}], "keys": {"36": {"sound": "bell", "pitch": 99, "level": -1}, "x": {"sound": "pop"}, "1": 3}, "more": 1}"#
    guard let read = State(said: odd) else { return check(false, "an odd file can be read") }
    check(read.board == "thock" && read.level == 1 && !read.silent, "wrong values become usual ones")
    check(read.own.count == 1 && read.own[0].parts == Parts(foam: 0, oil: 1) && read.own[0].tone == -1, "one bad keyboard doesn't take the others with it: \(read.own)")
    check(read.keys == ["36": Own(sound: "bell", pitch: 12, level: 0)], "the same for keys: \(read.keys)")
    check(State(said: "no") == nil && State(said: 4) == nil, "nonsense is nothing")

    var one = State()
    one.change { $0.tone = -0.25 }
    check(one == State(), "no change, no copy")
    one.change { $0.parts!.key = .clicky }
    check(one.own.count == 1 && one.now.name == "My Thock" && one.now.isOwn && one.now.about == "Built by you" && one.now.parts?.key == .clicky && Shelf.ready("thock")?.parts?.key == .linear, "a ready one is copied")
    one.change { $0.tone = 0.5 }
    check(one.own.count == 1 && one.now.tone == 0.5, "an own one is changed in its place")
    let first = one.board
    one.board = "thock"
    one.change { $0.room = 1 }
    check(one.own.map(\.name) == ["My Thock 2", "My Thock"] && one.now.about == "Deep and soft", "a name of its own: \(one.own.map(\.name))")
    one.looks[first] = "candy"
    one.keys = ["1": Own(sound: "board:\(first)", title: "x"), "2": Own(sound: "board:\(first)", pitch: 2), "3": Own(sound: "file:a.wav")]
    one.board = first
    one.remove(first)
    check(one.own.count == 1 && one.board == one.own[0].id && one.looks.isEmpty && one.keys == ["2": Own(pitch: 2), "3": Own(sound: "file:a.wav")], "what is removed leaves nothing behind: \(one.keys)")
    one.remove("thock")
    check(one.find("thock") != nil, "ready ones stay")
    one.own[0].pack = "abc"
    one.keys["4"] = Own(sound: "file:../../x")
    check(one.files == ["packs/abc", "sounds/a.wav"], "its files, and nothing outside: \(one.files)")

    var round = State(), seen: Set<String> = []
    for _ in Shelf.all { seen.insert(round.board); round.next() }
    check(seen.count == Shelf.all.count && round.board == Shelf.first, "next goes over all of them")
    round.next(by: -1)
    check(round.board == Shelf.all.last!.id, "and back")
    round.board = "own-gone"
    round.next()
    check(round.board == Shelf.first && State(said: #"{"board": "own-gone"}"#)!.now.id == "thock", "a keyboard that is gone")
    let ids = Shelf.all.map(\.id)
    check(Set(ids).count == ids.count && Shelf.all.allSatisfy { board in (board.parts != nil) != (board.tune != nil) && Paint.all.contains { $0.id == board.look } }, "every one on the shelf is whole")
    let file = place.appendingPathComponent("keyboard.json")
    try? one.write(file)
    check(State.read(file) == one && State.read(nowhere) == State(), "written and read again")
}

func keyTests() {
    for european in [true, false] {
        let keys = Keys.layout(european: european)
        check(keys.allSatisfy { $0.x >= 0 && $0.y >= 0 && $0.x + $0.wide <= Keys.wide && $0.y + $0.high <= Keys.high }, "all keys lie inside")
        for (n, a) in keys.enumerated() {
            for b in keys[(n + 1)...] where a.x < b.x + b.wide - 0.001 && b.x < a.x + a.wide - 0.001 && a.y < b.y + b.high - 0.001 && b.y < a.y + a.high - 0.001 { check(false, "\(a.code) lies on \(b.code)") }
        }
        check(Set(keys.map(\.code)).count == keys.count, "every key once")
    }
    check(Keys.side(53) < -0.8 && Keys.side(51) > 0.8 && abs(Keys.side(49)) < 0.2 && Keys.side(999) == 0 && Keys.side(76) == 1, "left is left")
    check(Keys.kind(49) == .space && Keys.kind(36) == .enter && Keys.kind(76) == .enter && Keys.kind(56) == .side && Keys.kind(0) == .letter && Keys.kind(4000) == .letter, "kinds")
    check(Keys.top(0) == 111 && Keys.top(3) == 122 && Keys.top(12345) == nil, "the keys with pictures")
}

func fingerTests() {
    var hand = Fingers()
    check(hand.key(4, down: true) == true && hand.key(4, down: true, repeats: true) == nil && hand.key(4, down: false) == false && hand.key(4, down: false) == nil, "one sound down, one up, none while it is held")
    let left = CGEventFlags(rawValue: 0x20002), both = CGEventFlags(rawValue: 0x20006), right = CGEventFlags(rawValue: 0x20004)
    check(hand.flags(56, left) == true && hand.flags(60, both) == true && hand.flags(56, right) == false && hand.flags(60, []) == false, "both Shifts, one after the other")
    check(hand.key(36, down: true) == true && hand.key(36, down: true) == true && hand.key(36, down: false) == false, "one whose release was swallowed sounds the next time")
    check(hand.flags(57, []) == true && hand.flags(57, []) == true && hand.flags(1, []) == nil, "Caps Lock each time")
    _ = hand.key(4, down: true)
    hand.clear()
    check(hand.held.isEmpty && hand.key(4, down: false) == nil, "nothing hangs")
}

func wishTests() {
    var own = Shelf.ready("thock")!
    (own.id, own.name) = ("own-1", "Café 60")
    let all = [own] + [("own-2", "No 1"), ("own-3", "Quiet work"), ("own-4", "Mickey Mouse"), ("own-5", "My keyboard"), ("own-6", "Off")].map { Board($0.0, $0.1, "", "mint", Parts()) } + Shelf.all
    func means(_ words: String) -> String {
        switch Wish(words, all) {
        case .board(let board): return board.id
        case .level(let level): return "\(level)"
        case .by(let by): return by > 0 ? "+\(by)" : "\(by)"
        case .silent(let on): return on ? "off" : "on"
        case .mouse: return "mouse"
        case nil: return "?"
        }
    }
    for (words, right) in [("typewriter", "typewriter"), ("the typewriter please", "typewriter"), ("Music Box", "musicbox"), ("musicbox", "musicbox"), ("whisper", "hush"), ("felt piano", "piano"), ("piano", "piano"), ("cafe 60", "own-1"),
                           ("40", "0.4"), ("40 %", "0.4"), ("250", "1.0"), ("0", "0.0"), ("louder", "+0.15"), ("quieter by 20", "-0.2"), ("turn it up to 80", "0.8"), ("off", "off"), ("on", "on"), ("Mute", "off"), ("type", "typewriter"),
                           ("rain", "drops"), ("mouse clicks off", "mouse"), ("turn off the mouse clicks", "mouse"), ("mute the clicks", "off"), ("stop the clicking", "off"), ("no clicks", "off"), ("clicks", "click"), ("click please", "click"), ("turn off the typewriter", "off"),
                           ("set it up as a typewriter", "typewriter"), ("glass", "glass"), ("raindrop", "drops"), ("turn it down", "-0.15"),
                           ("no, use the typewriter", "typewriter"), ("no, make it louder", "+0.15"), ("don't stop, louder", "+0.15"), ("not off, on", "on"), ("there is no sound", "?"), ("make it less quiet", "+0.15"), ("not so quiet", "+0.15"), ("too loud", "-0.15"),
                           ("the quiet one", "own-3"), ("be quiet", "off"), ("no sound please", "off"), ("stop the sounds", "off"), ("turn it off", "off"), ("sound like rain", "drops"), ("drums", "drums"), ("play something with keys", "?"), ("surprise me with something", "?"),
                           ("the No 1 keyboard", "own-2"), ("quiet work keyboard", "own-3"), ("mickey mouse keyboard", "own-4"), ("no", "off"), ("something wooden", "cabin"), 
                           ("mute my keyboard", "off"), ("turn off my keyboard", "off"), ("stop my keyboard sounds", "off"), ("make my keyboard louder", "+0.15"), ("my keyboard volume 30", "0.3"), ("my keyboard is too loud", "-0.15"), ("use my keyboard", "own-5"), ("put my keyboard on", "own-5"), ("don't turn off my keyboard", "own-5"), ("quiet, I'm on a call", "off"), ("be quiet, I am on the phone", "off"), ("can you be quiet", "off"), ("stop the typewriter sound", "off"), ("no more typewriter", "off"), ("can you stop the clicking", "off"), ("could you stop the sound", "off"), ("stop making noise", "off"), ("turn it off, it's too loud", "off"), ("mute it, I don't want it", "off"), ("don't turn it off", "on"), ("don't mute it", "on"), ("not loud enough", "+0.15"), ("it's not loud enough", "+0.15"), ("not quiet enough", "-0.15"), ("it's not so loud", "-0.15"), ("not so loud please", "-0.15"), ("less loud", "-0.15"), ("turn it off and use the piano", "piano"), ("stop, use the typewriter", "typewriter"), ("I want you to stop the typewriter", "off"), ("make the typewriter louder", "+0.15"), ("turn down the typewriter", "-0.15"), ("I'm on the phone", "?"), ("I hear no sound", "?"), ("something quiet", "own-3"), ("nan", "?"), ("inf", "?"), ("typewriter 1", "typewriter"), ("turn on", "on"), ("turn it back on", "on"), ("unmute", "on"), ("silence", "off"), ("go silent", "off"), ("too quiet", "+0.15"), ("it is too quiet", "+0.15"), ("turn off quiet work", "off"), ("turn off mickey mouse", "off"), ("volume 35", "0.35"), ("35 percent", "0.35"), ("volume to 100", "1.0"), ("stop being quiet", "+0.15"), ("make it quiet", "off"), ("make it quieter", "-0.15"), ("keep it quiet", "off"), ("change to marble", "marble"), ("give me the drum machine", "drums"), ("I'd like the music box", "musicbox"), ("turn the volume down to 20", "0.2"), ("lower it by 5", "-0.05"), ("up", "+0.15"), ("down", "-0.15"),
                           ("shut up", "off"), ("disable the keyboard sounds", "off"), ("enable the sounds", "on"), ("I don't want any sound", "off"), ("don't make any noise", "off"), ("can you turn the clicks back on please", "on"), ("full volume", "1.0"), ("half volume", "0.5"), ("increase the volume", "+0.15"), ("reduce it", "-0.15"), ("it's too noisy", "-0.15"), ("change my keyboard to typewriter", "typewriter"), ("make my keyboard sound like rain", "own-5"), ("set my keyboard to 40", "0.4"), ("set my keyboard to marble", "marble"), ("my keyboard should be quiet", "off"), ("stop using my keyboard and use thock", "thock"), ("replace the marimba with bubbles", "bubbles"), ("switch it off", "off"), ("quiet down", "off"), ("soft and deep", "own-1"),
                           ("turn on silent mode", "off"), ("turn on silent", "off"), ("turn on quiet mode", "off"), ("enable silent mode", "off"), ("switch on silent mode", "off"), ("start silent mode", "off"), ("turn silent mode on", "off"), ("silent mode on", "off"), ("mute on", "off"), ("I need quiet", "off"), ("I want quiet", "off"), ("I want some quiet", "off"), ("give me some quiet", "off"), ("could you be a bit quiet", "off"), ("switch to quiet", "off"), ("change it to quiet", "off"), ("put it on silent", "off"), ("set to silent", "off"), ("set it to silent", "off"), ("switch to silent", "off"), ("go to silent", "off"), ("set my keyboard to silent", "off"), ("put my keyboard on silent", "off"), ("don't make a sound", "off"), ("do not make noise", "off"), ("I don't want to hear it", "off"), ("shh", "off"), ("hush", "off"), ("quieten", "off"), ("pause the sounds", "off"), ("be quiet, don't use thock", "off"), ("quiet", "off"), ("turn off silent mode", "on"), ("turn silent mode off", "on"), ("disable silent mode", "on"), ("turn off the mute", "on"), ("mute off", "on"), ("no more silence", "on"), ("turn the sound on", "on"), ("too soft", "+0.15"), ("it's too soft", "+0.15"), ("turn it down to zero", "0.0"), ("volume zero", "0.0"), ("zero volume", "0.0"), ("set volume to zero", "0.0"), ("why is it silent", "?"), ("don't make it quiet", "+0.15"), ("a quiet one", "own-3"), ("switch to the quiet one", "own-3"), ("I don't hear any sound", "?"), ("make it quiet, not silent", "off"), ("turn it off, quiet please", "off"), ("off, quiet", "off"),
                           ("silent mode, no sound", "off"), ("no sound, silent mode", "off"), ("quiet mode, turn off the sounds", "off"), ("turn it off, silent mode", "off"), ("no more noise, quiet mode", "off"), ("no, silent mode", "off"), ("go to silent mode and stop the noise", "off"), ("turn off, quiet please", "off"), ("switch off, silent", "off"), ("why is it still on, turn it off", "off"), ("why don't you mute it", "off"), ("I don't know why but turn it off", "off"), ("that's why I want it off", "off"), ("why is this thing still on, mute it", "off"), ("why is it muted", "?"), ("why is it off", "?"), ("the keyboard doesn't make a sound", "?"), ("it won't make a sound", "?"), ("not that sound", "?"), ("they don't make any noise", "?"), ("it's soft, louder please", "+0.15"), ("soft, turn it up", "+0.15"), ("the soft one louder", "+0.15"), ("very soft, turn it up", "+0.15"), ("make the soft keyboard louder", "+0.15"),
                           ("turn mute off", "on"), ("turn the mute off", "on"), ("mute mode off", "on"), ("switch off silent mode", "on"), ("switch off quiet mode", "on"), ("switch off the mute", "on"), ("turn off silent", "on"), ("switch off silent", "on"), ("stop silent mode", "on"), ("turn off the keyboard silent mode", "on"), ("quiet mode disable", "on"), ("turn the silent mode off", "on"), ("don't turn it on", "?"), ("do not turn on the keyboard", "?"), ("don't make it louder", "?"), ("not louder, quieter", "-0.15"), ("max", "1.0"), ("half", "0.5"), ("turn off, silent", "off"), ("switch off, quiet mode", "off"),
                           ("don't turn the volume up", "?"), ("don't turn the volume down", "?"), ("don't make the typing louder", "?"), ("don't make the clicks louder", "?"), ("don't put it any louder", "?"), ("don't turn down the clicks", "?"), ("don't lower the piano", "?"), ("don't turn up the volume", "?"), ("it's not loud, turn it up", "+0.15"), ("it's not very loud, turn it up", "+0.15"), ("not loud, louder", "+0.15"), ("not that, louder", "+0.15"), ("why not turn it up", "+0.15"), ("turn off the silent keyboard", "off"), ("switch off the silent switches", "off"), ("switch off the silent one", "off"), ("turn off the silent sounds", "off"), ("why not turn it off", "off"), ("why not turn it on", "on"), ("why not make it quieter", "-0.15"), ("set it to max", "1.0"), ("set it to full", "1.0"), ("turn it up to full", "1.0"), ("it's too loud", "-0.15"), ("don't make it louder, use the piano", "piano"),
                           ("", "?"), ("xylophone", "?"), ("!!", "?")] {
        check(means(words) == right, "“\(words)” is \(means(words)), not \(right)")
    }
    // who asks for silence gets it, whatever else is said around it
    let silences = ["off", "mute", "stop", "quiet", "be quiet", "silence", "silent mode", "turn it off", "turn off my keyboard", "mute the typewriter", "stop the clicks", "no sound", "no more noise", "I need quiet", "don't make a sound", "turn on silent mode", "shut up", "set it to silent", "quiet mode on"]
    for silence in silences {
        for around in ["#", "please #", "# please", "# now", "no, #", "ok, #", "hey, #", "can you do this: #", "why is it still on, #", "why don't you listen, #", "#, it's too loud", "#, I'm on a call", "#, thanks", "I said #", "it's too loud, #", "my keyboard, #", "#, my keyboard"] + silences.map({ "#, \($0)" }) {
            let words = around.replacingOccurrences(of: "#", with: silence)
            check(means(words) == "off", "“\(words)” is \(means(words)), not off")
        }
    }
    if case .board(let quiet)? = Wish("the quiet one", Shelf.all) { check(quiet.id == "hush", "the quiet one is \(quiet.id)") } else { check(false, "the quiet one is none") }
    for board in Shelf.all {
        for (words, right) in [("the \(board.name) please", board.id), ("use \(board.name)", board.id), ("no, I want \(board.name)", board.id), ("turn off the \(board.name)", "off"), ("stop the \(board.name) sounds", "off"), ("\(board.name) louder", "+0.15")] {
            check(means(words) == right, "“\(words)” is \(means(words)), not \(right)")
        }
    }
    for board in Shelf.all { check(means(board.name) == board.id, "“\(board.name)” is \(means(board.name))") }
    check(Keyboard.step(0.6, 0.1) == 0.7 && Keyboard.step(1, 0.1) == 1 && Keyboard.step(0.05, -0.1) == 0.05, "louder and quieter have ends")
}

private func render(_ mixer: Mixer, _ frames: Int = 128, now: UInt64? = nil) -> (left: [Float], right: [Float]) {
    var left = [Float](repeating: 9, count: frames), right = left
    mixer.render(frames, &left, &right, now: now ?? mach_absolute_time())
    return (left, right)
}

func mixerTests() {
    let mixer = Mixer(), one = Clip([Float](repeating: 0.5, count: 200)), wide = Clip([Float](repeating: 0.2, count: 200), [Float](repeating: -0.2, count: 200))
    check(render(mixer).left.allSatisfy { $0 == 0 }, "nothing is silence")
    mixer.add(Bank.Play(clip: one, step: 1, gain: 1, pan: -0.5), volume: 0.5)
    let first = render(mixer)
    check(abs(first.left[0] - 0.25) < 0.001 && abs(first.right[0] - 0.125) < 0.001, "loudness and side: \(first.left[0]) \(first.right[0])")
    let second = render(mixer)
    check(second.left[60] > 0.2 && second.left[80] == 0 && mixer.sounding == 0, "it ends where the sound ends")
    mixer.add(Bank.Play(clip: wide, step: 1, gain: 1, pan: 0), volume: 1)
    let both = render(mixer)
    check(both.left[5] > 0.19 && both.right[5] < -0.19, "two sides")
    mixer.drop()
    mixer.add(Bank.Play(clip: one, step: 2, gain: 1, pan: 0), volume: 1)
    check(render(mixer).left[105] == 0, "higher is shorter")
    mixer.add(Bank.Play(clip: one, step: 1, gain: 1, pan: 0), volume: 1)
    check(render(mixer, now: mach_absolute_time() + 24_000_000_000).left[0] == 0 && mixer.sounding == 0, "a click that comes far too late stays silent")
    for _ in 0..<200 { mixer.add(Bank.Play(clip: one, step: 1, gain: 1, pan: 0), volume: 1) }
    let many = render(mixer)
    check(mixer.sounding <= Mixer.most && many.left.allSatisfy { $0 > 0.7 && $0 < 1 }, "two hundred at once don't crackle")
    let mark = mixer.mark
    mixer.add(Bank.Play(clip: one, step: 1, gain: 1, pan: 0), volume: 1)
    mixer.drop(until: mark)
    check(mixer.sounding == 1 && !mixer.sounds(until: mark) && mixer.sounds(until: mixer.mark), "only the older ones end")
    check(Clip([.nan, .infinity, -.infinity, 0]).frames == 4, "a broken sample is no crash")
}

func hushTests() {
    let ours = "io.github.shivatmax.heymint"
    check(Hush.counts("us.zoom.xos", isMints: false) && Hush.counts("", isMints: false) && Hush.counts("com.apple.FaceTime", isMints: false), "a call")
    check(!Hush.counts("com.apple.CoreSpeech", isMints: false) && !Hush.counts(ours + ".app.sound", isMints: true) && !Hush.counts(ours, isMints: true) && !Hush.counts("", isMints: true) && !Hush.counts("org.python.python", isMints: true), "Siri, Mint Sound and Mint waiting for its name are none")
    check(Hush.counts(ours + ".app.studio", isMints: true), "Mint Studio recording is")
    let bluetooth = kAudioDeviceTransportTypeBluetooth, inside = kAudioDeviceTransportTypeBuiltIn, usb = kAudioDeviceTransportTypeUSB
    check(Hush.areOnEars(name: "Alex's AirPods Pro", transport: bluetooth, hears: true) && Hush.areOnEars(name: "External Headphones", transport: inside, hears: false) && Hush.areOnEars(name: "WH-1000", transport: bluetooth, hears: true, kind: "Headphones") && Hush.areOnEars(name: "Headset", transport: usb, hears: true), "on the ears")
    check(["JBL Flip 6", "Bose SoundLink Flex", "UE BOOM 3"].allSatisfy { !Hush.areOnEars(name: $0, transport: bluetooth, hears: true, kind: "Speaker") && !Hush.areOnEars(name: $0, transport: bluetooth, hears: true) }, "a box without wires is for the whole room, and so is what isn't known")
    let said = Data(#"{"SPBluetoothDataType": [{"device_connected": [{"WH-1000": {"device_minorType": "Headphones"}}, {"JBL Flip 6": {"device_minorType": "Speaker"}}], "device_not_connected": [{"Old": {"device_minorType": "Headset"}}]}]}"#.utf8)
    check(Hush.kind("WH-1000", in: said) == "Headphones" && Hush.kind("JBL Flip 6", in: said) == "Speaker" && Hush.kind("Old", in: said) == "" && Hush.kind("x", in: Data("no".utf8)) == "", "what macOS knows of them")
    check(!Hush.areOnEars(name: "MacBook Air Speakers", transport: inside, hears: false) && !Hush.areOnEars(name: "Kitchen Speaker", transport: bluetooth, hears: false) && !Hush.areOnEars(name: "Studio Display", transport: usb, hears: false), "for the whole room")
}

func soundTests() {
    func strength(_ clip: Clip) -> Double { Bank.loudness(clip.middle) }
    for board in Shelf.all {
        let sounds = bank(state(board.id))
        guard let one = sounds.play(38, down: true, wide: true) else { check(false, "\(board.id) is silent"); continue }
        check(one.clip.peak > 0.02 && one.clip.peak < 0.99 && strength(one.clip) * Double(one.gain) < 0.35, "\(board.id): \(one.clip.peak), \(strength(one.clip))")
        for key in Keys.layout(european: false) + Keys.layout(european: true) {
            guard let play = sounds.play(key.code, down: true, wide: true) else { check(false, "\(board.id): key \(key.code) is silent"); continue }
            check(play.step > 0.4 && play.step < 2.5 && play.gain > 0 && abs(play.pan) <= 0.56, "\(board.id) \(key.code): \(play.step) \(play.gain) \(play.pan)")
        }
        check(sounds.size < 6_000_000, "\(board.id) stays small: \(sounds.size)")
        _ = sounds.play(-1, down: true, wide: true)
        _ = sounds.play(70_000, down: false, wide: false)
    }
    let thock = bank(state("thock"))
    var before: ObjectIdentifier?, same = 0
    for _ in 0..<60 { let clip = thock.play(3, down: true, wide: false).map { ObjectIdentifier($0.clip) }; if clip == before { same += 1 }; before = clip }
    check(same == 0, "never twice the same in a row")
    check(thock.play(3, down: true, wide: false)?.pan == 0 && thock.play(3, down: false, wide: false) != nil && thock.mouse == nil && bank(State(), clicks: true).mouse != nil, "sides, releases and the mouse")

    let parts = Parts(.clicky, .ceramic, .brass, .acrylic, foam: 0, oil: 0)
    for key in Parts.Switch.allCases { for body in Parts.Case.allCases { var some = parts; (some.key, some.body) = (key, body)
        var own = State()
        own.own = [Board("own-t", "T", "", "mint", some, tone: 1, room: 1)]
        own.board = "own-t"
        let play = bank(own).play(49, down: true, wide: false)
        check(play != nil && play!.clip.peak > 0.02 && play!.clip.peak < 0.99, "\(key) in \(body)")
    } }
    for effect in Tune.effects {
        let play = bank(state("thock", ["36": Own(sound: effect.id, pitch: 12, level: 2)])).play(36, down: true, wide: false)
        check(play != nil && play!.clip.peak > 0.05 && play!.clip.peak < 0.99 && play!.gain > 1.8 && play!.step > 1.9, "the sound \(effect.id): \(play!.clip.peak) \(play!.gain) \(play!.step)")
        check(NSImage(systemSymbolName: effect.symbol, accessibilityDescription: nil) != nil, "its picture \(effect.symbol)")
    }
    let mixed = bank(state("thock", ["1": Own(sound: "board:marimba"), "2": Own(sound: "board:own-gone"), "3": Own(sound: "file:../x.wav"), "4": Own(sound: "nothing"), "5": Own(pitch: -12, level: 0)]))
    check(mixed.play(1, down: false, wide: false) == nil && [2, 3, 4].allSatisfy { mixed.play($0, down: false, wide: false) != nil }, "a key from another keyboard; one whose sound is gone sounds like the keyboard")
    check(mixed.play(5, down: true, wide: false)!.gain == 0 && mixed.play(5, down: true, wide: false)!.step < 0.6, "lower and silent")
}

/// A tone in a file.
private func tone(_ url: URL, seconds: Double = 0.3, hz: Double = 500, loud: Float = 0.1, silent: Double = 0) {
    try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    let format = AVAudioFormat(standardFormatWithSampleRate: 44_100, channels: 2)!, buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(seconds * 44_100))!
    buffer.frameLength = buffer.frameCapacity
    for n in 0..<Int(buffer.frameLength) { for side in 0..<2 { buffer.floatChannelData![side][n] = Double(n) < silent * 44_100 ? 0 : loud * Float(sin(Double(n) * 2 * .pi * hz / 44_100)) } }
    try? AVAudioFile(forWriting: url, settings: format.settings).write(from: buffer)
}
private func write(_ text: String, _ url: URL) {
    try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    try? Data(text.utf8).write(to: url)
}
private func words(_ body: () throws -> Board) -> String { do { return "took " + (try body().name) } catch { return (error as? Trouble)?.words ?? "\(error)" } }

func packTests() {
    let packs = place.appendingPathComponent("packs"), old = place.appendingPathComponent("old"), new = place.appendingPathComponent("new"), files = FileManager.default
    tone(old.appendingPathComponent("sound.wav"), seconds: 2)
    tone(place.appendingPathComponent("secret.wav"))
    write(#"{"name": " Old pack ", "author": "Alex", "key_define_type": "single", "sound": "sound.wav", "defines": {"30": [100, 150], "57": [500, 300], "28": null, "9999": [1, 2], "31": [90000, 50], "x": [1, 2]}}"#, old.appendingPathComponent("config.json"))
    guard let board = try? Pack.take(old, into: packs), let name = board.pack, let read = Pack.read(packs.appendingPathComponent(name)) else { return check(false, "a pack of the first kind: \(words { try Pack.take(old, into: packs) })") }
    check(board.name == "Old pack" && board.about == "By Alex" && board.isOwn, "its name")
    check(Set(read.keys) == [0, 49] && abs(Double(read[0]!.downs[0].frames) / read[0]!.downs[0].rate - 0.15) < 0.005 && abs(Double(read[49]!.downs[0].frames) / read[49]!.downs[0].rate - 0.3) < 0.005, "each key its piece: \(read.keys.sorted())")
    var with = State()
    with.own = [board]
    with.board = board.id
    let play = bank(with, packs: packs).play(0, down: true, wide: false)
    check(play != nil && Bank.loudness(play!.clip.middle) > 0.08 && play!.clip.peak < 0.95, "as loud as the others: \(play.map { Bank.loudness($0.clip.middle) } ?? -1)")
    check(abs(play!.step - 44_100 / 48_000) < 0.02 && bank(with, packs: packs).play(17, down: true, wide: false) != nil, "at its own speed; keys it doesn't know sound too")
    check(bank(with, packs: nowhere).play(0, down: true, wide: false) != nil, "a pack that is gone is no silence")

    tone(new.appendingPathComponent("a.wav"), seconds: 1)
    tone(new.appendingPathComponent("in/b.wav"))
    write(#"{"name": "New", "audio_file": "a.wav", "definitions": {"KeyA": {"timing": [[10, 110], [200, 260]]}, "Space": {"audio_file": "in/b.wav"}, "Digit1": {"audio_file": "../secret.wav"}, "Digit2": {"audio_file": "/etc/hosts"}, "Nope": {}}}"#, new.appendingPathComponent("config.json"))
    let zip = place.appendingPathComponent("new.zip"), job = Process()
    (job.executableURL, job.arguments) = (URL(fileURLWithPath: "/usr/bin/ditto"), ["-c", "-k", "--keepParent", new.path, zip.path])
    try? job.run()
    job.waitUntilExit()
    guard let second = try? Pack.take(zip, into: packs), let kept = Pack.read(packs.appendingPathComponent(second.pack!)) else { return check(false, "a pack of the newer kind, zipped: \(words { try Pack.take(zip, into: packs) })") }
    check(Set(kept.keys) == [0, 49] && kept[0]!.ups.count == 1 && kept[49]!.ups.isEmpty, "releases too; nothing from outside of it: \(kept.keys.sorted())")
    check(Set((try? files.contentsOfDirectory(atPath: packs.appendingPathComponent(second.pack!).path)) ?? []) == ["1.wav", "2.wav", "pack.json"] || (try? files.contentsOfDirectory(atPath: packs.appendingPathComponent(second.pack!).path))?.count == 3, "only its sounds are kept")

    let several = place.appendingPathComponent("several")
    for n in 0...2 { tone(several.appendingPathComponent("press_\(n).wav")) }
    write(#"{"name": "", "key_define_type": "multi", "sound": "press_{0-2}.wav", "soundup": "press_1.wav", "defines": {"57": "press_1.wav"}}"#, several.appendingPathComponent("config.json"))
    let third = try? Pack.take(several, into: packs), all = third.flatMap { Pack.read(packs.appendingPathComponent($0.pack!)) }
    check(third?.name == "Sound pack" && all?[3]?.downs.count == 3 && all?[3]?.ups.count == 1 && all?[49]?.downs.count == 1, "several sounds for each key")

    if let third {
        with.own = [third]
        with.board = third.id
        check(bank(with, packs: packs).size < 600_000, "sounds that all keys share are in memory once: \(bank(with, packs: packs).size)")
    }

    // an own sound that begins with silence is as loud as the others, and comes at once
    let late = place.appendingPathComponent("sounds/late.wav"), soon = place.appendingPathComponent("sounds/soon.wav")
    tone(soon, seconds: 0.5, loud: 0.9)
    tone(late, seconds: 0.5, loud: 0.9, silent: 0.12)
    let two = bank(state("thock", ["1": Own(sound: "file:late.wav"), "2": Own(sound: "file:soon.wav")]), sounds: place.appendingPathComponent("sounds"))
    let a = two.play(1, down: true, wide: false)!.clip, b = two.play(2, down: true, wide: false)!.clip
    check(abs(a.peak / b.peak - 1) < 0.1, "as loud: \(a.peak) \(b.peak)")
    check(a.middle.prefix(200).contains { abs($0) > 0.02 }, "without the silence before it")

    // the loudness of a pack doesn't hang on the order of its keys
    var sum: [Int: Pack.Sound] = [:]
    for code in 0..<48 { sum[code] = Pack.Sound(downs: [Clip((0..<4800).map { (code % 3 == 0 ? 0.3 : 0.05) * Float(sin(Double($0) * 0.07)) })], ups: []) }
    var again: [Int: Pack.Sound] = Dictionary(minimumCapacity: 1000)
    for code in (0..<48).reversed() { again[code] = sum[code] }
    check(Bank.level(sum)[1]!.downs[0].peak == Bank.level(again)[1]!.downs[0].peak, "the same each time")

    let count = (try? files.contentsOfDirectory(atPath: packs.path))?.count
    let link = place.appendingPathComponent("link")
    write(#"{"definitions": {"KeyA": {"audio_file": "x.wav"}}}"#, link.appendingPathComponent("config.json"))
    try? files.createSymbolicLink(at: link.appendingPathComponent("x.wav"), withDestinationURL: place.appendingPathComponent("secret.wav"))
    check(words { try Pack.take(link, into: packs) }.contains("None of its sounds"), "a link that leads out of it")
    write("{}", place.appendingPathComponent("empty/config.json"))
    write("nothing", place.appendingPathComponent("bare/readme.txt"))
    write("not a zip", place.appendingPathComponent("bad.zip"))
    check(words { try Pack.take(place.appendingPathComponent("empty"), into: packs) }.contains("names no key") && words { try Pack.take(place.appendingPathComponent("bare"), into: packs) }.contains("no config.json"), "what isn't one")
    check(words { try Pack.take(place.appendingPathComponent("bad.zip"), into: packs) }.contains("can't be read") && words { try Pack.take(place.appendingPathComponent("secret.wav"), into: packs) }.contains("click a key") && words { try Pack.take(nowhere, into: packs) }.contains("isn't there"), "and files that are none")
    check((try? files.contentsOfDirectory(atPath: packs.path))?.count == count, "what is refused leaves nothing behind")
    check(Pack.list(Data(#"{"defines": {"30": [1e308, 1e308], "31": [-5, 10], "32": ["a", "b"], "33": [1]}, "sound": "s.wav"}"#.utf8))?.keys.count == 2, "odd numbers")
    check(Pack.sound(place.appendingPathComponent("secret.wav"), most: 0.1).map { abs(Double($0.frames) / $0.rate - 0.1) < 0.01 } == true && Pack.sound(place.appendingPathComponent("bad.zip"), most: 1) == nil, "single sounds")
    var far = Pack.Piece(file: "")
    (far.from, far.long) = (1e308, 1e308)
    if let file = try? AVAudioFile(forReading: place.appendingPathComponent("secret.wav")) { check(Pack.clip(file, far, most: 2) == nil, "a piece far behind the end") }
}

@MainActor
func boardTests() {
    let tall = BoardView(european: true)
    for key in Keys.layout(european: true) { check(tall.spot(key.code).map { tall.code(at: $0) } == key.code, "European: a click on \(key.code)") }
    let view = BoardView(european: false)
    for key in Keys.layout(european: false) {
        guard let spot = view.spot(key.code) else { check(false, "key \(key.code) isn't there"); continue }
        check(view.code(at: spot) == key.code && view.bounds.contains(spot), "a click on \(key.code) finds \(view.code(at: spot) ?? -1)")
    }
    check(view.code(at: .zero) == nil && view.code(at: CGPoint(x: -500, y: 9000)) == nil, "beside it is no key")
    check(view.name(of: 49) == "Space" && view.name(of: 123) == "Left arrow" && view.name(of: 36) == "Return" && view.name(of: 999) == "Key", "names")
    for paint in Paint.all { view.show(paint, chosen: 36, special: [1, 2], dim: false) }
    view.press(0, true)
    view.press(0, false)
    view.press(9999, true)
    view.letGo()
    check((view.accessibilityChildren() ?? []).count == Keys.layout(european: false).count, "VoiceOver finds every key")
}

@MainActor
func roomTests() {
    let folder = place.appendingPathComponent("room"), room = Room(folder), files = FileManager.default
    var said: [[String: Any]] = []
    room.say = { said.append($0) }
    room.heard(["quiet": "Silent in Chat"])
    check(room.quiet == "Silent in Chat" && room.window == nil, "no window before it knows the keyboard")
    room.choose("click")
    check(State(said: said[0]["state"])?.board == "click" && said[1]["demo"] as? Bool == true, "a choice is told, then heard")

    // building, and back again
    room.edit { $0.change { $0.parts!.foam = 1 } }
    check(room.state.own.count == 1, "built")
    room.undo()
    check(room.state.own.isEmpty && room.state.board == "click", "back again")
    for n in 1...20 { room.edit(slides: "tone") { $0.change { $0.tone = Double(n) / 20 } } }
    check(room.state.now.tone == 1, "a slider")
    room.undo()
    check(room.state.own.isEmpty && room.state.board == "click", "is one step back")
    room.edit { $0.level = 0.3 }
    room.build()
    let mine = room.state.board
    check(room.state.now.name == "My keyboard" && room.state.own.count == 1, "a new one")
    room.surprise()
    let surprise = room.state.board
    check(surprise != mine && room.state.own.count == 2 && room.state.find(mine)?.parts == Parts(), "a surprise doesn't touch what was built")
    room.surprise()
    check(room.state.board == surprise && room.state.own.count == 2, "the next surprise takes its place")
    for (n, change) in [{ $0.change { $0.name = "Work" } }, { $0.change { $0.tone = 0.31 } }, { $0.looks[$0.board] = "steel" }, { $0.change { $0.parts!.foam = 0.123 } }].enumerated() as EnumeratedSequence<[(inout State) -> Void]> {
        room.edit(change)
        let kept = room.state.now
        room.surprise()
        check(room.state.own.count == 3 + n && room.state.find(kept.id) == kept && room.state.board != kept.id, "one that was changed stays: \(n)")
    }

    room.surprise()
    let lent = room.state.board
    room.own(36) { $0.sound = "board:\(lent)" }
    room.surprise()
    check(room.state.board != lent && room.state.find(lent) != nil, "one that a key sounds like stays too")
    room.own(36) { $0 = Own() }

    // a sound pack: nothing is lost by building beside it, or by removing it by mistake
    let pack = place.appendingPathComponent("old")
    room.addPack([pack])
    for _ in 0..<200 where room.state.now.pack == nil { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
    guard let name = room.state.now.pack else { return check(false, "a pack is taken in: \(room.trouble ?? "")") }
    let kept = folder.appendingPathComponent("packs/\(name)"), id = room.state.board
    var with = room.state
    room.undo()
    check(room.state.find(id) == nil, "one step back")
    with.silent = false
    room.edit { $0 = with }
    room.build()
    check(room.state.find(id)?.pack == name, "building beside a pack")
    room.remove(id)
    check(room.state.find(id) == nil && files.fileExists(atPath: kept.path) && room.trouble?.contains("⌘Z") == true, "its files wait")
    RunLoop.main.run(until: Date().addingTimeInterval(0.01))
    room.undo()
    check(room.state.find(id)?.pack == name, "and it comes back")
    room.tidy()
    check(files.fileExists(atPath: kept.path), "what is used stays")
    room.remove(id)
    room.tidy()
    check(!files.fileExists(atPath: kept.path), "what isn't goes when the window closes")

    // a sound for one key
    room.chosen = 0
    room.dropped([place.appendingPathComponent("secret.wav")])
    guard let file = room.state.keys["0"]?.file else { return check(false, "a sound is taken: \(room.trouble ?? "")") }
    check(room.tab == .keys && room.state.keys["0"]?.title == "secret" && Pack.sound(folder.appendingPathComponent("sounds/\(file)"), most: 4) != nil, "a sound dropped on the window")
    room.own(0) { $0 = Own() }
    room.tidy()
    check(room.state.keys.isEmpty && !files.fileExists(atPath: folder.appendingPathComponent("sounds/\(file)").path), "and gone again")
    room.dropped([place.appendingPathComponent("bad.zip")])
    for _ in 0..<200 where room.trouble?.contains(".zip") != true { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
    check(room.trouble?.contains("can't be read") == true && !room.isGood, "a bad one is told: \(room.trouble ?? "")")

    // the window, not shown
    room.make()
    guard let window = room.window, let content = window.contentView else { return check(false, "a window") }
    check(window.contentRect(forFrameRect: window.frame).size == RoomView.size && !window.isVisible, "its size")
    for tab in Room.Tab.allCases {
        room.tab = tab
        for board in ["thock", "piano", mine] {
            room.edit { $0.board = board }
            let host = NSHostingView(rootView: RoomView(room: room))
            check(host.fittingSize == RoomView.size, "\(tab) with \(board) fits: \(host.fittingSize)")
            content.layoutSubtreeIfNeeded()
        }
    }
    room.heard(["key": 0, "down": true])
    check(room.isDown, "keys that are typed move here too")
    room.heard(["key": 0, "down": false])
    check(!room.isDown, "and come up")
    room.heard(["key": 57, "down": true])
    for _ in 0..<100 where room.isDown { RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
    check(!room.isDown, "also Caps Lock")
    check(RoomView.height(on: 1000) == 742 && RoomView.height(on: 650) == 650 && RoomView.height(on: 300) == 560 && RoomView.height(on: nil) == 742, "a small screen")
    check(NSHostingView(rootView: RoomView(room: room, height: 650)).fittingSize == CGSize(width: 1000, height: 650), "fits there")

    room.surprise()
    let toys = room.state.own.count, toy = room.state.now.name
    room.rename("x")
    room.rename("")
    room.surprise()
    check(room.state.own.count == toys && room.state.now.about == Room.chance, "a name that wasn't kept keeps nothing")
    room.rename("x")
    room.rename("")
    room.remove(room.state.board)
    check(room.trouble?.hasPrefix("\(toy) is gone") == true, "called by its whole name: \(room.trouble ?? "")")
    room.undo()
    room.rename("Toy")
    room.surprise()
    check(room.state.own.count == toys + 1 && room.state.own.contains { $0.name == "Toy" && $0.about == "Built by you" }, "and one with a name stays")

    // a name that is being written; and what is chosen by voice meanwhile
    room.edit { $0.board = mine }
    room.rename("  Wo")
    usleep(900_000)
    room.rename("  Work ")
    room.rename("")
    check(room.state.now.name == "Work", "each letter counts at once: \(room.state.now.name)")
    room.rename("Work")
    room.wrote()
    room.rename("Thock")
    room.wrote()
    check(room.state.now.name == "Thock 2", "no two with one name: \(room.state.now.name)")
    for part in ["Thoc", "T", ""] { room.rename(part) }
    room.tab = .keys
    check(room.state.now.name == "Thock 2", "an empty field brings the old name back: \(room.state.now.name)")
    room.tab = .build
    room.rename("Beta")
    room.undo()
    check(room.state.now.name == "Thock 2", "written before and after another page: two steps: \(room.state.now.name)")
    room.undo()
    check(room.state.now.name == "Work 2", "and the one before: \(room.state.now.name)")
    room.undo()
    check(room.state.now.name == "My keyboard" && room.state.board == mine, "a name is one step, however slowly it was written: \(room.state.now.name)")
    room.rename("Wor")
    room.edit(slides: "tone") { $0.change { $0.tone = 0.2 } }
    room.undo()
    check(room.state.now.name == "Wor" && room.state.now.tone == 0, "and a slider after it another")
    room.edit { $0.change { $0.tone = 0.7 } }
    var other = room.state
    (other.board, other.level) = ("piano", 0.9)
    said = []
    room.heard(["state": other.said, "turn": 4])
    room.undo()
    check(room.state.board == "piano" && room.state.level == 0.9 && room.state.find(mine)?.tone == 0, "⌘Z leaves what was chosen by voice: \(room.state.board)")
    check(said.first?["turn"] as? Int == 4, "it says what it knew")
    room.chosen = 7
    said = []
    room.ring()
    check(said.count == 1 && said[0]["ring"] as? Int == 7, "the one who plays rings the key")
}
