//! Ledger's Mac shell. It spawns the bundled `ledger-desktop` sidecar, shows the
//! local loading/error page until the sidecar prints one protocol line, then
//! points the window at the UI the sidecar serves. Every decision about
//! Postgres, data and migrations belongs to the sidecar.
//!
//! Protocol (one flushed stdout line; after any `error` line the sidecar exits 3):
//!   ready <port>
//!   error already-running <message>
//!   error migration <message> backup=<path or none>
//!   error startup <message>

use std::io::{BufRead, BufReader, Read};
use std::path::PathBuf;
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::thread;
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Manager, RunEvent, Url};
use tauri_plugin_opener::OpenerExt;

/// How long the sidecar has to print `ready` (R13: first launch after install
/// measured up to 29 s while macOS scans the new binaries).
const READY_TIMEOUT: Duration = Duration::from_secs(60);
/// How long the sidecar has to exit after SIGTERM before it is killed. Its own
/// worst case: about 5 s for the API server to drop open requests, up to 10 s
/// for pg_ctl's fast stop (usually under a second), or a startup phase in
/// progress (initdb, a backup) running to its end before it notices.
const STOP_TIMEOUT: Duration = Duration::from_secs(30);
const MAIN_WINDOW: &str = "main";

/// What the local page shows. Serialised for the `status` command.
#[derive(Clone, Debug, PartialEq, Serialize)]
#[serde(tag = "state", rename_all = "lowercase")]
enum Status {
    Starting,
    Ready,
    Error {
        title: String,
        detail: String,
        backup: Option<String>,
        /// Only the ready timeout sets it: a late `ready` or exit still replaces it.
        #[serde(skip)]
        provisional: bool,
    },
}

impl Status {
    /// A final error: nothing the sidecar says afterwards replaces it.
    fn is_final_error(&self) -> bool {
        matches!(self, Status::Error { provisional: false, .. })
    }
}

fn error(title: &str, detail: impl Into<String>) -> Status {
    Status::Error { title: title.into(), detail: detail.into(), backup: None, provisional: false }
}

/// One stdout line from the sidecar.
#[derive(Debug, PartialEq)]
enum Reply {
    Ready(u16),
    Error(Status),
    Other,
}

fn parse_line(line: &str) -> Reply {
    let line = line.trim_end_matches(['\r', '\n']);
    if let Some(port) = line.strip_prefix("ready ") {
        return match port.trim().parse() {
            Ok(port) => Reply::Ready(port),
            Err(_) => Reply::Other,
        };
    }
    let Some(rest) = line.strip_prefix("error ") else {
        return Reply::Other;
    };
    let (kind, message) = rest.split_once(' ').unwrap_or((rest, ""));
    Reply::Error(match kind {
        "already-running" => error("Ledger is already running", message),
        "migration" => {
            // The path may contain spaces and the message may mention it: split
            // at the LAST " backup=".
            let (message, backup) = match message.rsplit_once(" backup=") {
                Some((m, b)) => (m, (b != "none").then(|| b.to_string())),
                None => (message, None),
            };
            Status::Error {
                title: "Ledger could not upgrade your data".into(),
                detail: message.into(),
                backup,
                provisional: false,
            }
        }
        _ => error("Ledger could not start", message),
    })
}

struct Shell {
    child: Mutex<Option<Child>>,
    status: Mutex<Status>,
    /// Set once shutdown begins; later child exits are expected, not errors.
    stopping: AtomicBool,
    /// The bundled page's URL, to go back to if the sidecar dies after `ready`.
    local_url: Mutex<Option<Url>>,
}

impl Shell {
    fn status(&self) -> Status {
        self.status.lock().unwrap().clone()
    }

    fn set_status(&self, status: Status) {
        *self.status.lock().unwrap() = status;
    }
}

/// The local page polls this.
#[tauri::command]
fn status(shell: tauri::State<'_, Shell>) -> Status {
    shell.status()
}

/// Opens the sidecar's logs folder (and nothing else) in Finder.
#[tauri::command]
fn open_logs(app: AppHandle) -> Result<(), String> {
    let logs = logs_dir();
    let _ = std::fs::create_dir_all(&logs);
    app.opener()
        .open_path(logs.to_string_lossy(), None::<&str>)
        .map_err(|e| e.to_string())
}

