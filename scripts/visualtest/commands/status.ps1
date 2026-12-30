#requires -Version 7.0
# Inspect recorded run/session state without starting or controlling Minecraft.
# Invoked by cli.py status --run. Exit zero means inspection, not run acceptance.
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string] $RunDirectory
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../runtime/session.ps1')

$reviewRun = Resolve-ReviewRun $RunDirectory
$manifest = $reviewRun.manifest
$runId = $manifest['runId']

function Read-OptionalRunRecord([string] $Name) {
    $path = Join-Path $reviewRun.path $Name
    if (Test-Path -LiteralPath $path -PathType Leaf) {
        return Read-ReviewJson $path
    }
    return @{}
}

$results = Read-OptionalRunRecord 'results.json'
$launcher = Read-OptionalRunRecord 'launch-status.json'
$session = Read-ReviewSession $reviewRun.path

if ($results.Count -and $results['runId'] -ne $runId) {
    throw 'The result identity differs from the run manifest.'
}
if ($launcher.Count -and $launcher['run_id'] -ne $runId) {
    throw 'The launcher identity differs from the run manifest.'
}
if ($session -and $session['parentRunId'] -ne $runId) {
    throw 'The review session identity differs from the run manifest.'
}

$sessionStatus = $null
if ($session) {
    $sessionStatus = [ordered]@{
        state = $session['state']
        serverTick = $session['serverTick']
        gameTime = $session['gameTime']
        heartbeatAt = $session['heartbeatAt']
        ownerAlive = Test-ReviewOwner $session
        reasonCode = $session['reasonCode']
    }
}

$components = [System.Collections.Generic.List[object]]::new()
foreach ($stage in $results['stages']) {
    $stageId = [string]$stage['id']
    $explanation = if ($stage['reason']) {
        $stage['reason']
    } elseif ($stage['completionEvidence']) {
        $stage['completionEvidence']
    } else {
        "The $stageId stage recorded $($stage['status'])."
    }
    $components.Add([ordered]@{
        component = $stageId
        status = $stage['status']
        explanation = $explanation
    })
}
foreach ($assertion in $results['assertions']) {
    if ($assertion['status'] -ne 'passed') {
        $explanation = "Check $($assertion['id']) did not pass."
        if ($assertion['expected'] -is [string]) {
            $explanation += " Expected: $($assertion['expected'])."
        }
        if ($assertion['observed'] -is [string]) {
            $explanation += " Observed: $($assertion['observed'])."
        }
        $components.Add([ordered]@{
            component = "assertion:$($assertion['id'])"
            status = $assertion['status']
            explanation = $explanation
        })
    }
}

# These files are separate observations. A live initial result may say passed
# before launcher success exists; keep those facts separate instead of inferring
# a successful completed pipeline or a shared observation tick.
[ordered]@{
    schemaVersion = 1
    runId = $runId
    scenarioId = $manifest['scenarioId']
    runStatus = if ($results.ContainsKey('status')) {
        $results['status']
    } else {
        $manifest['status']
    }
    phase = if ($results.ContainsKey('phase')) {
        $results['phase']
    } elseif ($results.ContainsKey('stage')) {
        $results['stage']
    } else {
        $manifest['phase']
    }
    launcherStatus = $launcher['status']
    reviewSession = $sessionStatus
    components = @($components.ToArray())
} | ConvertTo-Json -Depth 5
