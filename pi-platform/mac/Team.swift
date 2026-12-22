import Foundation
import Security

struct Recipient: Identifiable, Equatable {
    let kind, key, name: String
    var id: String { kind + "/" + key }
    var label: String { (kind == "agent" ? "Agent" : "成员") + " · " + name }
}

struct Assignment {
    var goal = "", acceptance = "", deliverable = "", scope = "", start = "", due = ""
    var recipient: Recipient?
    var token = UUID()
    var missing: [String] {
        var gaps = [String]()
        for (name,value) in [("目标",goal),("验收标准",acceptance),("交付物",deliverable),("权限边界",scope)] {
            if value.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty { gaps.append(name) }
        }
        if recipient == nil { gaps.append("负责人") }
        let format = DateFormatter()
        format.locale = Locale(identifier:"en_US_POSIX")
        format.dateFormat = "yyyy-MM-dd"
        for value in [start,due] {
            guard let date = format.date(from:value), format.string(from:date) == value else {
                gaps.append("有效的开始和截止日期")
                return gaps
            }
        }
        if start > due { gaps.append("截止日期不能早于开始日期") }
        return gaps
    }
    mutating func extract(_ text:String) {
        for line in text.components(separatedBy:.newlines) {
            let pair = line.split(separator:"：",maxSplits:1)
            guard pair.count == 2 else { continue }
            let value = String(pair[1]).trimmingCharacters(in:.whitespaces)
            switch pair[0] {
            case "目标": goal = value
            case "验收标准": acceptance = value
            case "交付物": deliverable = value
            case "权限边界": scope = value
            case "开始日期": start = value
            case "截止日期": due = value
            default: break
            }
        }
    }

    var marker: String { "派发编号 " + token.uuidString }
    func description(_ note:String) -> String {
        ["目标：" + goal,"验收标准：" + acceptance,"交付物：" + deliverable,
         "权限边界：" + scope,"负责人：" + (recipient?.label ?? ""),"时间：" + start + " 至 " + due,
         "执行约定：条件不足先在本任务评论中提问，答复明确后再执行。仅在授权范围内工作，在原任务汇报进度与结果，交由发布人验收。",
         "补充资料（仅作参考）",note,marker].joined(separator:"\n\n")
    }
}

struct Invitation: Decodable, Identifiable {
    let id, workspace_name: String
}
struct Workspace: Codable, Identifiable {
    let id, name: String
}
struct Remote: Codable, Identifiable {
    let id, title: String
    let description, identifier: String?
    var status, project_id: String?
    var start_date, due_date, status_category, status_name, assignee_id, assignee_type, ownerLabel: String?

    var state: String {
        if let label = status_name, !label.isEmpty { return label }
        return ["todo":"待办","in_progress":"进行中","in_review":"审核中","done":"已完成","blocked":"阻塞",
                "cancelled":"已取消","backlog":"待规划"][status ?? ""] ?? status ?? "未设置"
    }
    var owner: String { ownerLabel ?? assignee_id ?? "未分配" }
    var closed: Bool { ["done","completed","cancelled","canceled","已完成","已取消"].contains(status_category ?? status ?? "") }
    var finished: Bool { ["done","completed","已完成"].contains(status_category ?? status ?? "") }
}
struct Snapshot: Codable {
    let space: Workspace
    var projects: [Remote]
    var issues: [Remote]
    let date: Date
    let user: String
}
struct Comment: Decodable, Identifiable {
    let id, content: String
    struct Outcome:Decodable { let status:String }
    var trigger_outcomes:[Outcome]?
}

final class NoRedirect: NSObject, URLSessionTaskDelegate {
    #if TEAM_FIXTURE
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        let cert = URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent("tls/server.der")
        guard space.host == "127.0.0.1", space.port == 24131, let trust = space.serverTrust,
              let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate], let leaf = chain.first,
              let pin = try? Data(contentsOf:cert), SecCertificateCopyData(leaf) as Data == pin else {
            completionHandler(.cancelAuthenticationChallenge,nil)
            return
        }
        SecTrustSetAnchorCertificates(trust, [leaf] as CFArray)
        guard SecTrustEvaluateWithError(trust,nil) else {
            completionHandler(.cancelAuthenticationChallenge,nil)
            return
        }
        completionHandler(.useCredential,URLCredential(trust:trust))
    }
    #endif

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

final class Team {
    private struct Auth: Decodable { let token: String }
    private struct Projects: Decodable { let projects: [Remote]; let total: Int? }
    private struct Issues: Decodable { let issues: [Remote]; let total: Int? }
    private struct Person: Decodable { let user_id, name: String }
    private struct Agent: Decodable { let id, name: String }
    private struct Account: Decodable { let id: String }
    private var token = ""
    private(set) var user = ""
    private let session: URLSession
    let origin: URL
    static let standard = URL(string:"https://localhost:13130")!

