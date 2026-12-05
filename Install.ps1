param(
  [string]$PythonPath,
  [string]$NodePath,
  [string]$HomePath,
  [string]$InstallDir,
  [switch]$Check,
  [switch]$SkipBackgroundWake,
  [switch]$PrivateAppServer,
  [switch]$NoGlobalInstructions
)
$ErrorActionPreference = 'Stop'
$candidates = @()
if ($PythonPath) { $candidates += @{ exe=$PythonPath; prefix=@() } }
foreach ($name in @('python.exe','python3.exe','py.exe')) {
  $command = Get-Command $name -ErrorAction SilentlyContinue
  if ($command -and $command.Source -notlike '*\Microsoft\WindowsApps\python*.exe') {
    $prefix = @()
    if ($name -eq 'py.exe') { $prefix = @('-3') }
    $candidates += @{ exe=$command.Source; prefix=$prefix }
  }
}
try {
  foreach ($package in @(Get-AppxPackage -Name 'OpenAI.CodexPrimaryRuntime*' -ErrorAction Stop)) {
    $candidates += @{ exe=(Join-Path $package.InstallLocation 'dependencies\python\python.exe'); prefix=@() }
  }
} catch { }
$python = $null
foreach ($candidate in $candidates) {
  if (-not (Test-Path -LiteralPath $candidate.exe -PathType Leaf)) { continue }
  try {
    $exe = $candidate.exe
    $prefix = $candidate.prefix
    $savedErrorPreference = $ErrorActionPreference
    try {
      $ErrorActionPreference = 'Continue'
      $probe = & $exe @prefix -c "import sys,json; assert sys.version_info >= (3,10); print(json.dumps(sys.executable))" 2>$null
      $probeExit = $LASTEXITCODE
    } finally { $ErrorActionPreference = $savedErrorPreference }
    if ($probeExit -eq 0 -and $probe) { $python = ConvertFrom-Json -InputObject ([string]@($probe)[-1]); break }
  } catch { }
}
if (-not $python) { throw 'Python 3.10+ not found. Install Python or pass -PythonPath C:\path\python.exe.' }
$arguments = @('-X','utf8','-B',(Join-Path $PSScriptRoot 'install.py'))
if ($NodePath) { $arguments += @('--node',$NodePath) }
if ($HomePath) { $arguments += @('--home',$HomePath) }
if ($InstallDir) { $arguments += @('--install-dir',$InstallDir) }
if ($Check) { $arguments += '--check' }
if ($SkipBackgroundWake) { $arguments += '--skip-background-wake' }
if ($PrivateAppServer) { $arguments += '--private-app-server' }
if ($NoGlobalInstructions) { $arguments += '--no-global-instructions' }
$savedErrorPreference = $ErrorActionPreference
try {
  $ErrorActionPreference = 'Continue'
  & $python @arguments
  $installExit = $LASTEXITCODE
} finally { $ErrorActionPreference = $savedErrorPreference }
if ($installExit -ne 0) { throw 'Installation or check failed. See the error above.' }
