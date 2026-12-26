// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What a video should become. The settings are kept in HandBrake's own preset format, so every preset of HandBrake works here, what this
// app has no control for stays as the preset has it, and a preset saved here opens in HandBrake.

import Foundation

/// The kinds of picture data, in the words of the window.
struct Coder {
    let id: String, title: String, homes: Set<String>, speeds: [String], tunes: [String], profiles: [String]
    /// The quality slider from "smaller" to "better", and where it starts. nil: this one has no such number.
    let from: Double, to: Double, usual: Double

    private static let x = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"]
    private static let av1 = ["10", "9", "8", "7", "6", "5", "4", "3", "2"], vpx = ["veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"]
    private static let all: Set<String> = ["mp4", "mov", "mkv"], big: Set<String> = ["mov", "mkv"]
    static let list: [Coder] = [
        Coder(id: "x264", title: "H.264, plays everywhere", homes: all, speeds: x, tunes: ["film", "animation", "grain", "stillimage", "fastdecode", "zerolatency"],
              profiles: ["baseline", "main", "high"], from: 34, to: 14, usual: 22),
        Coder(id: "vt_h264", title: "H.264, on the Mac's video chip", homes: all, speeds: ["speed", "quality"], tunes: [], profiles: ["baseline", "main", "high"], from: 30, to: 80, usual: 60),
        Coder(id: "x265", title: "H.265, smaller", homes: all, speeds: x, tunes: ["grain", "animation", "fastdecode", "zerolatency"], profiles: ["main"], from: 36, to: 16, usual: 24),
        Coder(id: "x265_10bit", title: "H.265 10-bit, for HDR", homes: all, speeds: x, tunes: ["grain", "animation", "fastdecode", "zerolatency"], profiles: ["main10"], from: 36, to: 16, usual: 24),
        Coder(id: "vt_h265", title: "H.265, on the Mac's video chip", homes: all, speeds: ["speed", "quality"], tunes: [], profiles: ["main"], from: 30, to: 80, usual: 58),
        Coder(id: "vt_h265_10bit", title: "H.265 10-bit, on the video chip", homes: all, speeds: ["speed", "quality"], tunes: [], profiles: ["main10"], from: 30, to: 80, usual: 58),
        Coder(id: "svt_av1", title: "AV1, smallest, for new devices", homes: ["mp4", "mkv", "webm"], speeds: av1, tunes: ["vq", "psnr", "fastdecode"], profiles: ["main"], from: 50, to: 18, usual: 32),
        Coder(id: "svt_av1_10bit", title: "AV1 10-bit, for HDR", homes: ["mp4", "mkv", "webm"], speeds: av1, tunes: ["vq", "psnr", "fastdecode"], profiles: ["main"], from: 50, to: 18, usual: 32),
        Coder(id: "VP9", title: "VP9, for the web", homes: ["mp4", "mkv", "webm"], speeds: vpx, tunes: ["screen", "film"], profiles: [], from: 50, to: 18, usual: 32),
        Coder(id: "VP8", title: "VP8, for the old web", homes: ["mkv", "webm"], speeds: vpx, tunes: [], profiles: [], from: 40, to: 4, usual: 14),
        Coder(id: "vt_prores", title: "ProRes, for editing", homes: big, speeds: [], tunes: [], profiles: ["proxy", "lt", "standard", "hq", "4444"], from: 0, to: 0, usual: 0),
        Coder(id: "dnxhr", title: "DNxHR, for editing", homes: big, speeds: [], tunes: [], profiles: ["lb", "sq", "hq"], from: 0, to: 0, usual: 0),
        Coder(id: "mpeg4", title: "MPEG-4, for old devices", homes: all, speeds: [], tunes: [], profiles: [], from: 20, to: 2, usual: 6),
        Coder(id: "mpeg2", title: "MPEG-2, as on DVDs", homes: all, speeds: [], tunes: [], profiles: [], from: 20, to: 2, usual: 6),
        Coder(id: "theora", title: "Theora, for old Linux", homes: ["mkv"], speeds: [], tunes: [], profiles: [], from: 10, to: 60, usual: 45),
    ]
    static func of(_ id: String) -> Coder { list.first { $0.id == id } ?? list[0] }
    var hasQuality: Bool { from != to }
    /// It can hold HDR.
    var deep: Bool { id.hasSuffix("10bit") || id == "vt_prores" }
}

