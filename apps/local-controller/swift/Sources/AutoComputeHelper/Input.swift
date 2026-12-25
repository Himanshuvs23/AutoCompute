import CoreGraphics
import Foundation

/// Synthetic HID input. Every event is tagged with our magic user-data
/// value so the takeover tap can distinguish agent input from the human's.
enum InputService {
    static let tag: Int64 = 0xA1A9E47

    static func post(_ event: CGEvent) {
        event.setIntegerValueField(.eventSourceUserData, value: tag)
        event.post(tap: .cghidEventTap)
    }

    static func postSession(_ event: CGEvent) {
        event.setIntegerValueField(.eventSourceUserData, value: tag)
        event.post(tap: .cgSessionEventTap)
    }

    static func move(x: Double, y: Double) {
        guard let event = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved,
                                  mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left) else { return }
        post(event)
    }

    /// Smooth human-like glide from the current cursor position to (x, y):
    /// eased interpolation at ~60 Hz. Used before clicks/typing so the
    /// motion reads as deliberate control, never a teleport to a marker.
    static func moveSmooth(x: Double, y: Double) {
        let current = CGEvent(source: nil)?.location ?? CGPoint(x: x, y: y)
        let dx = x - current.x
        let dy = y - current.y
        let distance = (dx * dx + dy * dy).squareRoot()
        if distance < 1 { return }
        let steps = max(6, min(36, Int(distance / 18)))
        for i in 1...steps {
            let raw = Double(i) / Double(steps)
            let eased = raw * raw * (3 - 2 * raw)  // smoothstep
            move(x: current.x + dx * eased, y: current.y + dy * eased)
            Thread.sleep(forTimeInterval: 0.016)
        }
    }

    static func click(x: Double, y: Double, rightButton: Bool, double: Bool) {
        let point = CGPoint(x: x, y: y)
        let button: CGMouseButton = rightButton ? .right : .left
        let downType: CGEventType = rightButton ? .rightMouseDown : .leftMouseDown
        let upType: CGEventType = rightButton ? .rightMouseUp : .leftMouseUp
        let times = double ? 2 : 1
        for _ in 0..<times {
            if let down = CGEvent(mouseEventSource: nil, mouseType: downType, mouseCursorPosition: point, mouseButton: button) {
                post(down)
            }
            Thread.sleep(forTimeInterval: 0.01)
            if let up = CGEvent(mouseEventSource: nil, mouseType: upType, mouseCursorPosition: point, mouseButton: button) {
                post(up)
            }
            if double { Thread.sleep(forTimeInterval: 0.08) }
        }
    }

    static func drag(fromX: Double, fromY: Double, toX: Double, toY: Double, steps: Int) {
        let clamped = max(1, min(60, steps))
        if let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown,
                              mouseCursorPosition: CGPoint(x: fromX, y: fromY), mouseButton: .left) {
            post(down)
        }
        for i in 1...clamped {
            let t = Double(i) / Double(clamped)
            let x = fromX + (toX - fromX) * t
            let y = fromY + (toY - fromY) * t
            if let move = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDragged,
                                  mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left) {
                post(move)
            }
            Thread.sleep(forTimeInterval: 0.016)
        }
        if let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp,
                            mouseCursorPosition: CGPoint(x: toX, y: toY), mouseButton: .left) {
            post(up)
        }
    }

    /// Keycode map for ASCII typing (virtual keycodes + Shift for shifted chars).
    static let asciiKeycodes: [Character: (UInt16, Bool)] = {
        var map: [Character: (UInt16, Bool)] = [:]
        let lower: [(Character, UInt16)] = [
            ("a", 0), ("s", 1), ("d", 2), ("f", 3), ("h", 4), ("g", 5), ("z", 6), ("x", 7),
            ("c", 8), ("v", 9), ("b", 11), ("q", 12), ("w", 13), ("e", 14), ("r", 15), ("y", 16),
            ("t", 17), ("1", 18), ("2", 19), ("3", 20), ("4", 21), ("6", 22), ("5", 23),
            ("9", 25), ("7", 26), ("8", 28), ("0", 29), (" ", 49),
        ]
        for (ch, code) in lower { map[ch] = (code, false) }
        let shifted: [(Character, UInt16)] = [
            ("A", 0), ("S", 1), ("D", 2), ("F", 3), ("H", 4), ("G", 5), ("Z", 6), ("X", 7),
            ("C", 8), ("V", 9), ("B", 11), ("Q", 12), ("W", 13), ("E", 14), ("R", 15), ("Y", 16),
            ("T", 17), ("!", 18), ("@", 19), ("#", 20), ("$", 21), ("%", 22), ("^", 23),
            ("&", 26), ("*", 28), ("(", 29), (")", 25),
        ]
        for (ch, code) in shifted { map[ch] = (code, true) }
        map["-"] = (27, false); map["_"] = (27, true)
        map["="] = (24, false); map["+"] = (24, true)
        map["["] = (33, false); map["{"] = (33, true)
        map["]"] = (30, false); map["}"] = (30, true)
        map[";"] = (41, false); map[":"] = (41, true)
        map["'"] = (39, false); map["\""] = (39, true)
        map[","] = (43, false); map["<"] = (43, true)
        map["."] = (47, false); map[">"] = (47, true)
        map["/"] = (44, false); map["?"] = (44, true)
        map["\\"] = (42, false); map["|"] = (42, true)
        map["`"] = (50, false); map["~"] = (50, true)
        return map
    }()

    /// Serializes all typing: two writers can never interleave chars.
    static let typingLock = NSLock()

    @discardableResult
    static func typeText(_ text: String) -> Int {
        typingLock.lock()
        defer { typingLock.unlock() }
        return typeTextLocked(text, expectedBundleId: nil)
    }

    @discardableResult
    static func typeTextLocked(_ text: String, expectedBundleId: String?) -> Int {
        var count = 0
        for ch in text {
            // Per-character focus guard: if the frontmost app changed
            // (user grabbed control / another writer), stop immediately
            // instead of spraying the rest into the wrong window.
            if let expectedBundleId, !expectedBundleId.isEmpty {
                let front = AccessibilityService.frontmostAppInfo()
                let frontBundle = front["bundle_id"] as? String ?? ""
                if frontBundle != expectedBundleId { return -2 }
            }
            // Human-like pacing: ~35-70ms between chars (deterministic
            // pseudo-variation, no randomness), spaces slightly faster.
            let pause: TimeInterval = (ch == " ") ? 0.02 : 0.035 + 0.008 * Double(count % 5)
            defer { Thread.sleep(forTimeInterval: pause) }
            if ch == "\n" || ch == "\r" {
                for keyDown in [true, false] {
                    if let event = CGEvent(keyboardEventSource: nil, virtualKey: 36, keyDown: keyDown) {
                        post(event)
                    }
                }
                count += 1
                continue
            }
            if let (code, needsShift) = asciiKeycodes[ch] {
                for keyDown in [true, false] {
                    guard let event = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: keyDown) else { continue }
                    if needsShift { event.flags = .maskShift }
                    post(event)
                }
                count += 1
                continue
            }
            // Non-ASCII: unicode fallback
            for scalar in String(ch).unicodeScalars {
                var chars = Array(String(scalar).utf16)
                for keyDown in [true, false] {
                    guard let event = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: keyDown) else { continue }
                    event.keyboardSetUnicodeString(stringLength: chars.count, unicodeString: &chars)
                    post(event)
                }
                count += 1
            }
        }
        return count
    }

    static let keycodes: [String: UInt16] = [
        "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
        "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17,
        "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "9": 25, "7": 26, "8": 28, "0": 29,
        "return": 36, "enter": 36, "tab": 48, "space": 49, "delete": 51, "backspace": 51, "esc": 53, "escape": 53,
        "left": 123, "right": 124, "down": 125, "up": 126,
        "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97,
    ]

    @discardableResult
    static func hotkey(_ keys: [String]) -> [String] {
        var flags: CGEventFlags = []
        var codes: [UInt16] = []
        var pressed: [String] = []
        for raw in keys {
            let key = raw.lowercased()
            switch key {
            case "cmd", "command": flags.insert(.maskCommand); pressed.append(raw)
            case "shift": flags.insert(.maskShift); pressed.append(raw)
            case "option", "alt": flags.insert(.maskAlternate); pressed.append(raw)
            case "control", "ctrl": flags.insert(.maskControl); pressed.append(raw)
            default:
                if let code = keycodes[key] { codes.append(code); pressed.append(raw) }
            }
        }
        for code in codes {
            if let down = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true) {
                down.flags = flags
                post(down)
            }
        }
        for code in codes.reversed() {
            if let up = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false) {
                up.flags = flags
                post(up)
            }
        }
        return pressed
    }

    static func scroll(dx: Int, dy: Int) {
        guard let event = CGEvent(scrollWheelEvent2Source: nil, units: .line,
                                  wheelCount: 2, wheel1: Int32(-dy), wheel2: Int32(-dx), wheel3: 0) else { return }
        post(event)
    }
}


