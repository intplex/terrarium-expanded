# Shared local file protocol; never starts, reopens, or terminates Minecraft.
Set-StrictMode -Version Latest

$script:VisualTestProjectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../..'))

function Get-VisualTestProjectRoot {
    return $script:VisualTestProjectRoot
}

function Write-ReviewCommandResult($Record, [string] $EvidencePath, [string] $OutputLevel = 'normal') {
    if ($OutputLevel -eq 'debug') {
        $Record | ConvertTo-Json -Depth 100
        return
    }
    $summary = [ordered]@{}
    foreach ($key in @('status', 'state', 'parentRunId', 'requestId', 'captureId', 'reasonCode', 'reason', 'failureCategory', 'evidence_finalization_failure', 'imagePath', 'saveCompleted')) {
        if ($null -ne $Record[$key]) {
            $summary[$key] = $Record[$key]
        }
    }
    if ($Record['actual']) {
        $pose = [ordered]@{}
        foreach ($key in @('dimension', 'position', 'yaw', 'pitch', 'width', 'height')) {
            if ($null -ne $Record['actual'][$key]) {
                $pose[$key] = $Record['actual'][$key]
            }
        }
        $summary.actual = $pose
    }
    if ($Record['usefulness']) {
        $summary.usefulness = [ordered]@{
            status = $Record['usefulness']['status']
            explanation = $Record['usefulness']['explanation']
        }
    }
    $summary.record = $EvidencePath
    $summary | ConvertTo-Json -Depth 8
}

function Read-ReviewJson([string] $Path) {
    # Readers must permit atomic replacement while an owning Windows JVM publishes.
    $share = [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
    $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share)
    $reader = [IO.StreamReader]::new($stream, [Text.Encoding]::UTF8, $true)
    try {
        $jsonText = $reader.ReadToEnd()
    } finally {
        $reader.Dispose()
    }
    return $jsonText | ConvertFrom-Json -AsHashtable
}

function Write-ReviewJson([string] $Path, $Value) {
    $temporary = "$Path.$([guid]::NewGuid().ToString('N')).partial"
    $bytes = [Text.UTF8Encoding]::new($false).GetBytes(($Value | ConvertTo-Json -Depth 100) + "`n")
    $stream = [IO.FileStream]::new($temporary, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try {
        $stream.Write($bytes, 0, $bytes.Length)
        $stream.Flush($true)
    } finally {
        $stream.Dispose()
    }
    try {
        [IO.File]::Move($temporary, $Path)
    } finally {
        if ([IO.File]::Exists($temporary)) {
            [IO.File]::Delete($temporary)
        }
    }
}

function Resolve-ReviewRun([string] $RunDirectory) {
    $run = (Resolve-Path -LiteralPath $RunDirectory).Path
    if (-not (Test-Path -LiteralPath $run -PathType Container)) {
        throw 'RunDirectory must be an existing run directory.'
    }
    $manifest = Read-ReviewJson (Join-Path $run 'manifest.json')
    if (-not $manifest['runId']) {
        throw 'Parent manifest has no runId.'
    }
    return @{
        path = $run
        manifest = $manifest
    }
}

function Test-ReviewOwner($Session) {
    if (-not $Session.ContainsKey('processId')) {
        return $false
    }
    try {
        $owner = Get-Process -Id ([int] $Session.processId) -ErrorAction Stop
        if ($Session.ContainsKey('processStartInstant')) {
            # PowerShell 7.5 JSON decoding can convert ISO strings to DateTime.
            # Casting that value to a culture string loses its UTC kind.
            $startToken = $Session.processStartInstant
            $expectedStart = if ($startToken -is [DateTime]) {
                $startToken.ToUniversalTime()
            } elseif ($startToken -is [DateTimeOffset]) {
                $startToken.UtcDateTime
            } else {
                [DateTimeOffset]::Parse([string] $startToken).UtcDateTime
            }
            if ([Math]::Abs(($owner.StartTime.ToUniversalTime() - $expectedStart).TotalSeconds) -gt 2) {
                return $false
            }
        }
        return -not $owner.HasExited
    } catch {
        return $false
    }
}

function Read-ReviewSession([string] $Run) {
    $path = Join-Path $Run 'review-session.json'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        return $null
    }
    return Read-ReviewJson $path
}

