import Foundation
import Observation

/// One microphone of B.2 with its own connection. Both lanes work at the same time, and a lane keeps
/// listening while its earlier sentences are still being translated.
@MainActor @Observable
final class Lane {
    let mode: Mode
    var mic: Int                                     // 1 or 2: the input of the interface
    /// The last Thai sentence went to the Mac as audio, because this device could not transcribe it.
    private(set) var thaiOnMac = false
    /// Someone has spoken into this input since the interface was plugged in. The app cannot see
    /// whether a microphone is plugged into the interface: a missing one is just silent.
    var heard = false

    /// A finished translation and its language.
    @ObservationIgnored var onResult: (String, String) -> Void = { _, _ in }

    private struct Job {
        let line: Int                                // its card in the transcript
        var sent = false                             // the Mac has all of it
    }

    @ObservationIgnored private let app: AppModel
    @ObservationIgnored private let transcript: Transcript
    @ObservationIgnored private var jobs: [Int: Job] = [:]
    @ObservationIgnored private var lastID = 0
    @ObservationIgnored private var take: Take?      // being spoken
    @ObservationIgnored private var listener: Task<Void, Never>?
    @ObservationIgnored private var watchdog: Task<Void, Never>?
    @ObservationIgnored private var link: Link?
    @ObservationIgnored private var linkID = 0

    init(_ mode: Mode, mic: Int, app: AppModel, transcript: Transcript) {
        self.mode = mode
        self.mic = mic
        self.app = app
        self.transcript = transcript
    }

    // MARK: Microphone

    func listen(to events: AsyncStream<MicEvent>) {
        hush("ไมค์หยุดกลางประโยค")
        _ = try? connect()                           // so the first sentence does not wait for it
        listener = Task {
            // One event at a time: the next sentence waits in the stream while this one is transcribed,
            // so two recordings can never mix on the connection.
            for await event in events {
                guard !Task.isCancelled else { return }
                switch event {
                case .open: await open()
                case .audio(let sound): take?.feed(sound)
                case .close: await close()
                }
            }
        }
    }

    /// Stop listening. Sentences the Mac already has are still finished.
    func hush(_ reason: String) {
        listener?.cancel()
        listener = nil
        take?.recognizer?.cancel()
        if let take { take.live?.cancel(take.id) }
        take = nil
        for (id, job) in jobs where !job.sent { fail(id, reason) }
    }

    func stop(_ reason: String) {
        hush(reason)
        watchdog?.cancel()
        for id in jobs.keys { fail(id, reason) }
        drop()
    }

    private func open() async {
        heard = true
        let recognizer = await mode.speaksThai ? ThaiRecognizer.make() : nil
        guard !Task.isCancelled else {
            recognizer?.cancel()
            return
        }
        lastID += 1
        let id = lastID
        jobs[id] = Job(line: transcript.open(mode, mic: mic))
        do {
            let live = try recognizer == nil ? connect() : nil
            live?.start(id, mode)
            take = Take(id: id, mode: mode, recognizer: recognizer, live: live)
        } catch {
            fail(id, explain(error))
        }
    }

    private func close() async {
        guard let take else { return }
        self.take = nil
        guard let job = jobs[take.id] else {         // failed while it was being spoken
            take.recognizer?.cancel()
            return
        }
        transcript.step(job.line, "กำลังถอดเสียง…")
        if let live = take.live {
            thaiOnMac = mode.speaksThai
            live.end(take.id)
        } else {
            let text = await take.sentence()
            guard !Task.isCancelled, jobs[take.id] != nil else { return }
            do {
                let link = try connect()
                thaiOnMac = text == nil
                if let text {
                    transcript.heard(job.line, text)
                    link.text(take.id, mode, text)
                } else {
                    // Nothing, an error or half a sentence: let the Mac listen to the recording.
                    take.send(to: link)
                }
            } catch {
                return fail(take.id, explain(error))
            }
        }
        jobs[take.id]?.sent = true
        watch()
    }

    // MARK: Server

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

    private func drop() {
        let old = link
        link = nil                                   // so `closed` stays quiet
        old?.close()
    }

    private func closed(_ id: Int) {
        guard id == linkID, link != nil else { return }
        link = nil                                   // the next sentence opens a new one
        // A refused key also looks like a closed connection.
        Task { await app.checkKey() }
        lose("การเชื่อมต่อกับแมคหลุด")
    }

    /// Everything that depended on the connection.
    private func lose(_ reason: String) {
        watchdog?.cancel()
        for (id, job) in jobs where job.sent || (take?.id == id && take?.live != nil) { fail(id, reason) }
    }

    private func receive(_ reply: Reply) {
        guard let id = reply.id, let job = jobs[id] else { return }
        let text = reply.text ?? ""
        switch reply.type {
        case "asr":
            transcript.heard(job.line, text)
        case "done":
            jobs[id] = nil
            transcript.finish(job.line, text)
            onResult(text, reply.lang ?? (mode.resultIsThai ? "th" : "zh"))
        case "error":
            if reply.code == "empty" {               // a noise, not speech
                jobs[id] = nil
                transcript.remove(job.line)
            } else {
                fail(id, Talk.explainCode(reply.code ?? ""))
            }
        default:
            break
        }
        watch()
    }

    /// Give up when the Mac stops answering. Restarted by every step that arrives.
    private func watch() {
        watchdog?.cancel()
        guard jobs.values.contains(where: { $0.sent }) else { return }
        watchdog = Task {
            try? await Task.sleep(for: .seconds(25))
            guard !Task.isCancelled else { return }
            lose("แมคไม่ตอบ")
            drop()
        }
    }

    private func fail(_ id: Int, _ reason: String) {
        guard let job = jobs.removeValue(forKey: id) else { return }
        transcript.fail(job.line, reason)
    }
}
