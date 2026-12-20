import AppKit
import WebKit

/// The app's main window: the LuNetka map in a WKWebView.
///
/// The web app is served by the bundled backend on 127.0.0.1. Everything on
/// that origin stays in the window; any other link (GitHub, a device's own web
/// UI, documentation) opens in the default browser. Downloads (backup export),
/// file pickers (backup import) and JavaScript dialogs are native.
/// While the backend starts or after it failed, a native view replaces the page.
@MainActor
final class MapWindowController: NSWindowController, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    let webView: WKWebView
    private let overlay = StatusOverlay()
    private var loadedBase: URL?
    private var pendingHash: String?   // a page asked for before the map was loaded
    var onShowLog: (() -> Void)?
    var onRetry: (() -> Void)?
    var onClose: (() -> Void)?

    init() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()   // keeps the admin login and map settings between launches
        config.applicationNameForUserAgent = "LuNetka-macOS/\(Paths.bundledVersion)"
        webView = WKWebView(frame: .zero, configuration: config)
        webView.allowsBackForwardNavigationGestures = false
        webView.allowsMagnification = true

        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1280, height: 820),
                              styleMask: [.titled, .closable, .miniaturizable, .resizable],
                              backing: .buffered, defer: false)
        window.title = "LuNetka"
        window.minSize = NSSize(width: 480, height: 360)
        window.tabbingMode = .disallowed
        window.isReleasedWhenClosed = false
        window.backgroundColor = NSColor(red: 0.06, green: 0.08, blue: 0.12, alpha: 1)

        let container = NSView()
        webView.frame = container.bounds
        webView.autoresizingMask = [.width, .height]
        overlay.frame = container.bounds
        overlay.autoresizingMask = [.width, .height]
        container.addSubview(webView)
        container.addSubview(overlay)
        window.contentView = container

        super.init(window: window)
        window.delegate = self
        webView.navigationDelegate = self
        webView.uiDelegate = self
        overlay.onShowLog = { [weak self] in self?.onShowLog?() }
        overlay.onRetry = { [weak self] in self?.onRetry?() }

        if !window.setFrameUsingName("LuNetkaMap") { window.center() }
        window.setFrameAutosaveName("LuNetkaMap")
        showStarting()
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    // MARK: backend state

    func showStarting() {
        overlay.show(.starting)
    }

    func showFailed() {
        overlay.show(.failed)
    }

    /// The backend answers: load the map (or reload it after a restart).
    func backendReady(_ base: URL) {
        if loadedBase == base, webView.url != nil {
            webView.reload()
        } else {
            loadedBase = base
            webView.load(URLRequest(url: Self.url(base, hash: pendingHash)))
            pendingHash = nil
        }
    }

    /// A page of the web app by its hash (#/devices, #/?node=<id>): in the loaded page
    /// the hash changes (the app follows popstate), before that it is loaded with it.
    func go(_ hash: String) {
        guard let base = loadedBase, webView.url != nil else {
            pendingHash = hash
            return
        }
        if webView.isLoading {
            webView.load(URLRequest(url: Self.url(base, hash: hash)))
            return
        }
        guard let literal = try? String(data: JSONSerialization.data(withJSONObject: [hash]), encoding: .utf8) else { return }
        webView.evaluateJavaScript("location.hash = \(literal)[0]") { [weak self] _, error in
            if error != nil { self?.webView.load(URLRequest(url: Self.url(base, hash: hash))) }
        }
    }

    private static func url(_ base: URL, hash: String?) -> URL {
        guard let hash, var c = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return base }
        c.fragment = String(hash.dropFirst())   // without the "#"
        return c.url ?? base
    }

    // MARK: actions (View menu)

    @objc func reloadMap(_ sender: Any?) { webView.reload() }
    @objc func zoomIn(_ sender: Any?) { webView.pageZoom = min(webView.pageZoom + 0.1, 3) }
    @objc func zoomOut(_ sender: Any?) { webView.pageZoom = max(webView.pageZoom - 0.1, 0.5) }
    @objc func actualSize(_ sender: Any?) { webView.pageZoom = 1 }

    func windowWillClose(_ notification: Notification) {
        onClose?()
    }

    // MARK: navigation: own origin inside, everything else outside

    private func isOwn(_ url: URL) -> Bool {
        if ["about", "blob", "data"].contains(url.scheme ?? "") { return true }
        guard let base = loadedBase else { return false }
        return url.host == base.host && url.port == base.port && url.scheme == base.scheme
    }

    private func openOutside(_ url: URL) {
        guard let scheme = url.scheme?.lowercased(), ["http", "https", "mailto"].contains(scheme) else { return }
        NSWorkspace.shared.open(url)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 preferences: WKWebpagePreferences) async -> (WKNavigationActionPolicy, WKWebpagePreferences) {
        if navigationAction.shouldPerformDownload { return (.download, preferences) }
        guard let url = navigationAction.request.url else { return (.cancel, preferences) }
        let mainFrame = navigationAction.targetFrame?.isMainFrame ?? true
        if mainFrame && !isOwn(url) {
            openOutside(url)
            return (.cancel, preferences)
        }
        return (.allow, preferences)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse) async -> WKNavigationResponsePolicy {
        if !navigationResponse.canShowMIMEType { return .download }
        if let http = navigationResponse.response as? HTTPURLResponse,
           let disposition = http.value(forHTTPHeaderField: "Content-Disposition"),
           disposition.lowercased().hasPrefix("attachment") {
            return .download
        }
        return .allow
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    /// target=_blank and window.open: own pages in this window, the rest outside.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if isOwn(url) { webView.load(navigationAction.request) } else { openOutside(url) }
        }
        return nil
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        overlay.show(nil)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        // The backend is restarting (LAN switch) or not up yet: the app calls backendReady again.
        if (error as NSError).code != NSURLErrorCancelled { showStarting() }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        webView.reload()
    }

    // MARK: downloads

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse,
                  suggestedFilename: String) async -> URL? {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        let result: NSApplication.ModalResponse
        if let window { result = await panel.beginSheetModal(for: window) } else { result = panel.runModal() }
        guard result == .OK, let url = panel.url else { return nil }
        try? FileManager.default.removeItem(at: url)  // the panel already asked about replacing it
        return url
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        guard let window else { return }
        NSAlert(error: error).beginSheetModal(for: window)
    }

    // MARK: JavaScript dialogs and file pickers

    private func alert(_ message: String, buttons: [String]) async -> NSApplication.ModalResponse {
        let a = NSAlert()
        a.messageText = message
        buttons.forEach { a.addButton(withTitle: $0) }
        if let window { return await a.beginSheetModal(for: window) }
        return a.runModal()
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo) async {
        _ = await alert(message, buttons: [L("OK")])
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo) async -> Bool {
        await alert(message, buttons: [L("OK"), L("Cancel")]) == .alertFirstButtonReturn
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo) async -> String? {
        let a = NSAlert()
        a.messageText = prompt
        a.addButton(withTitle: L("OK"))
        a.addButton(withTitle: L("Cancel"))
        let field = NSTextField(string: defaultText ?? "")
        field.frame = NSRect(x: 0, y: 0, width: 280, height: 24)
        a.accessoryView = field
        let r: NSApplication.ModalResponse
        if let window { r = await a.beginSheetModal(for: window) } else { r = a.runModal() }
        return r == .alertFirstButtonReturn ? field.stringValue : nil
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo) async -> [URL]? {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        let r: NSApplication.ModalResponse
        if let window { r = await panel.beginSheetModal(for: window) } else { r = panel.runModal() }
        return r == .OK ? panel.urls : nil
    }
}

