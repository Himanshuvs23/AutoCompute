import AppKit
import CoreGraphics
import Foundation

/// AutoComputeHelper: native macOS GUI controller executed by the Python
/// controller over JSON-lines stdio. See packages/protocol/v2/README.md.
///
/// Threading: the stdin reader runs on a global queue; UI work (annotate)
/// hops to main; capture uses async ScreenCaptureKit. All stdout writes are
/// serialized through `emitLock` (responses and tap events interleave safely).

let AGENT_TAG: Int64 = 0xA1A9E47
let HELPER_VERSION = "2.0.0"

final class HelperController: @unchecked Sendable {
    static let shared = HelperController()
    private let emitLock = NSLock()
    let annotator = Annotator()
    var lastSynthetic: (x: Double, y: Double)?
    private var grabEmitted = false
    /// Hold-to-talk: (ctrlDown, spaceDown) fed from key events in the tap.
    var onTalkKey: ((Bool, Bool) -> Void)?

    func emit(_ object: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: []),
              var text = String(data: data, encoding: .utf8)
        else { return }
        text += "\n"
        emitLock.lock()
        defer { emitLock.unlock() }
        if let outData = text.data(using: .utf8) {
            FileHandle.standardOutput.write(outData)
        }
    }

    func respond(id: String, ok: Bool, result: [String: Any]? = nil,
                 error: String? = nil, message: String? = nil) {
        var object: [String: Any] = ["id": id, "ok": ok]
        if let result { object["result"] = result }
        if let error { object["error"] = error }
        if let message { object["message"] = message }
        emit(object)
    }

    func noteSynthetic(x: Double, y: Double) {
        lastSynthetic = (x, y)
        grabEmitted = false
    }

    func handleTap(type: CGEventType, event: CGEvent) {
        // Ctrl+Space hold detection (virtual keycode 49 = Space)
        if type == .keyDown || type == .keyUp {
            let keycode = event.getIntegerValueField(.keyboardEventKeycode)
            if keycode == 49 {
                let flags = event.flags
                let ctrl = flags.contains(.maskControl)
                onTalkKey?(ctrl, type == .keyDown)
                emit(["type": "talk_key", "ctrl": ctrl, "space_down": type == .keyDown])
            }
        }
        let tag = event.getIntegerValueField(.eventSourceUserData)
        let loc = event.location
        if tag == AGENT_TAG {
            if type == .mouseMoved { noteSynthetic(x: loc.x, y: loc.y) }
            return
        }
        switch type {
        case .keyDown, .keyUp:
            break  // talk-key handled above; physical keys still take over below via default path
        case .mouseMoved:
            if loc.y < 8 {
                emit(["type": "takeover", "reason": "hover_plane", "x": loc.x, "y": loc.y])
            } else if let last = lastSynthetic, !grabEmitted {
                let dx = loc.x - last.x
                let dy = loc.y - last.y
                if (dx * dx + dy * dy).squareRoot() > 25 {
                    grabEmitted = true
                    emit(["type": "takeover", "reason": "physical_mouse", "x": loc.x, "y": loc.y])
                }
            }
        case .leftMouseDown, .rightMouseDown, .leftMouseDragged, .scrollWheel:
            emit(["type": "takeover", "reason": "physical_mouse", "x": loc.x, "y": loc.y])
        case .keyDown:
            if event.getIntegerValueField(.keyboardEventKeycode) != 49 {
                emit(["type": "takeover", "reason": "physical_keyboard", "x": loc.x, "y": loc.y])
            }
        default:
            break
        }
    }

    func handle(line: String) {
        guard let data = line.data(using: .utf8),
              let raw = try? JSONSerialization.jsonObject(with: data),
              let request = raw as? [String: Any],
              let id = request["id"] as? String,
              let cmd = request["cmd"] as? String
        else { return }
        let args = (request["args"] as? [String: Any]) ?? [:]

        func num(_ key: String) -> Double { (args[key] as? NSNumber)?.doubleValue ?? 0 }
        func str(_ key: String) -> String { (args[key] as? String) ?? "" }

        switch cmd {
        case "ping":
            respond(id: id, ok: true, result: ["pong": true, "version": HELPER_VERSION,
                                            "platform": "darwin", "min_os": "macOS 15+",
                                            "arch": "arm64"])
        case "permissions":
            respond(id: id, ok: true, result: PermissionService.statuses())
        case "request_permissions":
            PermissionService.requestAll()
            respond(id: id, ok: true, result: PermissionService.statuses())
        case "capture":
            let maxWidth = Int(num("max_width")) > 0 ? Int(num("max_width")) : 1600
            Task {
                do {
                    let result = try await CaptureService.capture(maxWidth: maxWidth)
                    self.respond(id: id, ok: true, result: result)
                } catch CaptureError.permissionDenied {
                    self.respond(id: id, ok: false, error: "permission_denied",
                                 message: "Grant Screen Recording permission to AutoComputeHelper")
                } catch {
                    self.respond(id: id, ok: false, error: "internal_error",
                                 message: "\(error.localizedDescription)")
                }
            }
        case "set_text_value":
            let setOk = AccessibilityService.setFirstEditableValue(str("text"))
            respond(id: id, ok: true, result: ["set": setOk])
        case "focus_text":
            let focused = AccessibilityService.focusFirstEditable()
            respond(id: id, ok: true, result: ["focused": focused])
        case "ax_tree":
            let maxNodes = Int(num("max_nodes")) > 0 ? Int(num("max_nodes")) : 150
            let maxDepth = Int(num("max_depth")) > 0 ? Int(num("max_depth")) : 5
            var result: [String: Any] = ["nodes": AccessibilityService.axTree(maxNodes: maxNodes, maxDepth: maxDepth)]
            result.merge(AccessibilityService.frontmostAppInfo()) { _, new in new }
            respond(id: id, ok: true, result: result)
        case "list_apps":
            respond(id: id, ok: true, result: ["apps": AccessibilityService.listApps()])
        case "activate_app":
            let ok = AccessibilityService.activate(bundleId: args["bundle_id"] as? String, name: args["name"] as? String)
            respond(id: id, ok: ok, result: ["activated": ok],
                    error: ok ? nil : "app_not_found", message: ok ? nil : "app not found or not running")
        case "mouse_move":
            let x = num("x"), y = num("y")
            noteSynthetic(x: x, y: y)
            InputService.move(x: x, y: y)
            emit(["type": "cursor", "x": x, "y": y, "label": str("label"), "state": "acting"])
            respond(id: id, ok: true, result: ["moved": true])
        case "mouse_click":
            let x = num("x"), y = num("y")
            noteSynthetic(x: x, y: y)
            InputService.click(x: x, y: y, rightButton: str("button") == "right",
                               double: (args["double"] as? Bool) ?? false)
            emit(["type": "cursor", "x": x, "y": y, "label": str("label"), "state": "acting"])
            respond(id: id, ok: true, result: ["clicked": true])
        case "mouse_drag":
            let fx = num("from_x"), fy = num("from_y")
            noteSynthetic(x: fx, y: fy)
            InputService.drag(fromX: fx, fromY: fy, toX: num("to_x"), toY: num("to_y"),
                              steps: Int(num("steps")) > 0 ? Int(num("steps")) : 12)
            noteSynthetic(x: num("to_x"), y: num("to_y"))
            respond(id: id, ok: true, result: ["dragged": true])
        case "click_and_type":
            let typedClick = InputService.clickAndType(text: str("text"))
            respond(id: id, ok: true, result: ["typed": typedClick])
        case "type_into_frontmost":
            let typedCount = InputService.focusAndType(str("text"))
            respond(id: id, ok: true, result: ["typed": typedCount])
        case "type_text":
            let text = str("text")
            let typed = InputService.typeText(text)
            respond(id: id, ok: true, result: ["typed": typed])
        case "hotkey":
            let keys = (args["keys"] as? [String]) ?? []
            let pressed = InputService.hotkey(keys)
            respond(id: id, ok: true, result: ["pressed": pressed])
        case "scroll":
            InputService.scroll(dx: Int(num("dx")), dy: Int(num("dy")))
            respond(id: id, ok: true, result: ["scrolled": true])
        case "annotate":
            annotator.show(x: num("x"), y: num("y"), width: num("width"), height: num("height"),
                           label: str("label"), color: args["color"] as? String,
                           durationMs: Int(num("duration_ms")) > 0 ? Int(num("duration_ms")) : 600)
            respond(id: id, ok: true, result: ["shown": true])
        case "annotate_clear":
            annotator.clear()
            respond(id: id, ok: true, result: ["cleared": true])
        case "keychain_put":
            let stored = SecurityService.keychainPut(account: str("account"), secret: str("secret"))
            respond(id: id, ok: stored, result: ["stored": stored],
                    error: stored ? nil : "internal_error", message: stored ? nil : "keychain put failed")
        case "keychain_get":
            if let secret = SecurityService.keychainGet(account: str("account")) {
                respond(id: id, ok: true, result: ["found": true, "secret": secret])
            } else {
                respond(id: id, ok: true, result: ["found": false])
            }
        case "keychain_delete":
            let deleted = SecurityService.keychainDelete(account: str("account"))
            respond(id: id, ok: true, result: ["deleted": deleted])
        case "trash":
            let trashedPath = str("path")
            let url = URL(fileURLWithPath: (trashedPath as NSString).expandingTildeInPath)
            do {
                try FileManager.default.trashItem(at: url, resultingItemURL: nil)
                respond(id: id, ok: true, result: ["trashed": true, "path": trashedPath])
            } catch {
                respond(id: id, ok: false, error: "internal_error",
                        message: "trash failed: \(error.localizedDescription)")
            }
        case "secure_confirm":
            let approved = SecurityService.confirmTouchID(reason: str("reason").isEmpty ? "AutoCompute needs your confirmation" : str("reason"))
            respond(id: id, ok: true, result: ["approved": approved])
        default:
            respond(id: id, ok: false, error: "invalid_args", message: "unknown command: \(cmd)")
        }
    }
}

