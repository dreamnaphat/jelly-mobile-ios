import SwiftUI

/// Page A: the speaker checks what was heard and what will be said. Nothing is spoken before "ส่ง".
/// Labels carry Chinese too when the speaker is Chinese, because they are the one checking.
struct ConfirmView: View {
    let turn: Turn
    let big: Bool
    let send: () -> Void
    let discard: () -> Void

    private var thai: Bool { turn.mode == .thaiToMandarin }

    /// What the listener will hear, in the speaker's language. A.1 is already in it.
    private var meaning: String? {
        turn.mode == .kaifengToMandarin ? turn.result : turn.back
    }

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: big ? 28 : 20) {
                    section(label("听到的是", "ได้ยินว่า")) {
                        words(turn.source, size: big ? 26 : 20, weight: .regular)
                    }
                    section(label("对方会听到", "อีกฝ่ายจะได้ยินว่า")) {
                        if let meaning, !meaning.isEmpty {
                            words(meaning, size: big ? 36 : 26, weight: .bold)
                        } else {
                            Text(label("无法核对这句翻译，请重说", "ตรวจคำแปลนี้ไม่ได้ ควรพูดใหม่"))
                                .font(.system(size: big ? 22 : 18, weight: .semibold))
                                .foregroundStyle(Color.warn)
                        }
                        if let question = turn.question { kind(question) }
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(big ? 40 : 20)
            }
            // Outside the scroll view, so a warning can never be below the fold.
            VStack(spacing: 14) {
                if !turn.warnings.isEmpty { warnings }
                HStack(spacing: 12) {
                    Button(label("重说", "พูดใหม่"), action: discard)
                        .buttonStyle(WideButton(quiet: true))
                    Button(label("发送", "ส่ง"), action: send)
                        .buttonStyle(WideButton())
                }
            }
            .padding(.horizontal, big ? 40 : 20)
            .padding(.vertical, 18)
        }
        .frame(maxWidth: 820)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func label(_ chinese: String, _ inThai: String) -> String {
        thai ? inThai : "\(chinese) · \(inThai)"
    }

    private func section<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(title).font(.system(size: big ? 16 : 14, weight: .semibold)).foregroundStyle(Color.muted)
            content()
        }
    }

    private func words(_ text: String, size: CGFloat, weight: Font.Weight) -> some View {
        Text(text)
            .font(.system(size: size, weight: weight))
            .foregroundStyle(thai ? Color.thText : Color.zhText)
            .typesettingLanguage(Locale.Language(identifier: thai ? "th" : "zh-Hans"))
            .fixedSize(horizontal: false, vertical: true)
    }

    private func kind(_ question: Bool) -> some View {
        Label(question ? label("问句", "คำถาม") : label("陈述", "บอกเล่า"),
              systemImage: question ? "questionmark.circle.fill" : "text.bubble")
            .font(.system(size: big ? 18 : 16, weight: .semibold))
            .foregroundStyle(Color.ink)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .background(Color.white, in: Capsule())
            .overlay(Capsule().stroke(Color.line))
    }

    private var warnings: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(Array(turn.warnings.enumerated()), id: \.offset) { _, text in
                Label(text, systemImage: "exclamationmark.triangle.fill")
                    .typesettingLanguage(Locale.Language(identifier: "zh-Hans"))
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .font(.system(size: big ? 19 : 16, weight: .semibold))
        .foregroundStyle(Color.warn)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(Color.warnPanel, in: RoundedRectangle(cornerRadius: 14))
    }
}
