// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What is in a video, as the engine sees it, and which files are videos.

import Foundation

struct Sound: Equatable { let number: Int, words: String, language: String, codec: String, channels: Int }
struct Words: Equatable { let number: Int, words: String, language: String, text: Bool }
struct Chapter: Equatable { var name: String, seconds: Double }

/// Edges that are cut off.
struct Edges: Codable, Equatable {
    var top = 0, bottom = 0, left = 0, right = 0
    /// The same edges once the picture is turned clockwise.
    func turned(_ angle: Int) -> Edges {
        switch angle {
        case 90: return Edges(top: left, bottom: right, left: bottom, right: top)
        case 180: return Edges(top: bottom, bottom: top, left: right, right: left)
        case 270: return Edges(top: right, bottom: left, left: top, right: bottom)
        default: return self
        }
    }
    var flipped: Edges { Edges(top: top, bottom: bottom, left: right, right: left) }
}

struct Film: Equatable {
    var number = 1, name = "", seconds = 0.0, width = 0, height = 0, stretch = 1.0, rate = 0.0
    var codec = "", bars = Edges(), loose = Edges(), combed = false, bright = false
    var sounds: [Sound] = [], words: [Words] = [], chapters: [Chapter] = []

    init() {}

    init?(_ title: [String: Any]) {
        guard let shape = title["Geometry"] as? [String: Any], let wide = shape["Width"] as? Int, let high = shape["Height"] as? Int, wide > 0, high > 0 else { return nil }
        func long(_ value: Any?) -> Double { Double((value as? [String: Any])?["Ticks"] as? Int ?? 0) / 90_000 }
        func part(_ value: Any?) -> Double {
            guard let two = value as? [String: Any], let up = two["Num"] as? Int, let low = two["Den"] as? Int, low > 0 else { return 0 }
            return Double(up) / Double(low)
        }
        number = title["Index"] as? Int ?? 1
        name = title["Name"] as? String ?? ""
        seconds = long(title["Duration"])
        (width, height) = (wide, high)
        let par = part(shape["PAR"])
        stretch = par > 0 ? par : 1
        rate = part(title["FrameRate"])
        codec = title["VideoCodec"] as? String ?? ""
        if let cut = title["Crop"] as? [Int], cut.count == 4 { bars = Edges(top: cut[0], bottom: cut[1], left: cut[2], right: cut[3]) }
        loose = bars
        if let cut = title["LooseCrop"] as? [Int], cut.count == 4 { loose = Edges(top: cut[0], bottom: cut[1], left: cut[2], right: cut[3]) }
        combed = title["InterlaceDetected"] as? Bool ?? false
        let light = (title["Color"] as? [String: Any])?["Transfer"] as? Int ?? 1
        bright = light == 16 || light == 18                          // (HDR: PQ or HLG)
        for one in title["AudioList"] as? [[String: Any]] ?? [] {
            sounds.append(Sound(number: one["TrackNumber"] as? Int ?? sounds.count + 1, words: one["Description"] as? String ?? "Sound",
                                language: one["LanguageCode"] as? String ?? "und", codec: one["CodecName"] as? String ?? "", channels: one["ChannelCount"] as? Int ?? 2))
        }
        for one in title["SubtitleList"] as? [[String: Any]] ?? [] {
            let text = one["Format"] as? String == "text"
            var words = one["Language"] as? String ?? "Subtitles"
            if text, let code = words.range(of: " (UTF-8)") { words.removeSubrange(code) }          // (says nothing to anybody)
            self.words.append(Words(number: one["TrackNumber"] as? Int ?? self.words.count + 1, words: words, language: one["LanguageCode"] as? String ?? "und", text: text))
        }
        for one in title["ChapterList"] as? [[String: Any]] ?? [] {
            chapters.append(Chapter(name: one["Name"] as? String ?? "", seconds: long(one["Duration"])))
        }
    }

    /// "1080p · 12 min"
    var facts: String {
        let high = min(width, height)
        let size = high >= 2000 ? "4K" : high >= 1400 && high < 1500 ? "1440p" : "\(high)p"
        return size + (bright ? " HDR" : "") + " · " + Film.time(seconds)
    }

