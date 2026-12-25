# Windows 安装与运行

在 **AUTO-MAS** 中把各游戏的托管放进同一个调度队列。日常使用时打开「调度中心」，选中队列并点「开始执行」。AUTO-MAS 会根据托管设置启动客户端、模拟器或接管已打开的游戏窗口。[NIKKE 国际服、学园偶像大师和 Dot Abyss 配置](new-mfw-games.md)

## 1. 一次准备所选游戏

使用 Windows 10/11 x64 和 PowerShell。游戏客户端先安装并登录。Windows 缺少 Git 或 Python 3.12 时，执行对应命令，安装完成后重新打开 PowerShell。[WinGet 安装说明](https://learn.microsoft.com/zh-cn/windows/package-manager/winget/)

```powershell
winget install --exact --id Git.Git --source winget --accept-package-agreements --accept-source-agreements
winget install --exact --id Python.Python.3.12 --source winget --architecture x64 --accept-package-agreements --accept-source-agreements
```

Visual C++ x64 运行库直接从微软下载。打开安装界面后按提示完成。如果安装器显示已装有相同或更新版本，可以继续下一步。[微软运行库下载说明](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist)

```powershell
$VcRuntime = Join-Path $env:TEMP 'vc_redist.x64.exe'
Invoke-WebRequest -UseBasicParsing -Uri 'https://aka.ms/vc14/vc_redist.x64.exe' -OutFile $VcRuntime -ErrorAction Stop
Start-Process -FilePath $VcRuntime -Wait
```

首次克隆，或更新已有仓库。从仓库根目录运行批量安装脚本。

```powershell
$Hub = Join-Path $env:USERPROFILE 'daily-clear-hub'
if (-not (Test-Path (Join-Path $Hub '.git'))) {
    git clone https://github.com/electrovalentbond/daily-clear-hub.git $Hub
} else {
    git -C $Hub pull --ff-only
}
Set-Location $Hub
& .\scripts\setup-windows.ps1 -Games honkai3,starrail,zzz,genshin,pcr,bhxy2,endfield
```

可以在 `-Games` 里只列需要的游戏。脚本会校验下载包，并输出 AUTO-MAS 程序和各游戏的项目路径。原神的 BetterGI 安装器需运行一次，可以按脚本输出的建议目录安装。已安装的上游工具可以复用。若当前 PowerShell 的执行策略阻止脚本，可在该窗口运行 `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` 后重试。

安装 NIKKE 国际服、学园偶像大师和 Dot Abyss 可以在现有仓库单独执行以下命令。[新增项目的托管配置](new-mfw-games.md)

```powershell
& .\scripts\setup-windows.ps1 -Games nikke,gakumas,dotabyss
```

如果需要通过代理下载，在启动脚本前设置当前 PowerShell 窗口的代理。把 `7890` 换成实际 HTTP 或混合代理端口。

```powershell
$env:HTTPS_PROXY = 'http://127.0.0.1:7890'
& .\scripts\setup-windows.ps1 -Games honkai3,starrail,zzz,genshin,pcr,bhxy2,endfield
```

遇到 `curl 56` 等连接中断时，脚本会自动重试。若仍中断，保留工具目录 `Downloads` 里的 `.part` 文件并重跑同一条命令。支持续传的服务器会从已有字节继续。安装包和公主连结的源码 ZIP 通过 SHA-256 校验后才会解压或交给安装器。解压失败后也可直接重跑，脚本会复用 `Downloads` 中已校验的 ZIP。

工具默认放在 `$env:USERPROFILE\Games\DailyAutomation`。以前安装时传过 `-ToolsRoot`，重跑时沿用原值。需要重新准备公主连结的 MFW 项目时，单独传入 `pcr`。首次导入使用安装输出中 `pcr AUTO-MAS project:` 后面的目录。

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -Games pcr
```

## 2. 在 AUTO-MAS 选择任务和游戏启动方式

打开脚本输出的 `AUTO-MAS.exe`。首次启动需联网准备运行环境。在「托管管理 → 新建托管」为每款游戏选择下列类型。已有托管可直接编辑。每个托管都要「添加账号」并确认账号已启用。单账号可先在游戏中登录一次，使用客户端保存的登录状态。遇到重新登录或验证码提示时，在客户端完成后重试。[AUTO-MAS 使用指南](https://doc.auto-mas.top/docs/user-guide.html)

### MFW 游戏

选「MFW脚本」并导入脚本输出、含 `interface.json` 的项目目录。托管页选控制器和资源，等待「运行环境」准备完成。进入账号的「任务队列」点「添加任务」并选择要执行的项目。单项设置的「运行日」限定星期几。希望周常成功一次后本周自动跳过，可以在托管的「运行配置 → 每周完成后跳过」选中对应任务。[MFW 官方指南](https://doc.auto-mas.top/docs/script-guide/maafw.html)

公主连结与崩坏学园 2 可以共用雷电实例。在左侧「模拟器管理」点「自动搜索模拟器」并导入，再在两个托管的「控制配置」选同一个「模拟器」和「模拟器实例」，按下方说明设置包名。[模拟器管理](https://doc.auto-mas.top/docs/advanced-features/emulator.html)

雷电在日常结束后手动启动卡在 30% 并报告 `InvalidComApi` 时，先关闭所有雷电实例，再用「开始更新」勾选崩坏学园 2 和公主连结。维护任务会给使用雷电的账号绑定[退出检查](automas-keep-emulator.md#雷电重新打开卡在-30)。调试时需要保留游戏窗口，可以另选[保留模式](automas-keep-emulator.md)。

- **崩坏 3** 导入 Maa_bbb，选择「桌面端」和匹配的资源，简中键鼠使用「键鼠操作」。到「控制配置 → PC 游戏启动方式」选择「由 MAS 启动和关闭游戏」，再选客户端的「游戏可执行文件」。任务可从作战任务领奖和邮件领取开始。[Maa_bbb 设置](maa-upstream.md#崩坏-3) · [往世乐土商店绕行修复](#崩坏-3-往世乐土商店绕行)
- **终末地** 导入 MaaEnd，PC 官服选择 `Win32-Front` 和「官服」。在「PC 游戏启动方式」选择「由脚本自身控制游戏」。打开账号的「任务队列」，添加并启用「🚀启动游戏（PC）」，区服选择「国服 (官方启动器)」，启动器路径先用「自动判断」。它会通过官方启动器打开游戏，再运行日常奖励、清理智和基建等已选任务。前台控制期间保持桌面解锁。[启动器设置及排查](maa-upstream.md#明日方舟终末地)
- **崩坏学园 2** 导入 MaaBH2，选「雷电模拟器」和「默认」，绑定已登录的模拟器实例并填写对应渠道包名。B 服用 `com.miHoYo.HSoDv2BiliBiliRelease`。AUTO-MAS 会启动绑定的游戏，任务队列可以从「10. 每日每周任务奖励领取」开始。[MaaBH2 设置](maabh2.md)
- **公主连结 B 服** 导入 `pcr AUTO-MAS project:` 后面的目录，选「安卓模拟器」和「哔哩哔哩国服」，绑定已登录的模拟器实例。「游戏包名」留空即可，pcr-script 会启动 B 服客户端。在账号的任务队列应用「基础日常」预设，或逐项添加任务。取消某项勾选即可跳过。日程表的扫荡项目和资源用量沿用游戏内设置。[公主连结配置](pcr-upstream.md) · [任务与美食嘉年华领奖](pcr-upstream.md#领取任务奖励和美食嘉年华奖励) · [究极炼成领奖](pcr-upstream.md#领取究极炼成奖励) · [新剧情活动扫荡](pcr-upstream.md#活动困难关卡扫荡) · [复刻困难与 VH 扫荡](pcr-upstream.md#复刻活动日常扫荡)
- **学园偶像大师和 Dot Abyss** 分别导入 MaaGakumasu 和 `dotabyss AUTO-MAS project:` 对应目录。DMM 客户端可用「启动 DMM 游戏」前置任务从官方快捷方式启动，或在含 UU 托管上启用「UU 加速后启动 DMM 游戏」。[DMM 快捷方式配置](new-mfw-games.md#从-auto-mas-启动-dmm-游戏) · [UU 启动配置](new-mfw-games.md#学园偶像大师和-dot-abyss)

### 崩坏 3 往世乐土商店绕行

打开 AUTO-MAS，等正在执行的崩坏 3 托管结束。确认已导入 Maa_bbb 并添加账号，然后在 Daily Clear Hub 仓库目录运行：

```powershell
git pull --ff-only
& .\.venv\Scripts\python.exe -X utf8 -m scripts.register_honkai3_shop_fix
```

工具目录或本机端口有改动时，加上 `--tools-root '实际工具目录'` 或 `--automas-port 实际端口`。有多个 Maa_bbb 托管时，默认绑定现有账号。只想绑定其中一个，可加 `--script-id '托管 UUID'`。已配置其他任务前脚本的账号会在命令输出里列出，原脚本可继续使用。

命令显示「已绑定并启用乐土补丁」后，在原来的往世乐土任务中保留「绕过商店不购买」，先单独跑一次崩坏 3 验证。再次进商店房时，任务日志会出现「已识别商店摊位，跳过购买并寻找出口」。AUTO-MAS 的 `debug/app.log` 会记录每次应用补丁的结果。

账号的任务前脚本会在 AUTO-MAS 项目更新之后、Agent 启动前，把修复应用到当前托管副本。可以继续使用原来的 Maa_bbb 更新设置。上游修改了相关代码结构时，补丁会跳过并记录原因，AUTO-MAS 会继续使用新版本的原生流程。新增账号或移动 Hub 仓库后，请再运行一次绑定命令。[AUTO-MAS 更新时序](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/embedded_manager.py#L1775-L1808) · [账号任务前脚本](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/tools/embedded/runner_task.py#L790-L823)

### NIKKE 国际服

`setup-windows.ps1 -Games nikke` 会安装 NKAS 并注册 **NIKKE 国际服（NKAS）**。在账号右上角点「通用配置」，打开 NKAS 网页选择国际服实例和日常任务，再把托管加进原队列。[NKAS 配置](new-mfw-games.md#nikke-国际服)

NIKKE、学园偶像大师和 Dot Abyss 都可在运行前切换网易 UU。[安装和配置](new-mfw-games.md#可选的-uu-加速)

### 三款专项游戏

- **星铁** 先打开一次三月七小助手并保存，让它生成 `config.yaml`。新建「HSR脚本」，「三月七路径」指向含 `March7th Assistant.exe` 的目录，SRA 路径可留空。「由 MAS 启动和关闭游戏」选「是」，「游戏路径」选含 `StarRail.exe` 的文件夹。账号选「独立配置」，在「任务配置」勾选「日常与奖励」、需要的体力与周常模块，并选择三月七引擎。历战余响可设开始日。差分宇宙与货币战争共用本周完成记录。[HSR 托管指南](https://doc.auto-mas.top/docs/script-guide/hsr.html)

  **星铁搬盘后的路径。** 如果游戏在 `D:\Star Rail\Game`，三月七「设置 → 游戏连接 → 游戏路径 → 修改」要选 `D:\Star Rail\Game\StarRail.exe`。误选外层的 `D:\Star Rail\StarRail.exe` 可能会提示找不到 `UnityPlayer.dll`。AUTO-MAS 的「游戏路径」和 Starward 的「重新定位游戏」都选内层文件夹 `D:\Star Rail\Game`。安装目录不同时，先用米哈游启动器打开游戏，再在任务管理器的「详细信息」里右键 `StarRail.exe`，选择「打开文件所在的位置」核对实际路径。

- **原神** 安装并打开一次 BetterGI，在其「启动」页启用「同时启动原神」和「自动进入游戏」，浏览选择游戏客户端，然后退出 BetterGI。新建「BetterGI脚本」，「BetterGI 路径」指向含 `BetterGI.exe` 的目录。账号用「独立配置」，在「任务配置」勾选领取每日奖励、邮件和需要的体力项目。高级设置可从账号页的「配置 BetterGI」进入。队列运行时，BetterGI 根据保存的启动配置打开原神。[BetterGI 托管指南](https://doc.auto-mas.top/docs/script-guide/bettergi.html) · [BetterGI 启动设置](https://www.bettergi.com/quickstart.html)
- **绝区零** 先打开一次 `OneDragon-RuntimeLauncher.exe` 完成初始化，再退出一条龙。新建「ZZZ-OD脚本」，指定包含该启动器的「ZZZ-OD 安装目录」。单账号选「原生」，在实例管理中把目标实例「设为活跃」，「运行实例」选「仅运行当前」，启动器选「集成」或「自动」。在账号页填写实例的 `ZenlessZoneZero.exe` 完整路径，在「任务配置」启用录像店、刮卡、活跃度领奖等日常。需要周常时可在同页设置恶名狩猎计划。「游戏结束后操作」选「无」，一条龙会用实例的路径启动游戏。[原神与绝区零首次配置](hoyo-upstream.md) · [绝区零任务配置](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/frontend/src/views/EditView/User/ZzzOdUserEdit.vue#L575-L605)

## 3. 在 AUTO-MAS 一键运行

1. 打开「调度队列」，点「新建队列」，命名为 `游戏日常`，或编辑现有队列。队列类型选「定时队列」。只想手动启动时，「启动时运行」选「从不」，「定时运行」选「否」，「任务完成后」选「无动作」。
2. 点「添加任务」并逐个选择已配置的托管。可拖动调整顺序。每行的「运行周几」决定整个托管在哪些天运行，包含日常的托管可以勾选全周。
3. 打开「调度中心」，在「选择任务项」下拉框选刚才的队列，确认「本次运行范围」包含要跑的账号，然后点「开始执行」。AUTO-MAS 按顺序执行，并在日志和历史记录展示结果。首次可按各游戏的启动方式单独测试对应托管，再运行整队列。

需要每天定时执行时，把队列的「定时运行」设为「是」，在「定时列表 → 添加定时」设置执行周期和时间，并把该行设为「启用」。AUTO-MAS 需保持运行，桌面类任务需要可用的 Windows 桌面。[AUTO-MAS 队列说明](https://doc.auto-mas.top/docs/task-scheduler.html) · [调度中心启动按钮](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/frontend/src/views/scheduler/SchedulerTaskControl.vue#L140-L164)

## 在 AUTO-MAS 检查和更新组件

打开已经安装的 AUTO-MAS v5.8.0，等待初始化完成。在 Windows 的 Hub 仓库目录运行以下命令注册两个维护任务。自定义过 `-ToolsRoot` 或 `-AutoMasPort` 时沿用原值。

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -MaintenanceOnly
```

1. 在「调度中心」选 **更新情况** 并开始执行。任务按现有托管检查项目版本，在当前运行的日志和历史记录里列出本机版本、上游版本和更新入口。需要定期查看时，可以把这项加到维护队列。
2. 在「托管管理 → 开始更新 → 本机维护」点「通用配置」。在浏览器勾选要更新的项目，可填写代理地址，例如 `http://127.0.0.1:7890`。先点网页的「保存配置」，再回 AUTO-MAS 点「保存配置」结束配置会话。默认项目列表为空。
3. 停止正在运行的相关托管，退出 BetterGI 本体，然后在「调度中心」单独运行 **开始更新**，或将它加到维护队列。各项目会依次执行，结果可以在历史记录查阅。

代理留空时沿用 AUTO-MAS 原有的更新代理。Hub 自己的下载在 AUTO-MAS 代理也为空时沿用当前进程的代理环境。填写覆盖地址后，开始更新会使用它进行 Hub 下载、Git 拉取和 BetterGI 下载，也会保存到所选原版 MFW 托管的更新代理或星铁专项使用的 AUTO-MAS 全局代理。若要让原生更新回到直连，在对应的 AUTO-MAS 更新设置中清空地址。使用本机代理时，确认代理客户端已启动且端口是 HTTP 或混合代理端口。

- **原版 MFW 托管、三月七和 SRA** 使用 AUTO-MAS 已配置的更新源和通道。原版终末地按「MFW 脚本」导入时也走这条路径。[MFW 项目更新](https://doc.auto-mas.top/docs/script-guide/maafw.html#项目更新) · [星铁程序更新接口](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/HSR/api.py#L128-L145)
- **三月七 GitHub 正式版** 遇到 API 限流时，Hub 会从官方发布页读取版本，校验完整 ZIP 的大小和 SHA-256 后更新原目录，保留已有的 `config.yaml` 和包外文件。请先退出三月七和启动器。Mirror 酱、测试版和 SRA 继续使用 AUTO-MAS 原有路径。
- **崩坏 3 Maa_bbb** 的普通导入和「跟随来源目录」托管都可以在维护任务中选择。「更新情况」比较 GitHub 正式版的标签和乐土补丁文件。「开始更新」下载并校验官方 Windows x64 发布包，重新核对包内源码，然后把版本导入原托管。新版源目录保存在工具根目录下，账号、任务队列和已绑定的前置脚本继续使用。维护任务配置的代理也用于 GitHub 下载。
- **BetterGI** 下载和校验 GitHub 正式版安装器，在原目录内升级。任务会在结束后读取 `BetterGI.exe` 的实际版本。[BetterGI 原生安装方式](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/BetterGI/tools/program_update.py#L243-L277)
- **Dot Abyss（点渊）** 由 Hub 自行维护。勾选点渊后会快进拉取 Hub 的 `main`，重装本机运行环境依赖并同步原托管，按项目的 `interface.json` 核对版本。
- **公主连结、崩坏学园 2、NIKKE 和学园偶像大师的 Hub 版本** 先快进拉取当前 Hub 仓库的 `main`，再自动尝试上游更新。NIKKE、崩坏学园 2 和学园偶像大师使用 GitHub 最新正式版及官方 SHA-256，公主连结使用默认分支提交。安装时检查适配器入口和补丁，检查通过后将 MFW 项目同步到原托管。出现「请先修改 Hub 适配后再更新」时，等待 Hub 修复后重试。网络或下载校验失败时单独报错。独立对照托管仍使用固定版本。Hub 切换安装目录后，会将当前用户桌面上直接指向旧目录内 EXE 的快捷方式切换到新版的同名相对路径，保留启动参数。不会自动删除旧目录。[来源目录同步](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/api_service/embedded.py#L394-L518)
- **学园偶像大师 v1.5.4 对照** 创建独立的 MFW 托管并固定在 `v1.5.4`，用于核对 DMM 点击表现。[学偶对照测试步骤](new-mfw-games.md#用-v154-对照测试-dmm-点击)
- **绝区零一条龙、MaaEnd 专项托管、其他自行维护来源目录的项目** 在此任务中显示检查结果。绝区零通过一条龙安装器更新代码，MaaEnd 专项可开启「MaaEnd 程序更新 → 接管更新」，自行维护的来源目录更新后可在对应托管点「立即同步」。[一条龙启动器更新流程](https://github.com/OneDragon-Anything/ZenlessZoneZero-OneDragon/blob/v2.6.1/src/one_dragon/launcher/runtime_launcher.py#L118-L133) · [MaaEnd 专项更新](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaEnd/manager.py#L292-L352)

GitHub REST API 限流时，维护任务会用 GitHub 官方发布页核对各项目的正式版，按提交维护的项目则用 Git 查询。Maa_bbb 和 BetterGI 仍会核对官方包的 SHA-256。终末地在 Windows x64 上使用通用 MFW 稳定版托管时，若 GitHub 查询被限流或 Mirror 酱检查版本时无法连接，维护任务会通过 GitHub 官方发布页核对版本。需要升级时会下载完整包，校验 SHA-256 和项目版本后导入原托管，保留账号和队列。测试版和 CDK 错误不会触发此回退。备用查询也失败时，日志会记录具体原因。看到 `curl 22` 时，请一起查看同一行的 HTTP 状态码。[GitHub 限流说明](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) · [MaaEnd 官方发布页](https://github.com/MaaEnd/MaaEnd/releases)

### 查看 Maa_bbb 补丁冲突日志

如果发行版修改了 `agent/custom/action/ElysianRun.py`，或该文件缺失、补丁锚点不匹配，维护任务会在导入前报错。日志会列出托管、版本、文件路径和可读取的差异。先看 AUTO-MAS「历史记录」里这次「更新情况」或「开始更新」的日志。完整文件也保存在工具根目录的 `maintenance-automas\logs\check` 和 `maintenance-automas\logs\apply`。

要让 Maa_bbb 的每次升级都先经过检查，请把该托管的「项目自动更新」设为「关闭」，以后用「开始更新」执行。AUTO-MAS 自带的项目更新走它自己的流程。[原生自动更新时序](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/embedded_manager.py#L1775-L1786)

### 让 AUTO-MAS 和游戏直连

1. 清空「设置 → 关于 → 更新来源 → 网络代理地址」，点击输入框以外的位置保存。从托盘彻底退出 AUTO-MAS，并退出要验证的游戏及其启动器。v5.8.0 在启动 Runtime 时写入代理变量，已经运行的进程会继续使用原来的环境。[AUTO-MAS 代理注入](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/frontend/electron/services/runtime/runtimeEnv.ts#L153-L195)
2. 在 Windows PowerShell 删除当前会话的代理变量，再从同一个窗口打开 AUTO-MAS。把示例路径换成实际的 `AUTO-MAS.exe`。在安装目录的 `debug\frontend.log` 查看本次启动是否仍出现「已向 Runtime 透传出站代理」。[Runtime 环境继承](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/frontend/electron/services/runtime/client.ts#L416-L423) · [PowerShell 环境变量范围](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.core/about/about_environment_variables?view=powershell-5.1)

   ```powershell
   Remove-Item Env:HTTP_PROXY, Env:HTTPS_PROXY, Env:ALL_PROXY -ErrorAction SilentlyContinue
   $Mas = Join-Path $env:USERPROFILE 'Games\DailyAutomation\AUTO-MAS-v5.8.0\AUTO-MAS.exe'
   Start-Process -FilePath $Mas -WorkingDirectory (Split-Path -Parent $Mas)
   ```

3. 游戏流量仍经过代理客户端时，检查 Windows「网络和 Internet → 代理」中的手动代理和设置脚本，再核对代理客户端的 TUN 或进程分流规则。用连接列表核对具体游戏和启动器进程，需要给其他软件保留代理时，可在代理客户端为这些进程选直连。[Windows 代理设置](https://support.microsoft.com/en-us/windows/experience/connectivity-networking/use-a-proxy-server-in-windows)

Hub 管理的项目可继续使用「开始更新」里的下载代理。使用覆盖代理更新星铁时，Hub 会把该地址保存到 AUTO-MAS 全局设置。希望全局保持空白时，将星铁从这次走代理的维护任务中取消勾选。原版 MFW 的覆盖地址会写入各托管的「项目更新 → 网络代理地址」，可在对应托管清空。[维护代理写入](../core/maintenance.py)

## 可选的 Hub 命令行调度

如果要用 PowerShell 启动任务，Hub 仍提供命令行入口。使用这个入口时，让 AUTO-MAS 中的队列保持手动并停止其他正在运行的队列，避免两个调度同时操作客户端。工具装在自定义目录时，在 Hub 子命令上加 `--tools-root <原安装目录>`。

先用 `plan` 查看 Hub 识别到了哪些托管和设备，再检查和运行。保持 AUTO-MAS 打开。可以先显式指定一款游戏试跑。

```powershell
& .\.venv\Scripts\python.exe .\main.py plan --automas
& .\.venv\Scripts\python.exe .\main.py check --automas honkai3
& .\.venv\Scripts\python.exe .\main.py run --automas honkai3
```

单款验证后，用下面的命令运行全部发现的游戏。计划里显示的托管名来自 AUTO-MAS。可以在命令末尾指定游戏 ID 来限制本次队列。公主连结单独运行时可以省去启动 AUTO-MAS。

```powershell
& .\.venv\Scripts\python.exe .\main.py check --automas
& .\.venv\Scripts\python.exe .\main.py run --automas
$LASTEXITCODE
```

`--automas` 根据实时发现的项目选游戏。尚未配置的项目会在输出里显示，显式指定的游戏缺失时改为报错。游戏 ID 为 `honkai3`、`starrail`、`zzz`、`genshin`、`pcr`、`bhxy2`、`endfield`、`nikke`、`gakumas`、`dotabyss`。

同款游戏有多个托管时，Hub 会列出名称和 ID。可以直接在 AUTO-MAS 整理托管，或在本机 YAML 里只为该游戏填写一个 `script_id`。保留旧配置的有效 ID 或 `user_id` 可继续绑定指定托管或账号。只有改过本机端口才需要传 `--automas-port`，默认为 36163。[查询与手动指定托管 ID](maa-upstream.md#3-查询托管与账号-id)

## 可选的手动配置与诊断

已有 `config.local.yaml` 可继续用 `plan`、`check`、`run`，并省略 `--automas`。手动字段见 [config.local.yaml.example](../config.local.yaml.example)。三月七和 HKA 的独立配置分别参见[三月七说明](https://github.com/moesnow/March7thAssistant/blob/v2026.12.20/assets/agent/skills/march7th-assistant/SKILL.md)和[HKA 命令指南](https://github.com/lolineet/Honkai2Automation/blob/08052330d5294b53b5578416fbbd97c8aca3b180/docs/configuration.md)。

使用内置 `backend: native` 时，安装 Windows 依赖并按游戏采集模板。可在本机 YAML 设定登录窗口或 ADB 设备。以崩坏 3 为例：

```powershell
& .\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
& .\.venv\Scripts\python.exe .\main.py plan --features honkai3
& .\.venv\Scripts\python.exe .\main.py gui honkai3 --debug
```

截图、标注与复制素材的命令见[模板手册](../assets/README.md)。遇到上游失败和超时，先在 AUTO-MAS 调度台或 pcr-script 的 `cache/daily/runs` 查本次记录。可在 Hub 仓库运行以下测试：

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_*.py' -v
```
