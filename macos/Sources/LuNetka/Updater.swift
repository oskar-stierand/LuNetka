import AppKit
import CryptoKit

// Automatic updates (docs/macos-app.md, "Updates").
//
// Layer A, the everyday update: a signed package with backend/ and
// frontend/dist is installed into Application Support/<bundle id>/updates/<build>/
// and only the backend restarts; LuNetka.app itself never changes, so macOS keeps
// the Local Network permission and the login item. A new version that does not
// come up is marked bad and the previous one starts again.
//
// Layer B, the whole app: when a version needs another runtime (Python or the
// exact dependencies, see LNRuntime), the menu offers the new .dmg.

/// Where the backend's code comes from: the app itself or an installed package.
struct CodeSource: Equatable {
    let dir: URL
    let version: String
    let build: Int
    let isUpdate: Bool

    /// A package that has not yet run fine for 2 minutes (see Backend).
    var isTrial: Bool {
        isUpdate && !FileManager.default.fileExists(atPath: dir.appendingPathComponent("ok").path)
    }
}

/// What the app accepts as update information: update.json, signed with Ed25519
/// (update.json.sig), as macos/package.sh writes it.
struct UpdateManifest: Decodable, Equatable {
    struct Asset: Decodable, Equatable {
        let url: URL
        let sha256: String
        let size: Int?
    }
    let format: Int
    let channel: String
    let version: String
    let build: Int
    let runtime: String
    let package: Asset
    let app: Asset?
    let notes: String?
}

enum UpdateError: LocalizedError {
    case network(String)
    case signature
    case manifest
    case checksum
    case package(String)

    var errorDescription: String? {
        switch self {
        case .network(let detail): return L("Cannot reach the update server: %@", detail)
        case .signature: return L("The update has no valid signature")
        case .manifest: return L("The update information is damaged")
        case .checksum: return L("The download is damaged (checksum)")
        case .package(let detail): return L("The update package is not valid: %@", detail)
        }
    }
}

/// ~/Library/Logs/LuNetka/updates.log
enum UpdateLog {
    static func write(_ text: String) {
        let fm = FileManager.default
        try? fm.createDirectory(at: Paths.logDir, withIntermediateDirectories: true)
        let url = Paths.updateLog
        if let size = (try? fm.attributesOfItem(atPath: url.path)[.size]) as? Int, size > 1_000_000 {
            try? fm.removeItem(at: url)
        }
        if !fm.fileExists(atPath: url.path) { fm.createFile(atPath: url.path, contents: nil) }
        guard let h = try? FileHandle(forWritingTo: url) else { return }
        h.seekToEndOfFile()
        h.write(Data("\(ISO8601DateFormatter().string(from: Date())) \(text)\n".utf8))
        try? h.close()
    }
}

/// The installed packages. Each folder updates/<build>/ holds package.json,
/// backend/ and frontend/dist, and the markers `ok` (ran fine) or `bad` (did not
/// start: never used again; only package.json and the marker stay).
enum UpdateStore {
    struct PackageInfo: Decodable {
        let version: String
        let build: Int
        let runtime: String
    }

    static let fm = FileManager.default

    static var bundled: CodeSource {
        CodeSource(dir: Paths.appDir, version: Paths.bundledVersion, build: Paths.bundledBuild, isUpdate: false)
    }

    static func info(_ dir: URL) -> PackageInfo? {
        guard let data = try? Data(contentsOf: dir.appendingPathComponent("package.json")) else { return nil }
        return try? JSONDecoder().decode(PackageInfo.self, from: data)
    }

    static func isBad(_ dir: URL) -> Bool { fm.fileExists(atPath: dir.appendingPathComponent("bad").path) }

    private static func folders() -> [URL] {
        ((try? fm.contentsOfDirectory(at: Paths.updatesDir, includingPropertiesForKeys: nil)) ?? [])
            .filter { Int($0.lastPathComponent) != nil }
    }

