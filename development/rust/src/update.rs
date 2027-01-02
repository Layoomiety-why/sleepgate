use crate::w as wide;
use anyhow::{ensure, Context, Result};
use semver::Version;
use std::ptr::{null, null_mut};
use std::{
    fs,
    io::{Read, Write},
    path::{Path, PathBuf},
    process::Command,
    sync::mpsc::{self, Receiver, Sender},
    time::Duration,
};
#[path = "download.rs"]
mod download;
use download::Transfer;

const API: &str = "https://api.github.com/repos/Layoomiety-why/sleepgate/releases/latest";
pub const REPO: &str = "https://github.com/Layoomiety-why/sleepgate";
const ASSET: &str = "SleepGate-windows-x64.exe";
const CURRENT: &str = env!("CARGO_PKG_VERSION");
const LIMIT: u64 = 100 * 1024 * 1024;

#[derive(Clone)]
pub struct Release {
    pub tag: String,
    size: u64,
}
fn newer(tag: &str, current: &str) -> Result<bool> {
    let v = Version::parse(tag.strip_prefix('v').context("版本格式错误")?)?;
    ensure!(v.pre.is_empty() && v.build.is_empty(), "版本格式错误");
    Ok(v > Version::parse(current)?)
}
fn parse(data: &[u8], current: &str) -> Result<Option<Release>> {
    let json: serde_json::Value = serde_json::from_slice(data)?;
    ensure!(
        json["draft"] == false && json["prerelease"] == false,
        "没有正式版本"
    );
    let tag = json["tag_name"].as_str().context("缺少版本号")?;
    if !newer(tag, current)? {
        return Ok(None);
    }
    let assets = json["assets"].as_array().context("缺少安装文件")?;
    let size_of = |name: &str| {
        assets
            .iter()
            .find(|a| a["name"] == name)
            .and_then(|a| a["size"].as_u64())
            .unwrap_or(0)
    };
    let size = size_of(ASSET);
    ensure!(
        (1..=LIMIT).contains(&size) && size_of(&format!("{ASSET}.sig")) == 64,
        "发布文件或签名不完整"
    );
    Ok(Some(Release {
        tag: tag.into(),
        size,
    }))
}
fn verify(tag: &str, data: &[u8], sig: &[u8]) -> Result<()> {
    let key = ed25519_dalek::VerifyingKey::from_bytes(&crate::update_key::PUBLIC)?;
    let mut msg = format!("SleepGate-windows-x64\0{tag}\0").into_bytes();
    msg.extend_from_slice(data);
    key.verify_strict(&msg, &ed25519_dalek::Signature::from_slice(sig)?)
        .context("签名验证失败，已停止更新")
}
pub enum State {
    Idle,
    Checking,
    Latest,
    Available(Release),
    Downloading(u64, u64),
    Retrying(u32),
    Error(String),
    Verified(Vec<u8>),
}
#[derive(Default)]
pub struct Settings {
    pub state: State,
    rx: Option<Receiver<State>>,
    pub installing: bool,
}
impl Default for State {
    fn default() -> Self {
        Self::Idle
    }
}
fn work(r: Option<Release>, tx: &Sender<State>) -> Result<State> {
    let transfer = Transfer::new(tx);
    if let Some(r) = r {
        let url = format!("{REPO}/releases/download/{}/{ASSET}", r.tag);
        let sig = transfer.fetch(&format!("{url}.sig"), Some(64))?;
        tx.send(State::Downloading(0, 0))?;
        let data = transfer.fetch(&url, Some(r.size))?;
        verify(&r.tag, &data, &sig)?;
        Ok(State::Verified(data))
    } else {
        Ok(transfer
            .latest(CURRENT)?
            .map_or(State::Latest, State::Available))
    }
}
impl Settings {
    pub fn start(&mut self) {
        if self.rx.is_some() {
            return;
        }
        let release = if let State::Available(r) = &self.state {
            Some(r.clone())
        } else {
            None
        };
        self.installing = release.is_some();
        self.state = if self.installing {
            State::Downloading(0, 0)
        } else {
            State::Checking
        };
        let (tx, rx) = mpsc::channel();
        self.rx = Some(rx);
        std::thread::spawn(move || {
            let result = work(release, &tx).unwrap_or_else(|e| State::Error(e.to_string()));
            let _ = tx.send(result);
        });
    }
    pub fn poll(&mut self) -> Option<Vec<u8>> {
        let state = self.rx.as_ref()?.try_iter().last()?;
        if !matches!(
            state,
            State::Downloading(..) | State::Retrying(_) | State::Checking
        ) {
            self.rx = None;
            self.installing = false;
        }
        if let State::Verified(data) = state {
            self.state = State::Idle;
            return Some(data);
        }
        self.state = state;
        None
    }
    pub fn status(&self) -> String {
        match &self.state {
            State::Idle => "检查更新".into(),
            State::Checking => "正在检查更新…".into(),
            State::Latest => "已是最新版本   ·   重新检查".into(),
            State::Available(r) => format!("发现 {}   ·   立即更新并重启", r.tag),
            State::Downloading(n, speed) => format!("下载中  {n}%   ·   {} KB/s", speed / 1024),
            State::Retrying(n) => format!("正在重试  {n}/3"),
            State::Error(s) => format!("{}   ·   重试", s.chars().take(18).collect::<String>()),
            State::Verified(_) => "正在安装…".into(),
        }
    }
}

