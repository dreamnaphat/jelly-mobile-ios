import AVFoundation
import Observation

/// B.2. With a two-input USB interface both microphones listen all the time (`wired`);
/// without one the screen has two hold-to-talk buttons. Plugging in or out switches between them.
@MainActor @Observable
final class Seminar {
    /// The audio interface, for the line at the top of the screen.
    enum Interface: Equatable {
        case checking
        case absent
        case ready(String)
        case oneInput(String)
        case failed(String)
    }

    let transcript: Transcript
    let talk: Talk                                   // the buttons
    let lanes: [Lane]                                // Thai, Mandarin; `mic` says which input
    private(set) var settings: MicSettings
    private(set) var wired = false
    private(set) var interface: Interface = .checking
    private(set) var inputNames = ["ไมค์ 1", "ไมค์ 2"]
    private(set) var notice: String?

    @ObservationIgnored let mics = TwoMics()
    @ObservationIgnored private let app: AppModel
    @ObservationIgnored private let speaker = Speaker(ownsSession: false)
    @ObservationIgnored private var queue: [(text: String, lang: String, mode: Mode)] = []
    @ObservationIgnored private var voice: Task<Void, Never>?
    @ObservationIgnored private var setup: Task<Void, Never>?
    @ObservationIgnored private var monitor: Task<Void, Never>?
    @ObservationIgnored private var active = false   // the screen is open and in front
    @ObservationIgnored private var interrupted = false

    init(app: AppModel) {
        let transcript = Transcript()
        let settings = MicSettings.load()
        self.settings = settings
        self.app = app
        self.transcript = transcript
        talk = Talk(app: app, transcript: transcript)
        lanes = [Lane(.seminarToMandarin, mic: settings.swapped ? 2 : 1, app: app, transcript: transcript),
                 Lane(.seminarToThai, mic: settings.swapped ? 1 : 2, app: app, transcript: transcript)]
        for lane in lanes {
            let mode = lane.mode
            lane.onResult = { [weak self] text, lang in self?.say(text, lang, mode) }
        }
    }

    // MARK: Screen and system

    /// The screen opened, or the app came back to the front.
    func enter() {
        active = true
        interrupted = false
        if !wired { talk.warmUp() }
        check()
        if monitor == nil {
            monitor = Task { [weak self] in
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(1))
                    self?.restartIfStopped()
                }
            }
        }
    }

    /// The screen closed, or the app went to the background.
    func leave() {
        active = false
        setup?.cancel()
        setup = nil
        monitor?.cancel()
        monitor = nil
        talk.leave()
        halt("หยุดก่อนแปลเสร็จ")
        TwoMics.release()
    }

    /// Something was plugged in or out.
    func deviceChanged() {
        if wired {
            speaker.stop()                           // its engine stopped with the old output; the queue goes on
        } else {
            talk.interrupted(AudioEvents.deviceText)
        }
        check()
    }

    func interruption(_ type: AVAudioSession.InterruptionType?) {
        if type == .began {
            interrupted = true
            if wired {
                halt("หยุดเพราะมีสายเข้าหรือแอปอื่นใช้เสียง")
                notice = "มีสายเข้าหรือแอปอื่นใช้เสียง ไมค์จะเปิดใหม่เมื่อจบ"
            } else {
                talk.interrupted(AudioEvents.interruptedText)
            }
        } else if type == .ended {
            interrupted = false
            check()
        }
    }

    private func restartIfStopped() {
        guard wired, active, !interrupted, setup == nil, !mics.isRunning else { return }
        speaker.stop()
        check()
    }

    /// From the settings screen; takes effect at once.
    func apply(_ new: MicSettings) {
        let swap = new.swapped != settings.swapped
        settings = new
        new.save()
        mics.apply(new)
        guard swap else { return }
        for lane in lanes { lane.mic = 3 - lane.mic }
        let first = lanes[0].heard                   // belongs to the input, not to the language
        lanes[0].heard = lanes[1].heard
        lanes[1].heard = first
        if wired {                                   // connect each input to the other lane
            mics.stop()
            check()
        }
    }

    // MARK: Wired or buttons

    private func check() {
        setup?.cancel()
        setup = Task {
            await choose()
            if !Task.isCancelled { setup = nil }
        }
    }

    private func choose() async {
        try? await Task.sleep(for: .milliseconds(300))   // a change of route comes as several messages
        // Do not touch the session under a recording.
        while !wired, talk.held != nil, !Task.isCancelled { try? await Task.sleep(for: .milliseconds(300)) }
        guard !Task.isCancelled, active, !interrupted else { return }
        if wired, mics.isRunning, TwoMics.connected { return }
        do {
            var found = try TwoMics.select()
            var tries = 0
            while found == false, tries < 4 {
                tries += 1
                try await Task.sleep(for: .milliseconds(250))
                found = try TwoMics.select()
            }
            let device = TwoMics.device
            if found == true {
                try await listen()
                interface = .ready(device?.name ?? "audio interface")
            } else {
                useButtons()
                if let device {
                    interface = device.inputs < 2 ? .oneInput(device.name) : .failed(device.name)
                } else {
                    interface = .absent
                }
            }
        } catch {
            if Task.isCancelled { return }
            // While wired, `restartIfStopped` keeps trying.
            interface = TwoMics.device.map { .failed($0.name) } ?? .absent
            notice = (wired ? "ไมค์หยุด กำลังลองเปิดใหม่: " : "ใช้ audio interface ไม่ได้: ") + explain(error)
        }
    }

    private func listen() async throws {
        guard await AVAudioApplication.requestRecordPermission() else {
            throw ServerError.message("แอปยังใช้ไมค์ไม่ได้ เปิดที่ การตั้งค่า > แอป > Jelly Mobile > ไมโครโฟน")
        }
        await ThaiRecognizer.authorize()             // now, not in the middle of the first sentence
        try Task.checkCancellation()
        talk.leave()
        let sentences = try mics.start(settings)
        inputNames = TwoMics.inputNames
        wired = true
        notice = nil
        for lane in lanes { lane.listen(to: sentences[lane.mic - 1]) }
    }

    private func useButtons() {
        if wired {
            halt("หยุดเพราะถอด audio interface")
            wired = false
        }
        for lane in lanes { lane.heard = false }
        notice = nil
        TwoMics.release()
        talk.warmUp()
    }

    private func halt(_ reason: String) {
        mics.stop()
        lanes.forEach { $0.stop(reason) }
        queue = []
        voice?.cancel()
        voice = nil
        speaker.stop()
    }

    // MARK: Voice

    /// Both microphones share one loudspeaker, so translations wait for each other.
    private func say(_ text: String, _ lang: String, _ mode: Mode) {
        queue.append((text, lang, mode))
        guard voice == nil else { return }
        voice = Task {
            while !Task.isCancelled, !queue.isEmpty {
                let next = queue.removeFirst()
                do {
                    try await speaker.say(next.text, lang: next.lang, mode: next.mode, app: app)
                    if !Task.isCancelled { notice = nil }
                } catch is CancellationError {
                    // Stopped by `deviceChanged` or `halt`.
                } catch {
                    if !Task.isCancelled { notice = "เล่นเสียงไม่ได้: " + explain(error) }
                }
            }
            if !Task.isCancelled { voice = nil }     // cancelled: `halt` has done it, and a new one may be running
        }
    }
}
