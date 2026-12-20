import AppKit

/// Ties the pieces together: the backend process, the map window, the menu-bar
/// extra and the app menus.
///
/// Lifecycle (like Tailscale): closing the window does not quit LuNetka. The
/// network stays monitored, the menu-bar extra stays, and the Dock icon goes
/// away with the window. ⌘Q / "Quit LuNetka" stops the backend and quits.
@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuItemValidation {
    let backend = Backend()
    let poller = StatusPoller()
    lazy var updater = Updater(backend: backend)
    private var statusItem: StatusItemController!
    private var map: MapWindowController?
    private var atLogin = false
    private var quitting = false
    private var sigterm: DispatchSourceSignal?

    func applicationWillFinishLaunching(_ notification: Notification) {
        atLogin = LoginItem.launchedAtLogin()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.mainMenu = MainMenu.build()
        statusItem = StatusItemController(app: self)
        backend.onChange = { [weak self] in self?.backendChanged() }
        poller.onChange = { [weak self] in self?.statusItem.update() }
        updater.onChange = { [weak self] in self?.statusItem.update() }
        backend.onTrialPassed = { [weak self] src in self?.updater.trialPassed(src) }
        backend.onTrialFailed = { [weak self] bad, now in self?.updater.trialFailed(bad, now: now) }
        backend.start()
        updater.start()
        if !atLogin { showMap(nil) }
        handleSIGTERM()
    }

    /// `kill` / `killall LuNetka` quits like ⌘Q, so the backend is stopped cleanly.
    private func handleSIGTERM() {
        signal(SIGTERM, SIG_IGN)
        let source = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        source.setEventHandler { NSApp.terminate(nil) }
        source.resume()
        sigterm = source
    }

    private func backendChanged() {
        switch backend.state {
        case .running:
            poller.start(base: backend.baseURL)
            map?.backendReady(backend.baseURL)
        case .starting:
            poller.stop()
            map?.showStarting()
        case .failed:
            poller.stop()
            map?.showFailed()
        case .stopped:
            poller.stop()
        }
        statusItem.update()
    }

    func refreshStatus() {
        if backend.state == .running { poller.refresh(base: backend.baseURL) }
    }

    // MARK: window and Dock

    @objc func showMap(_ sender: Any?) {
        open(nil)
    }

    /// The device list (#/devices).
    @objc func showDevices(_ sender: Any?) {
        open("#/devices")
    }

    /// The map with one device's detail open (the menu's offline devices).
    @objc func showDevice(_ sender: NSMenuItem) {
        guard let id = sender.representedObject as? String,
              let escaped = id.addingPercentEncoding(withAllowedCharacters: .urlQueryAllowed) else { return }
        open("#/?node=\(escaped)")
    }

    /// The window, on the page `hash` (nil: as it is, the map when new).
    func open(_ hash: String?) {
        if map == nil {
            let m = MapWindowController()
            m.onShowLog = { [weak self] in self?.showLog(nil) }
            m.onRetry = { [weak self] in self?.backend.retry() }
            m.onClose = { [weak self] in self?.mapClosed() }
            map = m
            if let hash { m.go(hash) }   // remembered until the page loads
            switch backend.state {
            case .running: m.backendReady(backend.baseURL)
            case .failed: m.showFailed()
            default: m.showStarting()
            }
        } else if let hash {
            map?.go(hash)
        }
        NSApp.setActivationPolicy(.regular)
        map?.showWindow(nil)
        map?.window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func mapClosed() {
        guard !quitting else { return }
        // back to the menu bar only, like Tailscale
        NSApp.setActivationPolicy(.accessory)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { showMap(nil) }
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        quitting = true
        poller.stop()
        backend.stopAndWait()
        return .terminateNow
    }

    // MARK: menu actions

    @objc func toggleLAN(_ sender: Any?) {
        Prefs.allowLAN.toggle()
        backend.restart()
        statusItem.update()
    }

    @objc func copyLANAddress(_ sender: NSMenuItem) {
        guard let address = sender.representedObject as? String else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(address, forType: .string)
    }

    @objc func toggleLaunchAtLogin(_ sender: Any?) {
        if LoginItem.needsApproval {
            LoginItem.openSettings()
            return
        }
        do {
            try LoginItem.set(!LoginItem.isEnabled)
        } catch {
            NSApp.activate(ignoringOtherApps: true)
            let a = NSAlert(error: error)
            a.messageText = L("Launch at login could not be changed")
            a.runModal()
        }
        if LoginItem.needsApproval { LoginItem.openSettings() }
        statusItem.update()
    }

    @objc func showData(_ sender: Any?) {
        try? FileManager.default.createDirectory(at: Paths.dataDir, withIntermediateDirectories: true)
        NSWorkspace.shared.activateFileViewerSelecting([Paths.dataDir])
    }

    @objc func showResetCode(_ sender: Any?) {
        let base = backend.baseURL
        let running = backend.state == .running
        Task { @MainActor in
            do {
                guard running else { throw PasswordReset.Failure.notRunning }
                let code = try await PasswordReset.obtain(base: base)
                PasswordReset.show(code) { self.open("#/login") }
            } catch {
                PasswordReset.showFailure(error)
            }
        }
    }

    @objc func showLog(_ sender: Any?) {
        if FileManager.default.fileExists(atPath: Paths.logFile.path) {
            NSWorkspace.shared.open(Paths.logFile)
        } else {
            NSWorkspace.shared.open(Paths.logDir)
        }
    }

    @objc func openWebsite(_ sender: Any?) {
        NSWorkspace.shared.open(URL(string: "https://lunetka.com/")!)
    }

    // MARK: updates

    @objc func checkForUpdates(_ sender: Any?) { updater.check(manual: true) }
    @objc func installUpdate(_ sender: Any?) { updater.installAvailable() }
    @objc func downloadApp(_ sender: Any?) { updater.downloadApp() }

    @objc func setUpdateChannel(_ sender: NSMenuItem) {
        guard let raw = sender.representedObject as? String, let c = Updater.Channel(rawValue: raw) else { return }
        updater.setChannel(c)
        statusItem.update()
    }

    @objc func toggleAutoUpdate(_ sender: Any?) {
        Updater.autoInstall.toggle()
        statusItem.update()
    }

    @objc func showUpdateLog(_ sender: Any?) {
        if FileManager.default.fileExists(atPath: Paths.updateLog.path) {
            NSWorkspace.shared.open(Paths.updateLog)
        } else {
            NSWorkspace.shared.open(Paths.logDir)
        }
    }

    @objc func showAbout(_ sender: Any?) {
        NSApp.activate(ignoringOtherApps: true)
        let credits = NSAttributedString(
            string: L("A live map of your home network.") + "\nAGPL-3.0-or-later · lunetka.com",
            attributes: [.font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor])
        NSApp.orderFrontStandardAboutPanel(options: [.credits: credits])
    }

    @objc func importData(_ sender: Any?) {
        NSApp.activate(ignoringOtherApps: true)
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        panel.allowsMultipleSelection = false
        panel.prompt = L("Import")
        panel.message = L("Choose the data folder of an existing LuNetka (it contains config.yaml).")
        guard panel.runModal() == .OK, let source = panel.url else { return }
        do {
            try DataImport.check(source)
        } catch {
            NSAlert(error: error).runModal()
            return
        }
        let confirm = NSAlert()
        confirm.messageText = L("Import the data from “%@”?", source.lastPathComponent)
        confirm.informativeText = L("LuNetka restarts with the imported data. Its current data is kept in a backup folder inside the data folder.")
        confirm.addButton(withTitle: L("Import"))
        confirm.addButton(withTitle: L("Cancel"))
        guard confirm.runModal() == .alertFirstButtonReturn else { return }

        backend.stop { [weak self] in
            guard let self else { return }
            let result = Result { try DataImport.run(from: source) }
            self.backend.retry()
            let done = NSAlert()
            switch result {
            case .success:
                done.messageText = L("Data imported")
                done.informativeText = L("If the map asks for a password, it is the admin password of the imported LuNetka.")
            case .failure(let error):
                done.alertStyle = .warning
                done.messageText = L("The import failed")
                done.informativeText = error.localizedDescription
            }
            done.runModal()
        }
    }

    // MARK: View menu (forwarded to the map window)

    @objc func reloadMap(_ sender: Any?) { map?.reloadMap(sender) }
    @objc func zoomIn(_ sender: Any?) { map?.zoomIn(sender) }
    @objc func zoomOut(_ sender: Any?) { map?.zoomOut(sender) }
    @objc func actualSize(_ sender: Any?) { map?.actualSize(sender) }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        switch item.action {
        case #selector(reloadMap(_:)), #selector(zoomIn(_:)), #selector(zoomOut(_:)), #selector(actualSize(_:)):
            return map?.window?.isVisible == true
        case #selector(toggleLaunchAtLogin(_:)):
            item.state = LoginItem.isEnabled ? .on : .off
            return true
        case #selector(toggleLAN(_:)):
            item.state = Prefs.allowLAN ? .on : .off
            return true
        default:
            return true
        }
    }
}
