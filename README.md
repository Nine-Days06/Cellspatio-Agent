# CellSpatio

面向实验研究者的单细胞与空间/时序组学分析与知识问答助手。用自然语言描述数据和目标，
系统负责检索公共数据、组织受控分析、记录证据，并在回答中给出可追溯来源。

> 当前定位是本地/单机研究原型。分析结果需要人工复核；聚类和 marker 是探索性结果，
> 不自动命名细胞类型。

## 你能做什么

- **单细胞分析**：10x MTX 目录或 counts CSV 输入，受控 QC → 过滤 → PCA → 聚类/UMAP
  → marker；每个阶段都需要明确授权。
- **bulk 与空间分析**：差异表达和空间转录组脚本生成，人工确认后执行；失败最多自动修复 2 次。
- **文献证据问答**：对话中按需检索文献片段，带证据的回答逐条引用 `[E#]` 并可展开证据。
- **数据获取**：GEO 数据集检索与下载；KEGG/UniProt 条目进入知识流。
- **本地优先**：原始数据、项目记录和知识库留在本机；公共证据只上传聚合字段。
- **自选模型**：桌面版首次启动引导填写供应商、模型与 API Key，内置多家预设并支持自定义
  OpenAI 兼容端点；保存后即时切换，Key 存系统凭据库。
- **项目与会话**：侧栏管理项目、会话、归档、置顶和本地数据；无会话时直接发送即可自动建会话，首轮问答后自动生成标题，也可手动重命名。
- **工作区与访问（hosted/公网模式）**：访客自动获得 24 小时临时工作区，可上传 counts CSV/10x zip；
  三个管理账户各自使用永久工作区，登录后可跨浏览器恢复会话。桌面版是单用户本地应用，
  不需要登录、工作区或配额。

## 快速开始（Windows 桌面版）

Windows 分发只有两种 Tauri 产物：

| 包 | 适合谁 | 首次启动 |
|---|---|---|
| **Tauri 便携 ZIP** | 想要独立窗口、数据留在包内 | 解压后双击 `CellSpatio.exe` |
| **Tauri 安装包** | 想要开始菜单与卸载 | 运行 `CellSpatio_0.1.0_x64-setup.exe` |

1. 安装包按向导安装；便携 ZIP 解压到用户可写目录，不要放在 `Program Files`。
2. 双击 `CellSpatio.exe` 或从开始菜单启动。
3. 便携版的数据、记录和知识库保存在程序目录的 `data/`，安装版在
   `%LOCALAPPDATA%\cellspatio\data`；升级时覆盖解压，不要先删目录。

详细目录、升级和离线范围见便携包内 `README.txt`。

## 从源码运行

适合开发者和需要自定义环境的用户：

```powershell
git clone https://github.com/Nine-Days06/Cellspatio-Agent.git
cd Cellspatio-Agent
setup.bat
```

`setup.bat` 会创建 `venv`、安装 Python 依赖、创建数据目录并复制 `.env.example`；
不会自动安装 R 包，也不会构建前端。

```powershell
copy .env.example .env
# 编辑 .env，至少填写一个 LLM API Key
.\venv\Scripts\Activate.ps1
python -m src.api
```

- Web：`python -m src.api`，默认 `127.0.0.1:8600`，启动后自动打开浏览器。
- CLI：`python -m src.main`，输入 `quit` 或 `exit` 退出；交互式确认只在 Web 界面提供。
- 前端构建：首次从源码运行且没有 `web/dist/` 时，执行
  `cd web && npm ci && npm run build`。
- 受控单细胞固定版本要求：R 4.6.1、Seurat 5.6.0、SeuratObject 5.4.0、
  Matrix 1.7.5、irlba 2.4.1；其他版本会被拒绝执行。
- 知识问答需要 Ollama（默认 `bge-m3`）与一个 LLM 供应商；安装完成后，只做
  QC → marker 可以离线。

## 使用方式

1. 在侧栏新建项目或会话；项目可以绑定本地工作目录。
2. 直接描述问题；需要文献证据时，智能体会调用检索工具。
3. 分析请求会先给出脚本或候选数据确认卡；确认后才执行。
4. 单细胞按阶段展示 QC、过滤、PCA、聚类和 marker 证据；每步都需要人工授权。
5. 结果、证据和运行记录保存在本地 `data/` 与项目目录中。

