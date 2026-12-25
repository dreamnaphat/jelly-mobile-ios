import Foundation

/// One message from /v1/session.
struct Reply: Decodable, Sendable {
    let type: String
    let id: Int?
    let text: String?
    let lang: String?
    let code: String?
    // Page A, in `done` (docs/api.md, "ยืนยันก่อนพูด").
    let confirm: Bool?
    let back: String?
    let question: Bool?
    let warn: [String]?
}

/// One WebSocket to /v1/session. Frames go out in the order `send` is called, from any thread.
/// Frames sent before the connection is up wait for it.
final class Link: Sendable {
    private enum Frame: Sendable {
        case text(String)
        case audio(Data)
    }

    private let socket: URLSessionWebSocketTask
    private let outbox: AsyncStream<Frame>.Continuation

    init(_ request: URLRequest,
         onReply: @escaping @MainActor @Sendable (Reply) -> Void,
         onClose: @escaping @MainActor @Sendable () -> Void) {
        let socket = URLSession.shared.webSocketTask(with: request)
        let (frames, outbox) = AsyncStream<Frame>.makeStream()
        self.socket = socket
        self.outbox = outbox
        socket.resume()

        let pump = Task {
            do {
                for await frame in frames {
                    switch frame {
                    case .text(let s): try await socket.send(.string(s))
                    case .audio(let d): try await socket.send(.data(d))
                    }
                }
            } catch {
                socket.cancel()                      // ends the receive loop below
            }
        }
        // Tunnels drop idle connections, and a dead one is otherwise noticed only on the next press.
        let ping = Task<Void, Error> {
            while true {
                try await Task.sleep(for: .seconds(25))
                socket.sendPing { error in if error != nil { socket.cancel() } }
            }
        }
        Task {
            while let message = try? await socket.receive() {
                guard case .string(let s) = message,
                      let reply = try? JSONDecoder().decode(Reply.self, from: Data(s.utf8)) else { continue }
                await onReply(reply)
            }
            pump.cancel()
            ping.cancel()
            outbox.finish()
            socket.cancel()
            await onClose()
        }
    }

    private func send(_ object: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: object) else { return }
        outbox.yield(.text(String(decoding: data, as: UTF8.self)))
    }

    func start(_ id: Int, _ mode: Mode) { send(["type": "start", "id": id, "mode": mode.rawValue]) }
    func audio(_ pcm: Data) { outbox.yield(.audio(pcm)) }
    func end(_ id: Int) { send(["type": "end", "id": id]) }
    func cancel(_ id: Int) { send(["type": "cancel", "id": id]) }
    func text(_ id: Int, _ mode: Mode, _ text: String) {
        send(["type": "text", "id": id, "mode": mode.rawValue, "text": text])
    }

    func close() { socket.cancel(with: .goingAway, reason: nil) }
}
