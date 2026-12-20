import Foundation

/// Starts, watches and stops the bundled Python backend (uvicorn running
/// backend.main:app through Resources/launcher.py).
///
/// - The process gets a fixed environment: DATA_DIR in Application Support and a
///   PATH of the app's own bin/ plus the system folders only, so it never
///   depends on what happens to be installed on this Mac.
/// - launcher.py exits by itself when this app disappears (crash, force quit),
///   so no orphaned backend stays behind.
/// - A crash is restarted with back-off; after `maxFailures` in a row it stops.
@MainActor
final class Backend {
    enum State: Equatable {
        case stopped
        case starting
        case running
        case failed
    }

    private(set) var state: State = .stopped { didSet { if state != oldValue { onChange?() } } }
    private(set) var port: Int = Prefs.defaultPort
    private(set) var host: String = "127.0.0.1"
    var onChange: (() -> Void)?

    /// What the map window and the status poller talk to (always loopback).
    var baseURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    private var process: Process?
    private var log: FileHandle?
    private var stopping = false
    private var failures = 0
    private var startedAt = Date()
    private var healthTask: Task<Void, Never>?
    private var restartTask: Task<Void, Never>?
    private static let maxFailures = 5
    private static let backoff: [Double] = [1, 2, 5, 10, 10]

    // MARK: start

    func start() {
        guard process == nil else { return }
        restartTask?.cancel()
        stopping = false
        host = Prefs.allowLAN ? "0.0.0.0" : "127.0.0.1"
        port = Net.pickPort(preferred: Prefs.port)
        state = .starting

        do {
            try FileManager.default.createDirectory(at: Paths.dataDir, withIntermediateDirectories: true)
            try FileManager.default.createDirectory(at: Paths.logDir, withIntermediateDirectories: true)
            log = try openLog()
        } catch {
            NSLog("LuNetka: cannot prepare folders: \(error)")
            state = .failed
            return
        }

        let p = Process()
        p.executableURL = Paths.python
        // -I: isolated (no user site-packages, no PYTHON* variables); -B: never write .pyc into the bundle
        p.arguments = ["-I", "-B", Paths.launcher.path, "serve"]
        p.currentDirectoryURL = Paths.appDir
        p.environment = environment()
        p.standardInput = FileHandle.nullDevice
        p.standardOutput = log
        p.standardError = log
        p.terminationHandler = { [weak self] proc in
            let code = proc.terminationStatus
            Task { @MainActor in self?.terminated(proc, code: code) }
        }
        writeLog("--- LuNetka \(Paths.version): starting backend on \(host):\(port)\n")
        do {
            try p.run()
        } catch {
            writeLog("cannot start: \(error)\n")
            state = .failed
            return
        }
        process = p
        startedAt = Date()
        waitUntilHealthy(p)
    }

    private func environment() -> [String: String] {
        let inherited = ProcessInfo.processInfo.environment
        var env: [String: String] = [
            "DATA_DIR": Paths.dataDir.path,
            "CONFIG_PATH": Paths.dataDir.appendingPathComponent("config.yaml").path,
            "LUNETKA_HOST": host,
            "LUNETKA_PORT": String(port),
            "LUNETKA_VERSION": Paths.version,
            "PATH": "\(Paths.binDir.path):/usr/bin:/bin:/usr/sbin:/sbin",
            "LANG": "en_US.UTF-8",
            "PYTHONUNBUFFERED": "1",
        ]
        for key in ["HOME", "USER", "LOGNAME", "TMPDIR"] {
            if let v = inherited[key] { env[key] = v }
        }
        return env
    }

