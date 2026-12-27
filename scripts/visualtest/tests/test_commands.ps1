#requires -Version 7.0
# Synthetic file-protocol checks; does not launch Minecraft.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')
$testRoot = Join-Path (Get-VisualTestProjectRoot) "build/visual-test-config/command-tests/$([guid]::NewGuid().ToString('N'))"
[IO.Directory]::CreateDirectory($testRoot) | Out-Null
$pwshPath = (Get-Command pwsh).Source
$captureScript = Join-Path $PSScriptRoot '../commands/capture.ps1'
$checks = 0

function Assert-Check([bool] $Condition, [string] $Message) {
    if (-not $Condition) {
        throw $Message
    }
    $script:checks++
}
function New-Fixture([string] $Name, [string] $State = 'ready') {
    $directory = Join-Path $testRoot $Name
    [IO.Directory]::CreateDirectory($directory) | Out-Null
    Write-ReviewJson (Join-Path $directory 'manifest.json') @{
        schemaVersion = 1
        runId = 'parent-run'
    }
    Write-ReviewJson (Join-Path $directory 'review-session.json') @{
        schemaVersion = 1
        parentRunId = 'parent-run'
        activeTestId = 'active-test'
        state = $State
        processId = $PID
        processStartInstant = (Get-Process -Id $PID).StartTime.ToUniversalTime().ToString('o')
    }
    $request = Join-Path $directory 'input.json'
    Write-ReviewJson $request @{
        schemaVersion = 1
        requestId = 'test-request'
        parentRunId = 'parent-run'
        captureId = 'test-image'
        dimension = 'minecraft:overworld'
        position = @{
            x = 0
            y = 100
            z = 0
        }
        yaw = 0
        pitch = 65
        width = 640
        height = 480
        reason = 'Command protocol test'
    }
    return @{
        path = $directory
        request = $request
    }
}
function Invoke-Capture($Fixture, [int] $WaitSeconds = 1) {
    $output = & $pwshPath -NoProfile -File $captureScript -RunDirectory $Fixture.path -Request $Fixture.request -WaitSeconds $WaitSeconds 2>&1
    return @{
        code = $LASTEXITCODE
        output = ($output -join "`n")
    }
}

$stopped = New-Fixture 'stopped' 'stopped'
$result = Invoke-Capture $stopped
$receiptPath = Join-Path $stopped.path 'capture-sessions/test-request/receipt.json'
$receipt = Read-ReviewJson $receiptPath
Assert-Check ($result.code -eq 1 -and
    $receipt.reasonCode -eq 'session-stopped' -and
    $receipt.terminal) 'Stopped session must retain an unsuccessful terminal receipt.'
$firstHash = (Get-FileHash -LiteralPath $receiptPath).Hash
$result = Invoke-Capture $stopped
Assert-Check ($result.code -eq 1 -and
    (Get-FileHash -LiteralPath $receiptPath).Hash -eq $firstHash) 'Duplicate request changed original evidence.'
$rejections = @(Get-ChildItem -LiteralPath (Join-Path $stopped.path 'capture-rejections') -File)
Assert-Check ($rejections.Count -eq 1 -and
    (Read-ReviewJson $rejections[0].FullName).reasonCode -eq 'duplicate-request') 'Duplicate request must retain a separate rejection.'

$wrong = New-Fixture 'wrong-parent'
$payload = Read-ReviewJson $wrong.request
$payload.parentRunId = 'different-parent'
[IO.File]::Delete($wrong.request)
Write-ReviewJson $wrong.request $payload
$result = Invoke-Capture $wrong
$receipt = Read-ReviewJson (Join-Path $wrong.path 'capture-sessions/test-request/receipt.json')
Assert-Check ($result.code -eq 1 -and $receipt.reasonCode -eq 'wrong-parent') 'Wrong parent must fail explicitly.'

$stale = New-Fixture 'stale-test'
$payload = Read-ReviewJson $stale.request
$payload.activeTestId = 'older-test'
[IO.File]::Delete($stale.request)
Write-ReviewJson $stale.request $payload
$result = Invoke-Capture $stale
$receipt = Read-ReviewJson (Join-Path $stale.path 'capture-sessions/test-request/receipt.json')
Assert-Check ($result.code -eq 1 -and
    $receipt.reasonCode -eq 'stale-active-test') 'Stale active test identity must fail explicitly.'

$absent = New-Fixture 'absent-owner'
$sessionPath = Join-Path $absent.path 'review-session.json'
$session = Read-ReviewJson $sessionPath
$session.processId = -1
[IO.File]::Delete($sessionPath)
Write-ReviewJson $sessionPath $session
$result = Invoke-Capture $absent
$receipt = Read-ReviewJson (Join-Path $absent.path 'capture-sessions/test-request/receipt.json')
Assert-Check ($result.code -eq 1 -and
    $receipt.reasonCode -eq 'session-stopped') 'Missing owning process must refuse capture.'

