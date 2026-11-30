// ORION (personal build): watches for the Mac's own permission popups and tells the bridge, one line per change:
//   "on <owner>"  a new popup appeared      "off"  the last one went away
// It reads only which system helper owns each window and how big it is. That needs no permission.
// The downloadable app does the same inside its own shell (shell/main.swift), so it does not ship this helper.
import CoreGraphics
import Foundation

setvbuf(stdout, nil, _IOLBF, 0)
let owners: Set<String> = ["UserNotificationCenter", "universalAccessAuthWarn", "CoreServicesUIAgent", "SecurityAgent"]
var known = Set<Int>()
var seeded = false
while true {
    if getppid() == 1 { exit(0) }                          // the bridge is gone
    var now = Set<Int>()
    var newest = ""
    if let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] {
        for w in list {
            guard let o = w[kCGWindowOwnerName as String] as? String, owners.contains(o),
                  let n = w[kCGWindowNumber as String] as? Int,
                  let b = w[kCGWindowBounds as String] as? [String: Any] else { continue }
            if ((b["Width"] as? Double) ?? 0) < 200 || ((b["Height"] as? Double) ?? 0) < 90 { continue }
            now.insert(n)
            if !known.contains(n) { newest = o }
        }
    }
    if !seeded {
        seeded = true                                      // what was already open does not count
        known = now
    } else {
        let fresh = !now.subtracting(known).isEmpty
        let gone = !known.isEmpty && now.isEmpty
        known = now
        if fresh { print("on \(newest)") } else if gone { print("off") }
    }
    usleep(600_000)
}
