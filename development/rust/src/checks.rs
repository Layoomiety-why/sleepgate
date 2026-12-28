use crate::policy::*;
use chrono::{Duration, NaiveDateTime};
use serde_json::{json, Value};
use std::{env, fs};
pub fn run() -> Result<Value> {
    let d = env::temp_dir().join(format!(
        "SleepGate-check-{}-{}",
        std::process::id(),
        chrono::Utc::now().timestamp_nanos_opt().unwrap()
    ));
    fs::create_dir(&d).map_err(|e| e.to_string())?;
    let mut checks = vec![];
    macro_rules! check {
        ($expr:expr) => {
            if !$expr {
                return Err(stringify!($expr).into());
            } else {
                checks.push(stringify!($expr))
            }
        };
    }
    let result = (|| {
        let mut e = Engine::load(d.clone())?;
        let t = "2026-12-20T23:00:00".parse::<NaiveDateTime>().unwrap();
        let hour = Duration::hours(1);
        check!(!e.enabled());
        let mut custom = e.cfg.clone();
        custom["start"] = json!("22:35");
        custom["end"] = json!("06:15");
        atomic(&d.join("config.json"), &custom)?;
        let saved = Engine::load(d.clone())?;
        check!(crate::ui::schedule_labels(&saved) == ("22:35".into(), "次日 06:15 结束".into()));
        let mut c = e.cfg.clone();
        c["enabled"] = json!(true);
        e.save(c, t - hour * 12)?;
        check!(e.active(t - hour * 11, "cutoff"));
        check!(!e.active(t - hour * 11 - Duration::seconds(1), "cutoff"));
        check!(e.reminder(t - Duration::minutes(5), false) == Some(t));
        check!(e.reminder(t - Duration::minutes(6), false).is_none());
        check!(!e.blocked(t - Duration::seconds(1), 100.)?);
        check!(e.blocked(t, 100.)?);
        check!(e.challenge.len() == 64);
        let mut off = e.cfg.clone();
        off["enabled"] = json!(false);
        check!(e.save(off.clone(), t).is_err());
        for _ in 0..5 {
            check!(!e.unlock(b"wrong", t, 100.)?)
        }
        check!(e.retry(100.) == 30);
        e.challenge = password()?;
        check!(e.retry(100.) == 30);
        e = Engine::load(d.clone())?;
        check!(e.retry(110.) == 20);
        check!(e.blocked(t + hour, 110.)?);
        check!(!e.unlock(&e.challenge.clone(), t + hour, 110.)?);
        check!(e.unlock(&e.challenge.clone(), t + hour, 131.)?);
        e = Engine::load(d.clone())?;
        check!(!e.blocked(t + hour * 2, 140.)?);
        check!(!e.active(t + hour * 8, "start"));
        check!(e.blocked(t + hour * 24, 99999.)?);
        check!(
            (serde_json::from_slice::<Value>(&fs::read(d.join("state.json")).unwrap()).unwrap())
                ["window"]
                == "2026-12-21T23:00:00"
        );
        e.save(off, t + hour * 8)?;
        check!(!e.enabled() && e.cfg["autostart"] == true);
        let mut c = e.cfg.clone();
        c["cutoff"] = json!("23:00");
        check!(validate(&mut c, false).is_err());
        validate(&mut c, true)?;
        check!(c["cutoff"] == "22:59");
        c["start"] = json!("00:30");
        validate(&mut c, false)?;
        c["reminder_minutes"] = json!(121);
        check!(validate(&mut c, false).is_err());
        // Old profiles may contain unused credentials or an unexpired timed release.
        let mut old = e.cfg.clone();
        old["enabled"] = json!(true);
        old["days"] = json!([1]);
        old["password"] = json!("obsolete-test-only");
        for key in [
            "reminder_minutes",
            "reminder_enabled",
            "cutoff_reminder_enabled",
            "cutoff_reminder_minutes",
        ] {
            old.as_object_mut().unwrap().remove(key);
        }
        atomic(&d.join("config.json"), &old)?;
        atomic(
            &d.join("state.json"),
            &json!({"window":"2026-12-20T23:00:00","grace_until":881.0}),
        )?;
        e = Engine::load(d.clone())?;
        check!(e.cfg.get("password").is_none() && e.cfg.get("days").is_none());
        check!(e.cfg["reminder_minutes"] == 5);
        check!(e.cfg["reminder_enabled"] == true && e.cfg["cutoff_reminder_enabled"] == false);
        check!(e
            .reminder(t - hour * 11 - Duration::minutes(1), true)
            .is_none());
        check!(!e.blocked(t, 880.)?);
        e = Engine::load(d.clone())?;
        check!(!e.blocked(t + hour, 890.)?);
        let mut changed = e.cfg.clone();
        changed["end"] = json!("06:59");
        e.save(changed, t - hour * 13)?;
        check!(e.blocked(t + hour, 891.)?);
        let code = e.challenge.clone();
        check!(e.blocked(t + hour * 2, 900.)? && code == e.challenge);
        for delay in [0, 0, 0, 0, 30, 60, 120, 240, 300, 300] {
            e = Engine::load(d.clone())?;
            let epoch = 1000. + delay as f64 * 20. + if delay == 300 { 1000. } else { 0. };
            let now = epoch + e.retry(epoch) as f64 + 1.;
            check!(!e.unlock(b"wrong", t, now)?);
            check!(e.retry(now) == delay);
        }
        let mut disabled = e.cfg.clone();
        disabled["enabled"] = json!(false);
        e.save(disabled, t + hour * 9)?;
        let mut schedule = e.cfg.clone();
        schedule["start"] = json!("00:30");
        schedule["cutoff"] = json!("00:10");
        schedule["reminder_minutes"] = json!(120);
        schedule["cutoff_reminder_enabled"] = json!(true);
        schedule["cutoff_reminder_minutes"] = json!(0);
        schedule["enabled"] = json!(true);
        e.save(schedule, t - hour)?;
        e = Engine::load(d.clone())?;
        check!(crate::ui::schedule_labels(&e).1 == "06:59 结束");
        let cutoff = t + Duration::minutes(70);
        check!(e.reminder(t - Duration::minutes(30), false) == Some(t + Duration::minutes(90)));
        check!(e.reminder(t - Duration::minutes(31), false).is_none());
        check!(e.reminder(cutoff - Duration::seconds(1), true).is_none());
        check!(e.reminder(cutoff, true) == Some(cutoff));
        check!(e.reminder(cutoff + Duration::seconds(59), true) == Some(cutoff));
        check!(e.reminder(cutoff + Duration::minutes(1), true).is_none());
        for invalid in [json!(-1), json!(121), json!(1.5), json!("5"), Value::Null] {
            for key in ["reminder_minutes", "cutoff_reminder_minutes"] {
                let mut bad = e.cfg.clone();
                bad[key] = invalid.clone();
                check!(validate(&mut bad, false).is_err());
            }
        }
        let mut changed = e.cfg.clone();
        changed["reminder_minutes"] = json!(0);
        e.save(changed, t)?;
        let start = t + Duration::minutes(90);
        check!(e.reminder(start - Duration::seconds(1), false).is_none());
        check!(e.reminder(start + Duration::seconds(1), false) == Some(start));
        check!(e.reminder(start + Duration::minutes(1), false).is_none());
        let mut changed = e.cfg.clone();
        changed["reminder_minutes"] = json!(120);
        changed["reminder_enabled"] = json!(false);
        changed["cutoff_reminder_minutes"] = json!(120);
        e.save(changed, t)?;
        check!(e.reminder(t, false).is_none() && e.reminder(t, true) == Some(cutoff));
        let mut off = e.cfg.clone();
        off["enabled"] = json!(false);
        e.save(off, t)?;
        check!(e.reminder(t, true).is_none());
        let prev = e.cfg.clone();
        e.dir = d.join("config.json");
        let mut c = prev.clone();
        c["enabled"] = json!(true);
        check!(e.save(c, t).is_err() && e.cfg == prev);
        check!(Engine::load(d.clone())?.cfg == prev);
        Ok(
            json!({"version":env!("CARGO_PKG_VERSION"),"build_input_sha256":env!("BUILD_INPUT_SHA256"),"passed":true,"checks":checks}),
        )
    })();
    let _ = fs::remove_dir_all(&d);
    result
}
#[test]
fn isolated() {
    run().unwrap();
}
#[test]
fn times() {
    for m in 0..1440 {
        assert_eq!(minutes(&clock(m)), Ok(m))
    }
    for s in ["25:00", "07:60", "07:1", "下午", "-1:00"] {
        assert!(minutes(s).is_err())
    }
}
#[test]
fn random_groups() {
    for _ in 0..100 {
        let v = password().unwrap();
        assert!(v.iter().all(u8::is_ascii_graphic));
        assert_eq!(v.len(), 64)
    }
}
