import AppKit
import ApplicationServices
import Foundation

/// macOS Accessibility (AXUIElement) tree access + app/window management.
enum AccessibilityService {
    static func rawAttr(_ element: AXUIElement, _ name: String) -> Any? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success else {
            return nil
        }
        return value
    }

    static func stringAttr(_ element: AXUIElement, _ name: String) -> String {
        return (rawAttr(element, name) as? String) ?? ""
    }

    static func focusedWindowTitle(pid: pid_t) -> String {
        let app = AXUIElementCreateApplication(pid)
        guard let windowRef = rawAttr(app, kAXFocusedWindowAttribute) else { return "" }
        let window = windowRef as! AXUIElement
        return stringAttr(window, kAXTitleAttribute)
    }

    static func frontmostAppInfo() -> [String: Any] {
        guard let app = NSWorkspace.shared.frontmostApplication else {
            return ["name": "", "bundle_id": "", "pid": 0, "window_title": ""]
        }
        return [
            "name": app.localizedName ?? "",
            "bundle_id": app.bundleIdentifier ?? "",
            "pid": Int(app.processIdentifier),
            "window_title": focusedWindowTitle(pid: app.processIdentifier),
        ]
    }

    static func listApps() -> [[String: Any]] {
        let frontPid = NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0
        return NSWorkspace.shared.runningApplications
            .filter { $0.activationPolicy == .regular }
            .map { app in
                [
                    "name": app.localizedName ?? "",
                    "bundle_id": app.bundleIdentifier ?? "",
                    "pid": Int(app.processIdentifier),
                    "active": app.processIdentifier == frontPid,
                ]
            }
    }

    @discardableResult
    static func activate(bundleId: String?, name: String?) -> Bool {
        let app = NSWorkspace.shared.runningApplications.first { app in
            if let bundleId, !bundleId.isEmpty { return app.bundleIdentifier == bundleId }
            let wanted = name ?? ""
            return !wanted.isEmpty && (app.localizedName?.lowercased() == wanted.lowercased())
        }
        guard let app else { return false }
        return app.activate()
    }

    /// Set keyboard focus on the first editable element (AXTextArea/AXTextField)
    /// in the frontmost app. Returns whether focus was applied.
    @discardableResult
    static func focusFirstEditable() -> Bool {
        guard let front = NSWorkspace.shared.frontmostApplication else { return false }
        let appElement = AXUIElementCreateApplication(front.processIdentifier)
        var done = false
        func walk(_ element: AXUIElement, depth: Int) {
            guard !done, depth <= 6 else { return }
            let role = stringAttr(element, kAXRoleAttribute)
            if role == kAXTextAreaRole || role == kAXTextFieldRole {
                let err = AXUIElementSetAttributeValue(element, kAXFocusedAttribute as CFString, kCFBooleanTrue)
                if err == .success { done = true; return }
            }
            if let children = rawAttr(element, kAXChildrenAttribute) as? [AXUIElement] {
                for child in children { walk(child, depth: depth + 1) }
            }
        }
        walk(appElement, depth: 0)
        return done
    }

    static func focusedElementInfo() -> [String: Any] {
        guard let front = NSWorkspace.shared.frontmostApplication else { return ["focused": false] }
        let appElement = AXUIElementCreateApplication(front.processIdentifier)
        guard let raw = rawAttr(appElement, kAXFocusedUIElementAttribute) else {
            return ["focused": false, "reason": "no_focused_ui_element"]
        }
        let el = raw as! AXUIElement
        return [
            "focused": true,
            "role": stringAttr(el, kAXRoleAttribute),
            "title": String(stringAttr(el, kAXTitleAttribute).prefix(80)),
        ]
    }

    static func firstTextAreaBounds() -> CGRect? {
        guard let front = NSWorkspace.shared.frontmostApplication else { return nil }
        let appElement = AXUIElementCreateApplication(front.processIdentifier)
        var found: CGRect?
        func walk(_ element: AXUIElement, depth: Int) {
            guard found == nil, depth <= 6 else { return }
            let role = stringAttr(element, kAXRoleAttribute)
            if role == kAXTextAreaRole {
                if let posRaw = rawAttr(element, kAXPositionAttribute),
                   let sizeRaw = rawAttr(element, kAXSizeAttribute),
                   CFGetTypeID(posRaw as CFTypeRef) == AXValueGetTypeID(),
                   CFGetTypeID(sizeRaw as CFTypeRef) == AXValueGetTypeID() {
                    var point = CGPoint.zero
                    var size = CGSize.zero
                    if AXValueGetValue(posRaw as! AXValue, .cgPoint, &point),
                       AXValueGetValue(sizeRaw as! AXValue, .cgSize, &size) {
                        found = CGRect(origin: point, size: size)
                        return
                    }
                }
            }
            if let children = rawAttr(element, kAXChildrenAttribute) as? [AXUIElement] {
                for child in children { walk(child, depth: depth + 1) }
            }
        }
        walk(appElement, depth: 0)
        return found
    }

    /// (bundle_id, role) of the currently keyboard-focused element, if any.
    static func focusedEditableInfo() -> (bundleId: String, role: String)? {
        guard let front = NSWorkspace.shared.frontmostApplication else { return nil }
        let appElement = AXUIElementCreateApplication(front.processIdentifier)
        guard let raw = rawAttr(appElement, kAXFocusedUIElementAttribute) else { return nil }
        let el = raw as! AXUIElement
        let role = stringAttr(el, kAXRoleAttribute)
        guard role == kAXTextAreaRole || role == kAXTextFieldRole else { return nil }
        return (front.bundleIdentifier ?? "", role)
    }

    static func axTree(maxNodes: Int = 150, maxDepth: Int = 5) -> [[String: Any]] {
        guard let front = NSWorkspace.shared.frontmostApplication else { return [] }
        let appElement = AXUIElementCreateApplication(front.processIdentifier)
        var nodes: [[String: Any]] = []

        func bounds(of element: AXUIElement) -> [String: Any]? {
            guard let posRaw = rawAttr(element, kAXPositionAttribute),
                  let sizeRaw = rawAttr(element, kAXSizeAttribute),
                  CFGetTypeID(posRaw as CFTypeRef) == AXValueGetTypeID(),
                  CFGetTypeID(sizeRaw as CFTypeRef) == AXValueGetTypeID()
            else { return nil }
            let posVal = posRaw as! AXValue
            let sizeVal = sizeRaw as! AXValue
            var point = CGPoint.zero
            var size = CGSize.zero
            guard AXValueGetValue(posVal, .cgPoint, &point), AXValueGetValue(sizeVal, .cgSize, &size) else {
                return nil
            }
            return ["x": Double(point.x), "y": Double(point.y),
                    "width": Double(size.width), "height": Double(size.height)]
        }

        func walk(_ element: AXUIElement, depth: Int) {
            guard depth <= maxDepth, nodes.count < maxNodes else { return }
            let role = stringAttr(element, kAXRoleAttribute)
            let subrole = stringAttr(element, kAXSubroleAttribute)
            let secure = subrole.contains("Secure")
            var title = stringAttr(element, kAXTitleAttribute)
            if title.isEmpty { title = stringAttr(element, kAXDescriptionAttribute) }
            var value = ""
            if !secure, let raw = rawAttr(element, kAXValueAttribute) {
                value = String(describing: raw).prefix(4000).description
            }
            var node: [String: Any] = [
                "role": role, "title": String(title.prefix(200)),
                "value": value, "secure": secure, "depth": depth,
            ]
            if let b = bounds(of: element) { node["bounds"] = b }
            nodes.append(node)

            if let children = rawAttr(element, kAXChildrenAttribute) as? [AXUIElement] {
                for child in children { walk(child, depth: depth + 1) }
            }
        }

        walk(appElement, depth: 0)
        return nodes
    }
}


extension AccessibilityService {
    /// Programmatically set the value of the first editable element.
    /// Reliable fallback when synthetic key events do not reach rich-text
    /// editors; the caller verifies by reading the value back.
    @discardableResult
    static func setFirstEditableValue(_ text: String) -> Bool {
        guard let front = NSWorkspace.shared.frontmostApplication else { return false }
        let appElement = AXUIElementCreateApplication(front.processIdentifier)
        var done = false
        func walk(_ element: AXUIElement, depth: Int) {
            guard !done, depth <= 6 else { return }
            let role = stringAttr(element, kAXRoleAttribute)
            if role == kAXTextAreaRole || role == kAXTextFieldRole {
                let err = AXUIElementSetAttributeValue(element, kAXValueAttribute as CFString, text as CFString)
                if err == .success { done = true; return }
            }
            if let children = rawAttr(element, kAXChildrenAttribute) as? [AXUIElement] {
                for child in children { walk(child, depth: depth + 1) }
            }
        }
        walk(appElement, depth: 0)
        return done
    }
}
