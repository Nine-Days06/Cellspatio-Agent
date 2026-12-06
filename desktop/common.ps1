function Copy-Tree {
    param(
        [Parameter(Mandatory)][string]$Source,
        [Parameter(Mandatory)][string]$Destination,
        [string[]]$ExcludeDirs = @(),
        [switch]$Mirror
    )
    $copyArgs = @(
        $Source,
        $Destination,
        $(if ($Mirror) { "/MIR" } else { "/E" }),
        "/NFL", "/NDL", "/NJH", "/NJS", "/NP"
    )
    if ($ExcludeDirs.Count -gt 0) { $copyArgs += "/XD"; $copyArgs += $ExcludeDirs }
    & robocopy @copyArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE): $Source" }
}
