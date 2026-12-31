// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit
import CryptoKit
import Foundation
import LocalAuthentication

// --- the judge

private let alex = Person(id: "alex", name: "Alex", prints: (0..<8).map { someone(1, 0.35, $0) })
private let sam = Person(id: "sam", name: "Sam", prints: (0..<8).map { someone(2, 0.35, $0) })

/// Plays `seconds` of someone in front of the camera, 25 pictures a second. -> the last thing it said, and when it was sure
private struct Story {
    var judge: Judge
    var at = 0.0
    var frame: UInt64 = 0
    var last = Verdict.nobody

    init(_ people: [Person] = [alex, sam], blink: Bool = true) { judge = Judge(people: people, wantsBlink: blink) }

    /// `eyes`: how far open, at each moment of this part
    @discardableResult
    mutating func see(_ who: UInt64?, _ seconds: Double, near: Float = 0.98, far: Float = 0.98, wide: CGFloat = 220, x: CGFloat = 640, yaw: Double = 0, noise: Float = 0.5, eyes: (Double) -> Double = { _ in 0.3 }) -> Verdict {
        let from = at
        while at < from + seconds {
            frame += 1
            let seen = who.map { someone($0, noise, 1000 + frame) }
            last = judge.see(Glimpse(at: at, face: who == nil ? nil : face(yaw: yaw, open: eyes(at - from), wide: wide, x: x), print: seen, near: who == nil ? nil : near, far: who == nil ? nil : far))
            at += 0.04
            if case .yes = last { return last }
            if last == .stranger || last == .flat { return last }
        }
        return last
    }
    mutating func blinks(_ who: UInt64, near: Float = 0.98, far: Float = 0.98) -> Verdict { see(who, 0.6, near: near, far: far) { $0 > 0.2 && $0 < 0.36 ? 0.09 : 0.3 } }
}

func judgeTests() {
    var story = Story()
    check(story.see(1, 1.5) == .blink, "it knows Alex and waits for the eyes")
    check(story.blinks(1) == .yes("alex"), "a blink opens")
    check(story.at < 2.1, "as soon as the eyes are open again")

    story = Story()
    check(story.see(1, 0.5) == .blink && story.at < 0.6 && story.blinks(1) == .yes("alex"), "quick")
    story = Story()
    check(story.see(2, 1) == .blink && story.blinks(2) == .yes("sam"), "the other one is Sam")
    story = Story()
    check(story.see(1, 10) == .blink, "never without a blink")
    story = Story()
    check(story.see(1, 0.4) != .nobody && story.see(1, 5, eyes: { _ in 0.09 }) == .blink, "eyes that stay closed (asleep) don't open it")
    story = Story()
    story.see(1, 1)
    check(story.see(1, 4, eyes: { $0 < 0.9 ? 0.09 : 0.3 }) == .blink, "closed for most of a second: no blink")
    story = Story()
    story.see(1, 1, wide: 95)
    check(story.see(1, 0.6, wide: 95) { $0 > 0.2 && $0 < 0.36 ? 0.09 : 0.3 } == .looking || story.last == .blink, "too far away to trust an eyelid")
    story = Story()
    check(story.see(1, 6, eyes: { Int($0 * 25) % 2 == 0 ? 0.3 : 0.12 }) == .blink, "eyes that flicker from picture to picture are no blink")

    for (near, far) in [(Float(0.5), Float(0.98)), (0.98, 0.5), (0.7, 0.7)] {
        story = Story()
        story.see(1, 1, near: near, far: far)
        if case .yes = story.blinks(1, near: near, far: far) { check(false, "both networks have to believe it (\(near), \(far))") } else { check(true, "") }
    }
    // the blink of someone who looks a little like Alex, and then a picture of Alex
    for noise in [Float(1.45), 1.6, 1.8, 2.0] {
        let other = (1...40).map { someone(1, noise, 77 + UInt64($0) / 100) }
        check(alex.alike(other[0]) < Judge.known, "only a little like Alex")
        for (near, far) in [(Float(0.05), Float(0.05)), (0.98, 0.98)] {
            var judge = Judge(people: [alex], wantsBlink: true), at = 0.0, yes = false
            for n in 0..<36 { _ = judge.see(Glimpse(at: at, face: face(open: n > 24 && n < 29 ? 0.09 : 0.3), print: other[n], near: 0.99, far: 0.99)); at += 0.04 }
            for n in 0..<30 { if case .yes = judge.see(Glimpse(at: at, face: face(), print: someone(1, 0.4, UInt64(n)), near: near, far: far)) { yes = true }; at += 0.04 }
            check(!yes, "a cousin's eyes (\(noise)) and a picture (\(near))")
        }
    }
    // hardly real for a long time, then for one good moment: not enough
    story = Story()
    story.see(1, 2, near: 0.5, far: 0.5)
    story.see(1, 0.3, near: 0.5, far: 0.5) { $0 > 0.1 && $0 < 0.24 ? 0.09 : 0.3 }
    check(story.see(1, 0.5, near: 0.95, far: 0.95) == .blink, "real from the blink on, not only at the end")
    check(story.blinks(1) == .yes("alex"), "the next blink, as a real one, is fine")
    story = Story()
    check(story.see(1, 3, near: 0.2, far: 0.3) == .flat, "a picture is said to be one")
    story = Story(blink: false)
    check(story.see(1, 1) == .yes("alex") && story.at <= 0.5, "without a blink: at once")
    story = Story(blink: false)
    check(story.see(1, 3, near: 0.9, far: 0.99) == .looking, "but it has to be surer")

    story = Story()
    check(story.see(3, 2) == .stranger && story.at < 0.6, "a stranger")
    story = Story(blink: false)
    check(story.see(3, 2) == .stranger, "a stranger, without a blink")
    story = Story()
    for _ in 0..<40 { story.see(1, 0.2); story.see(3, 0.04) }
    check(story.last != .stranger, "a bad picture now and then makes nobody a stranger")
    let cousin = someone(1, 1.6, 77)
    check(alex.alike(cousin) > Judge.perhaps && alex.alike(cousin) < Judge.known, "in between")
    var often = Judge(people: [alex], wantsBlink: true), heard = Verdict.looking, looks = 0
    while looks < 300, heard != .stranger {         // every fifth of them comes close enough
        heard = often.see(Glimpse(at: Double(looks) * 0.04, face: face(), print: looks % 25 < 5 ? someone(1, 0.4, UInt64(looks)) : cousin, near: 0.99, far: 0.99))
        looks += 1
    }
    check(heard == .stranger && looks < 60, "a likeness that is enough only now and then is a stranger's")
    for third in [2, 5, 9] {                        // the owner in poor light: a third of the pictures, in short stretches, not quite enough
        var dim = Judge(people: [alex], wantsBlink: true), last = Verdict.looking
        for n in 0..<300 where last != .stranger {
            last = dim.see(Glimpse(at: Double(n) * 0.04, face: face(), print: n % (third * 3) < third ? cousin : someone(1, 0.4, UInt64(n)), near: 0.99, far: 0.99))
        }
        check(last != .stranger, "poor light makes nobody a stranger (\(third))")
    }
    for (part, theirs) in [(8, false), (12, true), (14, true)] {       // of 25 pictures: where the line is
        var judge = Judge(people: [alex], wantsBlink: true), last = Verdict.looking
        for n in 0..<300 where last != .stranger {
            last = judge.see(Glimpse(at: Double(n) * 0.04, face: face(), print: n % 25 < part ? cousin : someone(1, 0.4, UInt64(n)), near: 0.99, far: 0.99))
        }
        check((last == .stranger) == theirs, "\(part) of 25 pictures not quite enough")
    }
    story = Story([])
    check(story.see(1, 2) == .stranger, "nobody is known: nobody opens")
    story = Story([Person(id: "empty", name: "", prints: [])])
    check(story.see(1, 2) == .stranger, "a person without a look")

    // a known face that takes someone else's place at the last moment
    story = Story()
    story.see(3, 0.3)
    check(story.see(1, 0.2) != .yes("alex"), "pictures of a stranger count for nothing")
    story = Story()
    _ = story.see(1, 1)
    _ = story.see(3, 0.04) { _ in 0.09 }
    check(story.see(1, 0.2) != .yes("alex"), "someone else's blink isn't Alex's")
    story = Story()
    story.see(1, 1)
    check(story.blinks(1) == .yes("alex"), "(the same, by Alex)")
    story = Story()
    story.see(1, 1)
    story.see(1, 0.12) { _ in 0.09 }
    story.see(1, 0.04, x: 1000)
    check(story.see(1, 0.2, x: 1000) != .yes("alex"), "a face that jumps to another place starts anew")
    story = Story()
    story.see(1, 1)
    story.see(nil, 0.6)
    check(story.last == .nobody && story.see(1, 0.2) == .looking, "gone, and back: anew")

    story = Story()
    check(story.see(nil, 1) == .nobody && story.see(1, 1, wide: 60) == .nobody && story.see(1, 1, yaw: 40) == .nobody, "nobody, far away, turned away")
    story = Story()
    story.see(1, 1)
    let before = story.judge
    var judge = before
    check(judge.see(Glimpse(at: 0.1, face: face(), print: someone(1), near: 1, far: 1)) == .looking, "a picture from before starts anew")
    judge = before
    check(judge.see(Glimpse(at: story.at, face: face(), print: [], near: 1, far: 1)) != .yes("alex"), "no numbers, no yes")
    check(Person(id: "", name: "", prints: [someone(1)]).alike([.nan]) == -1, "numbers of another length")
    var many = alex
    for n in 0..<20 { many.learn((0..<12).map { (one: Int) in someone(1, 0.3, UInt64(n * 12 + one + 50)) }) }
    check(many.prints.count == Person.most && Array(many.prints.prefix(8)) == alex.prints, "many looks: the first ones stay")
    var strange = someone(1)
    strange[0] = .nan
    var nan = Story(blink: false)
    for n in 0..<40 { nan.last = nan.judge.see(Glimpse(at: Double(n) * 0.04, face: face(), print: strange, near: 1, far: 1)) }
    check(nan.last == .stranger, "not a number: never a yes")
}