    /// Installed packages that fit this app, newest first.
    static func usable() -> [CodeSource] {
        folders().compactMap { dir in
            guard !isBad(dir), let i = info(dir), i.runtime == Paths.runtime, i.build > Paths.bundledBuild,
                  fm.fileExists(atPath: dir.appendingPathComponent("backend/main.py").path),
                  fm.fileExists(atPath: dir.appendingPathComponent("frontend/dist/index.html").path)
            else { return nil }
            return CodeSource(dir: dir, version: i.version, build: i.build, isUpdate: true)
        }.sorted { $0.build > $1.build }
    }

    /// What the backend starts from: the newest usable package, else the app's own code.
    static func best() -> CodeSource { usable().first ?? bundled }

    static func badBuilds() -> Set<Int> {
        Set(folders().filter(isBad).compactMap { Int($0.lastPathComponent) })
    }

    static func markBad(_ src: CodeSource, reason: String) {
        guard src.isUpdate else { return }
        try? Data(reason.utf8).write(to: src.dir.appendingPathComponent("bad"))
        // keep only the tombstone, so the same build is not downloaded again
        try? fm.removeItem(at: src.dir.appendingPathComponent("backend"))
        try? fm.removeItem(at: src.dir.appendingPathComponent("frontend"))
        UpdateLog.write("version \(src.version) did not start (\(reason)): marked bad")
    }

    static func markOK(_ src: CodeSource) {
        guard src.isUpdate else { return }
        fm.createFile(atPath: src.dir.appendingPathComponent("ok").path, contents: nil)
        UpdateLog.write("version \(src.version) runs fine")
    }

    /// Keeps the given builds and the tombstones of newer bad builds; removes
    /// everything else (older packages, leftovers, packages the app outgrew).
    static func prune(keep: Set<Int>) {
        for url in (try? fm.contentsOfDirectory(at: Paths.updatesDir, includingPropertiesForKeys: nil)) ?? [] {
            if let build = Int(url.lastPathComponent) {
                if keep.contains(build) { continue }
                if isBad(url), build > Paths.bundledBuild { continue }
            }
            try? fm.removeItem(at: url)
        }
    }

    // MARK: install (off the main thread)

    /// Checks the download against the signed manifest, unpacks it safely,
    /// precompiles it and moves it into place as updates/<build>/.
    static func install(file: URL, manifest m: UpdateManifest, running: Int) throws {
        let fm = FileManager.default
        defer { try? fm.removeItem(at: file) }

        let data = try Data(contentsOf: file, options: .mappedIfSafe)
        if let size = m.package.size, data.count != size { throw UpdateError.checksum }
        let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
        guard digest == m.package.sha256.lowercased() else { throw UpdateError.checksum }

        // only plain files and folders under package.json, backend/, frontend/
        let names = try run("/usr/bin/tar", ["-tzf", file.path]).split(separator: "\n").map(String.init)
        let long = try run("/usr/bin/tar", ["-tvzf", file.path]).split(separator: "\n")
        guard !names.isEmpty, names.count == long.count else { throw UpdateError.package("listing") }
        for line in long where !(line.hasPrefix("-") || line.hasPrefix("d")) {
            throw UpdateError.package("not a plain file: \(line.suffix(80))")
        }
        for raw in names {
            let name = raw.hasPrefix("./") ? String(raw.dropFirst(2)) : raw
            let parts = name.split(separator: "/")
            guard !name.hasPrefix("/"), !parts.contains(".."), let top = parts.first,
                  ["package.json", "backend", "frontend"].contains(String(top))
            else { throw UpdateError.package("unexpected path: \(raw)") }
        }

        try fm.createDirectory(at: Paths.updatesDir, withIntermediateDirectories: true)
        let staging = Paths.updatesDir.appendingPathComponent(".staging-\(m.build)", isDirectory: true)
        try? fm.removeItem(at: staging)
        try fm.createDirectory(at: staging, withIntermediateDirectories: true)
        do {
            _ = try run("/usr/bin/tar", ["-xzf", file.path, "-C", staging.path, "--no-same-owner"])
            if let e = fm.enumerator(at: staging, includingPropertiesForKeys: [.isSymbolicLinkKey]) {
                for case let url as URL in e where (try? url.resourceValues(forKeys: [.isSymbolicLinkKey]))?.isSymbolicLink == true {
                    throw UpdateError.package("link: \(url.lastPathComponent)")
                }
            }
            guard let info = info(staging), info.build == m.build, info.runtime == m.runtime, info.version == m.version
            else { throw UpdateError.package("package.json does not match update.json") }
            guard fm.fileExists(atPath: staging.appendingPathComponent("backend/main.py").path),
                  fm.fileExists(atPath: staging.appendingPathComponent("frontend/dist/index.html").path)
            else { throw UpdateError.package("backend or frontend missing") }
            // .pyc next to the code (the app starts Python with -B: it never writes them itself)
            _ = try run(Paths.python.path, ["-I", "-m", "compileall", "-q", "-j", "0",
                                            "--invalidation-mode", "unchecked-hash",
                                            staging.appendingPathComponent("backend").path])
            let dest = Paths.updatesDir.appendingPathComponent(String(m.build), isDirectory: true)
            try? fm.removeItem(at: dest)
            try fm.moveItem(at: staging, to: dest)
        } catch {
            try? fm.removeItem(at: staging)
            throw error
        }
        prune(keep: [m.build, running])
    }

