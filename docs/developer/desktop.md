# 桌面壳

[← 返回开发文档目录](README.md)

`desktop/` 是 Tauri 2 Windows 壳，只管理窗口、本地 Python 进程、端口与宿主令牌；
分析核心仍是 `src/` 的 FastAPI + R/Seurat，不在这里重写。

## 运行契约

- Rust 选取空闲的 `127.0.0.1` 端口，生成每次启动轮换的 `CELLSPATIO_HOST_TOKEN`。
- 桌面是单用户本地应用：`WorkspaceMiddleware` 检测到 `CELLSPATIO_DESKTOP=1` 时直接挂唯一
  数据根（`kind=local`），不创建访客工作区、不做 24 小时到期和 2GB 配额；`/api/workspace`
  返回本地工作区，`/api/auth/login` 与 hosted 的 `/api/knowledge/search` 路由不注册。
- Python 以 `CELLSPATIO_LOCAL=1`、`CELLSPATIO_DESKTOP=1`、`CELLSPATIO_NO_BROWSER=1`
  启动；`/health` 免令牌，其余 `/api/*` 必须带 `Authorization: Bearer <token>`。
- `/api/desktop/shutdown` 与 `/api/desktop/active-runs` 只在桌面模式注册；hosted 构建
  不暴露这两个控制端点，关机请求也不会创建访客工作区。
- 前端通过 `window.__CELLSPATIO_HOST__` 读取 `apiBase`、`token` 和 `startup`；
  hosted 构建不注入该对象，也不发送令牌。
- CORS 只允许 `tauri://localhost`、`http://tauri.localhost` 和本地 Vite 源；
  可用 `CELLSPATIO_DESKTOP_ORIGINS` 覆盖，通配符会被忽略。

## 开发

```powershell
$env:CARGO_HOME='D:\Rust\cargo'
$env:RUSTUP_HOME='D:\Rust\rustup'
& 'D:\Rust\cargo\bin\cargo.exe' test --manifest-path desktop/Cargo.toml --target-dir D:\Rust\target\cellspatio
& 'D:\Rust\cargo\bin\cargo.exe' fmt --manifest-path desktop/Cargo.toml
```

开发模式按 `desktop/tauri.conf.json` 的 `devUrl` 加载 `web` 的 Vite 页面；
生产构建先执行 `npm --prefix web run build`，再加载 `web/dist`。

Windows 安装包和 Tauri 便携 ZIP 都复用 `dist/desktop/staging`：

```powershell
.\desktop\package.ps1
```

脚本每次都会先跑 `npm --prefix web run build`；缺少暂存目录时调用
`desktop/build-staging.ps1` 生成 `dist/desktop/staging/{app,runtime}`，再把仓库源码
镜像进 `staging/app`，并按 `requirements.txt` 用 `uv` 同步内置运行时。
`-SkipPortable` 只跳过便携 ZIP，仍会构建安装包。

