# 桌面壳

[← 返回开发文档目录](README.md)

`desktop/` 是 Tauri 2 Windows 壳，只管理窗口、本地 Python 进程、端口与宿主令牌；
分析核心仍是 `src/` 的 FastAPI + R/Seurat，不在这里重写。

## 运行契约

- Rust 选取空闲的 `127.0.0.1` 端口，生成每次启动轮换的 `CELLSPATIO_HOST_TOKEN`。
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

Windows 安装包复用 `dist/client/cellspatio`：

```powershell
.\desktop\package.ps1
```

`bundle.resources` 把便携目录的 `app/` 与 `runtime/` 映射到安装包
`resources/app` 与 `resources/runtime`；NSIS 默认按当前用户安装，不需要管理员权限。
生成的安装包在 `D:\Rust\target\cellspatio\release\bundle\nsis\`。
当前构建产物为 `CellSpatio_0.1.0_x64-setup.exe`（约 252 MB），干净机安装验收仍待 08。
安装包内 Python 为 3.13.18；运行时要求为 Python 3.13、R 4.6.1、Seurat 5.6.0。

## 诊断与 Windows 集成

- 日志写入数据目录并按 5 MB 轮转；sidecar 输出会替换宿主令牌与常见 API key 前缀。
- 首页的「复制诊断」只包含版本、运行时、端口、健康状态和最后 40 行日志，不含令牌。
- 原生菜单提供打开数据目录、查看日志、检查更新（当前版本未配置更新通道）、About 和退出；
  About 显示应用、Python、R 和 Seurat 版本；「退出」与关闭窗口共用活动分析确认。
- Tauri 窗口状态插件保存窗口位置与大小；应用不发送遥测。
- 启动页失败时提供「重试启动」「查看日志」；进入工作区后每 5 秒检查 sidecar，
  服务丢失会回到启动页并给出错误与日志入口。

## 数据与日志

- 默认数据目录是 Tauri 的 `app_local_data_dir()/data`；设置 `CELLSPATIO_HOME` 可覆盖。
- 首页可选择数据目录，选择结果写入 Tauri 配置目录的 `desktop.json`，重启应用后生效。
- 会话数据库在 `<data>/.cellspatio/sessions.db`，日志在 `<data>/logs/desktop.log`。
- 日志超过 5 MiB 时轮换为 `desktop.log.1`。
- 本地令牌只存在于 Rust 内存和注入脚本中，不写入磁盘、日志或 URL。
- 本地数据对话框支持原生目录/CSV 选择和拖拽路径；拖入文件会直接填入输入框。
- “打开数据目录/日志”和“定位路径”只接受数据目录或日志目录内的路径。

生产模式优先使用安装包 `resources/app` 与 `resources/runtime`；开发模式回退到仓库
`.venv` 与 `R_HOME`。缺少 Python 时启动页显示候选与修复提示；缺少 R/Seurat 时首页
显示要求，不展示原始堆栈。

## 已知边界

- 令牌只能阻止同机其他程序误访问；不能防御以同一 Windows 用户运行、主动读取进程内存的恶意程序。
- 页面 `http://tauri.localhost` 与本地 API 跨源，桌面 cookie 使用 `SameSite=None; Secure`；
  依赖 WebView 把 loopback 视为安全上下文，干净机需验证工作区 cookie 能持久保存。
- v1 不包含 Axum/PyO3 重写，也不把上传限额、zip 解压等安全规则复制到 Rust。
