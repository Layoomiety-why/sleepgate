# 早睡锁 SleepGate

[私有仓库](https://github.com/Layoomiety-why/sleepgate) · [GitHub Releases](https://github.com/Layoomiety-why/sleepgate/releases) · [历史发行记录](docs/RELEASES.md)

离线 Windows 早睡自律工具。应用说明见 [development/rust/README.md](development/rust/README.md)，许可证见 [LICENSE](LICENSE)。

本仓库托管源码、测试、构建脚本及整理后的版本记录。当前开发版本为 **1.1.2**，使用 Rust 和原生 Win32 GUI，安装与发布进度见 docs/STATUS.md。保存计划即可启用，前 7 天成功解锁 0、1、2、3 次时分别输入 1、2、4、8 行混合口令，每行 64 位，满 4 次须等待时段结束。EXE 通过本仓库的 GitHub Releases 下载，应用离线运行。

## 目录布局

根目录保留 AGENTS.md、README.md、LICENSE 和项目状态。开发工作集中在 development/。

- development/rust/ 为正式 Cargo 工程，src/ 内为应用模块。development/src/ 保留 Python 0.8.1 作为兼容对照。
- development/scripts/ 存放版本管理、发布和备份工具及其测试。
- development/licenses/ 存放发行包需要的第三方许可证。
- docs/、releases/ 和 verification/ 分别存放项目文档、本地发行包和验收归档。

正式程序从 F:\Program Files\SleepGate 启动。本机运行数据存放在 F:\ProgramData\SleepGate。当前用户的 %LOCALAPPDATA%\SleepGate 是指向该目录的 NTFS 联接，两个路径访问同一份文件。其他机器默认仍使用本地用户目录。历史标签至 v0.8.1 使用 source/，后续版本按版本清单中的 source_path 定位。

## 查看和恢复历史源码

每个正式版本使用 `vX.Y.Z` 附注标签。0.2.0–0.2.8、0.3.0、0.3.1 是从原始 SHA256 清单核实后补录的版本，实际导入时间与原部署时间分别记录。

```powershell
git log --oneline --decorate
git show v0.3.0:source/core.py
git archive --format=zip --output source-v0.3.0.zip v0.3.0 source
```

最后一条只导出源码，不替换工作区或正式安装程序。旧版 EXE 从对应 Release 下载，并用资产的 `.sha256` 文件和 ZIP 内 `SHA256SUMS.txt` 核验。

## 完成任务后提交与同步

每项任务更新本地完整状态 `PROJECT_STATUS.md` 和仓库中的 [docs/STATUS.md](docs/STATUS.md)，验证后提交一次并推送：

```powershell
git status --short
git add <本次修改的文件>
git diff --cached
git commit -m "说明本项任务的实际结果"
git push origin main
```

有文件改动的任务必须在收尾时完成上述同步，无需逐次询问是否提交或推送。推送后核对远端 `main` 与本地 `HEAD` 一致；无法同步时保留本地提交并明确报告待同步原因。纯问答或无差异不制造空提交。完整要求以 [AGENTS.md](AGENTS.md) 为准。每次应用版本更新默认还必须完成构建、自检、回滚备份、本地正式部署和安装验收；只有用户当次明确要求仅源码或暂不部署才例外。必要图形验收仍遵守不打扰桌面的规则，受阻时如实记录版本更新未完成。

本地完整状态、原始 `verification/`、真实运行数据、虚拟环境、EXE、发布包及工具缓存均被忽略。不要使用强制添加把这些文件放入仓库。推送失败保留本地提交，明确记录待同步。

## 打包和发布

已登记版本的本地打包及隔离自检：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File development/scripts/release.ps1 -Version 0.3.1
```

输出在 `releases/v0.3.1/`：Windows ZIP 与对应 `.zip.sha256`。ZIP 包含 EXE、该版本说明、项目及第三方完整许可证、发行元数据和包内校验清单；源码从 Git 标签获取。

首次需要 GitHub CLI 时执行 `python -B development/scripts/versioning.py bootstrap-gh`，工具从 GitHub CLI 官方发行下载，并检查官方 SHA256 清单，放在忽略目录 `.tools/`。工具优先复用现有 Git 凭据；没有可用登录时，用工具目录中的 `gh.exe auth login --hostname github.com --git-protocol https --web` 完成登录。随后执行 `python -B development/scripts/versioning.py connect` 创建个人账号下的私有 `sleepgate` 仓库。不会覆盖同名非空仓库。

## 原生版构建与登记

使用 Rust 1.101.0 x86_64-pc-windows-gnu 和 MinGW windres。build.ps1 优先使用项目 .tools 下的工具链，临时启用 Rust 自带的链接组件。以下命令在根目录执行。构建不自动部署。先审阅并暂存本次源码，再执行 build-manifest，确保新文件纳入检查。

    powershell -NoProfile -ExecutionPolicy Bypass -File development/rust/build.ps1
    python -B development/scripts/versioning.py build-manifest --exe development/rust/dist/SleepGate.exe --output verification/native-1.0.0/build-manifest.json

清单命令运行隔离 EXE 自检，比对编译期嵌入的源码、资源及依赖清单摘要。以下是 1.0.0 的首次登记示例，后续使用新版本及独立的验证目录。先提交验证过的源码，再登记、提交 docs/versions.json、推送 main 和对应附注标签，最后发布并核验远端恢复。

    python -B development/scripts/versioning.py register --version 1.0.0 --manifest verification/native-1.0.0/build-manifest.json --exe development/rust/dist/SleepGate.exe
    powershell -NoProfile -ExecutionPolicy Bypass -File development/scripts/release.ps1 -Version 1.0.0 -Publish
    python -B development/scripts/versioning.py verify-remote

登记、打包和上传均拒绝改写已发布版本。遇到本地包哈希冲突或远端附件名称、大小不符时应修复问题并使用新版本号；不强制覆盖标签或资产。

完整下载回验是可选排查步骤：仅在用户明确要求或定位具体发布异常时，在发布命令后加 `-VerifyDownload`。它会下载两个资产核对 SHA256，并对下载包内 EXE 执行隔离自检；常规更新、修改发布工具和清理旧备份均不自动启用。

## 本地保留和清理

保留当前安装版和最近两个不同的已验收旧版。发布包另外长期保留 `X.Y.0` 里程碑，可通过 `-Milestone 0.3.2` 追加已登记版本作为里程碑；显式里程碑在 `-Apply` 成功后保存，后续清理继续沿用。GitHub 历史 Releases 不随本地清理删除。

每次正式部署验收通过后，主动执行预览并在条件满足时清理，常规回滚备份最多保留两个不同旧版；里程碑 ZIP 不增加回滚备份名额。待核实资料单独登记和报告，不计入已验收版本，也不擅自删除。

部署完成后，传入该次通过的最终验收回执，绑定实际安装文件；操作只核对文件，不重启软件：

```powershell
python -B development/scripts/versioning.py accept-installation --deployment verification/<本次目录>/final-integrity.json
powershell -NoProfile -ExecutionPolicy Bypass -File development/scripts/retention.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File development/scripts/retention.ps1 -Apply
```

验收回执必须有 `passed=true`、`deployed=true` 和对应 `version`。脚本还核对当前安装 EXE 与交付源码、全部远端标签及已推送的干净工作区、各版本的发布状态和本地包自检回执；历史下载回验回执继续兼容，不要求每个版本都下载回验，也不为清理重新下载发布包。任一条件不满足就不启动清理。

默认只生成 `verification/version-management/retention-preview.json`；`-Apply` 只删除已登记且文件哈希未变的旧备份、已导入 Git 的源码快照，以及超出规则的本地发布包。未知文件、未识别版本、哈希变化和目录链接均不会作为普通备份删除；越界路径直接报错。正式安装目录本身和真实用户数据不在清理范围内。

本地路径登记、发布/恢复/验收回执保存在被忽略的 `verification/version-management/`。另一台电脑可以从 GitHub 恢复源码和发布包，但必须重新核验并登记本机部署后才能执行本地清理。

## 验证命令

```powershell
# 下面两项仅验证旧版对照实现
python -B -m unittest discover -s development/src/tests -p test_policy.py -v
.\.venv\Scripts\python.exe -B -m unittest discover -s development/src/tests -p test_app_headless.py -v
python -B -m unittest discover -s development/scripts/tests -p test_versioning.py -v
python -B development/scripts/versioning.py audit
```

保留测试只使用临时目录，包括真实目录链接边界测试；不会修改正式配置、启动项或运行实例。完整 Windows/图形验证步骤保留在 [AGENTS.md](AGENTS.md)。