// --- learning a face

func courseTests() {
    func look(_ at: Double, _ who: UInt64 = 1, yaw: Double = 0, pitch: Double = 0, wide: CGFloat = 260, real: Float = 0.9) -> Glimpse {
        Glimpse(at: at, face: face(yaw: yaw, pitch: pitch, wide: wide), print: someone(who, 0.4, UInt64(at * 100) + 5), near: real, far: real)
    }
    var course = Course(), at = 0.0
    check(course.see(Glimpse(at: 0), faces: 0) == .comeIntoView && course.see(look(0), faces: 2) == .onlyYou && course.see(look(0, wide: 90), faces: 1) == .closer, "one, near, in view")
    check(course.see(look(0, yaw: 20), faces: 1) == .straight && course.front.isEmpty, "straight on first")
    var say = Course.Say.straight
    while course.front.count < Course.fronts, at < 5 { say = course.see(look(at), faces: 1); at += 0.05 }
    check(say == .round && at > 0.5 && at < 1.2, "four from the front, not all at the same moment")
    for turn in 0..<8 {
        let angle = Double(turn) / 8 * 2 * .pi
        check(Course.direction(face(yaw: -18 * cos(angle), pitch: 14 * sin(angle))) == turn, "side \(turn)")
        check(course.see(look(at, 9, yaw: -18 * cos(angle), pitch: 14 * sin(angle)), faces: 1) == .round && course.side.count == turn, "someone else's side isn't taken")
        say = course.see(look(at, yaw: -18 * cos(angle), pitch: 14 * sin(angle)), faces: 1)
        at += 0.2
    }
    check(say == .done && course.prints.count == 12 && abs(course.progress - 1) < 0.001, "all round")
    check(Course.direction(face(yaw: 5)) == nil && Course.direction(face(yaw: 60)) == nil, "not turned, turned too far")

    course = Course()
    for n in 0..<4 { say = course.see(look(Double(n) * 0.25, real: 0.1), faces: 1) }
    check(say == .notReal && course.front.isEmpty, "a picture is not learned")
    course = Course()
    for n in 0..<4 { _ = course.see(look(Double(n) * 0.25), faces: 1) }
    for n in 0..<30 { say = course.see(look(2 + Double(n) * 0.04, 9), faces: 1) }
    check(say == .someoneElse, "someone else sat down")
    course = Course()
    for n in 0..<4 { _ = course.see(look(Double(n) * 0.25), faces: 1) }
    for n in 0..<6 { let a = Double(n) / 8 * 2 * .pi; say = course.see(look(2 + Double(n) * 0.2, yaw: -18 * cos(a), pitch: 14 * sin(a)), faces: 1) }
    check(say == .round && course.see(look(16), faces: 1) == .done, "six sides are enough after a while")
}

