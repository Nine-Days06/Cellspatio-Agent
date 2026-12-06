<#
Build the Tauri NSIS installer and portable ZIP.

  .\package.ps1                 # build installer + portable ZIP
  .\package.ps1 -SkipPortable   # reuse dist/desktop/staging/runtime (app 仍按源码刷新)
  .\package.ps1 -RRuntime D:\R-4.6.1

The Tauri bundle reads app/ and runtime/ from dist/desktop/staging.
The Tauri portable ZIP carries portable.flag; data then stays beside the exe.
#>
[CmdletBinding()]
param(
    [switch]$SkipPortable,
    [string]$PythonRuntime = "",
    [string]$RRuntime = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root "dist\desktop"
$staging = Join-Path $out "staging"
. (Join-Path $PSScriptRoot "common.ps1")

# 先构建前端，否则下面复制进 app/ 的 web/dist 会比 tauri build 重新生成的那份旧一版。
& npm --prefix (Join-Path $root "web") run build
if ($LASTEXITCODE -ne 0) { throw "web build failed with exit code $LASTEXITCODE" }

$appReady = Test-Path -LiteralPath (Join-Path $staging "app")
$pythonExe = Join-Path $staging "runtime\python\python.exe"
$rscriptExe = Join-Path $staging "runtime\R\bin\Rscript.exe"
$runtimeReady = (Test-Path -LiteralPath $pythonExe) -and (Test-Path -LiteralPath $rscriptExe)
$runtimeRequested = $PythonRuntime -or $RRuntime

if (-not $appReady -or -not $runtimeReady -or $runtimeRequested) {
    & (Join-Path $PSScriptRoot "build-staging.ps1") -PythonRuntime $PythonRuntime -RRuntime $RRuntime
} else {
    & (Join-Path $PSScriptRoot "build-staging.ps1") -AppOnly
}

foreach ($required in @($pythonExe, $rscriptExe)) {
    if (-not (Test-Path -LiteralPath $required)) {
        throw "Incomplete staging runtime: $required; run desktop\build-staging.ps1"
    }
}

# 运行时常被复用；每次按 requirements.txt 同步，避免新增依赖没进包。
$uv = Get-Command uv -ErrorAction SilentlyContinue
if ($uv) {
    & $uv.Source pip install --python $pythonExe --break-system-packages -r (Join-Path $root "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "runtime dependency sync failed with exit code $LASTEXITCODE" }
} else {
    throw "uv not found; cannot sync portable runtime dependencies"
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
Copy-Tree -Source (Join-Path $staging "app") -Destination (Join-Path $release "app") -Mirror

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
New-Item -ItemType Directory -Force -Path $out | Out-Null

$installerDir = Join-Path $release "bundle\nsis"
$installer = Get-ChildItem -LiteralPath $installerDir -Filter "*.exe" -File -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending |
    Select-Object -First 1
if (-not $installer) { throw "Tauri NSIS installer not found: $installerDir" }
Copy-Item -LiteralPath $installer.FullName -Destination (Join-Path $out $installer.Name) -Force

if (-not $SkipPortable) {
    $portable = Join-Path $out "CellSpatio-portable"
    if (Test-Path -LiteralPath $portable) {
        Remove-Item -LiteralPath $portable -Recurse -Force
    }
    New-Item -ItemType Directory -Force -Path $portable | Out-Null
    Copy-Item -LiteralPath $exe -Destination (Join-Path $portable "CellSpatio.exe")
    Copy-Tree -Source (Join-Path $staging "app") -Destination (Join-Path $portable "app") -ExcludeDirs @("__pycache__", "cellspatio_agent.egg-info")
    Copy-Tree -Source (Join-Path $release "runtime") -Destination (Join-Path $portable "runtime")
    New-Item -ItemType File -Force -Path (Join-Path $portable "portable.flag") | Out-Null
    @"
CellSpatio 便携版

双击 CellSpatio.exe 启动。分析数据、会话、知识库、日志和 WebView 数据都在本目录 data/。
知识库访问令牌保存在 Windows 凭据管理器，不随本目录复制。
升级时保留 data/，替换其余文件。

离线范围
  QC 到 markers 可离线运行。知识问答需要 Ollama 或在线 LLM/embedding API；Ollama 不随包提供。
"@ | Set-Content -LiteralPath (Join-Path $portable "README.txt") -Encoding UTF8

    $zip = Join-Path $out "CellSpatio-portable.zip"
    if (Test-Path -LiteralPath $zip) {
        Remove-Item -LiteralPath $zip -Force
    }
    & tar -a -c -f $zip -C $out (Split-Path -Leaf $portable)
    if ($LASTEXITCODE -ne 0) { throw "portable zip failed with exit code $LASTEXITCODE" }
}

if (-not $SkipPortable) {
    Write-Host "Built $portable"
    Write-Host "Built $zip"
}
Write-Host "Built $(Join-Path $out $installer.Name)"
