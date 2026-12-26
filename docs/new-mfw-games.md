# NIKKE 国际服、学园偶像大师和 Dot Abyss

## 下载和添加托管

在 Windows 的 `daily-clear-hub` 仓库根目录运行。已有的 AUTO-MAS 会继续使用原安装路径。安装时用过 `-ToolsRoot` 的话，传入同一个目录。

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -Games nikke,gakumas,dotabyss
```

可以只传入需要的游戏 ID。NIKKE 的 NKAS 托管由安装脚本自动注册。学园偶像大师和 Dot Abyss 在 **AUTO-MAS → 托管管理 → 新建托管 → MFW 脚本** 导入。等「运行环境」准备好，再添加账号和任务。单个托管验证成功后，从现有「调度队列」点「添加任务」加入队列。[AUTO-MAS MFW 配置指南](https://doc.auto-mas.top/docs/script-guide/maafw.html)

## NIKKE 国际服

NIKKE 国际服使用开源 [NIKKEAutoScript（NKAS）](https://github.com/megumiss/NIKKEAutoScript) 的 Windows 完整包。AUTO-MAS 触发一轮运行，NKAS 根据自己的实例配置执行已启用且到期的任务，随后退出，把控制交还队列。已经完成或尚未到运行时间的项目会按 NKAS 的日程跳过。[NKAS v1.2.1 发布包](https://github.com/megumiss/NIKKEAutoScript/releases/tag/v1.2.1)

1. 在仓库目录运行以下命令。它会安装 NKAS，启动或连接 AUTO-MAS，并自动注册 **NIKKE 国际服（NKAS）** 和默认账号。AUTO-MAS 首次初始化需要等待。NKAS 安装目录须使用 ASCII 字符，必要时用 `-ToolsRoot 'C:\Tools\DailyAutomation'`；如果 AUTO-MAS 使用自定义本机端口，传 `-AutoMasPort`。需要 UU 时，安装命令加 `-WithUu`。[Windows 自带 tar.exe 支持的格式](https://learn.microsoft.com/en-us/windows/tar/)

   ```powershell
   git pull --ff-only
   & .\scripts\setup-windows.ps1 -Games nikke
   ```

2. 在 **AUTO-MAS → 托管管理 → NIKKE 国际服（NKAS）→ NKAS 本机实例**，点账号页右上角的 **「通用配置」**。它会打开 NKAS 的本机网页。首次创建名为 `nkas` 的实例，选「国际服」并连接客户端。在 NKAS 的「调度设置」逐项启用所需的邮件、前哨收益、派遣和任务领奖等项目，点网页的「保存」，再回 AUTO-MAS 点「保存配置」结束会话。日常由 AUTO-MAS 调度，NKAS 配置页无需手动启动任务。该实例的 NKAS「串行模式」需关闭。[NKAS 配置指南](https://github.com/megumiss/NIKKEAutoScript/wiki/Configuration-Guide)

   - **Windows 客户端**在 NKAS 选「Windows (PC端) → PC 端设置 → 游戏客户端 → 国际」，选择检测到的安装，或填写官方 `Launcher\nikke_launcher.exe` 的完整路径和游戏路径。先手动登录一次，使用简体中文界面，以管理员权限运行 AUTO-MAS。保持 AUTO-MAS 通用托管里的游戏启动开关关闭。NKAS 会在有需要运行的任务时自行打开启动器并点启动，启用 UU 时会先加速。Google 登录失效或出现验证码时，在官方启动器恢复登录后重试。[NKAS Windows 配置](https://github.com/megumiss/NIKKEAutoScript/wiki/Quick-Installation-Guide.zh-CN) · [NKAS 启动实现](https://github.com/megumiss/NIKKEAutoScript/blob/v1.2.1/module/device/win/app_control.py#L199-L259)
   - **安卓模拟器**先启动已登录的模拟器实例，在 NKAS 里填写其实际 ADB 序列号，资源选「国际服」。简体中文覆盖较完整，ADB 英文仅覆盖部分任务。运行前保留模拟器在线。[模拟器配置指南](https://github.com/megumiss/NIKKEAutoScript/wiki/Usage-Guide-Emulator.zh-CN)

3. 在 AUTO-MAS「调度队列 → 添加任务」加入 **NIKKE 国际服（NKAS）**。之后从同一个「通用配置」入口修改 NKAS 的任务开关。单轮结果在 AUTO-MAS 历史记录查看，识别、登录和设备细节在 NKAS 项目的 `log` 目录。若首次安装等待 AUTO-MAS 初始化超时，等应用打开后重跑同一条安装命令。[AUTO-MAS 通用托管](https://doc.auto-mas.top/docs/script-guide/general.html)

**日常成功后关闭游戏**。已安装的用户先 `git pull --ff-only`，再重跑 `& .\scripts\setup-windows.ps1 -Games nikke`。原来使用 UU 时可加 `-WithUu`，自定义安装目录时沿用 `-ToolsRoot`。在 AUTO-MAS 的「NKAS 本机实例 → 通用配置」打开已配置的 `nkas` 实例，选「NKAS设置 → 优化设置 → 当任务队列清空时 → 关闭游戏」。在 NKAS 网页点「保存」，再回 AUTO-MAS 点「保存配置」。本轮有游戏任务且执行成功时，NKAS 会关闭游戏。Windows 下同时关闭 NIKKE 启动器，可以在 AUTO-MAS 日志里找 `Game stop success` 和 `Launcher stop success`。ADB 下模拟器继续运行。[NKAS 优化设置](https://github.com/megumiss/NIKKEAutoScript/wiki/Configuration-Guide.zh-CN#优化设置) · [NKAS 关闭流程](https://github.com/megumiss/NIKKEAutoScript/blob/v1.2.1/main.py#L741-L767)

「重启设置」是 NKAS 内置的客户端维护任务，默认强制启用。在连续调度中到期会重开客户端，部分异常也会触发它。日志如果只列出 `Restart` 的下次执行时间，表示它仍在计划中。[NKAS 重启设置](https://github.com/megumiss/NIKKEAutoScript/wiki/Configuration-Guide.zh-CN#15-重启设置) · [异常重启流程](https://github.com/megumiss/NIKKEAutoScript/blob/v1.2.1/main.py#L173-L186)

若 UU 已加速但 NKAS 报 `Launcher path must be specified`，进入该账号的「通用配置 → nkas → PC 客户端」，在「启动器路径」选中实际安装的 `nikke_launcher.exe`，然后保存。已选择「国际」时仍需指定启动器路径。AUTO-MAS 的失败摘要会显示启动检查的结果。适配器的 `nikke-automas\logs` 下，`run-*.log` 是运行记录，同一时间的 `child-*.log` 是 NKAS 子进程输出。用 Windows PowerShell 读取日志时带上 `-Encoding UTF8`。[NKAS 路径配置](https://github.com/megumiss/NIKKEAutoScript/wiki/Quick-Installation-Guide.zh-CN#4-选择游戏路径)

运行时，在 AUTO-MAS「调度中心」打开当前运行面板的「日志」，点「保持最新」。这里会同步 NKAS 的任务阶段、识别到的控件点击和报错等 INFO 及以上消息。运行结束后，从「历史记录」打开本次日志。[AUTO-MAS 调度日志面板](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/frontend/src/views/scheduler/index.vue#L111-L123)

如果鼠标移到了按钮但游戏没响应，先核对「鼠标控制方案」。NKAS v1.2.1 将 `pyautogui` 和 `postmessage` 都标为「已被屏蔽」。`PrintWindow` 是截图方式，切换它只影响画面采集。[NKAS v1.2.1 设置说明](https://github.com/megumiss/NIKKEAutoScript/blob/v1.2.1/module/config/i18n/zh-CN.json#L568-L579) · [上游点击无响应报告](https://github.com/megumiss/NIKKEAutoScript/issues/295)

继续使用 PC 客户端时，可以在 NKAS 自带的「常用工具 → 虚拟鼠标驱动」确认驱动已安装。随后退出独立 NKAS，在 AUTO-MAS 的「通用配置 → nkas → PC 客户端 → PC 端设置」选择 **`driver（驱动级前台模式）`** 和 **`cursor（光标直定位）`**，先点网页「保存」，再点 AUTO-MAS「保存配置」。驱动级模式是上游的测试功能。保持游戏窗口在前台，先单独试跑「收获」。也可以使用 NKAS 的安卓模拟器配置。[NKAS 驱动配置](https://github.com/megumiss/NIKKEAutoScript/wiki/Quick-Installation-Guide.zh-CN#2-安装虚拟鼠标驱动) · [模拟器配置](https://github.com/megumiss/NIKKEAutoScript/wiki/Usage-Guide-Emulator.zh-CN)

日志里的 `Click ... @ MAIN_GOTO_REWARD` 表示尝试打开前哨收益，`Click ... @ RECEIVE` 表示尝试点击领取。用后续画面或 `Defence Reward have been received` 核对结果。如果游戏仍无响应，保留最后几行点击日志和当时的画面。[NKAS 收获流程](https://github.com/megumiss/NIKKEAutoScript/blob/v1.2.1/module/reward/reward.py#L16-L56)

## 学园偶像大师

在 AUTO-MAS「开始更新 → 本机维护 → 通用配置」勾选原有的「学偶」托管，保存后运行「开始更新」。Hub 会安装上游正式版并沿用原托管的账号、任务队列和 DMM 或 UU 启动设置。普通版和 UU 版都会把 PC 鼠标恢复为 `v1.5.4` 使用的 `SendMessageWithCursorPos`，同步后核对运行副本。若上游改用未知的鼠标方式，安装会在同步前停止。[AUTO-MAS 维护任务](windows.md#在-auto-mas-检查和更新组件)

1. 首次配置时导入 `gakumas:` 后面的 MaaGakumasu 目录。[Windows 发布包](https://github.com/SuperWaterGod/MaaGakumasu/releases/tag/v1.7.1)
2. **安卓日服**选「模拟器」和「官服」，使用插件汉化时改选「插件版汉化」。绑定已登录的实例，游戏包名填 `com.bandainamcoent.idolmaster_gakuen`。上游主要在 MuMu 12 测试，推荐 `1280×720`、`240 DPI`。将「启动游戏」放在队列前面，处理登录后的弹窗。[适配说明](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.6.0/README.md) · [安卓启动节点](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.6.0/assets/resource/base/pipeline/StartUp.json#L15-L50)
3. **DMM 日服**选「PC」和「DMM」，以管理员权限打开 AUTO-MAS。「PC 游戏启动方式」选「由脚本自身控制游戏」，新版也可能显示「使用其他方式启停游戏」。配置 DMM 快捷方式或 UU 加速后启动。把 MaaGakumasu 自带的「启动游戏」放在普通任务的第一项，进入主页并处理登录后的弹窗。使用插件汉化时选「DMM插件汉化版」。[快捷方式配置](#从-auto-mas-启动-dmm-游戏) · [UU 启动配置](#学园偶像大师和-dot-abyss) · [进入主页流程](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.6.0/assets/resource/base/pipeline/StartUp.json)
4. 日常可以先加「收取活动费」「领取奖励」，再按需加「安排工作」「社团活动」「每日挑战」和「每周免费初星包」。使用上游「一键日常」预设时，留意其中的好友扭蛋和金币兑换选项。[一键日常预设](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.6.0/assets/tasks/preset.json#L1-L76)

使用自动培育时，`v1.6.0` 内置初始数据库。想下载卡牌等图标并更新数据库，可在队列里把「更新数据库和素材」放在培育任务前再启用。培育默认使用「精简模式」。需要切换出牌策略或生成回放时，在培育任务的设置中关闭「精简模式」。[上游培育更新](https://github.com/SuperWaterGod/MaaGakumasu/releases/tag/v1.6.0)

### 商店促销弹窗

如果「扭蛋兑换」停在 `ShoppingCoinGachaClick`，后续任务又停在 `ReturnHome`，先查看历史记录中的失败截图。若商店被促销弹窗遮挡，在「开始更新」勾选原有的「学偶」托管并执行一次，即使版本号相同也会安装补丁。DMM 版会优先匹配底部中央的圆形关闭按钮，关闭后继续原任务。若弹窗样式变化导致识别失败，请保留截图以便核对。

### 用 v1.5.4 对照测试 DMM 点击

1. 在 Windows 的 `daily-clear-hub` 仓库根目录拉取 Hub 的维护脚本。

   ```powershell
   git pull --ff-only
   ```

2. 重新打开「托管管理 → 开始更新 → 本机维护 → 通用配置」。只勾选 **「学园偶像大师 v1.5.4（对照）」**。平时通过 UU 启动时选 **「学园偶像大师 v1.5.4（UU 对照）」**。先在网页点「保存配置」，再回 AUTO-MAS 保存，然后运行一次「开始更新」。这会安装固定的 `v1.5.4` 并在「托管管理」新增独立的 MFW 托管。[MaaGakumasu v1.5.4 正式发布包](https://github.com/SuperWaterGod/MaaGakumasu/releases/tag/v1.5.4)
3. 在对照托管里添加账号。两边选 `PC` 和相同的 `DMM` 资源，使用同一个已登录的 DMM 游戏窗口，以及相同的窗口尺寸和权限。保留各版本默认的鼠标和截图方式。单测点击时，可以提前打开游戏，让两边接管窗口。需要对照 UU 启动时，在含 UU 的对照托管填写同一游戏条目和启动选项。
4. 两边只勾选「社团活动」，关闭该任务的「启用捐赠物品」和「启用请求物品」。从游戏主页依次执行两边的托管，观察右下角菜单是否真的打开。第一轮结束后先回到主页，再执行另一轮。历史记录和 `run.worker.log` 可核对脚本版本、控制器和失败节点。两个版本都识别到菜单而只有 `v1.5.4` 能点开时，差异更可能来自 MaaGakumasu 的输入方式或自动化流程。若两个版本都点不开，游戏更新和共同的运行环境都仍有可能。[社团菜单流程](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.5.4/assets/resource/base/pipeline/Society.json#L2-L49) · [v1.5.4 PC 控制器](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.5.4/assets/interface.json#L23-L36) · [v1.6.0 PC 控制器](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.6.0/assets/interface.json#L23-L36)

### DMM 版在「关闭游戏」失败

如果日常已经完成，最后一项报「停在 Shutdown」，先停止当前托管，再通过「开始更新」更新学偶。控制器仍选「PC」，资源选「DMM」或「DMM插件汉化版」，把「关闭游戏」留在普通任务队列最后。Hub 会给 DMM 资源添加关闭补丁，由 MaaFramework 结束当前绑定窗口对应的游戏进程。[上游 Shutdown 定义](https://github.com/SuperWaterGod/MaaGakumasu/blob/v1.6.0/assets/resource/base/pipeline/Shutdown.json#L2-L12) · [MaaFramework 的 Win32 关闭实现](https://github.com/MaaXYZ/MaaFramework/blob/v5.16.1/source/MaaWin32ControlUnit/Manager/Win32ControlUnitMgr.cpp#L337-L368)

## Dot Abyss

当前接入面向 Windows 上的**日文 DMM 客户端「ドットアビス」和「ドットアビスX」**。首次从 DMM GAMES PLAYER 登录游戏并完成引导。每项任务开始前会检查 AUTO-MAS 绑定的游戏窗口，并将客户区调整为 `1280×720`。截图仍有轻微偏差时，识别兼容 `720` 像素高、宽 `1275` 至 `1285` 像素的客户区。任务中途若超出这个范围，脚本会将原绑定窗口恢复到 `1280×720`，等新截图确认尺寸后继续当前步骤。启动、领奖和战斗在本机识别截图，无需配置多模态模型。

Dot Abyss 从 2.0.0 起由 Hub 独立维护。已有托管在 AUTO-MAS「开始更新 → 本机维护 → 通用配置」勾选「点渊」后运行更新，沿用原有账号、任务队列和酒馆设置。普通版、UU 版及酒馆前置共用安装目录下的 `dotabyss-runtime` 环境，通过 MaaFramework 控制游戏窗口。更新后无需保留旧版独立项目，安装程序会保留原有文件。[AUTO-MAS 维护任务](windows.md#在-auto-mas-检查和更新组件)

1. 导入 `dotabyss AUTO-MAS project:` 对应的适配器目录。控制器选「DMM 游戏窗口」，资源选「日文 DMM 客户端」。「PC 游戏启动方式」选「由脚本自身控制游戏」，并配置 DMM 快捷方式或 UU 加速后启动。在「基本信息」打开「跟随来源目录」，更新 Hub 并重跑安装脚本后点「立即同步」。[快捷方式配置](#从-auto-mas-启动-dmm-游戏) · [UU 启动配置](#学园偶像大师和-dot-abyss)
2. 「每日战斗」和「基础领奖」预设都以「清理启动弹窗」为第一项。它在 DMM 或 UU 启动游戏之后处理音声确认、登录奖励及公告，识别到主城后才继续本轮日常。已有队列同步后，在「添加任务」勾选「清理启动弹窗」，将它移至普通任务第一项。
3. 「每日战斗」依次运行探索任务、势力任务、迎击战和活动清体力。探索平日左右查找绿色石头奖励。遇到「探索クエストイベント詳細」时会关闭详情并继续，返回主城时也会处理。首次进入时若出现奖励委托提示或无法确认列表，会跳过探索。列表可操作后，只从右向左刷带「キャンペーン」标识的委托。识别到奖励委托出现提示时，会关闭提示并重新检查最右侧。势力任务或迎击战败北后会在日志报错并结束本项，队列继续执行后续任务。进入战斗后会开启关闭的 AUTO，并将 1 倍速切到 2 倍速。

   「主线清体力」可单独勾选，不包含在「每日战斗」中。刷主线时请取消「活动清体力」，避免活动先耗尽体力。目标为 Very Hard 第九章第 2 图「記憶の残響」，每次消耗 40 体力。先处理左下角发生中的额外 Boss，扫荡中触发 Boss 时也会优先处理，再按剩余体力继续。主线和 Boss 均需已解锁扫荡，不自动补充体力。

   「活动清体力」从进入任务页时显示的横幅开始，先左后右检查，两边都没有符合条件的活动才翻到下一页。已结束的活动会跳过，只刷第一个符合条件的战斗活动。首次进入剧情活动时会翻完引导并关闭，随后进入「イベントステージ」的 Hard 页。仅使用现有体力，已通关且可扫荡时选择最大次数。体力不足时也会检查左侧「イベントミッション」的每日和期间限定奖励。扫荡后若自动回到 Normal 页，体力耗尽时直接进入活动任务领奖，仍有体力时先切回 Hard 核对可刷关卡。没有独立困难页签的镜影回廊继续使用原来的体力关卡。
4. 「基础领奖」预设包含领取礼物、领取角色礼物和领取任务奖励。「领取礼物」检查礼物箱。「领取角色礼物」会拖动主城地图，逐个领取角色头上的黄色礼物，找不到时跳过。已有队列可在「添加任务」中单独加入「领取角色礼物」。也可以添加「领取挂机奖励」和「领取每日免费礼包」。四项战斗日常从入口、出击或扫荡直到结算，均共用装备自动分解处理。战斗和挂机领奖会核对并确认游戏按现有自动分解规则列出的装备。免费礼包会核对价格为 0 DMM 点数。
5. 日常结束后要退出游戏时，在普通任务队列末尾添加「关闭游戏」。确认游戏处于可用状态后，MaaFramework 会结束当前托管绑定窗口对应的游戏进程。[MaaFramework 的 Win32 关闭实现](https://github.com/MaaXYZ/MaaFramework/blob/v5.16.1/source/MaaWin32ControlUnit/Manager/Win32ControlUnitMgr.cpp#L337-L368)

**酒馆日常**。在「运行前设置」启用「酒馆日常」，放在 DMM 或 UU 启动之后。酒馆用本地截图识别卡牌、增益和可用角色，完成一次五轮免费营业。营业次数增加活动期间，出现剩余 1 次的提示时选择「スキップ」，核对活动标记和 1/1 后确认跳过，再点「次へ」完成结算。付费再营业提示仍会取消。第 4 轮仍缺增益时，任务内关闭并重新启动同一游戏版本，最多重开 3 次。达到上限后继续完成最后一局。

第 2 轮使用 +5% 卡牌后，和第 3～5 轮一样，按角色缺少的增益挑选补增益技能。第 2 轮使用 +10% 或 +80% 卡牌后选右下。加分时按右上、中上、左上的顺序挑选可用技能。每个角色的技能在同一局内只能使用一次。上排加分技能用完时，从左下和右下可用的加分技能中选择预计加分较高的。

重开沿用已识别的 DMM 官方启动链接，也可自动查找桌面上对应版本的快捷方式。使用自定义位置或仅用 UU 启动时，如果无法自动找到 DMM 快捷方式，可在「酒馆重开设置」填写对应版本的 `.url` 或 `.lnk` 路径。AUTO-MAS 会在酒馆结束后绑定当前游戏窗口，普通任务和队尾的「关闭游戏」可以照常执行。

**游戏更新维护**。识别到游戏内服务器维护页面时，本项和后续像素深渊任务（包括「关闭游戏」）均按成功跳过，AUTO-MAS 日志会写明「因游戏更新维护跳过」。下一次托管重新检查游戏画面。

**网络超时重试**。启动、酒馆、领奖、战斗和返回主城时，遇到带有通信提示和黄色「リトライ」按钮的系统弹窗，脚本会点击重试，等弹窗关闭后继续当前步骤。弹窗持续显示时，每隔至少 3 秒重新识别并点击，单次弹窗最多点击 5 次。连续失败时停止当前步骤并记录原因。等待弹窗关闭的时间不计入步骤超时，任务总时限仍然生效。

**403 恢复**。启动、领奖和战斗共用 403 弹窗识别。触发后暂停点击，等 60 秒后关闭当前游戏，结束本次尝试。启用上面的 DMM 或 UU 启动前置，并将托管「运行配置 → 代理重试次数限制」设为至少 `2`。这样还有剩余尝试时，AUTO-MAS 会通过前置任务启动游戏，绑定新窗口后按队列重新执行。保持按控制器规则自动匹配游戏窗口。[AUTO-MAS 重试与启动前置](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/tools/embedded/runner_task.py)

## 从 AUTO-MAS 启动 DMM 游戏

以下步骤使用 DMM 官方快捷方式。加速和启动也可以交给同一个 UU 前置任务。[UU 启动配置](#学园偶像大师和-dot-abyss)

1. 登录 DMM GAMES PLAYER，在「マイゲーム」找到对应的已安装游戏，点卡片的 **「︙ → ショートカット作成」**。用生成的桌面快捷方式试开一次，确认能打开游戏本体。只打开游戏详情页时，在 DMM 更新并重新创建快捷方式。[DMM 快捷方式说明](https://support.dmm.com/dlsoft/article/47380) · [旧快捷方式的处理](https://support.dmm.com/games/article/48363)
2. 已有托管在 Windows 的仓库目录运行以下命令。已使用 UU 的托管给安装命令加上 `-WithUu`。有自定义 `-ToolsRoot` 时沿用原值。

   ```powershell
   git pull --ff-only
   & .\scripts\setup-windows.ps1 -Games gakumas,dotabyss
   ```

3. 在当前托管的「基本信息」开启「跟随来源目录」，点「立即同步」。进入账号的「任务队列 → 添加任务」，添加并勾选 **「启动 DMM 游戏」**。AUTO-MAS 会尝试在桌面找到游戏的官方快捷方式，可以先留空「DMM 游戏快捷方式完整路径」。如果找不到或桌面有多个副本，填写该快捷方式的完整 `.lnk` 或 `.url` 路径。
4. 如果同时使用 UU 加速和 DMM 快捷方式，保持「UU 加速后启动 DMM 游戏」关闭，在前置任务区按 **「切换网易 UU 加速」→「启动 DMM 游戏」** 排序。学园偶像大师的普通任务先执行「启动游戏」。配置好后，可关掉游戏本体再试跑一次。AUTO-MAS 会等待对应游戏窗口出现，已打开的游戏窗口可直接复用。保持桌面解锁。DMM 重新登录、需要确认的更新、首次引导等提示应在官方客户端处理后重试。[AUTO-MAS 前置任务执行顺序](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/tools/embedded/runner_task.py#L873-L889)

## 可选的 UU 加速

在 Windows 安装并登录**网易 UU 客户端**。先在 UU 为每款游戏手动成功加速一次，记下搜索结果中的完整卡片名称。按你用的客户端选 UU 条目，例如 NIKKE 国际服电脑端、模拟器或日服 DMM。Dot Abyss 请在你自己的 UU 游戏库里确认有对应的 DMM 条目并能正常加速。[UU 加速和游戏启动说明](https://uu.baike.netease.com/zhinan/53.html)

在 Hub 仓库根目录运行，也可以只列需要 UU 的游戏。自定义过 `-ToolsRoot` 时沿用原值。

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -Games nikke,gakumas,dotabyss -WithUu
```

