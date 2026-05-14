param(
    [string]$TopicsFile = "config/topics.txt",
    [string]$ParamsFile = "config/run_by_source.params.json",
    [string]$Sources = "",
    [string]$OutputRoot = "",
    [string]$SourceConfig = "",
    [int]$SleepSec = 1,
    [string]$UvProject = "",
    [switch]$NoUv,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ProjectRoot = Split-Path -Parent $ScriptDir
$RunnerPath = Join-Path $ScriptDir "run_multi_topics.py"
$DefaultUvProject = Join-Path $ProjectRoot "reference\workflow-complex\scripts\MediaCrawler"

function Resolve-ProjectPath {
    param([string]$PathValue)

    if ([string]::IsNullOrWhiteSpace($PathValue)) {
        return ""
    }
    if ([System.IO.Path]::IsPathRooted($PathValue)) {
        return $PathValue
    }
    return Join-Path $ProjectRoot $PathValue
}

function Get-PythonCommand {
    if ($env:CRAWLER_PYTHON) {
        return @{
            Executable = $env:CRAWLER_PYTHON
            Args = @()
        }
    }

    $venvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    if (Test-Path $venvPython) {
        return @{
            Executable = $venvPython
            Args = @()
        }
    }

    $nestedVenvPython = Get-ChildItem -Path $ProjectRoot -Filter python.exe -Recurse -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -match "\\\.venv\\Scripts\\python\.exe$" } |
        Select-Object -First 1 -ExpandProperty FullName
    if ($nestedVenvPython) {
        return @{
            Executable = $nestedVenvPython
            Args = @()
        }
    }

    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if ($pythonCmd -and $pythonCmd.Source -notmatch "WindowsApps\\python\.exe$") {
        return @{
            Executable = $pythonCmd.Source
            Args = @()
        }
    }

    $pyCmd = Get-Command py -ErrorAction SilentlyContinue
    if ($pyCmd) {
        return @{
            Executable = $pyCmd.Source
            Args = @("-3")
        }
    }

    throw "Python was not found. Set CRAWLER_PYTHON or install python/py."
}

function Resolve-UvProjectPath {
    param([string]$PathValue)

    if ([string]::IsNullOrWhiteSpace($PathValue)) {
        return ""
    }

    $resolved = Resolve-ProjectPath $PathValue
    if (Test-Path (Join-Path $resolved "pyproject.toml")) {
        return $resolved
    }
    throw "uv project missing pyproject.toml: $resolved"
}

$ResolvedTopicsFile = Resolve-ProjectPath $TopicsFile
$ResolvedParamsFile = Resolve-ProjectPath $ParamsFile
$ResolvedOutputRoot = Resolve-ProjectPath $OutputRoot
$ResolvedSourceConfig = Resolve-ProjectPath $SourceConfig
$ResolvedUvProject = ""

if (-not (Test-Path $RunnerPath)) {
    throw "Runner script not found: $RunnerPath"
}
if (-not (Test-Path $ResolvedTopicsFile)) {
    throw "Topics file not found: $ResolvedTopicsFile"
}
if (-not (Test-Path $ResolvedParamsFile)) {
    throw "Params file not found: $ResolvedParamsFile"
}

$RunPrefix = @()
$EnvironmentLabel = ""
$UseUv = -not $NoUv
if ($env:CRAWLER_USE_UV -eq "0") {
    $UseUv = $false
}
if ([string]::IsNullOrWhiteSpace($UvProject) -and $env:CRAWLER_UV_PROJECT) {
    $UvProject = $env:CRAWLER_UV_PROJECT
}

if ($UseUv) {
    if (-not [string]::IsNullOrWhiteSpace($UvProject)) {
        $ResolvedUvProject = Resolve-UvProjectPath $UvProject
    } elseif (Test-Path (Join-Path $ProjectRoot "pyproject.toml")) {
        $ResolvedUvProject = $ProjectRoot
    } elseif (Test-Path (Join-Path $DefaultUvProject "pyproject.toml")) {
        $ResolvedUvProject = $DefaultUvProject
    }
}

if ($ResolvedUvProject) {
    $uvCmd = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uvCmd) {
        throw "uv was not found. Install uv or pass -NoUv."
    }
    $RunPrefix = @($uvCmd.Source, "run", "--project", $ResolvedUvProject)
    $PythonCommand = @{
        Executable = "python"
        Args = @()
    }
    $EnvironmentLabel = "uv:$ResolvedUvProject"
} else {
    $PythonCommand = Get-PythonCommand
    $EnvironmentLabel = "python:$($PythonCommand.Executable)"
}

$Arguments = @(
    $RunnerPath
    "--params-file"
    $ResolvedParamsFile
    "--topics-file"
    $ResolvedTopicsFile
    "--sleep-sec"
    $SleepSec.ToString()
)

if (-not [string]::IsNullOrWhiteSpace($Sources)) {
    $Arguments += @("--sources", $Sources)
}
if (-not [string]::IsNullOrWhiteSpace($ResolvedOutputRoot)) {
    $Arguments += @("--output-root", $ResolvedOutputRoot)
}
if (-not [string]::IsNullOrWhiteSpace($ResolvedSourceConfig)) {
    $Arguments += @("--source-config", $ResolvedSourceConfig)
}
if ($DryRun) {
    $Arguments += "--dry-run"
}

Write-Host "Project root :" $ProjectRoot
Write-Host "Environment  :" $EnvironmentLabel
if ($RunPrefix.Count -gt 0) {
    Write-Host "Python       :" (($RunPrefix -join " ") + " " + $PythonCommand.Executable)
} else {
    Write-Host "Python       :" (($PythonCommand.Executable) + ($(if ($PythonCommand.Args.Count -gt 0) { " " + ($PythonCommand.Args -join " ") } else { "" })))
}
Write-Host "Topics file   :" $ResolvedTopicsFile
Write-Host "Params file   :" $ResolvedParamsFile
if ($ResolvedOutputRoot) {
    Write-Host "Output root   :" $ResolvedOutputRoot
}
if ($ResolvedSourceConfig) {
    Write-Host "Source config :" $ResolvedSourceConfig
}
if ($ResolvedUvProject) {
    Write-Host "uv project    :" $ResolvedUvProject
}
Write-Host ""

$PythonExecutable = $PythonCommand.Executable
$PythonExecutableArgs = @($PythonCommand.Args)

if ($RunPrefix.Count -gt 0) {
    & $RunPrefix[0] $RunPrefix[1..($RunPrefix.Count - 1)] $PythonExecutable @PythonExecutableArgs @Arguments
} else {
    & $PythonExecutable @PythonExecutableArgs @Arguments
}
$exitCode = $LASTEXITCODE

if ($exitCode -ne 0) {
    throw "Batch crawl failed with exit code $exitCode"
}