$timeout = New-Fixture 'timeout'
$result = Invoke-Capture $timeout
$sessionPath = Join-Path $timeout.path 'capture-sessions/test-request'
$command = Read-ReviewJson (Join-Path $sessionPath 'command-result.json')
Assert-Check ($result.code -eq 1 -and
    $command.reasonCode -eq 'request-timeout') 'Pending live request must time out with a nonzero command result.'
Assert-Check ((Test-Path -LiteralPath (Join-Path $sessionPath 'request.json')) -and
    -not (Test-Path -LiteralPath (Join-Path $sessionPath 'receipt.json'))) 'A command deadline must preserve the pending request without fabricating a GameTest receipt.'

$acceptedFixture = New-Fixture 'accepted-is-not-complete'
$worker = Start-Job -ArgumentList (Join-Path $PSScriptRoot '../runtime/session.ps1'), $acceptedFixture.path -ScriptBlock {
    param($Helper, $RunPath)
    . $Helper
    $requestPath = Join-Path $RunPath 'capture-sessions/test-request/request.json'
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds(20)
    while (-not (Test-Path -LiteralPath $requestPath)) {
        if ([DateTimeOffset]::UtcNow -gt $deadline) {
            throw 'Command never published its request.'
        }
        Start-Sleep -Milliseconds 50
    }
    $request = Read-ReviewJson $requestPath
    Write-ReviewJson (Join-Path (Split-Path -Parent $requestPath) 'receipt.json') @{
        schemaVersion = 1
        parentRunId = $request.parentRunId
        requestId = $request.requestId
        captureSessionId = $request.captureSessionId
        activeTestId = $request.activeTestId
        captureId = $request.captureId
        status = 'incomplete'
        reasonCode = 'accepted'
        terminal = $false
    }
}
try {
    $result = Invoke-Capture $acceptedFixture 5
    $acceptedReceipt = Read-ReviewJson (Join-Path $acceptedFixture.path 'capture-sessions/test-request/receipt.json')
    $commandResult = Read-ReviewJson (Join-Path $acceptedFixture.path 'capture-sessions/test-request/command-result.json')
    Assert-Check ($result.code -eq 1 -and
        $result.output.Contains('Accepted test-request') -and
        -not $acceptedReceipt.terminal -and
        $commandResult.reasonCode -eq 'request-timeout') 'Acceptance must never be reported as capture completion or overwrite the owning receipt.'
} finally {
    $worker | Wait-Job | Receive-Job
    $worker | Remove-Job
}

$closingFixture = New-Fixture 'stop-after-publication'
$worker = Start-Job -ArgumentList (Join-Path $PSScriptRoot '../runtime/session.ps1'), $closingFixture.path -ScriptBlock {
    param($Helper, $RunPath)
    . $Helper
    $requestPath = Join-Path $RunPath 'capture-sessions/test-request/request.json'
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds(20)
    while (-not (Test-Path -LiteralPath $requestPath)) {
        if ([DateTimeOffset]::UtcNow -gt $deadline) {
            throw 'Command never published its request.'
        }
        Start-Sleep -Milliseconds 50
    }
    $statePath = Join-Path $RunPath 'review-session.json'
    $state = Read-ReviewJson $statePath
    $state.state = 'stopped'
    Write-ReviewJson "$statePath.update" $state
    [IO.File]::Move("$statePath.update", $statePath, $true)
}
try {
    $result = Invoke-Capture $closingFixture 5
    $lateReceipt = Read-ReviewJson (Join-Path $closingFixture.path 'capture-sessions/test-request/receipt.json')
    Assert-Check ($result.code -eq 1 -and
        $lateReceipt.terminal -and
        $lateReceipt.status -eq 'unsupported' -and
        $lateReceipt.reasonCode -eq 'session-stopped') 'A request published during shutdown must receive a terminal unsuccessful receipt.'
} finally {
    $worker | Wait-Job | Receive-Job
    $worker | Remove-Job
}

