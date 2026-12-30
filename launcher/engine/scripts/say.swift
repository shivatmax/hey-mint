import Foundation
// Send a typed command to the running engine, exactly like the command box in Settings: a file in its owner-only folder
// (Sources/JevCore/GoalBox.swift) and a notification that says "look".
let command = CommandLine.arguments.dropFirst().joined(separator: " ")
guard !command.isEmpty else { FileHandle.standardError.write(Data("usage: say.sh \"command\"\n".utf8)); exit(1) }
var buffer = [CChar](repeating: 0, count: Int(PATH_MAX))
confstr(_CS_DARWIN_USER_TEMP_DIR, &buffer, buffer.count)
let name = String(cString: buffer) + "/hey-mint-goals-\(getuid())/\(Int(Date().timeIntervalSince1970 * 1000))-say"
guard FileManager.default.createFile(atPath: name + ".part", contents: Data(command.utf8), attributes: [.posixPermissions: 0o600]),
      rename(name + ".part", name + ".txt") == 0 else {
    FileHandle.standardError.write(Data("the engine is not running\n".utf8)); exit(1)
}
DistributedNotificationCenter.default().postNotificationName(Notification.Name("local.jev-use.goal"), object: nil, userInfo: nil, deliverImmediately: true)
