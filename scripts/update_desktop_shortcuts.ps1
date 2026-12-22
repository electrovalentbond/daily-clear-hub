# Move existing per-user shortcuts only when the corresponding executable exists.
param(
    [Parameter(Mandatory)][string]$Previous,
    [Parameter(Mandatory)][string]$Current,
    [string]$Desktop = [Environment]::GetFolderPath('DesktopDirectory')
)
$ErrorActionPreference = 'Stop'
$Old = [IO.Path]::GetFullPath($Previous).TrimEnd('\')
$New = [IO.Path]::GetFullPath($Current).TrimEnd('\')
if ($Old -eq $New -or !$Desktop) { return }

function Get-Replacement([string]$Path) {
    if (!$Path -or ![IO.Path]::IsPathRooted($Path)) { return }
    $Full = [IO.Path]::GetFullPath($Path)
    if ($Full -eq $Old) { return $New }
    if ($Full.StartsWith("$Old\", [StringComparison]::OrdinalIgnoreCase)) {
        return $New + $Full.Substring($Old.Length)
    }
}

$Shell = New-Object -ComObject WScript.Shell
$Failed = 0
foreach ($File in Get-ChildItem -LiteralPath $Desktop -File -Filter '*.lnk') {
    if ($File.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
    try {
        $Link = $Shell.CreateShortcut($File.FullName)
        $Target = Get-Replacement $Link.TargetPath
        if (!$Target -or $Target -notlike '*.exe') { continue }
        if (!(Test-Path -LiteralPath $Target -PathType Leaf)) { $Failed++; continue }
        $Work = Get-Replacement $Link.WorkingDirectory
        $Icon = $Link.IconLocation
        $Link.TargetPath = $Target
        if ($Work -and (Test-Path -LiteralPath $Work -PathType Container)) {
            $Link.WorkingDirectory = $Work
        }
        if ($Icon -match '^(.+),(-?\d+)$') {
            $Index = $Matches[2]
            $Image = Get-Replacement $Matches[1]
            if ($Image -and (Test-Path -LiteralPath $Image -PathType Leaf)) {
                $Link.IconLocation = "$Image,$Index"
            }
        }
        $Link.Save()
        if ($Shell.CreateShortcut($File.FullName).TargetPath -ne $Target) { throw 'Shortcut verification failed' }
        Write-Output 'UPDATED'
    } catch { $Failed++ }
}
if ($Failed) { exit 1 }
