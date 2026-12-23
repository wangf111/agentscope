@echo off
cd /d "%~dp0"
if not exist "..\bot_client\dist\index.html" (
  echo 正在构建客户端页面...
  pushd "..\bot_client"
  call npm run build
  popd
)
start "" npm start
