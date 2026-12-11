# 崩坏学园 2 的 MaaBH2 托管

MaaBH2 可在 AUTO-MAS 中作为 MFW 项目运行。官方发布包包含流程、识别图片和 OCR 模型。可以复用已经登录的雷电 9 实例，分辨率设为 1280×720 横屏。上游已实测 UC 服和混服。B 服、官服、腾讯服和测试服有启动选项，首次可在游戏中确认领奖结果。[MaaBH2 支持渠道](https://github.com/freeze-12/MaaBH2/blob/v0.3.9/README.md#支持渠道) · [MaaBH2 v0.3.9 发布包](https://github.com/freeze-12/MaaBH2/releases/tag/v0.3.9)

## 导入项目

已通过 Hub 下载官方发布包时，使用解压后的 MaaBH2 项目目录。也可单独下载固定版本。

```powershell
$MaaBh2Zip = Join-Path $env:TEMP 'MaaBH2-v0.3.9-win-x64.zip'
$MaaBh2Root = Join-Path $env:USERPROFILE 'Games\DailyAutomation\MaaBH2-v0.3.9'
$MaaBh2Url = 'https://github.com/freeze-12/MaaBH2/releases/download/v0.3.9/MaaBH2-v0.3.9-win-x64.zip'
if (-not (Test-Path (Join-Path $MaaBh2Root 'interface.json'))) {
    Invoke-WebRequest -Uri $MaaBh2Url -OutFile $MaaBh2Zip
    if ((Get-FileHash -LiteralPath $MaaBh2Zip -Algorithm SHA256).Hash -ne 'd9094ba56cda42a3532d93dba01cec5a1a74866048e06be88e327ea141ffb8e4') {
        throw 'MaaBH2 压缩包 SHA-256 校验失败。'
    }
    Expand-Archive -LiteralPath $MaaBh2Zip -DestinationPath $MaaBh2Root
}
$MaaBh2Root
```

1. 在 AUTO-MAS「托管管理」新建「MFW 项目」，选择命令输出的目录，控制器选「雷电模拟器」，资源选「默认」。
2. 绑定已经登录游戏的实例。若用 B 服，明确填写游戏包名 `com.miHoYo.HSoDv2BiliBiliRelease`。选择其他渠道时填写其包名。AUTO-MAS 已负责启动正确游戏时，可以在 MaaBH2 队列里省去「启动游戏」；这个上游任务在初次启动失败后会轮询其他渠道。
3. 添加或启用一个账号。首次可让游戏停在主页，任务队列只选「10. 每日每周任务奖励领取」。上线检查确认后，再加入社团、使魔探险和清体力。加入清体力前，按任务说明设置装备及摇杆。预设也包含购买和装备切换，请按需要选择任务。[MaaBH2 任务和启动选项](https://github.com/freeze-12/MaaBH2/blob/v0.3.9/interface.json) · [AUTO-MAS MFW 配置方法](https://doc.auto-mas.top/docs/script-guide/maafw.html)

需要在任务结束或失败后保留画面时，可选择 [保留雷电模式](automas-keep-emulator.md)，手动打开实例并进入主页后再运行托管。

崩坏学园 2 和公主连结用不同的雷电实例时，需要为两款游戏分别登记并选择各自的 ADB 序列号。遇到「找不到 emulator-5556」时，可先核对当前实例的 ADB 状态。[双实例绑定](automas-keep-emulator.md#两款游戏分开使用雷电实例) · [指定实例连接排查](automas-keep-emulator.md#找不到指定的-adb-实例)

## 进入游戏与清理弹窗

更新后的「11. 进入游戏」会识别标题页上的「抚摸屏幕继续」等进入提示，点击画面下方进入游戏。登录页仅显示「账号切换」时，沿用点击屏幕中央的方式。每次重试前会重新核对标题页。识别到游戏内首页或公告、祈愿宣传、每日签到、月卡领取提示后，交给队列里的下一项「3. 清理弹窗」。普通登录和点击后的识别各等待最多 60 秒。识别到更新提示后，等待下载结束最多 5 分钟。超时会在日志显示停在哪个阶段。[标题页识别参考](https://github.com/lolineet/Honkai2Automation/blob/08052330d5294b53b5578416fbbd97c8aca3b180/hka/game_flows.py#L264-L279)

「3. 清理弹窗」会在返回首页期间继续检查这些弹窗。月卡出现「点击领取月卡奖励」和「月卡礼包剩余」时会点击领奖。签到会先核对「每日签到」标题，再点击「领取」。祈愿宣传会点击蓝色叉号。已经进入祈愿页时，识别到「返回」就点击，识别到祈愿页但未找到「返回」时会尝试模拟器返回键。识别到首页标志后，任务结束并继续队列中的下一项。

历史记录的 `run.worker.log` 会用 `Hub_清弹窗_退出祈愿` 记录点击祈愿页上的返回按钮，用 `Hub_清弹窗_祈愿系统返回` 记录模拟器返回键。

「5. 日常活动清体力」会识别「战斗结算」页的「确定」。若点过后结算页还在，会再点一次，确认退出结算后才继续下一场或返回首页。「3. 清理弹窗」和「10. 每日每周任务奖励领取」也会先处理已经停留在前台的结算页。

## 更新清体力识别

MaaBH2 v0.3.9 新增了「极乐都之上」的橙色 BONUS 标签模板，同时保留旧活动的 OCR 识别。旧版本找不到标签时可能走回退流程并显示「任务完成」，即使一场都没打。更新后先把游戏停在首页，关掉崩坏之塔「奖励总览」等活动弹窗，单跑一次「5. 日常活动清体力」。用日志里的「完成一次战斗，已关闭结算」确认实际打完了一场。[MaaBH2 v0.3.9 修复说明](https://github.com/freeze-12/MaaBH2/releases/tag/v0.3.9)

已有 Hub 托管可在 AUTO-MAS 的「托管管理 → 开始更新 → 本机维护 → 通用配置」里勾选「崩坏 2」，保存后在「调度中心」单独执行「开始更新」。它会拉取 Hub、安装新资源并同步到原托管。同步后确认托管项目版本显示 `0.3.9`，再重启 AUTO-MAS 加载新资源。[AUTO-MAS 维护任务](windows.md#在-auto-mas-检查和更新组件)

也可以在仓库根目录运行以下命令。安装时用了自定义 `-ToolsRoot` 时，沿用原目录。

```powershell
git pull --ff-only
& .\scripts\setup-windows.ps1 -Games bhxy2
```

在 AUTO-MAS 的「托管管理 → MaaBH2 → 基本信息」查看来源目录。原先使用 `MaaBH2-v0.3.6` 时，需要导入安装输出的 `bhxy2:` 新路径，或用上面的维护任务在原托管中切换来源。前者按本页「导入项目」重新配置托管，后者沿用现有账号和队列。[来源目录同步](https://doc.auto-mas.top/docs/script-guide/maafw.html#内嵌副本)

## 检查与运行

完成托管后，回到 Hub 仓库执行检查及单款日常。

```powershell
& .\.venv\Scripts\python.exe .\main.py check --automas bhxy2
& .\.venv\Scripts\python.exe .\main.py run --automas bhxy2
```