/// The kinds of file. (the engine's name, the ending, words)
enum Home {
    static let list: [(id: String, words: String)] = [("mp4", "MP4, plays everywhere"), ("mov", "MOV, for Apple and editing"), ("mkv", "MKV, holds anything"), ("webm", "WebM, for web pages")]
}

struct Recipe {
    /// One preset, as HandBrake writes it.
    private(set) var json: [String: Any]
    init(_ json: [String: Any]) { self.json = json }

    /// The first preset in a file of HandBrake's, whatever folders it is in.
    static func all(in data: Data) -> [Recipe] {
        guard let top = try? JSONSerialization.jsonObject(with: data) else { return [] }
        var out: [Recipe] = []
        func walk(_ thing: Any) {
            if let list = thing as? [Any] { list.forEach(walk) } else if let one = thing as? [String: Any] {
                if one["VideoEncoder"] != nil, one["PresetName"] != nil { out.append(Recipe(one)) } else {
                    walk(one["PresetList"] ?? one["ChildrenArray"] ?? [Any]())
                }
            }
        }
        walk(top)
        return out
    }

    /// What only this app knows, in a preset that was saved: a size it has to fit in, and black borders. (HandBrake passes over them)
    var send: Int64 { get { Int64(number("MintSend")) } set { json["MintSend"] = newValue > 0 ? newValue : nil } }
    var frame: Double { get { number("MintFrame") } set { json["MintFrame"] = newValue > 0 ? newValue : nil } }

    /// A file the engine and HandBrake read.
    func file(as name: String) -> Data {
        var one = json
        one["PresetName"] = name
        let whole: [String: Any] = ["PresetList": [one], "VersionMajor": 78, "VersionMinor": 0, "VersionMicro": 0]
        return (try? JSONSerialization.data(withJSONObject: whole, options: [.prettyPrinted, .sortedKeys])) ?? Data()
    }

    static func == (a: Recipe, b: Recipe) -> Bool { NSDictionary(dictionary: a.json).isEqual(to: b.json) }

    // --- its values
    private func text(_ key: String, _ usual: String = "") -> String { json[key] as? String ?? usual }
    private func number(_ key: String) -> Double { (json[key] as? NSNumber)?.doubleValue ?? 0 }
    private func on(_ key: String) -> Bool { (json[key] as? NSNumber)?.boolValue ?? false }

    var name: String { get { text("PresetName") } set { json["PresetName"] = newValue } }
    var about: String { text("PresetDescription") }

    var home: String {
        get { let name = text("FileFormat", "av_mp4").replacingOccurrences(of: "av_", with: ""); return Home.list.contains { $0.id == name } ? name : "mp4" }
        set {
            json["FileFormat"] = "av_" + newValue
            if !coder.homes.contains(newValue) { coderID = newValue == "webm" ? "VP9" : "x264" }
            if newValue == "webm" { sound = "opus" } else if sound == "opus" || sound == "vorbis" { sound = "ca_aac" }
        }
    }
    var coder: Coder { Coder.of(coderID) }
    /// Another kind of picture data has other numbers and other words for them: they start afresh.
    var coderID: String {
        get { text("VideoEncoder", "x264") }
        set {
            guard newValue != coderID else { return }
            json["VideoEncoder"] = newValue
            let new = Coder.of(newValue)
            quality = new.usual
            json["VideoQualityType"] = new.hasQuality ? 2 : 1
            if !new.hasQuality { twice = false }                 // (the kinds without a quality have no second pass, and fail when asked for one)
            json["VideoPreset"] = new.speeds.isEmpty ? "auto" : new.speeds.contains("fast") ? "fast" : new.speeds.contains("6") ? "6" : new.speeds[new.speeds.count - 1]
            json["VideoProfile"] = newValue == "vt_prores" ? "standard" : newValue == "dnxhr" ? "sq" : "auto"
            (json["VideoTune"], json["VideoLevel"], json["VideoOptionExtra"]) = ("", "auto", "")
        }
    }
    var byQuality: Bool { get { number("VideoQualityType") != 1 } set { json["VideoQualityType"] = newValue ? 2 : 1 } }
    var quality: Double { get { number("VideoQualitySlider") } set { json["VideoQualitySlider"] = newValue } }
    var kbps: Int { get { Int(number("VideoAvgBitrate")) } set { json["VideoAvgBitrate"] = newValue } }
    var twice: Bool { get { on("VideoMultiPass") } set { json["VideoMultiPass"] = newValue; json["VideoTurboMultiPass"] = newValue } }
    var speed: String { get { text("VideoPreset") } set { json["VideoPreset"] = newValue } }
    var tune: String { get { text("VideoTune") } set { json["VideoTune"] = newValue } }
    var profile: String { get { text("VideoProfile", "auto") } set { json["VideoProfile"] = newValue; json["VideoLevel"] = "auto" } }
    var extra: String { get { text("VideoOptionExtra") } set { json["VideoOptionExtra"] = newValue } }
    /// "" is as many as the video has.
    var rate: String {
        get { let rate = text("VideoFramerate", "auto"); return rate == "auto" ? "" : rate }
        set { json["VideoFramerate"] = newValue.isEmpty ? "auto" : newValue; steady = steady }
    }
    /// The same number all the time. Off: as the video has it, but never above `rate`.
    var steady: Bool { get { text("VideoFramerateMode") == "cfr" } set { json["VideoFramerateMode"] = newValue ? "cfr" : rate.isEmpty ? "vfr" : "pfr" } }