// --- when to look

func cameraTests() {
    func now(_ kind: Answer.Kind, _ why: Answer.Why? = nil, before: Answer.Why? = nil) -> Answer.Why? { FaceID.inTheWay(Answer(kind: kind, why: why), before: before) }
    check(now(.no, .ask) == .ask && now(.no, .ask, before: .denied) == .ask, "macOS hasn't asked yet, or forgot: there is something to press")
    check(now(.no, .denied) == .denied && now(.no, .refused, before: .ask) == .denied, "refused, long ago or just now")
    check(now(.yes, before: .ask) == nil && now(.yes, before: .denied) == nil && now(.yes) == nil, "allowed")
    check(now(.no, .camera) == nil && now(.no, .camera, before: .camera) == .camera && now(.no, .camera, before: .ask) == nil, "allowed, but there is no camera: only said when one was looked for")
    check(now(.no, Answer.Why.none, before: .ask) == .ask && now(.no, Answer.Why.none) == nil, "no answer: as before")

    var asks = FaceID.Asks()
    check(!asks.now(anew: false, known: false, free: true), "nothing in the way: nobody looks")
    check(asks.now(anew: true, known: false, free: true) && !asks.now(anew: false, known: false, free: true), "at the start: once")
    check(!asks.now(anew: true, known: false, free: false) && !asks.now(anew: false, known: false, free: false), "started while the Mac is locked: not now")
    check(asks.now(anew: false, known: false, free: true) && !asks.now(anew: false, known: false, free: true), "but when it is unlocked, once")
    check(asks.now(anew: false, known: true, free: true), "something is in the way: every time")
}

func rulesTests() {
    var rules = Rules(now: 0)
    check(!rules.touched(1, ago: 0) && !rules.wake(1), "never while the Mac is in use")
    check(!rules.lock(100) && !rules.touched(101, ago: 0.1) && !rules.touched(103, ago: 1.5), "locked by hand: not at once, not by the key that locked it")
    check(rules.touched(103, ago: 0.1), "a key: look")
    rules.looked(105, .nobody)
    check(!rules.touched(105.5, ago: 0.1) && !rules.touched(107, ago: 2.1) && rules.touched(107, ago: 0.1), "a moment later, by a new key")
    rules.sleep()
    check(!rules.touched(110, ago: 0), "the screen is dark")
    check(rules.wake(200) && !rules.wake(200.4), "it wakes: once")
    check(rules.mayType(200), "may type")
    rules.unlock(203)
    check(!rules.mayType(203) && !rules.wake(300), "open")

    rules = Rules(now: 0)
    _ = rules.wake(9.5)
    check(rules.lock(10), "locks as it wakes: look")
    for n in 1...5 { check(rules.rest == nil, "try \(n)"); rules.looked(10 + Double(n) * 5, .stranger) }
    check(rules.rest == .tooManyTries && !rules.touched(100, ago: 0) && !rules.wake(110) && !rules.mayType(110), "five strangers: the password")
    rules.unlock(120)
    check(rules.rest == nil, "and it was given")
    _ = rules.lock(200)
    for n in 1...3 { rules.looked(200 + Double(n) * 5, .flat) }
    check(rules.rest == .tooManyTries, "a picture counts twice")

    rules = Rules(now: 0)
    _ = rules.lock(10)
    for n in 0..<4 { rules.looked(20 + Double(n) * 2, .nobody) }
    check(!rules.touched(35, ago: 0) && rules.touched(60, ago: 0), "nobody there four times: a longer pause")

    rules = Rules(now: 0)
    _ = rules.lock(10)
    for n in 1..<Rules.doubts { rules.looked(10 + Double(n) * 15, .time) }
    check(rules.rest == nil, "bad light is forgiven for long")
    rules.looked(400, .time)
    check(rules.rest == .tooManyTries, "but nobody tries for ever")
    rules.unlock(500)
    _ = rules.lock(600)
    rules.looked(610, .time)
    check(rules.rest == nil, "and it starts anew after the password")

    rules = Rules(now: 0)
    rules.sleep()                               // another user's turn
    _ = rules.lock(10)
    check(!rules.touched(20, ago: 0), "not while someone else uses the Mac")
    rules.back()
    check(rules.touched(30, ago: 0), "back again: it looks again")

    rules = Rules(now: 0)
    _ = rules.lock(10)
    rules.typing(20)
    rules.unlock(21)
    _ = rules.lock(3 * 86400 + 5)
    check(!rules.wake(3 * 86400 + 10) && rules.rest == .tooLong, "three days with only the face: the password")
    rules.unlock(3 * 86400 + 60)
    _ = rules.lock(3 * 86400 + 100)
    check(rules.wake(3 * 86400 + 200) && rules.rest == nil, "by hand: three days more")

    rules = Rules(now: 0)
    _ = rules.lock(10)
    rules.typing(20); rules.inVain()
    check(rules.rest == nil, "once in vain may be an accident")
    rules.typing(30); rules.inVain()
    check(rules.rest == .wrongPassword, "twice is a wrong password")
    rules.unlock(50)
    check(rules.rest == .wrongPassword, "also after the lock")
    rules.newPassword()
    check(rules.rest == nil, "until there is a new one")
    _ = rules.lock(52)
    rules.typing(53); rules.inVain(); rules.typing(56); rules.inVain()
    rules.unlock(62)
    check(rules.doubtsPassword, "opened late, by it or by Touch ID: macOS is asked")
    rules.passwordIs(true)
    check(rules.rest == nil && !rules.doubtsPassword, "twice slow, but right")
    _ = rules.lock(63)
    rules.typing(64); rules.inVain()
    rules.unlock(69)
    rules.passwordIs(false)
    check(rules.rest == .wrongPassword, "Touch ID right after it was typed for nothing doesn't hide that it has changed")
    _ = rules.lock(70)
    rules.askForPassword()
    rules.unlock(73, byKeys: true)
    check(rules.rest == .wrongPassword, "opened by hand: it still is wrong, whatever else was asked for")
    rules.newPassword()
    _ = rules.lock(80)
    rules.typing(81); rules.inVain(); rules.typing(84); rules.inVain()
    rules.unlock(100)
    _ = rules.lock(101)
    rules.askForPassword()
    rules.passwordIs(true)
    check(rules.rest == .askedFor && !rules.mayType(102), "a late answer doesn't undo that the password was asked for")
    rules.unlock(120)
    _ = rules.lock(3 * 86400)
    rules.typing(3 * 86400 + 1); rules.notTyped()
    rules.unlock(3 * 86400 + 2)
    _ = rules.lock(3 * 86400 + 10)
    rules.typing(3 * 86400 + 20)
    rules.unlock(3 * 86400 + 26, byKeys: false)
    _ = rules.lock(5 * 86400)
    check(rules.wake(5 * 86400 + 60) && rules.rest == nil, "typing that broke off: it was opened by hand, and counts as that")
    rules.unlock(5 * 86400 + 90)
    rules.askForPassword()
    _ = rules.lock(5 * 86400 + 100)
    check(!rules.wake(5 * 86400 + 200) && !rules.mayType(5 * 86400 + 200), "asked for the password: no face")
    rules.unlock(5 * 86400 + 220)
    check(rules.rest == nil, "once")
}

