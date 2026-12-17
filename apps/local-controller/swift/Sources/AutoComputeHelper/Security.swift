import Foundation
import LocalAuthentication
import Security

/// Sensitive-app detection, Keychain BYOK storage, Touch ID confirmation.
/// Secrets handled here are never logged or echoed anywhere except the
/// local stdio pipe to the Python controller (same machine, same user).
enum SecurityService {
    static let sensitiveMarkers = [
        "1password", "bitwarden", "lastpass", "dashlane", "keychain",
        "apple passwords", "credential", "authenticator",
    ]
    static let sensitiveTitleMarkers = [
        "sign in to your bank", "online banking", ".env", "id_rsa", "private key",
        "checkout", "payment", "billing", "wallet",
    ]

    /// Apps that must never be screenshotted or controlled: password
    /// managers, mail/messages/contacts/photos (private by default),
    /// authenticators. Access is granted per-task by the user instead.
    static let sensitiveBundleIds: Set<String> = [
        "com.agilebits.onepassword7", "com.agilebits.onepassword8",
        "org.keepassx.keepassxc", "com.bitwarden.desktop",
        "com.apple.MobileSMS", "com.apple.AddressBook", "com.apple.Photos",
        "com.apple.mail", "com.apple.keychainaccess",
    ]

    static func isSensitive(bundleId: String, title: String) -> Bool {
        if sensitiveBundleIds.contains(bundleId) { return true }
        let hay = "\(bundleId) \(title)".lowercased()
        return (sensitiveMarkers + sensitiveTitleMarkers).contains { hay.contains($0) }
    }

    // MARK: - Keychain (generic password, service-scoped)

    static let keychainService = "com.autocompute.byok"

    static func keychainPut(account: String, secret: String) -> Bool {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
        var add = query
        add[kSecValueData as String] = Data(secret.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        let status = SecItemAdd(add as CFDictionary, nil)
        return status == errSecSuccess
    }

    static func keychainGet(account: String) -> String? {
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        guard status == errSecSuccess, let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func keychainDelete(account: String) -> Bool {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: account,
        ]
        return SecItemDelete(query as CFDictionary) == errSecSuccess
    }

    // MARK: - Touch ID / device-owner confirmation

    static func confirmTouchID(reason: String) -> Bool {
        let context = LAContext()
        var error: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) else {
            return false
        }
        let semaphore = DispatchSemaphore(value: 0)
        var approved = false
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) { success, _ in
            approved = success
            semaphore.signal()
        }
        _ = semaphore.wait(timeout: .now() + 120)
        return approved
    }
}
