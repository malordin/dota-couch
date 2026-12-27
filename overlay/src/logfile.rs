//! What the program did, to find out later why it didn't: a file next to the settings, and the same lines for
//! the server. No token and nothing about other programs goes in.

use std::io::Write;
use std::path::Path;
use std::sync::Mutex;

use windows_sys::Win32::Foundation::SYSTEMTIME;
use windows_sys::Win32::System::SystemInformation::GetLocalTime;

struct Log {
    file: Option<std::fs::File>,
    unsent: String,
}

static LOG: Mutex<Log> = Mutex::new(Log { file: None, unsent: String::new() });

/// Starts writing to log.txt in the folder; a big one is set aside, the one before it is dropped.
pub fn open(folder: &Path) {
    let _ = std::fs::create_dir_all(folder);
    let file = folder.join("log.txt");
    if std::fs::metadata(&file).is_ok_and(|found| found.len() > 5_000_000) {
        let _ = std::fs::rename(&file, folder.join("log.old.txt"));
    }
    if let Ok(mut log) = LOG.lock() {
        log.file = std::fs::OpenOptions::new().create(true).append(true).open(file).ok();
    }
}

pub fn note(text: &str) {
    let mut now: SYSTEMTIME = unsafe { std::mem::zeroed() };
    unsafe { GetLocalTime(&mut now) };
    let text: String = text.chars().take(4000).map(|c| if c == '\n' || c == '\r' { ' ' } else { c }).collect();
    let line = format!(
        "{:04}-{:02}-{:02} {:02}:{:02}:{:02}.{:03} {text}\n",
        now.wYear, now.wMonth, now.wDay, now.wHour, now.wMinute, now.wSecond, now.wMilliseconds
    );
    let Ok(mut log) = LOG.lock() else { return };
    if let Some(file) = &mut log.file {
        let _ = file.write_all(line.as_bytes());
    }
    // The server has been away for hours: the file still has everything.
    if log.unsent.len() > 500_000 {
        log.unsent = "(часть строк на сервер не ушла, они есть в файле)\n".into();
    }
    log.unsent.push_str(&line);
}

/// The next lines for the server, if there are any.
pub fn take() -> Option<String> {
    let mut log = LOG.lock().ok()?;
    let end = crate::lines_within(&log.unsent, 100_000);
    (end > 0).then(|| log.unsent.drain(..end).collect())
}

/// Lines that didn't reach the server go first next time.
pub fn give_back(lines: &str) {
    if let Ok(mut log) = LOG.lock() {
        log.unsent.insert_str(0, lines);
    }
}
