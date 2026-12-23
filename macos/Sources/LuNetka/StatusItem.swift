import AppKit

/// The menu-bar extra: the LuNetka mark that shows the network state at a glance
/// (a red dot when a device is offline, dimmed while the backend is not running)
/// and the app's menu for when the window is closed.
@MainActor
final class StatusItemController: NSObject, NSMenuDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private let menu = NSMenu()
    private unowned let app: AppDelegate
    private let baseIcon: NSImage
    private static let offlineShown = 5

    init(app: AppDelegate) {
        self.app = app
        let image = Bundle.main.image(forResource: "menubarTemplate") ?? NSImage(systemSymbolName: "network", accessibilityDescription: nil)!
        image.isTemplate = true
        image.size = NSSize(width: 18, height: 18)
        baseIcon = image
        super.init()
        menu.delegate = self
        menu.autoenablesItems = false
        item.menu = menu
        item.button?.image = baseIcon
        item.button?.toolTip = "LuNetka"
        update()
    }

    // MARK: icon

    func update() {
        guard let button = item.button else { return }
        let running = app.backend.state == .running
        button.appearsDisabled = !running
        if running, case .offline = app.poller.summary {
            button.image = Self.withAlertDot(baseIcon)
        } else {
            button.image = baseIcon
        }
        button.setAccessibilityLabel("LuNetka: " + statusText())
        if menu.highlightedItem == nil, menu.numberOfItems > 0 { rebuild() }
    }

    /// The mark in the menu bar's text color (it follows light/dark) with a red dot.
    private static func withAlertDot(_ base: NSImage) -> NSImage {
        let size = base.size
        let image = NSImage(size: size, flipped: false) { rect in
            base.draw(in: rect)
            NSColor.labelColor.set()
            rect.fill(using: .sourceAtop)
            let d: CGFloat = 7
            let dot = NSRect(x: rect.maxX - d, y: rect.minY, width: d, height: d)
            NSColor.systemRed.setFill()
            NSBezierPath(ovalIn: dot).fill()
            return true
        }
        image.isTemplate = false
        return image
    }

    // MARK: menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        app.refreshStatus()
        rebuild()
    }

    private func statusText() -> String {
        switch app.backend.state {
        case .stopped: return L("Map service stopped")
        case .failed: return L("Map service stopped: see the log")
        case .starting: return L("Starting…")
        case .running: break
        }
        switch app.poller.summary {
        case .unknown: return L("Starting…")
        case .notSetUp: return L("Not set up yet: open the map to start")
        case .configError: return L("The configuration has errors")
        case .allOnline(let total, let away):
            if total == 0 { return away == 0 ? L("No devices are monitored yet") : L("Not in the network: %d", away) }
            return L("All devices online (%d)", total) + awayText(away)
        case .offline(let devices, let total, let away):
            let names = devices.map(\.name)
            let shown = names.prefix(3).joined(separator: ", ") + (names.count > 3 ? "…" : "")
            return L("%d of %d devices offline: %@", names.count, total, shown) + awayText(away)
        }
    }

    private func awayText(_ away: Int) -> String {
        away == 0 ? "" : " · " + L("Not in the network: %d", away)
    }

    private func add(_ title: String, _ action: Selector?, key: String = "", target: AnyObject? = nil) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
        i.target = target ?? app
        i.isEnabled = action != nil
        menu.addItem(i)
        return i
    }

    private func rebuild() {
        menu.removeAllItems()

        // the main action first and bold, with an icon and ⌘O (works while the menu is open)
        let open = add(L("Open Map"), #selector(AppDelegate.showMap(_:)), key: "o")
        let size = NSFont.menuFont(ofSize: 0).pointSize
        open.attributedTitle = NSAttributedString(string: L("Open Map"),
                                                  attributes: [.font: NSFont.boldSystemFont(ofSize: size)])
        open.image = NSImage(systemSymbolName: "map", accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: size, weight: .semibold))

        let status = add(statusText(), #selector(AppDelegate.showMap(_:)))
        let dot: NSColor
        switch (app.backend.state, app.poller.summary) {
        case (.running, .offline): dot = .systemRed
        case (.running, .allOnline): dot = .systemGreen
        case (.running, _), (.starting, _): dot = .systemGray
        default: dot = .systemOrange
        }
        status.image = Self.dot(dot)
        // the offline devices, each opening the map with its detail
        if app.backend.state == .running, case .offline(let devices, _, _) = app.poller.summary {
            for d in devices.prefix(Self.offlineShown) {
                let i = add(d.name, #selector(AppDelegate.showDevice(_:)))
                i.representedObject = d.id
                i.indentationLevel = 1
                i.image = Self.dot(.systemRed)
                i.toolTip = L("Open on the map")
            }
            if devices.count > Self.offlineShown {
                let more = add(L("%d more…", devices.count - Self.offlineShown), #selector(AppDelegate.showDevices(_:)))
                more.indentationLevel = 1
            }
        }
        let list = add(L("Devices"), #selector(AppDelegate.showDevices(_:)), key: "d")
        list.image = NSImage(systemSymbolName: "list.bullet.rectangle", accessibilityDescription: nil)
        menu.addItem(.separator())

        let lan = add(L("Allow from Local Network"), #selector(AppDelegate.toggleLAN(_:)))
        lan.state = Prefs.allowLAN ? .on : .off
        if Prefs.allowLAN, app.backend.state == .running {
            if let ip = Net.lanAddress() {
                let address = "http://\(ip):\(app.backend.port)"
                let i = add(L("Others open: %@", address), #selector(AppDelegate.copyLANAddress(_:)))
                i.representedObject = address
                i.indentationLevel = 1
                i.toolTip = L("Click to copy the address")
            } else {
                let i = add(L("Not connected to a local network"), nil)
                i.indentationLevel = 1
            }
        }
        let login = add(L("Launch at Login"), #selector(AppDelegate.toggleLaunchAtLogin(_:)))
        login.state = LoginItem.isEnabled ? .on : (LoginItem.needsApproval ? .mixed : .off)
        menu.addItem(.separator())

        _ = add(L("Import Data…"), #selector(AppDelegate.importData(_:)))
        _ = add(L("Show Data in Finder"), #selector(AppDelegate.showData(_:)))
        _ = add(L("Password Reset Code…"), #selector(AppDelegate.showResetCode(_:)))
        _ = add(L("Show Log"), #selector(AppDelegate.showLog(_:)))
        menu.addItem(.separator())

        addUpdateItems()
        menu.addItem(.separator())
        _ = add(L("About LuNetka %@", shortVersion(app.backend.source.version)), #selector(AppDelegate.showAbout(_:)))
        _ = add(L("Quit LuNetka"), #selector(NSApplication.terminate(_:)), key: "q", target: NSApp)
    }

    private func addUpdateItems() {
        let u = app.updater
        guard Updater.enabled else {
            _ = add(L("Updates are off in this build"), nil)
            return
        }
        let check = add(u.checking ? L("Checking for updates…") : L("Check for Updates…"),
                        u.checking ? nil : #selector(AppDelegate.checkForUpdates(_:)))
        check.isEnabled = !u.checking

        // what happened last, when it is worth a line
        let line: NSMenuItem?
        switch u.status {
        case .idle: line = nil
        case .downloading(let v): line = add(L("Downloading version %@…", shortVersion(v)), nil)
        case .installing(let v): line = add(L("Starting version %@…", shortVersion(v)), nil)
        case .updated(let v): line = add(L("Updated to version %@", shortVersion(v)), nil)
        case .rolledBack(let bad, let now):
            line = add(L("Version %@ did not start: back on %@", shortVersion(bad), shortVersion(now)),
                       #selector(AppDelegate.showUpdateLog(_:)))
        case .available(let v): line = add(L("Install Version %@", shortVersion(v)), #selector(AppDelegate.installUpdate(_:)))
        case .needsApp(let v): line = add(L("Version %@ needs a new app: Download…", shortVersion(v)), #selector(AppDelegate.downloadApp(_:)))
        case .downloadingApp: line = add(L("Downloading the new app…"), nil)
        case .failed: line = add(L("The update check failed: see the log"), #selector(AppDelegate.showUpdateLog(_:)))
        }
        line?.indentationLevel = 1

        let sub = NSMenu()
        sub.autoenablesItems = false
        let version = NSMenuItem(title: L("Version %@ · %@", shortVersion(app.backend.source.version), Updater.channel.title),
                                 action: nil, keyEquivalent: "")
        version.isEnabled = false
        sub.addItem(version)
        sub.addItem(.separator())
        for c in Updater.Channel.allCases {
            let i = NSMenuItem(title: c.title, action: #selector(AppDelegate.setUpdateChannel(_:)), keyEquivalent: "")
            i.target = app
            i.representedObject = c.rawValue
            i.state = Updater.channel == c ? .on : .off
            sub.addItem(i)
        }
        sub.addItem(.separator())
        let auto = NSMenuItem(title: L("Install Updates Automatically"), action: #selector(AppDelegate.toggleAutoUpdate(_:)), keyEquivalent: "")
        auto.target = app
        auto.state = Updater.autoInstall ? .on : .off
        sub.addItem(auto)
        let log = NSMenuItem(title: L("Show Update Log"), action: #selector(AppDelegate.showUpdateLog(_:)), keyEquivalent: "")
        log.target = app
        sub.addItem(log)
        let updates = add(L("Updates"), nil)
        updates.isEnabled = true
        updates.submenu = sub
    }

    private static func dot(_ color: NSColor) -> NSImage {
        NSImage(size: NSSize(width: 10, height: 10), flipped: false) { rect in
            color.setFill()
            NSBezierPath(ovalIn: rect.insetBy(dx: 1, dy: 1)).fill()
            return true
        }
    }
}
