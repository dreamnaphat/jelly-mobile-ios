import AVFoundation
import Observation
import Security
import SwiftUI

/// Voices made on the Mac (server: GET /v1/voices, POST /v1/tts in docs/api.md), played while they arrive.
struct MacVoice: Decodable, Identifiable {
    let id: String
    let name: String
    let lang: String
    let ready: Bool
}

/// The member key is a login secret, so it lives in the Keychain, not in UserDefaults.
enum MemberKey {
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.jellymobile.member-key",
        kSecAttrAccount as String: "member",
    ]

    static func load() -> String {
        var q = query
        q[kSecReturnData as String] = true
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return "" }
        return String(decoding: data, as: UTF8.self)
    }

    static func save(_ key: String) {
        SecItemDelete(query as CFDictionary)
        guard !key.isEmpty else { return }
        var q = query
        q[kSecValueData as String] = Data(key.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        SecItemAdd(q as CFDictionary, nil)
    }
}

struct MacVoiceError: LocalizedError {
    let errorDescription: String?
    init(_ text: String) { errorDescription = text }
}

@MainActor @Observable
final class MacVoiceLab {
    var address = UserDefaults.standard.string(forKey: "macAddress") ?? ""
    var key = MemberKey.load()
    var voices: [MacVoice] = []
    var status = ""
    var busy = false
    var language = "th"
    var text = voiceSamples["th-TH"]![0]
    @ObservationIgnored private var task: Task<Void, Never>?
    @ObservationIgnored private var engine: AVAudioEngine?

    var samples: [String] { voiceSamples[language == "th" ? "th-TH" : "zh-CN"]! }

    private func request(_ path: String) throws -> URLRequest {
        let base = address.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: base + path), url.host() != nil else { throw MacVoiceError("ที่อยู่ไม่ถูกต้อง") }
        // The key must never cross a network unencrypted.
        guard url.scheme == "https" || ["127.0.0.1", "localhost"].contains(url.host()) else {
            throw MacVoiceError("ที่อยู่ต้องขึ้นต้นด้วย https://")
        }
        var r = URLRequest(url: url, timeoutInterval: 30)
        r.setValue("Bearer " + key.trimmingCharacters(in: .whitespacesAndNewlines), forHTTPHeaderField: "Authorization")
        return r
    }

    private func check(_ response: URLResponse) throws -> HTTPURLResponse {
        guard let http = response as? HTTPURLResponse else { throw MacVoiceError("เซิร์ฟเวอร์ตอบผิดรูปแบบ") }
        switch http.statusCode {
        case 200: return http
        case 401: throw MacVoiceError("รหัสไม่ถูกต้องหรือหมดอายุ")
        case 429: throw MacVoiceError("กำลังสร้างเสียงอยู่หลายประโยค รอสักครู่")
        case 503: throw MacVoiceError("แมคสร้างเสียงไม่สำเร็จ")
        default: throw MacVoiceError("เซิร์ฟเวอร์ตอบ \(http.statusCode)")
        }
    }

    func connect() async {
        busy = true
        defer { busy = false }
        voices = []
        do {
            let (data, response) = try await URLSession.shared.data(for: request("/v1/voices"))
            _ = try check(response)
            voices = try JSONDecoder().decode([MacVoice].self, from: data)
            UserDefaults.standard.set(address, forKey: "macAddress")
            MemberKey.save(key.trimmingCharacters(in: .whitespacesAndNewlines))
            status = voices.isEmpty ? "ต่อได้ แต่แมคยังไม่ได้เปิดเสียง" : "ต่อกับแมคแล้ว"
        } catch {
            status = "ต่อไม่ได้: \(error.localizedDescription)"
        }
    }

    func stop() {
        task?.cancel()
        engine?.stop()
        engine = nil
    }

    func speak(_ voice: MacVoice) {
        stop()
        status = "\(voice.name): กำลังสร้างเสียง…"
        let text = text
        task = Task {
            do {
                try await play(voice, text)
            } catch {
                if !Task.isCancelled { status = "\(voice.name): \(error.localizedDescription)" }
            }
        }
    }

    private func play(_ voice: MacVoice, _ text: String) async throws {
        let t0 = Date()
        var r = try request("/v1/tts")
        r.httpMethod = "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try JSONSerialization.data(withJSONObject: ["voice": voice.id, "text": text])
        let (bytes, response) = try await URLSession.shared.bytes(for: r)
        let http = try check(response)
        guard let rate = http.value(forHTTPHeaderField: "X-Sample-Rate").flatMap(Double.init),
              let format = AVAudioFormat(standardFormatWithSampleRate: rate, channels: 1)
        else { throw MacVoiceError("เซิร์ฟเวอร์ตอบผิดรูปแบบ") }

        try AVAudioSession.sharedInstance().setCategory(.playback, mode: .spokenAudio)
        try AVAudioSession.sharedInstance().setActive(true)
        let engine = AVAudioEngine(), player = AVAudioPlayerNode()
        engine.attach(player)
        engine.connect(player, to: engine.mainMixerNode, format: format)
        try engine.start()
        self.engine = engine

        let block = Int(rate / 10) * 2                       // 0.1 s of PCM16
        var pcm: [UInt8] = []
        var started = false
        func schedule() {
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(pcm.count / 2)),
                  pcm.count >= 2 else { return }
            buffer.frameLength = AVAudioFrameCount(pcm.count / 2)
            let out = buffer.floatChannelData![0]
            for i in 0..<pcm.count / 2 {
                out[i] = Float(Int16(bitPattern: UInt16(pcm[2 * i]) | UInt16(pcm[2 * i + 1]) << 8)) / 32768
            }
            player.scheduleBuffer(buffer, completionHandler: nil)
            pcm.removeAll(keepingCapacity: true)
            if !started {
                started = true
                player.play()
                status = String(format: "%@: เสียงเริ่มหลังกด %.2f วิ", voice.name, Date().timeIntervalSince(t0))
            }
        }
        for try await byte in bytes {
            pcm.append(byte)
            if pcm.count == block { schedule() }
        }
        try Task.checkCancellation()
        schedule()
    }
}

