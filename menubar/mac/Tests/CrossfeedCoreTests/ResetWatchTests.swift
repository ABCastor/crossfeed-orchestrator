import Foundation
import XCTest
@testable import CrossfeedCore

final class ResetWatchTests: XCTestCase {
    let now = Date(timeIntervalSince1970: 1_800_000_000)

    func needs(_ used: Int, seconds: Int, watch: Bool = true, active: Bool = true, error: Bool = false) throws -> Bool {
        let clock = ISO8601DateFormatter().string(from: now.addingTimeInterval(Double(seconds)))
        var row: [String: Any] = [
            "pool": "example-plan", "name": "Example", "level": "off", "watch_plan_resets": watch,
            "limits": [["kind": "window", "active": active, "used_percent": used, "reset_at": clock]]
        ]
        if error { row["gauge_error"] = "Read failed" }
        let data = try JSONSerialization.data(withJSONObject: row)
        return try JSONDecoder().decode(Pool.self, from: data).needsResetCheck(at: now)
    }

    func testFastWatchFollowsTheMeasuredReaderNotTheProviderNameOrDispatchSwitch() throws {
        XCTAssertTrue(try needs(100, seconds: 900))
        XCTAssertTrue(try needs(3, seconds: 20))
        XCTAssertTrue(try needs(3, seconds: -100))
        XCTAssertFalse(try needs(3, seconds: 120))
        XCTAssertFalse(try needs(3, seconds: -601))
    }

    func testUnknownInactiveFailedAndIdleMetersDoNotRequestFasterReads() throws {
        XCTAssertFalse(try needs(100, seconds: 0, watch: false))
        XCTAssertFalse(try needs(100, seconds: 30, active: false))
        XCTAssertFalse(try needs(100, seconds: 0, error: true))
        XCTAssertFalse(try needs(0, seconds: 20))
    }
}
