use chrono::{Duration, NaiveDate, NaiveDateTime as Time};
use serde_json::{json, Value};
use std::{
    fs,
    io::{self, Write},
    path::{Path, PathBuf},
    time::Instant,
};
use windows_sys::Win32::Security::Cryptography::{
    BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG,
};
pub type Result<T> = std::result::Result<T, String>;
pub fn minutes(s: &str) -> Result<i64> {
    let err = "时间格式应为 HH:MM";
    let (a, b) = s.split_once(':').ok_or(err)?;
    if a.len() != 2 || b.len() != 2 || !a.bytes().chain(b.bytes()).all(|c| c.is_ascii_digit()) {
        return Err(err.into());
    }
    let (h, m) = (a.parse::<i64>().unwrap(), b.parse::<i64>().unwrap());
    if h > 23 || m > 59 {
        return Err(err.into());
    }
    Ok(h * 60 + m)
}
pub fn clock(m: i64) -> String {
    let m = m.rem_euclid(1440);
    format!("{:02}:{:02}", m / 60, m % 60)
}
pub fn ordered(start: i64, end: i64, cutoff: i64) -> bool {
    (1..(end - cutoff).rem_euclid(1440)).contains(&(start - cutoff).rem_euclid(1440))
}
pub fn validate(c: &mut Value, legacy: bool) -> Result<()> {
    for k in [
        "enabled",
        "autostart",
        "keyboard_guard",
        "reminder_enabled",
        "cutoff_reminder_enabled",
    ] {
        if !c[k].is_boolean() {
            return Err(format!("开关无效 {k}"));
        }
    }
    for key in ["reminder_minutes", "cutoff_reminder_minutes"] {
        if !(legacy && c[key] == 0) && !matches!(c[key].as_i64(), Some(1..=120)) {
            return Err("提前时间须为 1 到 120 的整数".into());
        }
    }
    for (k, max) in [("emergency_minutes", 120), ("max_emergencies", 10)] {
        if !(1..=max).contains(&c[k].as_i64().unwrap_or(0)) {
            return Err(format!("请输入 1 到 {max} 之间的整数"));
        }
    }
    let t = |k: &str| minutes(c[k].as_str().unwrap_or(""));
    let (a, b) = (t("start")?, t("end")?);
    let gap = (a - b).rem_euclid(1440);
    let missing = c.get("cutoff").is_none();
    let d = if missing { 720 } else { t("cutoff")? };
    if gap == 0 {
        return Err("开始和结束时间不能相同".into());
    }
    if !ordered(a, b, d) {
        if legacy && (missing || a == d) {
            c["cutoff"] = json!(clock(if gap > 1 { a - 1 } else { a }))
        } else {
            return Err("修改截止须晚于起床，早于下次锁屏".into());
        }
    } else if missing {
        c["cutoff"] = json!("12:00")
    }
    Ok(())
}
fn read(path: PathBuf) -> Result<Value> {
    match fs::read(path) {
        Ok(bytes) => serde_json::from_slice::<Value>(&bytes)
            .ok()
            .filter(Value::is_object)
            .ok_or("数据格式错误，请保留原文件并检查备份".into()),
        Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(json!({})),
        Err(e) => Err(e.to_string()),
    }
}
pub fn atomic(path: &Path, v: &Value) -> Result<()> {
    let tmp = path.with_extension(format!(
        "{}-{}.tmp",
        std::process::id(),
        chrono::Utc::now().timestamp_nanos_opt().unwrap_or(0)
    ));
    let save = || -> io::Result<()> {
        fs::create_dir_all(path.parent().unwrap())?;
        let mut f = fs::File::create_new(&tmp)?;
        f.write_all(v.to_string().as_bytes())?;
        f.sync_all()?;
        drop(f);
        for n in 1..=4 {
            match fs::rename(&tmp, path) {
                Err(e) if e.kind() == io::ErrorKind::PermissionDenied => {
                    std::thread::sleep(std::time::Duration::from_millis(50 * n))
                }
                r => return r,
            }
        }
        fs::rename(&tmp, path)
    };
    let r = save();
    if r.as_ref()
        .is_err_and(|e| e.kind() != io::ErrorKind::AlreadyExists)
    {
        let _ = fs::remove_file(tmp);
    }
    r.map_err(|e| e.to_string())
}
pub fn password() -> Result<Vec<u8>> {
    let mut buf = [0u8; 128];
    loop {
        if unsafe {
            BCryptGenRandom(
                std::ptr::null_mut(),
                buf.as_mut_ptr(),
                128,
                BCRYPT_USE_SYSTEM_PREFERRED_RNG,
            )
        } != 0
        {
            return Err("随机数生成失败".into());
        }
        let v: Vec<_> = buf
            .iter()
            .filter(|&&b| b < 188)
            .map(|b| 33 + b % 94)
            .take(64)
            .collect();
        if v.len() == 64
            && v.iter().any(u8::is_ascii_lowercase)
            && v.iter().any(u8::is_ascii_uppercase)
            && v.iter().any(u8::is_ascii_digit)
            && v.iter().any(u8::is_ascii_punctuation)
        {
            return Ok(v);
        }
    }
}
pub const ROW: usize = 64;
pub fn rows(count: usize) -> usize {
    if count >= 4 {
        0
    } else {
        1 << count
    }
}
pub fn challenge(count: usize) -> Result<Vec<u8>> {
    let mut out = Vec::with_capacity(rows(count) * ROW);
    for _ in 0..rows(count) {
        out.extend(password()?);
    }
    Ok(out)
}
type Days = std::collections::BTreeSet<NaiveDate>;
fn history(state: &Value) -> Result<Days> {
    if let Some(value) = state.get("unlock_days") {
        return value
            .as_array()
            .ok_or("解锁记录格式无效")?
            .iter()
            .map(|v| {
                v.as_str()
                    .and_then(|x| x.parse().ok())
                    .ok_or_else(|| "解锁日期无效".to_string())
            })
            .collect();
    }
    // Legacy versions kept one released window, not a full event log.
    let mut days = Days::new();
    if let Some((start, _)) = state["released_window"]
        .as_str()
        .and_then(|k| k.split_once('/'))
    {
        if state["window"] == start {
            if let Ok(t) = start.parse::<Time>() {
                days.insert(t.date());
            }
        }
    }
    Ok(days)
}
fn day_list(days: &Days) -> Value {
    json!(days.iter().map(ToString::to_string).collect::<Vec<_>>())
}
pub struct Engine {
    pub dir: PathBuf,
    pub cfg: Value,
    state: Value,
    days: Days,
    deadline: Option<Instant>,
    pub challenge: Vec<u8>,
    key: String,
}
fn iso(t: Time) -> String {
    t.format("%Y-%m-%dT%H:%M:%S").to_string()
}
impl Engine {
    pub fn load(dir: PathBuf) -> Result<Self> {
        let mut cfg = json!({"version":1,"enabled":false,"start":"23:00","end":"07:00","emergency_minutes":15,"max_emergencies":1,"autostart":true,"keyboard_guard":true,"reminder_minutes":5,
            "reminder_enabled":true,"cutoff_reminder_enabled":false,"cutoff_reminder_minutes":15});
        let obj = cfg.as_object_mut().unwrap();
        obj.extend(read(dir.join("config.json"))?.as_object().unwrap().clone());
        obj.remove("password");
        obj.remove("days");
        validate(&mut cfg, true)?;
        let state = read(dir.join("state.json"))?;
        for k in ["grace_until", "retry_after", "failures"] {
            if state.get(k).is_some_and(|v| !v.is_number()) {
                return Err("状态文件数值无效".into());
            }
        }
        Ok(Self {
            dir,
            cfg,
            days: history(&state)?,
            state,
            deadline: None,
            challenge: vec![],
            key: String::new(),
        })
    }
    pub fn enabled(&self) -> bool {
        self.cfg["enabled"] == true
    }
    pub fn time(&self, k: &str) -> i64 {
        minutes(self.cfg[k].as_str().unwrap()).unwrap()
    }
    pub fn next(&self, now: Time, k: &str) -> Time {
        let t = now.date().and_hms_opt(0, 0, 0).unwrap() + Duration::minutes(self.time(k));
        if t <= now {
            t + Duration::days(1)
        } else {
            t
        }
    }
    pub fn active(&self, now: Time, k: &str) -> bool {
        let next = self.next(now, k);
        self.enabled()
            && self.next(now, "end") < next
            && self.effective(next - Duration::days(1), k)
    }
    // effective_day anchors the cutoff. A smaller start belongs to the following day.
    fn effective(&self, target: Time, k: &str) -> bool {
        let after_midnight = k == "start" && self.time("start") < self.time("cutoff");
        target.date() >= self.first_day() && (!after_midnight || target.date() > self.first_day())
    }
    fn first_day(&self) -> NaiveDate {
        self.cfg["effective_day"]
            .as_str()
            .and_then(|s| s.parse().ok())
            .unwrap_or(NaiveDate::MIN)
    }
    pub fn released(&self, now: Time) -> bool {
        self.active(now, "start")
            && self.state["released_window"]
                == format!(
                    "{}/{}",
                    iso(self.next(now, "start") - Duration::days(1)),
                    iso(self.next(now, "end"))
                )
    }
    pub fn locked(&self, now: Time) -> bool {
        self.active(now, "cutoff") && !self.released(now)
    }
    pub fn allow_update(&self, now: Time) -> Result<()> {
        if self.locked(now) || self.active(now, "start") && !self.released(now) {
            return Err("计划已锁定，暂不能安装".into());
        }
        Ok(())
    }
    pub fn edit_day(&self, now: Time) -> NaiveDate {
        // Keep the next cycle even if the user disables and re-enables after release.
        let mut day = now.date().max(self.first_day());
        if let Some((start, end)) = self.state["released_window"]
            .as_str()
            .and_then(|s| s.split_once('/'))
        {
            if let (Ok(a), Ok(b)) = (start.parse::<Time>(), end.parse::<Time>()) {
                if a <= now && now < b {
                    day = day.max(b.date());
                }
            }
        }
        day
    }
    pub fn validate_plan(&self, c: &Value, now: Time) -> Result<()> {
        if self.locked(now) {
            return Err("计划已锁定".into());
        }
        let at = |k: &str| minutes(c[k].as_str().unwrap_or(""));
        let (a, b, d) = (at("start")?, at("end")?, at("cutoff")?);
        let day = self.edit_day(now).and_hms_opt(0, 0, 0).unwrap();
        if day + Duration::minutes(d) <= now {
            return Err("修改截止须晚于当前时间".into());
        }
        if !ordered(a, b, d) {
            return Err("截止后须依次锁屏、结束，间隔小于24小时".into());
        }
        Ok(())
    }
    pub fn recent(&self, now: Time) -> usize {
        let next = self.next(now, "start");
        let mut date = next.date();
        if !self.effective(next, "start") {
            date = self.first_day()
                + Duration::days((self.time("start") < self.time("cutoff")) as i64);
        }
        if self.active(now, "start") {
            date -= Duration::days(1);
        }
        self.days.range(date - Duration::days(7)..date).count()
    }
    pub fn reminder(&self, now: Time, cutoff: bool) -> Option<Time> {
        let (key, enabled, lead) = if cutoff {
            (
                "cutoff",
                "cutoff_reminder_enabled",
                "cutoff_reminder_minutes",
            )
        } else {
            ("start", "reminder_enabled", "reminder_minutes")
        };
        if !self.enabled() || self.cfg[enabled] != true {
            return None;
        }
        let next = self.next(now, key);
        let minutes = self.cfg[lead].as_i64()?;
        if minutes == 0 {
            // next() advances at the exact boundary. Allow a late timer tick in this minute.
            let current = next - Duration::days(1);
            return (self.effective(current, key) && now - current < Duration::minutes(1))
                .then_some(current);
        }
        (self.effective(next, key) && next - now <= Duration::minutes(minutes)).then_some(next)
    }
    // Only these five preferences may change while the schedule is protected.
    pub fn check_changes(&self, c: &Value, now: Time) -> Result<()> {
        if !self.locked(now) {
            return Ok(());
        }
        let mut allowed = self.cfg.clone();
        for key in [
            "reminder_enabled",
            "reminder_minutes",
            "cutoff_reminder_enabled",
            "cutoff_reminder_minutes",
            "autostart",
        ] {
            allowed[key] = c[key].clone();
        }
        if &allowed != c {
            return Err(format!(
                "计划已锁定，{} 后可修改或退出",
                self.next(now, "end").format("%m月%d日 %H:%M")
            ));
        }
        Ok(())
    }
    pub fn save(&mut self, mut c: Value, now: Time) -> Result<()> {
        self.check_changes(&c, now)?;
        let mut off = self.cfg.clone();
        off["enabled"] = json!(false);
        let disable = c == off;
        let plan = c["enabled"] == true
            && (!self.enabled()
                || ["start", "end", "cutoff"]
                    .iter()
                    .any(|k| c[*k] != self.cfg[*k]));
        if plan {
            self.validate_plan(&c, now)?;
            c["effective_day"] = json!(self.edit_day(now).to_string());
        }
        let legacy = ["reminder_minutes", "cutoff_reminder_minutes"]
            .iter()
            .any(|k| c[*k] == 0 && self.cfg[*k] == 0);
        if ["reminder_minutes", "cutoff_reminder_minutes"]
            .iter()
            .any(|k| c[*k] == 0 && self.cfg[*k] != 0)
        {
            return Err("可填 1～120 分钟".into());
        }
        validate(&mut c, disable || legacy)?;
        atomic(&self.dir.join("config.json"), &c)?;
        self.cfg = c;
        Ok(())
    }
    fn commit(&mut self, s: Value) -> Result<()> {
        atomic(&self.dir.join("state.json"), &s)?;
        self.state = s;
        Ok(())
    }
    pub fn blocked(&mut self, now: Time, epoch: f64) -> Result<bool> {
        if !self.active(now, "start") {
            self.challenge.clear();
            return Ok(false);
        }
        let anchor = self.next(now, "start") - Duration::days(1);
        let start = iso(anchor);
        let key = format!("{start}/{}", iso(self.next(now, "end")));
        if self.state["window"] != start {
            self.challenge.clear();
            let mut days = self.days.clone();
            days.retain(|date| *date >= anchor.date() - Duration::days(7));
            self.commit(
                json!({"unlock_days":day_list(&days),"window":start,"used":0,"grace_until":0,"failures":0,"retry_after":0}),
            )?;
            self.days = days;
            self.deadline = None;
        }
        if self.state["grace_until"].as_f64().unwrap_or(0.) > epoch {
            let mut s = self.state.clone();
            s["unlock_days"] = day_list(&self.days);
            s["released_window"] = json!(key);
            s["grace_until"] = json!(0);
            self.commit(s)?;
        }
        if self.state["released_window"] == key {
            self.challenge.clear();
            return Ok(false);
        }
        let count = self.recent(now);
        if self.key != key || self.challenge.len() != rows(count) * ROW {
            self.challenge.clear();
            self.challenge = challenge(count)?;
            self.key = key;
        }
        Ok(true)
    }
    pub fn retry(&self, epoch: f64) -> u64 {
        let wall = self.state["retry_after"].as_f64().unwrap_or(0.) - epoch;
        wall.max(self.deadline.map_or(0., |d| {
            d.saturating_duration_since(Instant::now()).as_secs_f64()
        }))
        .ceil() as u64
    }
    pub fn unlock(&mut self, input: &[u8], now: Time, epoch: f64) -> Result<bool> {
        if !self.blocked(now, epoch)? || self.challenge.is_empty() || self.retry(epoch) > 0 {
            return Ok(false);
        }
        let mut s = self.state.clone();
        let ok = self.challenge == input;
        let failures = if ok {
            0
        } else {
            self.state["failures"]
                .as_u64()
                .unwrap_or(0)
                .saturating_add(1)
        };
        let delay = if failures < 5 {
            0
        } else {
            (30u64 << (failures - 5).min(4)).min(300)
        };
        s["failures"] = json!(failures);
        s["retry_after"] = json!(if delay == 0 { 0. } else { epoch + delay as f64 });
        let mut days = self.days.clone();
        if ok {
            days.insert((self.next(now, "start") - Duration::days(1)).date());
            s["unlock_days"] = day_list(&days);
            s["released_window"] = json!(self.key);
            s["grace_until"] = json!(0)
        }
        self.commit(s)?;
        self.deadline = Some(Instant::now() + std::time::Duration::from_secs(delay));
        if ok {
            self.days = days;
            self.challenge.clear()
        }
        Ok(ok)
    }
}
