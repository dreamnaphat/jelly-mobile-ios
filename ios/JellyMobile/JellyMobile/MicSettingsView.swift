import AVFoundation
import SwiftUI

/// Adjusts B.2 to the microphones and the interface at hand. The microphones keep listening
/// meanwhile, so every change can be tried by speaking.
struct MicSettingsView: View {
    let seminar: Seminar
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            Form {
                now
                sensitivity
                pause
                inputs
                Section {
                    Button("คืนค่าเริ่มต้น") { seminar.apply(MicSettings()) }
                        .disabled(seminar.settings == MicSettings())
                }
            }
            .navigationTitle("ตั้งค่าไมค์")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("เสร็จ") { dismiss() } } }
        }
    }

    private var now: some View {
        Section {
            InterfaceStatus(interface: seminar.interface)
            if seminar.wired {
                ForEach(seminar.lanes.sorted { $0.mic < $1.mic }, id: \.mic) { lane in
                    MeterRow(mode: lane.mode, mic: lane.mic, name: seminar.inputNames[lane.mic - 1],
                             heard: lane.heard, mark: seminar.settings.start) {
                        seminar.mics.state(lane.mic - 1)
                    }
                    .frame(minHeight: 32)
                }
                TimelineView(.periodic(from: .now, by: 1)) { _ in
                    LabeledContent("เสียงแปลออกทาง", value: Self.output)
                }
            } else {
                Text("ตั้งค่าไว้ก่อนได้ จะมีผลเมื่อต่อ interface แล้ว")
                    .foregroundStyle(Color.muted)
            }
        } header: {
            Text("เสียงตอนนี้")
        } footer: {
            if seminar.wired { Text("เส้นดำคือระดับที่เริ่มนับว่ามีคนพูด ลองพูดได้เลย แอปยังแปลและออกเสียงตามปกติ") }
        }
    }

    private static var output: String {
        AVAudioSession.sharedInstance().currentRoute.outputs.first?.portName ?? "ไม่พบลำโพง"
    }

    private var sensitivity: some View {
        Section {
            Slider(value: setting(\.start), in: MicSettings.starts) {
                Text("ความไวของไมค์")
            } minimumValueLabel: {
                Text("ไวมาก").font(.system(size: 13))
            } maximumValueLabel: {
                Text("ไวน้อย").font(.system(size: 13))
            }
        } header: {
            Text("ความไวของไมค์")
        } footer: {
            Text("แปลเองทั้งที่ไม่มีใครพูด ให้เลื่อนไปทางไวน้อย พูดแล้วไม่ขึ้น ให้เลื่อนไปทางไวมาก")
        }
    }

    private var pause: some View {
        Section {
            LabeledContent("เงียบนาน", value: String(format: "%.1f วินาที", seminar.settings.quiet))
            Slider(value: setting(\.quiet), in: MicSettings.quiets, step: 0.1) { Text("เงียบนาน") }
        } header: {
            Text("จบประโยคเมื่อ")
        } footer: {
            Text("ประโยคถูกตัดกลางคัน ให้เพิ่มเวลา แปลช้าหลังพูดจบ ให้ลดเวลา")
        }
    }

    private var inputs: some View {
        Section {
            Picker("ช่องของแต่ละภาษา", selection: setting(\.swapped)) {
                Text("ช่อง 1 ไทย · ช่อง 2 จีนกลาง").tag(false)
                Text("ช่อง 1 จีนกลาง · ช่อง 2 ไทย").tag(true)
            }
            .pickerStyle(.inline)
            .labelsHidden()
        } header: {
            Text("ช่องของแต่ละภาษา")
        } footer: {
            Text("สลับตรงนี้ได้ ไม่ต้องถอดสาย ประโยคที่กำลังพูดอยู่จะถูกยกเลิก")
        }
    }

    private func setting<Value>(_ key: WritableKeyPath<MicSettings, Value>) -> Binding<Value> {
        Binding(
            get: { seminar.settings[keyPath: key] },
            set: { value in
                var new = seminar.settings
                new[keyPath: key] = value
                seminar.apply(new)
            }
        )
    }
}