// --- typing

private final class Heard: Keys {
    var down: [CGKeyCode] = [], held: Set<CGKeyCode> = [], text = "", asked = 0, last: CGKeyCode?
    func press(_ key: CGKeyCode, _ down: Bool, _ flags: CGEventFlags, _ text: [UInt16]) -> Bool {
        if down { self.down.append(key); held.insert(key); self.text += String(decoding: text, as: UTF16.self); last = key } else { held.remove(key) }
        return true
    }
    func wait(_ seconds: Double) {}
}

func typistTests() {
    for password in ["secret", "p", "a long one with spaces and more than twenty letters", "naïve-Ünï-🙂🙂🙂🙂🙂🙂🙂🙂🙂🙂🙂-漢字"] {
        let keys = Heard()
        check(Typist.type(Data(password.utf8), keys, locked: { true }) == .done && keys.text == password && keys.held.isEmpty && keys.last == Typist.enter, "types \(password.count) letters")
        // the lock goes at any moment: nothing more is pressed, and nothing stays down
        var whole = 0
        _ = Typist.type(Data(password.utf8), Heard(), locked: { whole += 1; return true })
        for stop in 0..<whole {
            let keys = Heard()
            var asked = 0
            let said = Typist.type(Data(password.utf8), keys, locked: { asked += 1; return asked <= stop })
            check(said == .lockWentAway && keys.held.isEmpty && !keys.down.contains(Typist.enter) && asked == stop + 1, "stops at \(stop)")
        }
    }
    check(Typist.type(Data(), Heard(), locked: { true }) == .failed, "no password")
}

// --- the safe

private struct Soft: Lock {
    let key: P256.KeyAgreement.PrivateKey
    var kept: Data { key.rawRepresentation }
    var open: P256.KeyAgreement.PublicKey { key.publicKey }
    func secret(with other: P256.KeyAgreement.PublicKey, asking context: LAContext) throws -> SharedSecret { try key.sharedSecretFromKeyAgreement(with: other) }
}

func safeTests() {
    let long = Data("a password that is longer than a name".utf8)
    check(FaceID.mayBeName("Alex", Data("Alex 2026".utf8)) && FaceID.mayBeName("Alex", nil), "a name")
    check(!FaceID.mayBeName("not a name", Data("not a name".utf8)) && !FaceID.mayBeName(String("a password that is longer than a name".prefix(24)), long) && !FaceID.mayBeName("", nil), "the password is never shown as a name")
    check(Safe.meaning(.userCancel) == .cancelled && Safe.meaning(.authenticationFailed) == .refused && Safe.meaning(nil) == .refused, "a no is a no")
    for code in [LAError.Code.systemCancel, .appCancel, .notInteractive] { check(Safe.meaning(code) == .interrupted, "nobody said no: it asks again (\(code.rawValue))") }
    func means(_ code: Int) -> Bool? { Safe.meansWrong(NSError(domain: "com.apple.OpenDirectory", code: code)) }
    check(means(5000) == false, "macOS says it is wrong")
    for code in [1000, 1002, 1003, 1100, 2000, 2100, 3102, 5100, 5200, 5301, 5305, 5306, 5400, 5500, 10001, 10002, 10003] {
        check(means(code) == nil, "macOS could not check it (\(code)): not a wrong password")
    }
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("mint-face-tests-\(getpid())")
    defer { try? FileManager.default.removeItem(at: folder) }
    var made = 0
    let words = "not a real password"
    func safe(_ right: String? = nil) -> Safe {
        Safe(folder, make: { made += 1; return Soft(key: P256.KeyAgreement.PrivateKey()) }, find: { kept, _ in Soft(key: try P256.KeyAgreement.PrivateKey(rawRepresentation: kept)) }, isPassword: { $0 == Data((right ?? words).utf8) })
    }
    let file = folder.appendingPathComponent("safe")
    let contents = Contents(people: [alex, sam], password: Data(words.utf8))
    do {
        check(!safe().exists, "nothing yet")
        try safe().save(contents)
        check(try safe().open(LAContext()) == contents, "in and out")
        let raw = try Data(contentsOf: file), text = String(decoding: raw, as: UTF8.self)
        check(!text.contains(words) && !text.contains(Data(words.utf8).base64EncodedString()) && !text.contains("\"people\""), "nothing readable in the file")
        check((try FileManager.default.attributesOfItem(atPath: file.path)[.posixPermissions] as? Int) == 0o600, "for this user only")
        let first = safe()
        var now = try first.open(LAContext())
        now.people = [sam]
        try first.save(now)
        check(try safe().open(LAContext()) == now && made == 1, "saved again with the same key, asking nobody")
        do { try first.save(Contents(people: [sam])); check(false, "saved without a password") } catch { check(error as? SafeError == .noPassword, "a face alone is not kept: anyone could have put it there") }
        do { _ = try safe("a new one").open(LAContext()); check(false, "opened with another password") } catch { check(error as? SafeError == .notOurs, "the password has changed") }

        do { _ = try Safe(folder, find: { kept, _ in Soft(key: try P256.KeyAgreement.PrivateKey(rawRepresentation: kept)) }, isPassword: { _ in nil }).open(LAContext()); check(false, "opened unchecked") } catch { check(error as? SafeError == .unsure, "macOS could not check it: later, and nothing is lost") }

        // someone who can write files, but doesn't know the password
        let mine = P256.KeyAgreement.PrivateKey()
        func planted(_ inside: Contents) throws {
            let theirs = Safe(folder, make: { Soft(key: mine) }, find: { _, _ in Soft(key: mine) }, isPassword: { _ in true })
            theirs.destroy()
            try theirs.save(inside)
        }
        let open = safe()
        now = try open.open(LAContext())
        try planted(Contents(people: [alex], password: Data("a guess".utf8)))
        do { _ = try safe().open(LAContext()); check(false, "a planted file was opened") } catch { check(error as? SafeError == .notOurs, "a file with a face and no right password is not ours") }
        try open.save(now)              // the file now names their key: it is not used
        check((try? Safe(folder, make: { Soft(key: mine) }, find: { _, _ in Soft(key: mine) }, isPassword: { _ in true }).open(LAContext())) == nil, "a key put into the file never gets the password")
        check(try safe().open(LAContext()) == now, "and ours is back")
        let raw2 = try Data(contentsOf: file)
        check(raw2 != raw, "")
        var broken = 0
        for n in stride(from: 40, to: raw2.count, by: 97) {
            var other = raw2
            other[n] ^= 1
            try other.write(to: file)
            if let got = try? safe().open(LAContext()), got != now { broken += 1 }
        }
        check(broken == 0, "a changed file never opens as something else")
        try Data("{}".utf8).write(to: file)
        do { _ = try safe().open(LAContext()); check(false, "opened nonsense") } catch { check(error as? SafeError == .damaged, "says that it is damaged") }
        safe().destroy()
        check(!safe().exists, "gone")
    } catch { check(false, "the safe: \(error)") }
}