    private func waitUntilHealthy(_ p: Process) {
        healthTask?.cancel()
        let url = baseURL.appendingPathComponent("api/healthz")
        healthTask = Task { [weak self] in
            let deadline = Date().addingTimeInterval(60)
            while !Task.isCancelled, Date() < deadline {
                guard let self, self.process === p else { return }
                // 200 or 503 (polling stuck) both mean the server answers
                if let code = await Self.httpStatus(url), code == 200 || code == 503 {
                    self.state = .running
                    return
                }
                try? await Task.sleep(nanoseconds: 300_000_000)
            }
            guard let self, self.process === p, !Task.isCancelled else { return }
            self.writeLog("backend did not answer /api/healthz in time\n")
            p.terminate()
        }
    }

    nonisolated static func httpStatus(_ url: URL) async -> Int? {
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 2)
        req.httpMethod = "GET"
        guard let (_, resp) = try? await LocalHTTP.session.data(for: req) else { return nil }
        return (resp as? HTTPURLResponse)?.statusCode
    }

    // MARK: exit and restart

    private func terminated(_ p: Process, code: Int32) {
        guard process === p else { return }
        process = nil
        healthTask?.cancel()
        writeLog("--- backend exited with status \(code)\n")
        try? log?.close()
        log = nil
        if stopping {
            state = .stopped
            stopWaiters.forEach { $0() }
            stopWaiters.removeAll()
            return
        }
        if Date().timeIntervalSince(startedAt) > 120 { failures = 0 }  // it ran fine for a while
        failures += 1
        if failures >= Self.maxFailures {
            state = .failed
            return
        }
        state = .starting
        let delay = Self.backoff[min(failures - 1, Self.backoff.count - 1)]
        restartTask = Task { [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            guard !Task.isCancelled else { return }
            self?.start()
        }
    }

    private var stopWaiters: [() -> Void] = []

    /// SIGTERM, then SIGKILL after 5 s. `done` runs once the process is gone.
    func stop(_ done: (() -> Void)? = nil) {
        restartTask?.cancel()
        healthTask?.cancel()
        guard let p = process, p.isRunning else {
            process = nil
            state = .stopped
            done?()
            return
        }
        stopping = true
        if let done { stopWaiters.append(done) }
        p.terminate()
        let pid = p.processIdentifier
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            guard let self, self.process === p, p.isRunning else { return }
            self.writeLog("backend did not stop in 5 s: killing it\n")
            kill(pid, SIGKILL)
        }
    }

    /// Stop and wait right here (for quitting: while the app terminates, async
    /// callbacks are not delivered). SIGTERM, then SIGKILL after `timeout` s.
    func stopAndWait(timeout: TimeInterval = 5) {
        restartTask?.cancel()
        healthTask?.cancel()
        guard let p = process, p.isRunning else {
            process = nil
            state = .stopped
            return
        }
        stopping = true
        p.terminate()
        let deadline = Date().addingTimeInterval(timeout)
        while p.isRunning && Date() < deadline { usleep(50_000) }
        if p.isRunning {
            writeLog("backend did not stop in \(Int(timeout)) s: killing it\n")
            kill(p.processIdentifier, SIGKILL)
            p.waitUntilExit()
        }
        writeLog("--- backend stopped (quit)\n")
        process = nil
        try? log?.close()
        log = nil
        state = .stopped
    }

    func restart() {
        failures = 0
        stop { [weak self] in self?.start() }
    }

    /// "Try again" after the backend gave up.
    func retry() {
        failures = 0
        start()
    }

    // MARK: log

    private func openLog() throws -> FileHandle {
        let url = Paths.logFile
        let fm = FileManager.default
        if let size = (try? fm.attributesOfItem(atPath: url.path)[.size]) as? Int, size > 5_000_000 {
            let old = url.appendingPathExtension("1")
            try? fm.removeItem(at: old)
            try? fm.moveItem(at: url, to: old)
        }
        if !fm.fileExists(atPath: url.path) {
            fm.createFile(atPath: url.path, contents: nil)
        }
        let h = try FileHandle(forWritingTo: url)
        h.seekToEndOfFile()
        return h
    }

    private func writeLog(_ text: String) {
        let stamp = ISO8601DateFormatter().string(from: Date())
        log?.write(Data("\(stamp) \(text)".utf8))
    }
}
