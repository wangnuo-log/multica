import WebKit
import SwiftUI


final class WebDesk: NSObject, WKNavigationDelegate, WKScriptMessageHandlerWithReply {
    unowned let app: Desktop
    let desk: Desk
    let tools = NSWindow(contentRect:NSRect(x:0,y:0,width:1100,height:675),
                         styleMask:[.titled,.closable,.resizable,.miniaturizable],backing:.buffered,defer:false)
    let browser: WKWebView
    var path = "/workspace/issues"
    var previous: [Record]?

    @MainActor init(_ app: Desktop, _ desk: Desk) {
        self.app = app
        self.desk = desk
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.setURLSchemeHandler(Assets(resources.appendingPathComponent("ui")),forURLScheme:"multicapi")
        browser = WKWebView(frame:app.home.contentView!.bounds,configuration:config)
        super.init()
        browser.configuration.userContentController.addScriptMessageHandler(self,contentWorld:.page,name:"library")
        browser.navigationDelegate = self
        app.home.contentView = browser
        tools.title = "本机资料与团队同步"
        tools.isReleasedWhenClosed = false
        tools.appearance = NSAppearance(named:.aqua)
        tools.contentView = NSHostingView(rootView: DeskView(desk:desk,legacy:app.choose,updates:app.updates))
        tools.center()
        NotificationCenter.default.addObserver(self,selector:#selector(refresh),
            name:NSWindow.didBecomeKeyNotification,object:app.home)
        let accessory = NSTitlebarAccessoryViewController()
        accessory.layoutAttribute = .right
        let buttons = NSStackView(views:[
            NSButton(title:"本机资料与附件",target:self,action:#selector(personal)),
            NSButton(title:"团队同步",target:self,action:#selector(team))
        ])
        buttons.setFrameSize(buttons.fittingSize)
        accessory.view = buttons
        app.home.addTitlebarAccessoryViewController(accessory)
        browser.load(URLRequest(url:URL(string:"multicapi://app/index.html")!))
    }

    @MainActor @objc func refresh() {
        guard let old = previous else { return }
        previous = nil
        if old != desk.rows {
            let controller = browser.configuration.userContentController
            controller.removeAllUserScripts()
            if let data = try? JSONEncoder().encode(path), let json = String(data:data,encoding:.utf8) {
                controller.addUserScript(WKUserScript(source:"window.startPath="+json,
                    injectionTime:.atDocumentStart,forMainFrameOnly:true))
            }
            browser.reload()
        }
    }

    @MainActor @objc func personal() { show(.personal) }
    @MainActor @objc func team() { show(.team) }
    @MainActor func show(_ mode: Pane, _ section: Section = .tasks) {
        if previous == nil { previous = desk.rows }
        if tools.attachedSheet == nil { desk.switchTo(mode,section) }
        tools.makeKeyAndOrderFront(nil)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(action.request.url?.absoluteString == "multicapi://app/index.html" ? .allow : .cancel)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        Task { @MainActor in
        guard message.frameInfo.isMainFrame, message.webView === browser,
              browser.url?.absoluteString == "multicapi://app/index.html",
              let body = message.body as? [String:Any], let type = body["type"] as? String else {
            replyHandler(nil,"非法请求")
            return
        }
        do {
            let coder = JSONEncoder()
            coder.dateEncodingStrategy = .iso8601
            var result = ""
            let id = body["id"] as? String ?? ""
            let kind = Section(rawValue:body["kind"] as? String ?? "")
            switch type {
            case "route":
                if let next = body["path"] as? String, next.hasPrefix("/workspace/") { path = next }
            case "read":
                result = String(decoding:try coder.encode(desk.rows),as:UTF8.self)
            case "write":
                guard let kind = kind, [.projects,.tasks].contains(kind),
                      let data = body["data"] as? [String:Any] else { throw Problem("无效数据") }
                let saved = try desk.apply(kind,id,body["sub"] as? String ?? "",data)
                result = String(decoding:try coder.encode(saved),as:UTF8.self)
            case "team": team()
            case "tools": personal()
            case "legacy": app.choose()
            case "edit":
                guard let kind = kind else { throw Problem("无效类型") }
                show(.personal,kind)
                if desk.editing == nil {
                    if id.isEmpty { desk.editing = Record(kind) }
                    else if let row = desk.rows.first(where:{$0.id == id}) { desk.open(row) }
                }
            default: throw Problem("不支持该操作")
            }
            replyHandler(result,nil)
        } catch { replyHandler(nil,error.localizedDescription) }
        }
    }
}

// The team sheet has its own web process storage and a read-only message handler.
// It never receives the personal library, a password or an API token.
struct TeamBoard: NSViewRepresentable {
    let snapshot: Snapshot
    final class Reader: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate {
        let snapshot: Snapshot
        init(_ snapshot: Snapshot) { self.snapshot = snapshot }
        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            decisionHandler(action.request.url?.absoluteString == "multicapi://app/index.html" ? .allow : .cancel)
        }
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                                   replyHandler: @escaping (Any?, String?) -> Void) {
            guard message.frameInfo.isMainFrame,
                  message.webView?.url?.absoluteString == "multicapi://app/index.html",
                  let type = (message.body as? [String:Any])?["type"] as? String else {
                replyHandler(nil,"无效来源")
                return
            }
            if type == "route" { replyHandler("",nil); return }
            guard type == "read", let data = try? JSONEncoder().encode(snapshot) else {
                replyHandler(nil,"只读预览，请返回团队同步窗口操作。")
                return
            }
            replyHandler(String(decoding:data,as:UTF8.self),nil)
        }
    }

    func makeCoordinator() -> Reader { Reader(snapshot) }
    static func preview(_ reader: Reader) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.setURLSchemeHandler(Assets(resources.appendingPathComponent("ui")),forURLScheme:"multicapi")
        config.userContentController.addScriptMessageHandler(reader,contentWorld:.page,name:"library")
        let view = WKWebView(frame:.zero,configuration:config)
        view.navigationDelegate = reader
        view.load(URLRequest(url:URL(string:"multicapi://app/index.html")!))
        return view
    }
    func makeNSView(context: Context) -> WKWebView { Self.preview(context.coordinator) }
    func updateNSView(_ view: WKWebView, context: Context) {}
}
