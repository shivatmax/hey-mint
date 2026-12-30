// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.

import AppKit
import SwiftUI

// --- a server to look at and to stop: this program again

/// --serve <port or 0> <file to write its port into> [stubborn] [again]
func serve(_ words: [String]) -> Never {
    let how = Set(words.dropFirst(2))
    if how.contains("stubborn") { signal(SIGTERM, SIG_IGN) }
    if how.contains("again") {                                          // one that starts a server, and starts it anew when it ends
        var port = words[0]
        while true {
            let child = Process()
            child.executableURL = URL(fileURLWithPath: CommandLine.arguments[0])
            child.arguments = ["--serve", port, words[1]]
            guard (try? child.run()) != nil else { exit(1) }
            for _ in 0..<100 where port == "0" { usleep(20_000); if let own = try? String(contentsOfFile: words[1], encoding: .utf8), !own.isEmpty { port = own } }
            child.waitUntilExit()
            if getppid() == 1 { exit(0) }
        }
    }
    if how.contains("idle") { for _ in 0..<600 where getppid() != 1 { usleep(100_000) }; exit(0) }                  // (a worker without a port)
    if how.contains("orphan") { setpgid(0, getpgid(getppid())) }
    if how.contains("stubborn") { signal(SIGTERM, SIG_IGN) }
    let file = socket(AF_INET, SOCK_STREAM, 0)
    var one: Int32 = 1, place = sockaddr_in(), size = socklen_t(MemoryLayout<sockaddr_in>.size)
    setsockopt(file, SOL_SOCKET, SO_REUSEADDR, &one, 4)
    (place.sin_family, place.sin_port, place.sin_addr.s_addr) = (sa_family_t(AF_INET), UInt16(words[0])!.bigEndian, inet_addr("127.0.0.1"))
    if let at = words.firstIndex(of: "on") { place.sin_port = UInt16(words[at + 1])!.bigEndian }
    let went = withUnsafePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(file, $0, size) } }
    guard went == 0, listen(file, 5) == 0 else { exit(2) }
    _ = withUnsafeMutablePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { getsockname(file, $0, &size) } }
    if how.contains("pair") {                                           // a second server that doesn't end with it
        let child = Process()
        child.executableURL = URL(fileURLWithPath: CommandLine.arguments[0])
        child.arguments = ["--serve", "0", words[1] + "2", "orphan"]
        try? child.run()
    }
    if how.contains("child") { let child = Process(); child.executableURL = URL(fileURLWithPath: CommandLine.arguments[0]); child.arguments = ["--serve", "0", "/dev/null", "idle"]; try? child.run() }
    try? String(UInt16(bigEndian: place.sin_port)).write(toFile: words[1], atomically: true, encoding: .utf8)
    let end = Date().addingTimeInterval(60)                             // (never left behind)
    while Date() < end { usleep(100_000); if getppid() == 1, !how.contains("orphan") || access(words[1], F_OK) != 0 { exit(0) } }
    exit(0)
}
func listener(_ family: Int32, _ address: String) -> (Int32, UInt16) {
    let file = socket(family, SOCK_STREAM, 0)
    var four = sockaddr_in(), six = sockaddr_in6(), size = socklen_t(family == AF_INET ? MemoryLayout<sockaddr_in>.size : MemoryLayout<sockaddr_in6>.size)
    (four.sin_family, six.sin6_family) = (sa_family_t(AF_INET), sa_family_t(AF_INET6))
    inet_pton(AF_INET, address, &four.sin_addr); inet_pton(AF_INET6, address, &six.sin6_addr)
    if family == AF_INET {
        withUnsafeMutablePointer(to: &four) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { _ = bind(file, $0, size); listen(file, 5); getsockname(file, $0, &size) } }
        return (file, UInt16(bigEndian: four.sin_port))
    }
    withUnsafeMutablePointer(to: &six) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { _ = bind(file, $0, size); listen(file, 5); getsockname(file, $0, &size) } }
    return (file, UInt16(bigEndian: six.sin6_port))
}
func visit(_ family: Int32, _ port: UInt16) -> Int32 {
    let file = socket(family, SOCK_STREAM, 0)
    var four = sockaddr_in(), six = sockaddr_in6()
    (four.sin_family, four.sin_port, six.sin6_family, six.sin6_port) = (sa_family_t(AF_INET), port.bigEndian, sa_family_t(AF_INET6), port.bigEndian)
    inet_pton(AF_INET, "127.0.0.1", &four.sin_addr); inet_pton(AF_INET6, "::1", &six.sin6_addr)
    _ = family == AF_INET ? withUnsafePointer(to: &four) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(file, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) } }
        : withUnsafePointer(to: &six) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { connect(file, $0, socklen_t(MemoryLayout<sockaddr_in6>.size)) } }
    return file
}
enum Pretend {
    nonisolated(unsafe) static var all: [Process] = []
    nonisolated(unsafe) static var folders: [String] = []
    static func folder() -> String {
        let path = NSTemporaryDirectory() + "ports-\(UUID().uuidString.prefix(8))"
        try! FileManager.default.createDirectory(atPath: path, withIntermediateDirectories: true)
        folders.append(path)
        return path
    }
    static func server(_ how: String...) -> (pid: pid_t, port: UInt16, process: Process) {
        let folder = folder(), process = Process()
        process.executableURL = URL(fileURLWithPath: CommandLine.arguments[0]).absoluteURL
        process.arguments = ["--serve", "0", folder + "/port"] + how
        process.currentDirectoryURL = URL(fileURLWithPath: folder)
        try! process.run()
        all.append(process)
        var port: UInt16 = 0
        for _ in 0..<250 where port == 0 { usleep(20_000); port = (try? String(contentsOfFile: folder + "/port", encoding: .utf8)).flatMap { UInt16($0) } ?? 0 }
        return (process.processIdentifier, port, process)
    }
    static func sweep() {
        for one in all where one.isRunning { kill(one.processIdentifier, SIGKILL) }
        for one in folders { try? FileManager.default.removeItem(atPath: one) }
        (all, folders) = ([], [])
    }
}
func until(_ seconds: Double = 10, _ ready: () -> Bool) -> Bool {
    let end = Date().addingTimeInterval(seconds)
    while Date() < end { if ready() { return true }; RunLoop.main.run(until: Date().addingTimeInterval(0.02)) }
    return ready()
}