`bundle.resources` 把暂存目录的 `app/` 与 `runtime/` 映射到安装包
`resources/app` 与 `resources/runtime`；NSIS 默认按当前用户安装，不需要管理员权限。
生成的安装包会复制到 `dist\desktop\`，原始产物在
`D:\Rust\target\cellspatio\release\bundle\nsis\`。
便携 ZIP 在 `dist\desktop\CellSpatio-portable.zip`，解压后的目录带 `portable.flag`；
便携模式把数据、偏好和 WebView 数据都放在 exe 旁的 `data/`。
当前构建产物为 `CellSpatio_0.1.0_x64-setup.exe`（约 245 MiB），干净机安装验收仍待 08。
安装包内 Python 为 3.13.18；运行时要求为 Python 3.13、R 4.6.1、Seurat 5.6.0。

## 诊断与 Windows 集成

- 日志写入数据目录并按 5 MB 轮转；sidecar 输出会替换宿主令牌与常见 API key 前缀。
- 首页的「复制诊断」只包含版本、运行时、端口、健康状态和最后 40 行日志，不含令牌。
- 原生菜单提供打开数据目录、查看日志、检查更新（当前版本未配置更新通道）、About 和退出；
  About 显示应用、Python、R 和 Seurat 版本；「退出」与关闭窗口共用活动分析确认。
- 窗口无系统装饰，页面内标题栏即窗口标题栏（拖拽区 + 最小化/最大化/关闭）；尺寸与位置写入数据目录 `window.json`，安装版与便携版一致。应用不发送遥测。
- 启动页失败时提供「重试启动」「查看日志」；进入主界面后每 5 秒检查 sidecar，
  服务丢失会回到启动页并给出错误与日志入口。

## 数据与日志

- 安装版默认数据目录是 `%LOCALAPPDATA%\cellspatio\data`；设置 `CELLSPATIO_HOME` 可覆盖。
- 便携版在 exe 旁有 `portable.flag` 时，默认数据目录是 `<便携目录>\data`。
- 安装版的偏好文件在 `%APPDATA%\cellspatio\desktop.json`；便携版在 `data\desktop.json`。
- `app.appDirectoriesOverride` 把 config/data/localData/cache/log 全部指向 `cellspatio`，安装版
  不再落到旧 `tech.instabox.cellspatio` 目录；bundle identifier 仍是
  `tech.instabox.cellspatio`，改它会换掉 NSIS 注册项和单实例互斥名，需单独决策。
- 首页可选择数据目录，选择结果写入上面的 `desktop.json`，重启应用后生效。
- 会话数据库在 `<data>/.cellspatio/sessions.db`，日志在 `<data>/logs/desktop.log`。
- WebView2 数据在 `<data>/webview`；便携模式不加载窗口状态插件，避免写系统目录。
- 日志超过 5 MiB 时轮换为 `desktop.log.1`。
- 本地令牌只存在于 Rust 内存和注入脚本中，不写入磁盘、日志或 URL。
- 知识库访问令牌在 Windows 凭据管理器，不随便携目录复制；换机后需要重新输入。
- 模型配置在 `<data>/llm.json`（供应商、模型、BaseURL、推理强度、按供应商的禁用模型
  清单、是否完成引导）；
  API Key 按供应商存 Windows 凭据管理器 `CellSpatioLLM/<provider>`，清单记在
  `CellSpatioLLM/providers`，由 Rust 以 JSON Map 注入 `CELLSPATIO_LLM_KEYS`，不写盘、
  不进日志。旧版 `CellSpatioLLM/api-key` 启动时归入 llm.json 当前供应商，并继续注入
  `CELLSPATIO_LLM_API_KEY` 兼容未迁移安装。保存后 Key 同时留在进程内存，供同会话内
  换供应商/模型复用，重启后从凭据库重新注入。
- 模型目录缓存在 `<data>/models_dev.json`：启动先读旧缓存，超过 24 小时才在后台
  刷新 models.dev；离线或未收录的供应商回退 `llm_settings.py` 的静态模型清单，
  设置接口从不等待网络。
- 首次启动引导依次选择模型、可选连接服务端知识库、完成；可跳过，跳过状态记在
  `llm.json`，首页常驻“未配置模型”提示。hosted 不显示引导。
- 启动完成后直接恢复上次会话（`cellspatio.lastSession`），不再每次经过首页；首页只在
  首次启动、无历史、上次会话已删除或用户点击标题栏应用名 / 路由栏「设置」时出现，
  并作为启动器提供开始使用、本地知识库、设置与最近项目/会话。
- `/settings` 集中主题、数据目录与运行时、模型、知识连接；`/` 只保留启动入口。
- 保存模型后热切换 `intent_parser`、`agent_runtime`、`r_script_generator`、
  `result_explainer`、`code_repairer` 的 client 与模型名，无需重启 sidecar。
- 本地知识库在 `<data>/knowledge/`；旧版 `<data>/data/knowledge` 会在启动时迁到新位置。
- 本地数据对话框支持原生目录/CSV 选择和拖拽路径；拖入文件会直接填入输入框。
- “打开数据目录/日志”和“定位路径”只接受数据目录或日志目录内的路径。

生产模式优先使用安装包 `resources/app` 与 `resources/runtime`；开发模式回退到仓库
`.venv` 与 `R_HOME`。缺少 Python 时启动页显示候选与修复提示；缺少 R/Seurat 时首页
显示要求，不展示原始堆栈。

## 已知边界

- 令牌只能阻止同机其他程序误访问；不能防御以同一 Windows 用户运行、主动读取进程内存的恶意程序。
- 页面 `http://tauri.localhost` 与本地 API 跨源；桌面单用户不依赖工作区 cookie，跨源凭据
  仍按 loopback 安全上下文处理，干净机需复验。
- v1 不包含 Axum/PyO3 重写。桌面单用户不设单文件/单请求/累计上传配额，但 zip 解压成员数
  上限与 zip-slip/符号链接校验仍保留在 Python 侧，不下沉到 Rust。