    /// "42 s", "12 min", "1 h 32 min"
    static func time(_ seconds: Double) -> String {
        let all = Int(seconds.rounded())
        if all < 60 { return "\(max(0, all)) s" }
        if all < 600, all % 60 != 0 { return "\(all / 60) min \(all % 60) s" }
        let minutes = Int((seconds / 60).rounded())
        return minutes < 60 ? "\(minutes) min" : minutes % 60 == 0 ? "\(minutes / 60) h" : "\(minutes / 60) h \(minutes % 60) min"
    }

    /// "1:02:03.5" and back.
    static func clock(_ seconds: Double) -> String {
        let tenths = Int((max(0, seconds) * 10).rounded()), all = tenths / 10
        let start = all >= 3600 ? String(format: "%d:%02d:%02d", all / 3600, all / 60 % 60, all % 60) : String(format: "%d:%02d", all / 60, all % 60)
        return tenths % 10 == 0 ? start : start + ".\(tenths % 10)"
    }
    static func seconds(_ clock: String) -> Double? {
        let parts = clock.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: ",", with: ".").split(separator: ":", omittingEmptySubsequences: false)
        guard !parts.isEmpty, parts.count < 4 else { return nil }
        var all = 0.0
        for part in parts {
            guard let one = Double(part), one >= 0, one.isFinite else { return nil }
            all = all * 60 + one
        }
        return all
    }
}

/// What the engine found in a file or on a disc: one film, or several.
struct Found { var films: [Film] = [], main = 0 }

enum Videos {
    static let endings: Set<String> = ["mp4", "m4v", "mov", "mkv", "webm", "avi", "wmv", "flv", "f4v", "mpg", "mpeg", "m2v", "mpv", "vob", "ts", "m2ts", "mts", "tp", "trp",
                                       "3gp", "3g2", "ogv", "ogm", "asf", "divx", "dv", "mxf", "rm", "rmvb", "y4m", "qt", "nut", "mjpeg", "gif", "iso", "evo", "wtv", "dvr-ms"]

    static func isDisc(_ path: String) -> Bool {
        let files = FileManager.default
        return ["VIDEO_TS", "BDMV"].contains((path as NSString).lastPathComponent) || ["VIDEO_TS", "BDMV"].contains { files.fileExists(atPath: path + "/" + $0) }
    }

    /// The videos among what was picked: folders are looked through, a DVD is one thing. At most `most`.
    static let most = 500
    static func among(_ picked: [String], most: Int = Videos.most) -> [String] {
        var out: [String] = [], seen: Set<String> = []
        func add(_ path: String) { if out.count < most, seen.insert(path).inserted { out.append(path) } }
        for path in picked {
            var folder: ObjCBool = false
            guard FileManager.default.fileExists(atPath: path, isDirectory: &folder) else { continue }
            if !folder.boolValue || isDisc(path) {
                if folder.boolValue || endings.contains((path as NSString).pathExtension.lowercased()) { add(path) }
                continue
            }
            let walk = FileManager.default.enumerator(at: URL(fileURLWithPath: path), includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles, .skipsPackageDescendants])
            var inside: [String] = []
            while let item = walk?.nextObject() as? URL, inside.count < 20 * most {
                if (try? item.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true {
                    if isDisc(item.path) { inside.append(item.path); walk?.skipDescendants() }
                } else if endings.contains(item.pathExtension.lowercased()) { inside.append(item.path) }
            }
            inside.sorted { $0.localizedStandardCompare($1) == .orderedAscending }.forEach(add)
        }
        return out
    }

    static func size(_ path: String) -> Int64 {
        var folder: ObjCBool = false
        guard FileManager.default.fileExists(atPath: path, isDirectory: &folder) else { return 0 }
        if !folder.boolValue { return ((try? FileManager.default.attributesOfItem(atPath: path))?[.size] as? NSNumber)?.int64Value ?? 0 }
        let walk = FileManager.default.enumerator(at: URL(fileURLWithPath: path), includingPropertiesForKeys: [.fileSizeKey])
        var all: Int64 = 0
        while let item = walk?.nextObject() as? URL { all += Int64((try? item.resourceValues(forKeys: [.fileSizeKey]))?.fileSize ?? 0) }
        return all
    }

    static func bytes(_ count: Int64) -> String { ByteCountFormatter.string(fromByteCount: count, countStyle: .file) }
}