// --- what a program is

func whatTests() {
    func kind(_ path: String, _ words: String) -> String { What.kind(path: path, name: (path as NSString).lastPathComponent, words: words.split(separator: " ").map(String.init)).title }
    let node = "/opt/homebrew/bin/node"
    check(kind(node, "node /Homes/Alex/shop/node_modules/.bin/vite --port 3000") == "Vite", "by its script")
    check(kind(node, "node /Homes/Alex/shop/node_modules/vite/bin/vite.js") == "Vite", "by its package")
    check(kind(node, "next-server (v15.1.0)") == "Next.js", "one that names itself")
    check(kind(node, "node server.js") == "server.js" && kind(node, "node -r dotenv/config api.mjs") == "api.mjs", "by its file")
    check(kind(node, "node -e require('x').listen(1)") == "node", "no file at all: \(kind(node, "node -e x"))")
    check(kind("/opt/x/Python.app/Contents/MacOS/Python", "/opt/x/Python manage.py runserver") == "Django", "Django")
    check(kind("/opt/homebrew/bin/python3.12", "python -m uvicorn main:app --reload") == "Uvicorn" && kind("/usr/bin/python3", "python3 -m http.server 8000") == "Web server", "Python's")
    check(kind("/opt/homebrew/bin/postgres", "postgres -D /x") == "PostgreSQL" && kind("/opt/homebrew/bin/redis-server", "redis-server *:6379") == "Redis", "databases")
    check(kind("/opt/jdk/bin/java", "java -Dx=y -jar /x/cloud-firestore-emulator-v1.22.0.jar --port 1") == "Firebase emulators", "a jar")
    check(kind("/usr/bin/ssh", "ssh -N -L 5433:db:5432 web") == "SSH tunnel", "a tunnel")
    check(kind("/Applications/Some App.app/Contents/MacOS/Helper", "Helper") == "Some App", "an app by its name")
    check(kind(node, "node /x/elasticsearch-ui/server.js") == "server.js" && kind(node, "node server.js --mode serve") == "server.js" && kind(node, "node --token abc") == "node", "not by what is behind it")
    check(kind("/opt/jdk/bin/java", "java -Xmx1g org.elasticsearch.bootstrap.Elasticsearch") == "Elasticsearch" && kind(node, "node redis://default:hunter2@host:6379") == "node" && kind(node, "node /x/npm run vite") == "Vite", "nor by an address")
    check(kind("/opt/homebrew/bin/python3.12", "gunicorn: master [app]") == "Gunicorn" && kind(node, "node ~/x/node_modules/.bin/firebase emulators:start --only x") == "Firebase emulators", "one with a title of its own")
    check(kind(node, "node --auth-token ab12.cd34 server.js") == "server.js" && kind(node, "node --api-key Zm9v/YmFy server.js") == "server.js" && kind("/opt/homebrew/bin/ruby", "ruby -t hunter2 x.rb") == "x.rb" && kind(node, "node ghp_abcdefghijklmn") == "node", "a secret is no name")
    check(kind("/opt/homebrew/bin/kubectl", "kubectl -n prod port-forward svc/x 1:2") == "Port forward" && kind(node, "node --inspect /x/node_modules/.bin/next dev") == "Next.js", "behind another word")
    check(kind(node, "node --enable-source-maps dist/main") == "main" && kind(node, "node --trace-warnings ./bin/www") == "www" && kind("/opt/homebrew/bin/ruby", "ruby -W0 bin/rails server") == "Rails" && kind(node, "node --key ab/cd") == "node", "a script behind a switch")
    let kubectl = "/opt/homebrew/bin/kubectl", uv = "/opt/homebrew/bin/uv", ruby = "/opt/homebrew/bin/ruby"
    check(kind(kubectl, "kubectl --context arn:aws:eks:us-east-1:1:cluster/prod port-forward svc/x 80") == "Port forward" && kind(kubectl, "kubectl --context gke/prod port-forward svc/x 80") == "Port forward", "a switch's value is no name")
    check(kind(uv, "uv run -w libs/extra uvicorn main:app") == "Uvicorn" && kind(kubectl, "kubectl -s k8s/prod port-forward svc/x 80") == "Port forward" && kind(node, "node --harmony dist/main") == "main", "nor behind a short one")
    check(kind(node, "npx tsx --watch src/server") == "server" && kind(node, "npm run auth:migrate") == "auth:migrate", "behind npx")
    check(kind("/opt/homebrew/bin/bun", "bun run --watch src/server") == "server" && kind("/opt/homebrew/bin/deno", "deno run --watch src/server") == "server", "and behind run")
    check(kind(node, "node bin/run --no-color team/acme") == "run", "but a script may be called run")
    check(kind(node, "npm run auth:dev") == "auth:dev", "the name of a script: \(kind(node, "npm run auth:dev"))")
    check(kind(uv, "uv --directory services/api run uvicorn main:app") == "Uvicorn" && kind(uv, "uv run --with a/b uvicorn main:app") == "Uvicorn", "nor uv's")
    check(kind(ruby, "ruby -I app/lib server.rb") == "server.rb" && kind(node, "node -t wJal/K7MD/bPxR server.js") == "server.js" && kind(node, "node --experimental-loader ./my/loader server.js") == "server.js", "nor any other's")
    check(kind("/opt/homebrew/bin/php", "php -S 0.0.0.0:8000 -t web/public") == "php", "nor a folder: \(kind("/opt/homebrew/bin/php", "php -S 0.0.0.0:8000 -t web/public"))")
    check(What.app("/Applications/Cursor.app/Contents/Resources/app/resources/helpers/node") == nil && What.app("/Applications/Cursor.app/Contents/MacOS/Cursor") != nil && What.app("/Applications/Ollama.app/Contents/Resources/ollama") != nil, "what an app brings along isn't the app")
    let start = Date()
    for word in [String(repeating: "a", count: 20000), String(repeating: "pass", count: 5000), String(repeating: "a-", count: 9000), String(repeating: "://a:", count: 4000), String(repeating: "f0", count: 9000)] { _ = What.line(["x", word, word]) }
    check(Date().timeIntervalSince(start) < 1, "long words don't hold it up: \(Date().timeIntervalSince(start))")
    check(What.app("/opt/homebrew/Cellar/python@3.12/3.12.1/Frameworks/Python.framework/Resources/Python.app/Contents/MacOS/Python") == nil && What.app("/Applications/Xcode.app/Contents/Developer/usr/bin/x") == nil, "but tools are no apps")
    let home = "/Homes/Alex"
    check(What.project(home + "/code/shop", home: home) == "shop" && What.project(home + "/code/shop/web", home: home) == "shop / web", "a project")
    check(What.project(home + "/code/shop/platform/.local/pg", home: home) == "shop / platform", "above what is hidden")
    check(What.project(home, home: home) == nil && What.project("/opt/homebrew/var", home: home) == nil && What.project(home + "/Downloads", home: home) == nil && What.project(home + "/Library/X", home: home) == nil, "no project")
    check(What.project(home + "/Downloads/app", home: home) == "app", "never named after Downloads")
    func line(_ words: String...) -> String { What.line(words, home: home) }
    check(line("x", "--password", "hunter2", "--port", "1") == "x --password ••• --port 1", "a password: \(line("x", "--password", "hunter2"))")
    check(line("x", "--api-key=abc", "DB_PASSWORD=abc", "-p", "3") == "x --api-key=••• DB_PASSWORD=••• -p 3", "and others: \(line("x", "--api-key=abc", "DB_PASSWORD=abc"))")
    for (words, said) in [(["curl", "-H", "Authorization: Bearer abc.def"], "curl -H Authorization: •••"), (["x", "http://h/?a=1&access_token=abc&b=2"], "x http://h/?a=1&access_token=•••&b=2"),
                          (["x", "--key", "sk-abcdefghijkl"], "x --key •••"), (["x", "STRIPE_KEY=abc"], "x STRIPE_KEY=•••"), (["mysql", "-phunter2", "-P", "3306"], "mysql -p••• -P 3306"), (["curl", "-u", "me:pw", "h"], "curl -u ••• h"),
                          (["ngrok", "config", "add-authtoken", "abc"], "ngrok config add-authtoken •••"), (["x", "postgres://u:p@ss@db/x"], "x postgres://•••@db/x"), (["redis-cli", "-a", "pw", "ping"], "redis-cli -a ••• ping"),
                          (["node server --token abc --port 3"], "node server --token ••• --port 3"), (["x", "ghp_abcdefghijklmnop"], "x •••"), (["x", "-p", "8080:80", "--monkey", "tree"], "x -p 8080:80 --monkey tree"),
                          (["node", "/x/author.js", "--port", "3000", "keys/a.pem"], "node /x/author.js --port 3000 keys/a.pem"), (["x", "--pwd", "a", "MYSQL_PWD=b", "Server=x;Pwd=c;Port=1"], "x --pwd ••• MYSQL_PWD=••• Server=x;Pwd=•••;Port=1"), (["curl", "--user=bob:pw", "-ubob:pw"], "curl --user=••• -u•••"),
                          (["x", "postgres://bob:pa/ss@db/x", "https://h:80/a"], "x postgres://•••@db/x https://h:80/a"), (["x", "{\"apiKey\":\"abc\",\"port\":1}"], "x {\"apiKey\":\"•••\",\"port\":1}"), (["mongosh", "-p", "pw"], "mongosh -p •••"),
                          (["jest", "--passWithNoTests", "a.js", "--max-tokens", "40", "--tokenizer", "m/x", "--author", "Alex", "--no-auth", "--port", "3"], "jest --passWithNoTests a.js --max-tokens 40 --tokenizer m/x --author Alex --no-auth --port 3"),
                          (["x", "--auth", "--port", "3", "--authToken", "abc"], "x --auth --port 3 --authToken •••"), (["x", "--password", "-s3cr3t", "--auth", "-v"], "x --password ••• --auth -v"), (["redis-cli", "-h", "db", "-p", "6380"], "redis-cli -h db -p 6380"), (["mongod", "-p", "1"], "mongod -p 1"),
                          (["openssl", "s_server", "-passin", "pass:hunter2"], "openssl s_server -passin pass:•••"), (["x", "auth:hunter2"], "x auth:•••"), (["yarn", "auth:dev"], "yarn auth:dev"), (["mongostat", "-u", "a", "-p", "pw"], "mongostat -u a -p •••"), (["mongos", "-p", "1"], "mongos -p 1"), (["x", "--pw", "a", "--jwt", "eyJhbGciOiJIUzI1NiJ9.e30.abc", "app.jwt:app"], "x --pw ••• --jwt ••• app.jwt:app"), (["sshpass", "-p", "pw", "ssh"], "sshpass -p ••• ssh"), (["sqlcmd", "-P", "pw"], "sqlcmd -P •••"),
                          (["npm run auth:dev", "", ""], "npm run auth:dev  "), (["concurrently", "npm:auth:dev", "auth:build:watch"], "concurrently npm:auth:dev auth:build:watch"), (["curl", "-H", "auth: api 8f3kQz91LmNo"], "curl -H auth: •••"), (["x", "credentials: prod Zq81hhKp02", "auth:api 8f3k"], "x credentials: ••• auth:•••"), (["npm", "run", "auth:migrate"], "npm run auth:migrate"), (["concurrently", "auth:dev auth:build", "auth:dev --port 3000", "auth:dev\n"], "concurrently auth:dev auth:build auth:dev --port 3000 auth:dev\n"), (["x", "auth:dev  hunter2", "auth:test -S3cr3tZq81", "auth:prod admin:hunter2"], "x auth:••• auth:••• auth:•••"), (["npm run auth:e2e-2 --token ab"], "npm run auth:e2e-2 --token •••"),
                          (["yarn", "run", "token:abc123", "pass:dev"], "yarn run token:••• pass:•••"),
                          (["npm", "run", "auth:dev", "http://h?email=a@b.com"], "npm run auth:dev http://h?email=a@b.com"), (["curl", "-H", "x-api-key:abc"], "curl -H x-api-key:•••"), (["x", "https://registry.npmjs.org/@acme/x"], "x https://registry.npmjs.org/@acme/x")] {
        check(What.line(words, home: home) == said, "nothing secret: \(What.line(words, home: home))")
    }
    check(line("x", "postgres://me:pw@db/shop") == "x postgres://•••@db/shop", "in an address")
    check(line(home + "/bin/x", home + "/a") == "~/bin/x ~/a" && line("token-server", "a") == "token-server a", "the rest stays")
    check(Mac.words(Array(withUnsafeBytes(of: Int32(2)) { Array($0) }) + Array("/bin/x\0\0\0x\0two words\0SECRET=1\0".utf8)) == ["x", "two words"], "never the environment")
    check(Mac.words(Array(withUnsafeBytes(of: Int32(4)) { Array($0) }) + Array("/bin/x\0next-ser\0AWS_SECRET=1\0PATH=/x\0".utf8)) == ["next-ser"], "not even when it wrote over its words")
    check(Mac.words(Array(withUnsafeBytes(of: Int32(3)) { Array($0) }) + Array("/bin/make\0make\0PORT=1\0-v\0HOME=/x\0".utf8)) == ["make", "PORT=1", "-v"], "else all of them")
    check(Mac.words([1, 0]) == [] && Mac.words([9, 0, 0, 0, 65]) == [], "broken ones")
}

