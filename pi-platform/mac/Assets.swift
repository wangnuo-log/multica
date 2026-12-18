import WebKit

final class Assets: NSObject, WKURLSchemeHandler {
    let root: URL
    init(_ root: URL) { self.root = root.standardizedFileURL }

    func webView(_ webView: WKWebView, start task: WKURLSchemeTask) {
        let types = ["html":"text/html","css":"text/css","js":"application/javascript",
                     "woff2":"font/woff2","woff":"font/woff","ttf":"font/ttf","svg":"image/svg+xml","png":"image/png"]
        guard let url = task.request.url, url.host == "app", let type = types[url.pathExtension] else {
            task.didFailWithError(URLError(.badURL))
            return
        }
        let file = root.appendingPathComponent(url.path).standardizedFileURL
        guard file.path.hasPrefix(root.path + "/"), let data = try? Data(contentsOf:file) else {
            task.didFailWithError(URLError(.fileDoesNotExist))
            return
        }
        let response = HTTPURLResponse(url:url,statusCode:200,httpVersion:"HTTP/1.1",
                                        headerFields:["Content-Type":type,"Access-Control-Allow-Origin":"*"])!
        task.didReceive(response)
        task.didReceive(data)
        task.didFinish()
    }

    func webView(_ webView: WKWebView, stop task: WKURLSchemeTask) {}
}
