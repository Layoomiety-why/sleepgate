# SleepGate 构建与发布维护

[返回项目首页](../README.md) · [发布版本](https://github.com/Layoomiety-why/sleepgate/releases) · [维护状态](STATUS.md)

以下命令在项目根目录执行。正式应用在 development/rust/，历史标签至 v0.8.1 使用 source/。部署回执、构建产物和工具缓存仅在维护机保留。不要提交个人配置、运行记录或凭据。

## 查看和恢复历史源码

每个正式版本使用 `vX.Y.Z` 附注标签。0.2.0–0.2.8、0.3.0、0.3.1 是从原始 SHA256 清单核实后补录的版本，实际导入时间与原部署时间分别记录。

```powershell
git log --oneline --decorate
git show v0.3.0:source/core.py
git archive --format=zip --output source-v0.3.0.zip v0.3.0 source
```

最后一条只导出源码，不替换工作区或正式安装程序。旧版 EXE 从对应 Release 下载，并用资产的 `.sha256` 文件和 ZIP 内 `SHA256SUMS.txt` 核验。

## 同步与发版

正式发布目标为公开仓库 [Layoomiety-why/sleepgate](https://github.com/Layoomiety-why/sleepgate)。维护者在推送前检查暂存内容并核对 origin。使用 GitHub CLI 登录后，运行 `python -B development/scripts/versioning.py connect` 登记目标仓库。公开发布只允许项目指定的仓库，不能用其他远端替代。仓库操作规范见 [AGENTS.md](../AGENTS.md)。

## 打包和发布

在维护机上核验已登记版本的本地包并执行隔离自检。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File development/scripts/release.ps1 -Version 1.2.0
```

输出在 `releases/v1.2.0/`：Windows ZIP 与对应 `.zip.sha256`。ZIP 包含 EXE、该版本说明、项目及第三方完整许可证、发行元数据和包内校验清单；源码从 Git 标签获取。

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

保留测试只使用临时目录，包括真实目录链接边界测试；不会修改正式配置、启动项或运行实例。日常更新仅进行后台检查。

## 可选 Windows 安装向导

安装版使用 [WiX 3.14.1](https://github.com/wixtoolset/wix3/releases/tag/wix3141rtm) 的 wix314-binaries.zip，解压到忽略目录 `.tools/wix314`。它仅用于打包。先完成原生 ZIP 发布，再从已核验的发布包生成 MSI。以下以 v1.2.0 为例，已发布的同名文件不能覆盖。

```powershell
python -B development/scripts/build_installer.py 1.2.0
```

脚本核对原 ZIP，生成中文、仅限当前用户的安装向导，并解包逐文件比对。默认输出到 `verification/version-management/installers/`。MSI 包标识每次生成，重新构建的文件哈希可能变化。发布前检查安装表，生成同名 .sha256 文件（UTF-8、LF，摘要与文件名之间两个空格），将两份文件的实际字节数和 SHA-256 登记到 [installers.json](installers.json)。仅在首次追加附件时使用以下命令。

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File development/scripts/release.ps1 -Version 1.2.0 -Publish -AddInstaller
```

后续日常核验不带 -AddInstaller。原 ZIP 保持不变，安装附件按登记的大小和 GitHub 提供的 SHA-256 核对。安装包不修改用户计划或登录启动项，不创建桌面快捷方式。
