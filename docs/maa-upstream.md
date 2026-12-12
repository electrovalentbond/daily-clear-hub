# Windows 用 AUTO-MAS 接入 Maa_bbb 和 MaaEnd

崩坏 3 和明日方舟：终末地可以交给 AUTO-MAS 的 MFW 托管运行。两个游戏都使用各自的官方发行包、识别素材、流程和 Agent。在 AUTO-MAS 选好控制器、资源和要跑的任务后，Daily Clear Hub 通过本机接口启动这份托管并确认完成结果。基础环境参见 [Windows 安装与运行](windows.md)。

## 1. 安装 AUTO-MAS

使用 [Windows 批量安装脚本](windows.md#1-一次准备所选游戏)后，可以直接打开输出的 AUTO-MAS 程序，跳到项目设置。以下命令用于单独下载及校验 Windows x64 便携版 v5.8.0。[AUTO-MAS v5.8.0](https://github.com/AUTO-MAS-Project/AUTO-MAS/releases/tag/v5.8.0)

```powershell
$Tools = Join-Path $env:USERPROFILE 'Games\DailyAutomation'
New-Item -ItemType Directory -Force $Tools | Out-Null

function Expand-VerifiedRelease($Url, $Sha256, $Destination) {
    $Zip = Join-Path $env:TEMP ([IO.Path]::GetFileName($Url))
    curl.exe --fail --location --retry 2 -o $Zip $Url
    if ($LASTEXITCODE -ne 0) { throw "下载失败：$Url" }
    if ((Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash -ne $Sha256) {
        throw "SHA-256 校验失败：$Zip"
    }
    Expand-Archive -LiteralPath $Zip -DestinationPath $Destination
}

$MasRoot = Join-Path $Tools 'AUTO-MAS-v5.8.0'
if (-not (Test-Path -LiteralPath $MasRoot)) {
    Expand-VerifiedRelease `
        'https://github.com/AUTO-MAS-Project/AUTO-MAS/releases/download/v5.8.0/AUTO-MAS-v5.8.0-x64.zip' `
        '884a7b74da42ef837ca8ec8a1897f817839c77c201769155da18d870ccf73740' `
        $MasRoot
}
$MasExe = Get-ChildItem -LiteralPath $MasRoot -Filter 'AUTO-MAS.exe' -File -Recurse | Select-Object -First 1
if (-not $MasExe) { throw '找不到 AUTO-MAS.exe，请检查解压目录。' }
Start-Process -FilePath $MasExe.FullName -WorkingDirectory $MasExe.DirectoryName -Verb RunAs
```

确认 AUTO-MAS 界面已打开，再在另一个 PowerShell 验证本机后端。保持 AUTO-MAS 运行。为避免游戏输入冲突，在使用 Hub 的场合取消 AUTO-MAS 自身的定时、启动后自动运行和循环队列，也取消完成后关机等电源操作。Windows 防火墙保留对该端口的入站限制，Hub 只访问 `127.0.0.1`。[AUTO-MAS 用户指南](https://doc.auto-mas.top/docs/user-guide.html) · [本机后端接口源码](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/api/core.py#L102-L131)

```powershell
$Mas = 'http://127.0.0.1:36163'
Invoke-RestMethod -Uri "$Mas/api/core/health" |
    Select-Object ready, version, protocol, backgroundStatus
