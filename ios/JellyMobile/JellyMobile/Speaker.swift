import AVFoundation

/// Plays /v1/tts while it arrives. One thing at a time: a new `play` or `stop` ends the last one.
@MainActor
final class Speaker {
    private var current: Playback?
    private var device: DeviceVoice?
    private let ownsSession: Bool

    /// `ownsSession` false: the microphones are already running and have set the audio session up.
    /// Setting it again could make them stop.
    init(ownsSession: Bool = true) { self.ownsSession = ownsSession }

    /// A translation: from the Mac, or with the device's own voice when the mode wants that.
    func say(_ text: String, lang: String, mode: Mode, app: AppModel) async throws {
        try Task.checkCancellation()
        if lang == "zh", mode.chineseOnDevice, let voice = DeviceVoice.chinese {
            stop()
            if ownsSession { try activateAudioSession() }
            let device = self.device ?? DeviceVoice()
            self.device = device
            return await device.say(text, voice)
        }
        guard let server = app.server else { throw ServerError.unauthorized }
        let voice = try await app.voice(for: lang)
        try Task.checkCancellation()
        try await play(try speechPieces(text).map { try server.speech($0, voice: voice.id) })
    }

    func play(_ requests: [URLRequest]) async throws {
        stop()
        let playback = Playback(ownsSession: ownsSession)
        current = playback
        defer {
            playback.stop()
            if current === playback { current = nil }
        }
        try await playback.run(requests)
    }

    func stop() {
        current?.stop()
        current = nil
        device?.stop()
    }
}

private final class Playback: @unchecked Sendable {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let lock = NSLock()
    private var stopped = false
    private var format: AVAudioFormat?
    private let ownsSession: Bool

    init(ownsSession: Bool) { self.ownsSession = ownsSession }

    /// Returns when the last sound has been heard.
    func run(_ requests: [URLRequest]) async throws {
        var pcm: [UInt8] = []
        var playing = false
        for request in requests {
            let (bytes, response) = try await URLSession.shared.bytes(for: request)
            let http = try Server.check(response)
            guard let rate = http.value(forHTTPHeaderField: "X-Sample-Rate").flatMap(Double.init), rate > 0,
                  let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1) else {
                throw ServerError.message("เซิร์ฟเวอร์ตอบผิดรูปแบบ")
            }
            try open(format)
            let block = Int(rate / 10) * 2                           // 0.1 s of PCM16
            for try await byte in bytes {
                pcm.append(byte)
                // Start with 0.3 s in hand, so an uneven network does not make it stutter.
                if pcm.count >= (playing ? block : block * 3), pcm.count % 2 == 0 {
                    try schedule(&pcm)
                    playing = true
                }
            }
            try Task.checkCancellation()
            if pcm.count >= 2 {
                try schedule(&pcm)
                playing = true
            }
            pcm.removeAll()
        }
        await drain()
    }

    func stop() {
        lock.withLock {
            guard !stopped else { return }
            stopped = true
            player.stop()                                            // also ends `drain`
            engine.stop()
        }
    }

    private func open(_ format: AVAudioFormat) throws {
        try lock.withLock {
            guard !stopped else { throw CancellationError() }
            guard self.format == nil else { return }
            if ownsSession { try activateAudioSession() }
            engine.attach(player)
            engine.connect(player, to: engine.mainMixerNode, format: format)
            try engine.start()
            self.format = format
        }
    }

    private func schedule(_ pcm: inout [UInt8]) throws {
        let frames = pcm.count / 2
        guard let format, let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)),
              let out = buffer.floatChannelData?[0] else { return }
        buffer.frameLength = AVAudioFrameCount(frames)
        for i in 0..<frames {
            out[i] = Float(Int16(bitPattern: UInt16(pcm[2 * i]) | UInt16(pcm[2 * i + 1]) << 8)) / 32768
        }
        pcm.removeAll(keepingCapacity: true)
        try lock.withLock {
            guard !stopped else { throw CancellationError() }
            // Playing on a stopped engine crashes; it stops by itself when the output changes.
            guard engine.isRunning else { throw ServerError.message("เสียงหยุดเพราะลำโพงเปลี่ยน") }
            player.scheduleBuffer(buffer, completionHandler: nil)
            if !player.isPlaying { player.play() }
        }
    }

    /// Wait for a last sliver of silence to be played.
    private func drain() async {
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            let queued = lock.withLock { () -> Bool in
                guard !stopped, engine.isRunning, player.isPlaying, let format,
                      let tail = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: 1024) else { return false }
                tail.frameLength = 1024
                if let out = tail.floatChannelData?[0] { for i in 0..<1024 { out[i] = 0 } }
                player.scheduleBuffer(tail, completionCallbackType: .dataPlayedBack) { _ in c.resume() }
                return true
            }
            if !queued { c.resume() }
        }
    }
}

/// /v1/tts takes 500 characters at a time, counted as Unicode scalars. Cut at a space or
/// punctuation when there is one in the second half of the piece.
func speechPieces(_ text: String, limit: Int = 500) -> [String] {
    var rest = Substring(text.trimmingCharacters(in: .whitespacesAndNewlines))
    var pieces: [String] = []
    while rest.unicodeScalars.count > limit {
        var end = rest.startIndex, breakAt: String.Index?, used = 0
        for i in rest.indices {
            let n = rest[i].unicodeScalars.count
            if used + n > limit { break }
            used += n
            end = rest.index(after: i)
            if used > limit / 2, rest[i].isWhitespace || rest[i].isPunctuation { breakAt = end }
        }
        let cut = breakAt ?? end
        guard cut > rest.startIndex else { break }
        pieces.append(String(rest[..<cut]))
        rest = rest[cut...]
    }
    if !rest.isEmpty { pieces.append(String(rest)) }
    return pieces.filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
}
