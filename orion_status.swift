// ORION Status — tiny menu-bar control for the ORION agent.
// Click the antenna icon: Talk, Look at screen, Stop, Wake/Mute toggles, open HUD.
// While watch mode is on, the icon turns into an eye (checked every 3 s).
// Talks to the ORION bridge on 127.0.0.1:8765 (token read from ~/.orion_keys.json).
import AppKit
import Foundation

let BASE = "http://127.0.0.1:8765"
let KEYS = ("~/.orion_keys.json" as NSString).expandingTildeInPath

func token() -> String? {
    guard let d = FileManager.default.contents(atPath: KEYS),
          let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any],
          let t = o["bridge_token"] as? String, !t.isEmpty else { return nil }
    return t
}

func post(_ path: String, json: [String: Any]) {
    guard let t = token(), let url = URL(string: BASE + path) else { return }
    var r = URLRequest(url: url)
    r.httpMethod = "POST"
    r.timeoutInterval = 8
    r.setValue("application/json", forHTTPHeaderField: "Content-Type")
    r.setValue(t, forHTTPHeaderField: "x-orion-code")
    r.httpBody = try? JSONSerialization.data(withJSONObject: json)
    URLSession.shared.dataTask(with: r).resume()
}

/// Synchronous POST returning the JSON reply (nil when the bridge is down).
func postSync(_ path: String, json: [String: Any], timeout: Double = 2.0) -> [String: Any]? {
    guard let t = token(), let url = URL(string: BASE + path) else { return nil }
    var r = URLRequest(url: url)
    r.httpMethod = "POST"; r.timeoutInterval = timeout
    r.setValue("application/json", forHTTPHeaderField: "Content-Type")
    r.setValue(t, forHTTPHeaderField: "x-orion-code")
    r.httpBody = try? JSONSerialization.data(withJSONObject: json)
    let sem = DispatchSemaphore(value: 0)
    var out: [String: Any]? = nil
    URLSession.shared.dataTask(with: r) { d, _, _ in
        if let d = d { out = try? JSONSerialization.jsonObject(with: d) as? [String: Any] }
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + timeout + 0.5)
    return out
}

func bridgeUp() -> Bool {
    guard let url = URL(string: BASE + "/ping") else { return false }
    var r = URLRequest(url: url)
    r.httpMethod = "POST"; r.timeoutInterval = 1.2
    r.setValue("application/json", forHTTPHeaderField: "Content-Type")
    r.httpBody = Data("{}".utf8)
    let sem = DispatchSemaphore(value: 0)
    var ok = false
    URLSession.shared.dataTask(with: r) { _, resp, _ in
        if let h = resp as? HTTPURLResponse, h.statusCode == 200 { ok = true }
        sem.signal()
    }.resume()
    _ = sem.wait(timeout: .now() + 1.5)
    return ok
}

final class App: NSObject, NSApplicationDelegate, NSMenuDelegate {
    var item: NSStatusItem!
    var statusLine: NSMenuItem!
    var watchItem: NSMenuItem!
    var watching = false

