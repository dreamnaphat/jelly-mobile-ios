import SwiftUI

struct SettingsView: View {
    @Environment(AppModel.self) private var app
    @Environment(\.dismiss) private var dismiss
    let member: Member
    @State private var speaker = Speaker()
    @State private var trial: Task<Void, Never>?
    @State private var problem: String?
    @State private var confirming = false

    var body: some View {
        NavigationStack {
            Form {
                voicePicker("เสียงไทย", "th", sample: "กินยานี้หลังอาหารวันละสามครั้งค่ะ")
                voicePicker("เสียงจีนกลาง", "zh", sample: "这个药一天吃三次，饭后吃。")
                if let problem { Section { Text(problem).foregroundStyle(Color.zhText) } }
                Section("บัญชี") {
                    LabeledContent("ชื่อ", value: member.name)
                    LabeledContent("เซิร์ฟเวอร์", value: app.savedAddress)
                    Button("ออกจากระบบ", role: .destructive) { confirming = true }
                        .confirmationDialog("ออกจากระบบ? ต้องใส่รหัสสมาชิกใหม่ตอนเข้าอีกครั้ง",
                                            isPresented: $confirming, titleVisibility: .visible) {
                            Button("ออกจากระบบ", role: .destructive) {
                                dismiss()
                                app.logout()
                            }
                        }
                }
            }
            .navigationTitle("ตั้งค่า")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("เสร็จ") { dismiss() } } }
            .task { await app.loadVoices() }
            .onDisappear { trial?.cancel(); speaker.stop() }
        }
    }

    private func voicePicker(_ title: String, _ lang: String, sample: String) -> some View {
        Section(title) {
            let list = app.voices(for: lang)
            if list.isEmpty {
                Text("แมคยังไม่ได้เปิดเสียงนี้").foregroundStyle(Color.muted)
            } else {
                Picker(title, selection: Binding(
                    get: { app.selectedVoice(for: lang)?.id ?? "" },
                    set: { id in if let voice = list.first(where: { $0.id == id }) { app.choose(voice) } }
                )) {
                    ForEach(list) { voice in
                        Text(voice.ready ? voice.name : "\(voice.name) · ยังไม่พร้อม").tag(voice.id)
                    }
                }
                .pickerStyle(.inline)
                .labelsHidden()
                Button("ฟังตัวอย่าง", systemImage: "speaker.wave.2") { play(sample, lang) }
            }
        }
    }

    private func play(_ text: String, _ lang: String) {
        trial?.cancel()
        problem = nil
        trial = Task {
            do {
                guard let server = app.server else { return }
                let voice = try await app.voice(for: lang)
                try await speaker.play([try server.speech(text, voice: voice.id)])
            } catch {
                if !Task.isCancelled { problem = "เล่นเสียงไม่ได้: " + explain(error) }
            }
        }
    }
}
