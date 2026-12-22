import Cocoa
import SwiftUI
import WebKit

let fm = FileManager.default
let qa = CommandLine.arguments.contains("--self-test")
#if LAYOUT_TEST
let site = URL(fileURLWithPath:ProcessInfo.processInfo.environment["PI_LAYOUT_OUTPUT"]!)
#elseif CLIENT_TRIAL
let site = fm.urls(for:.applicationSupportDirectory,in:.userDomainMask)[0]
    .appendingPathComponent("Multica PI 2.5.4 Connected Trial")
#elseif PREVIEW
let site = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    .appendingPathComponent("Multica PI 2.5.4 Preview")
#else
let site = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
    .appendingPathComponent(qa ? "Multica PI 2.3 QA" : "Multica PI")
#endif
let port = 24130
let desktopVersion = Bundle.main.infoDictionary!["CFBundleShortVersionString"] as! String
let resources = Bundle.main.resourceURL!

let workspace = site.appendingPathComponent("workspace")

final class Desktop: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKUIDelegate {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1160, height: 760),
                          styleMask: [.titled,.closable,.resizable,.miniaturizable],
                          backing: .buffered, defer: false)
    var web: WKWebView?
    let home = NSWindow(contentRect:NSRect(x:0,y:0,width:1150,height:735),
                        styleMask:[.titled,.closable,.resizable,.miniaturizable],
                        backing:.buffered,defer:false)
    var model: Desk?
    var teamAddress = { Team.standard.absoluteString }
    #if WEB_DESK
    var localUI: WebDesk?
    #endif
    var busy = false
    var local = false
    var origin = Team.standard

    @MainActor func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSMenu()
        let menu = NSMenu()
        bar.addItem(withTitle: "Multica PI", action: nil, keyEquivalent: "").submenu = menu
        menu.addItem(withTitle: "旧版完整工作台…", action: #selector(choose), keyEquivalent: ",")
        menu.addItem(withTitle: "检查更新…", action: #selector(updates), keyEquivalent: "")
        menu.addItem(withTitle: "重新载入旧版工作台", action: #selector(refresh), keyEquivalent: "r")
        menu.addItem(.separator())
        menu.addItem(withTitle: "退出 Multica PI", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let windows = NSMenu(title:"窗口")
        bar.addItem(withTitle:"窗口",action:nil,keyEquivalent:"").submenu = windows
        windows.addItem(withTitle:"个人与团队空间",action:#selector(showHome),keyEquivalent:"1")
        windows.addItem(withTitle:"关闭窗口",action:#selector(NSWindow.performClose(_:)),keyEquivalent:"w")
        NSApp.windowsMenu = windows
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
        window.isReleasedWhenClosed = false
        #if CLIENT_TRIAL
        home.title = "Multica PI 2.5.4 · 真实连接版"
        #elseif PREVIEW
        home.title = "Multica PI 2.5.4 · 离线模拟试用"
        #else
        home.title = "Multica PI"
        #endif
        home.appearance = NSAppearance(named:.aqua)
        home.minSize = NSSize(width:935,height:600)
        home.isReleasedWhenClosed = false
        home.center()
        home.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        do { try fm.createDirectory(at: site, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700]) }
        catch { alert("无法建立站点目录", error.localizedDescription); return }
        do {
            #if PREVIEW || LAYOUT_TEST
            let desk = try Desk(directory:site)
            #else
            let desk = try Desk(directory:site,catalog:qa ? [:] : ModelCatalog.read(ModelCatalog.localFile))
            if !qa { desk.chat.configured = Engine.configuredModels(home:fm.homeDirectoryForCurrentUser) }
            #endif
            #if CLIENT_TRIAL
            if !qa { desk.switchTo(.chat) }
            #endif
            model = desk
            #if PREVIEW || LAYOUT_TEST
            desk.api = Team(server:URL(string:"https://preview.invalid")!)
            desk.spaces = [Workspace(id:"lab",name:"模拟课题组"),Workspace(id:"read",name:"模拟协作组（只读）")]
            #endif
            #if PREVIEW
            if desk.rows.isEmpty {
                var project = Record(.projects,"组会准备")
                let folder = site.appendingPathComponent("文献资料")
                try fm.createDirectory(at:folder,withIntermediateDirectories:true)
                let sample = folder.appendingPathComponent("讨论提纲.txt")
                if !fm.fileExists(atPath:sample.path) {
                    try "模拟资料：整理本周文献与下周计划。".write(to:sample,atomically:true,encoding:.utf8)
                }
                project.analysisFolder = folder
                try desk.save(project)
                desk.chat.create(.claude,folder:folder)
                desk.chat.configure(title:"独立笔记",model:"")
                desk.chat.create(.codex,folder:folder,projectID:project.id)
                desk.chat.configure(title:"整理组会材料",model:"demo-fast")
                desk.chat.configure(title:"整理组会材料",model:"demo-local")
                desk.chat.draft = "梳理组会材料"
                desk.updatePersonal { $0.rules = [Routine(frequency:.manual),Routine(action:.review,frequency:.manual)] }
                Task {
                    await desk.chat.send()
                    desk.chat.selectFiles([sample])
                }
            }
            desk.switchTo(.chat)
            #endif
            if !qa {
                desk.tick(Date())
                Timer.scheduledTimer(withTimeInterval:30,repeats:true) { _ in
                    Task { @MainActor in
                        desk.tick(Date())
                        desk.remindStudent(Date())
                        if desk.personal.learning {
                            desk.updatePersonal { $0.infer(desk.chat.chats,names:desk.projectNames) }
                        }
                    }
                }
            }
            teamAddress = { desk.server }
            #if WEB_DESK
            let ui = WebDesk(self,desk)
            localUI = ui
            if qa { runChecks(desk, in:ui.browser) }
            #else
            let root = DeskView(desk:desk,legacy:choose,updates:updates)
            let view = NSHostingView(rootView:root)
            view.sizingOptions = []
            home.contentView = view
            if qa { runChecks(desk, in:view) }
            #endif
        } catch { alert("无法打开个人资料库",error.localizedDescription) }
    }

    @MainActor func applicationWillTerminate(_ notification: Notification) {
        model?.chat.stop()
    }

    @objc func showHome() { home.makeKeyAndOrderFront(nil) }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        home.makeKeyAndOrderFront(nil)
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func alert(_ title: String, _ text: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        a.runModal()
    }

    @objc func refresh() { if window.isKeyWindow { web?.reload() } }

    @objc func updates() {
        #if PREVIEW || LAYOUT_TEST
        alert("离线试用","此版本不连接外部服务。")
        #else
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
        #endif
    }

    @objc func choose() {
        #if PREVIEW || LAYOUT_TEST
        alert("离线试用","此版本不连接外部服务。")
        #elseif CLIENT_TRIAL
        start(false)
        #else
        guard !busy, !qa else { return }
        let exists = fm.fileExists(atPath: workspace.path)
        let a = NSAlert()
        a.messageText = "打开旧版完整工作台"
        a.informativeText = "团队工作台将打开 \(teamAddress())，需单独登录。旧版独立站点需要 Docker Desktop。两个入口均不读取本机 SQLite 资料库。"
        a.addButton(withTitle: "团队工作台")
        a.addButton(withTitle: exists ? "旧版独立站点" : "新建旧版站点…")
        a.addButton(withTitle: "取消")
        switch a.runModal() {
        case .alertFirstButtonReturn: start(false)
        case .alertSecondButtonReturn: if exists { start(true) } else { setup() }
        default: return
        }
        #endif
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
        #if PREVIEW || LAYOUT_TEST
        alert("离线试用","此版本不连接外部服务。")
        #else
        guard !busy, !qa else { return }
        if independent {
            origin = URL(string:"https://127.0.0.1:\(port)")!
        } else if let endpoint = try? Team.endpoint(teamAddress()) {
            origin = endpoint
        } else {
            alert("地址无效","请在团队空间设置 HTTPS 地址。")
            return
        }
        window.makeKeyAndOrderFront(nil)
        local = independent
        busy = true
        web?.stopLoading()
        web = nil
        window.title = "Multica PI · " + (local ? "旧版独立站点" : "团队工作台")
        status(local ? "正在旧版独立站点，首次载入离线服务可能需要几分钟…" : "正在连接团队平台…")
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
        #endif
    }

    func load() {
        let config = WKWebViewConfiguration()
        if !local { config.websiteDataStore = .nonPersistent() }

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
        choose()
    }

    func webView(_ view: WKWebView, didFinish navigation: WKNavigation!) {
        guard view === web else { return }
        busy = false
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