```

## 2. 安装并设置上游项目

使用批量脚本输出的项目目录，也可按下面各游戏的步骤单独安装。目录需包含 `interface.json` 及同包的资源和 Agent。 [Maa_bbb v1.13.22](https://github.com/miaojiuqing/Maa_bbb/releases/tag/v1.13.22) · [MaaEnd v3.5.0](https://github.com/MaaEnd/MaaEnd/releases/tag/v3.5.0)

### 崩坏 3

```powershell
$Bh3Root = Join-Path $Tools 'Maa_bbb-v1.13.22'
if (-not (Test-Path -LiteralPath $Bh3Root)) {
    Expand-VerifiedRelease `
        'https://github.com/miaojiuqing/Maa_bbb/releases/download/v1.13.22/Maa_bbb-win-x86_64-v1.13.22.zip' `
        '5e8a297ea2775617b2274110f79af66bc37f5cb65ddbcb8ba4ed1600367ef935' `
        $Bh3Root
}
Get-ChildItem -LiteralPath $Bh3Root -Filter 'interface.json' -File -Recurse |
    Select-Object -ExpandProperty DirectoryName
```

在 AUTO-MAS 「脚本管理」新建 **MFW 脚本**，项目目录填上一步输出。给托管命名如 `Hub 崩坏3`，选择「桌面端」控制器及与你客户端语言和操作方式匹配的资源。默认简中键鼠用「键鼠操作」。PC 游戏保持 16:9，按 Maa_bbb 要求在游戏设置里关闭菜单提示。启用一个账号，在任务队列选择已经解锁的任务。可从作战任务领奖和邮件领取开始，再按需加入家园、舰团和减负任务。Windows 游戏启动方式可选接管已经运行的客户端，七款游戏一起运行时先在游戏中登录。[Maa_bbb 使用文档](https://github.com/miaojiuqing/Maa_bbb/blob/v1.13.22/README.md) · [控制器与资源声明](https://github.com/miaojiuqing/Maa_bbb/blob/v1.13.22/assets/interface.json)

### 明日方舟：终末地

```powershell
& .\scripts\setup-windows.ps1 -Games endfield
```

首次从 Hub 安装时，在 AUTO-MAS 新建 **MFW 脚本**，项目目录选 `endfield:` 后面显示的目录。PC 官服选择 `Win32-Front`（「电脑端-前台」）和「官服」资源。已有 Hub 安装的托管按下方维护步骤更新即可。[MaaEnd 控制器与前置任务声明](https://github.com/MaaEnd/MaaEnd/blob/v3.5.0/assets/interface.json)

1. 在「控制配置 → PC 游戏启动方式」选「由脚本自身控制游戏」。部分 PC 客户端校验启动来源，直接运行 `Endfield.exe` 会出现「请通过官方启动器打开游戏」。[MaaEnd Issue #6501](https://github.com/MaaEnd/MaaEnd/issues/6501#issuecomment-6205465063) · [启动失败记录](https://github.com/MaaEnd/MaaEnd/issues/6567)
2. 打开启用账号的「任务队列」，点「添加任务」并选「🚀启动游戏（PC）」。国服官服选择「国服 (官方启动器)」，「启动器路径」先用「自动判断」。找不到启动器时，切换到「手动填写」并选官方启动器的 `Launcher.exe`。这个前置任务会打开启动器并点击「开始游戏」，然后 AUTO-MAS 再连接游戏窗口。[MaaEnd 启动前置任务](https://github.com/MaaEnd/MaaEnd/pull/6487) · [AUTO-MAS 前置任务执行顺序](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/tools/embedded/runner_task.py#L873-L889)
3. 保留日常奖励等任务，关闭之前残留的弹窗和游戏窗口，单独试跑一次托管。Win32 前台控制期间保持桌面解锁并让出键鼠。

#### 启动直连与下载代理

1. 在 Hub 仓库运行 `git pull --ff-only`。在 AUTO-MAS 的「开始更新 → 本机维护 → 通用配置」勾选终末地，保留「下载代理」地址，保存后在「调度中心」执行「开始更新」。通过 Hub 安装的 MaaEnd 稳定版 MFW 会同步到原托管。以后也用「开始更新」安装 Hub 已适配的新版本。[AUTO-MAS 维护任务](windows.md#在-auto-mas-检查和更新组件)
2. 在账号的「启动游戏（PC）」中确认「启动器直连」设为「是」（默认）。首次测试前彻底退出游戏和托盘里的官方启动器，再运行托管。日志里的「终末地启动网络 · 直连」表示本次启动流程已清除传给官方启动器的 HTTP、HTTPS 和 SOCKS 代理环境变量。选「否」可沿用启动环境里的代理。[MFW 前置任务环境](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/tools/embedded/runner_task.py#L2639-L2654) · [MaaEnd 启动器实现](https://github.com/MaaEnd/MaaEnd/blob/v3.5.0/agent/go-service/pretask/launchgamepc/launchgamepc.go#L275-L285)

Windows 系统代理和代理客户端的 TUN 规则仍由各自的设置决定。若代理客户端仍记录启动器或游戏进程经过代理，在该客户端为对应的可执行文件设置直连。[Windows 系统代理说明](https://support.microsoft.com/en-us/windows/experience/connectivity-networking/use-a-proxy-server-in-windows)

使用专项「MaaEnd脚本」的托管时，在「游戏配置」选择「游戏启动方式 → 启动器启动」，「游戏路径」选择游戏本体 `Endfield.exe`，供 AUTO-MAS 识别启动器。也可以在「终末地官方启动器」处选择「手动指定」，选官方 `Launcher.exe`。[AUTO-MAS MaaEnd 专项启动方式](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/frontend/src/views/EditView/Script/components/MaaEndLauncherSection.vue) · [经官方启动器启动的实现](https://github.com/AUTO-MAS-Project/AUTO-MAS/pull/1394)

两款游戏都先等待 AUTO-MAS 的「运行环境」检查通过。账号任务可以在 AUTO-MAS 内逐项选择，也可在 MFW 的导入向导里复用受支持的外壳已保存配置。先从 AUTO-MAS 的调度台运行最小任务，确认资源、窗口和游戏账号正确。只需保持 AUTO-MAS 开着，Maa_bbb 和 MaaEnd 自带的窗口可关闭。[AUTO-MAS MFW 配置指南](https://doc.auto-mas.top/docs/script-guide/maafw.html) · [外壳配置导入接口](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/api.py#L364-L396)

## 3. 查询托管与账号 ID

同款游戏有多个托管且想保留它们时，可运行下列只读查询来选择目标。按名称和类型找到对应的 `ScriptId`。Maa_bbb 和 MaaEnd 两项都会显示 `MaaFWConfig`。[AUTO-MAS 托管查询](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/api/scripts/management.py#L303-L334)

```powershell
$Mas = 'http://127.0.0.1:36163'
$Scripts = Invoke-RestMethod -Uri "$Mas/api/scripts/get" -Method Post -ContentType 'application/json' -Body '{}'
if ($Scripts.code -ne 200) { throw $Scripts.message }
$Scripts.index | ForEach-Object {
    [pscustomobject]@{
        ScriptId = $_.uid
        Type     = $_.type
        Name     = $Scripts.data.($_.uid).Info.Name
    }
}
```

多账号托管可用下列命令取得指定账号的 `UserId`。不填写 `user_id` 时，上游运行这份托管中可运行的全部账号。[AUTO-MAS 账号查询](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/api/scripts/users.py#L249-L277)

```powershell
$ScriptId = Read-Host '粘贴托管 ScriptId'
$Body = @{ scriptId = $ScriptId } | ConvertTo-Json -Compress
$Accounts = Invoke-RestMethod -Uri "$Mas/api/scripts/user/get" -Method Post -ContentType 'application/json' -Body $Body
if ($Accounts.code -ne 200) { throw $Accounts.message }
$Accounts.index | ForEach-Object {
    $Info = $Accounts.data.($_.uid).Info
    [pscustomobject]@{ UserId = $_.uid; Name = $Info.Name; Enabled = $Info.Status }
}
```

## 4. 从 Hub 运行

回到 Hub 仓库根目录运行。只配置一款时，将命令末尾改成一项。

```powershell
& .\.venv\Scripts\python.exe .\main.py check --automas honkai3 endfield
& .\.venv\Scripts\python.exe .\main.py run --automas honkai3 endfield
```

每款只有一个匹配托管时，Hub 会自动选择。需保留多个托管时，在本机 `config.local.yaml` 为相应游戏设置 `backend: automas` 和上节取得的 `script_id`。如有多个启用账号，还可用 `user_id` 限制为其中一个。

`check` 查询本机托管和其实际加载的 MFW 项目。Hub 提交托管后根据本轮任务 ID 查询账号完成报告。超时或结果丢失时队列停止，用 AUTO-MAS 调度台核实状态。MFW 资源识别、Agent 缺失和游戏开始位置问题也在调度台检查。[AUTO-MAS 调度接口](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/api/dispatch.py#L122-L219) · [账号终态汇总](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/core/task_manager/manager.py#L2376-L2442)