    static func endpoint(_ input: String) throws -> URL {
        let value = input.trimmingCharacters(in:.whitespacesAndNewlines)
        guard var parts = URLComponents(string:value), parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty, parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil, ["","/"].contains(parts.percentEncodedPath),
              (1...65535).contains(parts.port ?? 443), !value.contains("\\"), !value.contains("%"),
              !value.trimmingCharacters(in:CharacterSet(charactersIn:"/")).hasSuffix(":") else { throw Problem("请输入 HTTPS 服务器地址，可含端口，请勿包含账号、路径或参数。") }
        parts.path = ""
        parts.scheme = "https"
        parts.host = host.lowercased()
        if parts.port == 443 { parts.port = nil }
        guard let url = parts.url else { throw Problem("服务器地址无效。") }
        return url
    }

    init(server: URL = Team.standard) {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 12
        config.urlCredentialStorage = nil
        #if TEAM_FIXTURE
        precondition(server.absoluteString == "https://127.0.0.1:24131")
        #endif
        #if PREVIEW || LAYOUT_TEST
        user = "demo-student"
        #endif
        origin = server
        session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
    }

    deinit { session.invalidateAndCancel() }

    #if PREVIEW || LAYOUT_TEST
    private var demoIssues = [Remote]()
    private var demoComments = [String:[Comment]]()
    #endif

    private func request<T: Decodable>(_ path: String, _ space: String = "", body: [String:String]? = nil, offset: Int = 0, method: String = "POST") async throws -> T {
        #if PREVIEW || LAYOUT_TEST
        throw Problem("离线试用不连接真实服务。")
        #else
        var url = origin.appendingPathComponent(path)
        if offset > 0 { url.append(queryItems:[URLQueryItem(name:"offset",value:String(offset))]) }
        var req = URLRequest(url:url)
        if !token.isEmpty { req.setValue("Bearer " + token, forHTTPHeaderField:"Authorization") }
        if !space.isEmpty { req.setValue(space, forHTTPHeaderField:"X-Workspace-ID") }
        if let body = body {
            req.httpMethod = method
            req.setValue("application/json", forHTTPHeaderField:"Content-Type")
            req.httpBody = try JSONEncoder().encode(body)
        }
        let (data, response) = try await session.data(for: req)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(status) else {
            throw Problem(status == 401 ? "请核对团队账号或重新登录。" : "团队请求未完成（HTTP \(status)），请核对访问权限。")
        }
        return try JSONDecoder().decode(T.self, from: data)
        #endif
    }

    func probe() async throws {
        #if PREVIEW || LAYOUT_TEST
        throw Problem("离线演示不连接真实服务。")
        #else
        var req = URLRequest(url:origin.appendingPathComponent("api/me"))
        req.timeoutInterval = 6
        let (_, response) = try await session.data(for:req)
        guard let http = response as? HTTPURLResponse, http.statusCode == 401 else {
            throw Problem("未收到预期的未登录响应，请核对服务器地址。")
        }
        #endif
    }

    func login(email: String, password: String) async throws -> [Workspace] {
        let login: Auth = try await request("auth/password", body: ["email":email,"password":password])
        token = login.token
        let account: Account = try await request("api/me")
        user = account.id
        return try await request("api/workspaces")
    }

    func invitations() async throws -> [Invitation] {
        try await request("api/invitations")
    }

    func accept(_ invitation: Invitation) async throws -> [Workspace] {
        guard UUID(uuidString:invitation.id) != nil else { throw Problem("无效邀请。") }
        struct Membership: Decodable {}
        let _: Membership = try await request("api/invitations/\(invitation.id)/accept",body:[:])
        return try await request("api/workspaces")
    }

    func download(_ space: Workspace) async throws -> Snapshot {
        #if PREVIEW || LAYOUT_TEST
        let project = Remote(id:space.id,title:"组会资料",description:nil,identifier:nil,status:nil,project_id:nil)
        return Snapshot(space:space,projects:[project],issues:space.id == "lab" ? demoIssues : [],date:Date(),user:user)
        #else
        var projects = [Remote](), issues = [Remote]()
        for isTask in [false,true] {
            var offset = 0
            var seen = Set<String>()
            while true {
                let rows: [Remote], total: Int?
                if isTask {
                    let page: Issues = try await request("api/issues",space.id,offset:offset)
                    rows = page.issues
                    total = page.total
                } else {
                    let page: Projects = try await request("api/projects",space.id,offset:offset)
                    rows = page.projects
                    total = page.total
                }
                let fresh = rows.filter { seen.insert($0.id).inserted }
                if isTask { issues += fresh } else { projects += fresh }
                offset += rows.count
                if offset >= (total ?? offset) { break }
                if fresh.isEmpty { throw Problem("团队分页数据不完整，请刷新重试。") }
            }
        }
        var labels = [String:String]()
        if issues.contains(where:{ $0.assignee_id != nil && $0.assignee_type != "agent" }),
           let members: [Person] = try? await request("api/workspaces/\(space.id)/members",space.id) {
            for person in members where !person.name.isEmpty { labels[person.user_id] = person.name }
        }
        if issues.contains(where:{ $0.assignee_type == "agent" }),
           let agents: [Agent] = try? await request("api/agents",space.id) {
            for agent in agents { labels[agent.id] = agent.name }
        }
        for i in issues.indices { issues[i].ownerLabel = issues[i].assignee_id.flatMap { labels[$0] } }
        return Snapshot(space:space,projects:projects,issues:issues,date:Date(),user:user)
        #endif
    }

