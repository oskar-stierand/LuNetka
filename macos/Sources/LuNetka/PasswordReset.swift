import AppKit

/// "Password Reset Code…" in the menu-bar menu: the one-time code for a forgotten
/// admin password, shown right here instead of in a file.
///
/// The backend writes a reset code only to its log and to
/// DATA_DIR/password-reset-code.txt, never to the browser: whoever can read the
/// server's data runs the server. The Mac app is that server and the data folder is
/// the user's own, so the app reads the file and shows the code. A valid code in the
/// file is shown again; otherwise the app asks the backend for a new one (the same
/// POST /api/password-reset the login page uses). The code is then entered on the
/// map's "Forgot password?" page with a new password.
@MainActor
enum PasswordReset {
    static let fileName = "password-reset-code.txt"

    struct Code {
        let code: String
        let until: Date
    }

    enum Failure: Error {
        case notRunning       // the backend is not up
        case refused(Int)     // the backend said no (403 in a read-only demo, 409 with no password yet, 429)
        case noFile           // asked, but no code in the file
    }

    /// The code in the data folder, if it is still valid.
    static func current(now: Date = Date()) -> Code? {
        let url = Paths.dataDir.appendingPathComponent(fileName)
        guard let text = try? String(contentsOf: url, encoding: .utf8) else { return nil }
        return parse(text, now: now)
    }

    /// "LuNetka password reset code: ABCD-EFGH" and "Valid until 2026-12-21 10:15"
    /// from the notice the backend writes (`reset_notice` in backend/main.py).
    static func parse(_ text: String, now: Date = Date()) -> Code? {
        func after(_ prefix: String) -> String? {
            guard let line = text.split(separator: "\n").first(where: { $0.hasPrefix(prefix) }) else { return nil }
            return line.dropFirst(prefix.count).trimmingCharacters(in: .whitespaces)
        }
        guard let code = after("LuNetka password reset code:")?.split(separator: " ").first.map(String.init),
              let rest = after("Valid until") else { return nil }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm"
        guard let until = f.date(from: String(rest.prefix(16))) else { return nil }
        // the file says the minute; the code lives until the end of it at most
        let end = until.addingTimeInterval(59)
        return end > now ? Code(code: code, until: until) : nil
    }

    /// A valid code: the one in the file, or a new one from the backend.
    static func obtain(base: URL) async throws -> Code {
        if let c = current() { return c }
        var req = URLRequest(url: base.appendingPathComponent("api/password-reset"), timeoutInterval: 10)
        req.httpMethod = "POST"
        req.setValue("1", forHTTPHeaderField: "X-LuNetka")       // the backend's CSRF header
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = Data("{}".utf8)
        let resp: URLResponse
        do {
            (_, resp) = try await LocalHTTP.session.data(for: req)
        } catch {
            throw Failure.notRunning
        }
        let status = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200 else { throw Failure.refused(status) }
        guard let c = current() else { throw Failure.noFile }
        return c
    }

    /// The code in an alert: Copy, Open Sign-in Page (its "Forgot password?" takes the code), Close.
    static func show(_ c: Code, openMap: () -> Void) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.messageText = L("Password Reset Code")
        let time = DateFormatter.localizedString(from: c.until, dateStyle: .none, timeStyle: .short)
        a.informativeText = L("Valid until %@, once. On the map's sign-in page choose “Forgot password?” and enter this code with a new password. The map and its settings stay as they are.", time)
        let field = NSTextField(labelWithString: c.code)
        field.font = .monospacedSystemFont(ofSize: 28, weight: .semibold)
        field.isSelectable = true
        field.alignment = .center
        field.frame = NSRect(x: 0, y: 0, width: 300, height: 40)
        a.accessoryView = field
        a.addButton(withTitle: L("Copy Code"))
        a.addButton(withTitle: L("Open Sign-in Page"))
        a.addButton(withTitle: L("Close"))
        switch a.runModal() {
        case .alertFirstButtonReturn:
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(c.code, forType: .string)
        case .alertSecondButtonReturn:
            openMap()
        default:
            break
        }
    }

    static func showFailure(_ error: Error) {
        NSApp.activate(ignoringOtherApps: true)
        let a = NSAlert()
        a.alertStyle = .warning
        a.messageText = L("No reset code")
        switch error as? Failure {
        case .notRunning?:
            a.informativeText = L("The map service is not running. Start it (or see the log) and try again.")
        case .refused(let status)? where status == 429:
            a.informativeText = L("Too many attempts. Wait a minute and try again.")
        case .refused(let status)? where status == 409:
            a.informativeText = L("No password is set yet: open the map to create one.")
        case .refused(let status)? where status == 403:
            a.informativeText = L("The demo is read-only: it has no password to reset.")
        default:
            a.informativeText = L("LuNetka could not create a code. The log may say why.")
        }
        a.runModal()
    }
}