func safeTests() {
    let me = getuid()
    func one(_ path: String, pid: pid_t = 500, user: uid_t? = nil) -> Program { Program(pid: pid, parent: 1, group: pid, user: user ?? me, start: 1, path: path) }
    for path in ["/System/Library/CoreServices/ControlCenter.app/Contents/MacOS/ControlCenter", "/usr/libexec/rapportd", "/usr/sbin/cupsd", "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder", "/sbin/launchd", "/usr/bin/login"] {
        check(Safe.why(one(path), above: []) != nil && Safe.isSystem(path), "macOS's own: \(path)")
    }
    for path in ["/opt/homebrew/bin/node", "/usr/bin/ssh", "/usr/bin/ruby", "/usr/bin/nc", "/Applications/Raycast.app/Contents/MacOS/Raycast", "/Library/Developer/CommandLineTools/Library/Frameworks/Python3.framework/Versions/3.9/Resources/Python.app/Contents/MacOS/Python"] {
        check(Safe.why(one(path), above: []) == nil, "may be stopped: \(path)")
    }
    check(Safe.why(one("/opt/x", pid: 1), above: []) != nil && Safe.why(one("/opt/x", user: 0), above: []) != nil && Safe.why(one("/opt/x", user: me + 1), above: []) != nil, "nor another user's")
    check(Safe.why(one("/opt/x"), above: [500]) != nil && Safe.why(one("/Applications/Hey Mint.app/Contents/MacOS/Mint"), above: []) != nil, "nor Mint")
    check(Safe.carries("/usr/bin/ssh", ["ssh: /x/.colima/_lima/colima/ssh.sock [mux]"]) && Safe.carries("/opt/podman/bin/gvproxy", []) && Safe.carries("/opt/homebrew/bin/limactl", ["limactl", "hostagent"]) && !Safe.carries("/usr/bin/ssh", ["ssh", "-L", "1:b:2", "web"]), "what carries the ports of containers")
    check(Safe.isHost(1, "/x/.local/share/claude/versions/2.1.330") && Safe.isHost(1, "/bin/zsh") && !Safe.isHost(1, "/opt/homebrew/bin/node"), "who only starts others")
    check(Safe.why(one("/Applications/Docker.app/Contents/MacOS/com.docker.backend"), above: []) != nil && Safe.why(one(""), above: []) != nil, "nor Docker, nor what has no name")
    let all: [pid_t: Program] = [5: Program(pid: 5, parent: 4, group: 5, user: me, start: 1, path: ""), 4: Program(pid: 4, parent: 3, group: 4, user: me, start: 1, path: ""), 3: Program(pid: 3, parent: 1, group: 3, user: me, start: 1, path: "")]
    check(Safe.above(all, from: 5) == [5, 4, 3], "all above this one")
}

