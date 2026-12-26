// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// The two cards that use the internet: the weather (Open-Meteo) and what happened on this day (Wikipedia). Both ask only while
// their card is on the desktop, without an account, a key or anything about the user but the city they chose.

import Foundation
import Network

enum Net {
    private static let session: URLSession = {
        let settings = URLSessionConfiguration.ephemeral
        settings.timeoutIntervalForRequest = 15
        settings.timeoutIntervalForResource = 30
        settings.httpAdditionalHeaders = ["User-Agent": "MintWidgets/1.0 (macOS)"]
        settings.httpCookieAcceptPolicy = .never
        return URLSession(configuration: settings)
    }()

    static func get(_ url: URL, _ done: @escaping @MainActor (Data?) -> Void) {
        session.dataTask(with: url) { data, answer, _ in
            let good = (answer as? HTTPURLResponse)?.statusCode == 200 && (data?.count ?? 0) < 6_000_000
            DispatchQueue.main.async { MainActor.assumeIsolated { done(good ? data : nil) } }
        }.resume()
    }

    /// Tells when the internet is there again: what couldn't be fetched is asked for at once, not some minutes later.
    static func watch(_ back: @escaping @MainActor () -> Void) -> NWPathMonitor {
        let monitor = NWPathMonitor()
        nonisolated(unsafe) var there = true            // (only used on the main queue)
        monitor.pathUpdateHandler = { path in
            let now = path.status == .satisfied
            defer { there = now }
            if now, !there { MainActor.assumeIsolated { back() } }
        }
        monitor.start(queue: .main)
        return monitor
    }

    static func url(_ host: String, _ path: String, _ query: [String: String] = [:]) -> URL? {
        var parts = URLComponents()
        parts.scheme = "https"
        parts.host = host
        parts.path = path
        if !query.isEmpty { parts.queryItems = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) } }
        return parts.url
    }
}

struct City: Codable, Equatable {
    var name: String, region: String, lat: Double, lon: Double

    var kept: String { (try? JSONEncoder().encode(self)).flatMap { String(data: $0, encoding: .utf8) } ?? "" }
    static func read(_ kept: String) -> City? { try? JSONDecoder().decode(City.self, from: Data(kept.utf8)) }

    /// nil: no answer. []: no such place.
    @MainActor static func find(_ words: String, _ done: @escaping @MainActor ([City]?) -> Void) {
        guard let url = Net.url("geocoding-api.open-meteo.com", "/v1/search",
                                ["name": words, "count": "8", "format": "json", "language": Locale.current.language.languageCode?.identifier ?? "en"])
        else { return done(nil) }
        Net.get(url) { data in done(data.flatMap(read)) }
    }

    static func read(_ data: Data) -> [City]? {
        guard let all = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return nil }
        return (all["results"] as? [[String: Any]] ?? []).compactMap { place in
            guard let name = place["name"] as? String, let lat = place["latitude"] as? Double, let lon = place["longitude"] as? Double else { return nil }
            let region = [place["admin1"], place["country"]].compactMap { $0 as? String }.filter { $0 != name }
            return City(name: name, region: region.joined(separator: ", "), lat: lat, lon: lon)
        }
    }
}

struct Weather: Codable {
    struct Hour: Codable { var at: Date, degrees: Double, code: Int, day: Bool }
    struct Day: Codable { var at: Date, high: Double, low: Double, code: Int }
    var degrees: Double, feels: Double, wind: Double, code: Int, day: Bool
    var hours: [Hour], days: [Day], zone: String, asked: Date

    /// `at`: when it was asked for.
    static func read(_ data: Data, at: Date) -> Weather? {
        guard let all = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let now = all["current"] as? [String: Any],
              let hourly = all["hourly"] as? [String: Any], let daily = all["daily"] as? [String: Any],
              let degrees = now["temperature_2m"] as? Double, let code = now["weather_code"] as? Int else { return nil }
        func list(_ part: [String: Any], _ key: String) -> [Double?] { (part[key] as? [Any] ?? []).map { ($0 as? NSNumber)?.doubleValue } }
        let (times, warm, codes, light) = (list(hourly, "time"), list(hourly, "temperature_2m"), list(hourly, "weather_code"), list(hourly, "is_day"))
        let hours = times.indices.compactMap { n -> Hour? in
            guard n < warm.count, n < codes.count, let time = times[n], let warm = warm[n], let code = codes[n] else { return nil }
            return Hour(at: Date(timeIntervalSince1970: time), degrees: warm, code: Int(code), day: (n < light.count ? light[n] : 1) != 0)
        }
        let (dates, highs, lows, kinds) = (list(daily, "time"), list(daily, "temperature_2m_max"), list(daily, "temperature_2m_min"), list(daily, "weather_code"))
        let days = dates.indices.compactMap { n -> Day? in
            guard n < highs.count, n < lows.count, n < kinds.count, let time = dates[n], let high = highs[n], let low = lows[n], let code = kinds[n]
            else { return nil }
            return Day(at: Date(timeIntervalSince1970: time), high: high, low: low, code: Int(code))
        }
        guard !days.isEmpty else { return nil }
        return Weather(degrees: degrees, feels: now["apparent_temperature"] as? Double ?? degrees, wind: now["wind_speed_10m"] as? Double ?? 0,
                       code: code, day: now["is_day"] as? Int != 0, hours: hours, days: days, zone: all["timezone"] as? String ?? "", asked: at)
    }

