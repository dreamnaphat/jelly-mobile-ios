import Foundation
import Security

/// GET /v1/me
struct Member: Decodable, Equatable {
    let name: String
    let page: String
    let modes: [String]
}

/// GET /v1/voices
struct Voice: Decodable, Identifiable, Equatable {
    let id: String
    let name: String
    let lang: String
    let ready: Bool
}

enum ServerError: LocalizedError {
    case unauthorized
    case message(String)

    var errorDescription: String? {
        switch self {
        case .unauthorized: return "รหัสสมาชิกไม่ถูกต้องหรือหมดอายุ"
        case .message(let text): return text
        }
    }
}

/// Thai text for the person holding the phone.
func explain(_ error: Error) -> String {
    if let error = error as? ServerError { return error.localizedDescription }
    if error is URLError { return "ต่อแมคไม่ได้ ตรวจเน็ตแล้วลองใหม่" }
    return error.localizedDescription
}

/// Where the Mac is and who is asking (docs/api.md).
struct Server: Sendable {
    let base: URL
    let key: String

    init(address: String, key: String) throws {
        let trimmed = address.trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: trimmed), let host = url.host(), !host.isEmpty else {
            throw ServerError.message("ที่อยู่เซิร์ฟเวอร์ไม่ถูกต้อง")
        }
        // The key must never cross a network unencrypted. Loopback is for the simulator.
        guard url.scheme == "https" || (url.scheme == "http" && ["127.0.0.1", "localhost"].contains(host)) else {
            throw ServerError.message("ที่อยู่ต้องขึ้นต้นด้วย https://")
        }
        base = url
        self.key = key.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func request(_ path: String, timeout: TimeInterval = 15) -> URLRequest {
        var r = URLRequest(url: base.appending(path: path), timeoutInterval: timeout)
        r.setValue("Bearer " + key, forHTTPHeaderField: "Authorization")
        return r
    }

    static func check(_ response: URLResponse) throws -> HTTPURLResponse {
        guard let http = response as? HTTPURLResponse else { throw ServerError.message("เซิร์ฟเวอร์ตอบผิดรูปแบบ") }
        switch http.statusCode {
        case 200: return http
        case 401: throw ServerError.unauthorized
        case 404: throw ServerError.message("แมคไม่มีเสียงหรือบริการนี้")
        case 429: throw ServerError.message("แมคกำลังสร้างเสียงอยู่หลายประโยค รอสักครู่")
        case 503: throw ServerError.message("แมคสร้างเสียงไม่สำเร็จ")
        default: throw ServerError.message("เซิร์ฟเวอร์ตอบ \(http.statusCode)")
        }
    }

    private func get<T: Decodable>(_ path: String, as type: T.Type) async throws -> T {
        let (data, response) = try await URLSession.shared.data(for: request(path))
        _ = try Self.check(response)
        do {
            return try JSONDecoder().decode(type, from: data)
        } catch {
            throw ServerError.message("เซิร์ฟเวอร์ตอบผิดรูปแบบ")
        }
    }

    func me() async throws -> Member { try await get("v1/me", as: Member.self) }
    func voices() async throws -> [Voice] { try await get("v1/voices", as: [Voice].self) }

    /// "ready", "loading", "down" or "off" (voices only). Answers 503 with the same body when not ready.
    func engineStatus() async throws -> String {
        struct Health: Decodable { let engine: String }
        let (data, _) = try await URLSession.shared.data(for: request("healthz", timeout: 8))
        guard let health = try? JSONDecoder().decode(Health.self, from: data) else {
            throw ServerError.message("เซิร์ฟเวอร์ตอบผิดรูปแบบ")
        }
        return health.engine
    }

    func speech(_ text: String, voice: String) throws -> URLRequest {
        var r = request("v1/tts", timeout: 30)
        r.httpMethod = "POST"
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.httpBody = try JSONSerialization.data(withJSONObject: ["voice": voice, "text": text])
        return r
    }

    func session() throws -> URLRequest {
        var r = request("v1/session")
        guard let url = r.url, var parts = URLComponents(url: url, resolvingAgainstBaseURL: false) else {
            throw ServerError.message("ที่อยู่เซิร์ฟเวอร์ไม่ถูกต้อง")
        }
        parts.scheme = parts.scheme == "https" ? "wss" : "ws"
        r.url = parts.url
        return r
    }
}

/// The member key is a login secret, so it lives in the Keychain, not in UserDefaults.
enum MemberKey {
    private static let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.jellymobile.app.member-key",
        kSecAttrAccount as String: "member",
    ]

    static func load() -> String? {
        var q = query
        q[kSecReturnData as String] = true
        var out: CFTypeRef?
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return nil }
        return String(decoding: data, as: UTF8.self)
    }

    static func save(_ key: String) -> Bool {
        delete()
        var q = query
        q[kSecValueData as String] = Data(key.utf8)
        q[kSecAttrAccessible as String] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        return SecItemAdd(q as CFDictionary, nil) == errSecSuccess
    }

    static func delete() { SecItemDelete(query as CFDictionary) }
}
