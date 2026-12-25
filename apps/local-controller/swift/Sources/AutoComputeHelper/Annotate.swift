import AppKit
import Foundation

/// DEPRECATED: on-screen annotation markers were removed (the agent
/// cursor gliding to the target shows intent; markers read as bugs).
/// Kept only for manual `annotate` debugging commands.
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
        let delay = min(0.3, max(0.08, Double(max(50, durationMs)) / 1000.0))  // hard cap: intent flash only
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
        // Intent marker: four corner brackets only (no filled block) so the
        // underlying UI stays readable while the click lands.
        let arm: CGFloat = 14
        let paths = NSBezierPath()
        let corners: [(CGPoint, CGPoint, CGPoint)] = [
            (rect.origin, NSPoint(x: rect.minX + arm, y: rect.minY), NSPoint(x: rect.minX, y: rect.minY + arm)),
            (NSPoint(x: rect.maxX, y: rect.minY), NSPoint(x: rect.maxX - arm, y: rect.minY), NSPoint(x: rect.maxX, y: rect.minY + arm)),
            (NSPoint(x: rect.minX, y: rect.maxY), NSPoint(x: rect.minX + arm, y: rect.maxY), NSPoint(x: rect.minX, y: rect.maxY - arm)),
            (NSPoint(x: rect.maxX, y: rect.maxY), NSPoint(x: rect.maxX - arm, y: rect.maxY), NSPoint(x: rect.maxX, y: rect.maxY - arm)),
        ]
        for (corner, hEnd, vEnd) in corners {
            paths.move(to: hEnd)
            paths.line(to: corner)
            paths.line(to: vEnd)
        }
        strokeColor.withAlphaComponent(0.9).setStroke()
        paths.lineWidth = 2.5
        paths.lineCapStyle = .round
        paths.stroke()

        if !label.isEmpty {
            let font = NSFont.systemFont(ofSize: 11, weight: .semibold)
            let attrs: [NSAttributedString.Key: Any] = [
                .font: font,
                .foregroundColor: NSColor.white,
            ]
            let textSize = (label as NSString).size(withAttributes: attrs)
            let labelRect = CGRect(x: rect.minX, y: max(0, rect.minY - textSize.height - 8),
                                   width: textSize.width + 14, height: textSize.height + 6)
            NSColor.black.withAlphaComponent(0.78).setFill()
            NSBezierPath(roundedRect: labelRect, xRadius: 6, yRadius: 6).fill()
            (label as NSString).draw(at: NSPoint(x: labelRect.minX + 7, y: labelRect.minY + 3), withAttributes: attrs)
        }
    }
}
