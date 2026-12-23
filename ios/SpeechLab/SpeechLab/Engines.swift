import AVFoundation
import Speech

/// Which recognizer a take is run through. Only on-device paths: the point of
/// this lab is question 7 (Thai clinic audio must not leave the phone).
enum EngineKind: String, CaseIterable, Identifiable {
    case dictation = "DictationTranscriber"
    case speech = "SpeechTranscriber"
    case sfOnDevice = "SFSpeechRecognizer (on-device)"
    var id: String { rawValue }
}

enum LabError: LocalizedError {
    case unsupported(String)
    case noFormat
    var errorDescription: String? {
        switch self {
        case .unsupported(let s): return "ใช้ไม่ได้: \(s)"
        case .noFormat: return "หา audio format ที่โมเดลรับไม่ได้"
        }
    }
}

/// One take = audio pushed in while the button is held, then `finish()` on release.
protocol Recognizer: AnyObject, Sendable {
    func feed(_ buffer: AVAudioPCMBuffer)
    func finish() async throws -> String
}

// MARK: - Microphone

/// Owns AVAudioEngine. The tap runs on an audio thread, so nothing here is MainActor.
final class Mic: @unchecked Sendable {
    private var engine = AVAudioEngine()
    private let lock = NSLock()
    private var sink: Recognizer?
    private(set) var seconds: Double = 0

    var inputFormat: AVAudioFormat { engine.inputNode.outputFormat(forBus: 0) }

    /// Call before reading `inputFormat`: until the session can record, the input
    /// node may report 0 Hz, and installing a tap with that format crashes. A new
    /// engine each take, because the voice tab changes the session category.
    func activate() throws {
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetoothHFP])
        try session.setActive(true)
        engine = AVAudioEngine()
        guard inputFormat.sampleRate > 0, inputFormat.channelCount > 0 else {
            throw LabError.unsupported("ไมค์ไม่พร้อม ตรวจว่าอนุญาตให้แอปใช้ไมค์แล้ว")
        }
    }

    func start(into recognizer: Recognizer) throws {
        lock.withLock { sink = recognizer; seconds = 0 }
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            guard let self else { return }
            let target = self.lock.withLock { () -> Recognizer? in
                self.seconds += Double(buffer.frameLength) / format.sampleRate
                return self.sink
            }
            target?.feed(buffer)
        }
        engine.prepare()
        try engine.start()
    }

    func stop() {
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        lock.withLock { sink = nil }
    }
}

// MARK: - SpeechAnalyzer (iOS 26): DictationTranscriber / SpeechTranscriber

final class AnalyzerRecognizer: Recognizer, @unchecked Sendable {
    private let analyzer: SpeechAnalyzer
    private let continuation: AsyncStream<AnalyzerInput>.Continuation
    private let results: Task<String, Error>
    private let target: AVAudioFormat
    private var converter: AVAudioConverter?
    private let lock = NSLock()

