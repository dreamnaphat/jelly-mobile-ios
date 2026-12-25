import SwiftUI

/// Colours of the mockup: red is the Chinese side, blue the Thai side.
extension Color {
    init(hex: UInt32) {
        self.init(red: Double(hex >> 16 & 0xff) / 255, green: Double(hex >> 8 & 0xff) / 255, blue: Double(hex & 0xff) / 255)
    }
    static let paper = Color(hex: 0xf5f4f1)
    static let ink = Color(hex: 0x17181b)
    static let muted = Color(hex: 0x5f6268)
    static let line = Color(hex: 0xe4e1da)
    static let zh = Color(hex: 0xb23f2b)
    static let zhText = Color(hex: 0x9e3523)
    static let zhPanel = Color(hex: 0xf6e5e0)
    static let th = Color(hex: 0x2b4a8e)
    static let thText = Color(hex: 0x22407e)
    static let thPanel = Color(hex: 0xe2e8f5)
    static let warn = Color(hex: 0x8a4600)
    static let warnPanel = Color(hex: 0xfdecd0)
    static let good = Color(hex: 0x22784a)
}

struct Card: ViewModifier {
    func body(content: Content) -> some View {
        content
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.white, in: RoundedRectangle(cornerRadius: 18))
            .overlay(RoundedRectangle(cornerRadius: 18).stroke(Color.line))
    }
}

struct WideButton: ButtonStyle {
    var quiet = false                                // the second choice next to a main button
    @Environment(\.isEnabled) private var enabled
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 17, weight: .semibold))
            .foregroundStyle(quiet ? Color.ink : Color.white)
            .frame(maxWidth: .infinity, minHeight: 54)
            .background((quiet ? Color.white : Color.ink).opacity(enabled ? (configuration.isPressed ? 0.8 : 1) : 0.35),
                        in: RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.ink, lineWidth: quiet ? 1.5 : 0))
    }
}