/// Mirrors ledger.desktop.paths: `$LEDGER_HOME/logs`, else Application Support.
fn logs_dir() -> PathBuf {
    let root = match std::env::var_os("LEDGER_HOME") {
        Some(home) if !home.is_empty() => PathBuf::from(home),
        _ => PathBuf::from(std::env::var_os("HOME").unwrap_or_default())
            .join("Library/Application Support/Ledger"),
    };
    root.join("logs")
}

/// `$LEDGER_SIDECAR`, else the bundled one-dir build, else (dev builds only)
/// the repo's `dist/ledger-desktop`.
fn sidecar_path(app: &AppHandle) -> PathBuf {
    if let Some(path) = std::env::var_os("LEDGER_SIDECAR") {
        return path.into();
    }
    let bundled = app
        .path()
        .resource_dir()
        .map(|dir| dir.join("ledger-desktop/ledger-desktop"));
    if let Ok(path) = &bundled {
        if cfg!(not(debug_assertions)) || path.exists() {
            return path.clone();
        }
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../dist/ledger-desktop/ledger-desktop")
}

fn spawn_sidecar(app: &AppHandle) {
    let shell = app.state::<Shell>();
    let path = sidecar_path(app);
    eprintln!("[ledger] starting {}", path.display());
    let spawned = Command::new(&path)
        .args(["desktop", "run", "--parent-pid", &std::process::id().to_string()])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn();
    let mut child = match spawned {
        Ok(child) => child,
        Err(e) => {
            shell.set_status(error(
                "Ledger could not start",
                format!("Could not launch {}: {e}", path.display()),
            ));
            return;
        }
    };
    let stdout = child.stdout.take().expect("piped stdout");
    let stderr = child.stderr.take().expect("piped stderr");
    *shell.child.lock().unwrap() = Some(child);

    thread::spawn(move || drain_stderr(stderr));
    let handle = app.clone();
    thread::spawn(move || read_protocol(handle, stdout));
    let handle = app.clone();
    thread::spawn(move || {
        thread::sleep(READY_TIMEOUT);
        let shell = handle.state::<Shell>();
        let mut status = shell.status.lock().unwrap();
        if *status == Status::Starting {
            // A late `ready` still wins: read_protocol navigates on it.
            *status = Status::Error {
                title: "Ledger is taking too long to start".into(),
                detail: format!("No answer within {} seconds.", READY_TIMEOUT.as_secs()),
                backup: None,
                provisional: true,
            };
        }
    });
}

fn drain_stderr(stderr: impl Read) {
    for line in BufReader::new(stderr).lines() {
        match line {
            Ok(line) => eprintln!("[sidecar] {line}"),
            Err(_) => break,
        }
    }
}

fn read_protocol(app: AppHandle, stdout: impl Read) {
    let shell = app.state::<Shell>();
    let mut ready = false;
    for line in BufReader::new(stdout).lines() {
        let Ok(line) = line else { break };
        match parse_line(&line) {
            Reply::Ready(port) => {
                let mut status = shell.status.lock().unwrap();
                if status.is_final_error() {
                    continue;
                }
                *status = Status::Ready;
                ready = true;
                drop(status);
                eprintln!("[ledger] sidecar ready on port {port}");
                let url = Url::parse(&format!("http://127.0.0.1:{port}/")).expect("valid url");
                if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
                    let _ = window.navigate(url);
                }
            }
            Reply::Error(status) => {
                eprintln!("[ledger] sidecar: {line}");
                shell.set_status(status);
            }
            Reply::Other => eprintln!("[ledger] unexpected sidecar output: {line}"),
        }
    }
    // stdout closed: the sidecar has exited (or is about to).
    let Some(exit) = wait_for_exit(&shell) else { return };
    if shell.stopping.load(Ordering::SeqCst) {
        return;
    }
    eprintln!("[ledger] sidecar exited: {exit}");
    if ready {
        shell.set_status(error(
            "Ledger stopped unexpectedly",
            format!("The background process {}.", describe(exit)),
        ));
        let local = shell.local_url.lock().unwrap().clone();
        if let (Some(window), Some(url)) = (app.get_webview_window(MAIN_WINDOW), local) {
            let _ = window.navigate(url);
        }
    } else if !shell.status().is_final_error() {
        shell.set_status(error(
            "Ledger could not start",
            format!("The background process {} before it was ready.", describe(exit)),
        ));
    }
}

fn describe(exit: ExitStatus) -> String {
    use std::os::unix::process::ExitStatusExt;
    match (exit.code(), exit.signal()) {
        (Some(code), _) => format!("exited with status {code}"),
        (_, Some(sig)) => format!("was stopped by signal {sig}"),
        _ => "exited".into(),
    }
}