/// The other half of the key: the chip answers any program, so what it says alone must not be enough.
final class Pocket: Halves {
    var half: Data?, made = 0, error: SafeError?, isLocked = false
    var kept: Data?
    func find(asking: Bool, not: [Data]) throws -> Data? { if let error { throw error }; return half.flatMap { not.contains($0) ? nil : $0 } }
    func keep(_ half: Data) -> Bool { kept = half; return true }
    func tidy() {}
    func make(asking: Bool) throws -> Data? { if let error { throw error }; if isLocked, !asking { throw SafeError.locked }; made += 1; half = Data((0..<32).map { _ in UInt8.random(in: 0...255) }); return half }
    func unlock(asking: Bool) throws { asks.append(asking); waiting(); if isLocked { if asking { isLocked = false } else { throw SafeError.locked } } }
    func forget() { half = nil }
    var asks: [Bool] = [], waiting: () -> Void = {}
}

func halfTests() {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("mint-face-half-\(getpid())"), file = folder.appendingPathComponent("safe")
    defer { try? FileManager.default.removeItem(at: folder) }
    let contents = Contents(people: [alex, sam], password: Data("not a real password".utf8)), pocket = Pocket()
    var asked = 0
    func safe(_ halves: Halves) -> Safe {
        Safe(folder, make: { Soft(key: P256.KeyAgreement.PrivateKey()) }, find: { kept, _ in asked += 1; return Soft(key: try P256.KeyAgreement.PrivateKey(rawRepresentation: kept)) },
             halves: halves, isPassword: { $0 == contents.password })
    }
    func fails(_ halves: Halves, _ words: String, _ error: SafeError) {
        do { _ = try safe(halves).open(LAContext()); check(false, words) } catch let got { check(got as? SafeError == error, "\(words): \(got)") }
    }
    func version() -> Int? { ((try? JSONSerialization.jsonObject(with: Data(contentsOf: file))) as? [String: Any])?["version"] as? Int }
    do {
        try safe(pocket).save(contents)
        check(version() == 2 && pocket.made == 1 && pocket.half?.count == 32, "a new safe has two halves")
        check(try safe(pocket).open(LAContext()) == contents, "in and out")
        // another program: it has the file and gets the chip to answer
        let theirs = Pocket()
        theirs.half = Data(repeating: 7, count: 32)
        fails(theirs, "opened with the chip and a guess", .damaged)
        check(theirs.kept == nil && pocket.kept == pocket.half, "only what opened it is kept")
        // ... and calls it a file of version 1, that has only one half
        let ours = try Data(contentsOf: file)
        var json = try JSONSerialization.jsonObject(with: ours) as! [String: Any]
        json["version"] = 1
        try JSONSerialization.data(withJSONObject: json).write(to: file)
        fails(pocket, "opened with the chip alone", .damaged)
        try ours.write(to: file)
        // nobody is asked for a finger when it can't be opened anyway
        asked = 0
        fails(Pocket(), "opened without its half", .lost)
        fails(NoHalves(), "opened by a build that has none", .lost)
        pocket.error = .locked
        fails(pocket, "opened while the keychain is locked", .locked)
        check(asked == 0, "and nobody was asked for a finger")
        pocket.error = nil
        check(try Data(contentsOf: file) == ours && safe(pocket).open(LAContext()) == contents, "nothing is lost by it")
        safe(pocket).destroy()
        check(pocket.half == nil && !safe(pocket).exists, "Forget everything takes the half too")

        // how it was before 1.1.0
        try safe(NoHalves()).save(contents)
        let before = try Data(contentsOf: file)
        check(version() == 1, "a build without a certificate goes on as before")
        pocket.error = .unsure
        check(try safe(pocket).open(LAContext()) == contents && Data(contentsOf: file) == before, "no keychain just now: it opens, and is written anew another time")
        do { let it = safe(pocket); try it.save(it.open(LAContext())); check(false, "saved with one half") } catch { check(error as? SafeError == .unsure, "never again with one half") }
        pocket.error = nil
        pocket.isLocked = true
        check(try safe(pocket).open(LAContext()) == contents && Data(contentsOf: file) == before, "opening by itself never asks for the keychain's password: it is written anew another time")
        let still = safe(pocket)
        var quick = try still.open(LAContext())
        check(still.notMoved == .locked && pocket.asks.allSatisfy { !$0 }, "and it says why")
        quick.fast = false
        do { try still.save(quick, asking: false); check(false, "saved with a locked keychain") } catch { check(error as? SafeError == .locked, "nor does what it saves by itself") }
        // "Forget everything" while macOS asks for the keychain's password: it doesn't wait for the answer
        let forgotten = safe(pocket), done = DispatchSemaphore(value: 0)
        pocket.waiting = {
            DispatchQueue.global().async { forgotten.destroy(); done.signal() }
            check(done.wait(timeout: .now() + 5) == .success, "forgetting waited for the keychain's password")
        }
        do { _ = try forgotten.open(LAContext(), asking: true); check(false, "opened what was forgotten") } catch { check(error as? SafeError == .cancelled, "forgotten: \(error)") }
        check(!forgotten.exists && pocket.half == nil, "and nothing of it comes back")
        try before.write(to: file)
        (pocket.waiting, pocket.isLocked, pocket.asks) = ({}, true, [])
        let moving = safe(pocket)
        check(try moving.open(LAContext(), asking: true) == contents && version() == 2 && moving.notMoved == nil && pocket.asks == [true], "an older safe gets its other half the first time it is opened, and the faces stay")
        fails(NoHalves(), "the chip's half alone still opens it", .lost)
        var next = contents
        next.people = [alex]
        try moving.save(next)
        check(try safe(pocket).open(LAContext()) == next && pocket.made == 2, "and it goes on with the same one")
    } catch { check(false, "the halves: \(error)") }
}