    /// The biggest picture it may be; 0 is as big as it is.
    var most: (wide: Int, high: Int) {
        get { (Int(number("PictureWidth")), Int(number("PictureHeight"))) }
        set {
            (json["PictureWidth"], json["PictureHeight"]) = (newValue.wide, newValue.high)
            (json["PictureUseMaximumSize"], json["PictureAllowUpscaling"]) = (true, false)
            json["VideoLevel"] = "auto"                 // (a level says how big a picture may be)
        }
    }
    /// The black edges: 0 found and cut, 1 the same but careful, 2 nothing is cut, 3 by hand.
    var cut: Int { get { Int(number("PictureCropMode")) } set { json["PictureCropMode"] = newValue; json["PictureAutoCrop"] = newValue < 2 } }
    var turn: Int {
        get { Recipe.pick("angle", in: text("PictureRotate")) }
        set { json["PictureRotate"] = "angle=\(newValue):hflip=\(mirror ? 1 : 0)" }
    }
    var mirror: Bool {
        get { Recipe.pick("hflip", in: text("PictureRotate")) == 1 }
        set { json["PictureRotate"] = "angle=\(turn):hflip=\(newValue ? 1 : 0)" }
    }
    private static func pick(_ key: String, in words: String) -> Int {
        for part in words.split(separator: ":") {
            let two = part.split(separator: "=")
            if two.count == 2, two[0] == key { return Int(two[1]) ?? 0 }
        }
        return 0
    }

    /// Stripes of old TV pictures: "off", "auto" where there are some, "always".
    var stripes: String {
        get { text("PictureDeinterlaceFilter", "off") == "off" ? "off" : text("PictureCombDetectPreset", "off") == "off" ? "always" : "auto" }
        set {
            json["PictureDeinterlaceFilter"] = newValue == "off" ? "off" : newValue == "auto" ? "decomb" : "bwdif"
            (json["PictureDeinterlacePreset"], json["PictureDeinterlaceCustom"]) = ("default", "")
            json["PictureCombDetectPreset"] = newValue == "auto" ? "default" : "off"
        }
    }
    var telecine: Bool { get { text("PictureDetelecine", "off") != "off" } set { json["PictureDetelecine"] = newValue ? "default" : "off" } }

    /// Filters that are off or have a strength: noise, sharpness, blocks, colour edges.
    var noise: String {
        get { text("PictureDenoiseFilter", "off") == "off" ? "off" : text("PictureDenoisePreset", "light") }
        set {
            json["PictureDenoiseFilter"] = newValue == "off" ? "off" : ["nlmeans", "hqdn3d"].contains(text("PictureDenoiseFilter")) ? text("PictureDenoiseFilter") : "nlmeans"
            if newValue != "off" { (json["PictureDenoisePreset"], json["PictureDenoiseCustom"]) = (newValue, "") }
        }
    }
    /// "nlmeans" keeps more detail, "hqdn3d" is quick.
    var noiseWay: String {
        get { text("PictureDenoiseFilter", "off") }
        set { json["PictureDenoiseFilter"] = newValue; if newValue != "nlmeans" { json["PictureDenoiseTune"] = "none" } }
    }
    var sharp: String {
        get { text("PictureSharpenFilter", "off") == "off" ? "off" : text("PictureSharpenPreset", "medium") }
        set {
            json["PictureSharpenFilter"] = newValue == "off" ? "off" : text("PictureSharpenFilter") == "unsharp" ? "unsharp" : "lapsharp"
            if newValue != "off" { (json["PictureSharpenPreset"], json["PictureSharpenTune"], json["PictureSharpenCustom"]) = (newValue, "none", "") }
        }
    }
    var blocks: String { get { text("PictureDeblockPreset", "off") } set { json["PictureDeblockPreset"] = newValue } }
    var edges: String { get { text("PictureChromaSmoothPreset", "off") } set { json["PictureChromaSmoothPreset"] = newValue } }
    var bands: Bool { get { text("PictureDebandPreset", "off") != "off" } set { json["PictureDebandPreset"] = newValue ? "default" : "off" } }
    var gray: Bool { get { on("VideoGrayScale") } set { json["VideoGrayScale"] = newValue } }
    /// HDR becomes a normal picture, so that it isn't pale on a normal screen.
    var plain: Bool {
        get { text("PictureColorspacePreset", "off") != "off" }
        set {
            json["PictureColorspacePreset"] = newValue ? "custom" : "off"
            json["PictureColorspaceCustom"] = newValue ? "primaries=bt709:transfer=bt709:matrix=bt709:tonemap=hable:desat=0" : ""
        }
    }

