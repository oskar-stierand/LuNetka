import AppKit

/// Entry point. LuNetka starts as a menu-bar app (LSUIElement); the map window
/// switches it to a regular app with a Dock icon while it is open.
@main
enum LuNetkaApp {
    @MainActor static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}

/// A localized native string (macos/Resources/<lang>.lproj/Localizable.strings).
func L(_ key: String, _ args: CVarArg...) -> String {
    let format = NSLocalizedString(key, comment: "")
    return args.isEmpty ? format : String(format: format, locale: Locale.current, arguments: args)
}