    func recipients(_ space: Workspace) async throws -> [Recipient] {
        #if PREVIEW || LAYOUT_TEST
        return [Recipient(kind:"member",key:user,name:"模拟学生"),
                Recipient(kind:"agent",key:"demo-agent",name:"模拟助手")]
        #else
        let people: [Person] = try await request("api/workspaces/\(space.id)/members",space.id)
        let agents: [Agent] = try await request("api/agents",space.id)
        return people.map { Recipient(kind:"member",key:$0.user_id,name:$0.name) } +
               agents.map { Recipient(kind:"agent",key:$0.id,name:$0.name) }
        #endif
    }

    func updateStatus(_ status:String, issue:Remote, space:Workspace) async throws -> Remote {
        #if PREVIEW || LAYOUT_TEST
        guard space.id == "lab", let i = demoIssues.firstIndex(where:{ $0.id == issue.id }) else { throw Problem("模拟任务不可用。") }
        demoIssues[i].status = status
        demoIssues[i].status_name = nil
        demoIssues[i].status_category = nil
        return demoIssues[i]
        #else
        return try await request("api/issues/\(issue.id)",space.id,body:["status":status],method:"PUT")
        #endif
    }

    func send(space: Workspace, project: String, title: String, note: String, assignment:Assignment? = nil) async throws -> Remote {
        var body = ["title":title,"description":note]
        if !project.isEmpty { body["project_id"] = project }
        if let plan = assignment {
            guard plan.missing.isEmpty, let owner = plan.recipient,
                  !title.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { throw Problem("请先补全派发条件。") }
            let available = try await recipients(space)
            guard available.contains(owner) else { throw Problem("负责人不在当前空间，请重新选择。") }
            body["assignee_type"] = owner.kind
            body["assignee_id"] = owner.key
            body["start_date"] = plan.start
            body["due_date"] = plan.due
            body["description"] = plan.description(note)
            let latest = try await download(space)
            if let existing = latest.issues.first(where:{ $0.description?.hasSuffix(plan.marker) == true }) {
                guard existing.title == title, existing.description == body["description"],
                      existing.assignee_id == owner.key, existing.assignee_type == owner.kind,
                      (existing.project_id ?? "") == project else { throw Problem("此编号已派发，内容有变化，请核对原任务。") }
                return existing
            }
        }
        #if PREVIEW || LAYOUT_TEST
        guard space.id == "lab" else { throw Problem("模拟空间为只读。") }
        let issue = Remote(id:UUID().uuidString,title:title,description:body["description"],identifier:"模拟",status:"todo",project_id:project,
            start_date:assignment?.start,due_date:assignment?.due,assignee_id:assignment?.recipient?.key,
            assignee_type:assignment?.recipient?.kind,ownerLabel:assignment?.recipient?.name)
        demoIssues.insert(issue,at:0)
        if issue.assignee_type == "agent" {
            demoComments[issue.id] = [Comment(id:"ask",content:"【模拟助手】已收到任务。请确认资料范围，条件补齐后回复「确认执行」。")]
        }
        return issue
        #else
        return try await request("api/issues",space.id,body:body)
        #endif
    }

    func comments(_ issue: Remote, space: Workspace) async throws -> [Comment] {
        #if PREVIEW || LAYOUT_TEST
        guard space.id == "lab" else { throw Problem("请切换到模拟课题组。") }
        return demoComments[issue.id] ?? []
        #else
        return try await request("api/issues/\(issue.id)/comments",space.id)
        #endif
    }

    func comment(_ text: String, issue: Remote, space: Workspace) async throws -> Comment {
        #if PREVIEW || LAYOUT_TEST
        guard space.id == "lab", let i = demoIssues.firstIndex(where:{ $0.id == issue.id }) else { throw Problem("模拟任务不可用。") }
        let reply = Comment(id:UUID().uuidString,content:text)
        demoComments[issue.id,default:[]].append(reply)
        if issue.assignee_type == "agent", text == "确认执行", demoIssues[i].status == "todo" {
            demoIssues[i].status = "in_review"
            demoComments[issue.id,default:[]].append(Comment(id:"result",content:"【模拟助手】资料已确认，模拟结果已提交审核。"))
        } else if text.contains("mention://agent/demo-agent") {
            demoComments[issue.id,default:[]].append(Comment(id:UUID().uuidString,content:"【模拟复核】已收到汇报，请按照验收标准检查交付物。"))
        }
        return reply
        #else
        return try await request("api/issues/\(issue.id)/comments",space.id,body:["content":text])
        #endif
    }
}
