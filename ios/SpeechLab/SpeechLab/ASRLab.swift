import AVFoundation
import Observation
import Speech
import SwiftUI
import UIKit

/// Sentences to read aloud: the Thai test sentences used on the Mac
/// (server/bench/data/pipeline_cases.jsonl), so the error rate can be compared.
let thaiReference = [
    "ปวดหัวมากี่วันแล้วคะ",
    "กินยานี้หลังอาหารวันละสามครั้ง ถ้ามีอาการแพ้ให้หยุดยาทันที",
    "ขอบคุณค่ะ จะเริ่มที่จังหวัดไหนก่อนคะ",
    "บริษัทของเราอยากหาพาร์ทเนอร์ในประเทศไทยที่เข้าใจตลาดท้องถิ่นและมีเครือข่ายร้านค้าอยู่แล้ว",
    "พระเจ้าทรงรักเราแม้ในวันที่เรารู้สึกว่าตัวเองไม่มีค่าอะไรเลย",
]

struct Take: Identifiable, Codable {
    var id = UUID()
    var date = Date()
    let engine: EngineKind
    let text: String
    let endedEarly: Bool
    let audioSeconds: Double
    let afterRelease: Double
    /// Set when the take failed; `text` is then empty.
    var error: String?
    /// The test sentence this text is closest to, or nil when none is near (free speech).
    /// Matched from the text, so nobody has to select a sentence before reading it.
    var match: (index: Int, cer: Double)? {
        thaiReference.indices.map { (index: $0, cer: characterErrorRate(thaiReference[$0], text)) }
            .min { $0.cer < $1.cer }
            .flatMap { $0.cer <= 0.6 ? $0 : nil }
    }

    // Kept on the phone so results survive closing the app.
    private static let key = "asr-takes"
    static func load() -> [Take] {
        guard let data = UserDefaults.standard.data(forKey: key) else { return [] }
        return (try? JSONDecoder().decode([Take].self, from: data)) ?? []
    }
    static func save(_ takes: [Take]) {
        if let data = try? JSONEncoder().encode(takes) { UserDefaults.standard.set(data, forKey: key) }
    }
}

