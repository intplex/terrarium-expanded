#requires -Version 7.0
# Finish the active review and await save/finalization. Invoked by cli.py finish.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $RunDirectory,
    [ValidateRange(1, 3600)]
    [int] $WaitSeconds = 300,
    [ValidateSet('normal', 'debug')]
    [string] $OutputLevel = $(if ($env:VISUALTEST_OUTPUT_LEVEL -eq 'debug') { 'debug' } else { 'normal' })
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')
$reviewRun = Resolve-ReviewRun $RunDirectory
$session = Read-ReviewSession $reviewRun.path
$failure = Get-ReviewSessionFailure $session $reviewRun.manifest.runId
if ($failure) {
    throw "Cannot finish review: $failure"
}
$finish = [ordered]@{
    schemaVersion = 1
    parentRunId = $reviewRun.manifest.runId
    activeTestId = $session.activeTestId
    requestedAt = [DateTimeOffset]::UtcNow.ToString('o')
}
$finishPath = Join-Path $reviewRun.path 'review-finish.json'
if (Test-Path -LiteralPath $finishPath) {
    $existing = Read-ReviewJson $finishPath
    if ($existing.parentRunId -ne $finish.parentRunId -or
        $existing.activeTestId -ne $finish.activeTestId) {
        throw 'An existing finish request belongs to another test.'
    }
} else {
    Write-ReviewJson $finishPath $finish
}
Write-Information 'Finish requested; waiting for save, artifact finalization, and framework shutdown.' -InformationAction Continue
$deadline = [DateTimeOffset]::UtcNow.AddSeconds($WaitSeconds)
while ([DateTimeOffset]::UtcNow -lt $deadline) {
    $current = Read-ReviewSession $reviewRun.path
    if ($current -and $current.activeTestId -eq $session.activeTestId -and $current.state -eq 'failed') {
        Write-ReviewCommandResult $current (Join-Path $reviewRun.path 'review-session.json') $OutputLevel
        exit 1
    }
    if ($current -and $current.activeTestId -eq $session.activeTestId -and $current.state -eq 'stopped') {
        $launchStatusPath = Join-Path $reviewRun.path 'launch-status.json'
        if (Test-Path -LiteralPath $launchStatusPath) {
            $launchStatus = Read-ReviewJson $launchStatusPath
            if ($launchStatus.status -eq 'failed') {
                Write-ReviewCommandResult $launchStatus $launchStatusPath $OutputLevel
                exit 1
            }
        }
        $finalManifest = Read-ReviewJson (Join-Path $reviewRun.path 'manifest.json')
        if ((Test-Path -LiteralPath $launchStatusPath) -and
            $finalManifest['artifactsFinalizedBy'] -eq 'gradle_finalizer_after_jvm_exit') {
            $launchStatus = Read-ReviewJson $launchStatusPath
            Write-ReviewCommandResult $current (Join-Path $reviewRun.path 'review-session.json') $OutputLevel
            if ($launchStatus.status -eq 'success') {
                exit 0
            } else {
                exit 1
            }
        }
    } elseif (-not (Test-ReviewOwner $session)) {
        throw 'The owning test process exited before recording orderly shutdown; inspect retained logs.'
    }
    Start-Sleep -Milliseconds 200
}
throw 'Finish deadline expired; the request remains published and this command did not terminate the owning process.'
