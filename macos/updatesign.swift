// Signs and checks LuNetka update manifests (Ed25519, the same check the app does).
//
//   swift macos/updatesign.swift keygen [--github]
//       makes a key pair: writes the public key to macos/update-public-key and
//       prints the PRIVATE key once, to this terminal only. Store it in a password
//       manager; never commit it. --github also stores it as the repository
//       secret LUNETKA_UPDATE_KEY (through `gh secret set`, never on a command line).
//   LUNETKA_UPDATE_KEY=… swift macos/updatesign.swift sign FILE
//       writes FILE.sig (base64 of the 64-byte signature over FILE's exact bytes)
//   swift macos/updatesign.swift verify FILE [PUBLIC_KEY]
//       checks FILE.sig against the public key (default: macos/update-public-key)
//   LUNETKA_UPDATE_KEY=… swift macos/updatesign.swift public
//       prints the public key that belongs to the private key
//
// Keys are base64 of the raw 32-byte Curve25519 representations. See
// docs/macos-app.md, "Updates".
import CryptoKit
import Foundation

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data("updatesign: \(message)\n".utf8))
    exit(1)
}

let here = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
let publicKeyFile = here.appendingPathComponent("update-public-key")

func privateKey() -> Curve25519.Signing.PrivateKey {
    guard let b64 = ProcessInfo.processInfo.environment["LUNETKA_UPDATE_KEY"]?
        .trimmingCharacters(in: .whitespacesAndNewlines), !b64.isEmpty else {
        fail("LUNETKA_UPDATE_KEY is not set")
    }
    guard let raw = Data(base64Encoded: b64),
          let key = try? Curve25519.Signing.PrivateKey(rawRepresentation: raw) else {
        fail("LUNETKA_UPDATE_KEY is not a base64 Ed25519 private key")
    }
    return key
}

func publicKey(_ path: String?) -> Curve25519.Signing.PublicKey {
    let url = path.map { URL(fileURLWithPath: $0) } ?? publicKeyFile
    let text: String
    if let t = try? String(contentsOf: url, encoding: .utf8) { text = t } else { text = path ?? "" }
    guard let raw = Data(base64Encoded: text.trimmingCharacters(in: .whitespacesAndNewlines)),
          let key = try? Curve25519.Signing.PublicKey(rawRepresentation: raw) else {
        fail("no valid public key in \(url.path)")
    }
    return key
}

func read(_ path: String) -> Data {
    guard let d = FileManager.default.contents(atPath: path) else { fail("cannot read \(path)") }
    return d
}

let args = Array(CommandLine.arguments.dropFirst())
switch args.first {
case "keygen":
    if FileManager.default.fileExists(atPath: publicKeyFile.path), !args.contains("--force") {
        fail("\(publicKeyFile.path) exists; a new key pair locks out apps that trust the old key (use --force to replace it)")
    }
    let key = Curve25519.Signing.PrivateKey()
    try! (key.publicKey.rawRepresentation.base64EncodedString() + "\n")
        .write(to: publicKeyFile, atomically: true, encoding: .utf8)
    let secret = key.rawRepresentation.base64EncodedString()
    print("public key written to \(publicKeyFile.path) (commit it)")
    if args.contains("--github") {
        let gh = Process()
        gh.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        gh.arguments = ["gh", "secret", "set", "LUNETKA_UPDATE_KEY"]
        gh.currentDirectoryURL = here
        let input = Pipe()
        gh.standardInput = input
        try! gh.run()
        input.fileHandleForWriting.write(Data(secret.utf8))
        try! input.fileHandleForWriting.close()
        gh.waitUntilExit()
        print(gh.terminationStatus == 0
              ? "stored as the GitHub secret LUNETKA_UPDATE_KEY"
              : "could not store the GitHub secret: set LUNETKA_UPDATE_KEY by hand")
    }
    print("")
    print("PRIVATE key (shown once; store it in your password manager" +
          (args.contains("--github") ? "" : " and as the GitHub secret LUNETKA_UPDATE_KEY") + "):")
    print(secret)
case "public":
    print(privateKey().publicKey.rawRepresentation.base64EncodedString())
case "sign":
    guard args.count == 2 else { fail("usage: sign FILE") }
    let key = privateKey()
    let sig = try! key.signature(for: read(args[1]))
    try! (sig.base64EncodedString() + "\n").write(toFile: args[1] + ".sig", atomically: true, encoding: .utf8)
    guard key.publicKey.isValidSignature(sig, for: read(args[1])) else { fail("self-check failed") }
    print("signed \(args[1]) → \(args[1]).sig")
case "verify":
    guard args.count >= 2 else { fail("usage: verify FILE [PUBLIC_KEY]") }
    let key = publicKey(args.count > 2 ? args[2] : nil)
    let sigText = String(data: read(args[1] + ".sig"), encoding: .utf8) ?? ""
    guard let sig = Data(base64Encoded: sigText.trimmingCharacters(in: .whitespacesAndNewlines)),
          key.isValidSignature(sig, for: read(args[1])) else { fail("BAD signature for \(args[1])") }
    print("signature ok: \(args[1])")
default:
    fail("usage: keygen | public | sign FILE | verify FILE [PUBLIC_KEY]")
}
