import AVFoundation
import Combine
import SwiftUI
import UIKit

/// A.1 (one button) and A.2 (two-way, one button per language).
struct TalkView: View {
    let twoWay: Bool
    @State private var talk: Talk
    @State private var output = ""
    @Environment(\.scenePhase) private var scene

    init(app: AppModel, twoWay: Bool) {
        self.twoWay = twoWay
        _talk = State(initialValue: Talk(app: app))
    }

    var body: some View {
        GeometryReader { space in layout(space.size) }
            .background(Color.paper.ignoresSafeArea())
            .navigationTitle(twoWay ? "A.2 ไคเฟิง ↔ ไทย" : "A.1 ไคเฟิง → จีนกลาง")
            .navigationBarTitleDisplayMode(.inline)
            .onAppear {
                talk.warmUp()
                readOutput()
                UIApplication.shared.isIdleTimerDisabled = true
            }
            .onDisappear {
                talk.leave()
                UIApplication.shared.isIdleTimerDisabled = false
            }
            .onChange(of: scene) { _, now in
                if now == .background { talk.leave() }
                if now == .active { talk.warmUp() }
            }
            .onReceive(Self.interruptions) { interruption($0) }
            .onReceive(Self.routeChanges) { routeChange($0) }
    }

    private static let interruptions = NotificationCenter.default
        .publisher(for: AVAudioSession.interruptionNotification).receive(on: DispatchQueue.main)
    private static let routeChanges = NotificationCenter.default
        .publisher(for: AVAudioSession.routeChangeNotification).receive(on: DispatchQueue.main)

    private func interruption(_ note: Notification) {
        guard let raw = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt,
              AVAudioSession.InterruptionType(rawValue: raw) == .began else { return }
        talk.interrupted("มีสายเข้าหรือแอปอื่นใช้เสียง ลองพูดใหม่อีกครั้ง")
    }

    private func routeChange(_ note: Notification) {
        readOutput()
        guard let raw = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
              let reason = AVAudioSession.RouteChangeReason(rawValue: raw),
              reason == .newDeviceAvailable || reason == .oldDeviceUnavailable else { return }
        talk.interrupted("ไมค์หรือลำโพงเปลี่ยน ลองพูดใหม่อีกครั้ง")
    }

    @ViewBuilder private func layout(_ size: CGSize) -> some View {
        let side = twoWay && size.width >= 700 && size.width > size.height
        let big = size.width >= 700
        if talk.phase == .confirming, let turn = talk.turn {
            ConfirmView(turn: turn, big: big, send: { talk.send() }, discard: { talk.discard() })
        } else if side {
            HStack(spacing: 0) {
                panels(big: true)
                Divider()
                VStack(spacing: 16) {
                    hint
                    Spacer()
                    button(.kaifengToThai, size: 156)
                    Spacer()
                    button(.thaiToMandarin, size: 156)
                    Spacer()
                    speakerName
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 24)
                .frame(width: 290)
            }
        } else {
            VStack(spacing: 0) {
                panels(big: big)
                VStack(spacing: 18) {
                    hint
                    HStack(spacing: 32) {
                        if twoWay {
                            button(.kaifengToThai, size: big ? 156 : 124)
                            button(.thaiToMandarin, size: big ? 156 : 124)
                        } else {
                            button(.kaifengToMandarin, size: big ? 156 : 124)
                        }
                    }
                    speakerName
                }
                .padding(.vertical, 18)
                .frame(maxWidth: .infinity)
            }
        }
    }

    private func readOutput() {
        output = AVAudioSession.sharedInstance().currentRoute.outputs.first?.portName ?? "ลำโพงของเครื่อง"
    }

    // MARK: Text

    /// The mode whose words are on screen; before the first one, the mode of the first button.
    private var shown: Mode { talk.turn?.mode ?? (twoWay ? .kaifengToThai : .kaifengToMandarin) }