    /// Build and start an analyzer for `kind` (not .sfOnDevice). Downloads the
    /// on-device model first if it is not installed yet.
    static func make(_ kind: EngineKind, locale: Locale, input: AVAudioFormat) async throws -> AnalyzerRecognizer {
        let module: any SpeechModule
        let stream: AsyncThrowingStream<String, Error>
        switch kind {
        case .dictation:
            guard let loc = await DictationTranscriber.supportedLocale(equivalentTo: locale) else {
                throw LabError.unsupported("DictationTranscriber ไม่รองรับ \(locale.identifier)")
            }
            let t = DictationTranscriber(locale: loc, preset: .shortDictation)
            module = t
            stream = AsyncThrowingStream { c in
                Task { do { for try await r in t.results where r.isFinal { c.yield(String(r.text.characters)) }; c.finish() } catch { c.finish(throwing: error) } }
            }
        case .speech:
            guard let loc = await SpeechTranscriber.supportedLocale(equivalentTo: locale) else {
                throw LabError.unsupported("SpeechTranscriber ไม่รองรับ \(locale.identifier)")
            }
            let t = SpeechTranscriber(locale: loc, preset: .transcription)
            module = t
            stream = AsyncThrowingStream { c in
                Task { do { for try await r in t.results where r.isFinal { c.yield(String(r.text.characters)) }; c.finish() } catch { c.finish(throwing: error) } }
            }
        case .sfOnDevice:
            throw LabError.unsupported("ไม่ใช่ SpeechAnalyzer")
        }
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [module]) {
            try await request.downloadAndInstall()
        }
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [module], considering: input) else {
            throw LabError.noFormat
        }
        let (inputs, continuation) = AsyncStream<AnalyzerInput>.makeStream()
        let analyzer = SpeechAnalyzer(modules: [module])
        let results = Task { () throws -> String in
            var text = ""
            for try await piece in stream { text += piece }
            return text
        }
        try await analyzer.start(inputSequence: inputs)
        return AnalyzerRecognizer(analyzer: analyzer, continuation: continuation, results: results, target: format)
    }

    private init(analyzer: SpeechAnalyzer, continuation: AsyncStream<AnalyzerInput>.Continuation,
                 results: Task<String, Error>, target: AVAudioFormat) {
        self.analyzer = analyzer
        self.continuation = continuation
        self.results = results
        self.target = target
    }

    func feed(_ buffer: AVAudioPCMBuffer) {
        guard let converted = convert(buffer) else { return }
        continuation.yield(AnalyzerInput(buffer: converted))
    }

    func finish() async throws -> String {
        continuation.finish()
        try await analyzer.finalizeAndFinishThroughEndOfInput()
        return try await results.value.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func convert(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        if buffer.format == target { return buffer }
        return lock.withLock {
            if converter == nil { converter = AVAudioConverter(from: buffer.format, to: target) }
            guard let converter else { return nil }
            let ratio = target.sampleRate / buffer.format.sampleRate
            let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 32
            guard let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return nil }
            var given = false
            var error: NSError?
            converter.convert(to: out, error: &error) { _, status in
                if given { status.pointee = .noDataNow; return nil }
                given = true
                status.pointee = .haveData
                return buffer
            }
            return error == nil ? out : nil
        }
    }
}

// MARK: - SFSpeechRecognizer with requiresOnDeviceRecognition

final class SFRecognizer: Recognizer, @unchecked Sendable {
    private let request = SFSpeechAudioBufferRecognitionRequest()
    private var task: SFSpeechRecognitionTask?
    private var waiter: CheckedContinuation<String, Error>?
    private var finalText: String?
    private var failure: Error?
    private let lock = NSLock()

    init(locale: Locale) throws {
        guard let rec = SFSpeechRecognizer(locale: locale), rec.isAvailable else {
            throw LabError.unsupported("SFSpeechRecognizer \(locale.identifier) ไม่พร้อม")
        }
        guard rec.supportsOnDeviceRecognition else {
            throw LabError.unsupported("SFSpeechRecognizer \(locale.identifier) ถอดบนเครื่องไม่ได้ (ต้องส่งเสียงไป Apple)")
        }
        request.requiresOnDeviceRecognition = true
        request.shouldReportPartialResults = false
        task = rec.recognitionTask(with: request) { [weak self] result, error in
            guard let self else { return }
            self.lock.withLock {
                if let result, result.isFinal { self.finalText = result.bestTranscription.formattedString }
                else if let error { self.failure = error }
                else { return }
                if let w = self.waiter {
                    self.waiter = nil
                    if let t = self.finalText { w.resume(returning: t) } else { w.resume(throwing: self.failure!) }
                }
            }
        }
    }

    func feed(_ buffer: AVAudioPCMBuffer) { request.append(buffer) }

    func finish() async throws -> String {
        request.endAudio()
        return try await withCheckedThrowingContinuation { c in
            lock.withLock {
                if let t = finalText { c.resume(returning: t) }
                else if let e = failure { c.resume(throwing: e) }
                else { waiter = c }
            }
        }
    }
}