/// Keychains and copies that are only numbers. What was kept must survive slow copies, full disks and older versions.
final class Shelf: Place {
    var name = "1.1", items: [String: Data] = [:], copies: [String] = [], isFull = false, isPlain = false, slow: Set<String> = []
    func me() throws -> String? { isPlain ? nil : name }
    func open(asking: Bool) throws {}
    func read(_ name: String) -> Said { items[name].map { .half($0) } ?? .gone }
    func write(_ half: Data, _ name: String) -> Bool { items[name] = half; return true }
    func others(_ me: String) -> [Older] { copies.filter { $0 != me }.map { Older(name: $0, app: URL(fileURLWithPath: "/\($0)")) } }
    func ask(_ older: Older) -> Said { slow.contains(older.name) ? .silent : read(older.name) }
    func leaveCopy(_ me: String) -> Bool { if isFull { return false }; if !copies.contains(me) { copies.append(me) }; return true }
    func drop(_ older: Older) { items[older.name] = nil; copies.removeAll { $0 == older.name } }
    func forget() { items[name] = nil; copies = [] }
}

func keptTests() {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("mint-face-kept-\(getpid())"), file = folder.appendingPathComponent("safe")
    defer { try? FileManager.default.removeItem(at: folder) }
    let contents = Contents(people: [alex, sam], password: Data("not a real password".utf8)), shelf = Shelf()
    var finger = true
    func safe(_ halves: Halves? = nil) -> Safe {
        Safe(folder, make: { Soft(key: P256.KeyAgreement.PrivateKey()) }, find: { kept, _ in
            if !finger { throw NSError(domain: LAError.errorDomain, code: LAError.userCancel.rawValue) }
            return Soft(key: try P256.KeyAgreement.PrivateKey(rawRepresentation: kept))
        }, halves: halves ?? Kept(shelf), isPassword: { $0 == contents.password })
    }
    func opens() -> SafeError? { do { return try safe().open(LAContext()) == contents ? nil : .damaged } catch { return error as? SafeError ?? .damaged } }
    func version() -> Int? { ((try? JSONSerialization.jsonObject(with: Data(contentsOf: file))) as? [String: Any])?["version"] as? Int }
    do {
        // the disk is full: nothing is written that the next version couldn't open
        try safe(NoHalves()).save(contents)
        shelf.isFull = true
        check(opens() == nil && version() == 1 && shelf.items.isEmpty, "no room for the copy: the old file stays")
        shelf.name = "1.2"
        check(opens() == nil, "and the next version opens it")
        shelf.isFull = false
        check(opens() == nil && version() == 2 && shelf.copies == ["1.2"], "with room again it gets its other half")
        // an update
        shelf.name = "1.3"
        shelf.slow = ["1.2"]
        check(opens() == .unsure && shelf.copies == ["1.2"] && shelf.items["1.2"] != nil, "an older version that is slow is not a lost safe")
        shelf.slow = []
        finger = false
        check(opens() == .cancelled && shelf.copies == ["1.2"] && shelf.items["1.2"] != nil, "nothing older goes before the safe was opened")
        finger = true
        shelf.items["1.3"] = Data(repeating: 9, count: 32)
        shelf.isFull = true
        check(opens() == nil && shelf.copies == ["1.2"], "a wrong one of our own doesn't hide the right one; without room the older one stays")
        shelf.isFull = false
        check(opens() == nil && shelf.copies == ["1.3"] && Array(shelf.items.keys) == ["1.3"], "then only ours is left")
        // two older ones with different halves, the wrong one first
        shelf.items["1.0"] = Data(repeating: 7, count: 32)
        shelf.copies = ["1.0", "1.3"]
        shelf.name = "1.4"
        check(opens() == nil && shelf.copies == ["1.4"], "of two older ones the right one is found")
        shelf.name = "1.5"
        shelf.items = ["1.0": Data(repeating: 7, count: 32), "1.4": shelf.items["1.4"]!]
        (shelf.copies, shelf.slow) = (["1.0", "1.4"], ["1.4"])
        check(opens() == .unsure && shelf.copies == ["1.0", "1.4"], "also when the right one is slow")
        (shelf.items, shelf.slow) = ([:], [])
        check(opens() == .lost, "and when nobody has it any more, it says so")
        shelf.isPlain = true
        check(opens() == .unsure, "a build without a certificate doesn't call the file of the real one lost")
    } catch { check(false, "what is kept: \(error)") }
}

