const { after, before, describe, it } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");

const { startClientServer } = require("./server.cjs");

function listen(server) {
  return new Promise((resolve) => {
    server.listen(0, "127.0.0.1", () => resolve(server.address().port));
  });
}

function request(url, options = {}) {
  return new Promise((resolve, reject) => {
    const target = typeof url === "string" ? new URL(url) : url;
    const req = http.request(
      {
        hostname: target.hostname,
        port: target.port,
        path: options.path || `${target.pathname}${target.search}`,
        method: options.method || "GET",
        headers: options.headers,
      },
      (res) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => {
        resolve({
          status: res.statusCode,
          headers: res.headers,
          body: Buffer.concat(chunks).toString("utf8"),
        });
      });
    });
    req.on("error", reject);
    if (options.body) req.write(options.body);
    req.end();
  });
}

describe("desktop client server", () => {
  let distDir;
  let backend;
  let client;
  let backendPort;

  before(async () => {
    distDir = fs.mkdtempSync(path.join(os.tmpdir(), "bot-client-dist-"));
    fs.writeFileSync(path.join(distDir, "index.html"), "<html>Bot 广场客户端</html>");
    fs.mkdirSync(path.join(distDir, "assets"));
    fs.writeFileSync(path.join(distDir, "assets", "app.js"), "console.log('ok')");

    backend = http.createServer((req, res) => {
      if (req.url === "/bot-plaza/me") {
        res.writeHead(200, { "Content-Type": "application/json" });
        res.end(JSON.stringify({ username: "demo", path: req.url }));
        return;
      }
      if (req.url.startsWith("/sessions/") && req.url.includes("/stream")) {
        res.writeHead(200, { "Content-Type": "text/event-stream" });
        res.write("data: {\"ok\":true}\n\n");
        res.end();
        return;
      }
      res.writeHead(404);
      res.end("missing");
    });
    backendPort = await listen(backend);
    client = await startClientServer({
      distDir,
      backendHost: "127.0.0.1",
      backendPort,
      port: 0,
    });
  });

  after(async () => {
    await client.close();
    await new Promise((resolve) => backend.close(resolve));
    fs.rmSync(distDir, { recursive: true, force: true });
  });

  it("serves the built client instead of the Vite webpage", async () => {
    const page = await request(`${client.url}/`);
    assert.equal(page.status, 200);
    assert.match(page.body, /Bot 广场客户端/);
    const asset = await request(`${client.url}/assets/app.js`);
    assert.equal(asset.status, 200);
    assert.match(asset.body, /console\.log/);
  });

  it("falls back to index.html for client routes", async () => {
    const page = await request(`${client.url}/workspace`);
    assert.equal(page.status, 200);
    assert.match(page.body, /Bot 广场客户端/);
  });

  it("proxies plaza APIs and streaming chat to the local backend", async () => {
    const me = await request(`${client.url}/bot-plaza/me`);
    assert.equal(me.status, 200);
    assert.equal(JSON.parse(me.body).username, "demo");
    const stream = await request(`${client.url}/sessions/s1/stream?agent_id=a1`);
    assert.equal(stream.status, 200);
    assert.match(stream.body, /data: \{"ok":true\}/);
  });

  it("blocks path traversal outside the client bundle", async () => {
    const blocked = await request(client.url, { path: "/%2e%2e/server.cjs" });
    assert.equal(blocked.status, 400);
  });
});
