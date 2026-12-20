// swift-tools-version:5.9
// The native shell of LuNetka for macOS: the map window, the menu-bar extra and
// the supervisor of the bundled Python backend. Built by macos/build.sh; opens
// in Xcode too (File → Open… → this folder). See docs/macos-app.md.
import PackageDescription

let package = Package(
    name: "LuNetka",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(
            name: "LuNetka",
            path: "Sources/LuNetka",
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("WebKit"),
                .linkedFramework("ServiceManagement"),
            ]
        )
    ]
)
