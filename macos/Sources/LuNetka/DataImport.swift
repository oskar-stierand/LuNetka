import Foundation

/// Import of an existing LuNetka data folder (data/ of a Docker, TrueNAS or
/// source install) into Application Support.
///
/// The current content is first moved to `backup-<date>/` inside the data
/// folder, never deleted. history.sqlite is copied with SQLite's backup API
/// (through the bundled Python), so a database that is still open elsewhere
/// copies consistently. The backend must be stopped while this runs.
enum DataImport {
    static let files = ["config.yaml", "secrets.yaml", "auth.yaml", "links.json", "ports.json", "summaries.json"]
    static let privateFiles: Set<String> = ["secrets.yaml", "auth.yaml"]

    enum Failure: LocalizedError {
        case noConfig
        case sameFolder
        case history(String)

        var errorDescription: String? {
            switch self {
            case .noConfig: return L("The folder has no config.yaml. Choose the data folder of LuNetka.")
            case .sameFolder: return L("This is the folder LuNetka already uses.")
            case .history(let detail): return L("The history could not be copied: %@", detail)
            }
        }
    }

    static func check(_ source: URL) throws {
        let src = source.standardizedFileURL.resolvingSymlinksInPath()
        let dst = Paths.dataDir.standardizedFileURL.resolvingSymlinksInPath()
        if src.path == dst.path || src.path.hasPrefix(dst.path + "/") { throw Failure.sameFolder }
        guard FileManager.default.fileExists(atPath: source.appendingPathComponent("config.yaml").path) else {
            throw Failure.noConfig
        }
    }

    /// Returns the backup folder the previous data went to (nil when there was none).
    static func run(from source: URL) throws -> URL? {
        try check(source)
        let fm = FileManager.default
        let data = Paths.dataDir
        try fm.createDirectory(at: data, withIntermediateDirectories: true)

        // 1. move what is there now into backup-<date>/
        let existing = try fm.contentsOfDirectory(atPath: data.path).filter { !$0.hasPrefix("backup-") && $0 != ".DS_Store" }
        var backup: URL?
        if !existing.isEmpty {
            let f = DateFormatter()
            f.dateFormat = "yyyyMMdd-HHmmss"
            f.locale = Locale(identifier: "en_US_POSIX")
            let dir = data.appendingPathComponent("backup-\(f.string(from: Date()))", isDirectory: true)
            try fm.createDirectory(at: dir, withIntermediateDirectories: true)
            for name in existing {
                try fm.moveItem(at: data.appendingPathComponent(name), to: dir.appendingPathComponent(name))
            }
            backup = dir
        }

        // 2. copy the plain files
        for name in files {
            let from = source.appendingPathComponent(name)
            guard fm.fileExists(atPath: from.path) else { continue }
            let to = data.appendingPathComponent(name)
            try fm.copyItem(at: from, to: to)
            if privateFiles.contains(name) {
                try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: to.path)
            }
        }

        // 3. the history database, consistently
        let history = source.appendingPathComponent("history.sqlite")
        if fm.fileExists(atPath: history.path) {
            let p = Process()
            p.executableURL = Paths.python
            p.arguments = ["-I", "-B", Paths.launcher.path, "copy-sqlite", history.path,
                           data.appendingPathComponent("history.sqlite").path]
            let err = Pipe()
            p.standardError = err
            p.standardOutput = FileHandle.nullDevice
            try p.run()
            p.waitUntilExit()
            if p.terminationStatus != 0 {
                let text = String(data: err.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
                throw Failure.history(String(text.suffix(200)).trimmingCharacters(in: .whitespacesAndNewlines))
            }
        }
        return backup
    }
}
