#requires -Version 7.0
# Retain a closed bundle with verified hashes. Invoked by cli.py export.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $RunDirectory
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')
$projectRoot = Get-VisualTestProjectRoot
$pathComparison = if ($IsWindows) {
    [StringComparison]::OrdinalIgnoreCase
} else {
    [StringComparison]::Ordinal
}

function Assert-PlainPath([string] $Path) {
    $cursor = [IO.Path]::GetFullPath($Path)
    while ($cursor) {
        # Native attribute reads avoid PowerShell provider overhead for every
        # ancestor of every cached tile. Only absent paths may be skipped;
        # access errors still fail, and dangling links retain their attributes.
        $attributes = $null
        try {
            $attributes = [IO.File]::GetAttributes($cursor)
        } catch [IO.FileNotFoundException] {
        } catch [IO.DirectoryNotFoundException] {
        }
        if ($null -ne $attributes -and ($attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Evidence paths cannot contain links, junctions or reparse points: $cursor"
        }
        $parent = [IO.Path]::GetDirectoryName($cursor)
        if ($parent -eq $cursor) {
            break
        }
        $cursor = $parent
    }
}

function Get-SharedSha256([string] $Path) {
    Assert-PlainPath $Path
    $share = [IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete
    $stream = [IO.File]::Open($Path, [IO.FileMode]::Open, [IO.FileAccess]::Read, $share)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant()
    } finally {
        $algorithm.Dispose()
        $stream.Dispose()
    }
}

function Get-PlainFiles([string] $Directory, [Collections.Generic.List[string]] $Directories) {
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($Directory)
    $found = [Collections.Generic.List[string]]::new()
    while ($pending.Count) {
        $current = $pending.Pop()
        Assert-PlainPath $current
        if ($null -ne $Directories) {
            $Directories.Add($current)
        }
        foreach ($entry in [IO.Directory]::EnumerateFileSystemEntries($current)) {
            $attributes = [IO.File]::GetAttributes($entry)
            if ($attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Evidence contains a link or reparse point: $entry"
            }
            if ($attributes -band [IO.FileAttributes]::Directory) {
                $pending.Push($entry)
            } else {
                $found.Add($entry)
            }
        }
    }
    return $found.ToArray() | Sort-Object
}

function Write-Retention([string] $Directory, $Record) {
    Assert-PlainPath $Directory
    $path = Join-Path $Directory 'retention.json'
    $temporary = Join-Path $Directory ".retention-$([guid]::NewGuid().ToString('N')).partial"
    Write-ReviewJson $temporary $Record
    [IO.File]::Move($temporary, $path, $true)
}

$retention = $null
$ownedDestination = $null
try {
    # Check the supplied spelling before provider resolution can hide a linked ancestor.
    Assert-PlainPath ([IO.Path]::GetFullPath($RunDirectory))
    $source = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $RunDirectory).Path)
    $runsRoot = [IO.Path]::GetFullPath((Join-Path $projectRoot 'build/visual-tests'))
    if (-not [IO.Path]::GetDirectoryName($source).Equals($runsRoot, $pathComparison) -or
        -not [IO.Directory]::Exists($source)) {
        throw 'RunDirectory must be one direct run directory under this repository build/visual-tests/.'
    }
    Assert-PlainPath $source
    $runId = [IO.Path]::GetFileName($source)
    Assert-ReviewId $runId 'Run ID'
    $destinationRoot = [IO.Path]::GetFullPath((Join-Path $projectRoot 'documentation/visualtest/evidence/runs'))
    $destination = Join-Path $destinationRoot $runId
    Assert-PlainPath $destinationRoot
    if (Test-Path -LiteralPath $destination) {
        throw "Evidence destination already exists; export never merges or overwrites it: $destination"
    }
    $directories = [Collections.Generic.List[string]]::new()
    $files = @(Get-PlainFiles $source $directories)
    if (Test-Path -LiteralPath (Join-Path $source 'retention.json')) {
        throw 'The source already contains the reserved export retention.json filename.'
    }

    $launcher = Read-ReviewJson (Join-Path $source 'launch-status.json')
    if ($launcher['run_id'] -ne $runId -or
        $launcher['status'] -notin @('success', 'failed') -or
        -not $launcher['finished_at']) {
        throw 'The owning launcher has not published a matching final launch-status.json.'
    }
    $manifestPath = Join-Path $source 'manifest.json'
    if (Test-Path -LiteralPath $manifestPath) {
        $manifest = Read-ReviewJson $manifestPath
        Assert-ReviewId $manifest['runId'] 'Manifest run ID'
        $result = Read-ReviewJson (Join-Path $source 'results.json')
        if ($manifest['runId'] -ne $runId -or
            $result['runId'] -ne $runId -or
            $manifest['status'] -ne $result['status'] -or
            $manifest['status'] -notin @('passed', 'failed') -or

            $result['status'] -notin @('passed', 'failed') -or -not $manifest['finishedAt']) {
            throw 'The region run is not terminal or its identities do not match.'
        }
        if ($manifest['artifactsFinalizedBy'] -ne 'gradle_finalizer_after_jvm_exit' -and
            -not $launcher['evidence_finalization_failure'] -and -not $manifest['finalizationFailure']) {
            throw 'The launcher has not finished finalizing the region artifact inventory.'
        }
        $runStatus = $result['status']
    } else {
        $manifest = Read-ReviewJson (Join-Path $source 'foundation.json')
        if ($manifest['run_id'] -ne $runId -or
            $manifest['status'] -notin @('complete', 'failed') -or
            -not $manifest['finished_at']) {
            throw 'The foundation run is not terminal or its identity does not match.'
        }
        $runStatus = $manifest['status']
    }
    $session = Read-ReviewSession $source
    if ($session) {
        if ($session['parentRunId'] -ne $runId -or
            $session['state'] -notin @('stopped', 'failed') -or
            (Test-ReviewOwner $session)) {
            throw 'The live review is active, finishing, or still has a live owning process. Finish the review and await launcher finalization first.'
        }
    }

    $inventory = [Collections.Generic.List[object]]::new()
    $byPath = @{
    }
    foreach ($file in $files) {
        $relative = [IO.Path]::GetRelativePath($source, $file).Replace('\', '/')
        $item = [ordered]@{
            path = $relative
            bytes = [IO.FileInfo]::new($file).Length
            sha256 = Get-SharedSha256 $file
            copied = $false
        }
        $inventory.Add($item)
        $byPath[$relative] = $item
    }
    # Validate existing producer fingerprints without declaring missing failed-stage outputs successful.
    foreach ($artifact in $manifest['artifacts']) {
        if ($artifact['path'] -and $artifact['sha256']) {
            $known = $byPath[[string] $artifact['path']]
            if (-not $known -or
                $known.sha256 -ne $artifact['sha256']) {
                throw "Producer artifact hash mismatch: $($artifact['path'])"
            }
        }
    }
    Assert-PlainPath $destinationRoot
    [IO.Directory]::CreateDirectory($destinationRoot) | Out-Null
    if (Test-Path -LiteralPath $destination) {
        throw "Evidence destination already exists; export never merges or overwrites it: $destination"
    }
    $staging = Join-Path $destinationRoot ".$runId.$([guid]::NewGuid().ToString('N')).partial"
    Assert-PlainPath $staging
    [IO.Directory]::CreateDirectory($staging) | Out-Null
    $ownedDestination = $staging
    $retention = [ordered]@{
        schemaVersion = 1
        runId = $runId
        status = 'copying'
        runStatus = $runStatus
        launcherStatus = $launcher['status']
        pipelinePassed = ($launcher['status'] -eq 'success' -and $runStatus -in @('passed', 'complete'))
        source = [IO.Path]::GetRelativePath($projectRoot, $source).Replace('\', '/')
        destination = [IO.Path]::GetRelativePath($projectRoot, $destination).Replace('\', '/')
        startedAt = [DateTimeOffset]::UtcNow.ToString('o')
        files = $inventory
        directories = @($directories | ForEach-Object {
                [IO.Path]::GetRelativePath($source, $_).Replace('\', '/')
            } | Sort-Object)
        policy = 'Exact full bundle, including runtime/save/cache. Export completion is byte retention, not run acceptance or successful-save proof. retention.json excludes its own hash. Original provenance paths are unchanged.'
    }
    foreach ($directory in $retention.directories) {
        $targetDirectory = Join-Path $staging $directory
        Assert-PlainPath $targetDirectory
        [IO.Directory]::CreateDirectory($targetDirectory) | Out-Null
    }
    foreach ($item in $inventory) {
        $original = Join-Path $source $item.path
        $copy = Join-Path $staging $item.path
        Assert-PlainPath $original
        Assert-PlainPath ([IO.Path]::GetDirectoryName($copy))
        [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy)) | Out-Null
        $input = [IO.File]::Open($original, [IO.FileMode]::Open, [IO.FileAccess]::Read, ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
        try {
            $output = [IO.File]::Open($copy, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
            try {
                $input.CopyTo($output)
                $output.Flush($true)
            } finally {
                $output.Dispose()
            }
        } finally {
            $input.Dispose()
        }
        if ((Get-SharedSha256 $copy) -ne $item.sha256 -or
            [IO.FileInfo]::new($copy).Length -ne $item.bytes) {
            throw "Destination hash/size mismatch: $($item.path)"
        }
        $item.copied = $true
    }
    $afterDirectories = [Collections.Generic.List[string]]::new()
    $after = @(Get-PlainFiles $source $afterDirectories)
    if ($after.Count -ne $files.Count -or
        (Compare-Object $files $after)) {
        throw 'Source file set changed during export.'
    }
    if ($afterDirectories.Count -ne $directories.Count -or
        (Compare-Object $directories.ToArray() $afterDirectories.ToArray())) {
        throw 'Source directory set changed during export.'
    }
    foreach ($item in $inventory) {
        if ((Get-SharedSha256 (Join-Path $source $item.path)) -ne $item.sha256) {
            throw "Source changed during export: $($item.path)"
        }
    }
    Assert-PlainPath $destinationRoot
    Assert-PlainPath $staging
    if (-not [IO.Path]::GetDirectoryName($staging).Equals($destinationRoot, $pathComparison) -or
        -not [IO.Path]::GetDirectoryName($destination).Equals($destinationRoot, $pathComparison)) {
        throw 'Export paths escaped their fixed evidence directory.'
    }
    $retention.status = 'verified-staging'
    Write-Retention $staging $retention
    [IO.Directory]::Move($staging, $destination)
    $ownedDestination = $destination
    $retention.status = 'complete'
    $retention['completedAt'] = [DateTimeOffset]::UtcNow.ToString('o')
    Write-Retention $destination $retention
    [ordered]@{
        status = 'complete'
        runId = $runId
        runStatus = $runStatus
        launcherStatus = $launcher['status']
        pipelinePassed = $retention.pipelinePassed
        files = $inventory.Count
        destination = $destination
    } | ConvertTo-Json
    exit 0
} catch {
    $failure = $_.Exception.Message
    if ($retention -and $ownedDestination -and [IO.Directory]::Exists($ownedDestination)) {
        $retention.status = 'partial'
        $retention['failedAt'] = [DateTimeOffset]::UtcNow.ToString('o')
        $retention['failure'] = $failure
        try {
            Write-Retention $ownedDestination $retention
        } catch {
            Write-Warning "Could not publish partial retention record: $($_.Exception.Message)"
        }
        Write-Warning "Partial evidence preserved at $ownedDestination"
    }
    Write-Error $failure -ErrorAction Continue
    exit 1
}
