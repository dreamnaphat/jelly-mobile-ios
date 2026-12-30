import AVFoundation
import Observation

/// The modes of docs/requirement.md part 4 that the app has. The raw value is what the server expects.
enum Mode: String, Sendable {
    case kaifengToMandarin = "A.1"
    case kaifengToThai = "A.2.1"
    case thaiToMandarin = "A.2.2"
    case seminarToThai = "B.2.1"
    case seminarToMandarin = "B.2.2"

    /// Transcribed on this device when it can; everything else goes to the Mac as audio.
    var speaksThai: Bool { self == .thaiToMandarin || self == .seminarToMandarin }
    var resultIsThai: Bool { self == .kaifengToThai || self == .seminarToThai }

    /// Page A: nothing is spoken before the speaker has checked it.
    var needsConfirm: Bool {
        switch self {
        case .kaifengToMandarin, .kaifengToThai, .thaiToMandarin: return true
        case .seminarToThai, .seminarToMandarin: return false
        }
    }

    /// Page B speaks Chinese with the device's own voice, which leaves the Mac free to translate.
    var chineseOnDevice: Bool { !needsConfirm }

    /// Second line of the button.
    var direction: String {
        switch self {
        case .kaifengToMandarin: return "→ จีนกลาง"
        default: return "\(rawValue) → \(resultIsThai ? "ไทย" : "จีนกลาง")"
        }
    }
}

/// What was said and what came back.
struct Turn {
    var mode: Mode
    var source = ""
    var normalized = ""                              // A.2.1: the same sentence in Mandarin
    var result = ""
    var lang = ""                                    // set when the result is complete
    var back: String?                                // the result translated back for the speaker
    var question: Bool?
    var warnings: [String] = []
    var approved = false                             // may be spoken: the speaker pressed send
}

/// Hold to talk: record, transcribe, translate, speak. One utterance at a time.
/// `turnID` names the current one; anything arriving for an older one is ignored.
@MainActor @Observable
final class Talk {
    enum Phase: Equatable {
        case idle
        case starting                                // opening the microphone
        case listening
        case closing                                 // button released, catching the last syllable
        case working(String)
        case confirming                              // waiting for the speaker to press send
        case speaking
    }

    private(set) var phase: Phase = .idle
    private(set) var held: Mode?                     // the button that is down
    private(set) var turn: Turn?
    private(set) var notice: String?
    /// Thai went to the Mac as audio, because this device could not transcribe it.
    private(set) var thaiOnMac = false

    @ObservationIgnored private let app: AppModel
    @ObservationIgnored private let transcript: Transcript?
    @ObservationIgnored private var line: Int?       // the unfinished card in `transcript`
    @ObservationIgnored private let mic = Mic()
    @ObservationIgnored private let speaker = Speaker()
    @ObservationIgnored private var turnID = 0
    @ObservationIgnored private var take: Take?
    @ObservationIgnored private var link: Link?
    @ObservationIgnored private var linkID = 0
    @ObservationIgnored private var watchdog: Task<Void, Never>?
    @ObservationIgnored private var speech: Task<Void, Never>?

    /// Page B keeps every sentence on screen, in `transcript`.
    init(app: AppModel, transcript: Transcript? = nil) {
        self.app = app
        self.transcript = transcript
    }

    /// Loudness of the microphone in dB, for the meter.
    var level: Float { mic.level }

    // MARK: Button

    func press(_ mode: Mode) {
        guard held == nil, phase != .starting, phase != .listening, phase != .closing,
              phase != .confirming else { return }
        silence()
        watchdog?.cancel()
        closeLine("ยกเลิก เพราะกดพูดใหม่ก่อนแปลเสร็จ")
        held = mode
        notice = nil
        turnID += 1
        phase = .starting
        let id = turnID
        Task { await begin(id, mode) }
    }

    func release(_ mode: Mode) {
        guard held == mode else { return }
        held = nil
        // While still .starting, `begin` sees that the button is up.
        if phase == .listening, let take { Task { await finish(take) } }
    }

