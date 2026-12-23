import Foundation

/// The network state at a glance for the menu-bar extra: reads the public
/// /api/config and /api/status of the backend every 15 s.
@MainActor
final class StatusPoller {
    enum Summary: Equatable {
        case unknown                       // no answer yet
        case notSetUp                      // the setup wizard has not been finished
        case configError                   // config.yaml has errors (the map shows them)
        // `away`: devices that left the network (backend/absence.py), not counted in `total`
        case allOnline(total: Int, away: Int)  // no monitored device is down
        case offline(devices: [Device], total: Int, away: Int)
    }

    /// An offline device: its id (for the map's #/?node=<id> link) and name.
    struct Device: Equatable {
        let id: String
        let name: String
    }

    private(set) var summary: Summary = .unknown { didSet { if summary != oldValue { onChange?() } } }
    var onChange: (() -> Void)?

    private var task: Task<Void, Never>?
    private static let interval: UInt64 = 15_000_000_000

    func start(base: URL) {
        stop()
        task = Task { [weak self] in
            while !Task.isCancelled {
                if let s = await Self.fetch(base) { self?.summary = s }
                try? await Task.sleep(nanoseconds: Self.interval)
            }
        }
    }

    func stop() {
        task?.cancel()
        task = nil
        summary = .unknown
    }

    /// Refresh right away (e.g. when the menu opens).
    func refresh(base: URL) {
        Task { [weak self] in
            if let s = await Self.fetch(base) { self?.summary = s }
        }
    }

    nonisolated private static func json(_ url: URL) async -> Any? {
        let req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 5)
        guard let (data, resp) = try? await LocalHTTP.session.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200 else { return nil }
        return try? JSONSerialization.jsonObject(with: data)
    }

    nonisolated private static func fetch(_ base: URL) async -> Summary? {
        guard let cfg = await json(base.appendingPathComponent("api/config")) as? [String: Any] else { return nil }
        switch cfg["state"] as? String {
        case "setup": return .notSetUp
        case "error": return .configError
        default: break
        }
        let status = await json(base.appendingPathComponent("api/status")) as? [String: Any] ?? [:]
        let nodes = (cfg["config"] as? [String: Any])?["nodes"] as? [[String: Any]] ?? []
        var total = 0
        var away = 0
        var down: [Device] = []
        for n in nodes where n["monitor"] != nil {
            let id = n["id"] as? String ?? ""
            let st = status[id] as? [String: Any]
            if ["absent", "absent_long"].contains(st?["reason"] as? String ?? "") {
                away += 1
                continue
            }
            total += 1
            guard st?["state"] as? String == "down" else { continue }
            down.append(Device(id: id, name: n["name"] as? String ?? id))
        }
        return down.isEmpty ? .allOnline(total: total, away: away) : .offline(devices: down, total: total, away: away)
    }
}
