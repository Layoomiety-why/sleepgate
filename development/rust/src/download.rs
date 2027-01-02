use super::*;
use std::{ffi::c_void, io, time::Instant};
use windows_sys::Win32::Networking::WinHttp::*;

struct Handle(*mut c_void);
impl Handle {
    fn new(raw: *mut c_void) -> io::Result<Self> {
        if raw.is_null() {
            Err(io::Error::last_os_error())
        } else {
            Ok(Self(raw))
        }
    }
}
impl Drop for Handle {
    fn drop(&mut self) {
        unsafe {
            WinHttpCloseHandle(self.0);
        }
    }
}
fn check(ok: i32) -> io::Result<()> {
    if ok == 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

// Drop children before their parent handles, including on early cancellation.
struct Response {
    request: Handle,
    _connection: Handle,
    _session: Handle,
}
impl Read for Response {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        let mut read = 0;
        unsafe {
            check(WinHttpReadData(
                self.request.0,
                buf.as_mut_ptr().cast(),
                buf.len().min(u32::MAX as usize) as u32,
                &mut read,
            ))?;
        }
        Ok(read as usize)
    }
}

fn request(url: &str, offset: usize) -> Result<(u32, String, Response)> {
    send(url, offset, "GET")
}
fn send(url: &str, offset: usize, method: &str) -> Result<(u32, String, Response)> {
    let (host, path) = url
        .strip_prefix("https://")
        .and_then(|s| s.split_once('/'))
        .context("更新地址无效")?;
    // Resolve the current user's proxy and bypass rules anew on each attempt.
    unsafe {
        let session = Handle::new(WinHttpOpen(
            wide(concat!("SleepGate/", env!("CARGO_PKG_VERSION"))).as_ptr(),
            WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
            null(),
            null(),
            0,
        ))?;
        check(WinHttpSetTimeouts(session.0, 12000, 12000, 15000, 30000))?;
        let connection = Handle::new(WinHttpConnect(session.0, wide(host).as_ptr(), 443, 0))?;
        let req = Handle::new(WinHttpOpenRequest(
            connection.0,
            wide(method).as_ptr(),
            wide(&format!("/{path}")).as_ptr(),
            null(),
            null(),
            null(),
            WINHTTP_FLAG_SECURE,
        ))?;
        let policy = WINHTTP_OPTION_REDIRECT_POLICY_DISALLOW_HTTPS_TO_HTTP;
        check(WinHttpSetOption(
            req.0,
            WINHTTP_OPTION_REDIRECT_POLICY,
            (&policy as *const u32).cast(),
            4,
        ))?;
        let headers = if offset > 0 {
            wide(&format!("Range: bytes={offset}-\r\n"))
        } else {
            wide("")
        };
        check(WinHttpSendRequest(
            req.0,
            headers.as_ptr(),
            (headers.len() - 1) as u32,
            null(),
            0,
            0,
            0,
        ))?;
        check(WinHttpReceiveResponse(req.0, null_mut()))?;
        let mut status = 0u32;
        check(WinHttpQueryHeaders(
            req.0,
            WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
            null(),
            (&mut status as *mut u32).cast(),
            &mut 4,
            null_mut(),
        ))?;
        let mut range = String::new();
        if status == 206 {
            let mut value = [0u16; 96];
            let mut bytes = std::mem::size_of_val(&value) as u32;
            check(WinHttpQueryHeaders(
                req.0,
                WINHTTP_QUERY_CONTENT_RANGE,
                null(),
                value.as_mut_ptr().cast(),
                &mut bytes,
                null_mut(),
            ))
            .context("续传响应无效")?;
            range = String::from_utf16_lossy(&value[..bytes as usize / 2]);
        }
        Ok((
            status,
            range,
            Response {
                request: req,
                _connection: connection,
                _session: session,
            },
        ))
    }
}

fn transient(error: &anyhow::Error) -> bool {
    error.downcast_ref::<io::Error>().is_some_and(|e| {
        matches!(
            e.kind(),
            io::ErrorKind::UnexpectedEof | io::ErrorKind::ConnectionReset | io::ErrorKind::TimedOut
        ) || matches!(
            e.raw_os_error().map(|n| n as u32),
            Some(
                ERROR_WINHTTP_TIMEOUT
                    | ERROR_WINHTTP_CANNOT_CONNECT
                    | ERROR_WINHTTP_CONNECTION_ERROR
                    | ERROR_WINHTTP_NAME_NOT_RESOLVED
                    | ERROR_WINHTTP_RESEND_REQUEST
            )
        )
    })
}

