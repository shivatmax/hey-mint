// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
//
// What a program is, in words people know: "shop, Vite" and not "node". Everything is told from its path and how it was started.

import Foundation

struct Kind: Equatable {
    enum Group: Int { case yours, data, apps, system }
    var title: String, symbol: String, group: Group
}

enum What {
    /// (a word in its name or its start, what it is, symbol, which list)
    private static let names: [(String, String, String, Kind.Group)] = [
        ("postgres", "PostgreSQL", "cylinder.split.1x2.fill", .data), ("mysqld", "MySQL", "cylinder.split.1x2.fill", .data), ("mariadbd", "MariaDB", "cylinder.split.1x2.fill", .data),
        ("redis-server", "Redis", "cylinder.split.1x2.fill", .data), ("valkey-server", "Valkey", "cylinder.split.1x2.fill", .data), ("mongod", "MongoDB", "cylinder.split.1x2.fill", .data),
        ("memcached", "Memcached", "cylinder.split.1x2.fill", .data), ("clickhouse", "ClickHouse", "cylinder.split.1x2.fill", .data), ("influxd", "InfluxDB", "cylinder.split.1x2.fill", .data),
        ("etcd", "etcd", "cylinder.split.1x2.fill", .data), ("minio", "MinIO", "cylinder.split.1x2.fill", .data), ("qdrant", "Qdrant", "cylinder.split.1x2.fill", .data),
        ("meilisearch", "Meilisearch", "cylinder.split.1x2.fill", .data), ("nats-server", "NATS", "cylinder.split.1x2.fill", .data),
        ("nginx", "nginx", "server.rack", .yours), ("httpd", "Apache", "server.rack", .yours), ("caddy", "Caddy", "server.rack", .yours), ("traefik", "Traefik", "server.rack", .yours),
        ("ollama", "Ollama", "brain", .yours), ("llama-server", "llama.cpp", "brain", .yours),
        ("cloudflared", "Cloudflare tunnel", "point.topleft.down.to.point.bottomright.curvepath.fill", .yours), ("ngrok", "ngrok tunnel", "point.topleft.down.to.point.bottomright.curvepath.fill", .yours),
        ("hugo", "Hugo", "doc.richtext.fill", .yours), ("adb", "Android debug bridge", "iphone.gen3", .yours)]
    /// The same, for what runs inside node, python, java and so on: looked for among its first words.
    private static let inside: [(String, String, String, Kind.Group)] = [
        ("vite", "Vite", "bolt.fill", .yours), ("next", "Next.js", "bolt.fill", .yours), ("next-server", "Next.js", "bolt.fill", .yours), ("nuxt", "Nuxt", "bolt.fill", .yours), ("nuxi", "Nuxt", "bolt.fill", .yours),
        ("astro", "Astro", "bolt.fill", .yours), ("remix", "Remix", "bolt.fill", .yours), ("gatsby", "Gatsby", "bolt.fill", .yours), ("webpack", "webpack", "bolt.fill", .yours),
        ("webpack-dev-server", "webpack", "bolt.fill", .yours), ("react-scripts", "React", "bolt.fill", .yours), ("ng", "Angular", "bolt.fill", .yours), ("storybook", "Storybook", "book.fill", .yours),
        ("expo", "Expo", "iphone.gen3", .yours), ("metro", "Metro", "iphone.gen3", .yours), ("parcel", "Parcel", "bolt.fill", .yours), ("esbuild", "esbuild", "bolt.fill", .yours),
        ("firebase", "Firebase emulators", "flame.fill", .yours), ("wrangler", "Wrangler", "cloud.fill", .yours), ("workerd", "Wrangler", "cloud.fill", .yours), ("supabase", "Supabase", "bolt.fill", .yours),
        ("nest", "NestJS", "bolt.fill", .yours), ("nodemon", "nodemon", "bolt.fill", .yours), ("http-server", "Web server", "server.rack", .yours), ("serve", "Web server", "server.rack", .yours),
        ("uvicorn", "Uvicorn", "bolt.fill", .yours), ("gunicorn", "Gunicorn", "bolt.fill", .yours), ("fastapi", "FastAPI", "bolt.fill", .yours), ("flask", "Flask", "bolt.fill", .yours),
        ("streamlit", "Streamlit", "chart.bar.fill", .yours), ("gradio", "Gradio", "chart.bar.fill", .yours), ("jupyter", "Jupyter", "book.fill", .yours), ("jupyter-lab", "Jupyter", "book.fill", .yours),
        ("jupyter-notebook", "Jupyter", "book.fill", .yours), ("ipykernel_launcher", "Jupyter", "book.fill", .yours), ("celery", "Celery", "bolt.fill", .yours), ("http.server", "Web server", "server.rack", .yours),
        ("puma", "Puma", "bolt.fill", .yours), ("rails", "Rails", "bolt.fill", .yours), ("jekyll", "Jekyll", "doc.richtext.fill", .yours), ("artisan", "Laravel", "bolt.fill", .yours),
        ("mkdocs", "MkDocs", "doc.richtext.fill", .yours), ("port-forward", "Port forward", "point.topleft.down.to.point.bottomright.curvepath.fill", .yours)]
    private static let engines: Set<String> = ["node", "bun", "deno", "python", "ruby", "java", "php", "perl", "npm", "npx", "tsx", "ts-node", "dotnet", "beam.smp", "kubectl", "uv"]
    /// Parts of macOS that listen, and how to switch them off.
    static let known: [String: String] = [
        "ControlCenter": "AirPlay Receiver. Switch it off in System Settings ▸ General ▸ AirDrop & Handoff.",
        "rapportd": "Handoff: what your iPhone, iPad and Mac share with each other.",
        "sharingd": "AirDrop and Handoff.", "screensharingd": "Screen Sharing. It is in System Settings ▸ General ▸ Sharing.",
        "smbd": "File Sharing. It is in System Settings ▸ General ▸ Sharing.", "cupsd": "Printing.", "remoted": "Talks to devices that are connected."]
    /// What databases and queues listen on: nothing for a browser.
    static let quiet: Set<UInt16> = [22, 1433, 1521, 3306, 5432, 5672, 6379, 9042, 9092, 11211, 27017]
    static let doors: [UInt16: String] = [22: "Remote Login. It is in System Settings ▸ General ▸ Sharing.", 5900: "Screen Sharing. It is in System Settings ▸ General ▸ Sharing.", 445: "File Sharing. It is in System Settings ▸ General ▸ Sharing."]

