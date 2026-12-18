import Foundation
import Security

struct Workspace: Codable, Identifiable {
    let id, name: String
}
struct Remote: Codable, Identifiable {
    let id, title: String
    let description, identifier, status, project_id: String?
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
    private struct Projects: Decodable { let projects: [Remote] }
    private struct Issues: Decodable { let issues: [Remote] }
    private struct Account: Decodable { let id: String }
    private var token = ""
    private(set) var user = ""
    private let session: URLSession
    private let origin: URL

    init() {
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 12
        config.urlCredentialStorage = nil
        #if TEAM_FIXTURE
        origin = URL(string:"https://127.0.0.1:24131")!
        #else
        origin = URL(string:"https://localhost:13130")!
        #endif
        session = URLSession(configuration: config, delegate: NoRedirect(), delegateQueue: nil)
    }

    deinit { session.invalidateAndCancel() }

    private func request<T: Decodable>(_ path: String, _ space: String = "", body: [String:String]? = nil) async throws -> T {
        var req = URLRequest(url: origin.appendingPathComponent(path))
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
    }

    func login(email: String, password: String) async throws -> [Workspace] {
        let login: Auth = try await request("auth/password", body: ["email":email,"password":password])
        token = login.token
        let account: Account = try await request("api/me")
        user = account.id
        return try await request("api/workspaces")
    }

    func download(_ space: Workspace) async throws -> Snapshot {
        let projects: Projects = try await request("api/projects",space.id)
        let issues: Issues = try await request("api/issues",space.id)
        return Snapshot(space:space,projects:projects.projects,issues:issues.issues,date:Date(),user:user)
    }

    func send(space: Workspace, project: String, title: String, note: String) async throws -> Remote {
        var body = ["title":title,"description":note]
        if !project.isEmpty { body["project_id"] = project }
        return try await request("api/issues",space.id,body:body)
    }

    func comments(_ issue: Remote, space: Workspace) async throws -> [Comment] {
        try await request("api/issues/\(issue.id)/comments",space.id)
    }

    func comment(_ text: String, issue: Remote, space: Workspace) async throws -> Comment {
        try await request("api/issues/\(issue.id)/comments",space.id,body:["content":text])
    }
}
