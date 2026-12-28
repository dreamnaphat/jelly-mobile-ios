import SwiftUI

/// Stands in for LINE Login until its channel exists: the key comes from whoever runs the Mac,
/// and so does the address when the build has none.
struct LoginView: View {
    @Environment(AppModel.self) private var app
    @State private var address = ""
    @State private var key = ""
    @State private var problem: String?
    @State private var busy = false
    @FocusState private var typing: Bool

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                logo
                Text("วุ้นแปลภาษา").font(.system(size: 32, weight: .bold)).padding(.top, 14)
                Text("แปลไทย ↔ จีน ทันทีที่พูดจบ").foregroundStyle(Color.muted).padding(.bottom, 24)

                if AppModel.builtInAddress == nil {
                    field("ที่อยู่เซิร์ฟเวอร์") {
                        TextField("https://…", text: $address)
                            .keyboardType(.URL)
                            .textContentType(.URL)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                }
                field("รหัสสมาชิก") {
                    SecureField("รหัสที่ได้จากผู้ดูแล", text: $key)
                }
                if let text = problem ?? app.loginNotice {
                    Text(text).font(.system(size: 15)).foregroundStyle(Color.zhText)
                }
                Button(busy ? "กำลังตรวจรหัส…" : "เข้าสู่ระบบ") { submit() }
                    .buttonStyle(WideButton())
                    .disabled(busy || address.isEmpty || key.isEmpty)
                Text("เข้าได้เฉพาะคนที่ได้รับเชิญ ไม่เกิน 10 คน")
                    .font(.system(size: 13)).foregroundStyle(Color.muted)
                    .frame(maxWidth: .infinity)
            }
            .padding(.horizontal, 28)
            .padding(.vertical, 56)
            .frame(maxWidth: 480)
            .frame(maxWidth: .infinity)
        }
        .scrollDismissesKeyboard(.interactively)
        .onAppear { if address.isEmpty { address = app.savedAddress } }
    }

    private var logo: some View {
        ZStack(alignment: .topLeading) {
            tile("ก", .th)
            tile("中", .zh)
                .background(Color.paper, in: RoundedRectangle(cornerRadius: 19).inset(by: -3))
                .offset(x: 30, y: 16)
        }
        .frame(width: 88, height: 74, alignment: .topLeading)
        .accessibilityHidden(true)
    }

    private func tile(_ letter: String, _ color: Color) -> some View {
        Text(letter).font(.system(size: 27, weight: .bold)).foregroundStyle(.white)
            .frame(width: 58, height: 58)
            .background(color, in: RoundedRectangle(cornerRadius: 16))
    }

    private func field<Input: View>(_ label: String, @ViewBuilder _ input: () -> Input) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(label).font(.system(size: 14)).foregroundStyle(Color.muted)
            input()
                .focused($typing)
                .padding(.horizontal, 14)
                .frame(minHeight: 50)
                .background(.white, in: RoundedRectangle(cornerRadius: 12))
                .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.line))
                .accessibilityLabel(label)
        }
    }

    private func submit() {
        typing = false
        busy = true
        problem = nil
        Task {
            problem = await app.login(address: address, key: key)
            busy = false
        }
    }
}