/// "Forget everything", pressed while macOS still asks for the finger that comes a moment later.
func forgetTests() {
    let folder = FileManager.default.temporaryDirectory.appendingPathComponent("mint-face-forget-\(getpid())"), shelf = Shelf()
    defer { try? FileManager.default.removeItem(at: folder) }
    let contents = Contents(people: [alex], password: Data("not a real password".utf8))
    for halves in [NoHalves(), Kept(shelf)] as [Halves] {
        var asked: () -> Void = {}
        func safe(_ halves: Halves) -> Safe {
            Safe(folder, make: { Soft(key: P256.KeyAgreement.PrivateKey()) }, find: { kept, _ in asked(); return Soft(key: try P256.KeyAgreement.PrivateKey(rawRepresentation: kept)) },
                 halves: halves, isPassword: { _ in true })
        }
        do {
            try safe(halves).save(contents)             // (of version 1, then of version 2)
            let it = safe(Kept(shelf))
            asked = { it.destroy() }
            do { _ = try it.open(LAContext()); check(false, "it opened what was forgotten") } catch { check(error as? SafeError == .cancelled, "forgotten: \(error)") }
            check(!it.exists && shelf.items.isEmpty && shelf.copies.isEmpty, "what was forgotten does not come back")
            asked = {}
            try it.save(contents)
            check(try it.open(LAContext()) == contents, "and it can be set up anew")
            it.destroy()
        } catch { check(false, "forgetting: \(error)") }
    }
}

func keeperTests() {
    let files = FileManager.default, data = files.temporaryDirectory.appendingPathComponent("mint-face-keeper-\(getpid())"), folder = data.appendingPathComponent("keeper"), keeper = Keeper(data)
    defer { try? files.removeItem(at: data) }
    for name in ["aa", "bb", ".new-1", ".new-\(getppid())", ".new-99999999"] { try? files.createDirectory(at: folder.appendingPathComponent("\(name)/MintFace.app"), withIntermediateDirectories: true) }
    // its item goes to the login keychain of the account, whatever another program made the default one, or says is our home folder
    func place(_ keychain: SecKeychain?) -> String {
        var words = [CChar](repeating: 0, count: 1025), size = UInt32(1024)
        return keychain != nil && SecKeychainGetPath(keychain, &size, &words) == errSecSuccess ? String(cString: words) : ""
    }
    let home = ProcessInfo.processInfo.environment["HOME"], login = String(cString: getpwuid(getuid()).pointee.pw_dir) + "/Library/Keychains/login.keychain-db"
    setenv("HOME", data.path, 1)
    check(place(Keeper.login()) == login, "the login keychain, not the one of another home folder: \(place(Keeper.login()))")
    if let home { setenv("HOME", home, 1) } else { unsetenv("HOME") }
    // ... and without one nothing is kept, rather than elsewhere
    let none = Keeper(data, keychain: nil)
    check(none.read("aa") == .silent && !none.write(Data(repeating: 1, count: 32), "aa"), "no keychain: nothing is read or written")
    do { try none.open(asking: false); check(false, "no keychain, and it opened") } catch { check(error as? SafeError == .locked, "it says that the keychain is locked") }
    check(keeper.others("aa").map(\.name) == ["bb"], "a copy that isn't finished is no older version")
    keeper.sweep()
    check(Set((try? files.contentsOfDirectory(atPath: folder.path)) ?? []) == ["aa", "bb", ".new-1", ".new-\(getppid())"], "what a program that has ended left half done goes, and nothing else")
}

func aboveTests() {
    let files = FileManager.default, top = Above.whole(files.temporaryDirectory).appendingPathComponent("mint-face-above-\(getpid())"), app = top.appendingPathComponent("Mint/apps/face/A.app")
    defer { try? files.removeItem(at: top) }
    try? files.createDirectory(at: app, withIntermediateDirectories: true)
    let above = Above(app), index = top.appendingPathComponent("Mint/apps/index.json")
    check(above.isSame, "nothing happened")
    try? Data("1".utf8).write(to: index, options: .atomic)
    try? files.createDirectory(at: top.appendingPathComponent("Mint/apps/other"), withIntermediateDirectories: true)
    try? files.removeItem(at: index)
    check(above.isSame, "Mint may write in the folders above")
    for part in ["Mint", "Mint/apps", "Mint/apps/face", "Mint/apps/face/A.app"] {
        let above = Above(app), place = top.appendingPathComponent(part).path
        rename(place, place + "-away")
        rename(place + "-away", place)
        check(!above.isSame && !above.isSame, "\(part) was away for a moment")
    }
    try? files.createSymbolicLink(at: top.appendingPathComponent("link"), withDestinationURL: top.appendingPathComponent("Mint"))
    let linked = top.appendingPathComponent("link/apps/face/A.app")
    check(!Above(linked).isSame && Above.whole(linked).path == app.path, "a link on the way could be turned to another place: it is not used")
}

func marksTests() {
    let files = FileManager.default, top = files.temporaryDirectory.appendingPathComponent("mint-face-marks-\(getpid())"), app = top.appendingPathComponent("face/A.app"), net = app.appendingPathComponent("r/who.net")
    defer { try? files.removeItem(at: top) }
    try? files.createDirectory(at: net, withIntermediateDirectories: true)
    try? Data("ours".utf8).write(to: net.appendingPathComponent("w"))
    let other = top.appendingPathComponent("other")
    func swapped(_ url: URL) -> Bool {              // away, another one there for a while, and back: as it was
        let before = Marks(app)
        usleep(2000)
        rename(url.path, other.path)
        rename(other.path, url.path)
        return Marks(app) != before
    }
    check(Marks(app) == Marks(app), "nothing happened")
    check(swapped(net.appendingPathComponent("w")) && swapped(net) && swapped(app.appendingPathComponent("r")) && swapped(app), "a file, a network, or the whole app that was away for a moment shows")
    var before = Marks(app)
    usleep(2000)
    try? Data("evil".utf8).write(to: net.appendingPathComponent("w"))
    try? files.setAttributes([.modificationDate: Date(timeIntervalSince1970: 0)], ofItemAtPath: net.appendingPathComponent("w").path)
    check(Marks(app) != before, "another date doesn't hide it")
    before = Marks(app)
    try? Data().write(to: net.appendingPathComponent("more"))
    check(Marks(app) != before, "one more file shows")
}

// --- the networks: that they are the right ones, built right (numbers from the originals, see Models/README.md)

