import Foundation

/// Where the app keeps its things. Everything the backend needs ships inside the
/// bundle; user data lives in the standard per-user folders.
enum Paths {
    static let fm = FileManager.default

    /// ~/Library/Application Support/LuNetka: config.yaml, secrets.yaml, history.sqlite, …
    static let dataDir: URL = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("LuNetka", isDirectory: true)

    /// ~/Library/Logs/LuNetka (Console.app shows it under Log Reports).
    static let logDir: URL = fm.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("Logs/LuNetka", isDirectory: true)
    static var logFile: URL { logDir.appendingPathComponent("backend.log") }

    static let resources: URL = Bundle.main.resourceURL!
    static var python: URL { resources.appendingPathComponent("python/bin/python3") }
    static var launcher: URL { resources.appendingPathComponent("launcher.py") }
    static var appDir: URL { resources.appendingPathComponent("app", isDirectory: true) }
    static var binDir: URL { resources.appendingPathComponent("bin", isDirectory: true) }

    static var version: String {
        Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "dev"
    }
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