差异表达与空间分析的待确认脚本会保存准备记录；刷新或重启后，能核验会话、脚本与参数
绑定的卡片可继续确认。旧卡或绑定不匹配的卡片会过期；待确认阶段和完成运行都不再自动
创建 Git worktree/分支，Git 模式在 replay 时按记录的 commit 物化目录。
确认请求会再次核验绑定，并把实际执行、结果、空间图和最终修复脚本胶囊登记回原运行；
已知执行失败保留尝试历史，用户可明确重试；取消会核验并记录原身份。已经成功执行或
执行结果未知的运行不能通过重复确认再次执行。无身份旧卡仅在当前确认请求中沿兼容路径
记录本次执行，不推断原准备身份；刷新恢复仍会使无身份旧卡过期。

`python -m src.cli.records export session|project <id> --out record.zip` 导出记录与产物清单。
清单以已登记的运行身份关联结果、空间图和脚本胶囊；项目目录补录文件标明发现来源。
`--hash` 计算现存文件 SHA256，`--redact` 显式脱敏路径，默认保留路径且不复制原产物。
运行记录会写入 `meta.provenance`（构建或 commit、实际成功脚本和输入输出哈希、环境指纹），
Git 与打包模式的动态运行都按可信成功 `Rscript` 步骤记录脚本指纹；
需要复现时先用 `python -m src.cli.replay <run_id>` 组装，显式加 `--execute` 才重跑，
配方先在临时目录备齐再发布，`script.R` 与 `recipe.json` 的输入/输出路径均指向发布后的
`inputs/`、`outputs/`；配方顶层及溯源内的 `script_sha256` 指向路径重写前的成功稿。
有权威成功步骤时，显式重跑前会独立重渲染该脚本并核对实际 `script.R` 与两处声明，
`--copy-inputs` 的副本还会按原记录校验。
`python -m src.cli.snapshot audit|prune` 盘点或清理 Git 快照与打包 `replays/`。详见
[使用指南](docs/user/usage_guide.md) 的“溯源与复现”一节。

## 当前边界

- 聚类是探索性结果，marker 结果默认未复核，不自动命名细胞类型。
- 复核证据卡会重验本地来源、产物和人工记录；失效记录保留为历史，需检查证据并重新明确复核。
- 受控单细胞不支持 H5/H5AD、Seurat 对象或 FASTQ；输入必须是 10x MTX 目录或 counts CSV。
- 单次 R 执行上限 300 秒；超时或失败不会自动重跑。
- Git 模式复现从运行目录所在工作树根恢复已提交 commit，未提交改动和未跟踪文件不会
  进入复现；从子目录运行时，已有普通快照须与完整归档一致才复用，不一致时保留原目录
  并报错；明确 Git 模式无法验证工作树根或 `snapshots` 祖先是 junction 时返回结构化
  错误，可读的 package 模式仍走原入口。Git 根既有快照和旧 worktree 保持原快路。打包
  模式默认只组装配方，`--execute` 才重跑。
- 默认仍是单进程本地原型；启用公网访客模式后，工作区隔离、临时回收与登录限速会生效，
  但不提供注册、找回密码或高可用调度。公网部署见 [InstaBox 部署](docs/deploy/instabox.md)。
- Windows 桌面版是当前主要分发方式；源码方式支持 Windows/macOS/Linux。

## 文档

- [文档总览](docs/README.md)：开发者、用户与运维文档入口。
- [开发文档](docs/developer/README.md)：GitHub 直接浏览，无需启动服务；含架构、模块地图、开发环境、测试门禁与常见任务。
- [使用指南](docs/user/usage_guide.md)：安装、配置、数据、分析、问答和限制。
- [部署说明](docs/deploy.md)：公共证据服务的 Caddy/TLS、备份与审计。
- [InstaBox 部署](docs/deploy/instabox.md)：主站原生全栈、nginx、账户初始化与回滚。
- [协作约定](CONTRIBUTING.md)：开发环境、测试门禁、分支与 PR。
- [文献 ETL](pubmed-etl/README.md)：PubMed 批量下载与清洗。

## 许可证

本项目暂未设置许可证，保留所有权利。使用、修改或分发前请联系维护者。