    /// What `plain` writes, and not another conversion that a preset brought.
    var isOurs: Bool { text("PictureColorspaceCustom").contains("tonemap=hable") }

    // --- the file
    var web: Bool { get { on("Optimize") } set { json["Optimize"] = newValue } }
    var facts: Bool { get { on("MetadataPassthru") } set { json["MetadataPassthru"] = newValue } }
    var marks: Bool { get { on("ChapterMarkers") } set { json["ChapterMarkers"] = newValue } }

    // --- the sound a preset gives its first track
    private var sounds: [[String: Any]] { json["AudioList"] as? [[String: Any]] ?? [] }
    var sound: String {
        get { sounds.first?["AudioEncoder"] as? String ?? "ca_aac" }
        set {
            var one = sounds.first ?? ["AudioMixdown": "stereo", "AudioSamplerate": "auto", "AudioTrackGainSlider": 0.0, "AudioTrackDRCSlider": 0.0]
            (one["AudioEncoder"], one["AudioBitrate"], one["AudioTrackQualityEnable"]) = (newValue, Pick.usual(newValue), false)
            json["AudioList"] = [one]
        }
    }
    var soundGain: Double { (sounds.first?["AudioTrackGainSlider"] as? NSNumber)?.doubleValue ?? 0 }
    /// The sound as it was picked for a track, for a preset that is saved.
    mutating func keep(_ pick: Pick) {
        sound = pick.coder
        var one = sounds.first ?? [:]
        (one["AudioBitrate"], one["AudioMixdown"], one["AudioTrackGainSlider"]) = (pick.kbps, pick.mix, pick.gain)
        json["AudioList"] = [one]
        (json["MintNight"], json["MintCalm"]) = (pick.night ? true : nil, pick.calm ? true : nil)
    }
    fileprivate var night: Bool { on("MintNight") }
    fileprivate var calm: Bool { on("MintCalm") }
    /// It says more about the sound than HandBrake's own presets can.
    var ownSound: Bool { night || calm }
    var soundKbps: Int { (sounds.first?["AudioBitrate"] as? NSNumber)?.intValue ?? 160 }
    var soundMix: String { sounds.first?["AudioMixdown"] as? String ?? "stereo" }
    /// The preset takes every track there is, and not just the first.
    var allSounds: Bool {
        let languages = json["AudioLanguageList"] as? [String] ?? []
        return text("AudioTrackSelectionBehavior") == "all" && (languages.isEmpty || languages.contains("any"))
    }
    /// The edges a preset brings that cuts them by hand.
    var edgesByHand: Edges? {
        let own = Edges(top: Int(number("PictureTopCrop")), bottom: Int(number("PictureBottomCrop")), left: Int(number("PictureLeftCrop")), right: Int(number("PictureRightCrop")))
        return own == Edges() ? nil : own
    }
    /// The preset adds the surround sound as it is, next to the stereo.
    var surround: Bool { sounds.count > 1 }
    mutating func silent(_ kbps: Int, mono: Bool) {
        json["AudioList"] = [["AudioEncoder": home == "webm" ? "opus" : "ca_aac", "AudioBitrate": kbps, "AudioMixdown": mono ? "mono" : "stereo", "AudioSamplerate": "auto",
                              "AudioTrackGainSlider": 0.0, "AudioTrackDRCSlider": 0.0, "AudioTrackQualityEnable": false] as [String: Any]]
    }
    /// Pixels that are square, for a picture with borders of its own.
    mutating func square() { json["PicturePAR"] = "off" }
}

