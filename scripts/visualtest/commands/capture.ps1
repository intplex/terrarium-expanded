#requires -Version 7.0
# Submit and verify a screenshot in the active GameTest. Invoked by cli.py capture.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $RunDirectory,
    [Parameter(Mandatory)]
    [string] $Request,
    [ValidateRange(1, 3600)]
    [int] $WaitSeconds = 300,
    [ValidateSet('normal', 'debug')]
    [string] $OutputLevel = $(if ($env:VISUALTEST_OUTPUT_LEVEL -eq 'debug') { 'debug' } else { 'normal' })
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')
$reviewRun = Resolve-ReviewRun $RunDirectory
$payload = Read-ReviewJson (Resolve-Path -LiteralPath $Request).Path
Assert-ReviewId $payload['requestId'] 'requestId'
Assert-ReviewId $payload['captureId'] 'captureId'
$payload.captureSessionId = $payload.requestId
$session = Read-ReviewSession $reviewRun.path
if (-not $payload.ContainsKey('activeTestId')) {
    $payload.activeTestId = if ($session) {
        $session['activeTestId']
    } else {
        $null
    }
}

$sessions = Join-Path $reviewRun.path 'capture-sessions'
[IO.Directory]::CreateDirectory($sessions) | Out-Null
if ((Get-Item -LiteralPath $sessions -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
    throw 'The capture-sessions directory must remain inside its owning run; links and junctions are unsupported.'
}
$sessionPath = Join-Path $sessions $payload.captureSessionId
try {
    New-Item -ItemType Directory -Path $sessionPath -ErrorAction Stop | Out-Null
} catch {
    # A repeated ID cannot overwrite the first request or its evidence.
    $rejection = New-ReviewFailure $payload 'duplicate-request' 'The request ID already owns a capture session.' 'failed'
    $rejections = Join-Path $reviewRun.path 'capture-rejections'
    [IO.Directory]::CreateDirectory($rejections) | Out-Null
    $rejectionPath = Join-Path $rejections "$($payload.requestId)-$([guid]::NewGuid().ToString('N')).json"
    Write-ReviewJson $rejectionPath $rejection
    Write-ReviewCommandResult $rejection $rejectionPath $OutputLevel
    exit 1
}
$receiptPath = Join-Path $sessionPath 'receipt.json'
$failure = Get-ReviewSessionFailure $session $reviewRun.manifest.runId
if ($payload['schemaVersion'] -ne 1) {
    $failure = 'unsupported-request-schema'
}
if ($payload['parentRunId'] -ne $reviewRun.manifest.runId) {
    $failure = 'wrong-parent'
}
if ($session -and $payload.activeTestId -ne $session.activeTestId) {
    $failure = 'stale-active-test'
}
if ($failure) {
    Write-ReviewJson (Join-Path $sessionPath 'request.json') $payload
    $receipt = New-ReviewFailure $payload $failure 'The requested live parent test is unavailable or does not match.'
    Write-ReviewJson (Join-Path $sessionPath 'manifest.json') @{
        schemaVersion = 1
        parentRunId = $payload['parentRunId']
        captureSessionId = $payload.captureSessionId
        requestId = $payload.requestId
        captureId = $payload.captureId
        activeTestId = $payload.activeTestId
        status = $receipt.status
        reasonCode = $receipt.reasonCode
        source = 'runner-preflight'
        capturePerformed = $false
        parentManifest = '../../manifest.json'
        finishedAt = $receipt.completedAt
    }
    Write-ReviewJson $receiptPath $receipt
    Write-ReviewCommandResult $receipt $receiptPath $OutputLevel
    exit 1
}

# The owning GameTest is authoritative for validation. It publishes an accepted
# receipt before touching camera state, then replaces it with a terminal result.
Write-ReviewJson (Join-Path $sessionPath 'request.json') $payload
Write-Information "Submitted $($payload.requestId); waiting for acceptance and a terminal receipt." -InformationAction Continue
$deadline = [DateTimeOffset]::UtcNow.AddSeconds($WaitSeconds)
$accepted = $false
while ([DateTimeOffset]::UtcNow -lt $deadline) {
    if (Test-Path -LiteralPath $receiptPath -PathType Leaf) {
        $receipt = Read-ReviewJson $receiptPath
        if ($receipt['schemaVersion'] -ne 1 -or
            $receipt['requestId'] -ne $payload.requestId -or
            $receipt['parentRunId'] -ne $payload.parentRunId -or
            $receipt['captureSessionId'] -ne $payload.captureSessionId -or
            $receipt['activeTestId'] -ne $payload.activeTestId -or
            $receipt['captureId'] -ne $payload.captureId) {
            throw 'Capture receipt identity differs from the submitted request.'
        }
        if ($receipt['reasonCode'] -eq 'accepted' -and -not $accepted) {
            Write-Information "Accepted $($payload.requestId); capture has not completed." -InformationAction Continue
            $accepted = $true
        }
        if ($receipt['terminal'] -eq $true) {
            if ($receipt.status -eq 'passed') {
                $evidenceFailure = Test-ReviewCaptureEvidence $reviewRun.path $sessionPath $payload $receipt
                if ($evidenceFailure) {
                    $result = New-ReviewFailure $payload 'completed-evidence-invalid' $evidenceFailure 'incomplete'
                    Write-ReviewJson (Join-Path $sessionPath 'command-result.json') $result
                    Write-ReviewCommandResult $result (Join-Path $sessionPath 'command-result.json') $OutputLevel
                    exit 1
                }
            }
            Write-ReviewCommandResult $receipt $receiptPath $OutputLevel
            if ($receipt.status -eq 'passed') {
                exit 0
            } else {
                exit 1
            }
        }
    }
    $current = Read-ReviewSession $reviewRun.path
    if ((Get-ReviewSessionFailure $current $reviewRun.manifest.runId) -or
        $current.activeTestId -ne $payload.activeTestId) {
        $result = New-ReviewFailure $payload 'session-stopped' 'The owning test stopped before publishing a terminal capture receipt.' 'incomplete'
        if (-not (Test-Path -LiteralPath $receiptPath)) {
            # A request can be published just after the owner's shutdown scan.
            # Atomically fill that unaccepted request's receipt without replacing
            # a receipt that the GameTest published in the meantime.
            $result.status = 'unsupported'
            try {
                Write-ReviewJson $receiptPath $result
            } catch [IO.IOException] {
                if (-not (Test-Path -LiteralPath $receiptPath)) {
                    throw
                }
            }
        }
        # Never replace an accepted receipt that belongs to the GameTest.
        Write-ReviewJson (Join-Path $sessionPath 'command-result.json') $result
        Write-ReviewCommandResult $result (Join-Path $sessionPath 'command-result.json') $OutputLevel
        exit 1
    }
    Start-Sleep -Milliseconds 200
}
$result = New-ReviewFailure $payload 'request-timeout' 'The operation deadline expired; a pending request can still complete in the active test.' 'incomplete'
Write-ReviewJson (Join-Path $sessionPath 'command-result.json') $result
Write-ReviewCommandResult $result (Join-Path $sessionPath 'command-result.json') $OutputLevel
exit 1
