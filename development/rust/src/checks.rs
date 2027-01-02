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
        // Fresh logons before and after midnight must evaluate the saved plan
        // immediately, even if the machine was off when the start time passed.
        let reboot = d.join("login");
        fs::create_dir_all(&reboot).map_err(|err| err.to_string())?;
        atomic(&reboot.join("config.json"), &e.cfg)?;
        let mut login = Engine::load(reboot.clone())?;
        check!(login.blocked(t + hour * 2, 101.)? && login.challenge.len() == 64);
        login = Engine::load(reboot.clone())?;
        check!(login.blocked(t + hour * 3, 102.)?);
        check!(login.unlock(&login.challenge.clone(), t + hour * 3, 103.)?);
        login = Engine::load(reboot)?;
        check!(!login.blocked(t + hour * 4, 104.)? && login.challenge.is_empty());
        check!(!login.blocked(t + hour * 8, 105.)?);
        check!(login.blocked(t + hour * 24, 106.)? && login.challenge.len() == 128);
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
        schedule["cutoff_reminder_minutes"] = json!(1);
        schedule["enabled"] = json!(true);
        // A cutoff that has already passed today cannot be saved.
        check!(e.save(schedule.clone(), t - hour).is_err());
        atomic(&d.join("config.json"), &schedule)?;
        e = Engine::load(d.clone())?;
        check!(crate::ui::schedule_labels(&e).1 == "06:59 结束");
        let cutoff = t + Duration::minutes(70);
        check!(e.reminder(t - Duration::minutes(30), false) == Some(t + Duration::minutes(90)));
        check!(e.reminder(t - Duration::minutes(31), false).is_none());
        check!(e.reminder(cutoff - Duration::seconds(61), true).is_none());
        check!(e.reminder(cutoff - Duration::seconds(60), true) == Some(cutoff));
        check!(e.reminder(cutoff, true).is_none());
        for invalid in [
            json!(0),
            json!(-1),
            json!(121),
            json!(1.5),
            json!("5"),
            Value::Null,
        ] {
            for key in ["reminder_minutes", "cutoff_reminder_minutes"] {
                let mut bad = e.cfg.clone();
                bad[key] = invalid.clone();
                check!(validate(&mut bad, false).is_err());
            }
        }
        let mut changed = e.cfg.clone();
        changed["reminder_minutes"] = json!(1);
        e.save(changed, t)?;
        let start = t + Duration::minutes(90);
        check!(e.reminder(start - Duration::seconds(1), false) == Some(start));
        check!(e.reminder(start, false).is_none());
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
        let prefs = d.join("preferences");
        fs::create_dir(&prefs).map_err(|x| x.to_string())?;
        let mut locked = Engine::load(prefs.clone())?;
        let mut cfg = locked.cfg.clone();
        cfg["enabled"] = json!(true);
        locked.save(cfg, t - hour * 13)?;
        let cutoff = t - hour * 11;
        let schedule = locked.cfg.clone();
        for (k, v) in [
            ("start", json!("22:00")),
            ("end", json!("06:00")),
            ("cutoff", json!("13:00")),
            ("enabled", json!(false)),
            ("keyboard_guard", json!(false)),
            ("unknown", json!(42)),
        ] {
            let mut change = schedule.clone();
            change[k] = v;
            change["autostart"] = json!(false);
            check!(locked.save(change, cutoff).is_err());
            check!(Engine::load(prefs.clone())?.cfg == schedule);
        }
        for (k, v) in [
            ("autostart", json!(false)),
            ("reminder_enabled", json!(false)),
            ("reminder_minutes", json!(120)),
            ("cutoff_reminder_enabled", json!(true)),
            ("cutoff_reminder_minutes", json!(1)),
            ("reminder_enabled", json!(true)),
        ] {
            let mut change = locked.cfg.clone();
            change[k] = v;
            locked.save(change.clone(), cutoff)?;
            locked = Engine::load(prefs.clone())?;
            check!(locked.cfg == change);
        }
        let mut invalid = locked.cfg.clone();
        invalid["reminder_minutes"] = json!(121);
        check!(locked.save(invalid, cutoff).is_err());
        check!(locked.blocked(t, 10.)?);
        let code = locked.challenge.clone();
        for _ in 0..5 {
            check!(!locked.unlock(b"bad", t, 10.)?);
        }
        let mut change = locked.cfg.clone();
        change["autostart"] = json!(true);
        locked.save(change, t + hour * 2)?;
        check!(locked.retry(10.) == 30 && locked.challenge == code);
        locked = Engine::load(prefs.clone())?;
        check!(locked.retry(11.) == 29 && locked.blocked(t + hour * 2, 11.)?);
        let code = locked.challenge.clone();
        check!(locked.unlock(&code, t + hour * 2, 42.)?);
        let state = fs::read(prefs.join("state.json")).unwrap();
        let mut change = locked.cfg.clone();
        change["cutoff_reminder_enabled"] = json!(false);
        locked.save(change, t + hour * 3)?;
        locked = Engine::load(prefs.clone())?;
        check!(!locked.blocked(t + hour * 4, 50.)?);
        check!(fs::read(prefs.join("state.json")).unwrap() == state);
        check!(locked.recent(t + hour * 9) == 1);
        let mut change = locked.cfg.clone();
        change["enabled"] = json!(false);
        check!(!locked.locked(t + hour * 4));
        locked.save(change.clone(), t + hour * 4)?;
        locked.save(change, t + hour * 8)?;
        check!(!locked.enabled());
        let day = Duration::days(1);
        let plans = d.join("plans");
        fs::create_dir_all(&plans).unwrap();
        let mut plan = Engine::load(plans.clone())?;
        let morning = t - hour * 15;
        let mut cfg = plan.cfg.clone();
        cfg["enabled"] = json!(true);
        cfg["end"] = json!("05:00");
        for (k, v) in [
            ("start", "07:00"),
            ("start", "08:00"),
            ("cutoff", "07:59"),
            ("cutoff", "08:00"),
            ("cutoff", "23:00"),
            ("end", "23:00"),
            ("end", "12:00"),
        ] {
            let mut bad = cfg.clone();
            bad[k] = json!(v);
            check!(plan.save(bad, morning).is_err());
        }
        plan.save(cfg, morning)?;
        check!(!plan.locked(cutoff - Duration::seconds(1)) && plan.locked(cutoff));
        check!(plan.locked(t + hour * 6 - Duration::seconds(1)) && !plan.locked(t + hour * 6));
        let mut draft = plan.cfg.clone();
        draft["start"] = json!("22:30");
        check!(plan.save(draft.clone(), cutoff).is_err());
        check!(plan.blocked(t, 50.)?);
        check!(plan.unlock(&plan.challenge.clone(), t, 51.)?);
        check!(!plan.locked(t) && plan.edit_day(t) == (t + day).date());
        draft["start"] = json!("23:30");
        plan.save(draft, t + Duration::minutes(15))?;
        plan = Engine::load(plans.clone())?;
        check!(!plan.blocked(t + Duration::minutes(30), 52.)? && !plan.locked(t + hour));
        let mut change = plan.cfg.clone();
        change["end"] = json!("09:00");
        plan.save(change, t + hour * 2)?;
        plan = Engine::load(plans)?;
        check!(!plan.blocked(t + hour * 3, 53.)? && !plan.locked(t + hour * 3));
        check!(plan.locked(cutoff + day));
        check!(plan.blocked(t + day + Duration::minutes(30), 54.)? && plan.challenge.len() == 128);
        let mut exact = Engine::load(d.join("exact"))?;
        let mut zero = exact.cfg.clone();
        zero["enabled"] = json!(true);
        zero["start"] = json!("00:00");
        zero["cutoff"] = json!("22:00");
        exact.save(zero, morning)?;
        check!(!exact.blocked(t + hour - Duration::seconds(1), 0.)?);
        check!(exact.blocked(t + hour, 1.)? && exact.allow_update(t + hour).is_err());
        check!(!exact.blocked(t + hour * 8, 2.)? && exact.allow_update(t + hour * 8).is_ok());
        let early = d.join("early");
        let mut dawn = Engine::load(early.clone())?;
        let mut cfg = dawn.cfg.clone();
        cfg["enabled"] = json!(true);
        cfg["cutoff"] = json!("22:00");
        cfg["start"] = json!("00:30");
        cfg["end"] = json!("08:00");
        cfg["reminder_minutes"] = json!(60);
        let midnight = t + hour;
        let start = midnight + Duration::minutes(30);
        check!(ordered(0, 480, 1320) && !ordered(480, 480, 1320));
        check!(dawn.save(cfg.clone(), t - hour).is_err());
        dawn.save(cfg, midnight - day)?;
        check!(!dawn.blocked(start - day, 0.)? && !dawn.locked(start - day));
        check!(dawn.reminder(midnight - day, false).is_none());
        check!(!dawn.locked(t - hour - Duration::seconds(1)) && dawn.locked(t - hour));
        check!(dawn.reminder(t + Duration::minutes(30), false) == Some(start));
        dawn = Engine::load(early.clone())?;
        check!(dawn.allow_update(t - hour).is_err() && dawn.allow_update(t - hour * 2).is_ok());
        check!(dawn.locked(midnight) && !dawn.blocked(start - Duration::seconds(1), 1.)?);
        check!(dawn.blocked(start, 2.)? && dawn.locked(start));
        check!(!dawn.locked(midnight + hour * 8));
        check!(dawn.unlock(&dawn.challenge.clone(), start, 3.)?);
        dawn = Engine::load(early.clone())?;
        check!(dawn.allow_update(start).is_ok());
        check!(dawn.released(start) && dawn.edit_day(start) == start.date());
        let mut cfg = dawn.cfg.clone();
        cfg["start"] = json!("01:00");
        dawn.save(cfg, start)?;
        dawn = Engine::load(early)?;
        check!(!dawn.blocked(midnight + hour, 4.)? && !dawn.locked(midnight + hour));
        check!(dawn.locked(t + day - hour) && dawn.blocked(midnight + day + hour, 5.)?);
        check!(dawn.challenge.len() == 128);
        let roll = d.join("rolling");
        fs::create_dir(&roll).map_err(|x| x.to_string())?;
        let mut test = Engine::load(roll.clone())?;
        let mut cfg = test.cfg.clone();
        cfg["enabled"] = json!(true);
        test.save(cfg, t - hour * 13)?;
        let day = Duration::days(1);
        for i in 0..4 {
            let night = t + day * i;
            test = Engine::load(roll.clone())?;
            check!(test.recent(night - hour) == i as usize);
            check!(test.blocked(night, 100.)?);
            check!(test.challenge.len() == 64 << i);
            for line in test.challenge.chunks_exact(64) {
                check!(
                    line.iter().any(u8::is_ascii_lowercase)
                        && line.iter().any(u8::is_ascii_uppercase)
                        && line.iter().any(u8::is_ascii_digit)
                        && line.iter().any(u8::is_ascii_punctuation)
                );
            }
            check!(!test.unlock(b"wrong", night, 100.)?);
            check!(test.recent(night + hour * 2) == i as usize);
            let code = test.challenge.clone();
            check!(test.unlock(&code, night + hour * 2, 101.)?);
            test = Engine::load(roll.clone())?;
            check!(!test.unlock(&code, night + hour * 3, 102.)?);
            check!(!test.blocked(night + hour * 4, 103.)?);
            check!(test.recent(night + hour * 4) == i as usize);
            check!(test.recent(night + hour * 9) == i as usize + 1);
        }
        for i in 4..8 {
            let night = t + day * i;
            check!(test.blocked(night, 500.)? && test.challenge.is_empty());
            check!(!test.unlock(&[], night, 500.)?);
            test = Engine::load(roll.clone())?;
            check!(test.blocked(night + hour * 3, 501.)? && test.challenge.is_empty());
            check!(!test.blocked(night + hour * 8, 502.)?);
        }
        let mut paused = test.cfg.clone();
        paused["enabled"] = json!(false);
        test.save(paused, t + day * 7 + hour * 9)?;
        test = Engine::load(roll.clone())?;
        check!(!test.enabled() && test.recent(t + day * 7 + hour * 9) == 3);
        let mut resumed = test.cfg.clone();
        resumed["enabled"] = json!(true);
        test.save(resumed, t + day * 7 + hour * 10)?;
        let later = t + day * 8;
        check!(test.blocked(later, 600.)? && test.challenge.len() == 512);
        let code = test.challenge.clone();
        test.dir = roll.join("config.json");
        check!(test.unlock(&code, later, 600.).is_err());
        test = Engine::load(roll.clone())?;
        check!(test.blocked(later, 600.)? && test.recent(later + hour * 9) == 2);
        check!(test.blocked(t + day * 11, 700.)? && test.challenge.len() == 64);
        atomic(
            &roll.join("state.json"),
            &json!({"window":"2026-12-20T23:00:00","released_window":"2026-12-20T23:00:00/2026-12-21T07:00:00"}),
        )?;
        // Simulate a pre-effective_day installation with only a released_window.
        let mut historical = test.cfg.clone();
        historical.as_object_mut().unwrap().remove("effective_day");
        atomic(&roll.join("config.json"), &historical)?;
        test = Engine::load(roll)?;
        check!(!test.blocked(t, 100.)? && test.recent(t + day) == 1);
        check!(test.blocked(t + day, 200.)? && test.challenge.len() == 128);
        let mut legacy = e.cfg.clone();
        legacy["reminder_minutes"] = json!(0);
        check!(validate(&mut legacy, true).is_ok());
        check!(validate(&mut legacy, false).is_err());
        let prev = e.cfg.clone();
        e.dir = d.join("config.json");
        let mut c = prev.clone();
        c["enabled"] = json!(true);
        c["autostart"] = json!(false);
        c["enabled"] = prev["enabled"].clone();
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