### NIKKE 国际服

安装时加 `-WithUu`，脚本会启用 NKAS 托管的加速选项。在输出的 `nikke adapter settings:` 对应 `nikke.json` 中填写 `uu.game` 为卡片全名。需要核对区服可填 `uu.region`。UU 未打开且安装目录无法自动查找时，再填 `uu.exe` 字段为 `uu.exe` 或 `uu_launcher.exe` 的完整路径。UU 确认加速成功后，托管才会运行 NKAS。想关掉时，在托管的「脚本参数」删除 `|` 前面的 `--uu`。

### 学园偶像大师和 Dot Abyss

仅安装或更新这两款游戏的含 UU 托管时，在 Windows 的仓库目录运行以下命令。自定义过 `-ToolsRoot` 时沿用原值。

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -Games gakumas,dotabyss -WithUu
```

1. 已有含 UU 托管时，在「基本信息」开启「跟随来源目录」，点「立即同步」。首次配置时，新建「MFW 脚本」并导入输出中 `UU AUTO-MAS project:` 后面的目录。按上文选择控制器和资源、添加账号，再把这份托管放进现有队列。如果这款游戏已有普通托管，从队列里把该项换成含 UU 的托管即可。
2. 打开该账号的「任务队列」，先添加日常或应用预设，再添加并勾选「切换网易 UU 加速」。填写 UU 中的游戏全名。要核对区服时，填写 UU 显示的区服文字。UU 已打开时可留空程序路径。默认安装位置找不到时，再填 `uu.exe` 或 `uu_launcher.exe` 的完整路径。把 UU 放在前置任务区的第一项。[AUTO-MAS 前置任务的执行顺序](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/tools/embedded/runner_task.py#L873-L889)
3. **DMM 客户端**在「切换网易 UU 加速」里把 **「UU 加速后启动 DMM 游戏」** 选为「是」。新版默认选「是」，此前保存过「否」的托管需要改一次。取消勾选单独的「启动 DMM 游戏」前置任务。脚本会确认目标游戏正在加速，点击 UU 的「启动游戏」，等待对应游戏窗口出现，再交给 AUTO-MAS。学园偶像大师仍把 MaaGakumasu 自带的「启动游戏」留在普通任务的第一项。想通过 DMM 快捷方式启动时，把这个选项改为「否」，并保留单独的「启动 DMM 游戏」前置任务。[UU 加速和游戏启动说明](https://uu.baike.netease.com/zhinan/53.html)
4. 解锁桌面，保持 UU 窗口可见，关闭游戏本体后试跑一次。首次登录或遇到 DMM 更新提示时，在官方客户端处理后重试。若 Windows 显示「用户帐户控制」，核对应用和发布者后手动选「是」。启动脚本会在两分钟等待期内继续查找游戏窗口。[微软 UAC 说明](https://learn.microsoft.com/en-us/windows/security/application-security/application-control/user-account-control/how-it-works)

在历史记录中先看「开始应用运行前设置」是否列出「切换网易 UU 加速」。UU 日志会列出本次模式。若显示 `UU 本次模式：仅加速`，核对是否已同步含 UU 托管、启用了前置任务，并把「UU 加速后启动 DMM 游戏」选为「是」。日志中的 `已点击 UU 的「启动游戏」` 表示点击已执行，后续的 DMM 日志会报告是否找到游戏窗口。若报告 `未找到匹配 MaaFW Win32 controller 的窗口`，核对前面的启动日志，以及学园偶像大师的「PC / DMM」或 Dot Abyss 的「DMM 游戏窗口 / 日文 DMM 客户端」选择。[AUTO-MAS 窗口查找逻辑](https://github.com/AUTO-MAS-Project/AUTO-MAS/blob/v5.8.0/app/task/MaaFW/tools/embedded/runner_task.py#L1987-L2009)

切换游戏时，若 UU 弹出停止旧加速的确认框，日志会依次显示 `已请求停止 UU 的当前加速` 和 `已确认停止 UU 的旧加速`。重试时仍显示的停止确认框也会检查后处理。

取消勾选「切换网易 UU 加速」即可跳过加速。DMM 客户端仍可使用单独的「启动 DMM 游戏」前置任务。

### UU 停在首页或提示找不到游戏

更新安装目录中的 UU 脚本。以学园偶像大师为例，在仓库根目录运行以下命令。自定义过 `-ToolsRoot` 时，安装命令带上原路径。

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -Games gakumas -WithUu
```

沿用现有的「学园偶像大师（含 UU）」托管，在「基本信息 → 跟随来源目录」点「立即同步」后重试。更新后的脚本支持 UU 首页的同名游戏卡片和完整搜索结果页。游戏全名仍填写你在 UU 电脑版看到的卡片名称，包含实际显示的版本或平台后缀。

`Revert to STA COM threading mode` 是 pywinauto 的初始化提示。排查时继续看后面的 UU 日志，确认卡在定位搜索框、匹配游戏卡片，还是等待加速成功。
