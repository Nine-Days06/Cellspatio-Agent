# CellSpatio 使用指南

> **文档定位**：[README](../../README.md) 是项目概览，本指南是详细操作手册，面向实验生物学家
> 与数据分析用户，覆盖安装、配置、Web 界面、数据获取、分析、知识问答、记录与限制。
>
> 最后核对日期：2026-12-07（本次更新所选簇引用、方法讨论的比较目标追问、Git 子目录与打包复现；Windows / Python 3.13 / R 4.6.1 / FastAPI + React）。

## 目录

1. [简介与适用人群](#1-简介与适用人群)
2. [安装与启动](#2-安装与启动)
3. [配置](#3-配置)
4. [Web 界面](#4-web-界面)
5. [数据获取](#5-数据获取)
6. [数据分析](#6-数据分析)
7. [知识问答与知识库](#7-知识问答与知识库)
8. [项目、记录与数据位置](#8-项目记录与数据位置)
9. [常见问题](#9-常见问题)
10. [当前限制](#10-当前限制)
11. [文档维护](#11-文档维护)

## 1. 简介与适用人群

CellSpatio 用自然语言帮助你完成单细胞与空间/时序组学分析：检索公共数据、生成受控 R 脚本、
记录人工决策，并基于文献知识库回答问题。它不会自动替代科学判断；关键阶段需要你明确授权。

**适合**：需要探索公共数据、做单细胞/空间分析、或查文献证据的实验研究者与数据分析人员。

**你需要具备**：

- Windows/macOS/Linux 基本操作；
- 从源码运行需要 Python 3.10+ 与 R 4.6.x（受控单细胞链路有固定版本要求）；
- 一个 LLM 供应商的 API Key（智谱 / DeepSeek / OpenAI 任一）；
- 知识问答需要 Ollama（默认 `bge-m3`）与一个 LLM 供应商。

**当前边界**：

- 聚类是探索性结果，marker 是未复核候选，不自动命名细胞类型。
- 受控单细胞每个阶段都要人工授权，失败不会自动重跑或换参数。
- 本地 Web 服务是单进程、单机原型，不是多用户生产服务。

## 2. 安装与启动

### 2.1 Windows 桌面版（推荐）

Windows 分发只有两种 Tauri 产物：

| 包 | 包含内容 | 首次启动 |
|---|---|---|
| **Tauri 便携 ZIP** | 应用代码 + CPython + R/Seurat | 解压后双击 `CellSpatio.exe` |
| **Tauri 安装包** | 应用代码 + CPython + R/Seurat | 按向导安装，从开始菜单启动 |

1. 便携 ZIP 解压到用户可写目录，不要放在 `Program Files`；安装包按向导安装。
2. 便携版数据在程序目录的 `data/`；安装版默认数据在 `%LOCALAPPDATA%\cellspatio\data`。
3. 升级便携版时把新包覆盖解压到同一目录，`data/` 不会被覆盖；不要先删目录。

桌面版默认只监听本机回环地址，不需要登录。两版的 WebView 数据都在数据目录的 `webview/`；
知识库访问令牌保存在 Windows 凭据管理器，不随便携目录复制。启动后会自动回到上次打开的
会话；要换项目或改设置时，点左上角应用名回到首页。便携包内 `README.txt` 说明目录、升级和离线范围。

### 2.2 从源码运行

**Windows 一键安装**：

```cmd
git clone https://github.com/Nine-Days06/Cellspatio-Agent.git
cd Cellspatio-Agent
setup.bat
```

`setup.bat` 会：

1. 检查 Python 3.10+；
2. 创建并激活 `venv`；
3. 安装 `requirements.txt` 与 `pip install -e .[dev]`；
4. 创建 `knowledge_base/`、`cache/`、`metadata/`；
5. 复制 `.env.example` 为 `.env`；
6. 检查 `Rscript`，但**不会安装 R 或 R 包**，也**不会构建前端**。

**手动安装**：

```bash
python -m venv venv
# Windows PowerShell: .\venv\Scripts\Activate.ps1
# macOS/Linux: source venv/bin/activate
pip install -r requirements.txt
pip install -e .[dev]
cp .env.example .env          # Windows 用 copy .env.example .env
```

**R 包**：受控单细胞链路要求 R 4.6.1、Seurat 5.6.0、SeuratObject 5.4.0、
Matrix 1.7.5、irlba 2.4.1；其他版本会被拒绝执行。Windows 桌面版已内置运行时，
源码环境需要自行锁定这些版本。通用安装示例：

```r
install.packages(c("Seurat", "uwot", "remotes"), repos = "https://cloud.r-project.org")
remotes::install_github("immunogenomics/presto")
```

**前端**：如果 `web/dist/` 不存在，先构建：

```bash
cd web
npm ci
npm run build
```

### 2.3 启动

**Web 界面（推荐）**：

```bash
python -m src.api
```

默认监听 `127.0.0.1:8600`，启动后自动打开浏览器。若端口被占用或浏览器未自动打开，
手动访问 `http://127.0.0.1:8600`。

**命令行模式**：

```bash
python -m src.main
```

输入 `quit` 或 `exit` 退出，`Ctrl+C` 也可退出。CLI 只回显文本，不提供候选数据集选择和
脚本确认；涉及这些步骤请用 Web 界面。

## 3. 配置

配置文件是项目根目录的 `.env`（Windows 桌面版可用程序目录的 `.env` 或环境变量）。

### 3.1 LLM 供应商（分析/问答需要）

```env
# 主项目供应商：zhipu / deepseek / openai（默认 zhipu）
AGENT_LLM_PROVIDER=zhipu
ZHIPU_API_KEY=your_key

# 其他供应商按需填写
DEEPSEEK_API_KEY=your_key
# DEEPSEEK_MODEL=deepseek-flash
OPENAI_API_KEY=your_key
# OPENAI_MODEL=gpt-4
```

`LLM_PROVIDER` 是旧的兼容字段；同时存在时 `AGENT_LLM_PROVIDER` 优先。
LLM 用于意图/工具路由、脚本生成与失败修复、知识库抽取和问答；受控单细胞的固定 QC/过滤/
PCA/聚类/marker 不依赖 LLM 生成代码。

### 3.1.1 桌面版在界面里配置模型

桌面版首次启动会弹出引导：选择供应商与模型、填写 API Key、可选连接服务端知识库，之后
随时可在「设置」里修改并热切换，不需要重启。内置的供应商预设包括 zhipu、
deepseek、openai、moonshot、dashscope、siliconflow、minimax、openrouter、groq、
together、fireworks、ollama 和 custom（自定义 BaseURL）。

API Key 保存在 Windows 凭据管理器，不写入 `data/` 目录，复制便携文件夹不会带走 Key。
「测试连接」会用当前配置发一次最小请求。

桌面版按供应商分别保存 Key，设置页会在已配置的供应商后标注「已连接」。工作台输入框
底部的模型按钮可跨供应商切换模型；模型支持推理档位时会同时出现强度按钮，选择立即生效
并作为全局默认保留。设置页可逐个取消勾选模型，把它们从输入框菜单中隐藏；禁用当前模型
前需要先切换。

桌面版只读 `<数据目录>/.env` 和安装目录下的 `.env`，不会向上读到源码仓库的 `.env`；
便携包内附 `.env.example` 供参考。

### 3.2 知识库 embedding

```env
# Ollama 地址与 embedding 模型
# OLLAMA_URL=http://127.0.0.1:11434
# EMBEDDING_MODEL=bge-m3

# 自动唤起 Ollama（默认开启）
# OLLAMA_AUTOSTART=1
# 缺少模型时自动下载（默认关闭，模型下载是用户资产决策）
# OLLAMA_AUTO_PULL=0
# 空闲关闭本应用启动的 Ollama（分钟，<=0 不自动关闭）
# OLLAMA_IDLE_MINUTES=10
# 随程序启动预热（默认关闭）
# OLLAMA_EAGER_START=0
```

知识库首次写入会把 embedding 模型名锁定到 `knowledge_base/EMBEDDING_MODEL.json`；
换模型需要清库重建（见第 7.3 节）。没有 Ollama 时，数据下载、受控单细胞分析和脚本确认
仍可用，知识库写入/问答不可用。

### 3.3 公共数据库

```env
NCBI_API_KEY=your_ncbi_api_key
NCBI_EMAIL=your_email@example.com
```

NCBI 配置用于提高 GEO/PubMed 检索与下载配额。KEGG/UniProt 条目只进入知识流，不下载文件。

### 3.4 脚本确认与本地模式

```env
# 生成的 R 脚本需要人工确认后才执行（默认开启）
SCRIPT_REQUIRE_CONFIRM=1

# Windows 桌面版默认关闭 KG 记忆；置 1 使用文件型 LightRAG（不需要 PostgreSQL）
# CELLSPATIO_LOCAL_KG=1

# 问答上下文不足时自动补库（默认关闭；置 1 开启）
# KB_AUTO_INGEST=1
# LAZY_INGEST_MIN_CONTEXT=300
# LAZY_INGEST_MAX_ASSETS=3
```

## 4. Web 界面

### 4.1 布局

- **标题栏**：应用名（点击回首页）、当前项目/会话与运行状态、浅色/深色主题切换。
- **路由栏**：工作台、运行、知识库、设置；标题栏应用名回到主页，窄屏下收进侧栏抽屉。
- **设置**：主题、数据目录与运行时、模型、知识连接集中在一页；主题/模型/知识连接保存后立即生效，数据目录变更重启后生效。
- **侧栏**：置顶/项目/未归类会话；项目头可直接打开该项目的运行清单；新建项目、新建会话、搜索、显示已归档；
  底部显示知识库状态与运行环境（Rscript、知识库目录、Ollama）。
- **页头**：当前项目/会话元信息、本地数据入口与上传。
- **消息区**：对话历史、分析图表/证据卡、脚本与候选数据确认卡。
- **输入区**：输入框、发送/停止、研究背景选择、只读方法讨论开关；勾选本轮要引用的项目背景字段后可先预览实际附加文本与接收方，发送一次后清空。
- **状态栏**：底部显示服务、模型、知识库、磁盘、运行数与最近错误；点任意一段展开详情，Esc 关闭。
- **阶段与证据**：左侧阶段脊柱显示六个分析阶段；右侧证据检查器按文献聚合片段，点 `[E#]` 可定位。
- **项目运行**：按项目查看跨会话历史运行、每阶段尝试与人工复核事实；经校验产物按需打开，缺失或内容变化会明确提示，不能作为复核证据。该页面全程只读，不执行分析或审批。
- **并排核对运行**：在项目运行页点「对比运行」，选择两条运行。只有输入文件按字节数与 sha256 判定同源时才并排参数与指标；工具版本不同或缺失、指标缺失都会单独标注，不据此判定优劣。静态诊断图与执行/复核状态始终分两侧显示，切换一侧不影响另一侧。
- **证据检查清单**：运行详情顶部列出输入、QC 与人工授权链、维度、聚类、marker 与项目研究背景的核对状态；只表示所列证据可核查，不替代人工判断，读取不会执行分析或审批。
- **交互式 UMAP**：运行详情的聚类阶段对已完成尝试显示可点选/键盘选择的 UMAP；选中簇后只列出同一聚类尝试下该簇的 marker 候选，并分别显示执行状态与人工复核状态。切换尝试会清空选择；坐标校验失败时只能打开已校验静态诊断图。
- **单簇候选与暂定记录**：只有该簇当前 marker 复核为接受时才按本地标志物条目列出候选，并附来源与适用组织；可记录暂定选择或「未知」及理由，记录绑定该次尝试与候选证据版本。来源或复核变化后旧记录只作为历史显示，不修改产物或复核。
- **引用单簇到方法讨论**：接受 marker 复核后可预览本轮实际发送的摘要、原运行与聚类/marker 尝试、簇、供应商/模型、可读端点标签和本机检索范围。确认只会把资料装入同一会话，仍需自己发问；切换项目、会话、聚类/marker 尝试或簇会丢弃旧预览。资料版本或复核变化时发送会要求回运行详情重新预览，已输入的问题会保留。带此引用的回合只查提交时的本机资料库，远程、服务端或关闭时提示本轮检索不可用。历史回答保留回到原运行的回链；原尝试缺失或失效时会明确说明，不会自动换用最近的尝试。
- **marker 行详情**：候选表按 Enter 或双击行，右侧打开行详情检查器，Esc 关闭，表格保留。
- **命令面板**：`Ctrl/Cmd+K` 搜索并跳转项目、会话、知识库和设置，也可新建会话/项目；方向键选择，Enter 执行，Esc 关闭。
- **原生菜单**：文件 / 编辑 / 视图 / 窗口 / 帮助；常用快捷键：`Ctrl+N` 新建会话、`Ctrl+Shift+N` 新建项目、`Ctrl+,` 设置、`F2` 重命名、`Ctrl+O` 导入数据。
- **面板宽度**：拖动面板之间的分隔条，或聚焦分隔条后用方向键调整；宽度会记住。
- **右键与重命名**：会话、项目、表格行、证据条目可右键操作；双击或 `F2` 直接改名，Enter 提交、Esc 取消。
- **拖放导入**：在首页、知识库或会话区任意位置拖入文件即可导入；拖入时会显示覆盖提示。

### 4.2 起始提示

首次进入且没有对话时，页面提供 3 个提示：

1. 明确研究问题：把想法整理成可检验的比较目标；
2. 讨论分析方法：比较适用条件、前提与限制；
3. 查阅文献依据：核对来源、适用条件与分歧。

点击提示只会填入可编辑草稿，不会直接发送；确认后再按 Enter 或点发送。点“讨论分析方法”会同时开启只读方法讨论模式；点其他提示会退出该模式。

### 4.3 标准流程

1. 在侧栏新建项目或会话；项目可绑定本地工作目录。
2. 直接描述问题；需要文献证据时，智能体会调用检索工具。
3. 分析请求出现脚本/候选数据确认卡时，先审阅再确认。
4. 单细胞按 QC → 过滤 → PCA → 聚类/UMAP → marker 阶段推进，每步都要人工授权。
5. 结果、证据和运行记录保存在本地；页面只展示校验后的摘要和关键图表。

输入框支持 Enter 发送、Shift+Enter 换行；运行中可点「停止」，但正在执行的工具步骤
可能无法立即中断。停止会请求服务端收尾：已生成内容照常保留，未生成时记为「（已中断）」。

回答生成期间若网络短暂中断，界面会按最后收到的位置自动续订同一回合；刷新页面后
也会尝试恢复未完成的回合。回合缓冲只保留在服务进程内，重启后无法恢复时，界面会
提示以已保存的对话为准，不会重新执行分析。退出登录会清除浏览器里所有会话的挂起
回合记录，重新登录后不会误续接旧回合。

## 5. 数据获取

### 5.1 两段式流程：检索 → 确认 → 下载

第一段只检索候选，你确认后第二段才真正下载。例如：

```text
你: 帮我下载 GSE123456 数据集
智能体: 找到候选数据集，请在下方选择要下载的项
你: 选中 GSE123456，点击确认下载
智能体: 已下载 GSE123456
```

| 数据源 | 检索内容 | 下载行为 |
|---|---|---|
| GEO | 数据集（Series） | 下载文件到 `data/raw/geo/<GSE编号>/` |
| KEGG | 通路/基因条目 | 无文件下载，内容进入知识流 |
| UniProt | 蛋白质条目 | 无文件下载，内容进入知识流 |

只有 GEO 提供文件下载；KEGG/UniProt 候选不要点「确认下载」。

### 5.2 文件位置

```text
data/raw/geo/GSE123456/
  GSE123456_series_matrix.txt.gz
```

- 已存在的文件会复用，不重复下载。
- 下载会记录到 `data/lineage.jsonl`。
- 下载成功的数据会记入当前会话，后续分析可直接引用。

## 6. 数据分析

### 6.1 差异表达与空间分析

支持 bulk 差异表达（DESeq2）和空间转录组（Visium）流程。智能体先生成 R 脚本，页面出现
确认卡后才会执行：

- **确认执行**：运行脚本，返回结果与解读；
- **取消**：不产生结果；
- 执行失败时，差异表达/空间脚本最多自动携带报错修复 2 次；
- 单次 R 执行上限 300 秒，超时按失败处理。

待确认脚本已关联本地准备记录时，刷新页面或重启应用后会校验会话、脚本和参数，
校验通过的卡片仍可确认。旧卡片或绑定不匹配的卡片会过期，需要重新发起分析。

没有输入数据时：

- 差异表达返回 `needs_input`，先下载或指定输入文件；
- 单细胞返回 `needs_input`，请提供 10x MTX 目录或 counts CSV；
- 空间分析可能给出占位示例脚本，直接确认会因示例输入不存在而失败，请先准备数据。

### 6.2 受控单细胞

输入只支持：

- **10x MTX 目录**：`matrix.mtx`、`barcodes.tsv`、`features.tsv`（旧版可用两列
  `genes.tsv`），每个文件可独立 `.gz`；
- **counts CSV**：首列唯一基因标识，其余列唯一细胞标识，行为基因、列为细胞。

counts 必须是有限的非负整数，不能缺失或四舍五入；不支持 H5/H5AD、Seurat 对象或 FASTQ。

| 阶段 | 你需要做什么 | 系统做什么 |
|---|---|---|
| QC | 提供输入；查看细胞数、features、线粒体比例等 | 固定 QC，不做 LLM 代码生成 |
| 过滤 | 填写阈值、填写本地依据、预览并批准 | 只按批准选择过滤细胞，保留 RNA feature 行 |
| PCA | 查看版本与诊断，独立授权 | 固定 LogNormalize/vst/Scale/PCA；人工记录 `k` |
| 聚类/UMAP | 记录维度后独立授权 | 固定 20-NN Annoy + Louvain + uwot；至少 31 细胞 |
| marker | 接受探索性聚类，再单独授权 marker | Presto 全簇 Wilcoxon 候选；不自动注释 |

关键规则：

- 每个阶段都要明确授权；保存选择不等于执行，也不等于科学认可。
- QC 阈值没有科学默认值；NA、零 counts 或零保留量会阻止批准。
- 过滤/ PCA/聚类/ marker 失败只保留证据，不自动重跑或换参数。
- marker 结果停在 `marker_review / unreviewed`，每页候选最多 100 行，不自动命名细胞类型。
- 受控单细胞固定版本：R 4.6.1、Seurat 5.6.0、SeuratObject 5.4.0、Matrix 1.7.5、
  irlba 2.4.1；其他版本会被拒绝执行。

### 6.3 产物位置

未归类会话在 `data/analysis/`，项目会话在 `data/projects/<project_id>/analysis/`。

| 分析 | 主要产物 |
|---|---|
| 差异表达 | `de/<run_id>.de_results.csv`（gene、log2FoldChange、pvalue、padj 等） |
| 单细胞 QC | `sc_qc/<run_id>/`：`cell_qc.csv`、`summary.json`、`qc.png`、脚本、版本与元数据 |
| 单细胞过滤 | `sc_filter/<attempt_id>/`：`filtered_counts.rds`、映射、选择、日志与元数据 |
| PCA | `sc_pca/<attempt_id>/`：`seurat_pca.rds`、embeddings/loadings、诊断图、脚本与版本 |
| 聚类/UMAP | `sc_clusters/<attempt_id>/`：`seurat_clustered.rds`、clusters/UMAP、UMAP 图与元数据 |
| marker | `sc_markers/<attempt_id>/`：`markers.csv`、候选汇总、点图数据、脚本与 `sessionInfo` |
| 空间 | `<run_id>.spatial_clusters.csv`、`<run_id>.spatial_plot.png` |
| 复现胶囊 | `capsules/<时间戳>/`：原始问题、脚本、意图与元数据 |

差异表达/空间/胶囊都写在上述会话根下（`de/`、`spatial/`、`capsules/`），
不再写回输入文件所在目录或仓库根 `output/`。

页面展示的是校验后的摘要与关键图；完整表格和对象留在本地磁盘，不提供任意文件下载接口。

### 6.4 溯源与复现

- 运行记录：`.wrroc/<run_id>/workflow.json`；
- 运行溯源：`workflow.json` 的 `meta.provenance` 记录模式、构建标识、版本、commit/dirty、
  脚本 SHA-256、输入输出哈希、环境指纹和采集时间；打包客户端读取 `build-info.json`，
  源码环境没有构建信息时用 Git，记为 `dev`；
- 打包复现工作区：`<分析根>/replays/<run_id>/`，含 `recipe.json` 和 `script.R`；
  脚本输出指向发布后的 `outputs/`，显式复制输入的路径及 `copied_inputs` 指向 `inputs/`；
- 源码复现目录：运行目录下的 `snapshots/<run_id>/`（旧 worktree 快照继续兼容）；
- 复现胶囊：`data/analysis/capsules/<时间戳>/`（项目会话在 `data/projects/<id>/analysis/capsules/`）；
- 数据血缘：`data/lineage.jsonl`。

差异表达与空间分析等待脚本确认时，只保存 `.wrroc/` 中的准备事实与运行身份，
尚未执行 R，也不触发运行完成时的代码快照或知识图谱写入。
确认请求会恢复并核验原运行，保留准备时间与步骤。成功后的结果文件、已生成空间图
和胶囊文件登记在同一运行中，胶囊保存实际执行成功的脚本，包括自动修复后的版本。
差异表达和空间分析完成时，Git 与打包模式运行溯源的 `script_sha256` 都采用已登记的
成功执行步骤；审批时的准备稿继续原样保留。打包模式之后组装的配方顶层和 `provenance`
中的脚本指纹也指向路径重写前的成功稿，实际 `script.R` 另行按正式路径重渲染核验。
胶囊缺失不影响使用成功步骤；没有权威成功步骤的旧记录中，recorder 可回查动态稿、胶囊
或登记的 `script.R`，replay 只回查动态稿和胶囊。
重复确认不会重复执行。执行成功后如果记录或消息写入失败，卡片仍保持已确认，
需要检查本地记录和产物后处理故障。已知执行失败会保留尝试步骤，卡片释放后可由用户
明确重试；取消会核验原准备身份并保存取消事实，取消记录发生临时读写故障时释放本次领取，
用户可明确再次取消。执行结果未知时记录中断，不开放自动
恢复或复制卡重跑。无身份旧卡的当前确认请求会记录本次兼容执行，不推断原准备运行；
刷新恢复仍会使无身份旧卡过期。

```bash
python -m src.cli.replay <run_id>
python -m src.cli.replay <run_id> --repo <运行目录>
python -m src.cli.replay <run_id> --execute
python -m src.cli.replay <run_id> --copy-inputs
python -m src.cli.replay <run_id> --stages --session <session_id>
python -m src.cli.snapshot audit [--size]
python -m src.cli.snapshot prune --orphans [--apply]
python -m src.cli.snapshot prune --run-id <run_id> [--apply]
```

`replay` 默认从当前目录或 `--repo` 指定的运行目录查找 `.wrroc`，只恢复旧快照或
组装配方，返回 `restored`，不执行分析。Git 模式从该运行目录所在工作树的根按记录
commit 归档完整仓库。已有普通快照只有在要求的路径、类型和内容都与完整归档一致时才
复用，额外本地文件会保留；逐项核对只用于从子目录进入 Git 模式的普通快照。缺失或不
一致时返回 `git_archive_mismatch`；明确记录为 Git 模式但工作树根无法验证、普通快照
不安全或归档失败时返回 `git_archive_error`。两者 CLI 退出码均为 1，且原目录不修改。
可读的 package 记录即使运行目录位于 Git 仓库内且 Git 探测失败，仍组装包复现或复用
已有普通快照。从 Git 根运行和打包模式仍按原入口复用已有普通快照，包括 `commit=None`
的 Git 根直接调用；旧根
`git_worktree` 返回也保持兼容。旧 worktree 继续优先复用；从子目录运行时，只接受 Git
实际登记在当前运行目录 `snapshots/<run_id>` 的旧 worktree，本地编辑会保留。子目录
模式下 `snapshots` 祖先、普通快照及其归档必需子目录不能是 junction/symlink。并发
发布锁只协调 CellSpatio 复现调用，会复用同一份核对完成的快照且不覆盖已发布目录，
不保证与不持有该锁的外部进程或并发写入无竞态。打包模式加
`--execute` 才用包内 `runtime/` 重跑。执行前既校验原记录的原输入，也校验配方实际
读取的 `inputs/` 副本；副本缺失、哈希变化或其工作区位置无法确认时返回 `error`，不启动
R。执行前还会独立重渲染运行记录中的权威脚本，按实际组装写入规则比较现有 `script.R`，
并核对 `recipe.json` 顶层及溯源内的脚本声明；脚本或配方身份不符时，不调用执行器，并提示用
`--analysis-root <新的分析根>` 重新组装且保留旧目录。票04 等合法旧配方若声明对应路径
重写前源稿，仍可按现有脚本验证。身份强检只在存在权威成功步骤时启用；没有该证据的
既有合法配方继续按原输入校验执行。脚本是否映射到 `inputs/` 以已核对的 `copied_inputs`
为准，不由 `inputs/` 目录是否存在推测。清单为空或格式无法读取时也按输入问题阻断。
执行后对比 `outputs/` 哈希：一致返回
`reproduced`，缺失/不一致返回 `error` 并列出差异。默认引用原输入，只有 `--copy-inputs`
才复制。当前构建标识与记录不同会给出警告，但不阻止重跑。已有同名复现目录只查看并保留原件。
复现目录、输出目录或登记输出目标若经符号链接/junction 离开分析根，默认查看和显式执行
都会在写入前返回 `error`。

旧版配方若仍在脚本或副本清单中引用已删除的临时目录，显式执行会给出
`旧版临时路径配方不可执行` 并停止。该目录不会自动迁移；用
`--analysis-root <新的分析根>` 重新组装，可保留现有复现目录。

`--stages --session` 只读列出已完成单细胞各固定阶段的脚本、元数据和产物指纹，不补跑
缺少父阶段的证据。`snapshot audit` 同时盘点 Git 旧快照（含只有分支的旧快照）和打包
`replays/`；`--size` 才递归计算大小。`prune` 默认 dry-run，必须显式 `--apply`，且只
支持 `--orphans` 或 `--run-id`，不会按时间/数量自动删除。

## 7. 知识问答与知识库

### 7.1 直接提问

直接提问即可。智能体按需调用文献检索，并沿用会话历史处理指代追问：

```text
你: Which markers identify exhausted T cells?
智能体: 结论 + [E1] 引用 + 可点击展开的「检索原文」
```

- 只读方法讨论在首次检索前发现比较目标不明确时，只显示应用固定追问，不生成证据包；
  用户回答目标后，同一会话继续检索。
- 方法讨论从首轮缓冲正文，经完整性和引用校验后发送最终文字；实时对话和续接都只显示
  最终文字。普通对话在检索后缓冲，校验引用编号后显示该答复。思考过程照常流式。
- 普通对话中的每条事实必须引用本次检索到的证据编号；缺号或编号无效时会尝试重写一次，
  重写仍无效才报告引用校验失败。方法讨论还要求模型在回答末尾给出本轮结构化论断，
  每个论断只能引用实际回灌并在正文写出的 `[E#]`。缺少有效论断、显式写 `[]`、结构损坏，
  或论断没有落在正文引用时报告证据不足。方法讨论中模型明确返回长度上限时只显示未完成
  与重试提示，详见下文。
- 来源只认 PMID 或 DOI；无法解析的片段不会交给模型。
- 点击正文里的 `[E1]` 会展开对应片段并滚动定位；折叠时只显示前四行，展开后显示完整正文。
- 「检索原文」是平铺的片段列表，「来源」单独列出文献（标题优先，缺失时显示编号）、
  年份与原文链接；同一片段只出现一次，不按文献分组，也没有「未归属来源」。
- 模型可附显式结构化论断；没有显式给出的论断不会由正文臆造。普通对话沿用这一可选格式，
  方法讨论则把至少一个有效论断作为回答受证据支撑的必要条件。
- 回答正文只允许 http(s) 链接，远程图片不自动加载。
- 检索预算与超时沿用对话链路配置：具体问题默认最多 8 条完整证据（硬上限 12）；主题梳理返回约 20 个去重来源、每源最多 2 段节选；盘点按每页最多 50 个来源分页，并明确不承诺找全。证据包随消息保存，刷新后可展开。
- 文献检索配置重排服务后会自动按相关性调整证据顺序，没有用户开关；未配置时保持检索原顺序。查询与候选片段会发往部署配置的重排服务；证据区会标明重排已应用、回退原因或未启用。
- 没有 LLM/embedding 时，文献检索不可用；受控单细胞固定流程不受影响。

输入区的“只读方法讨论”开关用于讨论方法而不执行分析：开启后，服务端只开放文献检索与回答，执行类工具会被拒绝；模型跳过检索时，运行器会自动补一次 `search_knowledge`，确保回答有文献来源。回答须区分文献事实、推断与仍待核对的信息。再次点击开关或选择非讨论类起始提示即可退出。

方法讨论会先区分“找簇 marker”和“同一细胞类型跨条件比较”，再追问独立样本数、配对与关键混杂；信息足够时给出首选、条件备选或当前不适用及理由。细胞数和技术重复不计为独立样本数；关键判断须引用本轮返回的 `[E#]` 证据，并给出对应的结构化论断。检索到的片段即使带有合法编号，只要没有支撑可用论断，也会显示证据不足。证据面板仍可查看已检索片段和来源，但不会显示保存回答入口。使用远程知识库时，检索词只发送公开方法与设计术语。

方法讨论的最终正文或引用重写若被模型明确标记为达到长度上限，界面只显示“回答未完成”
和重试提示，不显示半截正文；已检索证据仍可在证据面板查看。该提示不能作为文献回答
保存到本地知识库。

补充或修正独立样本数、配对关系等信息后，讨论会先重述变更后的事实，再解释建议是否改变及原因；历史轮次的引用保留原样，不随新回答改写。赞同建议不等于选用或批准执行。

知识库未配置、已禁用、检索失败或没有相关来源时会分别提示原因与下一步；检索失败时不伪造证据、不切换检索后端，恢复后可在同一会话继续讨论。

### 7.2 本地私有知识库（桌面）

桌面主页的「本地知识库」可导入 PDF、DOCX、Markdown、TXT、CSV，单个文件不超过
100 MB，库总量不超过 2 GB。文档按项目归属，可筛选、重试解析或删除；清空前会
二次确认，确认后文档、片段和索引一并删除。扫描版 PDF 没有可提取文本时会标记失败。
Markdown 开头有 `# 题名` 和紧随的 `DOI:` 或 `PMID:` 时，来源显示该题名与链接；
题名像本机路径时仍用文件名。

设置页可切换：

- **本地资料库**：默认，只查本机导入内容；不上传文件。
- **服务器文献库**：填写地址与 `kb_...` 令牌；令牌存入系统凭据库，不写入项目文件。
- **关闭**：明确返回“知识检索已关闭”，不伪装成空结果。

远程失败时直接报告未授权、限流或服务不可用，不会静默切回本地。回答中的证据区会
标明来自「本地资料」还是「文献证据」；`[E1]` 编号可点击定位。

服务端签发令牌：

```bash
python -m src.cli.knowledge_tokens create --name laptop --per-minute 60
python -m src.cli.knowledge_tokens list
python -m src.cli.knowledge_tokens revoke kt_...
```

### 7.3 文献同步与导入

```bash
python sync_pubmed.py                 # 导出 pubmed-etl 结果 → 复制到 data/import/ → 增量导入
python sync_pubmed.py --no-import     # 只导出
python sync_pubmed.py --reimport-all  # 忽略台账，全量重导
```

已导入批次记录在 `data/import/import_ledger.json`；重复运行是空操作。pubmed-etl 的
下载、解析和清洗命令见 [pubmed-etl/README.md](../../pubmed-etl/README.md)。

### 7.4 知识库维护

```bash
python rebuild_kb.py                          # 清空主知识库并重建（保留 embedding 锁定文件）
python -m src.knowledge.build_methods_kb      # 重建方法学知识库
```

知识库首次写入会锁定 embedding 模型名。换模型需删除 `knowledge_base/` 下除
`EMBEDDING_MODEL.json` 外的内容（或整个目录）后重建。

## 8. 项目、记录与数据位置

### 8.1 项目与会话

- 侧栏按「置顶 → 项目 → 未归类」分组；项目内可新建会话。
- 没有会话时直接输入并发送，会自动新建会话并选中；新建失败会提示错误并保留输入。
- 会话标题：首轮问答完成后由模型生成短标题；生成失败或没有可用模型时沿用首条提问的前 20 字。
- 会话菜单可「重命名」；手动命名（以及新建时显式传入的标题）不会被后续自动命名覆盖。
- 会话可移动、置顶、归档；有阶段在运行时不能换项目（会 409），移动/置顶/归档前先等当前阶段结束。归档项目默认隐藏其会话，点「显示已归档」可查看并恢复。
- 项目工作目录必须是绝对路径、存在、可写，且不能位于 `data/`、`.wrroc/`、
  `snapshots/`、`.cellspatio/` 内。
- 项目设置可填写物种、组织、研究问题、实验设计、方法偏好五个可选的研究背景字段，留空即不保存；每次保存生成新版本。聊天输入区的「研究背景」只把本轮勾选且已预览的字段作为资料附在本轮提问前，不写入聊天历史；勾选后未预览时发送按钮会要求先预览，切换项目/会话或发送后需重新选择。项目归档、删除或背景版本变化时，旧预览会要求重新生成。

### 8.2 数据目录

- 源码运行：项目根目录下的 `data/`、`knowledge_base/`、`.wrroc/`、`snapshots/`；
- Windows 便携版：程序目录下的 `data/`，可用 `CELLSPATIO_HOME` 覆盖；
- Windows 安装版：`%LOCALAPPDATA%\cellspatio\data`；
- 项目分析产物：`data/projects/<project_id>/analysis/...`；
- 未归类会话：`data/analysis/...`。

### 8.3 记录导出与删除

硬删除只提供 CLI，建议先 `--dry-run`：

```powershell
python -m src.cli.records export session <session_id> --out record.zip
python -m src.cli.records export project <project_id> --redact --out project.zip
python -m src.cli.records export session <session_id> --hash --out hashed-record.zip
python -m src.cli.records delete session <session_id> --dry-run
python -m src.cli.records delete project <project_id> --cascade --dry-run
```

导出 zip 包含 `record.json`、可读 Markdown 与 `artifacts.csv`，不复制原产物。
清单的 `run_id` 与 `source` 区分已登记的 `wrroc_output`、固定阶段 `stage_directory`
及旧项目目录补录 `directory_discovery`；补录文件的运行身份留空，不根据目录猜测归属。
新动态运行登记的 CSV、实际空间图和脚本胶囊会关联同一运行，目录和单文件登记重叠时
在同一运行中只列一次；不同运行显式登记同一文件时保留各自关联。仅列数据根内现存的
普通文件，排除逃逸路径和符号链接；`--hash` 逐文件计算
当前 SHA256。默认保留路径；`--redact` 会覆盖消息、旧记录以及动态脚本和参数中的路径。
记录格式版本为 `cellspatio-record/1.2.0`。

删除会移动记录到 `.trash` 并清理数据库；确认无误后再去掉 `--dry-run` 并加 `--yes`。

### 8.4 证据卡与公共证据

本地证据卡只含聚合统计与绑定信息，不含 barcode、坐标、样本 ID 或绝对路径：

```powershell
python -m src.cli.evidence export qc <session_id> <run_id>
python -m src.cli.evidence export cluster <session_id> <run_id>
python -m src.cli.evidence export pca <session_id> <run_id>
python -m src.cli.evidence export marker <session_id> <run_id>
```

页面、CLI 复核和导出会重验本地来源与产物；文件缺失、漂移或复核身份失效时，旧选择保留为历史，不能生成当前证据卡。相同历史事实重发不会恢复其有效性；应检查证据并重新明确复核。科学质量不合格的 QC 预览仍可人工拒绝，并在证据身份有效时生成拒绝卡。

公共证据服务的账号、上传、双签、检索、备份和 Caddy/TLS 部署见
[部署说明](../deploy.md)。浏览器入口是 `http://127.0.0.1:8700/review/`。

## 9. 常见问题

**Q：提示找不到 `Rscript`？**
安装 R 4.6.x，把 `Rscript` 加入 PATH，或设置 `R_HOME`。只有警告不阻断安装，但分析功能
需要 R；受控单细胞还要求固定 R/Seurat 版本。

**Q：Web 页面空白或只有 API？**
检查 `web/dist/` 是否存在。源码环境执行 `cd web && npm ci && npm run build` 后重启
`python -m src.api`。

**Q：知识库写入报 embedding 模型错误？**
检查 Ollama 是否运行、`EMBEDDING_MODEL` 是否已下载。模型名首次写入后会锁定；换模型需
清库重建。

**Q：选了 KEGG/UniProt 候选点「确认下载」报错？**
预期行为。只有 GEO 提供文件下载；KEGG/UniProt 只进入知识流。

**Q：分析结果在哪里？**
见第 6.3 节。页面展示摘要和关键图，完整 CSV/RDS/日志在本地分析目录。

**Q：为什么页面显示「未复核」？**
聚类和 marker 结果需要人工复核；技术完成不等于科学认可。

**Q：没有 LLM 能用吗？**
可以走本地数据入口和受控单细胞固定流程；差异表达/空间脚本生成和知识问答需要 LLM。
读取状态或刷新不会触发计算。

**Q：分析很慢或超时？**
单次 R 执行上限 300 秒。大规模数据请先在外部预处理成脚本期望的输入格式。

## 10. 当前限制

- 聚类是探索性结果，marker 是未复核候选，不自动命名细胞类型。
- 受控单细胞不支持 H5/H5AD、Seurat 对象或 FASTQ；只支持 10x MTX 目录和 counts CSV。
- 受控单细胞 PCA/聚类/marker 依赖固定 R 与 Seurat 版本；版本不符会拒绝执行。
- 单次 R 执行 300 秒；受控单细胞失败不自动重跑或降参数。
- 本地 Web 服务是单进程、单机原型，不提供多用户鉴权或任务队列。
- 知识问答依赖 Ollama 与 LLM 供应商；公共证据检索目前不会自动注入知识问答。
- 页面不提供任意文件下载；分析产物需在本地目录获取。
- 运行记录/快照是否生成取决于执行路径，不能替代完整审计。
- Windows 桌面版是当前主要分发方式；源码方式支持 Windows/macOS/Linux。

## 11. 文档维护

1. **分工**：README = 项目概览与快速开始；本指南 = 详细操作；开发/测试/打包见
   [CONTRIBUTING.md](../../CONTRIBUTING.md)，架构与模块说明见
   [开发文档](../developer/README.md)。
2. **必须同步的改动**：用户可见命令、`.env` 配置、分析类型、产物路径、UI 布局/按钮、
   已知限制。
3. **事实优先**：命令应实际运行验证；更新后修改「最后核对日期」，并检查锚点与链接。
