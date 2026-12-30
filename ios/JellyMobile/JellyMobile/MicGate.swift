/// When a PTT microphone counts as switched on. NOT MEASURED YET with the real microphones and
/// interface. `start` and `quiet` are only where the settings screen begins (MicSettings).
/// The meters on the screen use the same scale, empty at -60 dB.
enum MicTuning {
    static let start: Float = -40                    // dB: this loud starts a sentence
    static let margin: Float = 6                     // dB below `start` that count as quiet, so a soft syllable does not end it
    static let quiet = 0.8                           // seconds of quiet that end a sentence
    static let lead = 0.3                            // seconds kept from before the start, or the first syllable is lost
    static let shortest = 0.5                        // seconds of speech; less is a click or a cough
    static let longest = 55.0                        // seconds; the server refuses more than 60
    static let window = 0.02                         // seconds per loudness measurement
    static let piece = 0.1                           // seconds per piece sent on
}

/// Cuts the sound of one microphone into sentences by loudness. The app cannot see the PTT switch.
struct MicGate {
    enum Event {
        case open                                    // someone has spoken for `shortest`
        case audio([Float])
        case close
    }

    /// May change in the middle of a sentence.
    var settings: MicSettings
    private let rate: Double
    private let window: Int
    private var rest: [Float] = []                   // not yet a whole window
    private var before: [Float] = []                 // the last `lead` seconds while closed
    private var held: [Float] = []                   // part of the sentence, not passed on yet
    private var length = 0                           // windows since the start
    private var lastLoud = 0                         // `length` at the last window that was not quiet
    private var announced = false                    // `open` has been sent
    private(set) var level = noSound
    private(set) var speaking = false

    init(rate: Double, settings: MicSettings) {
        self.settings = settings
        self.rate = rate
        window = max(1, Int(rate * MicTuning.window))
    }

    mutating func feed(_ samples: [Float]) -> [Event] {
        var events: [Event] = []
        rest += samples
        var at = 0
        while rest.count - at >= window {
            step(rest[at..<at + window], &events)
            at += window
        }
        rest.removeFirst(at)
        return events
    }

    private mutating func step(_ sound: ArraySlice<Float>, _ events: inout [Event]) {
        level = loudness(sound)
        if !speaking {
            guard level >= settings.start else {
                before += sound
                let extra = before.count - Int(rate * MicTuning.lead)
                if extra > 0 { before.removeFirst(extra) }
                return
            }
            speaking = true
            announced = false
            length = 0
            lastLoud = 0
            held = before
            before = []
        }
        held += sound
        length += 1
        if level >= settings.start - MicTuning.margin { lastLoud = length }
        if !announced, seconds(lastLoud) >= MicTuning.shortest {
            announced = true
            events.append(.open)
        }
        if seconds(length - lastLoud) >= settings.quiet || seconds(length) >= MicTuning.longest {
            if announced {
                events.append(.audio(held))
                events.append(.close)
            }
            held = []
            speaking = false
        } else if announced, Double(held.count) >= rate * MicTuning.piece {
            events.append(.audio(held))
            held = []
        }
    }

    private func seconds(_ windows: Int) -> Double { Double(windows * window) / rate }
}
