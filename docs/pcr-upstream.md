# 公主连结国服上游运行

Daily Clear Hub 可以直接运行 [pcr-script](https://github.com/Gibberer/pcr-script/tree/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a)。上游已有识别素材，使用 Windows x64 和 Python 3.12。以下步骤使用雷电模拟器中已经登录的哔哩哔哩国服客户端（包名 `com.bilibili.priconne`）。把上游脚本与 Hub 装在各自的虚拟环境中。首次运行需联网下载国服静态游戏数据。[上游数据加载实现](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/masterdata.py#L184)

国服资源版本 `202612311512` 更换了静态库的表和列标识。Hub 1.4.15 的公主连结适配器在检测到旧版 `abyss_schedule` 标识时使用[本地映射](../core/pcr_masterdata_schema.json)。映射沿用 pcr-script 的 24 张表及字段类型，按 [autopcr 公开字段对照](https://github.com/cc004/autopcr/blob/main/data/rainbow.json) 更新标识。运行时仍由上游校验数据库、字段和缓存指纹。

## 加入 AUTO-MAS 队列

在 Hub 仓库根目录运行以下命令。安装脚本下载指定提交的源码 ZIP 并核对 SHA-256，解压到 `%USERPROFILE%\Games\DailyAutomation\pcr-script-9ed60dd` 下。已安装的相同提交 Git 工作区也可复用。[GitHub 源码 ZIP 说明](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives)

```powershell
& .\scripts\setup-windows.ps1 -Games pcr
```

1. 使用 16:9 横屏并开启 ADB，在目标模拟器登录一次公主连结 B 服。上游基准为 **960×540**，匹配器会按画面缩放。复用 MaaBH2 的 1280×720 模拟器时，可先保持原尺寸完成单款联调。[上游模板缩放代码](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/templates.py#L78-L108)
2. 在 AUTO-MAS「托管管理」新建「MFW脚本」，导入 `pcr AUTO-MAS project:` 后的目录。控制器选「安卓模拟器」，资源选「哔哩哔哩国服」，绑定模拟器实例。「游戏包名」留空即可，AUTO-MAS 启动模拟器后，pcr-script 会在该实例打开 B 服客户端。
3. 添加并启用一个账号，在「任务队列」应用「基础日常」预设，或通过「添加任务」逐项选择。每项可以单独启用、取消勾选、拖动排序或设置「运行日」。基础预设包含游戏内日程表、任务领奖和非体力礼物。日程表沿用游戏内保存的安排，礼物箱的装备自动分解关闭。准备好后，把托管加入 [AUTO-MAS 调度队列](windows.md#3-在-auto-mas-一键运行)。

在原有托管里，列表中已保存的「公主连结日常」会显示为「公主连结日常（旧版组合）」，原来的勾选继续有效。切换为独立任务时，取消勾选旧版组合，再添加独立条目，避免重复执行。

已通过 Hub 安装的托管，可在 AUTO-MAS 的「开始更新」中勾选「公主连结」，自动更新上游脚本并同步原托管。安装时会迁移已有的活动和战斗状态，历史运行日志仍可在原项目目录查看。此版本的「活动日常」继续使用现有的困难扫荡和领奖选项。「团队战」仍按 A/B/C 阶段的任务描述执行。[AUTO-MAS 维护任务](windows.md#在-auto-mas-检查和更新组件)

任务列表覆盖上游日常指南中的领奖、扫荡、竞技场、调查、探险、活动、塔、团队战和商店等条目。扫荡、购买、消耗材料和高难任务需要主动添加。快捷扫荡可指定游戏内预设，商店购买必须填写商品规则。使用消耗类任务前先核对选项，在托管「运行配置」把「代理重试次数限制」设为 `1` 可避免失败后自动重试。长任务受托管「单次运行时间限制」约束。[pcr-script 任务指南](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/docs/guides/tasks.md)

用剩余体力扫已通关的指定关卡时，在游戏的「冒险 → 快捷扫荡」保存关卡和次数，再在 AUTO-MAS 的「添加任务 → 扫荡与资源」选择「快捷扫荡」，并选相同的预设编号。希望优先做活动或调查时，将「活动日常」「圣迹与神殿调查」排在快捷扫荡前。仅有困难关卡掉落加倍时，上游会用预设 3，请一起核对。[快捷扫荡实现](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/tasks/task_adventure.py#L53-L104)

要买空已开张的限定商店，在「添加任务 → 扫荡与资源」选择「商店购买」，把「购买规则」填为 `{"9":[-1]}`，并把此项排在扫荡任务后。编号 `9` 对应限定商店，`-1` 会选择「全部」分类的所有可购商品，一次批量购入。该操作消耗玛那，并核对购买回执。[pcr-script 商店购买流程](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/tasks/task_shop.py#L77-L205)

运行时使用 AUTO-MAS 当前绑定实例的 ADB 路径和序列号。每项独立写运行记录。部分上游旧任务只提供「执行结束，结果未核验」，详情见 AUTO-MAS 日志和 pcr-script 目录的 `cache/daily/runs/`。

需要在任务结束或失败后保留雷电画面时，可以改用 [保留雷电模式](automas-keep-emulator.md)。

已有托管要显示新任务时，在 Hub 仓库运行下面的命令。自定义过 `-ToolsRoot` 时沿用原安装目录。安装脚本结束后，在 AUTO-MAS 托管启用「跟随来源目录」，点「立即同步」，然后回任务队列添加条目。[AUTO-MAS 来源同步说明](https://doc.auto-mas.top/docs/script-guide/maafw.html)

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -Games pcr
```

### 领取任务奖励和美食嘉年华奖励

在公主连结账号的「任务队列 → 添加任务 → 日常与领奖」选择需要的条目。

- **领取任务奖励**打开主页日程表旁的「任务」，逐个检查「每日」「普通」「称号」页签，收取已完成任务的奖励。「基础日常」预设已包含此项。[pcr-script 任务领奖实现](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/tasks/task_story.py)
- **领取美食嘉年华奖励**是独立选项。任务先检查每日、每周和挑战任务，再切到「奖励」页，从该页的批量领奖入口领取已解锁的等级奖励。主页未显示活动入口时跳过。体力报酬可能进礼物箱，想在同一轮处理时，把嘉年华排在「领取礼物箱」前并选允许领取体力的礼物模式。[国服嘉年华说明](https://www.bilibili.com/opus/1082641017762480217)

### 领取究极炼成奖励

在公主连结账号的「任务队列 → 添加任务 → 日常与领奖」添加「领取究极炼成奖励」。任务从主页进入阿尔凯斯炼金堂并识别角色头上的奖励气泡。遇到剧情会点击右上角的跳过图标，并在跳过确认框中点「确定」。跳过按钮无响应时，会识别对话框右下的粉色箭头，推进台词后再次尝试跳过。成功以领奖回执为准。未解锁入口或当前没有可领取的气泡时会记录跳过。若没能核实回执，运行记录中会保留截图供排查。[炼金堂奖励的官方说明](https://www.bilibili.com/opus/1159455661750222931)

已添加炼金堂或嘉年华领奖的 Windows 托管，在仓库目录运行 `git pull --ff-only` 后重跑对应任务即可。

### 活动困难关卡扫荡

在公主连结账号的「任务队列 → 添加任务 → 挑战与活动」添加「活动日常」，将「活动范围」设为「仅剧情」，并排在「快捷扫荡」前。新剧情活动开放时，脚本会核对一键扫荡列表中的 H-1～H-3 和剩余次数，扫荡还有次数的关卡。三关各三次需要 180 体力和 9 张扫荡券。选择多种活动时，如果前序扫荡或战斗提交后仍有未核实的结果，会暂停后续活动以保留现场。其他识别失败会记录原因，再尝试运行下一类活动。[困难扫荡实现](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/tasks/event_sweep.py#L42-L130) · [活动执行顺序](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/tasks/task_activity.py)

若新剧情活动仍未扫荡，在 AUTO-MAS 本次运行的 `run.worker.log` 或上游运行目录的 `console.log`、`summary.json` 中查找「困难扫荡尚未完整开放/无法定位」「困难关卡剩余次数无法确认」或「体力不足以完成困难批量扫荡」。三关都为 `0/3` 时，日志显示「三个困难关卡今日次数已用完」。

「活动日常」按国服档期检查选中的活动类型，未开放的类型会自动跳过。当前全都未开放时，此项记录「不可用，已跳过」，AUTO-MAS 会继续后续任务。档期显示开放但无法识别入口时，日志会保留失败原因。[上游活动检查](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/tasks/task_activity.py)

活动剧情中的全屏片尾动画可以等待播放和字幕结束。脚本只在打开未读剧情后尝试动画跳过，并核对剧情或活动界面是否返回。「报酬兑换」出现「前往获得一览」时，脚本会处理结算，再核对奖励券余额。已添加「活动日常」的 Windows 托管可以在 Hub 仓库运行 `git pull --ff-only`，然后重跑该任务。

### 复刻活动日常扫荡

在同一账号的「任务队列 → 添加任务 → 挑战与活动」按需启用下列两项。先扫困难关卡可以补充首领挑战券，两项都可排在「快捷扫荡」前。

1. **复刻活动困难关卡扫荡**使用现有体力和扫荡券。地图式复刻先选择「困难」，优先尝试右上角「扫荡」。旧版列表可能将地名与困难标记分成两行，任务会核对同一条记录的关卡名、难度和剩余次数。勾选后如果列表底部有行被裁切，会用页脚的预计券消耗核对总次数，再打开确认页逐关核对关卡、难度和次数。能核实的关卡先批量处理，剩下的逐个检查。批量确认与计划不一致时，取消后逐关核对。列表式复刻沿用原有的困难关卡批量扫荡。先在游戏里打到三星以解锁扫荡。
2. **复刻活动非常困难首领扫荡**适用于带首领挑战券的旧制复刻。游戏详情使用「高难」或 `VERY HARD` 标识，单次扫荡按钮可能显示「击破1只」。游戏开放扫荡且票券足够时，任务会核对当日次数和单次消耗。新版剧情活动按国服规则取消了首领扫荡。[国服活动改版说明](https://www.sina.cn/news/detail/5279970805942965.html) · [旧制复刻规则示例](https://www.sina.cn/news/detail/5363712602671939.html)

「星光公主 Re:M@STER！」这类有前后篇的地图式复刻会先处理「去后篇」引导，再在当前篇章扫荡困难关卡、检查高难首领，随后切换另一篇重复。切换后会核对方向相反的切换横幅，整屏识别漏读时会局部重读横幅。希望一起扫荡时，在「活动日常 → 活动范围」选择包含**复刻**的范围，默认范围已包含。想单独控制困难关卡或高难首领时，启用上面的独立任务，并在「活动日常」里选仅剧情或其他不含复刻的范围。若已扫过一篇，另一篇需要核实独立可扫次数。对本期明确识别为另一只首领的详情，也可通过启用的单次按钮及 30 张首领挑战券、1 张扫荡券的预览核实。首领尚未解锁扫荡时会记录原因并跳过。[本期复刻公告](https://www.sina.cn/news/detail/5372742100059291.html)

已有托管可在 AUTO-MAS 运行「开始更新」，勾选「公主连结」，同步后重跑「活动日常」或独立扫荡任务。首次添加任务时，可按[安装说明](#加入-auto-mas-队列)导入。

如果困难关卡扫荡后出现「扫荡结果」，任务会关闭结算弹窗，再核对详情上的剩余次数。AUTO-MAS 运行时会记录批量勾选、消费预览、提交和高难首领的处理结果，可在 `run.worker.log` 搜索「复刻批量扫荡」或「复刻高难首领」。上游运行目录的 `tasks\001-campaign_clean\revival` 可能还会保存 `revival_bulk_selector.png` 或 `revival_bulk_fallback.png`。

没有开放复刻时，两项都自动跳过，队列继续。遇到无法核对的界面时，查看 `run.worker.log` 的任务原因，以及 pcr-script 对应运行目录下的 `current.png` 或任务截图。

### 查看一次托管失败的原因

新版「执行游戏内日程表」会在书页里上下查找「交给可可萝」分区的完成数。顶部「来自可可萝的通知」有自己的计数。脚本核实到「交给可可萝」的未完成进度后，才会点「一键自动」。已有的独立日程表托管只需在 Hub 仓库运行 `git pull --ff-only`，然后重跑此任务。若数量仍无法核实，打开日程表并向下滚动，确认「交给可可萝」分区存在。[上游的日程表分区说明](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/docs/game-knowledge/shop-quests.md#日程表)

结算时如果列表滑动未确认，脚本会用已识别的滚动条尝试恢复视图；界面暂时无法滚动时会继续等待结算。完成情况仍以实际读取到的「交给可可萝」计数为准。

账号汇总只显示「停在 `DailyClearPcrRun`」时，打开 AUTO-MAS「历史记录」对应的运行详情，从附件打开 `run.worker.log`。搜索 `公主连结运行失败`、`失败原因`、`pcr-script` 或 `[Agent:`。运行结束后，详细日志通常会归档到 AUTO-MAS 安装目录的 `history`。磁盘上的附件可能按数字编号。[AUTO-MAS 日志归档](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/core/history.py#L435-L489)

Hub 在日常成功结束后清理当前安装的 `cache/daily/runs/`，升级迁移时也会检查上一安装目录。只删除状态和报告都表明成功的日常记录，含正常跳过以及 Hub 已接受的旧版单项 `finished`。失败、部分完成、异常现场、运行中和无法判定的记录均保留。配置、任务进度和游戏数据库不受影响。

如果本轮已启动上游脚本且发生错误，可以在安装输出中 `pcr project:` 对应的目录下打开 `cache/daily/runs/`，查看对应时刻的 `console.log` 和 `summary.json`。用默认安装目录时，可用 PowerShell 读最近一份 `console.log`。[pcr-script 运行记录](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/run_session.py)

```powershell
$Tools = Join-Path $env:USERPROFILE 'Games\DailyAutomation'
$Install = Get-Content (Join-Path $Tools 'pcr-automas\local.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$Log = Get-ChildItem (Join-Path $Install.pcr_root 'cache\daily\runs') -Recurse -File -Filter 'console.log' -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
if ($Log) { $Log.LastWriteTime; Get-Content -LiteralPath $Log.FullName -Tail 30 -Encoding UTF8 }
```

如果客户端停在标题动画，先看 `console.log` 里有没有 `活动日程`，以及同一运行目录的 `events.jsonl` 是否已记录「进入游戏首页」。pcr-script 在开始识别首页前会先读取国服活动数据库。启动时报「未返回最终 JSON 报告」时，可在 `run.worker.log` 搜索「pcr-script 错误」，或查看上游运行目录 `incident-*\details.json` 的 `exception` 字段。[pcr-script 启动顺序](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/runtime.py#L194-L211)

已有托管可在 AUTO-MAS 运行「开始更新」，勾选「公主连结」。安装步骤会尝试继承旧安装的国服活动数据库缓存。上游仍按原有规则验证缓存，并在需要时联网更新。单独重跑一项公主连结任务后，可用下面的命令读取本机适配器日志。

```powershell
Get-Content (Join-Path $env:LOCALAPPDATA 'DailyClearHub\pcr-automas.log') -Tail 40 -Encoding UTF8
```

## 可选的命令行调度

Hub 命令行使用已授权且安装了 B 服的唯一在线设备，按默认组合执行三项日常。

```powershell
& .\.venv\Scripts\python.exe .\main.py plan --automas pcr
& .\.venv\Scripts\python.exe .\main.py check --automas pcr
& .\.venv\Scripts\python.exe .\main.py run --automas pcr
```

查找 ADB 时，Hub 会优先使用同一工具目录下的 `platform-tools\adb.exe`，随后检查 PATH、Android SDK 和雷电 9 常用安装位置。可用 `adb devices -l` 查看已授权设备。若多个设备安装了 B 服，只保留目标设备在线，或在本机配置设置 `games.pcr.adb_serial`。工具装在其他目录时，在各子命令加 `--tools-root <目录>`。自定义日常任务可以沿用下面的手动配置。

## 手动安装与任务配置

```powershell
$PcrRoot = 'C:\Tools\pcr-script'
if (-not (Test-Path $PcrRoot)) {
    New-Item -ItemType Directory -Force (Split-Path -Parent $PcrRoot) | Out-Null
    git clone https://github.com/Gibberer/pcr-script.git $PcrRoot
} else {
    git -C $PcrRoot fetch origin
}
git -C $PcrRoot checkout --detach 9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a
py -3.12 -m venv (Join-Path $PcrRoot '.venv')
$PcrPython = Join-Path $PcrRoot '.venv\Scripts\python.exe'
& $PcrPython -m pip install -r (Join-Path $PcrRoot 'requirements.txt')
& $PcrPython -m pip check
$PcrConfig = Join-Path $PcrRoot 'daily_config.yml'
if (-not (Test-Path $PcrConfig)) {
    Copy-Item (Join-Path $PcrRoot 'runtime_defaults.yml') $PcrConfig
}
notepad $PcrConfig
```

在雷电模拟器中把游戏画面设为横屏 **960×540**，重启后登录并进入游戏首页。以下命令检查 ADB 设备与国服包名。修改安装路径和序列号为你本机的值。

```powershell
$LdRoot = 'C:\leidian\LDPlayer9'
$Adb = Join-Path $LdRoot 'adb.exe'
& $Adb devices -l
& $Adb -s emulator-5554 shell pm path com.bilibili.priconne
```

推荐按设备序列号绑定，修改上游 `daily_config.yml` 中的 `Extra`、`Gift` 和 `Task`。示例使用已保存的游戏内日程表、领取任务奖励与非体力礼物，关闭自动分解装备。

```yaml
Extra:
  dnpath: ''
  adb_path: 'C:/leidian/LDPlayer9/adb.exe'
  adb_serial: 'emulator-5554'
Gift:
  auto_dismantle: false
Task:
  1:
    - [schedule]
    - [get_quest_reward]
    - [get_gift, true]
```

首次使用前检查游戏中已保存的「日程表」。添加快捷扫荡、商店购买、角色强化等任务时，按上游任务指南核对预设、体力和货币设置。若使用雷电窗口驱动，可填写 `Extra.dnpath`，并只打开目标 0 号实例。上游命令从这一实例启动游戏，并使用第一个可见实例进行操作。[上游命令行指南](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/docs/guides/command-line.md) · [上游任务指南](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/docs/guides/tasks.md)

## 使用手动配置运行

在 Hub 的 `config.local.yaml` 合并以下设置。

```yaml
games:
  pcr:
    enabled: true
    backend: pcr_script
    executable: 'C:/Tools/pcr-script/.venv/Scripts/python.exe'
    project_dir: 'C:/Tools/pcr-script'
    pcr_config: 'C:/Tools/pcr-script/daily_config.yml'
    timeout_sec: 1800
```

在 Hub 仓库根目录运行。

```powershell
& .\.venv\Scripts\python.exe .\main.py check pcr
& .\.venv\Scripts\python.exe .\main.py run pcr
if ($LASTEXITCODE -ne 0) { Write-Warning '请检查上游的 cache\daily\runs 记录。' }
```

Hub 会读取上游最终 JSON 报告，并逐项展示状态。`complete`、`already_complete` 和 `unavailable` 是上游可核实的结论。`finished` 表示上游动作执行结束但缺少完成核验，常见于旧版快捷扫荡任务。出现识别、部分失败或超时时，查看上游目录里的 `cache/daily/runs/`，其中有任务报告和日志。[上游日常结果](https://github.com/Gibberer/pcr-script/blob/9ed60dd67d8de750e28c31d8ba4255fa45ce2d9a/pcrscript/runtime.py)