function Get-ReviewSessionFailure($Session, [string] $ParentRunId) {
    if (-not $Session) {
        return 'session-stopped'
    }
    if ($Session['schemaVersion'] -ne 1) {
        return 'unsupported-session-schema'
    }
    if ($Session['parentRunId'] -ne $ParentRunId) {
        return 'wrong-parent'
    }
    if ($Session['state'] -in @('stopped', 'failed', 'finishing')) {
        return 'session-stopped'
    }
    if (-not $Session['activeTestId']) {
        return 'unsupported-session-schema'
    }
    if (-not (Test-ReviewOwner $Session)) {
        return 'session-stopped'
    }
    return $null
}

function Assert-ReviewId($Value, [string] $Name) {
    if ($Value -isnot [string] -or
        $Value -cnotmatch '^[a-z0-9][a-z0-9-]{0,79}$' -or
        $Value -cmatch '^(con|prn|aux|nul|com[1-9]|lpt[1-9])$') {
        throw "$Name must match [a-z0-9][a-z0-9-]{0,79}."
    }
}

function New-ReviewFailure($Request, [string] $ReasonCode, [string] $Reason, [string] $Status = 'unsupported') {
    return [ordered]@{
        schemaVersion = 1
        requestId = $Request['requestId']
        parentRunId = $Request['parentRunId']
        captureSessionId = $Request['captureSessionId']
        captureId = $Request['captureId']
        activeTestId = $Request['activeTestId']
        status = $Status
        reasonCode = $ReasonCode
        reason = $Reason
        terminal = $true
        completedAt = [DateTimeOffset]::UtcNow.ToString('o')
        requested = $Request
        failureCategory = 'infrastructure'
    }
}

function Test-ReviewCaptureEvidence([string] $Run, [string] $SessionDirectory, $Request, $Receipt) {
    if ($Receipt['imageWriteComplete'] -ne $true) {
        return 'Successful receipt does not confirm image-write completion.'
    }
    if ($Receipt['width'] -ne $Request.width -or
        $Receipt['height'] -ne $Request.height) {
        return 'Completed image dimensions differ from the request.'
    }
    if (-not $Receipt['imagePath'] -or
        -not $Receipt['sha256']) {
        return 'Successful receipt lacks image path or hash.'
    }
    $expectedPath = [IO.Path]::GetFullPath((Join-Path $SessionDirectory "$($Request.captureId).png"))
    $imagePath = [IO.Path]::GetFullPath((Join-Path $Run $Receipt.imagePath))
    if ($imagePath -ne $expectedPath -or
        -not (Test-Path -LiteralPath $imagePath -PathType Leaf)) {
        return 'Completed image is absent or outside its owning session.'
    }
    $item = Get-Item -LiteralPath $imagePath -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        return 'Completed image cannot be a link.'
    }
    if ((Get-FileHash -LiteralPath $imagePath -Algorithm SHA256).Hash -ne $Receipt.sha256) {
        return 'Completed image hash differs from its receipt.'
    }
    # Java already decoded this exact hash; check its retained PNG header as well.
    $header = [byte[]]::new(24)
    $stream = [IO.File]::OpenRead($imagePath)
    try {
        $read = $stream.Read($header, 0, $header.Length)
    } finally {
        $stream.Dispose()
    }
    if ($read -ne 24 -or
        [BitConverter]::ToString($header, 0, 8) -ne '89-50-4E-47-0D-0A-1A-0A') {
        return 'Completed file has no PNG signature/header.'
    }
    $pngWidth = [Net.IPAddress]::NetworkToHostOrder([BitConverter]::ToInt32($header, 16))
    $pngHeight = [Net.IPAddress]::NetworkToHostOrder([BitConverter]::ToInt32($header, 20))
    if ($pngWidth -ne $Request.width -or
        $pngHeight -ne $Request.height) {
        return 'Retained PNG dimensions differ from its receipt.'
    }
    return $null
}
