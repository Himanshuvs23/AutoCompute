import AppKit
import Foundation

/// Annotation overlay: draws the agent's intended target (highlight box +
/// label) on top of the screen so the human sees intent before the click.
/// All window work is main-actor isolated; callers use the nonisolated
/// `show`/`clear` wrappers.
final class Annotator: @unchecked Sendable {
    private var window: NSWindow?
    private var view: AnnotateView?
    private var hideWork: DispatchWorkItem?

    func show(x: Double, y: Double, width: Double, height: Double,
              label: String, color: String?, durationMs: Int) {
        Task { @MainActor [weak self] in
            self?.showOnMain(x: x, y: y, width: width, height: height,
                             label: label, color: color, durationMs: durationMs)
        }
    }

    @MainActor
    private func showOnMain(x: Double, y: Double, width: Double, height: Double,
                            label: String, color: String?, durationMs: Int) {
        guard let screen = NSScreen.main else { return }
        if window == nil {
            let win = NSWindow(contentRect: screen.frame, styleMask: [.borderless],
                               backing: .buffered, defer: false)
            win.level = .screenSaver
            win.backgroundColor = .clear
            win.isOpaque = false
            win.ignoresMouseEvents = true
            win.hasShadow = false
            let v = AnnotateView(frame: NSRect(origin: .zero, size: screen.frame.size))
            v.wantsLayer = true
            win.contentView = v
            window = win
            view = v
        }
        view?.cgRect = CGRect(x: x, y: y, width: width, height: height)
        view?.label = label
        view?.strokeColor = (color == "red") ? .systemRed : (color == "amber") ? .systemOrange : .systemGreen
        view?.needsDisplay = true
        window?.orderFrontRegardless()

        hideWork?.cancel()
        let work = DispatchWorkItem { [weak self] in
            MainActor.assumeIsolated { self?.window?.orderOut(nil) }
        }
        hideWork = work
        let delay = max(0.1, Double(max(50, durationMs)) / 1000.0)
        DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: work)
    }

    func clear() {
        Task { @MainActor [weak self] in
            self?.hideWork?.cancel()
            self?.window?.orderOut(nil)
        }
    }
}

/// Custom-drawn annotation surface (transparent window content).
final class AnnotateView: NSView {
    var cgRect: CGRect = .zero  // CG points, top-left origin
    var label: String = ""
    var strokeColor: NSColor = .systemGreen

    override func draw(_ dirtyRect: NSRect) {
        guard cgRect.width > 0, cgRect.height > 0 else { return }
        let flippedY = bounds.height - (cgRect.origin.y + cgRect.height)
        let rect = CGRect(x: cgRect.origin.x, y: flippedY, width: cgRect.width, height: cgRect.height)
        let path = NSBezierPath(roundedRect: rect, xRadius: 8, yRadius: 8)
        strokeColor.withAlphaComponent(0.95).setStroke()
        strokeColor.withAlphaComponent(0.14).setFill()
        path.lineWidth = 3
        path.fill()
        path.stroke()

        if !label.isEmpty {
            let font = NSFont.systemFont(ofSize: 12, weight: .semibold)
            let attrs: [NSAttributedString.Key: Any] = [
                .font: font,
                .foregroundColor: NSColor.white,
            ]
            let textSize = (label as NSString).size(withAttributes: attrs)
            let labelRect = CGRect(x: rect.minX, y: max(0, rect.minY - textSize.height - 8),
                                   width: textSize.width + 16, height: textSize.height + 8)
            NSColor.black.withAlphaComponent(0.82).setFill()
            NSBezierPath(roundedRect: labelRect, xRadius: 6, yRadius: 6).fill()
            (label as NSString).draw(at: NSPoint(x: labelRect.minX + 8, y: labelRect.minY + 4), withAttributes: attrs)
        }
    }
}
