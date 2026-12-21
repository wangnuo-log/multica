import Foundation
import Security

struct Invitation: Decodable, Identifiable {
    let id, workspace_name: String
}
struct Workspace: Codable, Identifiable {
    let id, name: String
}
struct Remote: Codable, Identifiable {
    let id, title: String
    let description, identifier, status, project_id: String?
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
        origin = server
        session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
    }

    deinit { session.invalidateAndCancel() }

    #if PREVIEW || LAYOUT_TEST
    private var demoIssues = [Remote]()
    #endif

    private func request<T: Decodable>(_ path: String, _ space: String = "", body: [String:String]? = nil, offset: Int = 0) async throws -> T {
        #if PREVIEW || LAYOUT_TEST
        throw Problem("离线试用不连接真实服务。")
        #else
        var url = origin.appendingPathComponent(path)
        if offset > 0 { url.append(queryItems:[URLQueryItem(name:"offset",value:String(offset))]) }
        var req = URLRequest(url:url)
        if !token.isEmpty { req.setValue("Bearer " + token, forHTTPHeaderField:"Authorization") }
        if !space.isEmpty { req.setValue(space, forHTTPHeaderField:"X-Workspace-ID") }
        if let body = body {
            req.httpMethod = "POST"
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

    func send(space: Workspace, project: String, title: String, note: String) async throws -> Remote {
        #if PREVIEW || LAYOUT_TEST
        guard space.id == "lab" else { throw Problem("模拟空间为只读。") }
        let issue = Remote(id:UUID().uuidString,title:title,description:note,identifier:"模拟",status:"待办",project_id:project)
        demoIssues.insert(issue,at:0)
        return issue
        #else
        var body = ["title":title,"description":note]
        if !project.isEmpty { body["project_id"] = project }
        return try await request("api/issues",space.id,body:body)
        #endif
    }

    func comments(_ issue: Remote, space: Workspace) async throws -> [Comment] {
        try await request("api/issues/\(issue.id)/comments",space.id)
    }

    func comment(_ text: String, issue: Remote, space: Workspace) async throws -> Comment {
        try await request("api/issues/\(issue.id)/comments",space.id,body:["content":text])
    }
}