/// A track of sound that goes in, and how.
struct Pick: Codable, Equatable {
    var number: Int, coder = "ca_aac", kbps = 160, mix = "stereo", gain = 0.0, night = false, calm = false

    static func usual(_ coder: String) -> Int { ["opus": 128, "mp3": 192, "ac3": 448, "eac3": 384, "vorbis": 160][coder] ?? 160 }
    static func coders(_ home: String) -> [(id: String, words: String)] {
        if home == "webm" { return [("opus", "Opus"), ("vorbis", "Vorbis")] }
        let both = [("ca_aac", "AAC, plays everywhere"), ("copy", "Keep it as it is"), ("ac3", "AC3, for TVs"), ("eac3", "E-AC3, for TVs"), ("mp3", "MP3")]
        return both + (home == "mov" ? [] : [("opus", "Opus, small"), ("flac16", "FLAC, loses nothing")]) + [("alac16", "Apple Lossless")]
    }
    var hasRate: Bool { !["copy", "flac16", "flac24", "alac16", "alac24"].contains(coder) && !coder.hasPrefix("copy") }
}

/// Subtitles that go in: of the video, or a file of their own.
struct Line: Codable, Equatable {
    var number = 0, file = "", language = "und", burned = false, shown = false, late = 0.0, forced = false
}

/// Everything about one video that is to be made.
struct Plan {
    var recipe: Recipe
    /// Which of the simple choices, or presets, this started from.
    var look = "everywhere"
    var send: Int64 = 0                             // the biggest the file may be, in bytes; 0: no matter
    var bars: Edges?                                // cut by hand
    var frame = 0.0                                 // black borders up to this shape (16:9 is 1.78); 0: none
    var sounds: [Pick]?                             // nil: as the preset has it
    var lines: [Line] = []
    var chapters: [String]?
    var from = 0.0, to = 0.0                        // the part that is kept; `to` 0 is the end

    func length(_ film: Film) -> Double { max(0.1, (to > 0 ? min(to, film.seconds) : film.seconds) - from) }

    /// The edges that are cut, for a picture that is turned already (as the engine wants them).
    func cut(_ film: Film) -> Edges {
        let own: Edges
        switch recipe.cut {
        case 0: own = film.bars
        case 1: own = film.loose
        case 3: own = byHand(film)
        default: own = Edges()
        }
        return (recipe.mirror ? own.flipped : own).turned(recipe.turn)                // (the engine mirrors first)
    }

    /// The tracks that go in: what was picked, or as the preset takes them, the first one or all.
    func picks(_ film: Film) -> [Pick] {
        if let sounds { return sounds }
        guard let first = film.sounds.first else { return [] }
        let coders = Pick.coders(recipe.home).map(\.id), mix = recipe.soundMix == "none" ? "stereo" : recipe.soundMix
        let coder = coders.contains(recipe.sound) ? recipe.sound : recipe.sound.hasPrefix("copy") && recipe.home != "webm" ? "copy" : recipe.home == "webm" ? "opus" : "ca_aac"
        return (recipe.allSounds ? film.sounds : [first]).map { track in
            Pick(number: track.number, coder: coder, kbps: recipe.soundKbps, mix: mix, gain: recipe.soundGain, night: recipe.night, calm: recipe.calm)
        }
    }

    /// Other settings came in after `old`. Which tracks go in stays. How they sound comes from the settings, but for what was changed by hand.
    mutating func sound(_ film: Film, after old: Plan) {
        var before = old
        before.sounds = nil
        if sounds == nil || old.sounds == before.picks(film) {
            sounds = nil
            let all = picks(film)
            if recipe.ownSound, !all.isEmpty { sounds = all }
            return
        }
        guard let now = sounds else { return }
        let was = old.recipe, new = recipe
        sounds = now.map { pick in
            var pick = pick
            if pick.gain == was.soundGain { pick.gain = new.soundGain }
            if pick.mix == was.soundMix, new.soundMix != "none" { pick.mix = new.soundMix }
            if pick.night == was.night { pick.night = new.night }
            if pick.calm == was.calm { pick.calm = new.calm }
            return pick
        }
    }

