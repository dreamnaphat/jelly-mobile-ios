import Foundation

/// What can be adjusted on the spot for the microphones and the interface at hand. Kept on this device.
struct MicSettings: Equatable {
    static let starts: ClosedRange<Float> = -55 ... -15
    static let quiets: ClosedRange<Double> = 0.4...2.0

    var start = MicTuning.start                      // dB: this loud starts a sentence
    var quiet = MicTuning.quiet                      // seconds of quiet that end a sentence
    var swapped = false                              // Mandarin on input 1, Thai on input 2

    static func load() -> MicSettings {
        let store = UserDefaults.standard
        var s = MicSettings()
        if let start = store.object(forKey: "micStart") as? Double {
            s.start = min(max(Float(start), starts.lowerBound), starts.upperBound)
        }
        if let quiet = store.object(forKey: "micQuiet") as? Double {
            s.quiet = min(max(quiet, quiets.lowerBound), quiets.upperBound)
        }
        s.swapped = store.bool(forKey: "micSwapped")
        return s
    }

    func save() {
        let store = UserDefaults.standard
        store.set(Double(start), forKey: "micStart")
        store.set(quiet, forKey: "micQuiet")
        store.set(swapped, forKey: "micSwapped")
    }
}