/// Reaps the child once it exits. None if shutdown took it first.
fn wait_for_exit(shell: &Shell) -> Option<ExitStatus> {
    loop {
        {
            let mut guard = shell.child.lock().unwrap();
            let child = guard.as_mut()?;
            match child.try_wait() {
                Ok(Some(exit)) => {
                    guard.take();
                    return Some(exit);
                }
                Ok(None) => {}
                Err(_) => return None,
            }
        }
        thread::sleep(Duration::from_millis(100));
    }
}

/// SIGTERM, wait up to STOP_TIMEOUT, then SIGKILL. Idempotent.
fn stop_sidecar(shell: &Shell) {
    shell.stopping.store(true, Ordering::SeqCst);
    let Some(mut child) = shell.child.lock().unwrap().take() else { return };
    if let Ok(Some(_)) = child.try_wait() {
        return;
    }
    eprintln!("[ledger] stopping sidecar (pid {})", child.id());
    unsafe {
        libc::kill(child.id() as libc::pid_t, libc::SIGTERM);
    }
    let deadline = Instant::now() + STOP_TIMEOUT;
    while Instant::now() < deadline {
        match child.try_wait() {
            Ok(Some(exit)) => {
                eprintln!("[ledger] sidecar stopped: {exit}");
                return;
            }
            Ok(None) => thread::sleep(Duration::from_millis(100)),
            Err(_) => return,
        }
    }
    eprintln!("[ledger] sidecar did not stop within {} s; killing it", STOP_TIMEOUT.as_secs());
    let _ = child.kill();
    let _ = child.wait();
}

fn main() {
    let app = tauri::Builder::default()
        // Registered first, so a second launch hands over before anything starts.
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window(MAIN_WINDOW) {
                let _ = window.unminimize();
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_opener::init())
        .manage(Shell {
            child: Mutex::new(None),
            status: Mutex::new(Status::Starting),
            stopping: AtomicBool::new(false),
            local_url: Mutex::new(None),
        })
        .invoke_handler(tauri::generate_handler![status, open_logs])
        .setup(|app| {
            let window = app.get_webview_window(MAIN_WINDOW).expect("main window");
            *app.state::<Shell>().local_url.lock().unwrap() = window.url().ok();
            spawn_sidecar(app.handle());
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building Ledger");

    app.run(|app, event| match event {
        // Window closed or ⌘Q: stop the sidecar off the main thread, then exit.
        RunEvent::ExitRequested { api, code, .. } => {
            let shell = app.state::<Shell>();
            if !shell.stopping.swap(true, Ordering::SeqCst) {
                api.prevent_exit();
                for window in app.webview_windows().values() {
                    let _ = window.hide();
                }
                let app = app.clone();
                thread::spawn(move || {
                    stop_sidecar(&app.state::<Shell>());
                    app.exit(code.unwrap_or(0));
                });
            }
        }
        // Any other way out still stops the sidecar first.
        RunEvent::Exit => stop_sidecar(&app.state::<Shell>()),
        _ => {}
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn err(title: &str, detail: &str, backup: Option<&str>) -> Reply {
        Reply::Error(Status::Error {
            title: title.into(),
            detail: detail.into(),
            backup: backup.map(Into::into),
            provisional: false,
        })
    }

    #[test]
    fn ready() {
        assert_eq!(parse_line("ready 51234\n"), Reply::Ready(51234));
        assert_eq!(parse_line("ready nope"), Reply::Other);
    }

    #[test]
    fn startup_and_already_running() {
        assert_eq!(parse_line("error startup test"), err("Ledger could not start", "test", None));
        assert_eq!(
            parse_line("error already-running Ledger is already running"),
            err("Ledger is already running", "Ledger is already running", None)
        );
    }

    #[test]
    fn migration_backup_takes_the_last_marker() {
        let path = "/Users/a/Library/Application Support/Ledger/backups/pre-upgrade-1.dump";
        let line = format!("error migration upgrade failed; see backup={path} for data backup={path}");
        assert_eq!(
            parse_line(&line),
            err(
                "Ledger could not upgrade your data",
                &format!("upgrade failed; see backup={path} for data"),
                Some(path)
            )
        );
        assert_eq!(
            parse_line("error migration no room backup=none"),
            err("Ledger could not upgrade your data", "no room", None)
        );
    }

    #[test]
    fn noise_is_ignored() {
        assert_eq!(parse_line("hello"), Reply::Other);
    }
}
