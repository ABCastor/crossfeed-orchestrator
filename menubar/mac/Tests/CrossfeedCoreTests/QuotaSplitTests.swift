import CrossfeedCore
import Foundation
import XCTest

final class QuotaSplitTests: XCTestCase {
    func testPaceBarSplitsLocalAndOtherSegmentsInUsedMode() {
        let bar = PaceBarModel.make(used: 30, elapsed: 50, show: .used, full: false, otherUsed: 20)
        XCTAssertEqual(bar.segments, [
            BarSegment(from: 0, to: 10, kind: .fill),
            BarSegment(from: 10, to: 30, kind: .other),
            BarSegment(from: 30, to: 50, kind: .surplus),
        ])
    }

    func testLimitDecodesAttributionAndBuildsSplitLine() throws {
        let json = """
        {
          "kind": "window",
          "name": "weekly",
          "title": "Weekly",
          "minutes": 10080,
          "used_percent": 30,
          "resets": "Fri 12:00",
          "attribution": {
            "local_percent": 10.0,
            "other_percent": 20.0,
            "local_tokens": 12000000,
            "other_tokens_est": 24000000,
            "other_label": "Other / family",
            "basis": "quota_deltas",
            "shared": true
          }
        }
        """
        let limit = try JSONDecoder().decode(Limit.self, from: Data(json.utf8))
        XCTAssertEqual(limit.attribution?.otherPercent, 20.0)
        XCTAssertEqual(limit.attribution?.otherLabel, "Other / family")
        let bar = PaceBarModel.make(used: 30, elapsed: nil, show: .used, full: false, otherUsed: limit.attribution?.otherPercent)
        XCTAssertEqual(bar.segments, [
            BarSegment(from: 0, to: 10, kind: .fill),
            BarSegment(from: 10, to: 30, kind: .other),
        ])
    }
}