// Windows permits renaming a running image. Keep it alive as the rollback
// supervisor until the new process has loaded its schedule and started its timer.
pub struct Replacement {
    exe: PathBuf,
    backup: PathBuf,
}
fn move_new(from: &Path, to: &Path) -> std::io::Result<()> {
    use std::os::windows::ffi::OsStrExt;
    let path = |p: &Path| p.as_os_str().encode_wide().chain([0]).collect::<Vec<_>>();
    if unsafe {
        windows_sys::Win32::Storage::FileSystem::MoveFileW(path(from).as_ptr(), path(to).as_ptr())
    } == 0
    {
        return Err(std::io::Error::last_os_error());
    }
    Ok(())
}
pub fn replace(exe: &Path, data: &[u8]) -> Result<Replacement> {
    let id = std::process::id();
    let tmp = exe.with_extension(format!("{id}.part"));
    let backup = exe.with_extension(format!("exe.{CURRENT}.{id}.bak"));
    let mut f = fs::File::create_new(&tmp).context("无法写入程序目录，请检查权限")?;
    let result = (|| {
        f.write_all(data)?;
        f.sync_all()?;
        drop(f);
        ensure!(fs::read(&tmp)? == data, "写入校验失败");
        move_new(exe, &backup).context("无法备份旧版本")?;
        if let Err(e) = move_new(&tmp, exe) {
            move_new(&backup, exe).context("恢复失败，请检查程序目录中的备份")?;
            return Err(e).context("更新失败，已恢复旧版本");
        }
        Ok(Replacement {
            exe: exe.into(),
            backup,
        })
    })();
    if result.is_err() {
        let _ = fs::remove_file(tmp);
    }
    result
}
impl Replacement {
    pub fn restore(&self) -> Result<()> {
        let failed = self
            .exe
            .with_extension(format!("{}.failed", std::process::id()));
        move_new(&self.exe, &failed)?;
        move_new(&self.backup, &self.exe)?;
        let _ = fs::remove_file(failed);
        Ok(())
    }
    pub fn restart(self) -> Result<()> {
        use std::process::Stdio;
        let mut child = Command::new(&self.exe)
            .args(["--update-start", "--background"])
            .stdout(Stdio::piped())
            .spawn();
        if let Ok(p) = &mut child {
            let mut pipe = p.stdout.take().unwrap();
            let (tx, rx) = mpsc::channel();
            std::thread::spawn(move || {
                let mut b = [0; 2];
                if pipe.read_exact(&mut b).is_ok() && &b == b"OK" {
                    let _ = tx.send(());
                }
            });
            if rx.recv_timeout(Duration::from_secs(12)).is_ok() {
                return Ok(());
            }
            if p.try_wait()?.is_none() {
                p.kill()?;
                p.wait()?;
            }
        }
        self.restore().context("恢复失败，请检查程序目录中的备份")?;
        Command::new(&self.exe).arg("--background").spawn()?;
        anyhow::bail!("新版启动失败，已恢复原版本")
    }
}
pub fn ready() {
    if std::env::args_os()
        .nth(1)
        .is_some_and(|a| a == "--update-start")
    {
        let mut out = std::io::stdout().lock();
        let _ = out.write_all(b"OK");
        let _ = out.flush();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn stable_upgrade_only() -> Result<()> {
        let release = |tag: &str| {
            serde_json::to_vec(&serde_json::json!({
                "tag_name":tag, "draft":false, "prerelease":false,
                "assets":[{"name":ASSET,"size":123},{"name":"SleepGate-windows-x64.exe.sig","size":64}]
            }))
            .unwrap()
        };
        assert!(parse(&release("v0.3.2"), "0.4.0")?.is_none());
        assert!(parse(&release("v0.4.0"), "0.4.0")?.is_none());
        assert!(parse(&release("v0.10.0"), "0.4.0")?.is_some());
        assert!(parse(&release("v1.0.0-beta"), "0.4.0").is_err());
        assert!(parse(&release("v0.5.0/../"), "0.4.0").is_err());
        assert!(verify("v1.0.0", b"corrupt", &[0; 64]).is_err());
        Ok(())
    }
    #[test]
    #[ignore = "Requires the locally signed release artifacts"]
    fn publisher_signature() -> Result<()> {
        let tag = format!("v{CURRENT}");
        let dir = Path::new("../../releases").join(&tag);
        let exe = fs::read(dir.join(ASSET))?;
        let sig = fs::read(dir.join(format!("{ASSET}.sig")))?;
        verify(&tag, &exe, &sig)?;
        assert!(verify("v0.0.0", &exe, &sig).is_err());
        Ok(())
    }
    #[test]
    fn backup_and_rollback() -> Result<()> {
        let dir =
            std::env::temp_dir().join(format!("sleepgate-update-test-{}", std::process::id()));
        fs::create_dir(&dir)?;
        let exe = dir.join("SleepGate.exe");
        fs::write(&exe, b"old")?;
        let update = replace(&exe, b"new")?;
        assert_eq!(fs::read(&exe)?, b"new");
        assert_eq!(fs::read(&update.backup)?, b"old");
        assert!(replace(&exe, b"other").is_err());
        update.restore()?;
        assert_eq!(fs::read(&exe)?, b"old");
        fs::remove_file(exe)?;
        fs::remove_dir(dir)?;
        Ok(())
    }
}
