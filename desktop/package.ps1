<#
Build the Windows installer and Tauri portable ZIP from the existing portable layout.

  .\package.ps1                 # build installer + portable ZIP
  .\package.ps1 -SkipPortable   # reuse dist/client/cellspatio/runtime (app 仍按源码刷新)

The Tauri bundle reads app/ and runtime/ from dist/client/cellspatio.
The Tauri portable ZIP carries portable.flag; data then stays beside the exe.
#>
[CmdletBinding()]
param(
    [switch]$SkipPortable
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$portable = Join-Path $root "dist\client\cellspatio"

function Copy-Tree {
    param([string]$Source, [string]$Destination, [string[]]$ExcludeDirs = @())
    # /MIR：目标里旧版本残留的文件一并删除，避免新旧代码混在包里。
    $copyArgs = @($Source, $Destination, "/MIR", "/NFL", "/NDL", "/NJH", "/NJS", "/NP")
    if ($ExcludeDirs.Count -gt 0) { $copyArgs += "/XD"; $copyArgs += $ExcludeDirs }
    & robocopy @copyArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE): $Source" }
}

if (-not (Test-Path -LiteralPath (Join-Path $portable "app"))) {
    if ($SkipPortable) {
        throw "Missing portable app: $portable\app"
    }
    & (Join-Path $root "client\build.ps1") -Bundled -NoZip
    if ($LASTEXITCODE -ne 0) { throw "portable build failed with exit code $LASTEXITCODE" }
}

if (-not (Test-Path -LiteralPath (Join-Path $portable "runtime"))) {
    throw "Missing runtime: $portable\runtime; run client\build.ps1 -Bundled"
}

# 先构建前端，否则下面复制进 app/ 的 web/dist 会比 tauri build 重新生成的那份旧一版。
& npm --prefix (Join-Path $root "web") run build
if ($LASTEXITCODE -ne 0) { throw "web build failed with exit code $LASTEXITCODE" }

# app/ 也常被复用；按当前源码刷新，避免把旧后端打进安装包。
$app = Join-Path $portable "app"
foreach ($stale in @("src", "skills", "knowledge_base_methods_cards", "web")) {
    $target = Join-Path $app $stale
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
}
Copy-Tree (Join-Path $root "src") (Join-Path $app "src") @("__pycache__", "cellspatio_agent.egg-info")
Copy-Tree (Join-Path $root "skills") (Join-Path $app "skills")
Copy-Tree (Join-Path $root "knowledge_base_methods_cards") (Join-Path $app "knowledge_base_methods_cards")
Copy-Tree (Join-Path $root "web\dist") (Join-Path $app "web\dist")
Copy-Item -LiteralPath (Join-Path $root ".env.example") -Destination (Join-Path $app ".env.example") -Force
Copy-Item (Join-Path $root "pyproject.toml"), (Join-Path $root "requirements.txt") $app -Force

# 运行时常被复用；每次按 requirements.txt 同步，避免新增依赖没进包。
$runtimePython = Join-Path $portable "runtime\python\python.exe"
if (Test-Path -LiteralPath $runtimePython) {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        & $uv.Source pip install --python $runtimePython --break-system-packages -r (Join-Path $root "requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "runtime dependency sync failed with exit code $LASTEXITCODE" }
    } else {
        throw "uv not found; cannot sync portable runtime dependencies"
    }
}

if (-not $env:CARGO_HOME -and (Test-Path -LiteralPath "D:\Rust\cargo\bin\cargo.exe")) {
    $env:CARGO_HOME = "D:\Rust\cargo"
}
if (-not $env:RUSTUP_HOME -and (Test-Path -LiteralPath "D:\Rust\rustup")) {
    $env:RUSTUP_HOME = "D:\Rust\rustup"
}
if ($env:CARGO_HOME) {
    $env:PATH = "$(Join-Path $env:CARGO_HOME 'bin');$env:PATH"
}

# 本机 cargo target 放在 D:\Rust 以免占仓库盘；其他机器回落到 desktop\target。
if (-not $env:CARGO_TARGET_DIR) {
    $env:CARGO_TARGET_DIR = if (Test-Path -LiteralPath "D:\Rust\target") { "D:\Rust\target\cellspatio" } else { Join-Path $root "desktop\target" }
}

$target = $env:CARGO_TARGET_DIR
$release = Join-Path $target "release"
# tauri 把 resources 增量复制进 release/app，不删旧文件；打包前先镜像一份干净的，
# 否则已从源码删除的模块（如 src/jobs）仍会留在安装包里。
Copy-Tree (Join-Path $portable "app") (Join-Path $release "app")

Push-Location (Join-Path $root "desktop")
try {
    if (Get-Command tauri -ErrorAction SilentlyContinue) {
        & tauri build
    } else {
        $npmCache = if ($env:npm_config_cache) { $env:npm_config_cache } else { Join-Path $env:LOCALAPPDATA "npm-cache" }
        & npm exec --cache $npmCache --yes "@tauri-apps/cli@2" -- build
    }
    if ($LASTEXITCODE -ne 0) { throw "tauri build failed with exit code $LASTEXITCODE" }
} finally {
    Pop-Location
}

$exe = Join-Path $release "cellspatio-desktop.exe"
foreach ($required in @($exe, (Join-Path $release "app"), (Join-Path $release "runtime"))) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "Tauri build output is missing: $required"
    }
}
$out = Join-Path $root "dist\desktop"
$stage = Join-Path $out "CellSpatio-portable"
New-Item -ItemType Directory -Force -Path $out | Out-Null
if (Test-Path -LiteralPath $stage) {
    Remove-Item -LiteralPath $stage -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Copy-Item -LiteralPath $exe -Destination (Join-Path $stage "CellSpatio.exe")
Copy-Tree (Join-Path $portable "app") (Join-Path $stage "app") @("__pycache__", "cellspatio_agent.egg-info")
Copy-Tree (Join-Path $release "runtime") (Join-Path $stage "runtime")
New-Item -ItemType File -Force -Path (Join-Path $stage "portable.flag") | Out-Null
@"
CellSpatio 便携版

双击 CellSpatio.exe 启动。分析数据、会话、知识库、日志和 WebView 数据都在本目录 data/。
知识库访问令牌保存在 Windows 凭据管理器，不随本目录复制。
升级时保留 data/，替换其余文件。
"@ | Set-Content -LiteralPath (Join-Path $stage "README.txt") -Encoding UTF8

$zip = Join-Path $out "CellSpatio-portable.zip"
if (Test-Path -LiteralPath $zip) {
    Remove-Item -LiteralPath $zip -Force
}
& tar -a -c -f $zip -C $out (Split-Path -Leaf $stage)
if ($LASTEXITCODE -ne 0) { throw "portable zip failed with exit code $LASTEXITCODE" }

Write-Host "Built $stage"
Write-Host "Built $zip"