$pngDirectory = Join-Path $testRoot 'png-header-unit-fixture'
[IO.Directory]::CreateDirectory($pngDirectory) | Out-Null
$pngPath = Join-Path $pngDirectory 'unit-image.png'
[IO.File]::WriteAllBytes($pngPath, [Convert]::FromBase64String('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jfWQAAAAASUVORK5CYII='))
$pngRequest = @{
    captureId = 'unit-image'
    width = 1
    height = 1
}
$pngReceipt = @{
    imageWriteComplete = $true
    width = 1
    height = 1
    imagePath = 'unit-image.png'
    sha256 = (Get-FileHash -LiteralPath $pngPath -Algorithm SHA256).Hash
}
Assert-Check (-not (Test-ReviewCaptureEvidence $pngDirectory $pngDirectory $pngRequest $pngReceipt)) 'Matching PNG unit fixture was rejected.'
$pngReceipt.sha256 = 'incorrect'
Assert-Check ([bool] (Test-ReviewCaptureEvidence $pngDirectory $pngDirectory $pngRequest $pngReceipt)) 'Changed image hash must be rejected.'
$pngReceipt.sha256 = (Get-FileHash -LiteralPath $pngPath -Algorithm SHA256).Hash
$pngReceipt.imagePath = '../outside.png'
Assert-Check ([bool] (Test-ReviewCaptureEvidence $pngDirectory $pngDirectory $pngRequest $pngReceipt)) 'Image outside its owning session must be rejected.'

$largeReceipt = @{
    status = 'passed'
    reasonCode = 'capture-complete'
    imagePath = 'capture-sessions/test-request/test-image.png'
    actual = @{ position = @{ x = 1; y = 80; z = 2 }; yaw = 180; pitch = 25; width = 640; height = 480 }
    usefulness = @{ status = 'needs-review'; explanation = 'Terrain target is partly obstructed.' }
    provenanceChanges = @{ chunks = @(1..1000 | ForEach-Object { @{ id = $_; detail = 'Retained full diagnostic data' } }) }
}
$normalOutput = (Write-ReviewCommandResult $largeReceipt 'receipt.json' 'normal') -join "`n"
$normalSummary = $normalOutput | ConvertFrom-Json -AsHashtable
Assert-Check ($normalOutput.Length -lt 2000 -and
    -not $normalOutput.Contains('provenanceChanges') -and
    $normalSummary.status -eq 'passed' -and
    $normalSummary.record -eq 'receipt.json' -and
    $normalSummary.actual.position.y -eq 80) 'Normal capture output must stay concise and retain result, pose and evidence location.'
Assert-Check ($normalSummary.usefulness.status -eq 'needs-review' -and
    $normalSummary.usefulness.explanation -match 'obstructed') 'Normal output must keep visibility warnings.'
$debugOutput = (Write-ReviewCommandResult $largeReceipt 'receipt.json' 'debug') -join "`n"
Assert-Check ($debugOutput.Contains('provenanceChanges') -and
    ($debugOutput | ConvertFrom-Json -AsHashtable).provenanceChanges.chunks.Count -eq 1000) 'Debug output must preserve complete diagnostic details.'
$largeReceipt.status = 'failed'
$largeReceipt.reason = 'Renderer crashed before writing the image.'
$failureSummary = (Write-ReviewCommandResult $largeReceipt 'receipt.json' 'normal') | ConvertFrom-Json -AsHashtable
Assert-Check ($failureSummary.status -eq 'failed' -and
    $failureSummary.reason -match 'Renderer crashed') 'Normal output must keep failures and their explanation.'

$finishFailure = New-Fixture 'failed-finalizer'
$worker = Start-Job -ArgumentList (Join-Path $PSScriptRoot '../runtime/session.ps1'), $finishFailure.path -ScriptBlock {
    param($Helper, $RunPath)
    . $Helper
    $deadline = [DateTimeOffset]::UtcNow.AddSeconds(20)
    while (-not (Test-Path -LiteralPath (Join-Path $RunPath 'review-finish.json'))) {
        if ([DateTimeOffset]::UtcNow -gt $deadline) {
            throw 'Finish request was never published.'
        }
        Start-Sleep -Milliseconds 50
    }
    $path = Join-Path $RunPath 'review-session.json'
    $state = Read-ReviewJson $path
    $state.state = 'stopped'
    Write-ReviewJson "$path.update" $state
    [IO.File]::Move("$path.update", $path, $true)
    Write-ReviewJson (Join-Path $RunPath 'launch-status.json') @{
        status = 'failed'
        evidence_finalization_failure = 'Explicit fixture failure'
    }
}
try {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    $output = & $pwshPath -NoProfile -File (Join-Path $PSScriptRoot '../commands/finish.ps1') -RunDirectory $finishFailure.path -WaitSeconds 15 2>&1
    Assert-Check ($LASTEXITCODE -eq 1 -and
        $clock.Elapsed.TotalSeconds -lt 10) 'Failed finalization must return nonzero without waiting for a nonexistent final inventory.'
} finally {
    $worker | Wait-Job | Receive-Job
    $worker | Remove-Job
}

Write-ReviewJson (Join-Path $testRoot 'results.json') @{
    status = 'passed'
    checks = $checks
    note = 'File-command negative paths only; no Minecraft or image evidence is fabricated.'
}
Write-Output "$checks command checks passed. Fixtures: $testRoot"