    /// "/Applications/Raycast.app" of a program in it. Tools that only live in an app (Xcode's, or a Python that is an app by name) aren't one.
    static func app(_ path: String) -> String? {
        guard let end = path.range(of: ".app/"), !path.contains("/Contents/Developer/") else { return nil }
        let app = String(path[..<end.lowerBound]) + ".app"
        // (node or python that an app brings along: that is what it runs, and it can be stopped without the app)
        if !path[end.upperBound...].hasPrefix("Contents/MacOS/"), engines.contains(plain((path as NSString).lastPathComponent)) { return nil }
        guard app.hasPrefix("/Applications/") || app.hasPrefix(NSHomeDirectory() + "/Applications/") || app.hasPrefix("/System/") else { return nil }
        return app
    }
    static func appName(_ app: String) -> String { ((app as NSString).lastPathComponent as NSString).deletingPathExtension }

    /// "python3.12", "Python" and "node22" are python and node.
    static func plain(_ name: String) -> String {
        let low = name.lowercased()
        for engine in ["python", "node", "ruby", "php", "java"] where low.hasPrefix(engine) && low.dropFirst(engine.count).allSatisfy({ $0.isNumber || $0 == "." || $0 == "w" }) { return engine }
        return low
    }

    static func kind(path: String, name: String, words: [String]) -> Kind {
        if Safe.isSystem(path) { return Kind(title: "macOS", symbol: "apple.logo", group: .system) }
        if let app = app(path) { return Kind(title: appName(app), symbol: "app.fill", group: .apps) }
        let own = plain(name)
        if own == "ssh" { return Kind(title: "SSH tunnel", symbol: "point.topleft.down.to.point.bottomright.curvepath.fill", group: .yours) }
        if let one = names.first(where: { own == $0.0 }) { return Kind(title: one.1, symbol: one.2, group: one.3) }
        let mains = mains(words)
        for one in mains {
            let word = ((one.split(separator: " ").first.map(String.init) ?? "") as NSString).lastPathComponent.lowercased().trimmingCharacters(in: [":"])
            let bare = [".js", ".mjs", ".cjs", ".py", ".ts"].reduce(word) { $0.hasSuffix($1) ? String($0.dropLast($1.count)) : $0 }
            if let one = inside.first(where: { bare == $0.0 }) { return Kind(title: one.1, symbol: one.2, group: one.3) }
        }
        // a path inside a package: …/node_modules/vite/bin/…, or a jar's name
        for word in mains {
            if let at = word.range(of: "/node_modules/", options: .backwards) {
                let package = word[at.upperBound...].split(separator: "/").first.map(String.init) ?? ""
                if let one = inside.first(where: { package == $0.0 }) { return Kind(title: one.1, symbol: one.2, group: one.3) }
            }
            let low = word.lowercased()
            if low.contains("firestore-emulator") || low.contains("database-emulator") || low.contains("pubsub") && low.hasSuffix(".jar") { return Kind(title: "Firebase emulators", symbol: "flame.fill", group: .yours) }
            if low.hasPrefix("org.elasticsearch") { return Kind(title: "Elasticsearch", symbol: "cylinder.split.1x2.fill", group: .data) }
            if low.hasSuffix("manage.py") { return Kind(title: "Django", symbol: "bolt.fill", group: .yours) }
        }
        if engines.contains(own), let script = mains.dropFirst().last.map({ ($0 as NSString).lastPathComponent }), script.count <= 40, hidden(script, after: mains.dropLast().last ?? "") == script { return Kind(title: script, symbol: "terminal.fill", group: .yours) }
        return Kind(title: name.isEmpty ? "Unknown" : name, symbol: "terminal.fill", group: .yours)
    }
    private static let runners: Set<String> = ["npm", "npx", "yarn", "pnpm", "pnpx", "bunx", "run", "exec", "uv", "uvx", "poetry", "bundle", "tsx", "ts-node", "dotnet"]
    private static let endings: Set<String> = ["js", "mjs", "cjs", "ts", "mts", "tsx", "py", "rb", "php", "pl", "sh", "jar", "java", "kts", "exs", "dll", "lua"]
    /// Switches with nothing behind them: "dist/main" after one is the script, after any other it is that one's value.
    private static func isAlone(_ word: String, _ engine: String) -> Bool {
        switch engine {
        case "ruby": ["-w", "-W0", "-W1", "-W2", "--yjit", "--jit"].contains(word)
        case "python": ["-u", "-O", "-OO", "-B", "-E", "-s", "-I"].contains(word)
        case "node", "bun", "deno", "tsx", "ts-node": !word.hasSuffix("-loader") && word.range(of: #"^--(?:enable|trace|no|inspect|experimental|preserve|expose|harmony|watch$|hot$|bun$|smol$)[a-z-]*$"#, options: .regularExpression) != nil
        default: false
        }
    }
    /// The program and what it was started with, "node" and "server.js": never one of the values behind them, which may be anything.
    static func mains(_ words: [String]) -> [String] {
        guard var all = words.first.map({ [$0] }) else { return [] }
        var last = ""
        for word in words.dropFirst().prefix(200) {
            defer { last = word }
            if last == "-m" || last == "-jar" { return all + [word] }
            if ["-r", "--require", "--import", "--loader", "-cp", "-classpath", "--conditions", "-C"].contains(last) { continue }
            if ["-c", "-e", "--eval", "-p"].contains(word) { return all }
            if word.hasPrefix("-") || word.isEmpty || word.contains("://") || word.count > 1000 { continue }
            let name = (word as NSString).lastPathComponent
            if last.hasPrefix("-"), !last.contains("="), !last.hasPrefix("-X"), !last.hasPrefix("-D") {           // (its value, unless it is a script or a tool that is known)
                let isKnown = word.contains("/node_modules/") || word.contains("/bin/") && inside.contains { name.lowercased() == $0.0 }
                let isTool = isKnown || isAlone(last, plain(((all.last { !["run", "exec"].contains($0) } ?? "") as NSString).lastPathComponent)) && !word.hasPrefix("/") && word.contains("/") && !name.contains(".")
                if isSecret(last) || !isTool && !endings.contains((name as NSString).pathExtension.lowercased()) { continue }
            }
            all.append(word)
            if !runners.contains(name) { return all }
        }
        return all
    }

    private static let broad: Set<String> = ["app", "apps", "web", "www", "server", "api", "src", "backend", "frontend", "client", "packages", "functions", "platform", "service", "services", "dist", "build", "site", "public", "main"]
    /// The project a folder belongs to, by its name alone: "shop", or "shop / web" when the folder itself says too little.
    static func project(_ folder: String, home: String = NSHomeDirectory()) -> String? {
        guard folder.hasPrefix(home + "/") else { return nil }
        var parts = folder.dropFirst(home.count + 1).split(separator: "/").map(String.init)
        if let hidden = parts.firstIndex(where: { $0.hasPrefix(".") || $0 == "node_modules" || $0 == "Library" }) { parts = Array(parts.prefix(hidden)) }
        guard let last = parts.last, !["Documents", "Downloads", "Desktop"].contains(last) || parts.count > 1 else { return nil }
        if broad.contains(last.lowercased()), parts.count > 1, !["Documents", "Downloads", "Desktop"].contains(parts[parts.count - 2]) { return parts[parts.count - 2] + " / " + last }
        return last
    }

    private static let secrets: Set<String> = ["pass", "pw", "password", "passwords", "passwd", "passphrase", "pwd", "token", "secret", "secrets", "apikey", "auth", "authorization", "credential", "credentials", "cookie", "bearer",
                                                "requirepass", "masterauth", "authtoken", "accesskey", "privatekey", "sig", "signature"]
    /// Is what stands behind this name nobody's business? Told by its parts: "--db-password", "STRIPE_KEY", "authToken", but not "--max-tokens", "--author" or "--passWithNoTests".
    static func isSecret(_ name: some StringProtocol) -> Bool {
        guard name.count < 80 else { return false }
        var parts: [String] = [], part = "", low = false
        for letter in name {
            if !letter.isLetter && !letter.isNumber || letter.isUppercase && low { if !part.isEmpty { parts.append(part.lowercased()) }; part = "" }
            if letter.isLetter || letter.isNumber { part.append(letter) }
            low = letter.isLowercase
        }
        if !part.isEmpty { parts.append(part.lowercased()) }
        if parts.contains(where: { ["no", "max", "min", "with", "without", "num"].contains($0) }) { return false }
        return parts.last == "key" || parts.contains { one in secrets.contains(one) || ["password", "passwd", "token", "secret", "apikey"].contains { one.hasSuffix($0) } }
    }
    private static func made(_ pattern: String) -> NSRegularExpression { try! NSRegularExpression(pattern: pattern) }
    private static let named = made(#"(?<![\w.-])-{0,2}([A-Za-z_][\w.-]{0,60})["']?\s?([=:])(\s?["']?)(?!//)"#)
    /// What scripts of a project are called: "auth:dev", "auth:build:watch".
    private static let jobs: Set<String> = ["dev", "start", "watch", "build", "serve", "server", "run", "test", "local", "prod", "production", "staging", "preview", "debug", "web", "api", "ui", "app", "worker", "emulator", "emulators", "db", "mock", "docs"]
    private static let shapes = [
        made(#"(?<=://)[^\s/?#]{1,200}(?=@)"#), made(#"(?<=://)[^\s/@:]{0,100}:(?!\d{1,5}/)[^\s@]{1,200}(?=@)"#),
        made(#"\b(?:sk|pk|rk)[-_][\w-]{8,}|\b(?:gh[pousr]_|github_pat_|glpat-|xox[a-z]-|AKIA|AIza|hf_|npm_)[\w-]{8,}|\beyJ[\w-]{10,}(?:\.[\w.-]+)?"#)]
    /// One word without what is secret inside of it: KEY=…, "Authorization: …", {"apiKey":"…"}, ?token=…, name:password@…, and keys that are known by their looks.
    static func hidden(_ word: String, after last: String = "") -> String {
        var text = (word.utf16.count > 400 ? String(word.prefix(300)) + "…" : word) as NSString, from = 0
        while from < text.length, let found = named.firstMatch(in: text as String, range: NSRange(location: from, length: text.length - from)) {
            from = NSMaxRange(found.range)
            guard isSecret(text.substring(with: found.range(at: 1))) else { continue }
            if text.substring(with: found.range(at: 2)) == ":", found.range(at: 3).length == 0, ["auth", "sig", "signature", "credentials"].contains(text.substring(with: found.range(at: 1)).lowercased()) {
                // ("npm run auth:migrate" is no secret, and "auth:dev" isn't one anywhere)
                let before = found.range.location == 0 ? last : text.substring(to: found.range.location).split(separator: " ", omittingEmptySubsequences: false).dropLast().last.map(String.init) ?? ""
                let words = text.substring(from: from).split(omittingEmptySubsequences: false) { $0.isWhitespace || $0 == "\"" || $0 == "'" }, next = words.dropFirst().first { !$0.isEmpty } ?? ""
                let isJob = words[0].split(separator: ":", omittingEmptySubsequences: false).allSatisfy { jobs.contains(String($0)) } && (next.isEmpty || next.range(of: "^(--?[a-z][a-z-]*$|auth:|sig:)", options: .regularExpression) != nil)
                if ["run", "run-script", "yarn", "pnpm", "bun"].contains((before as NSString).lastPathComponent) || isJob { continue }
            }
            let rest = NSRange(location: from, length: text.length - from), isFirst = found.range.location == 0 || text.substring(with: found.range(at: 2)) == ":" && !text.substring(to: from).contains("{")
            let end = isFirst ? NSNotFound : text.rangeOfCharacter(from: CharacterSet(charactersIn: "&;\"' \n"), range: rest).location
            let gone = NSRange(location: from, length: (end == NSNotFound ? text.length : end) - from)
            if gone.length > 0 { text = text.replacingCharacters(in: gone, with: "•••") as NSString; from = gone.location + 3 }
        }
        for one in shapes { text = one.stringByReplacingMatches(in: text as String, range: NSRange(location: 0, length: text.length), withTemplate: "•••") as NSString }
        return text as String
    }
    /// How it was started, to be read: without what is secret in it.
    static func line(_ words: [String], home: String = NSHomeDirectory()) -> String {
        guard let first = words.first else { return "" }
        if words.count == 1, first.contains(" --") { return line(first.split(separator: " ").map(String.init), home: home) }         // (a title it gave itself)
        let tool = (first as NSString).lastPathComponent.lowercased(), isMySQL = tool.hasPrefix("mysql") || tool.hasPrefix("mariadb")
        func isFlag(_ word: String) -> Bool { word.range(of: #"^(?:-[A-Za-z]|--[a-z][\w-]*(?:=.*)?)$"#, options: .regularExpression) != nil }
        var last = ""
        let all = words.prefix(80).enumerated().map { at, word -> String in
            defer { last = word }
            if at > 1, !isFlag(word), last.hasPrefix("-") && !last.contains("=") && isSecret(last) || ["authtoken", "add-authtoken"].contains(last) { return "•••" }
            if at > 1, ["-u", "--user", "-U", "--proxy-user"].contains(last), word.contains(":") { return "•••" }
            if at > 1, last == "-a" && tool.hasPrefix("redis") || last == "-p" && (tool == "sshpass" || tool.hasPrefix("mongo") && !["mongod", "mongos"].contains(tool)) || last == "-P" && tool == "sqlcmd" { return "•••" }
            if at > 0, isMySQL, word.hasPrefix("-p"), word.count > 2 { return "-p•••" }
            if at > 0, word.contains(":"), let start = ["--user=", "--proxy-user=", "-u"].first(where: { word.hasPrefix($0) }), word != start { return start + "•••" }
            let word = hidden(word, after: last)
            return word.hasPrefix(home + "/") ? "~" + word.dropFirst(home.count) : word
        }
        return all.joined(separator: " ") + (words.count > 80 ? " …" : "")
    }
}

/// What must not be stopped, and why. Asked when the list is made, and once more right before something is stopped.
enum Safe {
    /// Tools that come with macOS but that people start themselves.
    private static let tools: Set<String> = ["ssh", "nc", "ruby", "perl", "php", "python3", "python", "tclsh", "socat"]

    static func isSystem(_ path: String) -> Bool {
        let name = (path as NSString).lastPathComponent
        if tools.contains(name) || path.contains("/Ruby.framework/") || path.contains("/Python.framework/") || path.contains("/Tcl.framework/") { return false }
        return ["/System/", "/usr/libexec/", "/usr/sbin/", "/usr/bin/", "/bin/", "/sbin/", "/Library/Apple/", "/private/var/db/"].contains { path.hasPrefix($0) }
    }
    /// The programs above this one: Mint. Without it this app is gone too.
    static func above(_ all: [pid_t: Program], from pid: pid_t = getpid()) -> Set<pid_t> {
        var here = pid, seen: Set<pid_t> = [pid]
        while let one = all[here], one.parent > 1, seen.insert(one.parent).inserted { here = one.parent }
        return seen
    }

    /// They start other people's servers, but these aren't theirs: a terminal, a shell, a coding agent.
    static func isHost(_ pid: pid_t, _ path: String) -> Bool {
        let names: Set<String> = ["claude", "codex", "gemini", "opencode", "aider", "tmux", "screen", "zellij", "sh", "bash", "zsh", "fish", "login"]
        if names.contains(What.plain((path as NSString).lastPathComponent)) || path.contains("/claude/versions/") { return true }
        // (installed with npm they run in node)
        return Mac.words(pid).prefix(2).contains { names.contains(($0 as NSString).lastPathComponent.lowercased()) || $0.contains("/claude-code/") || $0.contains("/@openai/codex/") }
    }
    /// nil: it may be stopped.
    static func why(_ one: Program, above: Set<pid_t>, user: uid_t = getuid()) -> String? {
        if one.pid <= 1 || isSystem(one.path) { return "It is a part of macOS." }
        if one.user != user { return one.user == 0 ? "It was started by an administrator, and only one can stop it." : "It belongs to another user of this Mac." }
        if above.contains(one.pid) || one.path.contains("/Hey Mint.app/") { return "It is Mint itself." }
        if one.path.isEmpty { return "macOS doesn't say what it is." }
        if isDocker(one.path) { return "It is Docker, which holds the ports of its containers. Stop the container instead." }
        return nil
    }
    /// They carry the ports of containers and virtual machines to this Mac: Docker itself, or what Colima, Rancher and Podman use for it.
    static func carries(_ path: String, _ words: [String]) -> Bool {
        let name = (path as NSString).lastPathComponent
        return isDocker(path) || path.contains("/Rancher Desktop.app/") || ["limactl", "gvproxy"].contains(name) || name == "ssh" && words.contains { $0.contains("/.lima/") || $0.contains("/_lima/") || $0.contains("/.colima/") }
    }
    static func isDocker(_ path: String) -> Bool { path.contains("/Docker.app/") || path.contains("/OrbStack.app/") }
}
