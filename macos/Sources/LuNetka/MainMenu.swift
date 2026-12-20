import AppKit

/// The app's menu bar while the map window is open (LuNetka, Edit, View, Window, Help).
@MainActor
enum MainMenu {
    static func build() -> NSMenu {
        let main = NSMenu()

        // LuNetka
        let app = submenu(main, "LuNetka")
        app.addItem(item(L("About LuNetka"), #selector(AppDelegate.showAbout(_:))))
        app.addItem(.separator())
        app.addItem(item(L("Allow from Local Network"), #selector(AppDelegate.toggleLAN(_:))))
        app.addItem(item(L("Launch at Login"), #selector(AppDelegate.toggleLaunchAtLogin(_:))))
        app.addItem(.separator())
        app.addItem(item(L("Import Data…"), #selector(AppDelegate.importData(_:))))
        app.addItem(item(L("Show Data in Finder"), #selector(AppDelegate.showData(_:))))
        app.addItem(.separator())
        let services = NSMenuItem(title: L("Services"), action: nil, keyEquivalent: "")
        services.submenu = NSMenu()
        NSApp.servicesMenu = services.submenu
        app.addItem(services)
        app.addItem(.separator())
        app.addItem(item(L("Hide LuNetka"), #selector(NSApplication.hide(_:)), "h"))
        let others = item(L("Hide Others"), #selector(NSApplication.hideOtherApplications(_:)), "h")
        others.keyEquivalentModifierMask = [.command, .option]
        app.addItem(others)
        app.addItem(item(L("Show All"), #selector(NSApplication.unhideAllApplications(_:))))
        app.addItem(.separator())
        app.addItem(item(L("Quit LuNetka"), #selector(NSApplication.terminate(_:)), "q"))

        // Edit (copy and paste in the web page's fields)
        let edit = submenu(main, L("Edit"))
        edit.addItem(item(L("Undo"), Selector(("undo:")), "z"))
        let redo = item(L("Redo"), Selector(("redo:")), "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(redo)
        edit.addItem(.separator())
        edit.addItem(item(L("Cut"), #selector(NSText.cut(_:)), "x"))
        edit.addItem(item(L("Copy"), #selector(NSText.copy(_:)), "c"))
        edit.addItem(item(L("Paste"), #selector(NSText.paste(_:)), "v"))
        edit.addItem(item(L("Select All"), #selector(NSText.selectAll(_:)), "a"))

        // View
        let view = submenu(main, L("View"))
        view.addItem(item(L("Reload"), #selector(AppDelegate.reloadMap(_:)), "r"))
        view.addItem(.separator())
        view.addItem(item(L("Actual Size"), #selector(AppDelegate.actualSize(_:)), "0"))
        view.addItem(item(L("Zoom In"), #selector(AppDelegate.zoomIn(_:)), "+"))
        view.addItem(item(L("Zoom Out"), #selector(AppDelegate.zoomOut(_:)), "-"))
        view.addItem(.separator())
        let full = item(L("Enter Full Screen"), #selector(NSWindow.toggleFullScreen(_:)), "f")
        full.keyEquivalentModifierMask = [.command, .control]
        view.addItem(full)

        // Window
        let window = submenu(main, L("Window"))
        window.addItem(item(L("Minimize"), #selector(NSWindow.performMiniaturize(_:)), "m"))
        window.addItem(item(L("Zoom"), #selector(NSWindow.performZoom(_:))))
        window.addItem(item(L("Close"), #selector(NSWindow.performClose(_:)), "w"))
        window.addItem(.separator())
        window.addItem(item(L("Map"), #selector(AppDelegate.showMap(_:)), "1"))
        window.addItem(item(L("Devices"), #selector(AppDelegate.showDevices(_:)), "2"))
        NSApp.windowsMenu = window

        // Help
        let help = submenu(main, L("Help"))
        help.addItem(item(L("LuNetka Website"), #selector(AppDelegate.openWebsite(_:))))
        help.addItem(item(L("Show Log"), #selector(AppDelegate.showLog(_:))))
        NSApp.helpMenu = help

        return main
    }

    private static func submenu(_ main: NSMenu, _ title: String) -> NSMenu {
        let holder = NSMenuItem(title: title, action: nil, keyEquivalent: "")
        let menu = NSMenu(title: title)
        holder.submenu = menu
        main.addItem(holder)
        return menu
    }

    /// Items with a nil target go through the responder chain; AppDelegate's
    /// actions are reached there because it is the application's delegate.
    private static func item(_ title: String, _ action: Selector, _ key: String = "") -> NSMenuItem {
        NSMenuItem(title: title, action: action, keyEquivalent: key)
    }
}
