const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { URL } = require("node:url");

const API_PREFIXES = [
  "/bot-plaza",
  "/sessions",
  "/chat",
  "/agent",
  "/schedule",
  "/credential",
  "/health",
];

const MIME_TYPES = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".map": "application/json; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".txt": "text/plain; charset=utf-8",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
};

function isApiPath(urlPath) {
  return API_PREFIXES.some((prefix) => urlPath === prefix || urlPath.startsWith(`${prefix}/`));
}

function safeFilePath(distDir, urlPath) {
  const decoded = decodeURIComponent(urlPath.split("?")[0] || "/");
  const relative = decoded === "/" ? "index.html" : decoded.replace(/^\/+/, "");
  const resolved = path.resolve(distDir, relative);
  const root = path.resolve(distDir);
  const fromRoot = path.relative(root, resolved);
  if (!fromRoot || fromRoot.startsWith("..") || path.isAbsolute(fromRoot)) {
    if (resolved === root) return path.join(root, "index.html");
    return null;
  }
  return resolved;
}

function sendFile(res, filePath) {
  const ext = path.extname(filePath).toLowerCase();
  res.writeHead(200, {
    "Content-Type": MIME_TYPES[ext] || "application/octet-stream",
    "Cache-Control": "no-cache",
  });
  fs.createReadStream(filePath).pipe(res);
}

function proxyRequest(req, res, backendHost, backendPort) {
  const headers = { ...req.headers, host: `${backendHost}:${backendPort}` };
  const proxy = http.request(
    {
      hostname: backendHost,
      port: backendPort,
      path: req.url,
      method: req.method,
      headers,
    },
    (backendRes) => {
      res.writeHead(backendRes.statusCode || 502, backendRes.headers);
      backendRes.pipe(res);
    },
  );
  proxy.on("error", () => {
    if (!res.headersSent) {
      res.writeHead(502, { "Content-Type": "application/json; charset=utf-8" });
    }
    res.end(JSON.stringify({ detail: "本地后端还没启动，请先运行 examples/agent_service" }));
  });
  req.pipe(proxy);
}

function startClientServer({
  distDir,
  backendHost = "127.0.0.1",
  backendPort = 8000,
  host = "127.0.0.1",
  port = 0,
} = {}) {
  if (!distDir) {
    return Promise.reject(new Error("distDir is required"));
  }
  const server = http.createServer((req, res) => {
    const rawUrl = req.url || "/";
    let decodedUrl = rawUrl;
    try {
      decodedUrl = decodeURIComponent(rawUrl);
    } catch {
      res.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("bad path");
      return;
    }
    if (rawUrl.includes("..") || decodedUrl.includes("..")) {
      res.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("bad path");
      return;
    }
    const urlPath = new URL(rawUrl, "http://127.0.0.1").pathname;
    if (isApiPath(urlPath)) {
      proxyRequest(req, res, backendHost, backendPort);
      return;
    }
    const filePath = safeFilePath(distDir, urlPath);
    if (!filePath) {
      res.writeHead(400, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("bad path");
      return;
    }
    fs.stat(filePath, (err, stat) => {
      if (!err && stat.isFile()) {
        sendFile(res, filePath);
        return;
      }
      const indexPath = path.join(distDir, "index.html");
      fs.stat(indexPath, (indexErr, indexStat) => {
        if (indexErr || !indexStat.isFile()) {
          res.writeHead(503, { "Content-Type": "text/plain; charset=utf-8" });
          res.end("客户端页面还没构建");
          return;
        }
        sendFile(res, indexPath);
      });
    });
  });

  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, host, () => {
      const address = server.address();
      resolve({
        url: `http://${host}:${address.port}`,
        port: address.port,
        close: () =>
          new Promise((closeResolve, closeReject) => {
            server.close((closeErr) => (closeErr ? closeReject(closeErr) : closeResolve()));
          }),
      });
    });
  });
}

module.exports = {
  API_PREFIXES,
  startClientServer,
};