func installTakeoverTap() {
    let tapCallback: CGEventTapCallBack = { _, type, event, refcon in
        guard let refcon else { return Unmanaged.passUnretained(event) }
        let controller = Unmanaged<HelperController>.fromOpaque(refcon).takeUnretainedValue()
        controller.handleTap(type: type, event: event)
        return Unmanaged.passUnretained(event)
    }
    var mask: CGEventMask = 0
    for t in [CGEventType.mouseMoved, .leftMouseDown, .rightMouseDown, .leftMouseDragged, .keyDown, .keyUp, .scrollWheel] {
        mask |= CGEventMask(UInt64(1) << UInt64(t.rawValue))
    }
    guard let tap = CGEvent.tapCreate(
        tap: .cgSessionEventTap, place: .headInsertEventTap, options: .defaultTap,
        eventsOfInterest: mask, callback: tapCallback,
        userInfo: Unmanaged.passUnretained(HelperController.shared).toOpaque()
    ) else {
        FileHandle.standardError.write(Data("[autocompute-helper] CGEventTap unavailable (check Accessibility permission)\n".utf8))
        return
    }
    let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
    CFRunLoopAddSource(CFRunLoopGetCurrent(), source, CFRunLoopMode.commonModes)
    CGEvent.tapEnable(tap: tap, enable: true)
}

// MARK: - Entry point: stdin reader thread + runloop for tap/annotations.

let controller = HelperController.shared
DispatchQueue.global(qos: .userInitiated).async {
    while let line = readLine() {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)
        if !trimmed.isEmpty { controller.handle(line: trimmed) }
    }
    exit(0)
}

_ = NSApplication.shared
installTakeoverTap()
CFRunLoopRun()
