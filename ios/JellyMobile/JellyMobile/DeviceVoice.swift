import AVFoundation

/// Speech made on this device. One thing at a time.
@MainActor
final class DeviceVoice: NSObject, AVSpeechSynthesizerDelegate {
    private let synth = AVSpeechSynthesizer()
    private var current: AVSpeechUtterance?
    private var waiter: CheckedContinuation<Void, Never>?

    /// A better voice when one has been downloaded in the system settings, otherwise the standard one.
    static var chinese: AVSpeechSynthesisVoice? {
        AVSpeechSynthesisVoice.speechVoices()
            .filter { $0.language == "zh-CN" && $0.quality != .default }
            .max { $0.quality.rawValue < $1.quality.rawValue }
            ?? AVSpeechSynthesisVoice(language: "zh-CN")
    }

    override init() {
        super.init()
        synth.delegate = self
    }

    /// Returns when the last sound has been heard, or at `stop`.
    func say(_ text: String, _ voice: AVSpeechSynthesisVoice) async {
        stop()
        let utterance = AVSpeechUtterance(string: text)
        utterance.voice = voice
        current = utterance
        await withCheckedContinuation { c in
            waiter = c
            synth.speak(utterance)
        }
    }

    func stop() {
        guard current != nil else { return }
        synth.stopSpeaking(at: .immediate)
        done()
    }

    private func done() {
        current = nil
        waiter?.resume()
        waiter = nil
    }

    /// A late message about an utterance that was stopped must not end the next one.
    private nonisolated func ended(_ utterance: AVSpeechUtterance) {
        let id = ObjectIdentifier(utterance)
        Task { @MainActor in
            if let current = self.current, ObjectIdentifier(current) == id { self.done() }
        }
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        ended(utterance)
    }

    nonisolated func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        ended(utterance)
    }
}
