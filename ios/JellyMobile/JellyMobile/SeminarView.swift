import SwiftUI
import UIKit

/// B.2: Thai and Mandarin, spoken aloud as soon as it is translated.
struct SeminarView: View {
    @State private var seminar: Seminar
    @State private var adjusting = false
    @Environment(\.scenePhase) private var scene

    init(app: AppModel) { _seminar = State(initialValue: Seminar(app: app)) }

    private var talk: Talk { seminar.talk }

    var body: some View {
        VStack(spacing: 0) {
            meters
            TranscriptView(lines: seminar.transcript.lines)
            VStack(spacing: 8) {
                if let notice = seminar.notice {
                    Text(notice).font(.system(size: 14)).foregroundStyle(Color.zhText).multilineTextAlignment(.center)
                }
                if seminar.wired { footer } else { buttons }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity)
            .overlay(alignment: .top) { Color.line.frame(height: 1) }
        }
        .background(Color.paper.ignoresSafeArea())
        .navigationTitle("B.2 สัมมนา")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button("ตั้งค่าไมค์", systemImage: "slider.horizontal.3") { adjusting = true }
            }
        }
        .sheet(isPresented: $adjusting) { MicSettingsView(seminar: seminar) }
        .onAppear {
            seminar.enter()
            UIApplication.shared.isIdleTimerDisabled = true
        }
        .onDisappear {
            seminar.leave()
            UIApplication.shared.isIdleTimerDisabled = false
        }
        .onChange(of: scene) { _, now in
            if now == .background { seminar.leave() }
            if now == .active { seminar.enter() }
        }
        .onReceive(AudioEvents.interruptions) { seminar.interruption(AudioEvents.interruption($0)) }
        .onReceive(AudioEvents.routeChanges) { if AudioEvents.deviceChanged($0) { seminar.deviceChanged() } }
    }

    private var meters: some View {
        VStack(alignment: .leading, spacing: 10) {
            InterfaceStatus(interface: seminar.interface)
            ForEach(seminar.lanes.sorted { $0.mic < $1.mic }, id: \.mic) { lane in
                if seminar.wired {
                    MeterRow(mode: lane.mode, mic: lane.mic, name: seminar.inputNames[lane.mic - 1], heard: lane.heard) { seminar.mics.state(lane.mic - 1) }
                } else {
                    buttonMeter(lane.mode)
                }
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .background(Color.white)
        .overlay(alignment: .bottom) { Color.line.frame(height: 1) }
    }

    private func buttonMeter(_ mode: Mode) -> some View {
        let live = talk.held == mode && talk.phase == .listening
        return MeterRow(mode: mode, mic: nil) { (live ? talk.level : noSound, live) }
    }

    @ViewBuilder private var footer: some View {
        if seminar.lanes.contains(where: { $0.thaiOnMac }) {
            Text("ประโยคไทยล่าสุดส่งเสียงไปถอดที่แมคของเรา").font(.system(size: 12)).foregroundStyle(Color.muted)
        }
        HStack(spacing: 10) {
            Text("ผู้พูดกดสวิตช์ที่ตัวไมค์ ไม่มีปุ่มพูดบนจอ")
            Spacer(minLength: 0)
            Text("interface · 2 ช่อง").fixedSize()
        }
        .font(.system(size: 12))
        .foregroundStyle(Color.muted)
    }

    @ViewBuilder private var buttons: some View {
        TalkHint(talk: talk, idle: "กดค้างปุ่มของภาษาที่จะพูด")
        HStack(spacing: 32) {
            ModeButton(talk: talk, mode: .seminarToMandarin, title: "พูดไทย", size: 116)
            ModeButton(talk: talk, mode: .seminarToThai, title: "พูดจีนกลาง", size: 116)
        }
        .padding(.vertical, 8)                       // the halo of a pressed button
    }
}

/// Whether an audio interface is plugged in, and why it is not used when it is not.
struct InterfaceStatus: View {
    let interface: Seminar.Interface

    private var status: (text: String, color: Color) {
        switch interface {
        case .checking: return ("กำลังตรวจ audio interface…", .muted)
        case .absent: return ("ยังไม่ได้ต่อ audio interface · ใช้ปุ่มบนจอแทน", .muted)
        case .ready(let name): return ("ต่อแล้ว: \(name) · 2 ช่อง", .good)
        case .oneInput(let name): return ("\(name) มีช่องเดียว ต้องใช้แบบ 2 ช่อง", .warn)
        case .failed(let name): return ("\(name) ต่ออยู่ แต่ยังใช้ 2 ช่องไม่ได้", .warn)
        }
    }

    var body: some View {
        HStack(spacing: 8) {
            Circle().fill(status.color).frame(width: 8, height: 8).accessibilityHidden(true)
            Text(status.text).fixedSize(horizontal: false, vertical: true)
        }
        .font(.system(size: 13, weight: .semibold))
        .foregroundStyle(status.color)
    }
}

/// Label, loudness and state of one microphone. `read` gives the loudness in dB and whether someone is speaking.
struct MeterRow: View {
    let mode: Mode
    let mic: Int?
    var name: String? = nil                          // what the interface calls this input
    var heard = true                                 // false: nobody has spoken into it yet
    var mark: Float? = nil                           // dB: where a sentence starts, on the settings screen
    let read: () -> (level: Float, speaking: Bool)

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.1)) { _ in
            let now = read()
            VStack(alignment: .leading, spacing: 3) {
                HStack(spacing: 10) {
                    Tag(text: (mic.map { "ช่อง \($0) · " } ?? "") + (mode.speaksThai ? "ไทย → จีนกลาง" : "จีนกลาง → ไทย"),
                        thai: mode.speaksThai, size: 12)
                    GeometryReader { space in
                        Capsule().fill(Color.line)
                        Capsule().fill(now.speaking ? (mode.speaksThai ? Color.th : Color.zh) : Color.muted)
                            .frame(width: space.size.width * share(now.level))
                        if let mark {
                            Color.ink.frame(width: 2, height: 18)
                                .offset(x: space.size.width * share(mark) - 1, y: -6)
                        }
                    }
                    .frame(height: 6)
                    .accessibilityHidden(true)
                    Text(now.speaking ? "กำลังพูด" : (heard ? "รอ" : "ยังไม่ได้ยินเสียง"))
                        .font(.system(size: 12, weight: now.speaking ? .bold : .regular))
                        .foregroundStyle(now.speaking ? (mode.speaksThai ? Color.thText : Color.zhText) : (heard ? Color.muted : Color.warn))
                        .lineLimit(1)
                        .minimumScaleFactor(0.8)
                        .frame(width: mic == nil ? 56 : 92, alignment: .trailing)
                }
                if let name {
                    Text(name)
                        .font(.system(size: 12))
                        .foregroundStyle(Color.muted)
                        .lineLimit(1)
                        .padding(.leading, 9)            // in line with the text of the label
                }
            }
        }
    }

    /// -60 dB is an empty bar.
    private func share(_ level: Float) -> CGFloat { CGFloat(min(1, max(0, (level + 60) / 60))) }
}

