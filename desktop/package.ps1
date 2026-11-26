<#
Build the Windows installer from the existing portable layout.

  .\package.ps1                 # build portable app + bundled runtime if missing
  .\package.ps1 -SkipPortable   # reuse dist/client/cellspatio/app and runtime

The Tauri bundle reads app/ and runtime/ from dist/client/cellspatio.
#>
[CmdletBinding()]
param(
    [switch]$SkipPortable
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$portable = Join-Path $root "dist\client\cellspatio"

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

$cargo = "cargo"
if ($env:CARGO_HOME) {
    $candidate = Join-Path $env:CARGO_HOME "bin\cargo.exe"
    if (Test-Path -LiteralPath $candidate) {
        $cargo = $candidate
        $env:PATH = "$(Split-Path -Parent $candidate);$env:PATH"
    }
}

$env:CARGO_TARGET_DIR = "D:\Rust\target\cellspatio"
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
