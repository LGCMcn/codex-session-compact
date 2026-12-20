[CmdletBinding()]
param(
    [string]$SourceRoot,
    [string]$SkillsDir = (Join-Path $HOME '.agents/skills')
)
$ErrorActionPreference = 'Stop'
# Pin bootstrap downloads to the reviewed release, not a moving branch.
if (-not $SourceRoot) {
    $installTemp = Join-Path ([System.IO.Path]::GetTempPath()) ('codex-session-compact-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $installTemp | Out-Null
    $archivePath = Join-Path $installTemp 'source.zip'
    Invoke-WebRequest -Uri 'https://github.com/LGCMcn/codex-session-compact/archive/refs/tags/v0.1.1.zip' -OutFile $archivePath
    Expand-Archive -LiteralPath $archivePath -DestinationPath $installTemp
    $SourceRoot = Join-Path $installTemp 'codex-session-compact-0.1.1'
}
$installer = Join-Path $SourceRoot 'install.py'
if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) { throw 'install.py missing' }
$pythonCommand = Get-Command python -ErrorAction SilentlyContinue
if ($pythonCommand) {
    & $pythonCommand.Source $installer --source $SourceRoot --skills-dir $SkillsDir
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3 $installer --source $SourceRoot --skills-dir $SkillsDir
} else { throw 'Python 3.10+ is required / 需要先安装 Python 3.10+' }
if ($LASTEXITCODE -ne 0) { throw 'Skill installation failed / 技能安装失败' }