#[derive(Debug)]
struct Limited;
impl std::fmt::Display for Limited {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str("GitHub 请求受限")
    }
}
impl std::error::Error for Limited {}

// GitHub's public latest release link remains available when the API
// quota is exhausted. Only accept canonical stable tags from this repository.
fn public_release(current: &str) -> Result<Option<Release>> {
    let (status, _, page) = send(&format!("{REPO}/releases/latest"), 0, "HEAD")?;
    ensure!(status == 200, "无法读取正式发布页，HTTP {status}");
    let mut buf = [0u16; 512];
    let mut bytes = std::mem::size_of_val(&buf) as u32;
    unsafe {
        check(WinHttpQueryOption(
            page.request.0,
            WINHTTP_OPTION_URL,
            buf.as_mut_ptr().cast(),
            &mut bytes,
        ))?;
    }
    let url = String::from_utf16_lossy(&buf)
        .trim_end_matches('\0')
        .to_owned();
    let tag = url
        .strip_prefix(&format!("{REPO}/releases/tag/"))
        .context("发布页地址异常")?;
    if !newer(tag, current)? {
        return Ok(None);
    }
    let length = |suffix: &str| -> Result<u64> {
        let (status, _, r) = send(
            &format!("{REPO}/releases/download/{tag}/{ASSET}{suffix}"),
            0,
            "HEAD",
        )?;
        ensure!(status == 200, "发布附件不可用，HTTP {status}");
        let mut n = 0u32;
        unsafe {
            check(WinHttpQueryHeaders(
                r.request.0,
                WINHTTP_QUERY_CONTENT_LENGTH | WINHTTP_QUERY_FLAG_NUMBER,
                null(),
                (&mut n as *mut u32).cast(),
                &mut 4,
                null_mut(),
            ))?;
        }
        Ok(n as u64)
    };
    let size = length("")?;
    ensure!(
        (1..=LIMIT).contains(&size) && length(".sig")? == 64,
        "发布文件或签名不完整"
    );
    Ok(Some(Release {
        tag: tag.to_owned(),
        size,
    }))
}

pub(super) struct Transfer<'a> {
    tx: &'a Sender<State>,
}
impl<'a> Transfer<'a> {
    pub fn new(tx: &'a Sender<State>) -> Self {
        Self { tx }
    }
    pub fn latest(&self, current: &str) -> Result<Option<Release>> {
        match self.fetch(API, None) {
            Ok(data) => parse(&data, current),
            Err(e) if e.is::<Limited>() => self.retry(Duration::from_secs(1), |_| {
                self.tx.send(State::Checking)?;
                public_release(current)
            }),
            Err(e) => Err(e),
        }
    }
    pub fn fetch(&self, url: &str, size: Option<u64>) -> Result<Vec<u8>> {
        self.run(size, |offset| request(url, offset), Duration::from_secs(1))
    }
    fn run<R: Read>(
        &self,
        size: Option<u64>,
        mut open: impl FnMut(usize) -> Result<(u32, String, R)>,
        delay: Duration,
    ) -> Result<Vec<u8>> {
        let mut data = Vec::new();
        let file = size.is_some_and(|n| n > 64);
        self.retry(delay, |attempt| {
            if !file || data.len() as u64 == size.unwrap_or(0) {
                data.clear();
            }
            if attempt > 0 {
                if let Some(total) = size {
                    self.tx
                        .send(State::Downloading(data.len() as u64 * 100 / total, 0))?;
                } else {
                    self.tx.send(State::Checking)?;
                }
            }
            let (status, range, mut reader) = open(data.len())?;
            match status {
                200 => data.clear(),
                206 if file && !data.is_empty() => {
                    let total = size.unwrap();
                    ensure!(
                        range == format!("bytes {}-{}/{total}", data.len(), total - 1),
                        "续传位置不匹配"
                    );
                }
                403 | 429 if size.is_none() => return Err(Limited.into()),
                408 | 429 | 500 | 502 | 503 | 504 => {
                    return Err(io::Error::from(io::ErrorKind::TimedOut).into())
                }
                _ => anyhow::bail!("下载失败，HTTP {status}"),
            }
            let mut since = Instant::now();
            let mut baseline = data.len();
            let mut buf = [0u8; 32768];
            loop {
                let n = reader.read(&mut buf)?;
                if n == 0 {
                    break;
                }
                data.extend_from_slice(&buf[..n]);
                let len = data.len() as u64;
                ensure!(len <= size.unwrap_or(1024 * 1024), "文件大小异常");
                let elapsed = since.elapsed();
                if file && (elapsed >= Duration::from_millis(400) || Some(len) == size) {
                    let speed =
                        ((data.len() - baseline) as f64 / elapsed.as_secs_f64().max(0.001)) as u64;
                    self.tx
                        .send(State::Downloading(len * 100 / size.unwrap(), speed))?;
                    since = Instant::now();
                    baseline = data.len();
                }
            }
            if size.is_some_and(|n| n != data.len() as u64) {
                return Err(io::Error::from(io::ErrorKind::UnexpectedEof).into());
            }
            Ok(())
        })?;
        Ok(data)
    }

