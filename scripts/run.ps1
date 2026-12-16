# From nothing to a report and back to nothing, on Windows. Needs Docker Desktop, Python 3.11+ and (for some tools) winget.
#
#   scripts\run.ps1 container [bench run options]   everything in Docker, on a virtual 1920x1080 desktop (Linux tools)
#   scripts\run.ps1 desktop   [bench run options]   Windows tools on this screen: a spare machine or VM only
#   scripts\run.ps1 teardown  [--wipe-data]         remove tools, containers and volumes
#
# $env:ENGINES = "postgres mssql" picks databases (default: postgres). $env:MAX_TIER = "100k" seeds less data.
param([Parameter(Position = 0)][string]$Mode, [Parameter(ValueFromRemainingArguments)][string[]]$Rest = @())
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
$engines = if ($env:ENGINES) { $env:ENGINES -split '\s+' } else { @('postgres') }
$tier = if ($env:MAX_TIER) { $env:MAX_TIER } else { '5m' }
# Install only what will run: the --tools given for the run, or every verified tool.
$i = [array]::IndexOf($Rest, '--tools'); $only = if ($i -ge 0) { @('--tools', $Rest[$i + 1]) } else { @() }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$py = '.venv\Scripts\python.exe'
function Invoke-Checked { $exe, $rest = $args; & $exe @rest; if ($LASTEXITCODE) { throw "$exe failed with exit code $LASTEXITCODE" } }
function Initialize-Python {
    if (-not (Test-Path .venv)) { Invoke-Checked python -m venv .venv }
    Invoke-Checked $py -m pip install -q --disable-pip-version-check -r requirements.txt
}
$compose = @('compose', '-f', 'docker/compose.yml', '--profile', 'runner')
$inBox = $compose + @('exec', '-T', 'runner', 'bash', '-c', 'source /tmp/session.env; cd /bench; exec python -m bench "$@"', 'bench')

switch ($Mode) {
    { $_ -in 'container', 'desktop' } {
        Initialize-Python
        Invoke-Checked $py -m bench db up --engines ($engines -join ',') --max-tier $tier
        if ($Mode -eq 'container') {
            Invoke-Checked docker @compose build runner
            Invoke-Checked docker @compose up -d --no-deps runner
            Start-Sleep 3
            Invoke-Checked docker @inBox install @only
        } else { Invoke-Checked $py -m bench install @only }
        foreach ($e in $engines) {
            Invoke-Checked $py -m bench db use --engines $e
            $run = @('run', '--engine', $e, '--max-tier', $tier, '--out', "$stamp-$Mode-$e") + $Rest
            if ($Mode -eq 'container') { Invoke-Checked docker @inBox @run } else { Invoke-Checked $py -m bench @run }
        }
    }
    'teardown' { Initialize-Python; Invoke-Checked $py -m bench teardown @Rest }
    default { Get-Content $PSCommandPath -TotalCount 8 | ForEach-Object { $_ -replace '^# ?' }; exit 2 }
}
