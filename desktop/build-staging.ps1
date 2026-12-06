<#
构建 Tauri 打包使用的 app/runtime 暂存目录。

  .\build-staging.ps1
  .\build-staging.ps1 -PythonRuntime <dir> -RRuntime <R install>
  .\build-staging.ps1 -AppOnly   # 只按当前源码刷新 app/，复用已有 runtime/

输出：dist/desktop/staging/{app,runtime}，只供 desktop/package.ps1 使用，
不生成独立便携包。R 必须包含 Rscript 与 Seurat/presto/uwot。
#>
[CmdletBinding()]
param(
    [string]$PythonRuntime = "",
    [string]$RRuntime = "",
    [switch]$AppOnly
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$desktopOut = Join-Path $root "dist\desktop"
$stage = Join-Path $desktopOut "staging"
$app = Join-Path $stage "app"
$runtime = Join-Path $stage "runtime"
. (Join-Path $PSScriptRoot "common.ps1")

if (-not (Test-Path -LiteralPath (Join-Path $root "web\dist\index.html"))) {
    throw "web/dist is missing; run 'npm run build' in web/ first."
}

if ($AppOnly) {
    foreach ($required in @(
        (Join-Path $runtime "python\python.exe"),
        (Join-Path $runtime "R\bin\Rscript.exe")
    )) {
        if (-not (Test-Path -LiteralPath $required)) {
            throw "Incomplete runtime for -AppOnly: $required"
        }
    }
} elseif (Test-Path -LiteralPath $stage) {
    if (Test-Path -LiteralPath (Join-Path $stage "data")) {
        throw "Refusing to rebuild: staging data exists at $(Join-Path $stage 'data'); move it first."
    }
    Remove-Item -LiteralPath $stage -Recurse -Force
}
New-Item -ItemType Directory -Force -Path $app | Out-Null

foreach ($stale in @("src", "skills", "knowledge_base_methods_cards", "web")) {
    $target = Join-Path $app $stale
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
}
Copy-Tree -Source (Join-Path $root "src") -Destination (Join-Path $app "src") -ExcludeDirs @("__pycache__", "cellspatio_agent.egg-info")
Copy-Tree -Source (Join-Path $root "skills") -Destination (Join-Path $app "skills") -ExcludeDirs @("__pycache__")
Copy-Tree -Source (Join-Path $root "knowledge_base_methods_cards") -Destination (Join-Path $app "knowledge_base_methods_cards")
Copy-Tree -Source (Join-Path $root "web\dist") -Destination (Join-Path $app "web\dist")
Copy-Item (Join-Path $root "pyproject.toml"), (Join-Path $root "requirements.txt"), (Join-Path $root ".env.example") $app

if (-not $AppOnly) {
    $uv = Get-Command uv -ErrorAction Stop
    if (-not $RRuntime) {
        if (-not $env:R_HOME) {
            throw "Pass -RRuntime <R install> or set R_HOME for the Tauri staging build."
        }
        $RRuntime = $env:R_HOME
    }
    if (-not $PythonRuntime) {
        & uv python install 3.13
        if ($LASTEXITCODE -ne 0) { throw "uv python install failed with exit code $LASTEXITCODE" }
        $found = (& uv python find --managed-python 3.13).Trim()
        if ($LASTEXITCODE -ne 0 -or -not $found) { throw "uv python find failed" }
        $PythonRuntime = Split-Path -Parent $found
    }
    if (-not (Test-Path -LiteralPath (Join-Path $PythonRuntime "python.exe"))) {
        throw "PythonRuntime must contain python.exe: $PythonRuntime"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $RRuntime "bin\Rscript.exe"))) {
        throw "RRuntime must contain bin\Rscript.exe: $RRuntime"
    }

    $previousTemp = $env:TEMP
    $previousTmp = $env:TMP
    $previousRHome = $env:R_HOME
    try {
        Copy-Tree -Source $PythonRuntime -Destination (Join-Path $runtime "python")
        & uv pip install --python (Join-Path $runtime "python\python.exe") --break-system-packages -r (Join-Path $app "requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "uv pip install failed with exit code $LASTEXITCODE" }
        Copy-Tree -Source $RRuntime -Destination (Join-Path $runtime "R") -ExcludeDirs @("doc", "tests", "src")
        $env:R_HOME = (Resolve-Path -LiteralPath $RRuntime).Path
        $env:TEMP = Join-Path $desktopOut "build-tmp"
        $env:TMP = $env:TEMP
        New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
        & (Join-Path $RRuntime "bin\Rscript.exe") -e "stopifnot(getRversion() >= '4.6', all(sapply(c('Seurat','presto','uwot'), requireNamespace, quietly=TRUE)))"
        if ($LASTEXITCODE -ne 0) { throw "Bundled R is missing R>=4.6 or Seurat/presto/uwot" }
    } finally {
        $env:TEMP = $previousTemp
        $env:TMP = $previousTmp
        if ($null -eq $previousRHome) {
            Remove-Item Env:R_HOME -ErrorAction SilentlyContinue
        } else {
            $env:R_HOME = $previousRHome
        }
    }
}

