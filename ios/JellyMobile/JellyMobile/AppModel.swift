import Observation
import Foundation

@MainActor @Observable
final class AppModel {
    enum Stage: Equatable {
        case checking
        case login
        case offline(String)                         // signed in, but the Mac did not answer
        case ready(Member)
    }

    private(set) var stage: Stage = .checking
    private(set) var server: Server?
    private(set) var voices: [Voice] = []
    private(set) var loginNotice: String?
    /// Voice id per language, chosen in settings. No choice yet: the first voice the Mac lists.
    private(set) var voiceChoice: [String: String] =
        UserDefaults.standard.dictionary(forKey: "voiceChoice") as? [String: String] ?? [:]

    /// Set at build time by SERVER_HOST in Config/Local.xcconfig. Nil: the login screen asks for the address.
    static let builtInAddress: String? = {
        guard let host = Bundle.main.object(forInfoDictionaryKey: "ServerHost") as? String, host.contains(".") else { return nil }
        return "https://" + host
    }()

    /// The built-in address wins, so an update of the app can move everyone to a new one.
    var savedAddress: String { Self.builtInAddress ?? UserDefaults.standard.string(forKey: "serverAddress") ?? "" }

    /// At launch, and from the retry button.
    func restore() async {
        guard let key = MemberKey.load(), let server = try? Server(address: savedAddress, key: key) else {
            stage = .login
            return
        }
        stage = .checking
        self.server = server
        do {
            stage = .ready(try await server.me())
            await loadVoices()
        } catch ServerError.unauthorized {
            logout(because: "รหัสสมาชิกหมดอายุหรือถูกยกเลิก ใส่รหัสใหม่")
        } catch {
            stage = .offline(explain(error))
        }
    }

    /// Returns what went wrong, or nil.
    func login(address: String, key: String) async -> String? {
        do {
            let server = try Server(address: address, key: key)
            let member = try await server.me()
            guard MemberKey.save(server.key) else { return "เก็บรหัสในเครื่องไม่สำเร็จ ลองใหม่อีกครั้ง" }
            UserDefaults.standard.set(server.base.absoluteString, forKey: "serverAddress")
            self.server = server
            loginNotice = nil
            stage = .ready(member)
            Task { await loadVoices() }
            return nil
        } catch {
            return explain(error)
        }
    }

    func logout(because reason: String? = nil) {
        MemberKey.delete()
        server = nil
        voices = []
        loginNotice = reason
        stage = .login
    }

    /// Sign out if the server no longer accepts the key; a network problem changes nothing.
    func checkKey() async {
        guard let server else { return }
        do {
            _ = try await server.me()
        } catch ServerError.unauthorized {
            if self.server?.key == server.key { logout(because: "รหัสสมาชิกหมดอายุหรือถูกยกเลิก ใส่รหัสใหม่") }
        } catch {}
    }

    // MARK: Voices

    func loadVoices() async {
        guard let server, let list = try? await server.voices() else { return }
        voices = list
    }

    func voices(for lang: String) -> [Voice] { voices.filter { $0.lang == lang } }

    func selectedVoice(for lang: String) -> Voice? {
        let list = voices(for: lang)
        return list.first { $0.id == voiceChoice[lang] } ?? list.first
    }

    func choose(_ voice: Voice) {
        voiceChoice[voice.lang] = voice.id
        UserDefaults.standard.set(voiceChoice, forKey: "voiceChoice")
    }

    func voice(for lang: String) async throws -> Voice {
        if voices(for: lang).isEmpty { await loadVoices() }
        guard let voice = selectedVoice(for: lang) else {
            throw ServerError.message("แมคยังไม่ได้เปิดเสียง" + (lang == "th" ? "ไทย" : "จีน"))
        }
        return voice
    }
}
