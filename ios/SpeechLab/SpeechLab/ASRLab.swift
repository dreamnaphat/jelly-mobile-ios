import AVFoundation
import Observation
import Speech
import SwiftUI

/// Sentences to read aloud: the Thai test sentences used on the Mac
/// (server/bench/data/pipeline_cases.jsonl), so the error rate can be compared.
let thaiReference = [
    "ปวดหัวมากี่วันแล้วคะ",
    "กินยานี้หลังอาหารวันละสามครั้ง ถ้ามีอาการแพ้ให้หยุดยาทันที",
    "ขอบคุณค่ะ จะเริ่มที่จังหวัดไหนก่อนคะ",
    "บริษัทของเราอยากหาพาร์ทเนอร์ในประเทศไทยที่เข้าใจตลาดท้องถิ่นและมีเครือข่ายร้านค้าอยู่แล้ว",
    "พระเจ้าทรงรักเราแม้ในวันที่เรารู้สึกว่าตัวเองไม่มีค่าอะไรเลย",
]

struct Take: Identifiable {
    let id = UUID()
    let engine: EngineKind
    let text: String
    let reference: String?
    let audioSeconds: Double
    let afterRelease: Double
    var cer: Double? { reference.map { characterErrorRate($0, text) } }
}

/// Character error rate, ignoring spaces and punctuation (Thai has no word spaces).
func characterErrorRate(_ ref: String, _ hyp: String) -> Double {
    let keep: (Character) -> Bool = { !($0.isWhitespace || $0.isPunctuation) }
    let a = Array(ref.filter(keep)), b = Array(hyp.filter(keep))
    guard !a.isEmpty else { return b.isEmpty ? 0 : 1 }
    var prev = Array(0...b.count)
    for i in 1...a.count {
        var cur = [i] + Array(repeating: 0, count: b.count)
        for j in stride(from: 1, through: b.count, by: 1) {
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] == b[j - 1] ? 0 : 1))
        }
        prev = cur
    }
    return Double(prev[b.count]) / Double(a.count)
}

@MainActor @Observable
final class ASRLab {
    let locale = Locale(identifier: "th-TH")
    var engine: EngineKind = .dictation
    var referenceIndex: Int? = 0
    var status: [String] = []
    var busy = false
    var recording = false
    private var held = false
    var takes: [Take] = []
    var lastError: String?

    private let mic = Mic()
    private var current: Recognizer?

    func checkSupport() async {
        var lines: [String] = []
        let dict = await DictationTranscriber.supportedLocale(equivalentTo: locale)
        let dictInstalled = await DictationTranscriber.installedLocales.contains { $0.identifier(.bcp47) == dict?.identifier(.bcp47) }
        lines.append("DictationTranscriber: " + (dict.map { "รองรับ (\($0.identifier))" + (dictInstalled ? " · โหลดโมเดลแล้ว" : " · ยังไม่ได้โหลดโมเดล") } ?? "ไม่รองรับภาษาไทย"))
        let sp = await SpeechTranscriber.supportedLocale(equivalentTo: locale)
        lines.append("SpeechTranscriber: " + (sp.map { "รองรับ (\($0.identifier))" } ?? "ไม่รองรับภาษาไทย"))
        if let rec = SFSpeechRecognizer(locale: locale) {
            lines.append("SFSpeechRecognizer: " + (rec.supportsOnDeviceRecognition ? "ถอดบนเครื่องได้" : "ต้องส่งเสียงไป Apple"))
        } else {
            lines.append("SFSpeechRecognizer: ไม่รองรับภาษาไทย")
        }
        status = lines
    }