func macTests() {
    let mine = Mac.program(getpid())
    check(mine?.user == getuid() && mine?.parent == getppid() && abs((mine?.start ?? 0) - Date().timeIntervalSince1970) < 120, "itself: \(String(describing: mine))")
    check(Mac.programs()[getpid()]?.start == mine?.start && Mac.programs()[1] != nil, "in the list, too")
    check(Mac.words(getpid()).first == CommandLine.arguments.first && Mac.folder(getpid()) == FileManager.default.currentDirectoryPath, "its words and its folder")
    let before = Mac.use(getpid())!, end = clock() + 300_000                    // (as the processor counts it: a busy Mac takes longer)
    while clock() < end {}
    let spent = Mac.use(getpid())!.processor - before.processor
    check(spent > 0.1 && spent < 1.5 && before.memory > 1_000_000, "seconds of the processor are seconds: \(spent)")
    let new = """
    tcp6 0 0 *.51471 *.* LISTEN 0 0 131072 131072 rapportd:670 00100 00000006 0000000000710c9e 00000001 00000800 1 0 000000
    tcp4       0      0  127.0.0.1.9222         *.*                    LISTEN       0  0  131072  131072  Google Chrome:41516  00100 00000006 000000000068258c 00000000 00000800      1      0 000000
    tcp4 0 0 127.0.0.1.50 127.0.0.1.60 ESTABLISHED 0 0 1 1 x:5 0 0
    """
    let found = Mac.netstat(new)
    check(found.count == 2 && found[0].pid == 670 && found[0].door == Door(port: 51471, address: "*") && found[1].name == "Google Chrome" && found[1].door.address == "127.0.0.1", "netstat: \(found)")
    let old = Mac.netstat("tcp4       0      0  *.22                   *.*                    LISTEN      131072 131072    321      0 00000 00000006 0000000000000632 00000000 00000900      1      0 000001")
    check(old.count == 1 && old[0].pid == 321 && old[0].door.port == 22, "and macOS 14's: \(old)")
    let slow = Date(), out = Tool.run("/bin/sleep", ["9"], seconds: 0.4)
    check(Date().timeIntervalSince(slow) < 3 && out.code != 0, "a tool that hangs is ended")
}