    func applicationDidFinishLaunching(_ n: Notification) {
        NSApp.setActivationPolicy(.accessory)
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        if let b = item.button {
            if #available(macOS 11.0, *),
               let img = NSImage(systemSymbolName: "antenna.radiowaves.left.and.right",
                                 accessibilityDescription: "ORION") {
                b.image = img
            } else {
                b.title = "◉"
            }
            b.toolTip = "ORION — click for controls"
        }
        let m = NSMenu()
        m.delegate = self
        statusLine = NSMenuItem(title: "Bridge: checking…", action: nil, keyEquivalent: "")
        statusLine.isEnabled = false
        m.addItem(statusLine)
        m.addItem(.separator())
        add(m, "🎙  Talk to ORION", #selector(talk))
        add(m, "👁  Look at screen & ask", #selector(look))
        add(m, "⏹  Stop speaking", #selector(stopIt))
        watchItem = NSMenuItem(title: "Watch my screen (30 min)", action: #selector(toggleWatch), keyEquivalent: "")
        watchItem.target = self
        m.addItem(watchItem)
        m.addItem(.separator())
        add(m, "Wake word: ON", #selector(wakeOn))
        add(m, "Wake word: OFF", #selector(wakeOff))
        add(m, "Mute ORION (mic + voice)", #selector(muteOn))
        add(m, "Unmute ORION (live mic resumes)", #selector(muteOff))
        m.addItem(.separator())
        add(m, "Open ORION HUD", #selector(openHUD))
        add(m, "🪟  ORION Window (no browser UI)", #selector(openWindow))
        m.addItem(.separator())
        add(m, "Quit ORION Status", #selector(quit))
        item.menu = m
        Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in self?.pollWatch() }
    }

    func pollWatch() {
        DispatchQueue.global().async {
            let w = postSync("/agent_watch", json: ["action": "status"])?["watch"] as? [String: Any]
            DispatchQueue.main.async { self.applyWatch(w) }
        }
    }

    func applyWatch(_ w: [String: Any]?) {
        let on = (w?["on"] as? Bool) ?? false
        let left = ((w?["left_s"] as? Int) ?? 0) / 60
        watchItem.title = on ? "Stop watching screen (\(max(1, left)) min left)" : "Watch my screen (30 min)"
        if on == watching { return }
        watching = on
        guard let b = item.button else { return }
        if #available(macOS 11.0, *),
           let img = NSImage(systemSymbolName: on ? "eye.fill" : "antenna.radiowaves.left.and.right",
                             accessibilityDescription: on ? "ORION is watching your screen" : "ORION") {
            img.isTemplate = !on
            b.image = on ? img.withSymbolConfiguration(.init(paletteColors: [.systemPurple])) ?? img : img
        } else {
            b.title = on ? "👁" : "◉"
        }
        b.toolTip = on ? "ORION is watching your screen — click to stop" : "ORION — click for controls"
    }

    @objc func toggleWatch() {
        DispatchQueue.global().async {
            let w = postSync("/agent_watch", json: ["action": self.watching ? "off" : "on", "via": "menu bar"])?["watch"] as? [String: Any]
            DispatchQueue.main.async { self.applyWatch(w) }
        }
    }

    func add(_ m: NSMenu, _ t: String, _ sel: Selector) {
        let i = NSMenuItem(title: t, action: sel, keyEquivalent: "")
        i.target = self
        m.addItem(i)
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        DispatchQueue.global().async {
            let up = bridgeUp()
            DispatchQueue.main.async {
                self.statusLine.title = up ? "Bridge: ONLINE" : "Bridge: OFFLINE — open orion.app"
            }
        }
    }

    @objc func talk()    { send("listen") }
    @objc func look()    { send("vision") }
    @objc func stopIt()  { send("stop", focus: false) }
    @objc func wakeOn()  { send("wake_on", focus: false) }
    @objc func wakeOff() { send("wake_off", focus: false) }
    @objc func muteOn()  { send("mute_on", focus: false) }
    @objc func muteOff() { send("mute_off", focus: false) }

    /// Post a pulse. Interactive actions bring the HUD forward; if no page
    /// acknowledges within ~4.5s, open a fresh HUD tab with #pulse=<action>
    /// so the action ALWAYS happens somewhere visible.
    func send(_ action: String, focus: Bool = true) {
        guard let t = token(), let url = URL(string: BASE + "/pulse") else {
            if focus { openHUD() }
            return
        }
        var r = URLRequest(url: url)
        r.httpMethod = "POST"; r.timeoutInterval = 4
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.setValue(t, forHTTPHeaderField: "x-orion-code")
        r.httpBody = try? JSONSerialization.data(withJSONObject: ["action": action])
        URLSession.shared.dataTask(with: r) { data, _, _ in
            var pid: String? = nil
            if let d = data, let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                pid = o["id"] as? String
            }
            DispatchQueue.main.async {
                if focus { self.openHUD() }
                guard let id = pid else { return }
                DispatchQueue.main.asyncAfter(deadline: .now() + 4.5) {
                    self.checkAcked(id) { acked in
                        if !acked { self.openHUDWithPulse(action) }
                    }
                }
            }
        }.resume()
    }

    func checkAcked(_ id: String, done: @escaping (Bool) -> Void) {
        guard let t = token(), let url = URL(string: BASE + "/pulse") else { done(true); return }
        var r = URLRequest(url: url)
        r.httpMethod = "POST"; r.timeoutInterval = 4
        r.setValue("application/json", forHTTPHeaderField: "Content-Type")
        r.setValue(t, forHTTPHeaderField: "x-orion-code")
        r.httpBody = try? JSONSerialization.data(withJSONObject: ["action": "status", "id": id])
        URLSession.shared.dataTask(with: r) { data, _, _ in
            var acked = true
            if let d = data, let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                acked = (o["acked"] as? Bool) ?? true
            }
            done(acked)
        }.resume()
    }

    func openHUDWithPulse(_ action: String) {
        guard let t = token(), var c = URLComponents(string: BASE + "/") else { return }
        c.queryItems = [URLQueryItem(name: "k", value: t)]
        c.fragment = "pulse=" + action
        if let u = c.url { NSWorkspace.shared.open(u) }
    }

    @objc func openHUD() {
        guard let t = token(), var c = URLComponents(string: BASE + "/") else { return }
        c.queryItems = [URLQueryItem(name: "k", value: t)]
        if let u = c.url { NSWorkspace.shared.open(u) }
    }
    @objc func openWindow() {
        // chromeless app-mode window via the helper script (no tabs, no URL bar)
        let script = NSHomeDirectory() + "/Library/Application Support/orion/orion_hud.sh"
        if FileManager.default.fileExists(atPath: script) {
            let p = Process()
            p.executableURL = URL(fileURLWithPath: "/bin/bash")
            p.arguments = [script]
            try? p.run()
            return
        }
        openHUD()
    }

    @objc func quit() { NSApp.terminate(nil) }
}

let app = NSApplication.shared
let delegate = App()
app.delegate = delegate
app.run()
