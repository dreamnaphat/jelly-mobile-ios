import SwiftUI

@main
struct JellyMobileApp: App {
    @State private var app = AppModel()

    var body: some Scene {
        WindowGroup {
            // Not a Group: that would run .task again at every change of stage.
            ZStack {
                switch app.stage {
                case .checking: ProgressView("กำลังต่อแมค…").frame(maxWidth: .infinity, maxHeight: .infinity)
                case .login: LoginView()
                case .offline(let reason): OfflineView(reason: reason)
                case .ready(let member): HomeView(member: member)
                }
            }
            .background(Color.paper.ignoresSafeArea())
            .foregroundStyle(Color.ink)
            .tint(Color.th)
            .preferredColorScheme(.light)
            .environment(app)
            .task { await app.restore() }
        }
    }
}

struct OfflineView: View {
    @Environment(AppModel.self) private var app
    let reason: String

    var body: some View {
        VStack(spacing: 16) {
            Image(systemName: "wifi.exclamationmark").font(.system(size: 44)).foregroundStyle(Color.muted)
            Text(reason).multilineTextAlignment(.center)
            Button("ลองใหม่") { Task { await app.restore() } }.buttonStyle(WideButton())
            Button("ออกจากระบบ") { app.logout() }.frame(minHeight: 44)
        }
        .padding(28)
        .frame(maxWidth: 480, maxHeight: .infinity)
        .frame(maxWidth: .infinity)
    }
}