private struct Tag: View {
    let text: String
    let thai: Bool
    let size: CGFloat

    var body: some View {
        Text(text)
            .font(.system(size: size, weight: .semibold))
            .foregroundStyle(thai ? Color.thText : Color.zhText)
            .lineLimit(1)
            .fixedSize()
            .padding(.horizontal, 9)
            .padding(.vertical, 3)
            .background(thai ? Color.thPanel : Color.zhPanel, in: Capsule())
    }
}

/// Newest at the bottom, and always scrolled to it.
struct TranscriptView: View {
    let lines: [Line]

    var body: some View {
        ScrollViewReader { scroll in
            ScrollView {
                LazyVStack(spacing: 10) {
                    ForEach(lines) { LineCard(line: $0).id($0.id) }
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 14)
                .frame(maxWidth: 820)
                .frame(maxWidth: .infinity)
            }
            .onChange(of: lines) { _, now in
                guard let last = now.last else { return }
                withAnimation(.easeOut(duration: 0.2)) { scroll.scrollTo(last.id, anchor: .bottom) }
            }
        }
        .frame(maxHeight: .infinity)
    }
}

private struct LineCard: View {
    let line: Line

    private static let clock: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "HH:mm"
        return f
    }()

    private var thai: Bool { line.mode.speaksThai }

    var body: some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Tag(text: (line.mic.map { "ช่อง \($0) · " } ?? "") + line.mode.rawValue, thai: thai, size: 11)
                Spacer()
                if let step = line.step {
                    Text(step).font(.system(size: 11, weight: .bold)).foregroundStyle(thai ? Color.thText : Color.zhText)
                } else {
                    Text(Self.clock.string(from: line.time))
                        .font(.system(size: 11, design: .monospaced)).foregroundStyle(Color.muted)
                }
            }
            if !line.source.isEmpty {
                words(line.source, thai: thai).font(.system(size: 13)).foregroundStyle(Color.muted)
            }
            if !line.result.isEmpty {
                words(line.result, thai: line.mode.resultIsThai).font(.system(size: 15, weight: .bold))
                    .foregroundStyle(line.mode.resultIsThai ? Color.thText : Color.zhText)
            }
            if let problem = line.problem {
                Text(problem).font(.system(size: 13, weight: .semibold)).foregroundStyle(Color.warn)
            }
        }
        .padding(.horizontal, 13)
        .padding(.vertical, 11)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.white, in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(border, style: stroke))
    }

    private var border: Color { line.step == nil ? .line : (thai ? .th : .zh) }
    private var stroke: StrokeStyle {
        line.step == nil ? StrokeStyle(lineWidth: 1) : StrokeStyle(lineWidth: 1.5, dash: [5, 4])
    }

    private func words(_ text: String, thai: Bool) -> some View {
        Text(text)
            .typesettingLanguage(Locale.Language(identifier: thai ? "th" : "zh-Hans"))
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
    }
}
