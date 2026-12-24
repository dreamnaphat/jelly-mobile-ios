import SwiftUI

/// Speech Lab: a throwaway test app for phase 0 questions 2 and 7, not the real Jelly Mobile app.
@main
struct SpeechLabApp: App {
    var body: some Scene {
        WindowGroup {
            TabView {
                Tab("ถอดเสียงไทย", systemImage: "waveform") { ASRLabView() }
                Tab("เสียงพูด", systemImage: "speaker.wave.2") { VoiceLabView() }
                Tab("เสียงจากแมค", systemImage: "desktopcomputer") { MacVoiceLabView() }
            }
        }
    }
}
