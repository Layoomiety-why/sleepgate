<div align="center">

<img src="docs/sleepgate.png" alt="" width="88" height="88">

# 早睡锁 SleepGate

为睡前的电脑使用设一个结束时间。到点全屏遮挡桌面，下载和计算照常进行。

**Windows 10 / 11 x64** · 离线运行 · 无需注册 · MIT 许可

[**下载 Windows 安装包 · v1.2.2**](https://github.com/Layoomiety-why/sleepgate/releases/download/v1.2.2/SleepGate-v1.2.2-windows-x64.msi)　·　[免安装 ZIP](https://github.com/Layoomiety-why/sleepgate/releases/download/v1.2.2/SleepGate-v1.2.2-windows.zip)　·　[最新版本](https://github.com/Layoomiety-why/sleepgate/releases/latest)　·　[ZIP 校验文件](https://github.com/Layoomiety-why/sleepgate/releases/download/v1.2.2/SleepGate-v1.2.2-windows.zip.sha256)

</div>

## 它能帮你做什么

如果你白天决定晚上十一点半关电脑，到了晚上却总想再看一会儿，可以提前把计划定下来。SleepGate 允许你给修改计划也设一个截止时间。到了睡觉时间，所有显示器都会显示锁屏界面，直到设定的结束时间。偶尔需要赶工时，可以手动输入临时口令提前解锁。

> **首次使用建议先点「预览锁屏」。** 实际计划到达修改截止时间后，调整时间、停用和退出都会受到限制。前 7 天已成功解锁 4 次或更多时，本次没有提前解锁入口。

## 下载与使用

1. 选择一种方式。**安装版**双击 MSI，按中文向导安装到当前用户目录，再从开始菜单打开 SleepGate。**免安装版**将 ZIP 完整解压到固定文件夹，双击 `SleepGate.exe`。两种方式使用相同的程序，无需安装 Python 或 Rust。
2. 在首页点击「预览锁屏」，按 Enter 返回。安装包未做代码签名，下载后可按下方步骤核对文件。
3. 打开「设置」，填写开始时间、结束时间和修改截止时间。可以直接键入 `2330`，也可以点击时钟选择。确认后点「启用计划」，后续调整点「保存计划」。
4. 按需开启锁屏提醒、截止提醒和「登录时自动启动」。开关立即生效，提前分钟数填 **1～120 的整数**，离开输入框后自动保存。提醒通过 Windows 通知发送。
5. 关闭主窗口后程序留在系统托盘。再次打开程序或点击托盘图标即可回到主窗口。

### 以 23:30 至次日 05:00 为例

| 时间 | 会发生什么 |
| --- | --- |
| 08:00 | 设置开始 23:30、结束 05:00、修改截止 12:00，保存计划。 |
| 11:50 | 若开启提前 10 分钟的截止提醒，收到 Windows 通知。 |
| 12:00 | 计划锁定。仍可修改提醒和登录自启动。 |
| 23:30 | 全屏遮挡桌面，后台任务继续运行。 |
| 次日 05:00 | 自动结束限制，恢复计划修改权限。 |

从修改截止起，须依次锁屏、结束，整个过程短于 24 小时。也可以设为 **今天 22:00 截止，明天 00:30 锁屏，08:00 结束**。新计划的截止和开始还必须在未来。切换页面会保留时间草稿，关闭设置窗口或到达截止时间会放弃未保存的时间。调整提醒不会提交时间草稿。

## 提前解锁

锁屏时输入界面上显示的临时口令，然后按 Enter。按美式英文键位输入，区分大小写，忽略分组间距。可以用方向键或鼠标定位错误字符，不能复制粘贴。锁屏窗口单独处理英文输入，不改其他应用的输入法。

所需长度取决于**本次锁屏开始日前 7 个自然日**的成功解锁次数。跨午夜仍算同一个时段。

| 此前成功解锁 | 本次口令 |
| --- | --- |
| 0 次 | 1 行，共 64 位 |
| 1 次 | 2 行，共 128 位 |
| 2 次 | 4 行，共 256 位 |
| 3 次 | 8 行，共 512 位 |
| 4 次及以上 | 等待本次时段自然结束 |

- 成功解锁后，本次剩余时间全部放行，跨午夜或重启都不会重复锁屏。此时可以提前调整下一周期。
- 连续输错 5 次开始等待 30 秒，之后逐次加倍，最长 5 分钟。换一组会清空输入，换组和重启都不会取消等待。
- 正常关机和重启可用。开启登录自启动后，程序在登录时检查计划，未放行且仍在限制时段就继续锁屏。关闭自启动后需要手动运行程序。

## 常见问题

**会关闭应用或替我关机吗？** 不会。SleepGate 只在当前 Windows 会话里遮挡桌面。它用于个人自律，不能替代 Windows 账户锁定或安全访问控制。

**数据存在哪里？** 程序位于 `F:\Program Files\SleepGate` 时直接使用 `F:\ProgramData\SleepGate`。其他位置的计划和状态保存在 `%LOCALAPPDATA%\SleepGate` 下的 `config.json` 和 `state.json`。临时口令只保留在内存中。程序离线运行，不需要账号。

**怎么更新？** 从 v1.3.0 起，打开「设置 → 关于与更新」，点击「检查更新」，发现正式新版后点击「立即更新并重启」。仅在你主动操作时联网。软件验证签名后备份并原位替换程序，后台重启。请先处理计划草稿，计划锁定时无法安装。

**从旧版升级** 在允许修改时，从托盘选择「退出并停用定时限制」，安装版运行新版 MSI，免安装版将新版 ZIP 解压到原程序目录。重新启动后检查时间，并重新启用计划。保留原来的数据目录。

**怎么卸载？** 在允许修改时关闭「登录时自动启动」，从托盘退出并停用计划，安装版从 Windows 设置的应用列表卸载 SleepGate，免安装版删除解压的程序文件夹。若要保留计划和历史，保留数据目录即可。

<details>
<summary>可选步骤 · 校验 v1.2.2 下载文件</summary>

在下载目录打开 PowerShell，运行与你下载的文件对应的命令。

```powershell
Get-FileHash .\SleepGate-v1.2.2-windows-x64.msi -Algorithm SHA256
Get-FileHash .\SleepGate-v1.2.2-windows.zip -Algorithm SHA256
```

安装版请核对 [MSI 校验文件](https://github.com/Layoomiety-why/sleepgate/releases/download/v1.2.2/SleepGate-v1.2.2-windows-x64.msi.sha256)，SHA-256 为 `9be47b491419f4f2673f3ad42d918bc1f29ddc66b7251b09fc02edf822222bf6`。

免安装 ZIP 的 SHA-256 为

```text
9c3ded128284acd73b1bd7ee2f809fc3b947fb4a05973c33751bec01e8fc29b0
```

</details>

## 从源码构建

当前版本使用 Rust 和原生 Win32。准备 Windows x64、Rust GNU 工具链和 MinGW `windres`，在仓库根目录运行以下命令。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File development/rust/build.ps1
```

脚本执行测试并生成 `development/rust/dist/SleepGate.exe`。[Rust 源码](development/rust/) 是当前实现，[Python 旧版](development/src/) 用于历史兼容对照。

[使用说明](development/rust/README.md) · [所有版本](https://github.com/Layoomiety-why/sleepgate/releases) · [构建与发布维护](docs/MAINTENANCE.md) · [报告问题](https://github.com/Layoomiety-why/sleepgate/issues) · [MIT 许可证](LICENSE) · [第三方许可](development/rust/THIRD_PARTY_NOTICES.txt)

反馈问题时请附 Windows 版本、SleepGate 版本和复现步骤。请勿公开临时口令、配置文件或带有个人信息的截图。
