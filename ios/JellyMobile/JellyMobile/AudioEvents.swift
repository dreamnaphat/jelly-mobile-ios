import AVFoundation
import Combine

/// What the system tells about calls, plugs and unplugs, delivered on the main queue.
enum AudioEvents {
    static let interruptions = NotificationCenter.default
        .publisher(for: AVAudioSession.interruptionNotification).receive(on: DispatchQueue.main)
    static let routeChanges = NotificationCenter.default
        .publisher(for: AVAudioSession.routeChangeNotification).receive(on: DispatchQueue.main)

    static let interruptedText = "มีสายเข้าหรือแอปอื่นใช้เสียง ลองพูดใหม่อีกครั้ง"
    static let deviceText = "ไมค์หรือลำโพงเปลี่ยน ลองพูดใหม่อีกครั้ง"

    static func interruption(_ note: Notification) -> AVAudioSession.InterruptionType? {
        (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt).flatMap(AVAudioSession.InterruptionType.init(rawValue:))
    }

    /// Something was plugged in or out. Our own changes to the session also arrive as route changes.
    static func deviceChanged(_ note: Notification) -> Bool {
        guard let raw = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
              let reason = AVAudioSession.RouteChangeReason(rawValue: raw) else { return false }
        return reason == .newDeviceAvailable || reason == .oldDeviceUnavailable
    }
}
