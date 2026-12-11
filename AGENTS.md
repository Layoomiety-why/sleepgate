# SleepGate 项目 Agent 规范

## 项目目标

本项目用于维护和优化用户自行开发的 Windows 软件“早睡锁 SleepGate”（口述名称 Sleep Gates）。它是离线的早睡自律工具：按计划全屏遮挡桌面，通过口令提供限时应急放行，并支持托盘、单实例唤起、快捷键保护和当前用户登录自启动。

现有版本基线为 **0.2.0**。本项目负责已有软件的持续维护，具体优化范围以用户当次要求为准。

## 表达与执行规范

1. 先给结论或成果，再说明关键依据；使用直接、清晰、非防御性的中文表达。
2. 避免免责声明、冗长铺垫、自我辩护、迎合以及重复空洞的内容。
3. 证据充分时明确下结论；不确定时说明具体原因与影响，如实报告负面结果。
4. 已明确的任务直接推进，避免不必要的反复询问；采用简单、可靠、最小必要的修改。
5. 完成后说明实际修改、验证结果和遗留问题。未执行、未验证或仅来自旧记录的内容必须明确区分。

## 目录与事实来源

| 用途 | 位置 |
| --- | --- |
| 维护项目根目录 | `E:\01-doingnow\sleepgate` |
| 开发源码 | 本项目的 `source\` |
| 正式安装目录 | `F:\Program Files\SleepGate` |
| 桌面快捷方式 | `C:\Users\wanghy\Desktop\SleepGate.exe - 快捷方式.lnk` |
| 正式运行数据 | `%LOCALAPPDATA%\SleepGate` |
| 项目状态与待办 | `PROJECT_STATUS.md` |
| 初始化核验回执 | `verification\initialization.json` |
| 原版验证记录 | `verification\baseline-0.2.0\` |

- 开发修改以本项目 `source\` 为准。它在 2026-12-10 从安装目录完整复制，初始化时 11 个文件的 SHA256 均与原发行清单一致。
- 安装目录中的 `source\` 是随已部署版本交付的源码；开发变更不会自动更新正式 EXE。
- 不把临时聊天目录或构建目录当作正式运行位置。部署范围包含快捷方式时，更新后核验其目标和工作目录。
- `verification\baseline-0.2.0\` 保存原发行记录；其中的旧绝对路径属于历史信息。新验证使用新的文件，不覆盖基线记录。
- 路径、版本、进程、配置和快捷方式可能发生变化，涉及运行或部署时重新核验。

## 源码结构

- `source\app.py`：Tkinter 主界面、锁屏窗口、事件循环和命令行入口。
- `source\core.py`：时间窗口、口令校验、应急次数、状态持久化；保持独立于界面与 Windows 操作。
- `source\platform_windows.py`：托盘、显示器定位、键盘钩子、单实例通信和登录自启动。
- `source\checks.py`：EXE 可调用的隔离自检。
- `source\tests\test_policy.py`：策略单元测试。
- `source\tests\ui_integration.py`：Windows 与图形集成测试。
- `source\build.ps1`：固定依赖版本的 PyInstaller 构建脚本。
- `source\README.md`：随软件交付的使用说明；相关行为改变时同步更新。

## 修改与运行约定

- 优先修复用户提出的具体问题，保持现有结构，避免无关重构或额外功能。
- 保护跨午夜的时间窗口、整晚应急配额、重启后放行状态和错误口令等待机制；改变这些语义时明确说明。
- 测试使用临时目录、模拟时钟或显式 `--data-dir`。调试时不要直接运行使用默认正式数据目录的 `python source\app.py`。
- 正式配置中的口令摘要、盐、设置和状态不复制进项目、不写入日志或版本控制。不要重置用户真实数据来使测试通过。
- 初始化和普通隔离测试不启用真实定时限制、不注册真实登录启动项、不结束已运行的正式进程。涉及这些操作时，按用户当前授权的维护范围执行。
- 保持离线运行和既有许可证交付。依赖变更同步记录版本和第三方声明。
- 发布时先保留可回滚的旧程序及受影响文件，再部署已验证的构建；记录版本、哈希、验证结果及剩余问题。

## 开发与验证命令

在项目根目录执行策略测试，无需第三方包：

```powershell
python -B -m unittest discover -s source\tests -p test_policy.py -v
```

需要运行界面时，先创建项目虚拟环境并安装与当前构建脚本一致的运行依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pystray==0.19.5 Pillow==11.3.0 tkTimePicker==2.0.2
.\.venv\Scripts\python.exe source\app.py --data-dir .\test-data\manual
```

`test-data\manual` 会保留本次调试设置，重复使用前核对其限制开关。需要干净测试时使用新的独立子目录。

图形集成测试使用临时数据和模拟时钟，会创建真实窗口与托盘，并安装/卸载测试键盘钩子。它不对真实桌面开启按键拦截、不登记登录启动项；只在需要验证界面或 Windows 集成时运行：

```powershell
.\.venv\Scripts\python.exe source\tests\ui_integration.py
```

该测试会在项目根目录产生截图和 `ui-verification.json`。检查结果时同时查看实际界面或截图，不能仅以进程启动作为功能通过依据。

构建和对新构建进行自检：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\source\build.ps1
& .\source\dist\SleepGate.exe --diagnose .\verification\new-build-diagnose.json
```

构建脚本使用独立的 `source\.build-venv`，固定 PyInstaller 6.17.0、pystray 0.19.5、Pillow 11.3.0、tkTimePicker 2.0.2；构建不会自动部署到 F 盘。

## 状态维护

每次完成有实质影响的维护后更新 `PROJECT_STATUS.md`：记录用户要求、改动位置、验证证据、是否构建/部署，以及遗留事项。日期与时间使用 Asia/Shanghai。明确区分开发源码状态、已部署版本、历史测试记录和本次实测结果。

## Git、发布与保留规则

- 每完成一项任务，更新本地 `PROJECT_STATUS.md` 和不含用户运行信息的 `docs/STATUS.md`，完成相应验证后提交一次并推送 `main`。推送失败时保留本地提交，明确记录待同步。
- 正式发版为通过验证的提交添加 `vX.Y.Z` 附注标签并推送。已发布标签和同名二进制资产不得改写；功能版本仍以 `source/core.py` 的 `VERSION` 为准。
- 源码历史由 Git 管理；EXE 和发布压缩包只放 GitHub Releases。使用 `scripts/release.ps1` 打包和发布，完整流程见根目录 `README.md`。
- 原始 `verification/`、完整本地 `PROJECT_STATUS.md`、运行数据、构建产物和工具缓存不提交。`docs/` 中只保留整理后的项目状态、软件哈希和测试证据，禁止记录真实配置、口令摘要、盐、DPAPI 数据或放行状态。
- 本地保留当前安装版和最近两个已验收旧版；发布包另保留 `X.Y.0` 和显式指定的里程碑。清理使用 `scripts/retention.ps1`，默认只预览；源码恢复、远端下载回验及安装验收全部通过后才可使用 `-Apply`。
- 不再为每次修改永久复制完整源码目录。恢复旧源码使用 Git 标签；未识别或校验不一致的备份保留并报告。
