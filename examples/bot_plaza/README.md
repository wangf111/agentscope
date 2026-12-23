# Bot 广场 overlay

本地账号默认在空库时自动创建：

- `demo` / `demo123`
- `admin` / `admin123`
- `alice` / `alice123`

客户端：`examples/bot_client`，开发地址 `http://localhost:52774`。
桌面客户端：`examples/desktop_client`。桌面窗口会自己托管已构建页面，并把接口转到本地后端，不需要再打开浏览器。

本地启动顺序：

1. 启动 Redis `localhost:6379`
2. 在 `examples/agent_service` 运行 `python main.py`
3. 在 `examples/bot_client` 运行 `npm run build`
4. 在 `examples/desktop_client` 运行 `npm start`

登录后先在页面顶部保存模型凭证，才能真正对话。支持 Moonshot、DashScope、OpenAI、DeepSeek。

当前客户端已包含：主 Bot、广场订阅审核、分组、工作群、Bot 互聊、头像、定时任务、偏好记忆和未读收件箱。