    fn retry<T>(&self, delay: Duration, mut action: impl FnMut(u32) -> Result<T>) -> Result<T> {
        for attempt in 0..=3 {
            if attempt > 0 {
                self.tx.send(State::Retrying(attempt))?;
                std::thread::sleep(delay * (1 << (attempt - 1)));
            }
            match action(attempt) {
                Err(e) if transient(&e) && attempt < 3 => continue,
                Err(e) if transient(&e) => anyhow::bail!("网络中断，已重试 3 次，请检查网络"),
                result => return result,
            }
        }
        unreachable!()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resume_or_restart() -> Result<()> {
        let bytes: Vec<_> = (0..200u8).collect();
        for resume in [true, false] {
            let (tx, rx) = mpsc::channel();
            let data = Transfer::new(&tx).run(
                Some(200),
                |at| {
                    if at == 0 {
                        return Ok((200, String::new(), &bytes[..80]));
                    }
                    assert_eq!(at, 80);
                    if resume {
                        Ok((206, "bytes 80-199/200".into(), &bytes[80..]))
                    } else {
                        Ok((200, String::new(), &bytes[..]))
                    }
                },
                Duration::ZERO,
            )?;
            assert_eq!(data, bytes);
            assert!(matches!(rx.try_recv(), Ok(State::Retrying(1))));
            assert!(matches!(rx.try_iter().last(),Some(State::Downloading(100,s)) if s>0));
        }
        Ok(())
    }

    #[test]
    fn reject_invalid_response() {
        let (tx, rx) = mpsc::channel();
        let t = Transfer::new(&tx);
        for status in [206, 404, 200] {
            let result = t.run(
                Some(100),
                |at| {
                    if at == 0 {
                        Ok((200, String::new(), io::Cursor::new(vec![0; 10])))
                    } else {
                        Ok((
                            status,
                            "bytes 11-99/100".into(),
                            io::Cursor::new(vec![0; 101]),
                        ))
                    }
                },
                Duration::ZERO,
            );
            assert!(result.is_err());
            assert_eq!(
                rx.try_iter()
                    .filter(|s| matches!(s, State::Retrying(_)))
                    .count(),
                1
            );
        }
    }

    #[test]
    fn bounded_retries_and_cancellation() {
        let (tx, rx) = mpsc::channel();
        let mut calls = 0;
        let t = Transfer::new(&tx);
        assert!(t
            .run(
                None,
                |_| {
                    calls += 1;
                    Ok((503, String::new(), io::empty()))
                },
                Duration::ZERO
            )
            .is_err());
        assert_eq!(calls, 4);
        drop(rx);
        assert!(t
            .run::<io::Empty>(
                Some(100),
                |_| {
                    calls += 1;
                    Err(io::Error::from_raw_os_error(ERROR_WINHTTP_CONNECTION_ERROR as i32).into())
                },
                Duration::ZERO
            )
            .is_err());
        assert_eq!(calls, 5);
    }

    #[test]
    #[ignore = "Downloads the current public GitHub release without installing it"]
    fn live_signed_download() -> Result<()> {
        let (tx, rx) = mpsc::channel();
        let t = Transfer::new(&tx);
        let r = t.latest("0.0.0")?.unwrap();
        let url = format!("{REPO}/releases/download/{}/{ASSET}", r.tag);
        let sig = t.fetch(&format!("{url}.sig"), Some(64))?;
        let start = Instant::now();
        let mut interrupt = true;
        let data = t.run(
            Some(r.size),
            |at| {
                let (status, range, reader) = request(&url, at)?;
                println!("{} status {status}, offset {at}, range {range}", r.tag);
                let limit = if std::mem::take(&mut interrupt) {
                    262144
                } else {
                    r.size + 1
                };
                Ok((status, range, reader.take(limit)))
            },
            Duration::from_secs(1),
        )?;
        verify(&r.tag, &data, &sig)?;
        println!("Verified {} bytes in {:?}", data.len(), start.elapsed());
        for state in rx.try_iter() {
            if let State::Downloading(p, s) = state {
                println!("{p}% {s} B/s");
            }
        }
        Ok(())
    }
}
