import AVFoundation

/// Recording and playback share one category, so switching between them costs nothing.
/// A2DP and not HFP: a Bluetooth speaker keeps its sound quality and the device's own mic listens.
func activateAudioSession() throws {
    let session = AVAudioSession.sharedInstance()
    try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker, .allowBluetoothA2DP])
    try session.setActive(true)
}

/// The tap runs on an audio thread, so nothing here is MainActor.
final class Mic: @unchecked Sendable {
    private var engine: AVAudioEngine?
    private let lock = NSLock()
    private var seconds = 0.0

    func start(_ take: Take) throws {
        try activateAudioSession()
        let engine = AVAudioEngine()                 // new each take: the route may have changed
        let format = engine.inputNode.outputFormat(forBus: 0)
        // Installing a tap with a 0 Hz format crashes.
        guard format.sampleRate > 0, format.channelCount > 0 else {
            throw ServerError.message("ไมค์ไม่พร้อม ลองใหม่อีกครั้ง")
        }
        lock.withLock { seconds = 0 }
        engine.inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            guard let self else { return }
            self.lock.withLock { self.seconds += Double(buffer.frameLength) / format.sampleRate }
            take.feed(buffer)
        }
        engine.prepare()
        do {
            try engine.start()
        } catch {
            engine.inputNode.removeTap(onBus: 0)
            throw error
        }
        self.engine = engine
    }

    /// Seconds recorded.
    @discardableResult
    func stop() -> Double {
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
        return lock.withLock { seconds }
    }
}

/// Where one utterance goes: straight to the Mac, or to the on-device recognizer with a
/// copy kept in memory in case the recognizer fails and the Mac has to do it.
final class Take: @unchecked Sendable {
    let id: Int
    let mode: Mode
    let recognizer: ThaiRecognizer?
    let live: Link?
    private let lock = NSLock()
    private var kept: [Data] = []
    private var converter: AVAudioConverter?         // audio thread only
    private static let wire = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000, channels: 1, interleaved: true)!

    init(id: Int, mode: Mode, recognizer: ThaiRecognizer?, live: Link?) {
        self.id = id
        self.mode = mode
        self.recognizer = recognizer
        self.live = live
    }

    var audio: [Data] { lock.withLock { kept } }

    func feed(_ buffer: AVAudioPCMBuffer) {
        recognizer?.feed(buffer)
        guard let pcm = convert(buffer) else { return }
        if let live { live.audio(pcm) } else { lock.withLock { kept.append(pcm) } }
    }

    /// PCM16 little-endian 16 kHz mono, as /v1/session wants it.
    private func convert(_ buffer: AVAudioPCMBuffer) -> Data? {
        if converter == nil { converter = AVAudioConverter(from: buffer.format, to: Self.wire) }
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * 16_000 / buffer.format.sampleRate) + 32
        guard let converter, let out = AVAudioPCMBuffer(pcmFormat: Self.wire, frameCapacity: capacity) else { return nil }
        var given = false
        var error: NSError?
        converter.convert(to: out, error: &error) { _, status in
            if given { status.pointee = .noDataNow; return nil }
            given = true
            status.pointee = .haveData
            return buffer
        }
        guard error == nil, out.frameLength > 0, let samples = out.int16ChannelData?[0] else { return nil }
        return Data(bytes: samples, count: Int(out.frameLength) * 2)
    }
}
