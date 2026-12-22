import AVFoundation
import Observation
import SwiftUI

/// Apple's own voices on this phone, for question 2 (make the voice on the phone or on the Mac).
/// Same sentences as docs/voice-compare so they can be heard side by side with the Mac's voices.
let voiceSamples: [String: [String]] = [
    "th-TH": [
        "สองวันนี้ฉันรู้สึกไม่สบายตัวทั้งร่างกาย และรู้สึกวิงเวียนศีรษะมากค่ะ",
        "ช่วยสั่งยาให้ฉันหน่อยได้ไหมคะ",
        "วันนี้ต้องการแบ่งปันแผนการพัฒนาของเราในประเทศไทยค่ะ",
        "หลายครั้ง เราคิดว่าเราอยู่คนเดียว แต่จริงๆ แล้วไม่ใช่",
        "เราหวังว่าจะเปิดร้านใหม่สองแห่งในเชียงใหม่และภูเก็ตในปีหน้า พร้อมกันนั้นก็จะหาพันธมิตรท้องถิ่นที่เชื่อถือได้ค่ะ",
    ],
    "zh-CN": [
        "我这两天浑身不舒服，头很晕。",
        "饭后服用此药，每日三次。如有过敏反应，请立即停药。",
        "谢谢。我们先从哪个省开始呢？",
        "上帝爱我们，即使在我们觉得自己毫无价值的日子里。",
        "我们一起去喝茶吧！",
    ],
]

@MainActor @Observable
final class VoiceLab: NSObject, AVSpeechSynthesizerDelegate {
    var language = "th-TH"
    var sample = 0
    var rate: Float = AVSpeechUtteranceDefaultSpeechRate
    var lastStart: String = ""
    @ObservationIgnored private let synth = AVSpeechSynthesizer()
    @ObservationIgnored private var t0 = Date()

    override init() {
        super.init()
        synth.delegate = self
    }

    var voices: [AVSpeechSynthesisVoice] {
        AVSpeechSynthesisVoice.speechVoices()
            .filter { $0.language == language }
            .sorted { $0.quality.rawValue > $1.quality.rawValue }
    }

    func speak(_ voice: AVSpeechSynthesisVoice) {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .spokenAudio)
        try? AVAudioSession.sharedInstance().setActive(true)
        synth.stopSpeaking(at: .immediate)
        let u = AVSpeechUtterance(string: voiceSamples[language]![sample])
        u.voice = voice
        u.rate = rate
        lastStart = "\(voice.name): กำลังเริ่ม…"
        t0 = Date()
        synth.speak(u)
    }

    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didStart utterance: AVSpeechUtterance) {
        Task { @MainActor in
            self.lastStart = String(format: "%@: เสียงเริ่มหลังกด %.2f วิ", utterance.voice?.name ?? "?", Date().timeIntervalSince(self.t0))
        }
    }
}

extension AVSpeechSynthesisVoiceQuality {
    var label: String {
        switch self {
        case .premium: return "Premium"
        case .enhanced: return "Enhanced"
        default: return "พื้นฐาน"
        }
    }
}

struct VoiceLabView: View {
    @State private var lab = VoiceLab()

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Picker("ภาษา", selection: $lab.language) {
                        Text("ไทย").tag("th-TH")
                        Text("จีนกลาง").tag("zh-CN")
                    }
                    .pickerStyle(.segmented)
                    Picker("ประโยค", selection: $lab.sample) {
                        ForEach(voiceSamples[lab.language]!.indices, id: \.self) { i in
                            Text("\(i + 1). \(voiceSamples[lab.language]![i])").tag(i)
                        }
                    }
                    .pickerStyle(.inline)
                    .labelsHidden()
                    VStack(alignment: .leading) {
                        Text(String(format: "ความเร็ว %.2f", lab.rate)).font(.caption)
                        Slider(value: $lab.rate, in: AVSpeechUtteranceMinimumSpeechRate...AVSpeechUtteranceMaximumSpeechRate)
                    }
                }
                Section {
                    ForEach(lab.voices, id: \.identifier) { v in
                        Button {
                            lab.speak(v)
                        } label: {
                            HStack {
                                Text(v.name)
                                Spacer()
                                Text(v.quality.label).foregroundStyle(v.quality == .default ? Color.secondary : Color.accentColor)
                            }
                        }
                    }
                } header: {
                    Text("เสียงในเครื่อง (กดเพื่อฟัง)")
                } footer: {
                    Text("ถ้ามีแต่เสียงพื้นฐาน ให้ดาวน์โหลดเสียง Enhanced/Premium ที่ การตั้งค่า > การช่วยการเข้าถึง > เนื้อหาที่พูด > เสียง แล้วกลับมาฟังอีกครั้ง")
                }
                if !lab.lastStart.isEmpty {
                    Section { Text(lab.lastStart).font(.footnote) }
                }
            }
            .navigationTitle("เสียงพูดของ Apple")
            .onChange(of: lab.language) { lab.sample = 0 }
        }
    }
}
