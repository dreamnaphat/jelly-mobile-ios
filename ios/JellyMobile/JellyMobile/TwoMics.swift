import AVFoundation

/// One sentence from one microphone, in order: open, audio…, close.
enum MicEvent {
    case open
    case audio(AVAudioPCMBuffer)                     // mono
    case close
}

/// Two microphones on inputs 1 and 2 of a USB audio interface, always listening.
/// The tap runs on an audio thread, so nothing here is MainActor.
final class TwoMics: @unchecked Sendable {
    private var engine: AVAudioEngine?
    private var outlets: [AsyncStream<MicEvent>.Continuation] = []
    private let lock = NSLock()
    private var gates: [MicGate] = []

    /// Choose the interface and ask it for two inputs. Nil: no USB audio is connected.
    /// False: it has one input, or the change of route is not finished yet.
    static func select() throws -> Bool? {
        try activateAudioSession()                   // the choices below need an active session
        let session = AVAudioSession.sharedInstance()
        guard let port = session.availableInputs?.first(where: { $0.portType == .usbAudio }) else { return nil }
        try session.setPreferredInput(port)
        guard session.maximumInputNumberOfChannels >= 2 else { return false }
        if session.inputNumberOfChannels < 2 { try session.setPreferredInputNumberOfChannels(2) }
        return connected
    }

    static var connected: Bool {
        let session = AVAudioSession.sharedInstance()
        return session.currentRoute.inputs.contains { $0.portType == .usbAudio } && session.inputNumberOfChannels >= 2
    }

    /// The USB audio device that is plugged in, whether or not it can be used. Needs an active session.
    static var device: (name: String, inputs: Int)? {
        let session = AVAudioSession.sharedInstance()
        guard let port = session.availableInputs?.first(where: { $0.portType == .usbAudio }) else { return nil }
        return (port.portName, session.maximumInputNumberOfChannels)
    }

    /// What the interface calls inputs 1 and 2. Not the microphones: those only send sound.
    static var inputNames: [String] {
        let port = AVAudioSession.sharedInstance().currentRoute.inputs.first { $0.portType == .usbAudio }
        let names = (port?.channels ?? []).map { $0.channelName }
        return (0..<2).map { names.indices.contains($0) && !names[$0].isEmpty ? names[$0] : "ไมค์ \($0 + 1)" }
    }

    /// Page A and the buttons go back to whatever input the system prefers.
    static func release() { try? AVAudioSession.sharedInstance().setPreferredInput(nil) }

    /// The system stops the engine by itself when the hardware changes.
    var isRunning: Bool { engine?.isRunning ?? false }

    func state(_ channel: Int) -> (level: Float, speaking: Bool) {
        lock.withLock { gates.indices.contains(channel) ? (gates[channel].level, gates[channel].speaking) : (noSound, false) }
    }

    /// The sentences of input 1 and of input 2. After `select` returned true.
    func start(_ settings: MicSettings) throws -> [AsyncStream<MicEvent>] {
        stop()
        let engine = AVAudioEngine()
        let format = engine.inputNode.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount >= 2,
              let mono = AVAudioFormat(standardFormatWithSampleRate: format.sampleRate, channels: 1) else {
            throw ServerError.message("อ่านไมค์สองช่องจาก audio interface ไม่ได้")
        }
        let pairs = (0..<2).map { _ in AsyncStream<MicEvent>.makeStream() }
        let outlets = pairs.map { $0.continuation }
        lock.withLock { gates = (0..<2).map { _ in MicGate(rate: format.sampleRate, settings: settings) } }
        engine.inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { [weak self] buffer, _ in
            guard let self, let data = buffer.floatChannelData else { return }
            let step = buffer.stride
            for channel in 0..<2 {
                let samples = (0..<Int(buffer.frameLength)).map { data[channel][$0 * step] }
                let events = self.lock.withLock {
                    self.gates.indices.contains(channel) ? self.gates[channel].feed(samples) : []
                }
                for event in events {
                    switch event {
                    case .open: outlets[channel].yield(.open)
                    case .audio(let sound):
                        if let piece = Self.buffer(sound, mono) { outlets[channel].yield(.audio(piece)) }
                    case .close: outlets[channel].yield(.close)
                    }
                }
            }
        }
        engine.prepare()
        do {
            try engine.start()
        } catch {
            engine.inputNode.removeTap(onBus: 0)
            throw error
        }
        self.engine = engine
        self.outlets = outlets
        return pairs.map { $0.stream }
    }

    func apply(_ settings: MicSettings) {
        lock.withLock {
            for channel in gates.indices { gates[channel].settings = settings }
        }
    }

    func stop() {
        engine?.inputNode.removeTap(onBus: 0)
        engine?.stop()
        engine = nil
        outlets.forEach { $0.finish() }
        outlets = []
        lock.withLock { gates = [] }
    }

    private static func buffer(_ sound: [Float], _ format: AVAudioFormat) -> AVAudioPCMBuffer? {
        guard !sound.isEmpty,
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(sound.count)),
              let out = buffer.floatChannelData?[0] else { return nil }
        buffer.frameLength = AVAudioFrameCount(sound.count)
        for i in sound.indices { out[i] = sound[i] }
        return buffer
    }
}