    /// A simple choice is only shown as picked while it is what it says.
    mutating func settle() {
        guard let aim = Aim(rawValue: look), aim != .send else { return }
        let most = recipe.most, rate = Double(recipe.rate) ?? 1000
        if recipe.home != "mp4" || (aim == .everywhere && (recipe.coderID != "x264" || most.high == 0 || most.high > 1080 || rate > 30)) { look = "" }
    }

    /// What was typed for this video, or else what the preset says, if so much can be cut from it.
    func byHand(_ film: Film) -> Edges {
        if let bars { return bars }
        guard let own = recipe.edgesByHand, own.top + own.bottom < film.height - 16, own.left + own.right < film.width - 16 else { return film.bars }
        return own
    }

    /// What of the old video isn't in the new one, in a word. nil: all of its sound and subtitles are there. (Two tracks can come from one, and a
    /// file of subtitles can be added: so how many there are says little.)
    func lost(_ film: Film, _ new: Film) -> String? {
        let there = Set(film.sounds.map(\.number)), taken = sounds.map { Set($0.map(\.number)) } ?? (recipe.allSounds ? there : Set(there.sorted().prefix(1)))
        if !there.isSubset(of: taken) || new.sounds.count < there.count { return "sound tracks" }
        let whole = recipe.home == "webm" ? [] : lines.filter { !$0.burned }, kept = whole.filter { $0.file.isEmpty && !$0.forced }
        if !Set(film.words.map(\.number)).isSubset(of: Set(kept.map(\.number))) || new.words.count < whole.count { return "subtitles" }
        return nil
    }

    /// The picture as it will be seen: how wide and high, and with its borders.
    func shape(_ film: Film) -> (wide: Int, high: Int, box: (wide: Int, high: Int)?) {
        let edges = cut(film), lies = recipe.turn == 90 || recipe.turn == 270
        var wide = Double(film.width) * film.stretch, high = Double(film.height)
        if lies { (wide, high) = (high, wide) }
        let across = lies ? 1 : film.stretch, down = lies ? film.stretch : 1
        wide = max(16, wide - Double(edges.left + edges.right) * across)
        high = max(16, high - Double(edges.top + edges.bottom) * down)
        let most = Plan.standing(recipe.most, wide < high)
        var scale = 1.0
        if most.wide > 0 { scale = min(scale, Double(most.wide) / wide) }
        if most.high > 0 { scale = min(scale, Double(most.high) / high) }
        func even(_ value: Double) -> Int { max(2, Int((value / 2).rounded()) * 2) }
        (wide, high) = (wide * scale, high * scale)
        guard frame > 0, abs(wide / high - frame) > 0.005 else { return (even(wide), even(high), nil) }
        let long = max(wide, high), boxWide = frame >= 1 ? long : long * frame, boxHigh = frame >= 1 ? long / frame : long
        let fit = min(boxWide / wide, boxHigh / high)
        return (even(wide * fit), even(high * fit), (even(boxWide), even(boxHigh)))
    }

    /// A biggest size is said for a picture that lies. For one that stands it is turned.
    static func standing(_ most: (wide: Int, high: Int), _ stands: Bool) -> (wide: Int, high: Int) {
        stands && most.wide > most.high && most.high > 0 ? (most.high, most.wide) : most
    }

    /// A picture and sound that fit in `send` bytes. nil: it is too long for that.
    static func fitting(_ bytes: Int64, _ film: Film, _ seconds: Double, silent: Bool) -> (kbps: Int, sound: Int, high: Int, rate: String)? {
        let all = Double(bytes) * 8 / 1000 * 0.965 / max(1, seconds)
        let sound = silent ? 0 : all > 1500 ? 160 : all > 700 ? 128 : all > 300 ? 96 : all > 150 ? 64 : 48
        let kbps = all - Double(sound) - 4                                     // (what the file itself needs)
        guard kbps >= 40 else { return nil }
        let short = Double(min(film.width, film.height)), long = Double(max(film.width, film.height))
        let fast = film.rate > 31
        for (rate, name) in fast ? [(film.rate, ""), (30.0, "30")] : [(max(10, film.rate), "")] {
            for high in [2160, 1440, 1080, 720, 540, 480, 360, 240] {
                let size = min(Double(high), short), wide = long * size / max(1, short)
                if Double(high) > short, high > 240 { continue }
                let each = kbps * 1000 / (size * wide * rate)                    // bits for a dot
                if each >= (high > 540 ? 0.05 : 0.04) || (high == 240 && (!fast || rate == 30)) { return (Int(kbps), sound, Int(size), name) }
            }
        }
        return (Int(kbps), sound, 240, "")
    }