    func requestPermissions() async {
        _ = await AVAudioApplication.requestRecordPermission()
        if engine == .sfOnDevice {
            _ = await withCheckedContinuation { c in SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) } }
        }
    }

    /// Button pressed: build the recognizer (may download the Thai model the first time), then record.
    func press() {
        guard !busy, !recording else { return }
        lastError = nil
        held = true
        busy = true
        Task {
            defer { busy = false }
            do {
                await requestPermissions()
                try mic.activate()
                let rec: Recognizer
                if engine == .sfOnDevice {
                    rec = try SFRecognizer(locale: locale)
                } else {
                    rec = try await AnalyzerRecognizer.make(engine, locale: locale, input: mic.inputFormat)
                }
                current = rec
                try mic.start(into: rec)
                recording = true
                if !held { busy = false; finishTake() }   // released while the model was loading
            } catch {
                lastError = error.localizedDescription
            }
            await checkSupport()
        }
    }

    /// Button released: stop the mic and time how long the final text takes.
    func release() {
        held = false
        if recording { finishTake() }
    }

    private func finishTake() {
        guard recording, let rec = current else { return }
        mic.stop()
        recording = false
        let seconds = mic.seconds
        let ref = referenceIndex.map { thaiReference[$0] }
        let kind = engine
        let t0 = Date()
        busy = true
        Task {
            defer { busy = false; current = nil }
            do {
                let text = try await rec.finish()
                takes.insert(Take(engine: kind, text: text, reference: ref, audioSeconds: seconds,
                                  afterRelease: Date().timeIntervalSince(t0)), at: 0)
            } catch {
                lastError = error.localizedDescription
            }
        }
    }
}

struct ASRLabView: View {
    @State private var lab = ASRLab()

    var body: some View {
        NavigationStack {
            List {
                Section("ภาษาไทยบนเครื่องนี้") {
                    ForEach(lab.status, id: \.self) { Text($0).font(.footnote) }
                }
                Section("ตัวถอดเสียง") {
                    Picker("ตัวถอดเสียง", selection: $lab.engine) {
                        ForEach(EngineKind.allCases) { Text($0.rawValue).tag($0) }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }
                Section("ประโยคที่จะอ่าน") {
                    Picker("ประโยค", selection: $lab.referenceIndex) {
                        Text("พูดอิสระ (ไม่คิด CER)").tag(Int?.none)
                        ForEach(thaiReference.indices, id: \.self) { i in
                            Text("\(i + 1). \(thaiReference[i])").tag(Optional(i))
                        }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                }
                if let e = lab.lastError {
                    Section { Text(e).foregroundStyle(.red).font(.footnote) }
                }
                Section("ผล (ใหม่สุดอยู่บน)") {
                    ForEach(lab.takes) { take in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(take.text.isEmpty ? "(ไม่ได้ข้อความ)" : take.text)
                            HStack {
                                Text(take.engine.rawValue)
                                Spacer()
                                Text(String(format: "พูด %.1f วิ · หลังปล่อย %.2f วิ", take.audioSeconds, take.afterRelease))
                                if let cer = take.cer { Text(String(format: "CER %.0f%%", cer * 100)) }
                            }
                            .font(.caption).foregroundStyle(.secondary)
                        }
                    }
                }
            }
            .safeAreaInset(edge: .bottom) { talkButton }
            .navigationTitle("ถอดเสียงไทย")
            .task { await lab.checkSupport() }
        }
    }

    private var talkButton: some View {
        let label = lab.recording ? "กำลังฟัง… ปล่อยเมื่อพูดจบ" : (lab.busy ? "รอสักครู่…" : "กดค้างเพื่อพูด")
        return Text(label)
            .font(.headline)
            .foregroundStyle(.white)
            .frame(maxWidth: .infinity, minHeight: 72)
            .background(lab.recording ? Color.red : (lab.busy ? Color.gray : Color.black), in: RoundedRectangle(cornerRadius: 20))
            .padding()
            .gesture(
                DragGesture(minimumDistance: 0)
                    .onChanged { _ in if !lab.recording && !lab.busy { lab.press() } }
                    .onEnded { _ in lab.release() }
            )
            .accessibilityAddTraits(.isButton)
    }
}