    /// Runs a tool and returns its output; throws on a non-zero exit.
    @discardableResult
    static func run(_ tool: String, _ args: [String]) throws -> String {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: tool)
        p.arguments = args
        p.environment = ["PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"]
        let out = Pipe()
        p.standardOutput = out
        p.standardError = out
        p.standardInput = FileHandle.nullDevice
        try p.run()
        let data = out.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        let text = String(decoding: data, as: UTF8.self)
        guard p.terminationStatus == 0 else {
            throw UpdateError.package("\(URL(fileURLWithPath: tool).lastPathComponent) failed: \(text.suffix(200))")
        }
        return text
    }
}

/// Checks for, downloads and installs updates; the menu shows `status`.
@MainActor
final class Updater {
    enum Channel: String, CaseIterable {
        case stable, dev
        var title: String { self == .stable ? L("Stable") : L("Development") }
        var interval: TimeInterval { self == .stable ? 6 * 3600 : 30 * 60 }
    }

    enum Status: Equatable {
        case idle
        case downloading(String)
        case installing(String)
        case updated(String)
        case rolledBack(bad: String, now: String)
        case available(String)
        case needsApp(String)
        case downloadingApp
        case failed
    }

    private(set) var status: Status = .idle { didSet { onChange?() } }
    private(set) var checking = false { didSet { onChange?() } }
    var onChange: (() -> Void)?

    private unowned let backend: Backend
    private var latest: UpdateManifest?
    private var lastCheck: Date?
    private var timer: Timer?
    private var busy = false
    /// Automatic checks that failed in a row (offline, a release being uploaded):
    /// the menu shows a failure only from the third on.
    private var failedChecks = 0

    private static let defaults = UserDefaults.standard

    static var channel: Channel {
        get {
            Channel(rawValue: defaults.string(forKey: "updateChannel") ?? "")
                ?? Channel(rawValue: Paths.bundledChannel) ?? .stable
        }
        set { defaults.set(newValue.rawValue, forKey: "updateChannel") }
    }

    static var autoInstall: Bool {
        get { defaults.object(forKey: "autoUpdate") as? Bool ?? true }
        set { defaults.set(newValue, forKey: "autoUpdate") }
    }

    /// The public key this app trusts (Info.plist LNUpdateKey); none = updates off.
    static let publicKey: Curve25519.Signing.PublicKey? = {
        guard let b64 = Paths.info("LNUpdateKey"), let raw = Data(base64Encoded: b64) else { return nil }
        return try? Curve25519.Signing.PublicKey(rawRepresentation: raw)
    }()

    static var enabled: Bool { publicKey != nil }

