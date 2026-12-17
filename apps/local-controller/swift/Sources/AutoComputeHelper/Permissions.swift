import ApplicationServices
import AVFoundation
import CoreGraphics
import Foundation
import Speech

/// macOS TCC permission statuses + prompts (Screen Recording, Accessibility,
/// Microphone, Speech Recognition). The helper must be granted these by the
/// user once, from System Settings; we only report/request, never bypass.
enum PermissionService {
    static func speechStatusString(_ status: SFSpeechRecognizerAuthorizationStatus) -> String {
        switch status {
        case .authorized: return "granted"
        case .denied, .restricted: return "denied"
        case .notDetermined: return "not_determined"
        @unknown default: return "unknown"
        }
    }

    static func statusString(_ status: AVAuthorizationStatus) -> String {
        switch status {
        case .authorized: return "granted"
        case .denied, .restricted: return "denied"
        case .notDetermined: return "not_determined"
        @unknown default: return "unknown"
        }
    }

    static func statuses() -> [String: Any] {
        return [
            "screen_recording": CGPreflightScreenCaptureAccess() ? "granted" : "denied",
            "accessibility": AXIsProcessTrusted() ? "granted" : "denied",
            "microphone": statusString(AVCaptureDevice.authorizationStatus(for: .audio)),
            "speech_recognition": speechStatusString(SFSpeechRecognizer.authorizationStatus()),
        ]
    }

    static func requestAll() {
        _ = CGRequestScreenCaptureAccess()
        let promptKey = "AXTrustedCheckOptionPrompt"  // kAXTrustedCheckOptionPrompt value
        _ = AXIsProcessTrustedWithOptions([promptKey: true] as CFDictionary)
        AVCaptureDevice.requestAccess(for: .audio) { _ in }
        SFSpeechRecognizer.requestAuthorization { _ in }
    }
}