    /// The recipe with what this video needs: a normal picture from HDR where the choice is for everybody, and a size that fits.
    func ready(_ film: Film) -> Recipe? {
        var out = recipe
        // Normal colours are for HDR alone: on another video they'd change what is right. And 8 bits can't hold HDR.
        if film.bright { if !out.coder.deep { out.plain = true } } else if out.plain, out.isOurs { out.plain = false }
        if send > 0 {
            guard let fit = Plan.fitting(send, film, length(film), silent: sounds?.isEmpty ?? film.sounds.isEmpty) else { return nil }
            (out.byQuality, out.kbps, out.twice) = (false, fit.kbps, true)
            if out.rate.isEmpty { out.rate = fit.rate }
            let wide = Double(max(film.width, film.height)) / Double(max(1, min(film.width, film.height))) * Double(fit.high)
            let side = Int((wide / 2).rounded(.up)) * 2, old = out.most
            out.most = (old.wide > 0 ? min(old.wide, side) : side, old.high > 0 ? min(old.high, fit.high) : fit.high)
            if fit.sound > 0 { out.silent(fit.sound, mono: fit.sound < 64) }
        }
        return out
    }

    // --- in the engine's words

    /// What the engine is told, but for the file it makes. `room` is a folder for the small files it needs.
    func words(_ path: String, _ film: Film, room: URL, sample: (at: Double, long: Double)? = nil) throws -> [String] {
        guard var recipe = ready(film) else { throw Failed("It is too long for a file that small") }
        if !recipe.coder.hasQuality { recipe.twice = false }
        let shape: (wide: Int, high: Int, box: (wide: Int, high: Int)?)
        do { var sized = self; sized.recipe = recipe; shape = sized.shape(film) }
        var out: [String] = []
        if let box = shape.box {
            recipe.square()
            recipe.most = (shape.wide, shape.high)
            out += ["--pad", "width=\(box.wide):height=\(box.high):color=black"]
        } else if recipe.most.wide > 0 || recipe.most.high > 0 { recipe.most = Plan.standing(recipe.most, shape.wide < shape.high) }
        let file = room.appendingPathComponent("preset.json")
        do { try recipe.file(as: "Mint").write(to: file) } catch { throw Failed("There isn't enough free space on this disk") }
        let edges = cut(film)
        out = ["--preset-import-file", file.path, "-Z", "Mint", "-i", path, "-t", "\(film.number)", "--previews", "2:0"] + out
        if !Videos.isDisc(path) { out += ["--min-duration", "0"] }
        out += ["--crop", "\(edges.top):\(edges.bottom):\(edges.left):\(edges.right)"]
        let start = sample.map { from + $0.at } ?? from, long = sample?.long ?? length(film)
        if start > 0 { out += ["--start-at", "seconds:\(Plan.short(start))"] }
        if sample != nil || (to > 0 && to < film.seconds) { out += ["--stop-at", "seconds:\(Plan.short(long))"] }
        out += voices(film, recipe)
        out += try captions(film, recipe, room: room)
        if let chapters, recipe.marks, film.chapters.count > 1, sample == nil {
            let list = room.appendingPathComponent("chapters.csv")
            let rows = chapters.enumerated().map { "\($0.offset + 1),\(Plan.escaped($0.element))" }
            do { try (rows.joined(separator: "\n") + "\n").write(to: list, atomically: true, encoding: .utf8) } catch { throw Failed("There isn't enough free space on this disk") }
            out.append("--markers=\(list.path)")
        }
        return out
    }

    static func short(_ seconds: Double) -> String { String(format: "%.3f", locale: Locale(identifier: "en_US_POSIX"), seconds) }
    static func escaped(_ name: String) -> String {
        name.replacingOccurrences(of: "\\", with: "\\\\").replacingOccurrences(of: ",", with: "\\,").components(separatedBy: .newlines).joined(separator: " ")
    }