    private func begin(_ id: Int, _ mode: Mode) async {
        guard await AVAudioApplication.requestRecordPermission() else {
            return fail(id, "แอปยังใช้ไมค์ไม่ได้ เปิดที่ การตั้งค่า > แอป > Jelly Mobile > ไมโครโฟน")
        }
        let recognizer = await mode.speaksThai ? ThaiRecognizer.make() : nil
        guard id == turnID, held == mode else {      // released while a permission question was up
            recognizer?.cancel()
            return fail(id, "กดค้างไว้ระหว่างพูด แล้วปล่อยเมื่อพูดจบ")
        }
        do {
            let live = try recognizer == nil ? connect() : nil
            let take = Take(id: id, mode: mode, recognizer: recognizer, live: live)
            self.take = take
            live?.start(id, mode)
            try mic.start(take)
            phase = .listening
            line = transcript?.open(mode)
            limit(id)
        } catch {
            fail(id, explain(error))
        }
    }

    /// The server refuses more than 60 s.
    private func limit(_ id: Int) {
        Task {
            try? await Task.sleep(for: .seconds(55))
            guard id == turnID, phase == .listening, let take else { return }
            held = nil
            await finish(take)
        }
    }

    private func finish(_ take: Take) async {
        guard take.id == turnID, phase == .listening else { return }
        phase = .closing
        // Audio arrives in ~0.1 s pieces: without this the last syllable is lost.
        try? await Task.sleep(for: .milliseconds(150))
        guard take.id == turnID, phase == .closing else { return }
        let seconds = mic.stop()
        self.take = nil
        guard seconds >= 0.5 else {
            take.live?.cancel(take.id)
            take.recognizer?.cancel()
            return fail(take.id, "สั้นไป กดค้างไว้จนพูดจบ")
        }
        work("กำลังถอดเสียง…")
        turn = Turn(mode: take.mode)
        if take.mode.speaksThai { thaiOnMac = take.recognizer == nil }
        guard take.recognizer != nil else {
            take.live?.end(take.id)
            return watch(take.id)
        }

        let text = await take.sentence()
        guard take.id == turnID else { return }
        do {
            let link = try connect()
            if let text {
                heard(text)
                link.text(take.id, take.mode, text)
            } else {
                // Nothing, an error or half a sentence: let the Mac listen to the recording.
                thaiOnMac = true
                take.send(to: link)
            }
            watch(take.id)
        } catch {
            fail(take.id, explain(error))
        }
    }

    private func work(_ step: String) {
        phase = .working(step)
        if let line { transcript?.step(line, step) }
    }

    private func heard(_ text: String) {
        turn?.source = text
        if let line { transcript?.heard(line, text) }
        work("กำลังแปล…")
    }

    // MARK: Server

    /// Open the connection before the first press, so that press does not wait for it.
    func warmUp() { _ = try? connect() }

    private func connect() throws -> Link {
        if let link { return link }
        guard let server = app.server else { throw ServerError.unauthorized }
        linkID += 1
        let id = linkID
        let link = Link(try server.session(),
                        onReply: { [weak self] in self?.receive($0) },
                        onClose: { [weak self] in self?.closed(id) })
        self.link = link
        return link
    }

    private func closed(_ id: Int) {
        guard id == linkID, link != nil else { return }
        link = nil
        // A refused key also looks like a closed connection.
        Task { await app.checkKey() }
        var waiting = take?.live != nil
        if case .working = phase { waiting = true }
        if waiting { fail(turnID, "การเชื่อมต่อกับแมคหลุด ลองพูดใหม่อีกครั้ง") }
    }

    private func receive(_ reply: Reply) {
        guard let id = reply.id, id == turnID else { return }
        if reply.type == "error" { return fail(id, Self.explainCode(reply.code ?? ""), nothingSaid: reply.code == "empty") }
        guard case .working = phase else { return }
        let text = reply.text ?? ""
        switch reply.type {
        case "asr":
            heard(text)
        case "normalized":
            if turn?.mode == .kaifengToThai { turn?.normalized = text } else { turn?.result = text }
        case "mt":
            turn?.result = text
        case "done":
            watchdog?.cancel()
            turn?.result = text
            turn?.lang = reply.lang ?? ""
            turn?.back = reply.back
            turn?.question = reply.question
            turn?.warnings = reply.warn ?? []
            if let line { transcript?.finish(line, text) }
            line = nil
            // On page A only an explicit false skips the check: a missing field must not be spoken unseen.
            if reply.confirm == false || turn?.mode.needsConfirm == false {
                turn?.approved = true
                return speak()
            }
            notice = nil
            phase = .confirming
            return
        default:
            return
        }
        watch(id)
    }