/// Hardware identifier such as "iPhone17,1" (UIDevice.model only says "iPhone").
func hardwareModel() -> String {
    var info = utsname()
    uname(&info)
    return withUnsafeBytes(of: &info.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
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
    var status: [String] = []
    var busy = false
    var phase = ""
    var recording = false
    private var held = false
    var takes: [Take] = Take.load()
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

    private func add(_ take: Take) {
        takes.insert(take, at: 0)
        Take.save(takes)
    }

    private func fail(_ kind: EngineKind, seconds: Double, waited: Double, _ error: Error) {
        lastError = error.localizedDescription
        add(Take(engine: kind, text: "", endedEarly: false, audioSeconds: seconds, afterRelease: waited,
                 error: error.localizedDescription))
    }

    func clear() {
        takes = []
        Take.save(takes)
    }

    /// Everything needed to read the results elsewhere, oldest take first.
    var report: String {
        let bundle = Bundle.main.infoDictionary
        let version = bundle?["CFBundleShortVersionString"] as? String ?? "?"
        let build = bundle?["CFBundleVersion"] as? String ?? "?"
        var lines = ["Speech Lab \(version) (\(build))",
                     "\(hardwareModel()) · iOS \(UIDevice.current.systemVersion)"]
        lines += status
        for (n, take) in takes.reversed().enumerated() {
            lines.append("")
            lines.append("#\(n + 1) \(take.engine.rawValue) · \(take.date.ISO8601Format())")
            lines.append(String(format: "พูด %.1f วิ · หลังปล่อย %.2f วิ", take.audioSeconds, take.afterRelease))
            if let error = take.error {
                lines.append("ERROR: \(error)")
                continue
            }
            if let m = take.match {
                lines.append(String(format: "ข้อ %d · CER %.1f%%", m.index + 1, m.cer * 100))
                lines.append("ต้นฉบับ: \(thaiReference[m.index])")
            } else {
                lines.append("ไม่ตรงข้อไหน")
            }
            lines.append("ถอดได้: \(take.text.isEmpty ? "(ไม่ได้ข้อความ)" : take.text)")
            if take.endedEarly { lines.append("หมายเหตุ: จบเองก่อนปล่อยปุ่ม") }
        }
        return lines.joined(separator: "\n")
    }

    func requestPermissions() async {
        _ = await AVAudioApplication.requestRecordPermission()
        if engine != .speech {
            _ = await withCheckedContinuation { c in SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0) } }
        }
    }

    /// Button pressed: build the recognizer (may download the Thai model the first time), then record.
    func press() {
        guard !busy, !recording, !held else { return }   // !held: one try per press, even if it fails
        lastError = nil
        held = true
        busy = true
        phase = "รอสักครู่…"
        let kind = engine
        Task {
            defer { busy = false }
            do {
                await requestPermissions()
                try mic.activate()
                let rec: Recognizer
                if engine == .sfOnDevice {
                    rec = try SFRecognizer(locale: locale)
                } else {
                    rec = try await AnalyzerRecognizer.make(engine, locale: locale, input: mic.inputFormat) { self.phase = $0 }
                }
                current = rec
                try mic.start(into: rec)
                recording = true
                if !held { busy = false; finishTake() }   // released while the model was loading
            } catch {
                fail(kind, seconds: 0, waited: 0, error)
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
        let kind = engine
        let t0 = Date()
        busy = true
        phase = "กำลังถอดเสียง…"
        Task {
            defer { busy = false; current = nil }
            do {
                let text = try await rec.finish()
                add(Take(engine: kind, text: text, endedEarly: rec.endedEarly, audioSeconds: seconds,
                                  afterRelease: Date().timeIntervalSince(t0)))
            } catch {
                fail(kind, seconds: seconds, waited: Date().timeIntervalSince(t0), error)
            }
        }
    }
}

struct ASRLabView: View {
    @State private var lab = ASRLab()
    @State private var copied = false
    @State private var confirmClear = false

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
                    ForEach(thaiReference.indices, id: \.self) { i in
                        Text("\(i + 1). \(thaiReference[i])")
                    }
                    Text("อ่านประโยคไหนก่อนก็ได้ แอปจับคู่ให้เอง").font(.footnote).foregroundStyle(.secondary)
                }
                if let e = lab.lastError {
                    Section { Text(e).foregroundStyle(.red).font(.footnote) }
                }
                if !lab.takes.isEmpty {
                    Section {
                        ShareLink(item: lab.report) { Label("ส่งผลเป็นข้อความ", systemImage: "square.and.arrow.up") }
                        Button(copied ? "คัดลอกแล้ว" : "คัดลอกผลทั้งหมด", systemImage: "doc.on.doc") {
                            UIPasteboard.general.string = lab.report
                            copied = true
                        }
                        Button("ล้างผลทั้งหมด", systemImage: "trash", role: .destructive) { confirmClear = true }
                            .confirmationDialog("ลบผลทั้งหมดในเครื่องนี้?", isPresented: $confirmClear, titleVisibility: .visible) {
                                Button("ล้างผลทั้งหมด", role: .destructive) { lab.clear() }
                            }
                    } footer: {
                        Text("ผลเก็บไว้ในเครื่อง ปิดแอปแล้วไม่หาย มีเฉพาะข้อความ ไม่มีเสียง")
                    }
                    .onChange(of: lab.takes.count) { copied = false }
                }
                Section("ผล (ใหม่สุดอยู่บน)") {
                    ForEach(lab.takes) { take in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(take.error ?? (take.text.isEmpty ? "(ไม่ได้ข้อความ)" : take.text))
                                .foregroundStyle(take.error == nil ? Color.primary : Color.red)
                            HStack {
                                Text(take.engine.rawValue)
                                Spacer()
                                Text(String(format: "พูด %.1f วิ · หลังปล่อย %.2f วิ", take.audioSeconds, take.afterRelease))
                                if let m = take.match {
                                    Text(String(format: "ข้อ %d · CER %.0f%%", m.index + 1, m.cer * 100))
                                } else if take.error == nil {
                                    Text("ไม่ตรงข้อไหน")
                                }
                            }
                            .font(.caption).foregroundStyle(.secondary)
                            if take.endedEarly {
                                Text("ตัวถอดเสียงจบเองก่อนปล่อยปุ่ม ท้ายประโยคอาจหาย").font(.caption).foregroundStyle(.orange)
                            }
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
        let label = lab.recording ? "กำลังฟัง… ปล่อยเมื่อพูดจบ" : (lab.busy ? lab.phase : "กดค้างเพื่อพูด")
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
