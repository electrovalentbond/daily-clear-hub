#Requires -Version 5.1
[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [ValidateSet('honkai3', 'starrail', 'zzz', 'genshin', 'pcr', 'bhxy2', 'endfield', 'nikke', 'gakumas', 'gakumas-154', 'dotabyss')]
    [string[]]$Games = @('honkai3', 'starrail', 'zzz', 'genshin', 'pcr', 'bhxy2', 'endfield'),
    [ValidateNotNullOrEmpty()]
    [string]$ToolsRoot = (Join-Path $env:USERPROFILE 'Games\DailyAutomation'),
    [ValidateRange(1, 65535)]
    [int]$AutoMasPort = $(if ($env:AUTO_MAS_HTTP_PORT) { $env:AUTO_MAS_HTTP_PORT } else { 36163 }),
    [switch]$WithUu,
    [switch]$MaintenanceOnly,
    [string]$UpstreamVersion,
    [string]$UpstreamHash,
    [string]$ResultFile
)

$ErrorActionPreference = 'Stop'
$HubRoot = Split-Path -Parent $PSScriptRoot
$ToolsRoot = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($ToolsRoot)
$Downloads = Join-Path $ToolsRoot 'Downloads'
$UuGames = @('nikke', 'gakumas', 'dotabyss')
$UuCompatibleGames = $UuGames + 'gakumas-154'
$InstallResults = @{}
if ($WithUu -and -not $PSBoundParameters.ContainsKey('Games')) { $Games = $UuGames }
$Games = @($Games | ForEach-Object { $_.ToLowerInvariant() } | Select-Object -Unique)
if ($WithUu -and -not ($Games | Where-Object { $_ -in $UuCompatibleGames })) {
    throw '-WithUu supports nikke, gakumas, gakumas-154 and dotabyss.'
}

function Invoke-CheckedNative([string]$Command, [string[]]$Arguments) {
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Command exited with code $LASTEXITCODE."
    }
}

function Get-ProjectPython([string]$Project) {
    $Venv = Join-Path $Project '.venv'
    $Python = Join-Path $Venv 'Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
        $Launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
        if (-not $Launcher) {
            throw 'Install Python 3.12 x64 with the Windows Python launcher first.'
        }
        Invoke-CheckedNative $Launcher.Source @('-3.12', '-m', 'venv', $Venv) | Out-Host
    }
    Invoke-CheckedNative $Python @(
        '-c', 'import struct, sys; sys.exit(0 if sys.version_info[:2] == (3, 12) and struct.calcsize(chr(80)) == 8 else 1)'
    ) | Out-Host
    return $Python
}