$pythonExe = Join-Path $runtime "python\python.exe"
if (-not (Test-Path -LiteralPath $pythonExe)) { throw "Missing runtime Python: $pythonExe" }

# 运行溯源：构建信息随 app 分发，运行时不再依赖本机 Git。
$previousInfo = if ($AppOnly -and (Test-Path -LiteralPath (Join-Path $app "build-info.json"))) {
    Get-Content -Raw (Join-Path $app "build-info.json") | ConvertFrom-Json
} else {
    $null
}
$pyproject = Get-Content -Raw (Join-Path $root "pyproject.toml")
$appVersion = if ($pyproject -match '(?m)^version\s*=\s*"([^"]+)"') { $Matches[1] } else { "0.0.0" }
$sourceBase = (Resolve-Path -LiteralPath $root).Path.TrimEnd('\', '/')
$sourceFiles = @()
foreach ($sourceRoot in @("src", "skills", "knowledge_base_methods_cards", "web\dist")) {
    $sourceFiles += Get-ChildItem -LiteralPath (Join-Path $root $sourceRoot) -Recurse -File |
        Where-Object {
            $_.FullName -notmatch '\\__pycache__\\' -and
            $_.FullName -notmatch '\\cellspatio_agent\.egg-info\\' -and
            $_.Extension -ne '.pyc'
        }
}
$sourceFiles += Get-Item -LiteralPath (Join-Path $root "pyproject.toml"), (Join-Path $root "requirements.txt")
$sourceLines = $sourceFiles | Sort-Object FullName | ForEach-Object {
    $relative = $_.FullName.Substring($sourceBase.Length).TrimStart('\', '/').Replace('\', '/')
    "$relative=$((Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash)"
}
$sourceSha256 = [System.BitConverter]::ToString(
    [System.Security.Cryptography.SHA256]::Create().ComputeHash(
        [System.Text.Encoding]::UTF8.GetBytes(($sourceLines -join "`n"))
    )
).Replace("-", "").ToLower()
$sourceDigest = $sourceSha256.Substring(0, 8)
$buildTime = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
$buildStamp = $buildTime -replace '[^0-9]', ''
$pythonVersion = (& $pythonExe -c "import platform; print(platform.python_version())" 2>$null | Select-Object -First 1)
$rExe = if ($RRuntime) { Join-Path $RRuntime "bin\Rscript.exe" } else { Join-Path $runtime "R\bin\Rscript.exe" }
$rLines = @()
if (Test-Path -LiteralPath $rExe) {
    $rLines = @(& $rExe -e "cat(as.character(getRversion()), '\n'); for (p in c('Seurat','presto','Matrix','uwot','RcppAnnoy','igraph','jsonlite')) cat(p, '=', tryCatch(as.character(packageVersion(p)), error=function(e) ''), '\n', sep='')" 2>$null)
}
$rVersion = if ($rLines.Count -gt 0) { $rLines[0].Trim() } else { $null }
$rPackages = @{}
foreach ($line in ($rLines | Select-Object -Skip 1)) {
    $parts = $line.Trim() -split "=", 2
    if ($parts.Count -eq 2 -and $parts[1]) { $rPackages[$parts[0]] = $parts[1] }
}
if (-not $rVersion -and $previousInfo.env) {
    $rVersion = $previousInfo.env.r
    if ($previousInfo.env.packages) {
        foreach ($package in $previousInfo.env.packages.PSObject.Properties) {
            $rPackages[$package.Name] = $package.Value
        }
    }
}
$buildInfo = @{
    app_build = "cellspatio-$appVersion+$sourceDigest-$buildStamp"
    app_version = $appVersion
    build_time = $buildTime
    source_sha256 = $sourceSha256
    env = @{
        python = if ($pythonVersion) { $pythonVersion.Trim() } else { $null }
        r = $rVersion
        packages = $rPackages
    }
}
$buildInfo | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $app "build-info.json") -Encoding UTF8

Write-Host "Staged $stage"
