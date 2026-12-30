#requires -Version 7.0
# Synthetic retention checks; does not launch Minecraft.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')
$projectRoot = Get-VisualTestProjectRoot
$testId = [guid]::NewGuid().ToString('N')
$testRoot = Join-Path $projectRoot "build/visual-test-config/export-tests/$testId"
[IO.Directory]::CreateDirectory($testRoot) | Out-Null
$pwshPath = (Get-Command pwsh).Source
$exportScript = Join-Path $PSScriptRoot '../commands/export.ps1'
$checks = 0
$skips = [Collections.Generic.List[string]]::new()

function Assert-Check([bool] $Condition, [string] $Message) {
    if (-not $Condition) {
        throw $Message
    }
    $script:checks++
}

function New-Fixture([string] $Name, [string] $Status = 'passed', [string] $SessionState = '',
    [switch] $BadId, [switch] $BadHash, [switch] $NoLauncher, [switch] $NotFinalized,
    [switch] $LiveOwner, [switch] $Foundation, [switch] $Outside) {
    $runId = "fixture-export-$testId-$Name"
    $directory = if ($Outside) {
        Join-Path $testRoot $runId
    } else {
        Join-Path $projectRoot "build/visual-tests/$runId"
    }
    [IO.Directory]::CreateDirectory((Join-Path $directory 'runtime/earth-world/region')) | Out-Null
    [IO.Directory]::CreateDirectory((Join-Path $directory 'runtime/cache/terrain')) | Out-Null
    [IO.Directory]::CreateDirectory((Join-Path $directory 'runtime/empty')) | Out-Null
    $blob = Join-Path $directory 'runtime/earth-world/region/synthetic.bin'
    [IO.File]::WriteAllText($blob, 'Synthetic file-command fixture; not Minecraft world evidence.')
    [IO.File]::WriteAllText((Join-Path $directory 'runtime/earth-world/level.dat'), 'synthetic level fixture')
    [IO.File]::WriteAllBytes((Join-Path $directory 'runtime/cache/terrain/tile.bin'), [byte[]] (1, 3, 5, 7, 9))
    $identity = if ($BadId) {
        '../unsafe-run'
    } else {
        $runId
    }
    if ($Foundation) {
        Write-ReviewJson (Join-Path $directory 'foundation.json') @{
            run_id = $identity
            status = 'complete'
            finished_at = [DateTimeOffset]::UtcNow.ToString('o')
            fixture = $true
        }
    } else {
        $manifest = @{
            schemaVersion = 1
            runId = $identity
            status = $Status
            finishedAt = [DateTimeOffset]::UtcNow.ToString('o')
            fixture = $true
            artifacts = @(@{
                    path = 'runtime/earth-world/region/synthetic.bin'; sha256 = if ($BadHash) {
                        '0' * 64
                    } else {
                        (Get-FileHash -LiteralPath $blob).Hash.ToLowerInvariant()
                    }
            })
        }
        if (-not $NotFinalized) {
            $manifest.artifactsFinalizedBy = 'gradle_finalizer_after_jvm_exit'
        }
        Write-ReviewJson (Join-Path $directory 'manifest.json') $manifest
        Write-ReviewJson (Join-Path $directory 'results.json') @{
            schemaVersion = 1
            runId = $identity
            status = $Status
            fixture = $true
        }
    }
    if (-not $NoLauncher) {
        Write-ReviewJson (Join-Path $directory 'launch-status.json') @{
            run_id = $runId
            status = if ($Status -eq 'failed') {
                'failed'
            } else {
                'success'
            }
            finished_at = [DateTimeOffset]::UtcNow.ToString('o')
            fixture = $true
        }
    }
    if ($SessionState) {
        $session = @{
            schemaVersion = 1
            parentRunId = $runId
            state = $SessionState
            fixture = $true
        }
        if ($LiveOwner) {
            $session.processId = $PID
            $session.processStartInstant = (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('o')
        }
        Write-ReviewJson (Join-Path $directory 'review-session.json') $session
    }
    return @{
        path = $directory
        runId = $runId
        destination = Join-Path $projectRoot "documentation/visualtest/evidence/runs/$runId"
    }
}

function Invoke-Export($Fixture) {
    $output = & $pwshPath -NoProfile -File $exportScript -RunDirectory $Fixture.path 2>&1
    return @{
        code = $LASTEXITCODE
        output = ($output -join "`n")
    }
}

function Assert-Rejected($Fixture, [string] $Message) {
    $result = Invoke-Export $Fixture
    Assert-Check ($result.code -ne 0 -and
        -not (Test-Path -LiteralPath $Fixture.destination)) "$Message`n$($result.output)"
}

$closed = New-Fixture 'closed'
$sourceHash = (Get-FileHash -LiteralPath (Join-Path $closed.path 'manifest.json')).Hash
$result = Invoke-Export $closed
Assert-Check ($result.code -eq 0) "Closed bundle export failed: $($result.output)"
$retentionPath = Join-Path $closed.destination 'retention.json'
$retention = Read-ReviewJson $retentionPath
Assert-Check ($retention.status -eq 'complete' -and
    $retention.runStatus -eq 'passed' -and
    $retention.pipelinePassed -and
    $retention.files.Count -eq 6) 'Export metadata must distinguish copy completion from preserved run status.'
foreach ($item in $retention.files) {
    Assert-Check ($item.copied -and
        (Get-FileHash -LiteralPath (Join-Path $closed.destination $item.path)).Hash.ToLowerInvariant() -eq $item.sha256) "Copied hash mismatch: $($item.path)"
}
Assert-Check ((Test-Path -LiteralPath (Join-Path $closed.destination 'runtime/cache/terrain/tile.bin')) -and
    (Test-Path -LiteralPath (Join-Path $closed.destination 'runtime/earth-world/level.dat'))) 'The full runtime/cache/save files must be retained.'
Assert-Check (Test-Path -LiteralPath (Join-Path $closed.destination 'runtime/empty') -PathType Container) 'Empty bundle directories must also be retained.'
Assert-Check ((Get-FileHash -LiteralPath (Join-Path $closed.path 'manifest.json')).Hash -eq $sourceHash) 'Export changed source metadata.'
$originalRetention = (Get-FileHash -LiteralPath $retentionPath).Hash
$result = Invoke-Export $closed
Assert-Check ($result.code -ne 0 -and
    (Get-FileHash -LiteralPath $retentionPath).Hash -eq $originalRetention) 'Existing destination must be refused and preserved.'

Assert-Rejected (New-Fixture 'ready' -SessionState 'ready') 'Prior passed results must not permit exporting an active live review.'
Assert-Rejected (New-Fixture 'finishing' -SessionState 'finishing') 'A finishing live review must remain ineligible.'
Assert-Rejected (New-Fixture 'owner' -SessionState 'stopped' -LiveOwner) 'A still-live owner must prevent export even with a stopped marker.'
Assert-Rejected (New-Fixture 'unsafe' -BadId) 'Unsafe/mismatched manifest identity must be refused.'
Assert-Rejected (New-Fixture 'outside' -Outside) 'A path outside the owned run root must be refused.'
Assert-Rejected (New-Fixture 'hash' -BadHash) 'Producer fingerprint mismatch must fail before any accepted export.'
Assert-Rejected (New-Fixture 'launcher' -NoLauncher) 'Absent launcher completion must prevent export.'
Assert-Rejected (New-Fixture 'finalizing' -NotFinalized) 'A terminal result without final artifact inventory must not pass.'

$failed = New-Fixture 'failed' -Status 'failed' -SessionState 'failed'
$result = Invoke-Export $failed
$failedRetention = if (Test-Path -LiteralPath (Join-Path $failed.destination 'retention.json')) {
    Read-ReviewJson (Join-Path $failed.destination 'retention.json')
} else {
    @{
    }
}
Assert-Check ($result.code -eq 0 -and
    $failedRetention.status -eq 'complete' -and
    $failedRetention.runStatus -eq 'failed' -and
    $failedRetention.launcherStatus -eq 'failed' -and
    -not $failedRetention.pipelinePassed) "A closed failed run must retain its original failure: $($result.output)"

$foundation = New-Fixture 'foundation' -Foundation
$result = Invoke-Export $foundation
Assert-Check ($result.code -eq 0 -and
    (Read-ReviewJson (Join-Path $foundation.destination 'retention.json')).runStatus -eq 'complete') "Closed foundation export failed: $($result.output)"

$linked = New-Fixture 'linked'
$target = Join-Path $testRoot 'link-target'
[IO.Directory]::CreateDirectory($target) | Out-Null
[IO.File]::WriteAllText((Join-Path $target 'external.txt'), 'Must never be traversed or copied.')
$link = Join-Path $linked.path 'runtime/escape'
try {
    if ($IsWindows) {
        New-Item -ItemType Junction -Path $link -Target $target -ErrorAction Stop | Out-Null
    } else {
        New-Item -ItemType SymbolicLink -Path $link -Target $target -ErrorAction Stop | Out-Null
    }
} catch {
    $skips.Add("Link fixture unavailable: $($_.Exception.Message)")
}
if (Test-Path -LiteralPath $link) {
    Assert-Rejected $linked 'Directory links/junctions must be rejected without traversing their targets.'
}

$aliased = New-Fixture 'aliased'
$aliasPath = "$($aliased.path)-link"
try {
    if ($IsWindows) {
        New-Item -ItemType Junction -Path $aliasPath -Target $aliased.path -ErrorAction Stop | Out-Null
    } else {
        New-Item -ItemType SymbolicLink -Path $aliasPath -Target $aliased.path -ErrorAction Stop | Out-Null
    }
} catch {
    $skips.Add("Source-alias fixture unavailable: $($_.Exception.Message)")
}
if (Test-Path -LiteralPath $aliasPath) {
    Assert-Rejected @{
        path = $aliasPath
        destination = $aliased.destination
    } 'A linked RunDirectory spelling must not resolve into and export its target.'
}

Write-ReviewJson (Join-Path $testRoot 'results.json') @{
    status = 'passed'
    checks = $checks
    skips = $skips.ToArray()
    note = 'Synthetic command fixtures only. No Minecraft was started and no existing run or evidence was deleted.'
}
Write-Output "$checks evidence export checks passed; $($skips.Count) skipped. Fixtures: $testRoot"
