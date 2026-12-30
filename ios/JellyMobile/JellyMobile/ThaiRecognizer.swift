import AVFoundation
import Speech

/// Thai speech to text on this device only: clinic audio must never go to Apple.
/// `make` returns nil when the device cannot do that, and the audio goes to our own Mac instead.
final class ThaiRecognizer: @unchecked Sendable {
    private let recognizer: SFSpeechRecognizer
    private let request = SFSpeechAudioBufferRecognitionRequest()
    private var task: SFSpeechRecognitionTask?
    private let lock = NSLock()
    private var outcome: Result<String, Error>?
    private var waiter: CheckedContinuation<String, Error>?
    private var released = false
    private var early = false

    /// Asks for permission the first time.
    @discardableResult
    static func authorize() async -> Bool {
        let status = await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) }
        }
        return status == .authorized
    }

    static func make() async -> ThaiRecognizer? {
        guard await authorize(),
              let recognizer = SFSpeechRecognizer(locale: Locale(identifier: "th-TH")),
              recognizer.isAvailable, recognizer.supportsOnDeviceRecognition else { return nil }
        return ThaiRecognizer(recognizer)
    }

    private init(_ recognizer: SFSpeechRecognizer) {
        self.recognizer = recognizer
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = false
        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            if let result, result.isFinal {
                self?.settle(.success(result.bestTranscription.formattedString))
            } else if let error {
                self?.settle(.failure(error))
            }
        }
    }

    private func settle(_ result: Result<String, Error>) {
        let waiting = lock.withLock { () -> CheckedContinuation<String, Error>? in
            guard outcome == nil else { return nil }
            outcome = result
            early = !released
            defer { waiter = nil }
            return waiter
        }
        waiting?.resume(with: result)
    }

    /// It finished before the button was released, so the end of the sentence is missing.
    var endedEarly: Bool { lock.withLock { early } }

    func feed(_ buffer: AVAudioPCMBuffer) { request.append(buffer) }

    func finish() async throws -> String {
        lock.withLock { released = true }
        request.endAudio()
        let timer = Task { [weak self] in
            try await Task.sleep(for: .seconds(8))
            self?.settle(.failure(ServerError.message("ถอดเสียงบนเครื่องนานเกินไป")))
            self?.task?.cancel()
        }
        defer { timer.cancel() }
        return try await withCheckedThrowingContinuation { c in
            let done = lock.withLock { () -> Result<String, Error>? in
                if outcome == nil { waiter = c }
                return outcome
            }
            if let done { c.resume(with: done) }
        }
    }

    func cancel() { task?.cancel() }
}