struct MacVoiceLabView: View {
    @State private var lab = MacVoiceLab()
    @FocusState private var typing: Bool

    var body: some View {
        NavigationStack {
            List {
                Section("แมค") {
                    TextField("https://…", text: $lab.address)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .focused($typing)
                    SecureField("รหัสสมาชิก", text: $lab.key)
                        .focused($typing)
                    Button("เชื่อมต่อ") {
                        typing = false
                        Task { await lab.connect() }
                    }
                    .disabled(lab.busy || lab.address.isEmpty || lab.key.isEmpty)
                }
                if !lab.status.isEmpty {
                    Section { Text(lab.status).font(.footnote) }
                }
                if !lab.voices.isEmpty {
                    Section("ข้อความ") {
                        Picker("ภาษา", selection: $lab.language) {
                            Text("ไทย").tag("th")
                            Text("จีนกลาง").tag("zh")
                        }
                        .pickerStyle(.segmented)
                        TextField("พิมพ์ข้อความที่อยากฟัง", text: $lab.text, axis: .vertical)
                            .focused($typing)
                        Menu("เลือกประโยคตัวอย่าง") {
                            ForEach(lab.samples, id: \.self) { s in
                                Button(s) { lab.text = s }
                            }
                        }
                    }
                    Section("กดเพื่อฟัง") {
                        ForEach(lab.voices.filter { $0.lang == lab.language }) { v in
                            Button(v.name) {
                                typing = false
                                lab.speak(v)
                            }
                            .disabled(lab.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                        }
                        Button("หยุด", role: .destructive) { lab.stop() }
                    }
                }
            }
            .navigationTitle("เสียงจากแมค")
            .onChange(of: lab.language) { lab.text = lab.samples[0] }
        }
    }
}