function Test-AssetHash([string]$Path, [string]$Sha256) {
    return (Test-Path -LiteralPath $Path -PathType Leaf) -and
        ((Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -eq $Sha256)
}

function Receive-Asset([string]$Url, [string]$Path, [string]$Sha256) {
    if (Test-Path -LiteralPath $Path -PathType Leaf) {
        if (-not (Test-AssetHash $Path $Sha256)) {
            throw "SHA-256 mismatch for $Path. Remove that file before trying again."
        }
        return
    }

    [IO.Directory]::CreateDirectory((Split-Path -Parent $Path)) | Out-Null
    $Partial = "$Path.part"
    if (Test-AssetHash $Partial $Sha256) {
        [IO.File]::Move($Partial, $Path)
        return
    }

    # Handle curl exit codes ourselves in both Windows PowerShell and PowerShell 7.
    $Curl = (Get-Command curl.exe -CommandType Application | Select-Object -First 1).Source
    $PSNativeCommandUseErrorActionPreference = $false
    $MaxAttempts = 4
    for ($Attempt = 1; $Attempt -le $MaxAttempts; $Attempt++) {
        $Resume = (Test-Path -LiteralPath $Partial -PathType Leaf) -and
            (Get-Item -LiteralPath $Partial).Length -gt 0
        $CurlArgs = @('--fail', '--location', '--connect-timeout', '30',
            '--output', $Partial, '--write-out', '%{http_code}')
        if ($Resume) {
            $CurlArgs += @('--continue-at', '-')
        }
        $HttpStatus = & {
            $ErrorActionPreference = 'Continue'
            & $Curl @CurlArgs $Url
        }
        $CurlCode = $LASTEXITCODE

        if ($CurlCode -eq 0 -or ($Resume -and $HttpStatus -eq '416')) {
            if (Test-AssetHash $Partial $Sha256) {
                [IO.File]::Move($Partial, $Path)
                return
            }
            Remove-Item -LiteralPath $Partial -ErrorAction SilentlyContinue
            if (-not $Resume -or $Attempt -eq $MaxAttempts) {
                throw "SHA-256 mismatch for $Path."
            }
            Write-Host 'The resumed download failed verification. Restarting from byte zero.'
            continue
        }

        if ($Resume -and $CurlCode -in @(33, 36)) {
            Remove-Item -LiteralPath $Partial -ErrorAction SilentlyContinue
            if ($Attempt -lt $MaxAttempts) {
                Write-Host 'The server refused the resume request. Restarting from byte zero.'
                continue
            }
        }

        $Retryable = $CurlCode -in @(5, 6, 7, 16, 18, 28, 35, 52, 55, 56, 92) -or
            $HttpStatus -in @('408', '429', '500', '502', '503', '504')
        if (-not $Retryable -or $Attempt -eq $MaxAttempts) {
            throw "Download failed for $Path (curl $CurlCode, HTTP $HttpStatus). Rerun setup to retry or resume."
        }
        Write-Host "Download interrupted (curl $CurlCode, HTTP $HttpStatus). Retrying ($($Attempt + 1)/$MaxAttempts)."
        Start-Sleep -Seconds (2 * $Attempt)
    }
}

function Find-ReleaseEntry([string]$Root, [string]$Filename) {
    $Direct = Join-Path $Root $Filename
    if (Test-Path -LiteralPath $Direct -PathType Leaf) {
        return $Direct
    }
    $Entries = @(Get-ChildItem -LiteralPath $Root -Filter $Filename -File -Recurse | Select-Object -First 2)
    if ($Entries.Count -ne 1) {
        if ($UpstreamVersion -and $Filename -eq $Releases[$Games[0]].Entry) {
            throw "DCH_INCOMPATIBLE expected one $Filename"
        }
        throw "Expected one $Filename under $Root. Check the existing installation or choose another -ToolsRoot."
    }
    return $Entries[0].FullName
}

function Install-ArchiveRelease([hashtable]$Release) {
    $Destination = Join-Path $ToolsRoot $Release.Folder
    $Pending = Join-Path $Downloads "$($Release.Folder).extracting"
    $Resuming = Test-Path -LiteralPath $Pending -PathType Leaf
    if ((Test-Path -LiteralPath $Destination) -and -not $Resuming) {
        return (Find-ReleaseEntry $Destination $Release.Entry)
    }

    $Archive = Join-Path $Downloads ([IO.Path]::GetFileName($Release.Url))
    if ($Release.GitUrl) {
        # Fetch the exact Git object before creating a local source archive.
        $Repo = Join-Path $Downloads "$($Games[0]).git"
        Invoke-CheckedNative 'git.exe' @('init', '--bare', $Repo) | Out-Host
        Invoke-CheckedNative 'git.exe' @('-C', $Repo, 'fetch', '--depth=1', $Release.GitUrl, $UpstreamVersion) | Out-Host
        $Fetched = Invoke-CheckedNative 'git.exe' @('-C', $Repo, 'rev-parse', 'FETCH_HEAD')
        if ($Fetched -cne $UpstreamVersion) { throw 'Upstream commit mismatch.' }
        Invoke-CheckedNative 'git.exe' @('-C', $Repo, 'archive', '--format=zip', '-o', $Archive, $Fetched)
        $Release.Sha256 = (Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash
    } else {
        Receive-Asset $Release.Url $Archive $Release.Sha256
    }
    # Record incomplete extraction before creating the destination so reruns can repair it.
    [IO.File]::WriteAllText($Pending, $Release.Sha256)
    Write-Host "Extracting $Archive to $Destination"
    try {
        if ($Archive.EndsWith('.7z')) {
            [IO.Directory]::CreateDirectory($Destination) | Out-Null
            Invoke-CheckedNative 'tar.exe' @('-xf', $Archive, '-C', $Destination) | Out-Host
        } else {
            Expand-Archive -LiteralPath $Archive -DestinationPath $Destination -Force:$Resuming -ErrorAction Stop
        }
        $Entry = Find-ReleaseEntry $Destination $Release.Entry
    } catch {
        throw "Could not finish extracting $Archive to ${Destination}: $($_.Exception.Message) Rerun setup to reuse this archive."
    }
    Remove-Item -LiteralPath $Pending
    Remove-Item -LiteralPath $Archive -ErrorAction SilentlyContinue
    return $Entry
}

$LegacyPcrRevision = 'd1eb2120599a5bc42ce934657f7788e1a8f0bfc3'
$PcrRevision = '9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a'
$LegacyDotAbyssRevision = '8ec90d7b900b9feaaac35cd78498e928e2e2a067'
$DotAbyssRevision = '29bceee620e4c4fd37a7380816724c1d8f6944a5'
$Releases = @{
    automas = @{
        Folder = 'AUTO-MAS-v5.8.0'
        Entry = 'AUTO-MAS.exe'
        Url = 'https://github.com/AUTO-MAS-Project/AUTO-MAS/releases/download/v5.8.0/AUTO-MAS-v5.8.0-x64.zip'
        Sha256 = '884a7b74da42ef837ca8ec8a1897f817839c77c201769155da18d870ccf73740'
    }
    honkai3 = @{
        Folder = 'Maa_bbb-v1.13.28'
        Entry = 'interface.json'
        Url = 'https://github.com/miaojiuqing/Maa_bbb/releases/download/v1.13.28/Maa_bbb-win-x86_64-v1.13.28.zip'
        Sha256 = '3994ece48a34a90264c21ac6fdd6b0e24122838d9db05bf021e330b4faae7bcc'
    }
    starrail = @{
        Folder = 'March7thAssistant-v2026.12.20'
        Entry = 'March7th Assistant.exe'
        Url = 'https://github.com/moesnow/March7thAssistant/releases/download/v2026.12.20/March7thAssistant_full.zip'
        Sha256 = 'fc9987afffb8a9ccff288e45f4d7e82dd019d98e0eaebb51cc83530762621e00'
    }
    zzz = @{
        Folder = 'ZZZ-OD-v2.6.1'
        Entry = 'OneDragon-RuntimeLauncher.exe'
        Url = 'https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/releases/download/v2.6.1/ZenlessZoneZero-OneDragon-v2.6.1-WithRuntime-Full.zip'
        Sha256 = 'c83607cf8966db4b440e1e1d4f38fad47099b1977cf41f7381ba85857779ce57'
    }
    pcr = @{
        Folder = if ($PcrRevision -eq $LegacyPcrRevision) { 'pcr-script' } else { "pcr-script-$($PcrRevision.Substring(0, 7))" }
        Entry = 'daily_task.py'
        Url = "https://github.com/Gibberer/pcr-script/archive/$PcrRevision.zip"
        Sha256 = 'b7e6c4bb81c53fa48b392931531ab89e521b0787103d1baab49b895dbb906350'
    }
    bhxy2 = @{
        Folder = 'MaaBH2-v0.4.1'
        Entry = 'interface.json'
        Url = 'https://github.com/freeze-12/MaaBH2/releases/download/v0.4.1/MaaBH2-v0.4.1-win-x64.zip'
        Sha256 = 'b4b80a8a7b391db279539d98f23c8553a4c43141d0858da5a5b9c271e54d000f'
    }
    endfield = @{
        Folder = 'MaaEnd-v3.5.0'
        Entry = 'interface.json'
        Url = 'https://github.com/MaaEnd/MaaEnd/releases/download/v3.5.0/MaaEnd-win-x86_64-v3.5.0.zip'
        Sha256 = 'fc98f85eae2bce207073ab15744d3ae33654496132f5d14905a1e57482deb1ea'
    }
    nikke = @{
        Folder = 'NKAS-v1.2.1'
        Entry = 'main.py'
        Url = 'https://github.com/megumiss/NIKKEAutoScript/releases/download/v1.2.1/NKAS_v1.2.1_full-cn.7z'
        Sha256 = '01ea0d4a5bd423be4fc33577915f9c69f0c0c258fc9dffa78acaa0ce59a134bf'
    }
    gakumas = @{
        Folder = 'MaaGakumasu-v1.6.0'
        Entry = 'interface.json'
        Url = 'https://github.com/SuperWaterGod/MaaGakumasu/releases/download/v1.6.0/MaaGakumasu-win-x86_64-v1.6.0.zip'
        Sha256 = '2cc12bc8392e19326f93d7fb03133ae8bf67f0e3d136ca8e09f43dfd2a2e14c1'
    }
    'gakumas-154' = @{
        Folder = 'MaaGakumasu-compare-v1.5.4'
        Entry = 'interface.json'
        Url = 'https://github.com/SuperWaterGod/MaaGakumasu/releases/download/v1.5.4/MaaGakumasu-win-x86_64-v1.5.4.zip'
        Sha256 = '0a622954a9bfb6becefa573c794193b03b70368c858ca17582dae3f3d598d29b'
    }
    dotabyss = @{
        Folder = if ($DotAbyssRevision -eq $LegacyDotAbyssRevision) { 'MaaDotAbyss-v0.2.0' } else { "MaaDotAbyss-$($DotAbyssRevision.Substring(0, 7))" }
        Entry = 'run_gui.py'
        Url = "https://github.com/Azure-Sora/MaaDotAbyss/archive/$DotAbyssRevision.zip"
        Sha256 = 'd2ebca14eeda8d7ca442bf892e5aa16103311c7ca60a61af78a61003e83f90d6'
    }
}

if ($UpstreamVersion) {
    if ($Games.Count -ne 1) { throw 'Select one project for an upstream update.' }
    $Key = $Games[0]
    $Spec = $Releases[$Key]
    if ($Key -in @('pcr', 'dotabyss')) {
        if ($UpstreamVersion -cnotmatch '^[0-9a-f]{40}$') { throw 'Invalid upstream revision.' }
        if ($Key -eq 'pcr') {
            $Pinned = $PcrRevision
            $PcrRevision = $UpstreamVersion
            $Prefix = 'pcr-script'
        } else {
            $Pinned = $DotAbyssRevision
            $DotAbyssRevision = $UpstreamVersion
            $Prefix = 'MaaDotAbyss'
        }
        if ($Pinned -ne $UpstreamVersion) {
            $Spec.Folder = "$Prefix-$UpstreamVersion"
            $Spec.GitUrl = ($Spec.Url -split '/archive/')[0] + '.git'
            $Spec.Url = $Spec.Url.Replace($Pinned, $UpstreamVersion)
        }
    } elseif ($Key -in @('nikke', 'bhxy2', 'gakumas')) {
        if ($UpstreamVersion -cnotmatch '^v[0-9]+\.[0-9]+\.[0-9]+$' -or $UpstreamHash -notmatch '^[a-f0-9]{64}$') {
            throw 'Invalid upstream release.'
        }
        $Pattern = 'v[0-9]+\.[0-9]+\.[0-9]+'
        $Spec.Folder = $Spec.Folder -replace $Pattern, $UpstreamVersion
        $Spec.Url = $Spec.Url -replace $Pattern, $UpstreamVersion
        $Spec.Sha256 = $UpstreamHash
    } else { throw 'Unsupported upstream project.' }
}

function Test-UpstreamLayout([string]$Name, [string]$Entry) {
    if (-not $UpstreamVersion) { return }
    & $HubPython (Join-Path $PSScriptRoot 'check_upstream.py') $Name $Entry $UpstreamVersion
    if ($LASTEXITCODE -eq 2) { throw "DCH_INCOMPATIBLE $Name layout changed" }
    if ($LASTEXITCODE -ne 0) { throw "Could not check $Name" }
}

function Install-BetterGI {
    $Target = Join-Path $ToolsRoot 'BetterGI'
    if (Test-Path -LiteralPath (Join-Path $Target 'BetterGI.exe') -PathType Leaf) {
        Write-Host "genshin: $Target"
        return
    }

    $Installer = Join-Path $Downloads 'BetterGI.Install.0.67.0.exe'
    $Sha256 = 'b065a7301d44bb818a313e07513b5a90d356003a5115a83749246a4b03fa2308'
    Receive-Asset 'https://github.com/babalae/better-genshin-impact/releases/download/0.67.0/BetterGI.Install.0.67.0.exe' $Installer $Sha256
    Write-Host "genshin installer: $Installer"
    Write-Host "genshin suggested install directory: $Target"
}

function Prepare-Pcr {
    $Project = Join-Path $ToolsRoot $Releases.pcr.Folder
    if (Test-Path -LiteralPath (Join-Path $Project '.git')) {
        $Head = Invoke-CheckedNative 'git.exe' @('-C', $Project, 'rev-parse', 'HEAD')
        if ($Head -ne $PcrRevision) {
            throw "Preserved existing pcr-script checkout at $Project. Choose another -ToolsRoot for revision $PcrRevision."
        }
    } else {
        $Project = Split-Path -Parent (Install-ArchiveRelease $Releases.pcr)
    }

    Test-UpstreamLayout 'pcr' (Join-Path $Project 'daily_task.py')
    $Python = Get-ProjectPython $Project
    Invoke-CheckedNative $Python @(
        '-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $Project 'requirements.txt')
    )
    Invoke-CheckedNative $HubPython @((Join-Path $PSScriptRoot 'pcr_migrate_state.py'), $ToolsRoot, $Project)

    $AdapterSource = Join-Path $HubRoot 'integrations\pcr-automas'
    $Adapter = Join-Path $ToolsRoot 'pcr-automas'
    [IO.Directory]::CreateDirectory($Adapter) | Out-Null
    foreach ($Item in @('agent.py', 'requirements.txt', 'interface.json', 'resource')) {
        Copy-Item -LiteralPath (Join-Path $AdapterSource $Item) -Destination $Adapter -Recurse -Force
    }
    $AdapterConfig = @{ hub_root = $HubRoot; pcr_root = $Project; pcr_revision = $PcrRevision } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $Adapter 'local.json'), $AdapterConfig, [Text.UTF8Encoding]::new($false))

    Write-Host "pcr project: $Project"
    Write-Host "pcr Python: $Python"
    Write-Host "pcr AUTO-MAS project: $Adapter"
    $InstallResults.pcr = @{ source = $Adapter }
}