    private static let session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.urlCache = nil
        c.timeoutIntervalForRequest = 30
        c.timeoutIntervalForResource = 600
        c.httpAdditionalHeaders = ["User-Agent": "LuNetka-macOS/\(Paths.bundledVersion)"]
        return URLSession(configuration: c)
    }()

    init(backend: Backend) {
        self.backend = backend
    }

    // MARK: schedule

    func start() {
        guard Self.enabled else {
            UpdateLog.write("no update key in this build: updates are off")
            return
        }
        UpdateStore.prune(keep: Set(UpdateStore.usable().prefix(2).map(\.build)))
        timer = Timer.scheduledTimer(withTimeInterval: 15 * 60, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.checkIfDue() }
        }
        NSWorkspace.shared.notificationCenter.addObserver(
            forName: NSWorkspace.didWakeNotification, object: nil, queue: .main
        ) { [weak self] _ in
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 20_000_000_000)  // let the network come back
                self?.checkIfDue(force: true)
            }
        }
        Task {
            try? await Task.sleep(nanoseconds: 10_000_000_000)
            checkIfDue(force: true)
        }
    }

    private func checkIfDue(force: Bool = false) {
        if force || lastCheck.map({ Date().timeIntervalSince($0) >= Self.channel.interval }) ?? true {
            check(manual: false)
        }
    }

    func setChannel(_ c: Channel) {
        guard c != Self.channel else { return }
        Self.channel = c
        UpdateLog.write("channel: \(c.rawValue)")
        status = .idle
        check(manual: false)
    }

    // MARK: check

    func check(manual: Bool) {
        guard Self.enabled else {
            if manual { alert(L("Updates are off in this build"), nil) }
            return
        }
        guard !busy else { return }
        busy = true
        checking = true
        lastCheck = Date()
        Task {
            defer { busy = false; checking = false }
            do {
                let m = try await fetchManifest()
                latest = m
                failedChecks = 0
                if status == .failed { status = .idle }
                let have = UpdateStore.best()
                if m.build <= have.build {
                    UpdateLog.write("\(Self.channel.rawValue): up to date (\(have.version); newest \(m.version))")
                    if case .available = status { status = .idle }
                    if case .needsApp = status { status = .idle }
                    if manual {
                        alert(L("LuNetka is up to date"),
                              L("Version %@ · %@", shortVersion(have.version), Self.channel.title))
                    }
                    return
                }
                if UpdateStore.badBuilds().contains(m.build) {
                    UpdateLog.write("\(m.version) did not start before: skipped")
                    if manual {
                        alert(L("LuNetka is up to date"),
                              L("Version %@ · %@", shortVersion(have.version), Self.channel.title))
                    }
                    return
                }
                if m.runtime != Paths.runtime {
                    UpdateLog.write("\(m.version) needs another runtime (\(m.runtime), this app \(Paths.runtime))")
                    status = .needsApp(m.version)
                    if manual { askDownloadApp() }
                    return
                }
                if Self.autoInstall || manual {
                    try await install(m)
                } else {
                    UpdateLog.write("\(m.version) is available (automatic install is off)")
                    status = .available(m.version)
                }
            } catch {
                UpdateLog.write("update failed: \(String(describing: error))")
                failedChecks += 1
                if manual || failedChecks >= 3 { status = .failed }
                if manual { alert(L("The update failed"), error.localizedDescription) }
            }
        }
    }

    /// update.json and update.json.sig from the channel's URL, checked against the key.
    private func fetchManifest() async throws -> UpdateManifest {
        let key = Paths.info(Self.channel == .stable ? "LNUpdateURLStable" : "LNUpdateURLDev")
        guard let key, let url = URL(string: key), let sigURL = URL(string: key + ".sig") else {
            throw UpdateError.manifest
        }
        let body = try await fetch(url)
        let sigText = String(decoding: try await fetch(sigURL), as: UTF8.self)
        guard let sig = Data(base64Encoded: sigText.trimmingCharacters(in: .whitespacesAndNewlines)),
              let pub = Self.publicKey, pub.isValidSignature(sig, for: body)
        else { throw UpdateError.signature }
        guard let m = try? JSONDecoder().decode(UpdateManifest.self, from: body),
              m.format == 1, m.channel == Self.channel.rawValue
        else { throw UpdateError.manifest }
        return m
    }

    private func fetch(_ url: URL) async throws -> Data {
        do {
            let (data, resp) = try await Self.session.data(from: url)
            guard (resp as? HTTPURLResponse)?.statusCode == 200 else {
                throw UpdateError.network("HTTP \((resp as? HTTPURLResponse)?.statusCode ?? 0)")
            }
            return data
        } catch let e as UpdateError {
            throw e
        } catch {
            throw UpdateError.network(error.localizedDescription)
        }
    }

    private func download(_ url: URL) async throws -> URL {
        do {
            let (tmp, resp) = try await Self.session.download(from: url)
            guard (resp as? HTTPURLResponse)?.statusCode == 200 else {
                try? FileManager.default.removeItem(at: tmp)
                throw UpdateError.network("HTTP \((resp as? HTTPURLResponse)?.statusCode ?? 0)")
            }
            let dest = FileManager.default.temporaryDirectory.appendingPathComponent("lunetka-\(UUID().uuidString)")
            try FileManager.default.moveItem(at: tmp, to: dest)
            return dest
        } catch let e as UpdateError {
            throw e
        } catch {
            throw UpdateError.network(error.localizedDescription)
        }
    }

    // MARK: install

    private func install(_ m: UpdateManifest) async throws {
        UpdateLog.write("downloading \(m.version) from \(m.package.url.absoluteString)")
        status = .downloading(m.version)
        let file = try await download(m.package.url)
        let running = backend.source.build
        try await Task.detached { try UpdateStore.install(file: file, manifest: m, running: running) }.value
        UpdateLog.write("installed \(m.version): restarting the backend")
        status = .installing(m.version)
        backend.restart()
    }

    func installAvailable() {
        guard let m = latest, !busy else { return }
        busy = true
        Task {
            defer { busy = false }
            do {
                try await install(m)
            } catch {
                UpdateLog.write("update failed: \(String(describing: error))")
                status = .failed
                alert(L("The update failed"), error.localizedDescription)
            }
        }
    }

    /// Called by the backend once a new version ran fine / did not start.
    func trialPassed(_ src: CodeSource) {
        status = .updated(src.version)
    }

    func trialFailed(_ src: CodeSource, now: CodeSource) {
        status = .rolledBack(bad: src.version, now: now.version)
    }

    // MARK: layer B: the whole app

    private func askDownloadApp() {
        guard case .needsApp(let version) = status else { return }
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = L("A new version needs a new app")
        a.informativeText = L("Version %@ uses a different Python or different libraries, so it comes as a whole new app. Download it now?", shortVersion(version))
        a.addButton(withTitle: L("Download"))
        a.addButton(withTitle: L("Cancel"))
        if a.runModal() == .alertFirstButtonReturn { downloadApp() }
    }

    func downloadApp() {
        guard let m = latest, let asset = m.app else {
            NSWorkspace.shared.open(URL(string: "https://lunetka.com/")!)
            return
        }
        guard !busy else { return }
        busy = true
        let previous = status
        status = .downloadingApp
        Task {
            defer { busy = false }
            do {
                let file = try await download(asset.url)
                let dmg: URL = try await Task.detached {
                    let fm = FileManager.default
                    defer { try? fm.removeItem(at: file) }
                    let data = try Data(contentsOf: file, options: .mappedIfSafe)
                    let digest = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                    guard digest == asset.sha256.lowercased() else { throw UpdateError.checksum }
                    let downloads = fm.urls(for: .downloadsDirectory, in: .userDomainMask)[0]
                    var dest = downloads.appendingPathComponent("LuNetka-\(shortVersion(m.version)).dmg")
                    var n = 2
                    while fm.fileExists(atPath: dest.path) {
                        dest = downloads.appendingPathComponent("LuNetka-\(shortVersion(m.version))-\(n).dmg")
                        n += 1
                    }
                    try fm.copyItem(at: file, to: dest)
                    return dest
                }.value
                UpdateLog.write("downloaded the app \(m.version) to \(dmg.path)")
                status = previous
                NSWorkspace.shared.open(dmg)
                alert(L("The new app is in Downloads"),
                      L("Quit LuNetka, drag the LuNetka app from the opened disk image to Applications (replace the old one) and start it again. The data stays."))
            } catch {
                UpdateLog.write("app download failed: \(String(describing: error))")
                status = previous
                alert(L("The update failed"), error.localizedDescription)
            }
        }
    }

    private func alert(_ title: String, _ text: String?) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = title
        if let text { a.informativeText = text }
        a.runModal()
    }
}
