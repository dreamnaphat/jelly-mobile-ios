import SwiftUI

/// Choose what to translate. A member sees their own page; an admin can switch.
struct HomeView: View {
    @Environment(AppModel.self) private var app
    let member: Member
    @State private var settings = false
    @State private var engine: String?               // nil = no answer
    @State private var asked = false
    @State private var page: Page

    private enum Screen: Hashable { case one, two, seminar }
    private enum Page: String { case a = "A", b = "B" }

    init(member: Member) {
        self.member = member
        _page = State(initialValue: member.page == "B" ? .b : .a)
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if member.page == "admin" {
                        Picker("หน้า", selection: $page) {
                            Text("หน้า A").tag(Page.a)
                            Text("หน้า B").tag(Page.b)
                        }
                        .pickerStyle(.segmented)
                    }
                    switch page {
                    case .a:
                        Text("สวัสดี \(member.name)").font(.system(size: 24, weight: .bold))
                        Text("วันนี้จะแปลแบบไหน").foregroundStyle(Color.muted).padding(.bottom, 6)
                        choices
                    case .b:
                        Text("เลือกการแปล").font(.system(size: 24, weight: .bold))
                        Text("แต่ละแบบใช้อุปกรณ์ต่างกัน").font(.system(size: 15)).foregroundStyle(Color.muted)
                            .padding(.bottom, 6)
                        choicesB
                    }
                    status
                }
                .padding(16)
                .frame(maxWidth: 640)
                .frame(maxWidth: .infinity)
            }
            .background(Color.paper)
            .navigationTitle("หน้า \(page.rawValue)")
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
                case .seminar: SeminarView(app: app)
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

    @ViewBuilder private var choicesB: some View {
        VStack(alignment: .leading, spacing: 8) {
            heading("B.1", arrow(zh("กวางตุ้ง"), zh("จีนกลาง")), open: false)
            Text("คนพูดกวางตุ้ง แอปพูดเป็นจีนกลางออกลำโพง").font(.system(size: 15))
            Text("iPhone ต่อลำโพง · กดค้างเพื่อพูด").font(.system(size: 13)).foregroundStyle(Color.muted)
        }
        .modifier(Card())
        .accessibilityElement(children: .combine)
        NavigationLink(value: Screen.seminar) {
            VStack(alignment: .leading, spacing: 8) {
                heading("B.2", Text("สัมมนา ") + zh("จีนกลาง") + Text(" ↔ ") + th("ไทย"))
                directions {
                    direction("B.2.1", arrow(zh("จีนกลาง"), th("ไทย")))
                    direction("B.2.2", arrow(th("ไทย"), zh("จีนกลาง")))
                }
                Text("ไมค์ PTT 2 ตัว → audio interface → iPhone").font(.system(size: 13)).foregroundStyle(Color.muted)
            }
            .modifier(Card())
        }
        .buttonStyle(.plain)
        VStack(alignment: .leading, spacing: 8) {
            heading("B.3", Text("แปลคำเทศน์ต่อเนื่อง"), open: false)
            directions {
                direction("B.3.1", arrow(Text("พูด") + th("ไทย"), Text("เสียง") + zh("จีนกลาง")))
                direction("B.3.2", arrow(Text("พูด") + zh("จีนกลาง"), Text("เสียง") + th("ไทย")))
            }
            Text("XLR จากมิกเซอร์ → interface → iPhone → เครื่องส่ง UHF").font(.system(size: 13)).foregroundStyle(Color.muted)
        }
        .modifier(Card())
        .accessibilityElement(children: .combine)
    }

    private func zh(_ text: String) -> Text { Text(text).foregroundStyle(Color.zh) }
    private func th(_ text: String) -> Text { Text(text).foregroundStyle(Color.th) }

    private func arrow(_ from: Text, _ to: Text) -> Text { from + Text(" → ") + to }

    private func directions<Rows: View>(@ViewBuilder _ rows: () -> Rows) -> some View {
        VStack(alignment: .leading, spacing: 4) { rows() }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.paper, in: RoundedRectangle(cornerRadius: 12))
    }

    private func direction(_ code: String, _ title: Text) -> some View {
        HStack(spacing: 10) {
            Text(code).font(.system(size: 12, design: .monospaced)).foregroundStyle(Color.muted)
            title.font(.system(size: 15))
        }
    }

    private func heading(_ code: String, _ title: Text, open: Bool = true) -> some View {
        HStack(spacing: 10) {
            Text(code).font(.system(size: 13, weight: .medium, design: .monospaced)).foregroundStyle(Color.muted)
                .padding(.horizontal, 7).padding(.vertical, 2)
                .background(Color.paper, in: RoundedRectangle(cornerRadius: 6))
            title.font(.system(size: 18, weight: .semibold))
            Spacer(minLength: 0)
            if open {
                Image(systemName: "chevron.right").foregroundStyle(Color.muted).accessibilityHidden(true)
            } else {
                Text("ยังไม่เปิดใช้").font(.system(size: 13)).foregroundStyle(Color.muted)
            }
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
