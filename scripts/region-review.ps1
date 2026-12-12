[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string] $Scenario = 'bundled-defaults',
    [string] $EulaFile = 'build/visual-test-config/eula.txt',
    [string] $JavaHome,
    [string] $GradleUserHome,
    [switch] $Offline,
    [switch] $LiveReview,
    [switch] $FailureProbes
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$scenarioPath = $Scenario
if (-not (Test-Path -LiteralPath $scenarioPath -PathType Leaf)) {
    $scenarioName = if ($Scenario.EndsWith('.json')) { $Scenario } else { "$Scenario.json" }
    $scenarioPath = Join-Path $projectRoot "fabric/src/gametest/resources/scenarios/$scenarioName"
}
if (-not (Test-Path -LiteralPath $scenarioPath -PathType Leaf)) {
    throw "Scenario not found: $Scenario. Supply a scenario JSON path or a catalogue ID."
}
$scenarioPath = (Resolve-Path -LiteralPath $scenarioPath).Path
if (-not [IO.Path]::IsPathRooted($EulaFile)) { $EulaFile = Join-Path $projectRoot $EulaFile }

# The wrapper obeys JAVA_HOME even when PATH points at a newer JDK. Use a valid
# PATH JDK if the inherited home is too old; keep this change local to this call.
$previousJavaHome = $env:JAVA_HOME
if (-not $JavaHome) {
    $releaseFile = if ($env:JAVA_HOME) { Join-Path $env:JAVA_HOME 'release' } else { $null }
    $homeMajor = 0
    if ($releaseFile -and (Test-Path -LiteralPath $releaseFile)) {
        $releaseText = Get-Content -LiteralPath $releaseFile -Raw
        if ($releaseText -match 'JAVA_VERSION="(\d+)') { $homeMajor = [int] $Matches[1] }
    }
    if ($homeMajor -lt 21) {
        $javaCommand = Get-Command java -ErrorAction SilentlyContinue
        if ($javaCommand -and $javaCommand.Source) {
            $pathJavaHome = Split-Path -Parent (Split-Path -Parent $javaCommand.Source)
            if (Test-Path -LiteralPath (Join-Path $pathJavaHome 'release')) { $JavaHome = $pathJavaHome }
        }
    }
}

$gradleArguments = @('--console=plain', '--no-problems-report', ':fabric:regionReview',
    "-PregionScenario=$scenarioPath", "-PvisualTestEulaFile=$EulaFile")
if ($GradleUserHome) { $gradleArguments += @('-g', $GradleUserHome) }
if ($Offline) { $gradleArguments += '--offline' }
if ($LiveReview) { $gradleArguments += '-PvisualTestLiveReview=true' }
if ($FailureProbes) {
    if (-not $LiveReview) { throw '-FailureProbes requires -LiveReview.' }
    $gradleArguments += '-PvisualTestFailureProbes=true'
}

Push-Location $projectRoot
try {
    if ($JavaHome) { $env:JAVA_HOME = $JavaHome }
    & (Join-Path $projectRoot 'gradlew.bat') @gradleArguments
    $runnerExitCode = $LASTEXITCODE
} finally {
    $env:JAVA_HOME = $previousJavaHome
    Pop-Location
}
exit $runnerExitCode