/// The native "Starting LuNetka…" / "LuNetka could not start" view over the page.
@MainActor
final class StatusOverlay: NSView {
    enum Mode { case starting, failed }

    var onShowLog: (() -> Void)?
    var onRetry: (() -> Void)?
    private let icon = NSImageView()
    private let spinner = NSProgressIndicator()
    private let title = NSTextField(labelWithString: "")
    private let detail = NSTextField(wrappingLabelWithString: "")
    private let buttons = NSStackView()

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.backgroundColor = NSColor(red: 0.06, green: 0.08, blue: 0.12, alpha: 1).cgColor
        appearance = NSAppearance(named: .darkAqua)

        icon.image = NSApp.applicationIconImage
        icon.imageScaling = .scaleProportionallyUpOrDown
        icon.widthAnchor.constraint(equalToConstant: 96).isActive = true
        icon.heightAnchor.constraint(equalToConstant: 96).isActive = true
        spinner.style = .spinning
        spinner.controlSize = .small
        title.font = .systemFont(ofSize: 20, weight: .semibold)
        title.alignment = .center
        detail.alignment = .center
        detail.textColor = .secondaryLabelColor
        detail.preferredMaxLayoutWidth = 380

        let retry = NSButton(title: L("Try Again"), target: self, action: #selector(retryClicked))
        retry.keyEquivalent = "\r"
        let log = NSButton(title: L("Show Log"), target: self, action: #selector(logClicked))
        buttons.orientation = .horizontal
        buttons.spacing = 12
        buttons.addArrangedSubview(log)
        buttons.addArrangedSubview(retry)

        let stack = NSStackView(views: [icon, title, spinner, detail, buttons])
        stack.orientation = .vertical
        stack.alignment = .centerX
        stack.spacing = 14
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: centerYAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualToConstant: 420),
        ])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    /// nil hides the overlay (the page is shown).
    func show(_ mode: Mode?) {
        guard let mode else {
            isHidden = true
            spinner.stopAnimation(nil)
            return
        }
        isHidden = false
        switch mode {
        case .starting:
            title.stringValue = L("Starting LuNetka…")
            detail.stringValue = ""
            detail.isHidden = true
            spinner.isHidden = false
            spinner.startAnimation(nil)
            buttons.isHidden = true
        case .failed:
            title.stringValue = L("LuNetka could not start")
            detail.stringValue = L("The map service stopped several times in a row. The log shows why.")
            detail.isHidden = false
            spinner.stopAnimation(nil)
            spinner.isHidden = true
            buttons.isHidden = false
        }
    }

    @objc private func retryClicked() { onRetry?() }
    @objc private func logClicked() { onShowLog?() }

    // the overlay swallows clicks meant for the page underneath
    override func hitTest(_ point: NSPoint) -> NSView? {
        isHidden ? nil : (super.hitTest(point) ?? self)
    }
}
