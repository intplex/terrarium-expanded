#requires -Version 7.0
# Explicit failure probes for a disposable review started with --live --failure-probes.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $RunDirectory,
    [switch] $Disconnect
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')
$reviewRun = Resolve-ReviewRun $RunDirectory
$state = Read-ReviewSession $reviewRun.path
if (Get-ReviewSessionFailure $state $reviewRun.manifest.runId) {
    throw 'An active run started with --live --failure-probes is required.'
}
$bounds = $reviewRun.manifest.region.interior
$measurement = $reviewRun.manifest.diagnostics.measurements
$batchId = 'probes-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$directory = Join-Path $reviewRun.path "review-probes/$batchId"
[IO.Directory]::CreateDirectory($directory) | Out-Null
$outcomes = @()
$modes = @('missing-chunk', 'image-write-failure')
if ($Disconnect) {
    $modes += 'disconnected-client'
}
foreach ($mode in $modes) {
    $requestId = "$batchId-$mode"
    $request = @{
        schemaVersion = 1
        requestId = $requestId
        captureId = $requestId
        parentRunId = $reviewRun.manifest.runId
        activeTestId = $state.activeTestId
        dimension = 'minecraft:overworld'
        width = 800
        height = 600
        yaw = 180
        pitch = 70
        position = @{
            x = ($bounds.minX + $bounds.maxXExclusive) / 2.0
            z = ($bounds.minZ + $bounds.maxZExclusive) / 2.0
            y = [double]$measurement.maxGroundY + 48
        }
        reason = "Explicit infrastructure probe $mode; no terrain assertion or block/fluid edits."
        testFailure = $mode
    }
    $requestPath = Join-Path $directory "$mode.request.json"
    Write-ReviewJson $requestPath $request
    & pwsh -NoProfile -File (Join-Path $PSScriptRoot '../commands/capture.ps1') -RunDirectory $reviewRun.path -Request $requestPath
    $commandExit = $LASTEXITCODE
    $receiptPath = Join-Path $reviewRun.path "capture-sessions/$requestId/receipt.json"
    $receipt = Read-ReviewJson $receiptPath
    $expected = switch ($mode) {
        'image-write-failure' {
            'image-write-failed'
        }
        default {
            $mode
        }
    }
    $passed = $commandExit -ne 0 -and $receipt.terminal -eq $true -and $receipt.status -eq 'failed' -and $receipt.reasonCode -eq $expected
    $outcomes += @{
        mode = $mode
        commandExit = $commandExit
        expectedReason = $expected
        observedReason = $receipt.reasonCode
        passed = $passed
        receiptPath = "capture-sessions/$requestId/receipt.json"
    }
    Write-ReviewJson (Join-Path $directory "$mode.result.json") $outcomes[-1]
    if (-not $passed) {
        throw "Failure probe $mode did not produce its required unsuccessful receipt. See $receiptPath"
    }
}
Write-ReviewJson (Join-Path $directory 'results.json') @{
    schemaVersion = 1
    runId = $reviewRun.manifest.runId
    infrastructureProbes = $true
    checks = $outcomes
    allPassed = $true
}
Write-Output "$($outcomes.Count) live infrastructure failure checks passed: $directory"