extension InputService {
    /// Atomic verified typing into the first editable element of the
    /// intended app. Sequence (all inside one helper call so no other
    /// app can interleave):
    /// activate intended app -> settle -> AX-focus editable ->
    /// verify focused element belongs to the intended app -> type
    /// char-by-char with per-char frontmost re-check (abort on flip).
    /// Returns typed count, or -1 (refused: focus not verified).
    @discardableResult
    static func clickAndType(text: String, expectedBundleId: String? = nil) -> Int {
        let ownerBundle = (expectedBundleId?.isEmpty == false)
            ? (expectedBundleId ?? "")
            : (AccessibilityService.frontmostAppInfo()["bundle_id"] as? String ?? "")
        if !ownerBundle.isEmpty {
            _ = AccessibilityService.activate(bundleId: ownerBundle, name: nil)
            let deadline = Date().addingTimeInterval(2.0)
            while Date() < deadline {
                let front = AccessibilityService.frontmostAppInfo()["bundle_id"] as? String ?? ""
                if front == ownerBundle { break }
                Thread.sleep(forTimeInterval: 0.1)
            }
        }
        // Click into the visible text area (top-left inset): this is what
        // actually establishes keyboard focus in rich-text editors.
        // AX programmatic focus alone does not stick in Notes.
        if let bounds = AccessibilityService.firstTextAreaBounds() {
            move(x: bounds.minX + min(80, bounds.width / 4),
                 y: bounds.minY + min(bounds.height, 60) / 2)
            click(x: bounds.minX + min(80, bounds.width / 4),
                  y: bounds.minY + min(bounds.height, 60) / 2,
                  rightButton: false, double: false)
            Thread.sleep(forTimeInterval: 0.35)
            // The click may have activated an overlapping window; restore.
            if !ownerBundle.isEmpty {
                _ = AccessibilityService.activate(bundleId: ownerBundle, name: nil)
                Thread.sleep(forTimeInterval: 0.35)
            }
        }
        for _attempt in 0..<2 {
            _ = AccessibilityService.focusFirstEditable()
            Thread.sleep(forTimeInterval: 0.3)
            if AccessibilityService.focusedRoleInApp(bundleId: ownerBundle) != nil
                || AccessibilityService.focusedEditableInfo()?.bundleId == ownerBundle {
                return typeTextLocked(text, expectedBundleId: ownerBundle)
            }
            if !ownerBundle.isEmpty {
                _ = AccessibilityService.activate(bundleId: ownerBundle, name: nil)
                Thread.sleep(forTimeInterval: 0.4)
            }
        }
        // Last resort: if the click landed focus (can't always read it
        // back via AX), still refuse — never spray unverified keys.
        return -1
    }
}
extension InputService {
    /// Atomic: activate app (already frontmost assumed by caller flow),
    /// set keyboard focus on the first editable element, then type —
    /// all in one helper call so no other app can steal focus in between.
    /// Verified typing: returns -1 if refusal (wrong app frontmost or no
    /// editable focus) — keystrokes are NEVER sprayed into whatever app
    /// happens to be frontmost.
    @discardableResult
    static func verifiedType(_ text: String, expectedBundleId: String?) -> Int {
        if let expectedBundleId, !expectedBundleId.isEmpty {
            let front = AccessibilityService.frontmostAppInfo()
            let frontBundle = front["bundle_id"] as? String ?? ""
            if frontBundle != expectedBundleId { return -1 }
        }
        _ = AccessibilityService.focusFirstEditable()
        Thread.sleep(forTimeInterval: 0.15)
        guard AccessibilityService.focusedEditableInfo() != nil else { return -1 }
        return typeTextLocked(text, expectedBundleId: expectedBundleId)
    }

    @discardableResult
    static func focusAndType(_ text: String) -> Int {
        return verifiedType(text, expectedBundleId: nil)
    }
}
