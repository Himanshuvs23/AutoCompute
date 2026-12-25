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
    /// Single-writer queue: tap callbacks enqueue here and return instantly
    /// (a blocking tap callback stalls system input + capture).
    private let emitQueue = DispatchQueue(label: "com.autocompute.helper.emit", qos: .userInitiated)
    let annotator = Annotator()
    var lastSynthetic: (x: Double, y: Double)?
    private var grabEmitted = false
    /// Untagged moves seen since the last tagged/synthetic event. A single
    /// stray move (cursor settle, other-app noise) must not seize control;
    /// only sustained fighting motion does.
    private var consecutivePhysicalMoves = 0
    private static let fightThresholdPx = 25.0
    private static let fightMoveCount = 3
    /// Human-control state machine:
    /// - `.agent`  — agent is executing; physical input may seize control.
    /// - `.human`  — user has seized control; synthetic input is paused
    ///   (commands are refused until `resume_agent`).
    /// - `.idle`   — nothing running; tap stays silent.
    enum ControlState { case idle, agent, human }
    private(set) var controlState: ControlState = .idle
    private var lastTakeoverEmitAt: TimeInterval = 0
    private var activityGeneration = 0
    private var lastSyntheticKeyAt: TimeInterval = 0
    private var pendingPhysicalKeys = 0
    private var firstPendingKeyAt: TimeInterval = 0
    var agentActive: Bool { controlState == .agent }

    func noteActivity() {
        // HARD LATCH: once the human seizes control, the agent can never
        // retake it implicitly. Only an explicit resume_agent command
        // (user clicks Resume / pill) returns control.
        guard controlState != .human else { return }
        controlState = .agent
        activityGeneration += 1
        let generation = activityGeneration
        DispatchQueue.global().asyncAfter(deadline: .now() + 3) { [weak self] in
            guard let self, self.activityGeneration == generation,
                  self.controlState == .agent else { return }  // .human is sticky
            self.controlState = .idle
        }
    }

    func seizeControl(reason: String, x: Double, y: Double) {
        let now = Date().timeIntervalSince1970
        guard now - lastTakeoverEmitAt > 0.5 else { return }  // debounce burst
        lastTakeoverEmitAt = now
        controlState = .human
        emit(["type": "takeover", "reason": reason, "x": x, "y": y])
    }
    /// Hold-to-talk: (ctrlDown, spaceDown) fed from key events in the tap.
    var onTalkKey: ((Bool, Bool) -> Void)?

    func emit(_ object: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: object, options: []),
              var text = String(data: data, encoding: .utf8)
        else { return }
        text += "\n"
        guard let outData = text.data(using: .utf8) else { return }
        emitQueue.async {
            self.emitLock.lock()
            FileHandle.standardOutput.write(outData)
            self.emitLock.unlock()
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
        consecutivePhysicalMoves = 0
    }

    func handleTap(type: CGEventType, event: CGEvent, tap: CFMachPort? = nil) {
        // Tap lifecycle events: re-arm immediately (system disabled us
        // for slowness) instead of silently losing takeover detection.
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
            return
        }
        let tag = event.getIntegerValueField(.eventSourceUserData)
        let loc = event.location

        // Our own synthetic input (tagged 0xA1A9E47): track position and
        // stay silent — including clicks, drags, scrolls and typing that
        // travel through AX-set/keycode paths.
        if tag == AGENT_TAG {
            switch type {
            case .mouseMoved, .leftMouseDown, .rightMouseDown, .leftMouseDragged, .leftMouseUp, .rightMouseUp:
                noteSynthetic(x: loc.x, y: loc.y)
            default:
                consecutivePhysicalMoves = 0
                if type == .keyDown || type == .keyUp {
                    lastSyntheticKeyAt = Date().timeIntervalSince1970
                    pendingPhysicalKeys = 0
                }
            }
            return
        }

        guard agentActive else { return }

        // Ctrl+Space hold detection (virtual keycode 49 = Space).
        // Talk keys are dictation controls, never takeover triggers.
        if type == .keyDown || type == .keyUp {
            let keycode = event.getIntegerValueField(.keyboardEventKeycode)
            if keycode == 49 {
                let flags = event.flags
                let ctrl = flags.contains(.maskControl)
                onTalkKey?(ctrl, type == .keyDown)
                emit(["type": "talk_key", "ctrl": ctrl, "space_down": type == .keyDown])
                return
            }
        }

        switch type {
        case .mouseMoved:
            if loc.y < 8 && !(lastSynthetic.map { abs(loc.y - $0.y) < Self.fightThresholdPx } ?? false) {
                seizeControl(reason: "hover_plane", x: loc.x, y: loc.y)
                return
            }
            guard let last = lastSynthetic, !grabEmitted else { return }
            let dx = loc.x - last.x
            let dy = loc.y - last.y
            if (dx * dx + dy * dy).squareRoot() > Self.fightThresholdPx {
                consecutivePhysicalMoves += 1
                if consecutivePhysicalMoves >= Self.fightMoveCount {
                    grabEmitted = true
                    seizeControl(reason: "physical_mouse", x: loc.x, y: loc.y)
                }
            }
        case .leftMouseDown, .rightMouseDown:
            // A click seizes control only if the cursor is far from where
            // the agent last placed it (a deliberate grab, not a settle
            // click near the agent's own target).
            if let last = lastSynthetic {
                let dx = loc.x - last.x
                let dy = loc.y - last.y
                if (dx * dx + dy * dy).squareRoot() <= Self.fightThresholdPx {
                    return
                }
            }
            seizeControl(reason: "physical_mouse", x: loc.x, y: loc.y)
        case .keyDown:
            // Keyboard takeover needs a deliberate human burst: >=3
            // untagged keydowns spanning >400ms with no synthetic keys
            // interleaved. Harness/echo noise (1-2 events) never seizes.
            let now = Date().timeIntervalSince1970
            if now - lastSyntheticKeyAt < 0.35 {
                pendingPhysicalKeys = 0
                return
            }
            if pendingPhysicalKeys == 0 { firstPendingKeyAt = now }
            pendingPhysicalKeys += 1
            if pendingPhysicalKeys >= 3 && now - firstPendingKeyAt > 0.4 {
                pendingPhysicalKeys = 0
                seizeControl(reason: "physical_keyboard", x: loc.x, y: loc.y)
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

        // Human holds control: refuse all synthetic input until resume_agent.
        let inputCommands: Set<String> = ["mouse_move", "mouse_click", "mouse_drag", "click_and_type",
                                          "type_into_frontmost", "type_text", "hotkey", "scroll",
                                          "set_text_value"]
        if controlState == .human, inputCommands.contains(cmd) {
            respond(id: id, ok: false, error: "human_has_control",
                    message: "User has taken control; synthetic input paused until resume_agent")
            return
        }

        switch cmd {
        case "resume_agent":
            controlState = .agent
            noteActivity()
            respond(id: id, ok: true, result: ["control": "agent"])
        case "diagnose_focus":
            // raw focused-attribute probe for focus debugging
            let rawFocus = AccessibilityService.rawFocusedProbe()
            let front = AccessibilityService.frontmostAppInfo()
            let focused = AccessibilityService.focusedEditableInfo()
            let inNotes = AccessibilityService.focusedRoleInApp(bundleId: "com.apple.Notes")
            respond(id: id, ok: true, result: [
                "front_bundle": front["bundle_id"] as? String ?? "",
                "focused_front_role": focused?.role ?? NSNull(),
                "focused_notes_role": inNotes ?? NSNull(),
                "raw_focused": rawFocus,
            ])
        case "control_state":
            let label = controlState == .agent ? "agent" : controlState == .human ? "human" : "idle"
            respond(id: id, ok: true, result: ["control": label])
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
            // Synchronous capture on the reader thread: no Swift-concurrency
            // continuation to leak when the event tap floods the runloop.
            do {
                let result = try CaptureService.captureSync(maxWidth: maxWidth)
                respond(id: id, ok: true, result: result)
            } catch CaptureError.permissionDenied {
                respond(id: id, ok: false, error: "permission_denied",
                        message: "Grant Screen Recording permission to AutoComputeHelper")
            } catch {
                respond(id: id, ok: false, error: "internal_error",
                        message: "\(error.localizedDescription)")
            }
        case "set_text_value":
            noteActivity()
            let setOk = AccessibilityService.setFirstEditableValue(str("text"))
            respond(id: id, ok: true, result: ["set": setOk])
        case "focus_text":
            noteActivity()
            let focused = AccessibilityService.focusFirstEditable()
            respond(id: id, ok: true, result: ["focused": focused])
        case "ax_tree":
            let maxNodes = Int(num("max_nodes")) > 0 ? Int(num("max_nodes")) : 400
            let maxDepth = Int(num("max_depth")) > 0 ? Int(num("max_depth")) : 7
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
            noteActivity()
            let x = num("x"), y = num("y")
            noteSynthetic(x: x, y: y)
            if (args["smooth"] as? Bool) ?? false {
                InputService.moveSmooth(x: x, y: y)
            } else {
                InputService.move(x: x, y: y)
            }
            emit(["type": "cursor", "x": x, "y": y, "label": str("label"), "state": "acting"])
            respond(id: id, ok: true, result: ["moved": true])
        case "mouse_click":
            noteActivity()
            let x = num("x"), y = num("y")
            noteSynthetic(x: x, y: y)
            InputService.click(x: x, y: y, rightButton: str("button") == "right",
                               double: (args["double"] as? Bool) ?? false)
            emit(["type": "cursor", "x": x, "y": y, "label": str("label"), "state": "acting"])
            respond(id: id, ok: true, result: ["clicked": true])
        case "mouse_drag":
            noteActivity()
            let fx = num("from_x"), fy = num("from_y")
            noteSynthetic(x: fx, y: fy)
            InputService.drag(fromX: fx, fromY: fy, toX: num("to_x"), toY: num("to_y"),
                              steps: Int(num("steps")) > 0 ? Int(num("steps")) : 12)
            noteSynthetic(x: num("to_x"), y: num("to_y"))
            respond(id: id, ok: true, result: ["dragged": true])
        case "click_and_type":
            noteActivity()
            if controlState == .human {
                respond(id: id, ok: false, error: "human_has_control",
                        message: "User has taken control; typing paused until resume_agent")
                break
            }
            let expectedBundle = (args["expected_bundle_id"] as? String) ?? ""
            let typedClick = InputService.clickAndType(
                text: str("text"),
                expectedBundleId: expectedBundle.isEmpty ? nil : expectedBundle)
            if typedClick < 0 {
                respond(id: id, ok: false, error: "focus_not_verified",
                        message: "Refused to type: editable focus is not on the intended app")
            } else {
                respond(id: id, ok: true, result: ["typed": typedClick])
            }
        case "type_into_frontmost":
            noteActivity()
            let expected = (args["expected_bundle_id"] as? String) ?? ""
            let typedCount = InputService.verifiedType(str("text"), expectedBundleId: expected.isEmpty ? nil : expected)
            if typedCount < 0 {
                respond(id: id, ok: false, error: "focus_not_verified",
                        message: "Refused to type: editable focus is not on the intended app")
            } else {
                respond(id: id, ok: true, result: ["typed": typedCount])
            }
        case "type_text":
            noteActivity()
            let text = str("text")
            let typed = InputService.typeText(text)
            respond(id: id, ok: true, result: ["typed": typed])
        case "hotkey":
            noteActivity()
            let keys = (args["keys"] as? [String]) ?? []
            let pressed = InputService.hotkey(keys)
            respond(id: id, ok: true, result: ["pressed": pressed])
        case "scroll":
            noteActivity()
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
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            // Re-arm immediately; the system disabled us for slowness.
            return Unmanaged.passUnretained(event)
        }
        controller.handleTap(type: type, event: event, tap: nil)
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