func modelTests() {
    do {
        let who = try Who(URL(fileURLWithPath: FileManager.default.currentDirectoryPath))
        guard let context = CGContext(data: nil, width: 640, height: 480, bitsPerComponent: 8, bytesPerRow: 0, space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return check(false, "no picture") }
        for n in 0..<48 { for m in 0..<64 {
            context.setFillColor(CGColor(srgbRed: CGFloat(m) / 64, green: CGFloat(n) / 48, blue: CGFloat((m * 7 + n * 3) % 16) / 16, alpha: 1))
            context.fill(CGRect(x: m * 10, y: n * 10, width: 10, height: 10))
        } }
        var made = Face(box: CGRect(x: 200, y: 120, width: 200, height: 200), size: CGSize(width: 640, height: 480))
        let five = Who.places.map { (p: CGPoint) -> CGPoint in CGPoint(x: 200 + p.x * 1.8, y: 120 + p.y * 1.8) }
        made.parts = [.leftEye: [five[0]], .rightEye: [five[1]], .nose: [five[2]], .lips: [five[3], five[4]]]
        let picture = context.makeImage()!
        let first = who.print(of: made, in: picture) ?? [], two = who.two(made, in: picture)
        check(first.count == 512 && abs(first.map { $0 * $0 }.reduce(0, +) - 1) < 0.01, "512 numbers of length 1")
        let lock = NSLock()
        nonisolated(unsafe) var same = 0
        DispatchQueue.concurrentPerform(iterations: 8) { _ in if who.print(of: made, in: picture) == first && who.two(made, in: picture) == two { lock.withLock { same += 1 } } }
        check(same == 8, "the same picture gives the same numbers, also when several are looked at at once: \(same) of 8")
        check(two.count == 2 && two.allSatisfy { $0 >= 0 && $0 <= 1 }, "two chances")
        let known: [Float] = [0.0533, -0.0309, -0.0132, 0.0158, -0.0071, 0.0271, -0.0141, -0.0265, 0.0057, 0.0576, -0.0385, 0.0315]
        check(zip(first, known).allSatisfy { abs($0 - $1) < 0.02 }, "the numbers it was measured with: \(first.prefix(12))")
        check(two.count == 2 && abs(two[0] - 0.68) < 0.1 && abs(two[1] - 0.9) < 0.1, "and these: \(two)")
        let here = URL(fileURLWithPath: FileManager.default.currentDirectoryPath), one = here.appendingPathComponent("who.net"), away = here.appendingPathComponent("away")
        do {
            _ = try Who(here, right: { usleep(2000); rename(one.path, away.path); rename(away.path, one.path); return true })
            check(false, "networks that were swapped for others until they were checked are used")
        } catch {}
        // each network has to be the very file this program was made with, and what was read counts from then on
        let ours = try Data(contentsOf: one), end = ours.firstIndex(of: 0x0A)!
        func isUsed(_ other: Data) -> Bool {
            try? other.write(to: one)
            defer { try? ours.write(to: one) }
            check(who.print(of: made, in: picture) == first, "a file that changes later changes no answer")
            return (try? Who(here)) != nil
        }
        var bent = ours
        bent[end + 1000] ^= 1
        check(!isUsed(bent), "one number is another one")
        check(!isUsed(ours + [0]), "something was added")
        check(!isUsed(ours.dropLast(4)), "the end is missing")
        check(!isUsed(Data()), "an empty file")
        check(isUsed(ours), "ours")
        for (name, other) in [("real27", "real40"), ("real40", "real27"), ("who", "real27")] {
            check((try? Net(here.appendingPathComponent("\(other).net"), sum: Who.sums[name]!)) == nil, "\(other) instead of \(name)")
        }
        let small = Who.patch(64) { _ in }!
        check(try Net(one, sum: Who.sums["who"]!).says(small) == nil, "a picture of another size")
        // the smallest network there is, 2 x 2 and one step: a kernel of ones that reaches over the edge sees nothing there
        var tiny = Data(#"{"side":2,"order":"RGB","scale":1,"shift":0,"steps":[{"do":"conv","from":[0],"shape":[1,1,1],"kernel":3,"stride":2,"pad":[0,1,0,1],"bits":32,"at":0}]}"#.utf8) + [0x0A]
        for number in [Float](repeating: 1, count: 27) + [0.5] { withUnsafeBytes(of: number) { tiny.append(contentsOf: $0) } }
        let place = here.appendingPathComponent("tiny.net")
        try tiny.write(to: place)
        defer { try? FileManager.default.removeItem(at: place) }
        let grey = Who.patch(2) { $0.setFillColor(CGColor(srgbRed: 10 / 255, green: 20 / 255, blue: 30 / 255, alpha: 1)); $0.fill(CGRect(x: 0, y: 0, width: 2, height: 2)) }!
        let sum = try Net(place, sum: SHA256.hash(data: tiny).map { String(format: "%02x", $0) }.joined()).says(grey) ?? []
        check(sum == [4 * 60 + 0.5], "four places of three colors: \(sum)")
        var none = made
        none.parts = [:]
        check(who.print(of: none, in: picture) == nil, "no eyes, no numbers")
    } catch { check(false, "the networks: \(error)") }

    // the box that the real-face networks look at stays inside the picture
    for box in [CGRect(x: 0, y: 0, width: 100, height: 120), CGRect(x: 540, y: 360, width: 100, height: 120), CGRect(x: 100, y: 50, width: 400, height: 420)] {
        for scale in [2.7, 4.0] {
            let cut = Who.around(box, scale, CGSize(width: 640, height: 480))
            check(cut.minX >= 0 && cut.minY >= 0 && cut.maxX <= 640 && cut.maxY <= 480, "inside: \(cut)")
        }
    }
    let turned = Who.places.map { (p: CGPoint) -> CGPoint in CGPoint(x: 300 - p.y * 2, y: 40 + p.x * 2) }
    let back = Who.move(turned, onto: Who.places)!
    check(zip(turned, Who.places).allSatisfy { let p = $0.applying(back); return hypot(p.x - $1.x, p.y - $1.y) < 0.001 }, "a turned face is put straight")
    check(Who.move([.zero, .zero], onto: [.zero, .zero]) == nil, "five times the same point")
    let open = face(open: 0.3).open ?? 0, shut = face(open: 0.08).open ?? 0
    check(open > 0.25 && shut < 0.12, "how far open eyes are: \(open), \(shut)")
}
