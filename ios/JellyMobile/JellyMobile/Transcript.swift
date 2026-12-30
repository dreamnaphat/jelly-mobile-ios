import Foundation
import Observation

/// One sentence of the seminar.
struct Line: Identifiable, Equatable {
    let id: Int
    let mode: Mode
    let mic: Int?                                    // nil: spoken with a button on the screen
    let time = Date()
    var step: String?                                // what is being done; nil when it is over
    var source = ""
    var result = ""
    var problem: String?
}

/// What was said, oldest first. In memory only: never write this to disk or to a log.
@MainActor @Observable
final class Transcript {
    private(set) var lines: [Line] = []
    @ObservationIgnored private var lastID = 0

    func open(_ mode: Mode, mic: Int? = nil) -> Int {
        lastID += 1
        lines.append(Line(id: lastID, mode: mode, mic: mic, step: "กำลังฟัง…"))
        return lastID
    }

    func step(_ id: Int, _ step: String) { change(id) { $0.step = step } }

    func heard(_ id: Int, _ text: String) {
        change(id) {
            $0.source = text
            $0.step = "กำลังแปล…"
        }
    }

    func finish(_ id: Int, _ result: String) {
        change(id) {
            $0.result = result
            $0.step = nil
        }
    }

    func fail(_ id: Int, _ problem: String) {
        change(id) {
            $0.problem = problem
            $0.step = nil
        }
    }

    func remove(_ id: Int) { lines.removeAll { $0.id == id } }

    private func change(_ id: Int, _ edit: (inout Line) -> Void) {
        guard let i = lines.lastIndex(where: { $0.id == id }) else { return }
        edit(&lines[i])
    }
}