    /// (words, symbol) for a code of the World Meteorological Organization.
    static func look(_ code: Int, day: Bool) -> (String, String) {
        switch code {
        case 0: return (day ? "Sunny" : "Clear", day ? "sun.max.fill" : "moon.stars.fill")
        case 1: return ("Mostly clear", day ? "sun.max.fill" : "moon.stars.fill")
        case 2: return ("Partly cloudy", day ? "cloud.sun.fill" : "cloud.moon.fill")
        case 3: return ("Cloudy", "cloud.fill")
        case 45, 48: return ("Fog", "cloud.fog.fill")
        case 51...57: return ("Drizzle", "cloud.drizzle.fill")
        case 61, 63, 80, 81: return ("Rain", "cloud.rain.fill")
        case 66, 67: return ("Freezing rain", "cloud.sleet.fill")
        case 65, 82: return ("Heavy rain", "cloud.heavyrain.fill")
        case 71...77, 85, 86: return ("Snow", "cloud.snow.fill")
        case 95...99: return ("Thunderstorm", "cloud.bolt.rain.fill")
        default: return ("", "cloud.fill")
        }
    }
}

/// What was fetched, for all cards that show the same: the last answer stays until there is a newer one.
@MainActor
final class Forecast {
    static let shared = Forecast()
    static let every: TimeInterval = 1800, again: TimeInterval = 120
    private(set) var got: [String: Weather] = [:]
    private var tried: [String: Date] = [:], missed: Set<String> = []
    private var waiting: [String: [@MainActor () -> Void]] = [:]

    func again() { tried = [:] }
    func key(_ city: City) -> String { String(format: "%.3f,%.3f", city.lat, city.lon) }
    func failed(_ city: City) -> Bool { missed.contains(key(city)) && waiting[key(city)] == nil }

    /// Fetches if the last answer is old. `done` when there is an answer, or none.
    func look(_ city: City, _ done: @escaping @MainActor () -> Void) {
        let key = key(city), now = Date()
        if waiting[key] != nil { waiting[key]?.append(done); return }
        if let have = got[key], now.timeIntervalSince(have.asked) < Forecast.every { return }
        if let last = tried[key], now.timeIntervalSince(last) < Forecast.again { return }
        guard let url = Net.url("api.open-meteo.com", "/v1/forecast", [
            "latitude": String(format: "%.3f", city.lat), "longitude": String(format: "%.3f", city.lon), "timezone": "auto", "timeformat": "unixtime",
            "forecast_days": "7", "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,is_day",
            "hourly": "temperature_2m,weather_code,is_day", "daily": "weather_code,temperature_2m_max,temperature_2m_min"]) else { return }
        tried[key] = now
        waiting[key] = [done]
        Net.get(url) { data in
            if let new = data.flatMap({ Weather.read($0, at: now) }) { self.got[key] = new; self.missed.remove(key) } else { self.missed.insert(key) }
            let told = self.waiting.removeValue(forKey: key) ?? []
            told.forEach { $0() }
        }
    }
}

struct Past: Codable {
    var year: Int, text: String, link: String

    static func read(_ data: Data) -> [Past]? {
        guard let all = try? JSONSerialization.jsonObject(with: data) as? [String: Any], let list = all["selected"] as? [[String: Any]] else { return nil }
        return list.reversed().compactMap { item in              // (the oldest first)
            guard let year = item["year"] as? Int, let text = item["text"] as? String, !text.isEmpty else { return nil }
            let page = (item["pages"] as? [[String: Any]])?.first?["content_urls"] as? [String: Any]
            let link = (page?["desktop"] as? [String: Any])?["page"] as? String ?? ""
            return Past(year: year, text: text.replacingOccurrences(of: "\n", with: " "),
                        link: URL(string: link).map { $0.scheme == "https" && $0.host?.hasSuffix(".wikipedia.org") == true } == true ? link : "")
        }
    }
}

@MainActor
final class History {
    static let shared = History()
    /// The languages Wikipedia keeps these lists in.
    static let languages = ["en", "de", "fr", "sv", "pt", "ru", "es", "ar", "bs", "uk", "it", "tr", "zh"]
    private(set) var got: (day: String, list: [Past])?
    private var tried = Date.distantPast
    private(set) var busy = false
    func again() { tried = .distantPast }
    private var missed = false
    var failed: Bool { missed && !busy }

    func look(_ day: Date, _ done: @escaping @MainActor () -> Void) {
        let key = Say.key(day)
        if got?.day == key || busy || Date().timeIntervalSince(tried) < Forecast.again { return }
        let part = key.split(separator: "-"), own = Locale.current.language.languageCode?.identifier ?? "en"
        let language = History.languages.contains(own) ? own : "en"
        guard part.count == 3, let url = Net.url("api.wikimedia.org", "/feed/v1/wikipedia/\(language)/onthisday/selected/\(part[1])/\(part[2])") else { return }
        tried = Date()
        busy = true
        Net.get(url) { data in
            self.busy = false
            let list = data.flatMap(Past.read) ?? []
            self.missed = list.isEmpty
            if !list.isEmpty { self.got = (key, list) }
            done()
        }
    }
}
