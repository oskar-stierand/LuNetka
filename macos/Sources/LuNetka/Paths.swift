import Foundation

/// Where the app keeps its things. Everything the backend needs ships inside the
/// bundle; user data lives in the standard per-user folders.
enum Paths {
    static let fm = FileManager.default

    static func info(_ key: String) -> String? {
        (Bundle.main.object(forInfoDictionaryKey: key) as? String).flatMap { $0.isEmpty ? nil : $0 }
    }

    /// "LuNetka"; a test build (BUNDLE_ID/DATA_FOLDER in build.sh) has its own.
    static let dataFolder = info("LNDataFolder") ?? "LuNetka"
    static let appSupport = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]

    /// ~/Library/Application Support/LuNetka: config.yaml, secrets.yaml, history.sqlite, …
    static let dataDir: URL = appSupport.appendingPathComponent(dataFolder, isDirectory: true)

    /// Installed update packages, deliberately apart from the data ("Import Data…"
    /// moves the data folder, never the code): Application Support/<bundle id>/updates.
    static let updatesDir: URL = appSupport
        .appendingPathComponent(Bundle.main.bundleIdentifier ?? "com.lunetka.LuNetka", isDirectory: true)
        .appendingPathComponent("updates", isDirectory: true)

    /// ~/Library/Logs/LuNetka (Console.app shows it under Log Reports).
    static let logDir: URL = fm.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Logs/\(dataFolder)", isDirectory: true)
    static var logFile: URL { logDir.appendingPathComponent("backend.log") }
    static var updateLog: URL { logDir.appendingPathComponent("updates.log") }

    static let resources: URL = Bundle.main.resourceURL!
    static var python: URL { resources.appendingPathComponent("python/bin/python3") }
    static var launcher: URL { resources.appendingPathComponent("launcher.py") }
    /// The backend and frontend that ship inside the app (the fallback; updates
    /// live in `updatesDir`, see `UpdateStore`).
    static var appDir: URL { resources.appendingPathComponent("app", isDirectory: true) }
    static var binDir: URL { resources.appendingPathComponent("bin", isDirectory: true) }

    /// The version of the code inside the app ("0.9.9" or "0.9.9-dev.512+a1b2c3d").
    static var bundledVersion: String {
        info("LNVersion") ?? info("CFBundleShortVersionString") ?? "dev"
    }
    /// Its build number (git commit count): updates are ordered by it.
    static var bundledBuild: Int { Int(info("CFBundleVersion") ?? "") ?? 0 }
    /// Fingerprint of Python, the exact dependencies and the launcher; an update
    /// package for another runtime is never started.
    static var runtime: String { info("LNRuntime") ?? "" }
    static var bundledChannel: String { info("LNChannel") ?? "stable" }
}

/// "0.9.9-dev.512+a1b2c3d" → "0.9.9-dev.512" (for menus).
func shortVersion(_ v: String) -> String {
    v.split(separator: "+", maxSplits: 1).first.map(String.init) ?? v
}

/// User choices (UserDefaults of com.lunetka.LuNetka).
enum Prefs {
    static let defaults = UserDefaults.standard
    static let defaultPort = 8467

    /// Preferred port; the next free one is used when it is taken.
    static var port: Int {
        let p = defaults.integer(forKey: "port")
        return (1024...65535).contains(p) ? p : defaultPort
    }

    /// Listen on every interface (others at home can open the map), not only on this Mac.
    static var allowLAN: Bool {
        get { defaults.bool(forKey: "allowLAN") }
        set { defaults.set(newValue, forKey: "allowLAN") }
    }
}