    private func voices(_ film: Film, _ recipe: Recipe) -> [String] {
        guard let sounds else { return film.sounds.isEmpty ? ["-a", "none"] : [] }
        let there = sounds.filter { pick in film.sounds.contains { $0.number == pick.number } }
        guard !there.isEmpty else { return ["-a", "none"] }
        func list(_ of: (Pick) -> String) -> String { there.map(of).joined(separator: ",") }
        let tight = send > 0 ? recipe.soundKbps / there.count : 0
        var out = ["-a", list { "\($0.number)" }, "-E", list { send > 0 ? recipe.sound : $0.coder },
                   "-B", list { send > 0 ? "\(max(32, tight))" : $0.hasRate ? "\($0.kbps)" : "0" },
                   "-6", list { send > 0 && tight < 64 ? "mono" : $0.coder == "copy" && send == 0 ? "none" : $0.mix }, "--audio-fallback", recipe.home == "webm" ? "opus" : "ca_aac"]
        if there.contains(where: { $0.gain != 0 }) { out += ["--gain", list { $0.coder == "copy" ? "0" : String(format: "%.0f", $0.gain) }] }
        if there.contains(where: { $0.night && $0.coder != "copy" }) { out.append("--acompressor=" + list { $0.night && $0.coder != "copy" ? "nightmode" : "" }) }
        if there.contains(where: { $0.calm && $0.coder != "copy" }) { out.append("--afftdn=" + list { $0.calm && $0.coder != "copy" ? "noise_reduction=12:noise_floor=-50" : "" }) }
        return out
    }

    private func captions(_ film: Film, _ recipe: Recipe, room: URL) throws -> [String] {
        let lines = recipe.home == "webm" ? lines.filter(\.burned) : lines                   // (it can't hold any)
        let own = lines.filter { line in line.file.isEmpty && film.words.contains { $0.number == line.number } }, files = lines.filter { !$0.file.isEmpty }
        var out = ["-s", own.isEmpty ? "none" : own.map { "\($0.number)" }.joined(separator: ",")]
        if !own.isEmpty {
            out.append("--subtitle-burned=" + (own.firstIndex { $0.burned }.map { "\($0 + 1)" } ?? "none"))
            out.append("--subtitle-default=" + (own.firstIndex { $0.shown && !$0.burned }.map { "\($0 + 1)" } ?? "none"))
            let forced = own.enumerated().filter { $0.element.forced }.map { "\($0.offset + 1)" }
            if !forced.isEmpty { out.append("--subtitle-forced=" + forced.joined(separator: ",")) }
        }
        // (a list with commas: the files get names without one, and are UTF-8 whatever they were)
        for (kind, endings) in [("srt", ["srt"]), ("ssa", ["ssa", "ass"])] {
            let these = files.filter { endings.contains(($0.file as NSString).pathExtension.lowercased()) }
            guard !these.isEmpty else { continue }
            var copies: [String] = []
            for (n, line) in these.enumerated() {
                guard let data = FileManager.default.contents(atPath: line.file), let text = Plan.text(data) else {
                    throw Failed("“\((line.file as NSString).lastPathComponent)” couldn't be read")
                }
                let copy = room.appendingPathComponent("\(kind)\(n).\(kind)")
                do { try text.write(to: copy, atomically: true, encoding: .utf8) } catch { throw Failed("There isn't enough free space on this disk") }
                copies.append(copy.path)
            }
            out += ["--\(kind)-file", copies.joined(separator: ",")]
            if kind == "srt" { out += ["--srt-codeset", these.map { _ in "UTF-8" }.joined(separator: ",")] }
            out += ["--\(kind)-lang", these.map(\.language).joined(separator: ","), "--\(kind)-offset", these.map { "\(Int(($0.late * 1000).rounded()))" }.joined(separator: ",")]
            if let burned = these.firstIndex(where: { $0.burned }) { out.append("--\(kind)-burn=\(burned + 1)") }
            if let shown = these.firstIndex(where: { $0.shown && !$0.burned }) { out.append("--\(kind)-default=\(shown + 1)") }
        }
        return out
    }

    /// Subtitle files from anywhere: UTF-8, UTF-16 with its mark, or an old Windows one.
    static func text(_ data: Data) -> String? {
        if data.starts(with: [0xFF, 0xFE]) || data.starts(with: [0xFE, 0xFF]) { return String(data: data, encoding: .utf16) }
        let plain = data.starts(with: [0xEF, 0xBB, 0xBF]) ? data.dropFirst(3) : data
        return String(data: plain, encoding: .utf8) ?? String(data: plain, encoding: .windowsCP1252) ?? String(data: plain, encoding: .isoLatin1)
    }

    /// The subtitles a new video starts with: all that can be switched on and off in the file it becomes. (pictures of words only fit in an MKV)
    static func lines(_ film: Film, _ home: String) -> [Line] {
        guard home != "webm" else { return [] }
        return film.words.filter { $0.text || home == "mkv" }.map { Line(number: $0.number, language: $0.language) }
    }
}
