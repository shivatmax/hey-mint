import Foundation

/// Mint's goals for the engine: small files in a folder only this user can open (mint/tools/desktop.py, mint/core/say_box.py).
/// The notification that goes with one says only "look": any program can post it, so it carries no goal.
public struct GoalBox {
    public static let note = "local.jev-use.goal"
    static let maxBytes = 64 * 1024
    /// Older than this, Mint has given up on it: not done later, out of the blue.
    public static let maxAge: TimeInterval = 30
    let folder: String

    public init(folder: String? = nil) {
        // The user's own temporary folder from the system, not $TMPDIR (a terminal may have changed that).
        var buffer = [CChar](repeating: 0, count: Int(PATH_MAX))
        let length = confstr(_CS_DARWIN_USER_TEMP_DIR, &buffer, buffer.count)
        let temp = length > 0 && length <= buffer.count ? String(cString: buffer) : "/tmp/"
        self.folder = folder ?? temp + "/hey-mint-goals-\(getuid())"
    }

    /// A folder of this user that nobody else can open, and not a link to somewhere else.
    private func isPrivate() -> Bool {
        var info = stat()
        return lstat(folder, &info) == 0 && info.st_mode & S_IFMT == S_IFDIR && info.st_uid == getuid() && info.st_mode & 0o077 == 0
    }

    /// Tells Mint that this engine takes its goals here (one from before this listens to a notification with the goal in it).
    @discardableResult public func open() -> Bool {
        mkdir(folder, 0o700)
        guard isPrivate() else { return false }
        for name in names() where name.hasPrefix("engine-") {
            if let pid = pid_t(name.dropFirst(7)), kill(pid, 0) != 0 { unlink(folder + "/" + name) }
        }
        return FileManager.default.createFile(atPath: folder + "/engine-\(getpid())", contents: Data(), attributes: [.posixPermissions: 0o600])
    }

    public func close() { unlink(folder + "/engine-\(getpid())") }

    private func names() -> [String] { (try? FileManager.default.contentsOfDirectory(atPath: folder)) ?? [] }

    /// The goals waiting, oldest first; each is handed out once.
    public func take() -> [String] {
        guard isPrivate() else { return [] }
        return names().filter { $0.hasSuffix(".txt") && !$0.hasPrefix(".") }.sorted().compactMap { name in
            let path = folder + "/" + name
            let fd = Darwin.open(path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
            guard fd >= 0 else { return nil }
            defer { Darwin.close(fd) }
            var info = stat()
            guard fstat(fd, &info) == 0, unlink(path) == 0 else { return nil }
            guard info.st_mode & S_IFMT == S_IFREG, info.st_uid == getuid(), info.st_size > 0, info.st_size <= Self.maxBytes,
                  Date().timeIntervalSince1970 - Double(info.st_mtimespec.tv_sec) <= Self.maxAge else { return nil }
            return String(data: FileHandle(fileDescriptor: fd, closeOnDealloc: false).readDataToEndOfFile(), encoding: .utf8)
        }
    }
}
