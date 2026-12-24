import SwiftUI

/// Page A: choose what to translate.
struct HomeView: View {
    @Environment(AppModel.self) private var app
    let member: Member
    @State private var settings = false
    @State private var engine: String?               // nil = no answer
    @State private var asked = false

    private enum Screen: Hashable { case one, two }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Text("สวัสดี \(member.name)").font(.system(size: 24, weight: .bold))
                    if member.modes.contains(Mode.kaifengToMandarin.rawValue) {
                        Text("วันนี้จะแปลแบบไหน").foregroundStyle(Color.muted).padding(.bottom, 6)
                        choices
                    } else {
                        Text("บัญชีนี้ใช้หน้า B ซึ่งยังไม่มีในแอปรุ่นนี้").modifier(Card())
                    }
                    status
                }
                .padding(16)
                .frame(maxWidth: 640)
                .frame(maxWidth: .infinity)
            }
            .background(Color.paper)
            .navigationTitle("หน้า A")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("ตั้งค่า", systemImage: "line.3.horizontal") { settings = true }
                }
            }
            .navigationDestination(for: Screen.self) { screen in
                switch screen {
                case .one: TalkView(app: app, twoWay: false)
                case .two: TalkView(app: app, twoWay: true)
                }
            }
            .sheet(isPresented: $settings) { SettingsView(member: member) }
            .task {
                while !Task.isCancelled {
                    engine = try? await app.server?.engineStatus()
                    asked = true
                    try? await Task.sleep(for: .seconds(10))
                }
            }
        }
    }

    @ViewBuilder private var choices: some View {
        NavigationLink(value: Screen.one) {
            VStack(alignment: .leading, spacing: 8) {
                heading("A.1", Text("ไคเฟิง").foregroundStyle(Color.zh) + Text(" → ") + Text("จีนกลาง").foregroundStyle(Color.zh))
                Text("คนไข้พูดสำเนียงไคเฟิง แอปพูดเป็นจีนกลางออกลำโพง").font(.system(size: 15))
                Text("iPhone หรือ iPad ต่อลำโพง · กดค้างเพื่อพูด").font(.system(size: 13)).foregroundStyle(Color.muted)
            }
            .modifier(Card())
        }
        .buttonStyle(.plain)
        NavigationLink(value: Screen.two) {
            VStack(alignment: .leading, spacing: 8) {
                heading("A.2", Text("แปลไปกลับ ") + Text("ไคเฟิง").foregroundStyle(Color.zh) + Text(" ↔ ") + Text("ไทย").foregroundStyle(Color.th))
                VStack(alignment: .leading, spacing: 4) {
                    Text("A.2.1  ไคเฟิง → ไทย")
                    Text("A.2.2  ไทย → จีนกลาง")
                }
                .font(.system(size: 15))
                .padding(12)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.paper, in: RoundedRectangle(cornerRadius: 12))
                Text("แสดงตัวอักษรทั้งสองฝั่ง · ปุ่มพูดแยกภาษา").font(.system(size: 13)).foregroundStyle(Color.muted)
            }
            .modifier(Card())
        }
        .buttonStyle(.plain)
    }

    private func heading(_ code: String, _ title: Text) -> some View {
        HStack(spacing: 10) {
            Text(code).font(.system(size: 13, weight: .medium, design: .monospaced)).foregroundStyle(Color.muted)
                .padding(.horizontal, 7).padding(.vertical, 2)
                .background(Color.paper, in: RoundedRectangle(cornerRadius: 6))
            title.font(.system(size: 18, weight: .semibold))
            Spacer(minLength: 0)
            Image(systemName: "chevron.right").foregroundStyle(Color.muted).accessibilityHidden(true)
        }
    }

    private var health: (text: String, color: Color) {
        guard let engine else { return asked ? ("ต่อไม่ได้", .zh) : ("กำลังตรวจ…", .muted) }
        switch engine {
        case "ready": return ("พร้อมใช้งาน", .good)
        case "loading": return ("กำลังโหลดโมเดล…", .muted)
        case "off": return ("เปิดเฉพาะเสียงพูด ยังแปลไม่ได้", .zh)
        default: return ("โมเดลไม่ทำงาน", .zh)
        }
    }

    private var status: some View {
        HStack {
            Text("แมค").foregroundStyle(Color.muted)
            Spacer()
            Circle().fill(health.color).frame(width: 8, height: 8).accessibilityHidden(true)
            Text(health.text).fontWeight(.semibold)
        }
        .font(.system(size: 14))
        .padding(16)
        .overlay(RoundedRectangle(cornerRadius: 16).stroke(Color.line))
    }
}
