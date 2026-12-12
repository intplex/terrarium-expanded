#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [string] $RunDirectory,
    [ValidateRange(1, 3600)] [int] $WaitSeconds = 300
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'review-session-common.ps1')
$parent = Resolve-ReviewRun $RunDirectory
$session = Read-ReviewSession $parent.path
$failure = Get-ReviewSessionFailure $session $parent.manifest.runId
if ($failure) { throw "Cannot finish review: $failure" }
$finish = [ordered]@{
    schemaVersion = 1; parentRunId = $parent.manifest.runId; activeTestId = $session.activeTestId
    requestedAt = [DateTimeOffset]::UtcNow.ToString('o')
}
$finishPath = Join-Path $parent.path 'review-finish.json'
if (Test-Path -LiteralPath $finishPath) {
    $existing = Read-ReviewJson $finishPath
    if ($existing.parentRunId -ne $finish.parentRunId -or $existing.activeTestId -ne $finish.activeTestId) { throw 'An existing finish request belongs to another test.' }
} else { Write-ReviewJson $finishPath $finish }
Write-Information 'Finish requested; waiting for save, artifact finalization, and framework shutdown.' -InformationAction Continue
$deadline = [DateTimeOffset]::UtcNow.AddSeconds($WaitSeconds)
while ([DateTimeOffset]::UtcNow -lt $deadline) {
    $current = Read-ReviewSession $parent.path
    if ($current -and $current.activeTestId -eq $session.activeTestId -and $current.state -eq 'failed') {
        $current | ConvertTo-Json -Depth 100
        exit 1
    }
    if ($current -and $current.activeTestId -eq $session.activeTestId -and $current.state -eq 'stopped') {
        $launchStatusPath = Join-Path $parent.path 'launch-status.json'
        if (Test-Path -LiteralPath $launchStatusPath) {
            $launchStatus = Read-ReviewJson $launchStatusPath
            if ($launchStatus.status -eq 'failed') {
                $launchStatus | ConvertTo-Json -Depth 100
                exit 1
            }
        }
        $finalManifest = Read-ReviewJson (Join-Path $parent.path 'manifest.json')
        if ((Test-Path -LiteralPath $launchStatusPath) -and $finalManifest['artifactsFinalizedBy'] -eq 'gradle_finalizer_after_jvm_exit') {
            $launchStatus = Read-ReviewJson $launchStatusPath
            $current | ConvertTo-Json -Depth 100
            if ($launchStatus.status -eq 'success') { exit 0 } else { exit 1 }
        }
    } elseif (-not (Test-ReviewOwner $session)) { throw 'The owning test process exited before recording orderly shutdown; inspect retained logs.' }
    Start-Sleep -Milliseconds 200
}
throw 'Finish deadline expired; the request remains published and this command did not terminate the owning process.'
