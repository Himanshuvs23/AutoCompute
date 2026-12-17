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
                value = String(describing: raw).prefix(200).description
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
