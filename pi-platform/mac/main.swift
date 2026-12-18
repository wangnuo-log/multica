import Cocoa
import WebKit

let fm = FileManager.default
let qa = CommandLine.arguments.contains("--self-test")
let site = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    .appendingPathComponent(qa ? "Multica PI QA" : "Multica PI")
let port = qa ? 24132 : 24130
let desktopVersion = Bundle.main.infoDictionary!["CFBundleShortVersionString"] as! String
let resources = Bundle.main.resourceURL!
let selected = site.appendingPathComponent("mode")
let workspace = site.appendingPathComponent("workspace")

final class Desktop: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1160, height: 760),
                          styleMask: [.titled,.closable,.resizable,.miniaturizable],
                          backing: .buffered, defer: false)
    var web: WKWebView?
    var testPassword: String?
    var busy = false
    var local = false
    var origin: URL { URL(string: local ? "https://127.0.0.1:\(port)" : "https://localhost:13130")! }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSMenu()
        let menu = NSMenu()
        bar.addItem(withTitle: "Multica PI", action: nil, keyEquivalent: "").submenu = menu
        menu.addItem(withTitle: "切换站点…", action: #selector(choose), keyEquivalent: ",")
        menu.addItem(withTitle: "检查更新…", action: #selector(updates), keyEquivalent: "")
        menu.addItem(withTitle: "重新载入", action: #selector(refresh), keyEquivalent: "r")
        menu.addItem(.separator())
        menu.addItem(withTitle: "退出 Multica PI", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let edit = NSMenu(title: "编辑")
        bar.addItem(withTitle: "编辑", action: nil, keyEquivalent: "").submenu = edit
        for (name, selector, key) in [("撤销","undo:","z"),("剪切","cut:","x"),("复制","copy:","c"),
                                      ("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle: name, action: NSSelectorFromString(selector), keyEquivalent: key)
        }
        NSApp.mainMenu = bar
        window.title = "Multica PI"
        window.minSize = NSSize(width: 760, height: 500)
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        do { try fm.createDirectory(at: site, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]) }
        catch { alert("无法建立站点目录", error.localizedDescription); return }
        if qa {
            let password = UUID().uuidString
            if !fm.fileExists(atPath: workspace.path) { testPassword = password }
            start(true, ["email":"desktop@example.invalid", "password":password])
        } else if let mode = try? String(contentsOf: selected), mode == "existing" || fm.fileExists(atPath: workspace.path) {
            start(mode == "local")
        } else { choose() }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func alert(_ title: String, _ text: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        a.runModal()
    }

    @objc func refresh() { web?.reload() }

    @objc func updates() {
        let volumes = fm.mountedVolumeURLs(includingResourceValuesForKeys: nil) ?? []
        let candidates = volumes.map { $0.appendingPathComponent("Multica PI.app") }.compactMap { url -> (String, URL)? in
            guard let bundle = Bundle(url: url), bundle.bundleIdentifier == Bundle.main.bundleIdentifier,
                  let v = bundle.infoDictionary?["CFBundleShortVersionString"] as? String else { return nil }
            return (v, url)
        }
        guard let next = candidates.max(by: { $0.0.compare($1.0, options: .numeric) == .orderedAscending }) else {
            alert("当前版本 \(desktopVersion)", "请先打开可信来源的新版 Multica PI.dmg，再检查更新。仅检查已挂载的安装盘。")
            return
        }
        if next.0.compare(desktopVersion, options: .numeric) == .orderedDescending {
            alert("发现新版 \(next.0)", "当前版本 \(desktopVersion)。请先备份站点目录和 Docker 数据卷，退出应用，再拖入应用程序替换旧版。")
            NSWorkspace.shared.activateFileViewerSelecting([next.1])
        } else { alert("安装盘没有更新版本", "当前版本 \(desktopVersion) · 安装盘 \(next.0)") }
    }

    @objc func choose() {
        guard !busy else { return }
        let exists = fm.fileExists(atPath: workspace.path)
        let a = NSAlert()
        a.messageText = "选择 Multica PI 站点"
        a.informativeText = "已有站点使用本机 13130，沿用原账号和数据。独立站点使用 24130，需已安装并完成首次设置的 Docker Desktop。两个站点的数据互相独立。"
        a.addButton(withTitle: "接入已有站点")
        a.addButton(withTitle: exists ? "启动独立站点" : "创建独立站点…")
        a.addButton(withTitle: "取消")
        switch a.runModal() {
        case .alertFirstButtonReturn: start(false)
        case .alertSecondButtonReturn: if exists { start(true) } else { setup() }
        default: if web == nil { NSApp.terminate(nil) }
        }
    }

    func setup() {
        let a = NSAlert()
        a.messageText = "创建首个管理员"
        a.informativeText = "用邮箱和密码登录 Multica PI 工作区。请妥善保存密码。如上次配置中断，请填写原账号和密码。"
        let fields = [NSTextField(), NSSecureTextField(), NSSecureTextField()]
        let view = NSView(frame: NSRect(x: 0, y: 0, width: 330, height: 116))
        for i in 0..<3 {
            fields[i].frame = NSRect(x: 0, y: 80 - i*38, width: 330, height: 28)
            fields[i].placeholderString = ["管理员邮箱","密码（12 至 128 个字符）","确认密码"][i]
            view.addSubview(fields[i])
        }
        a.accessoryView = view
        a.window.initialFirstResponder = fields[0]
        a.addButton(withTitle: "创建并启动")
        a.addButton(withTitle: "返回")
        while a.runModal() == .alertFirstButtonReturn {
            let email = fields[0].stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
            let password = fields[1].stringValue
            if email.range(of: #"^[^@\s]+@[^@\s]+\.[^@\s]+$"#, options: .regularExpression) != nil,
               (12...128).contains(password.unicodeScalars.count), password == fields[2].stringValue {
                start(true, ["email":email, "password":password])
                return
            }
            a.messageText = "请核对邮箱、密码长度和两次输入"
        }
        choose()
    }

    func status(_ message: String) {
        let label = NSTextField(labelWithString: message)
        label.alignment = .center
        label.font = .systemFont(ofSize: 18, weight: .medium)
        let view = NSView(frame: window.contentView!.bounds)
        view.addSubview(label)
        label.translatesAutoresizingMaskIntoConstraints = false
        label.centerXAnchor.constraint(equalTo: view.centerXAnchor).isActive = true
        label.centerYAnchor.constraint(equalTo: view.centerYAnchor).isActive = true
        window.contentView = view
    }

    func start(_ independent: Bool, _ credentials: [String:String] = [:]) {
        local = independent
        busy = true
        web?.stopLoading()
        web = nil
        window.title = "Multica PI · " + (qa ? "隔离自检" : local ? "独立站点" : "已有站点")
        status(local ? "正在启动独立站点，首次载入离线服务可能需要几分钟…" : "正在连接本机 13130…")
        if !local { load(); return }
        DispatchQueue.global().async {
            let task = Process()
            task.executableURL = URL(fileURLWithPath: "/bin/bash")
            task.arguments = [resources.appendingPathComponent("start.sh").path, site.path, String(port)]
            task.environment = ["HOME":NSHomeDirectory(),"PATH":"/usr/bin:/bin","LANG":"en_US.UTF-8"]
            let pipe = Pipe()
            task.standardInput = pipe
            do {
                let log = site.appendingPathComponent("startup.log")
                fm.createFile(atPath: log.path, contents: nil, attributes: [.posixPermissions:0o600])
                let out = try FileHandle(forWritingTo: log)
                task.standardError = out
                task.standardOutput = out
                try task.run()
                pipe.fileHandleForWriting.write(try JSONSerialization.data(withJSONObject: credentials))
                pipe.fileHandleForWriting.closeFile()
                task.waitUntilExit()
                if task.terminationStatus == 0 { DispatchQueue.main.async { self.load() }; return }
            } catch {}
            DispatchQueue.main.async {
                self.failed("请确认 Docker Desktop 已安装并完成设置，端口 \(port) 空闲，且数据卷可用。启动日志位于 \(site.path)/startup.log")
            }
        }
    }

    func load() {
        let config = WKWebViewConfiguration()
        if qa { config.websiteDataStore = .nonPersistent() }
        let browser = WKWebView(frame: window.contentView!.bounds, configuration: config)
        browser.navigationDelegate = self
        browser.uiDelegate = self
        web = browser
        window.contentView = browser
        browser.load(URLRequest(url: origin.appendingPathComponent("login")))
    }

    func failed(_ detail: String) {
        busy = false
        status("连接失败。可从应用菜单切换站点。")
        alert("站点未就绪", detail)
        if !qa { choose() }
    }

    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
        guard view === web else { return }
        busy = false
        if !qa { try? (local ? "local" : "existing").write(to: selected, atomically: true, encoding: .utf8) }
        if qa {
            DispatchQueue.main.asyncAfter(deadline: .now()+3) {
                let login = self.testPassword
                self.testPassword = nil
                view.evaluateJavaScript("document.body.innerText.slice(0,200)") { text, _ in
                    try? (text as? String ?? "").write(to: site.appendingPathComponent("render.txt"), atomically: true, encoding: .utf8)
                }
                view.takeSnapshot(with: nil) { image, _ in
                    if let data = image?.tiffRepresentation {
                        try? NSBitmapImageRep(data: data)?.representation(using: .png, properties: [:])?.write(to: site.appendingPathComponent("window.png"))
                    }
                    if let password = login, view.url?.path == "/login" {
                        self.testLogin(view, password)
                    }
                }
            }
        }
    }

    private func testLogin(_ view: WKWebView, _ password: String) {
        let script = """
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        for (let [type, value] of [['email', 'desktop@example.invalid'], ['password', password]]) {
            const field = document.querySelector('input[type=' + type + ']');
            setter.call(field, value);
            field.dispatchEvent(new Event('input', {bubbles: true}));
        }
        document.querySelector('input[type=password]').form.requestSubmit();
        """
        view.callAsyncJavaScript(script, arguments: ["password":password], in: nil, in: .page) { _ in
            DispatchQueue.main.asyncAfter(deadline: .now()+10) {
                view.takeSnapshot(with: nil) { image, _ in
                    if let data = image?.tiffRepresentation {
                        try? NSBitmapImageRep(data: data)?.representation(using: .png, properties: [:])?.write(to: site.appendingPathComponent("after.png"))
                    }
                }
            }
        }
    }

    func webView(_ view: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { response in completionHandler(response == .OK ? panel.urls : nil) }
    }

    func webView(_ view: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let dialog = NSAlert()
        dialog.messageText = message
        dialog.addButton(withTitle: "确认")
        dialog.addButton(withTitle: "取消")
        completionHandler(dialog.runModal() == .alertFirstButtonReturn)
    }

    func webView(_ view: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        alert("Multica PI", message)
        completionHandler()
    }

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if view === web && (error as NSError).code != NSURLErrorCancelled { failed(error.localizedDescription) }
    }

    func webView(_ view: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard local, space.host == "127.0.0.1", space.port == port,
              let trust = space.serverTrust, let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
              let leaf = chain.first, let pin = try? Data(contentsOf: site.appendingPathComponent("tls/server.der")),
              SecCertificateCopyData(leaf) as Data == pin else { completionHandler(.performDefaultHandling, nil); return }
        SecTrustSetAnchorCertificates(trust, [leaf] as CFArray)
        if SecTrustEvaluateWithError(trust, nil) { completionHandler(.useCredential, URLCredential(trust: trust)) }
        else { completionHandler(.cancelAuthenticationChallenge, nil) }
    }

    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url else { decisionHandler(.cancel); return }
        if url.scheme == "https" && url.host == origin.host && url.port == origin.port {
            if action.targetFrame == nil { view.load(action.request); decisionHandler(.cancel) }
            else { decisionHandler(.allow) }
        } else if ["blob","about"].contains(url.scheme ?? "") { decisionHandler(.allow) }
        else { decisionHandler(.cancel) }
    }
}
let app = NSApplication.shared
let desktop = Desktop()
app.setActivationPolicy(.regular)
app.delegate = desktop
app.run()
