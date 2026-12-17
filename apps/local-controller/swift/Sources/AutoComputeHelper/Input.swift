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

    static func move(x: Double, y: Double) {
        guard let event = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved,
                                  mouseCursorPosition: CGPoint(x: x, y: y), mouseButton: .left) else { return }
        post(event)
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

    @discardableResult
    static func typeText(_ text: String) -> Int {
        var count = 0
        for scalar in text.unicodeScalars {
            let s = String(scalar)
            for keyDown in [true, false] {
                guard let event = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: keyDown) else { continue }
                var chars = Array(s.utf16)
                event.keyboardSetUnicodeString(stringLength: chars.count, unicodeString: &chars)
                post(event)
            }
            count += 1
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
