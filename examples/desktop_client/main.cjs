const { app, BrowserWindow } = require("electron");
const fs = require("node:fs");
const path = require("node:path");

const { startClientServer } = require("./server.cjs");

const BACKEND_HOST = process.env.BOT_BACKEND_HOST || "127.0.0.1";
const BACKEND_PORT = Number(process.env.BOT_BACKEND_PORT || 8000);

let clientServer = null;
let mainWindow = null;

function resolveDistDir() {
  const candidates = [
    path.join(process.resourcesPath || "", "ui"),
    path.join(__dirname, "..", "bot_client", "dist"),
  ];
  return candidates.find((dir) => fs.existsSync(path.join(dir, "index.html"))) || "";
}

function offlinePage(message) {
  return (
    "data:text/html;charset=utf-8," +
    encodeURIComponent(`<!doctype html>
<html lang="zh-CN">
  <body style="font-family:Segoe UI,PingFang SC,Microsoft YaHei,sans-serif;background:#f4f5f7;color:#1f2329;display:grid;place-items:center;height:100vh;margin:0">
    <div style="background:#fff;border-radius:24px;padding:32px;max-width:460px;box-shadow:0 10px 30px rgba(31,35,41,.06)">
      <h1 style="margin:0 0 8px;font-size:24px">客户端还没连上</h1>
      <p style="color:#8b919a;line-height:1.6">${message}</p>
      <button onclick="location.reload()" style="border:0;background:#1f2329;color:#fff;border-radius:12px;padding:10px 16px;cursor:pointer">重试</button>
    </div>
  </body>
</html>`)
  );
}

async function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1100,
    minHeight: 720,
    title: "Bot 广场",
    backgroundColor: "#f4f5f7",
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  const distDir = resolveDistDir();
  if (!distDir) {
    await mainWindow.loadURL(
      offlinePage("请先在 examples/bot_client 运行 npm run build，再重新打开客户端。"),
    );
    return;
  }

  try {
    if (!clientServer) {
      clientServer = await startClientServer({
        distDir,
        backendHost: BACKEND_HOST,
        backendPort: BACKEND_PORT,
        port: Number(process.env.BOT_CLIENT_PORT || 52775),
      });
    }
    await mainWindow.loadURL(clientServer.url);
  } catch (err) {
    await mainWindow.loadURL(
      offlinePage(`桌面客户端启动失败：${err instanceof Error ? err.message : String(err)}`),
    );
  }
}

app.whenReady().then(() => {
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  if (clientServer) {
    clientServer.close().catch(() => undefined);
    clientServer = null;
  }
});
