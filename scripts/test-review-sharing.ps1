#requires -Version 7.0
[CmdletBinding()]
param([Parameter(Mandatory)] [string] $RunDirectory)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'review-session-common.ps1')
$parent = Resolve-ReviewRun $RunDirectory
$before = Read-ReviewSession $parent.path
if ((Get-ReviewSessionFailure $before $parent.manifest.runId) -or $before.state -ne 'ready') { throw 'An idle ready review is required.' }
# Emulate a Windows reader without delete sharing, as ordinary editors can do.
$stream = [IO.File]::Open((Join-Path $parent.path 'review-session.json'), [IO.FileMode]::Open,
    [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
try { Start-Sleep -Milliseconds 1250 } finally { $stream.Dispose() }
$deadline = [DateTimeOffset]::UtcNow.AddSeconds(10)
do {
    $after = Read-ReviewSession $parent.path
    if ($after.state -eq 'failed') { throw 'Publication contention stopped the review; inspect retained evidence.' }
    if ($after.state -eq 'ready' -and $after.serverTick -gt ($before.serverTick + 20) -and
        $after['atomicPublicationRetries'] -gt $before['atomicPublicationRetries']) {
        $result = @{ schemaVersion = 1; parentRunId = $parent.manifest.runId; passed = $true
            heldReaderMilliseconds = 1250; beforeTick = $before.serverTick; afterTick = $after.serverTick
            beforeRetries = $before['atomicPublicationRetries']; afterRetries = $after['atomicPublicationRetries'] }
        $path = Join-Path $parent.path ('sharing-check-' + [guid]::NewGuid().ToString('N') + '.json')
        Write-ReviewJson $path $result
        $result | ConvertTo-Json
        exit 0
    }
    Start-Sleep -Milliseconds 100
} while ([DateTimeOffset]::UtcNow -lt $deadline)
throw 'The review did not continue its heartbeat after the reader released the file.'
