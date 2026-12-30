#requires -Version 7.0
# Synthetic read-only status checks; does not launch Minecraft.
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')
$testRoot = Join-Path (Get-VisualTestProjectRoot) "build/visual-test-config/status-tests/$([guid]::NewGuid().ToString('N'))"
[IO.Directory]::CreateDirectory($testRoot) | Out-Null
$pwshPath = (Get-Command pwsh).Source
$statusScript = Join-Path $PSScriptRoot '../commands/status.ps1'
$checks = 0

function Assert-Check([bool] $Condition, [string] $Message) {
    if (-not $Condition) {
        throw $Message
    }
    $script:checks++
}

function New-Fixture([string] $Name, [string] $Status) {
    $path = Join-Path $testRoot $Name
    [IO.Directory]::CreateDirectory($path) | Out-Null
    Write-ReviewJson (Join-Path $path 'manifest.json') @{
        schemaVersion = 1
        runId = $Name
        scenarioId = "$Name-scenario"
        status = $Status
        phase = 'initial'
        fixture = $true
    }
    return $path
}

function Invoke-Status([string] $Path) {
    $output = & $pwshPath -NoProfile -File $statusScript -RunDirectory $Path 2>&1
    return @{
        code = $LASTEXITCODE
        output = $output -join "`n"
    }
}

$live = New-Fixture 'live' 'incomplete'
Write-ReviewJson (Join-Path $live 'results.json') @{
    runId = 'live'
    status = 'passed'
    phase = 'review'
}
Write-ReviewJson (Join-Path $live 'review-session.json') @{
    schemaVersion = 1
    parentRunId = 'live'
    state = 'ready'
    serverTick = 42
    gameTime = 43
    heartbeatAt = [DateTimeOffset]::UtcNow.ToString('o')
    processId = $PID
    processStartInstant = (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('o')
}
$before = @{}
foreach ($file in Get-ChildItem -LiteralPath $live -File) {
    $before[$file.Name] = (Get-FileHash -LiteralPath $file.FullName).Hash
}
$result = Invoke-Status $live
Assert-Check ($result.code -eq 0) "Live status failed: $($result.output)"
$status = $result.output | ConvertFrom-Json -AsHashtable
Assert-Check ($status.runId -eq 'live' -and $status.scenarioId -eq 'live-scenario' -and $status.phase -eq 'review') 'Run identity and phase must come from actual metadata.'
Assert-Check ($status.runStatus -eq 'passed' -and $null -eq $status.launcherStatus) 'An initial passed result must not invent launcher completion.'
Assert-Check ($status.reviewSession.state -eq 'ready' -and $status.reviewSession.serverTick -eq 42 -and $status.reviewSession.ownerAlive) 'Live state and owning-process observation must be retained.'
foreach ($file in Get-ChildItem -LiteralPath $live -File) {
    Assert-Check ($before[$file.Name] -eq (Get-FileHash -LiteralPath $file.FullName).Hash) "Status changed source metadata: $($file.Name)"
}
Assert-Check ((Get-ChildItem -LiteralPath $live -File).Count -eq $before.Count) 'Status must not create files in the observed run.'

foreach ($outcome in @('passed', 'failed')) {
    $batch = New-Fixture "archive-$outcome" $outcome
    Write-ReviewJson (Join-Path $batch 'results.json') @{
        runId = "archive-$outcome"
        status = $outcome
        phase = 'complete'
    }
    $launcherStatus = if ($outcome -eq 'passed') { 'success' } else { 'failed' }
    Write-ReviewJson (Join-Path $batch 'launch-status.json') @{
        run_id = "archive-$outcome"
        status = $launcherStatus
    }
    $result = Invoke-Status $batch
    Assert-Check ($result.code -eq 0) "Batch archive status failed: $($result.output)"
    $status = $result.output | ConvertFrom-Json -AsHashtable
    Assert-Check ($status.runStatus -eq $outcome -and $status.launcherStatus -eq $launcherStatus -and $null -eq $status.reviewSession) 'Batch/archive outcomes must remain separate and must not invent a live session.'
}

$partial = New-Fixture 'partial' 'incomplete'
$result = Invoke-Status $partial
$status = $result.output | ConvertFrom-Json -AsHashtable
Assert-Check ($result.code -eq 0 -and $status.runStatus -eq 'incomplete' -and $null -eq $status.launcherStatus -and $null -eq $status.reviewSession) 'Absent result/session/launcher files must remain absent observations.'

$componentRun = New-Fixture 'component-explanations' 'failed'
Write-ReviewJson (Join-Path $componentRun 'results.json') @{
    runId = 'component-explanations'
    status = 'failed'
    stages = @(
        @{ id = 'generation'; status = 'passed'; completionEvidence = 'All declared chunks reached FULL.' }
        @{ id = 'capture'; status = 'failed'; reason = 'The rendered camera showed sky rather than the selected terrain.' }
    )
    assertions = @(
        @{ id = 'view'; status = 'failed'; expected = 'Rendered terrain target'; observed = 'Sky-only frame' }
    )
}
$result = Invoke-Status $componentRun
$status = $result.output | ConvertFrom-Json -AsHashtable
Assert-Check ($result.code -eq 0 -and $status.components.Count -eq 3) 'Each producer stage and failed check must have an independently readable outcome.'
Assert-Check ($status.components[0].status -eq 'passed' -and $status.components[1].status -eq 'failed') 'Capture failure must not relabel completed generation as failed.'
Assert-Check ($status.components[1].explanation -match 'rendered camera' -and $status.components[2].explanation -match 'Sky-only frame') 'Failure explanations must identify what actually failed.'

$mismatch = New-Fixture 'mismatch' 'passed'
Write-ReviewJson (Join-Path $mismatch 'results.json') @{
    runId = 'different-run'
    status = 'passed'
}
$result = Invoke-Status $mismatch
Assert-Check ($result.code -ne 0) 'Mixed run identities must be rejected instead of reporting another run as successful.'

Write-ReviewJson (Join-Path $testRoot 'results.json') @{
    status = 'passed'
    checks = $checks
    note = 'Synthetic read-only status fixtures; no Minecraft run or world evidence was fabricated.'
}
Write-Output "$checks status checks passed. Fixtures: $testRoot"
