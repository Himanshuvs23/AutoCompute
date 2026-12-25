import CoreGraphics
import Foundation
import ImageIO
import ScreenCaptureKit
import UniformTypeIdentifiers

enum CaptureError: LocalizedError {
    case permissionDenied
    case noDisplay
    var errorDescription: String? {
        switch self {
        case .permissionDenied: return "screen recording permission denied"
        case .noDisplay: return "no display available"
        }
    }
}

/// ScreenCaptureKit screenshot of the main display as JPEG.
/// Sensitive frontmost apps are blocked *before* capture, so no pixels of
/// password managers / banking windows ever leave the helper.
///
/// Threading (hard-won): `capture()` uses the async SCK APIs on a detached
/// task. Do NOT wrap it in checked continuations resumed from handler
/// queues (dispatch_assert_queue traps) and do NOT bridge via the main
/// runloop while the event tap is installed (tap flood starves it).
/// The tap itself never blocks (async emit queue), so detached capture
/// completes reliably alongside it.
enum CaptureService {
    static func capture(maxWidth: Int = 1600) async throws -> [String: Any] {
        guard CGPreflightScreenCaptureAccess() else { throw CaptureError.permissionDenied }

        let front = AccessibilityService.frontmostAppInfo()
        let bundle = front["bundle_id"] as? String ?? ""
        let title = front["window_title"] as? String ?? ""
        if SecurityService.isSensitive(bundleId: bundle, title: title) {
            return [
                "blocked_sensitive_app": true,
                "screenshot_b64": NSNull(),
                "active_app": front["name"] ?? "",
                "window_title": "[blocked: sensitive app]",
            ]
        }

        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) ?? content.displays.first else {
            throw CaptureError.noDisplay
        }
        let filter = SCContentFilter(display: display, excludingWindows: [])
        let config = SCStreamConfiguration()
        let pixelWidth = max(1, display.width)
        let pixelHeight = max(1, display.height)
        let targetWidth = min(maxWidth, pixelWidth)
        let scaleFactor = Double(targetWidth) / Double(pixelWidth)
        config.width = targetWidth
        config.height = max(1, Int(Double(pixelHeight) * scaleFactor))
        config.showsCursor = false

        let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
        guard let jpeg = jpegData(from: image, quality: 0.75) else {
            throw CaptureError.noDisplay
        }
        return [
            "blocked_sensitive_app": false,
            "screenshot_b64": jpeg.base64EncodedString(),
            "width_px": image.width,
            "height_px": image.height,
            "display_width_pt": display.width,
            "display_height_pt": display.height,
            "scale": Double(image.width) / Double(display.width),
            "active_app": front["name"] ?? "",
            "bundle_id": bundle,
            "window_title": title,
        ]
    }

    /// Synchronous bridge for the IPC reader thread (detached task + semaphore).
    static func captureSync(maxWidth: Int = 1600) throws -> [String: Any] {
        final class Box: @unchecked Sendable {
            var dict: [String: Any]?
            var error: Error?
            func set(_ dict: [String: Any]) { self.dict = dict }
            func fail(_ error: Error) { self.error = error }
        }
        let semaphore = DispatchSemaphore(value: 0)
        let box = Box()
        let work: @Sendable () async -> Void = {
            do {
                box.set(try await capture(maxWidth: maxWidth))
            } catch {
                box.fail(error)
            }
            semaphore.signal()
        }
        Task.detached(priority: .userInitiated, operation: work)
        _ = semaphore.wait(timeout: .now() + 25)
        if let error = box.error { throw error }
        guard let dict = box.dict else { throw CaptureError.noDisplay }
        return dict
    }

    static func jpegData(from image: CGImage, quality: CGFloat) -> Data? {
        let data = NSMutableData()
        guard let destination = CGImageDestinationCreateWithData(data as CFMutableData, UTType.jpeg.identifier as CFString, 1, nil) else {
            return nil
        }
        let options: [CFString: Any] = [kCGImageDestinationLossyCompressionQuality: quality]
        CGImageDestinationAddImage(destination, image, options as CFDictionary)
        guard CGImageDestinationFinalize(destination) else { return nil }
        return data as Data
    }
}