    @ViewBuilder private func panels(big: Bool) -> some View {
        VStack(spacing: 0) {
            if twoWay {
                let fromThai = shown == .thaiToMandarin
                panel(title: fromThai ? "普通话 · จีนกลาง" : "开封话 · ไคเฟิง",
                      text: fromThai ? talk.turn?.result : talk.turn?.source,
                      sub: fromThai ? nil : talk.turn?.normalized,
                      isResult: fromThai, listening: talk.held == .kaifengToThai,
                      chinese: true, fill: .zhPanel, big: big)
                panel(title: "ไทย",
                      text: fromThai ? talk.turn?.source : talk.turn?.result,
                      sub: nil,
                      isResult: !fromThai, listening: talk.held == .thaiToMandarin,
                      chinese: false, fill: .thPanel, big: big)
            } else {
                panel(title: "开封话 · ไคเฟิง", text: talk.turn?.source, sub: nil,
                      isResult: false, listening: talk.held != nil, chinese: true, fill: .white, big: big)
                panel(title: "普通话 · จีนกลาง", text: talk.turn?.result, sub: nil,
                      isResult: true, listening: false, chinese: true, fill: .zhPanel, big: big)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func panel(title: String, text: String?, sub: String?, isResult: Bool, listening: Bool,
                       chinese: Bool, fill: Color, big: Bool) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text(title).font(.system(size: big ? 15 : 13, weight: .bold))
                    .foregroundStyle(chinese ? Color.zhText : Color.th)
                Spacer()
                if listening && talk.phase == .listening {
                    Text("กำลังฟัง…").foregroundStyle(Color.ink)
                } else if isResult {
                    Button { talk.replay() } label: {
                        Label(talk.phase == .speaking ? "กำลังพูดออกลำโพง" : (talk.canReplay ? "ฟังอีกครั้ง" : "คำแปล"),
                              systemImage: "speaker.wave.2")
                            .frame(minHeight: 44)
                    }
                    .disabled(!talk.canReplay)
                } else {
                    Text("ที่พูด").foregroundStyle(Color.muted)
                }
            }
            .font(.system(size: big ? 15 : 13))
            .frame(minHeight: 44)
            ScrollView {
                VStack(alignment: .leading, spacing: 10) {
                    Text(text ?? "")
                        .font(.system(size: big ? 36 : 25, weight: isResult ? .bold : .semibold))
                        .foregroundStyle(chinese ? Color.zhText : Color.thText)
                        .typesettingLanguage(Locale.Language(identifier: chinese ? "zh-Hans" : "th"))
                    if let sub, !sub.isEmpty {
                        Text("เขียนเป็นจีนกลาง: \(sub)")
                            .font(.system(size: big ? 18 : 15)).foregroundStyle(Color.muted)
                            .typesettingLanguage(Locale.Language(identifier: "zh-Hans"))
                    }
                }
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
        .padding(.horizontal, big ? 40 : 20)
        .padding(.vertical, big ? 16 : 6)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(fill)
    }

    // MARK: Controls

    private var message: (text: String, color: Color) {
        if let notice = talk.notice { return (notice, .zhText) }
        switch talk.phase {
        case .idle: return (twoWay ? "กดค้างปุ่มของภาษาที่จะพูด" : "กดค้างเพื่อพูด ปล่อยเมื่อพูดจบ", .muted)
        case .starting: return ("รอปุ่มเปลี่ยนสีก่อนพูด", .muted)
        case .listening, .closing: return ("ปล่อยเมื่อพูดจบ", .ink)
        case .working(let step): return (step, .ink)
        case .confirming: return ("", .muted)      // ConfirmView is on screen instead
        case .speaking: return ("กดปุ่มเพื่อพูดต่อได้เลย", .muted)
        }
    }

    private var hint: some View {
        VStack(spacing: 4) {
            Text(message.text).foregroundStyle(message.color)
            if twoWay && talk.thaiOnMac {
                Text("ครั้งนี้ส่งเสียงไทยไปถอดที่แมคของเรา")
                    .font(.system(size: 12)).foregroundStyle(Color.muted)
            }
        }
        .font(.system(size: 15))
        .multilineTextAlignment(.center)
        .frame(minHeight: 40)
        .padding(.horizontal, 16)
    }

    private var speakerName: some View {
        Label("เสียงออก: \(output)", systemImage: "speaker.wave.1")
            .font(.system(size: 13)).foregroundStyle(Color.muted)
    }

    private func button(_ mode: Mode, size: CGFloat) -> some View {
        let live = talk.held == mode && talk.phase == .listening
        let thai = mode == .thaiToMandarin
        let subtitle = switch mode {
        case .kaifengToMandarin: "→ จีนกลาง"
        case .kaifengToThai: "A.2.1 → ไทย"
        case .thaiToMandarin: "A.2.2 → จีนกลาง"
        }
        return TalkButton(title: live ? "กำลังฟัง…" : (thai ? "พูดไทย" : "พูดไคเฟิง"),
                          subtitle: subtitle, size: size,
                          color: thai ? .th : .zh, halo: thai ? .thPanel : .zhPanel, live: live,
                          waiting: talk.held == mode && talk.phase == .starting,
                          press: { talk.press(mode) }, release: { talk.release(mode) },
                          toggle: { talk.held == mode ? talk.release(mode) : talk.press(mode) })
    }
}

/// Filled only while the microphone is really on, so people do not start speaking too early.
private struct TalkButton: View {
    let title: String
    let subtitle: String
    let size: CGFloat
    let color: Color
    let halo: Color
    let live: Bool
    let waiting: Bool
    let press: () -> Void
    let release: () -> Void
    let toggle: () -> Void
    /// Resets by itself when the system takes the touch away (an alert, a call), unlike onEnded.
    @GestureState private var down = false

    var body: some View {
        VStack(spacing: 4) {
            Text(title).font(.system(size: 18, weight: .bold))
            Text(subtitle).font(.system(size: 13))
        }
        .foregroundStyle(live ? Color.white : color)
        .frame(width: size, height: size)
        .background(Circle().fill(live ? color : .white))
        .overlay(Circle().stroke(color, lineWidth: 2))
        .background(Circle().fill(halo).padding(-8).opacity(live ? 1 : 0))
        .opacity(waiting ? 0.5 : 1)
        .scaleEffect(live ? 0.96 : 1)
        .animation(.easeOut(duration: 0.12), value: live)
        .contentShape(Circle())
        .gesture(DragGesture(minimumDistance: 0).updating($down) { _, state, _ in state = true })
        .onChange(of: down) { _, now in if now { press() } else { release() } }
        .sensoryFeedback(.impact, trigger: live) { _, now in now }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isButton)
        .accessibilityHint("แตะสองครั้งเพื่อเริ่มพูด แตะสองครั้งอีกครั้งเมื่อพูดจบ")
        .accessibilityAction { toggle() }
    }
}