function Install-UuRuntime {
    [IO.Directory]::CreateDirectory($UuRoot) | Out-Null
    $Python = Get-ProjectPython $UuRoot
    Invoke-CheckedNative $Python @(
        '-m', 'pip', 'install', '--disable-pip-version-check', '-r', (Join-Path $PSScriptRoot 'uu-requirements.txt')
    ) | Out-Host
    foreach ($Item in @('uu_project.py', 'uu_boost.py', 'dmm_project.py')) {
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $Item) -Destination $UuRoot -Force
    }
    return $Python
}

function Prepare-Nkas {
    if ($ToolsRoot -cmatch '[^\x00-\x7F]') {
        throw 'NKAS requires an ASCII installation path. Use -ToolsRoot C:\Tools\DailyAutomation.'
    }
    $Project = Split-Path -Parent (Install-ArchiveRelease $Releases.nikke)
    Test-UpstreamLayout 'nikke' (Join-Path $Project 'main.py')
    $NkasPython = Join-Path $Project 'toolkit\python.exe'
    if (-not (Test-Path -LiteralPath $NkasPython -PathType Leaf)) {
        throw "Missing NKAS bundled Python at $NkasPython. Check installation directory $Project."
    }
    $AdapterSource = Join-Path $HubRoot 'integrations\nkas-automas'
    $Adapter = Join-Path $ToolsRoot 'nikke-automas'
    $Logs = Join-Path $Adapter 'logs'
    [IO.Directory]::CreateDirectory($Logs) | Out-Null
    $Python = Get-ProjectPython $Adapter
    foreach ($Item in @('run.py', 'run_once.py', 'config_ui.py')) {
        Copy-Item -LiteralPath (Join-Path $AdapterSource $Item) -Destination $Adapter -Force
    }
    $LocalFile = Join-Path $Adapter 'local.json'
    $Settings = Join-Path $Adapter 'nikke.json'
    if (-not (Test-Path -LiteralPath $Settings -PathType Leaf)) {
        $DefaultSettings = @{ profile = 'nkas'; uu = @{ game = ''; region = ''; exe = '' } } | ConvertTo-Json
        [IO.File]::WriteAllText($Settings, $DefaultSettings, [Text.UTF8Encoding]::new($false))
    }
    if (Test-Path -LiteralPath $LocalFile -PathType Leaf) {
        $Previous = (Get-Content -LiteralPath $LocalFile -Raw -Encoding UTF8 | ConvertFrom-Json).nkas_root
        if ($Previous -and $Previous -ine $Project) {
            $Profile = (Get-Content -LiteralPath $Settings -Raw -Encoding UTF8 | ConvertFrom-Json).profile
            if (-not $Profile) { $Profile = 'nkas' }
            if ($Profile -notmatch '^[^\x00-\x1f<>:"/\\|?*.]{1,64}$' -or $Profile -match '^template') {
                throw 'Cannot migrate an invalid NKAS profile name. Check nikke.json.'
            }
            $OldProfile = Join-Path $Previous "config\$Profile.json"
            $NewProfile = Join-Path $Project "config\$Profile.json"
            if ((Test-Path -LiteralPath $OldProfile -PathType Leaf) -and
                -not (Test-Path -LiteralPath $NewProfile -PathType Leaf)) {
                [IO.Directory]::CreateDirectory((Split-Path -Parent $NewProfile)) | Out-Null
                Copy-Item -LiteralPath $OldProfile -Destination $NewProfile
            }
        }
    }
    $LocalTemp = "$LocalFile.tmp"
    [IO.File]::WriteAllText($LocalTemp, (@{ nkas_root = $Project } | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
    if (Test-Path -LiteralPath $LocalFile -PathType Leaf) {
        [IO.File]::Replace($LocalTemp, $LocalFile, [NullString]::Value)
    } else {
        [IO.File]::Move($LocalTemp, $LocalFile)
    }
    $ExampleLog = Join-Path $Logs 'run-20000101-000000-000000.log'
    if (-not (Test-Path -LiteralPath $ExampleLog -PathType Leaf)) {
        [IO.File]::WriteAllText($ExampleLog, '')
    }
    Write-Host "nikke NKAS project: $Project"
    Write-Host "nikke NKAS Python: $NkasPython"
    Write-Host "nikke AUTO-MAS adapter: $Adapter"
    Write-Host "nikke adapter Python: $Python"
    Write-Host "nikke adapter settings: $Settings"
    $InstallResults.nikke = @{ source = $Adapter }
}

function Register-Nkas([string]$MasExe) {
    $ProcessName = [IO.Path]::GetFileNameWithoutExtension($MasExe)
    if (-not (Get-Process -Name $ProcessName -ErrorAction SilentlyContinue)) {
        $PreviousPort = $env:AUTO_MAS_HTTP_PORT
        try {
            $env:AUTO_MAS_HTTP_PORT = [string]$AutoMasPort
            Start-Process -FilePath $MasExe -WorkingDirectory (Split-Path -Parent $MasExe)
        } finally {
            $env:AUTO_MAS_HTTP_PORT = $PreviousPort
        }
    }

    $Arguments = @('-m', 'scripts.register_nkas', '--tools-root', $ToolsRoot,
        '--automas-port', [string]$AutoMasPort, '--wait-seconds', '240')
    if ($WithUu) { $Arguments += '--with-uu' }
    Push-Location $HubRoot
    try {
        Invoke-CheckedNative $HubPython $Arguments
    } finally {
        Pop-Location
    }
}

function Install-UuProject([string]$Game, [string]$Interface, [string]$Folder, [string]$ResultGame = $Game) {
    $Source = Split-Path -Parent $Interface
    $Target = Join-Path $ToolsRoot "$Folder-UU"
    $TargetInterface = Join-Path $Target 'interface.json'
    $Marker = Join-Path $UuRoot "$Folder.copy.sha256"
    $Fingerprint = (Get-FileHash -LiteralPath $Interface -Algorithm SHA256).Hash
    $CopiedFingerprint = if (Test-Path -LiteralPath $Marker -PathType Leaf) {
        [IO.File]::ReadAllText($Marker)
    }
    if ($Game -eq 'dotabyss' -or
        -not (Test-Path -LiteralPath $TargetInterface) -or
        $CopiedFingerprint -ne $Fingerprint) {
        [IO.Directory]::CreateDirectory($Target) | Out-Null
        foreach ($Item in Get-ChildItem -LiteralPath $Source -Force) {
            if ($Item.FullName -ne $Interface) {
                Copy-Item -LiteralPath $Item.FullName -Destination $Target -Recurse -Force
            }
        }
    }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'uu-before.ps1') `
        -Destination (Join-Path $Target 'daily-clear-uu.ps1') -Force
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'dmm-before.ps1') `
        -Destination (Join-Path $Target 'daily-clear-dmm.ps1') -Force
    Invoke-CheckedNative $HubPython @(
        '-X', 'utf8', (Join-Path $PSScriptRoot 'uu_project.py'), 'prepare', $Game, $Interface,
        $TargetInterface, $UuPython, (Join-Path $UuRoot 'uu_project.py')
    )
    if ($Game -eq 'gakumas') { Add-GakumasShutdown $TargetInterface }
    [IO.File]::WriteAllText($Marker, $Fingerprint)
    Write-Host ("${ResultGame} UU AUTO-MAS project: " + $Target)
    $InstallResults[$ResultGame]['uu'] = $Target
}

function Add-DmmLaunch([string]$Game, [string]$Interface) {
    $Project = Split-Path -Parent $Interface
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'dmm-before.ps1') `
        -Destination (Join-Path $Project 'daily-clear-dmm.ps1') -Force
    Invoke-CheckedNative $HubPython @('-X', 'utf8', (Join-Path $PSScriptRoot 'dmm_project.py'), $Game, $Interface)
}

function Add-GakumasShutdown([string]$Interface) {
    Invoke-CheckedNative $HubPython @('-X', 'utf8', (Join-Path $PSScriptRoot 'patch_maagakumas.py'), $Interface)
}

function Prepare-Gakumas([string]$Game) {
    $Release = $Releases[$Game]
    $Interface = Install-ArchiveRelease $Release
    Test-UpstreamLayout $Game $Interface
    Add-DmmLaunch 'gakumas' $Interface
    Add-GakumasShutdown $Interface
    $CompareScript = Join-Path $PSScriptRoot 'gakumas_compare.py'
    if ($Game -eq 'gakumas-154') {
        Invoke-CheckedNative $HubPython @('-X', 'utf8', $CompareScript, $Interface)
    }
    $Project = Split-Path -Parent $Interface
    $InstallResults[$Game] = @{ source = $Project }
    Write-Host "${Game}: $Project"
    if ($WithUu) {
        Install-UuProject 'gakumas' $Interface $Release.Folder $Game
        if ($Game -eq 'gakumas-154') {
            $UuInterface = Join-Path ($InstallResults[$Game]['uu']) 'interface.json'
            Invoke-CheckedNative $HubPython @('-X', 'utf8', $CompareScript, $UuInterface, '--with-uu')
        }
    }
}

function Prepare-DotAbyss {
    $Project = Split-Path -Parent (Install-ArchiveRelease $Releases.dotabyss)
    Test-UpstreamLayout 'dotabyss' (Join-Path $Project 'run_gui.py')
    $Python = Get-ProjectPython $Project
    Invoke-CheckedNative $Python @(
        '-m', 'pip', 'install', '--disable-pip-version-check',
        'maafw==5.16.1', 'numpy==2.4.6', 'opencv-python==4.13.0.92'
    )

    $AdapterSource = Join-Path $HubRoot 'integrations\dotabyss-automas'
    $Adapter = Join-Path $ToolsRoot 'dotabyss-automas'
    [IO.Directory]::CreateDirectory($Adapter) | Out-Null
    foreach ($Item in @('agent.py', 'job.py', 'requirements.txt', 'interface.json', 'resource', 'battles')) {
        Copy-Item -LiteralPath (Join-Path $AdapterSource $Item) -Destination $Adapter -Recurse -Force
    }
    $AdapterConfig = @{ hub_root = $HubRoot; dotabyss_root = $Project; dotabyss_revision = $DotAbyssRevision } | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $Adapter 'local.json'), $AdapterConfig, [Text.UTF8Encoding]::new($false))
    $Interface = Join-Path $Adapter 'interface.json'
    Add-DmmLaunch 'dotabyss' $Interface

    Write-Host "dotabyss project: $Project"
    Write-Host "dotabyss Python: $Python"
    Write-Host "dotabyss AUTO-MAS project: $Adapter"
    $InstallResults.dotabyss = @{ source = $Adapter }
    if ($WithUu) { Install-UuProject 'dotabyss' $Interface 'dotabyss-automas' }
}

[IO.Directory]::CreateDirectory($ToolsRoot) | Out-Null
try {
    $SetupLock = [IO.File]::Open((Join-Path $ToolsRoot '.setup.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
} catch [IO.IOException] {
    throw "Could not lock $ToolsRoot. Check whether another setup is running or the directory is accessible."
}
try {
    $HubPython = Get-ProjectPython $HubRoot
    Invoke-CheckedNative $HubPython @('-m', 'pip', 'install', '--disable-pip-version-check', 'PyYAML==6.0.3')
    Write-Host "Hub Python: $HubPython"

    if ($MaintenanceOnly) {
        Push-Location $HubRoot
        try {
            Invoke-CheckedNative $HubPython @('-m', 'scripts.register_maintenance', '--tools-root', $ToolsRoot, '--automas-port', [string]$AutoMasPort)
        } finally {
            Pop-Location
        }
        return
    }

    if ('bhxy2' -in $Games -or 'pcr' -in $Games) {
        Invoke-CheckedNative $HubPython @('-m', 'pip', 'install', '--disable-pip-version-check', 'psutil==7.2.2')
    }

    $MasExe = Install-ArchiveRelease $Releases.automas
    Write-Host "AUTO-MAS: $MasExe"
    if ($WithUu) {
        $UuRoot = Join-Path $ToolsRoot 'uu-automas'
        $UuPython = Install-UuRuntime
    }
    foreach ($Game in $Games) {
        switch ($Game) {
            'genshin' { Install-BetterGI }
            'pcr' { Prepare-Pcr }
            'nikke' { Prepare-Nkas }
            'dotabyss' { Prepare-DotAbyss }
            'gakumas' { Prepare-Gakumas $Game }
            'gakumas-154' { Prepare-Gakumas $Game }
            default {
                $Entry = Install-ArchiveRelease $Releases[$Game]
                if ($Game -eq 'bhxy2') {
                    Test-UpstreamLayout $Game $Entry
                    Invoke-CheckedNative $HubPython @((Join-Path $PSScriptRoot 'patch_maabh2.py'), $Entry)
                }
                $InstallResults[$Game] = @{ source = (Split-Path -Parent $Entry) }
                Write-Host ("${Game}: " + (Split-Path -Parent $Entry))
            }
        }
    }
    if ('nikke' -in $Games) { Register-Nkas $MasExe }
    if ($ResultFile) {
        [IO.File]::WriteAllText($ResultFile, ($InstallResults | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
    }
} finally {
    $SetupLock.Dispose()
}