func stopTests() {
    let one = Pretend.server("child"), scanner = Scanner()
    var all = scanner.look()
    guard let service = all.first(where: { $0.program.pid == one.pid }) else { return check(false, "its own server isn't in the list") }
    check(service.ports == [one.port] && !service.isOpen && service.why == nil && service.program.start > 1, "found: \(service.ports) \(one.port)")
    check(service.kind.group == .yours && service.use.memory > 100_000 && service.helpers == 1, "with what it started: \(service.helpers)")
    check(Mac.isTaken(one.port), "its port is taken")
    let ways: [(Int32, String)] = [(AF_INET, "0.0.0.0"), (AF_INET, "127.0.0.1"), (AF_INET6, "::"), (AF_INET6, "::1")]
    for (family, address) in ways {
        let (file, port) = listener(family, address)
        check(port > 0 && Mac.isTaken(port), "taken on \(address)")
        // a guest comes, the server closes first and is gone: free, though macOS still remembers the line
        let guest = visit(family, port), inside = accept(file, nil, nil)
        var place = sockaddr_storage(), long = socklen_t(MemoryLayout<sockaddr_storage>.size)
        withUnsafeMutablePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { _ = getsockname(file, $0, &long) } }
        check(Mac.answers([place]), "somebody answers on \(address)")
        close(inside); usleep(50_000); close(guest); close(file)
        check(!Mac.answers([place]), "and then nobody")
        check(!Mac.isTaken(port), "free again at once on \(address)")
    }
    let (lone, port) = listener(AF_INET, "127.0.0.1")
    var place = sockaddr_storage(), silent = sockaddr_storage(), long = socklen_t(MemoryLayout<sockaddr_storage>.size)
    withUnsafeMutablePointer(to: &place) { $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { _ = getsockname(lone, $0, &long) } }
    withUnsafeMutablePointer(to: &silent) { $0.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { ($0.pointee.sin_len, $0.pointee.sin_family, $0.pointee.sin_port) = (16, sa_family_t(AF_INET), port.bigEndian); inet_pton(AF_INET, "127.0.0.9", &$0.pointee.sin_addr) } }
    check(Mac.answers([silent, silent, silent, place]) && !Mac.answers([silent]), "found behind those that say nothing")
    close(lone)
    let quick = Date()
    for port in [79, 81, 1023] as [UInt16] { _ = Mac.isTaken(port) }
    check(Date().timeIntervalSince(quick) < 1.5, "the low ones don't hold it up: \(Date().timeIntervalSince(quick))")
    var first: UnsafeMutablePointer<ifaddrs>?                               // the Mac's address on the network, if it has one
    getifaddrs(&first)
    var next = first, mine: String?
    while let one = next {
        next = one.pointee.ifa_next
        guard let place = one.pointee.ifa_addr, place.pointee.sa_family == sa_family_t(AF_INET) else { continue }
        let word = place.withMemoryRebound(to: sockaddr_in.self, capacity: 1) { String(cString: inet_ntoa($0.pointee.sin_addr)) }
        if word != "127.0.0.1" { mine = word }
    }
    freeifaddrs(first)
    if let mine { let (file, port) = listener(AF_INET, mine); check(port > 0 && Mac.isTaken(port), "taken on the network only"); close(file); check(!Mac.isTaken(port), "and free") }
    // somebody else has its number now
    var other = service
    other.program.start -= 50
    check(Stopper.stop(other) == .partly(name: "mintportstests", ports: [one.port]) && one.process.isRunning, "never one that only has the same number")
    other = service
    other.program.path = "/opt/other"
    if case .refused = Stopper.stop(other) {} else { check(false, "nor one that became something else") }
    check(one.process.isRunning, "still there")
    check(Stopper.stop(service) == .gone && !one.process.isRunning, "stopped")
    check(!Mac.isTaken(one.port), "and its port is free")
    check(Stopper.stop(service) == .gone, "twice does no harm")

    let hard = Pretend.server("stubborn")
    all = scanner.look()
    let stubborn = all.first { $0.program.pid == hard.pid }!
    check(Stopper.stop(stubborn, wait: 0.6) == .stays && hard.process.isRunning, "one that doesn't want to")
    check(Stopper.stop(stubborn, force: true) == .gone && !hard.process.isRunning, "at once")

    let again = Pretend.server("again")
    _ = until(5) { scanner.look().contains { $0.ports == [again.port] } }
    let kept = scanner.look().first { $0.ports == [again.port] }!
    let how = Stopper.stop(kept)
    if case .back(_, let up) = how {
        check(up?.pid == again.pid, "who starts it again: \(String(describing: up))")
        check(Stopper.stop(keeper: up!, ports: [again.port]) == .gone && !again.process.isRunning, "that one, too")
        check(until(5) { !Mac.isTaken(again.port) }, "then it is quiet")
    } else { check(false, "it came back: \(how)") }

    // one of two that belong together stays: it says so
    let two = Pretend.server("pair")
    _ = until(5) { scanner.look().contains { $0.program.pid == two.pid && $0.ports.count == 2 } }
    if let pair = scanner.look().first(where: { $0.program.pid == two.pid }), pair.ports.count == 2 {
        let how = Stopper.stop(pair, wait: 2), rest = pair.ports.filter { $0 != two.port }
        check(how == .partly(name: "mintportstests", ports: rest), "what is left: \(how) \(rest)")
        if let left = scanner.look().first(where: { $0.ports == rest }) { check(Stopper.stop(left) == .gone, "and stopped, too") } else { check(false, "it has a line of its own now") }
    } else { check(false, "two in one line: \(scanner.look().map(\.ports))") }

    // one line for one server
    let me = getuid()
    func program(_ pid: pid_t, _ parent: pid_t, _ group: pid_t) -> Program { Program(pid: pid, parent: parent, group: group, user: me, start: 1, path: "") }
    let tree: [pid_t: Program] = [10: program(10, 1, 10), 11: program(11, 10, 10), 12: program(12, 10, 12), 13: program(13, 12, 12), 14: program(14, 11, 10)]
    check(Scanner.heads(tree, [10: [80], 11: [80], 14: [81]], isApp: { _ in false }) == [10: [10, 11, 14]], "workers go with the one that started them")
    check(Scanner.heads(tree, [10: [80], 13: [90]], isApp: { _ in false }) == [10: [10], 13: [13]], "what was started apart stays apart")
    check(Scanner.heads(tree, [10: [80], 13: [90]], isApp: { _ in false }, same: { _, _ in true }) == [10: [10, 13]], "unless it is the same project")
    check(Scanner.heads(tree, [10: [80], 11: [81]], isApp: { $0 == 10 }) == [10: [10], 11: [11]], "an app isn't what runs in it")
    check(Scanner.family(10, tree, [10: [11, 12], 12: [13], 11: [14]], [10]) == [10, 11, 14], "a family")
    check(Scanner.family(10, tree, [10: [11, 12], 12: [13], 11: [14]], [10], others: [11]) == [10], "without what has a line of its own")
    func named(_ pid: pid_t, _ name: String) -> Program { Program(pid: pid, parent: 10, group: pid, user: me, start: 1, path: "", short: name) }
    check(Scanner.family(10, [10: named(10, "postgres"), 20: named(20, "postgres"), 21: named(21, "psql")], [10: [20, 21]], [10]) == [10, 20], "PostgreSQL's workers")
    check(Stopper.nearest([14, 13], to: 13, tree) == 13 && Stopper.nearest([12, 11], to: 14, tree) == 11 && Stopper.nearest([12, 13], to: 14, tree) == nil && Stopper.nearest([12], to: 14, tree) == nil, "the right one of two copies of an app, or none")
    check(Scanner.labels("PID\tStatus\tLabel\n-\t0\tcom.x\n12\t0\tcom.apple.y\n13\t0\thomebrew.mxcl.redis\n14\t0\tapplication.z.1.2\n") == [13: "homebrew.mxcl.redis"], "services")
}