    static func explainCode(_ code: String) -> String {
        switch code {
        case "empty": return "ไม่ได้ยินคำพูด ลองพูดใกล้ไมค์ขึ้น"
        case "too_long": return "ยาวเกินไป ลองแบ่งพูดเป็นช่วงสั้นลง"
        case "busy": return "แมคมีงานค้างอยู่ รอสักครู่แล้วลองใหม่"
        case "engine_down": return "โมเดลบนแมคยังไม่พร้อม"
        case "mode_not_allowed": return "บัญชีนี้ไม่มีสิทธิ์ใช้การแปลแบบนี้"
        default: return "แปลไม่สำเร็จ ลองใหม่อีกครั้ง"
        }
    }

    /// Give up when the Mac stops answering. Restarted by every step that arrives.
    private func watch(_ id: Int) {
        watchdog?.cancel()
        watchdog = Task {
            try? await Task.sleep(for: .seconds(25))
            guard !Task.isCancelled else { return }
            fail(id, "แมคไม่ตอบ ลองใหม่อีกครั้ง")
        }
    }

    // MARK: Confirm

    /// The speaker has checked the translation: say it.
    func send() {
        guard phase == .confirming else { return }
        turn?.approved = true
        speak()
    }

    /// The speaker wants to say it again: forget this one.
    func discard() {
        guard phase == .confirming else { return }
        turn = nil
        phase = .idle
    }

    // MARK: Voice

    var canReplay: Bool { phase == .idle && turn?.approved == true && turn?.lang.isEmpty == false }

    func replay() { if canReplay { speak() } }

    private func speak() {
        guard let turn, turn.approved, !turn.lang.isEmpty else { phase = .idle; return }
        silence()
        notice = nil
        phase = .speaking
        speech = Task {
            var problem: String?
            do {
                try await speaker.say(turn.result, lang: turn.lang, mode: turn.mode, app: app)
            } catch {
                problem = "เล่นเสียงไม่ได้: " + explain(error)
            }
            guard !Task.isCancelled else { return }  // replaced: the new one owns the phase
            phase = .idle
            notice = problem
        }
    }

    private func silence() {
        speech?.cancel()
        speech = nil
        speaker.stop()
    }

    // MARK: Ending

    private func fail(_ id: Int, _ text: String, nothingSaid: Bool = false) {
        guard id == turnID else { return }
        abort(nothingSaid ? nil : text)
        notice = text
    }

    /// The card of a sentence that was not finished: it stays, with the reason, if there was
    /// something to translate.
    private func closeLine(_ problem: String?) {
        guard let line else { return }
        self.line = nil
        if case .working = phase, let problem {
            transcript?.fail(line, problem)
        } else {
            transcript?.remove(line)
        }
    }

    /// Drop whatever is going on. The text on screen stays.
    private func abort(_ problem: String? = "หยุดก่อนแปลเสร็จ") {
        closeLine(problem)
        turnID += 1
        watchdog?.cancel()
        silence()
        mic.stop()
        if let take {
            take.live?.cancel(take.id)
            take.recognizer?.cancel()
        }
        take = nil
        held = nil
        phase = .idle
    }

    /// A phone call, Siri, or the microphone or speaker was plugged in or out.
    func interrupted(_ text: String) {
        switch phase {
        case .starting, .listening, .closing, .speaking:
            abort()
            notice = text
        case .idle, .working, .confirming:
            break
        }
    }

    /// Leaving the screen or the app.
    func leave() {
        let confirming = phase == .confirming
        abort()
        if confirming { phase = .confirming }        // still there when they come back
        let old = link
        link = nil                                   // so `closed` stays quiet
        old?.close()
    }
}
