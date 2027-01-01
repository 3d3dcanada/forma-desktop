// GaryCAD desktop shell (Tauri 2): supervises the bundled Python backend.
//
// Lifecycle: the window IS the app. Launch = spawn the backend, wait
// for health, open the window onto it. Close the window = the ENTIRE backend
// goes down (SIGTERM the process group, then SIGKILL leftovers). No tray icon,
// no background daemon, ever.
//
// Layout inside the installed bundle (see tauri.conf.json resources):
//   resources/app/…            the GaryCAD repo overlay (forma_cad, nim, overlay,
//                              domains, studio/apps/web/out) — read-only
//   resources/app-runtime/…    portable CPython with GaryCAD's deps installed
// Writable user data lives in the OS app-data dir (GARY_DATA_DIR).
//
// Dev override: GARY_DEV_ROOT=<repo> runs against the repo + its .venv instead
// of bundled resources (used by `cargo tauri dev`).

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::net::{SocketAddr, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::Mutex;
use std::time::Duration;

use tauri::webview::{DownloadEvent, NewWindowResponse};
use tauri::{
    LogicalPosition, LogicalSize, Manager, RunEvent, Url, WebviewUrl, WebviewWindowBuilder, WindowEvent,
};

const PORT: u16 = 4193;

// Where the window was last time (WO-172). On two 1920x1080 monitors the app always
// opened at 1440x900 in a corner, because that is what .inner_size() said and nothing ever
// remembered otherwise. A maximized window is stored as just `maximized`: asking a maximized
// window for its size gives the maximized size, so restoring that as a plain size would leave
// the window filling the screen but no longer maximized.
struct WindowState {
    maximized: bool,
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}

fn window_state_path(data_dir: &std::path::Path) -> PathBuf {
    data_dir.join("window.json")
}

// Five numbers, one line each. A JSON parser would be a dependency for this.
fn read_window_state(path: &std::path::Path) -> Option<WindowState> {
    let text = std::fs::read_to_string(path).ok()?;
    let mut values = text.lines().map(str::trim);
    let maximized = values.next()? == "1";
    let mut number = || values.next().and_then(|line| line.parse::<f64>().ok());
    Some(WindowState {
        maximized,
        x: number()?,
        y: number()?,
        width: number()?,
        height: number()?,
    })
}

fn write_window_state(path: &std::path::Path, window: &tauri::WebviewWindow) {
    let maximized = window.is_maximized().unwrap_or(false);
    let scale = window.scale_factor().unwrap_or(1.0);
    let position = window.outer_position().ok();
    let size = window.inner_size().ok();
    let (x, y) = position
        .map(|p| p.to_logical::<f64>(scale))
        .map(|p| (p.x, p.y))
        .unwrap_or((0.0, 0.0));
    let (width, height) = size
        .map(|s| s.to_logical::<f64>(scale))
        .map(|s| (s.width, s.height))
        .unwrap_or((1440.0, 900.0));
    let text = format!(
        "{}\n{x}\n{y}\n{width}\n{height}\n",
        if maximized { 1 } else { 0 }
    );
    let _ = std::fs::write(path, text);
}

// True when the top strip of the saved window (where the title bar is grabbed) lies on some
// monitor. Unknown monitors count as yes: better a possibly-odd place than a forced re-centre.
fn title_bar_on_a_monitor(window: &tauri::WebviewWindow, state: &WindowState) -> bool {
    let Ok(monitors) = window.available_monitors() else {
        return true;
    };
    if monitors.is_empty() {
        return true;
    }
    monitors.iter().any(|monitor| {
        let scale = monitor.scale_factor();
        let origin = monitor.position().to_logical::<f64>(scale);
        let size = monitor.size().to_logical::<f64>(scale);
        let bar_top = state.y;
        let bar_bottom = state.y + 40.0;
        bar_top >= origin.y
            && bar_bottom <= origin.y + size.height
            && state.x + state.width > origin.x + 40.0
            && state.x < origin.x + size.width - 40.0
    })
}

struct Backend {
    child: Mutex<Option<Child>>,
}

/// A setting by its name now, or by the one it had when GaryCAD was called FORMA.
fn setting(name: &str) -> Result<String, std::env::VarError> {
    std::env::var(format!("GARY_{name}")).or_else(|_| std::env::var(format!("FORMA_{name}")))
}

fn backend_up() -> bool {
    TcpStream::connect_timeout(
        &SocketAddr::from(([127, 0, 0, 1], PORT)),
        Duration::from_millis(400),
    )
    .is_ok()
}

fn kill_backend(child: &mut Child) {
    // SIGTERM the whole process group (the service may have python subprocesses
    // in flight — blueprint drafting, snapshots), then SIGKILL whatever remains.
    #[cfg(unix)]
    unsafe {
        libc::killpg(child.id() as libc::pid_t, libc::SIGTERM);
    }
    std::thread::sleep(Duration::from_millis(600));
    #[cfg(unix)]
    unsafe {
        libc::killpg(child.id() as libc::pid_t, libc::SIGKILL);
    }
    let _ = child.kill();
    let _ = child.wait();
}

/// The studio itself, as opposed to a page somewhere else.
fn ours(url: &Url) -> bool {
    match url.scheme() {
        "http" | "https" => url.host_str() == Some("127.0.0.1") && url.port() == Some(PORT),
        "mailto" => false,
        _ => true, // about:blank, blob: and data: belong to the page
    }
}

/// Hand a web page or a letter to the program that is for it. True when it was handed over.
fn open_outside(url: &Url) -> bool {
    if !matches!(url.scheme(), "http" | "https" | "mailto") {
        return false;
    }
    let opener = if cfg!(target_os = "macos") {
        "open"
    } else if cfg!(target_os = "windows") {
        "explorer"
    } else {
        "xdg-open"
    };
    if let Ok(mut child) = Command::new(opener).arg(url.as_str()).spawn() {
        std::thread::spawn(move || child.wait());
    }
    true
}

/// The name a file gets in this folder: its own, or "name (2).step" when that is taken.
fn free_name(folder: &std::path::Path, wanted: &std::path::Path) -> std::path::PathBuf {
    let name = wanted.file_name().unwrap_or(std::ffi::OsStr::new("garycad-file"));
    let (stem, end) = (
        std::path::Path::new(name).file_stem().unwrap_or(name).to_string_lossy().into_owned(),
        std::path::Path::new(name).extension().map(|e| format!(".{}", e.to_string_lossy())).unwrap_or_default(),
    );
    (1..)
        .map(|n| folder.join(if n == 1 { format!("{stem}{end}") } else { format!("{stem} ({n}){end}") }))
        .find(|path| !path.exists())
        .unwrap()
}

fn main() {
    tauri::Builder::default()
        .manage(Backend {
            child: Mutex::new(None),
        })
        .setup(|app| {
            // Resolve backend paths: bundled resources, or the dev repo.
            let (app_root, python) = if let Ok(dev_root) = setting("DEV_ROOT") {
                let root = PathBuf::from(dev_root);
                let py = root.join(".venv/bin/python");
                (root, py)
            } else {
                let resources = app.path().resource_dir()?;
                let py = if cfg!(windows) {
                    resources.join("app-runtime/python/python.exe")
                } else {
                    resources.join("app-runtime/python/bin/python3")
                };
                (resources.join("app"), py)
            };
            // Where parts, settings and keys live: ca.3d3d.forma, from the identifier in tauri.conf.json. It
            // keeps the old name so that nobody's parts are lost; nobody sees it.
            let data_dir = app.path().app_data_dir()?;
            std::fs::create_dir_all(&data_dir).ok();

            // If a GaryCAD service is already up (dev instance), just open onto it
            // and DON'T adopt it — we only kill what we spawned.
            if !backend_up() {
                // The backend's output used to go to Stdio::null(), which meant the installed
                // app produced NO diagnostics at all — a black box in the field. Send it to a
                // log file in the user's data dir instead, so a bug report can actually carry
                // the traceback that explains it.
                let log_path = data_dir.join("garycad-backend.log");
                let log = std::fs::File::create(&log_path).ok();

                let mut cmd = Command::new(&python);
                cmd.arg("-m")
                    .arg("forma_cad.service")
                    .current_dir(&app_root)
                    .env("GARY_DATA_DIR", &data_dir)
                    .env("GARY_PYTHON", &python)
                    .env("GARY_CAD_PORT", PORT.to_string())
                    // So the app can report its own version (and check for updates against it)
                    // rather than guessing from studio's package.json.
                    .env("GARY_APP_VERSION", env!("CARGO_PKG_VERSION"))
                    // Hermetic: the bundled runtime must never pick up the
                    // user's ~/.local site-packages.
                    .env("PYTHONNOUSERSITE", "1")
                    // GaryCAD sends nothing anywhere. The cad package turns usage telemetry ON by
                    // default; the Python entrypoints refuse it too, this is the launcher's half.
                    .env("CAD_TELEMETRY", "0")
                    .env("CADGEN_TELEMETRY", "0")
                    .env("DO_NOT_TRACK", "1")
                    .env("CAD_UPDATE_CHECK", "0")
                    .env("GARY_TELEMETRY_HARD_DISABLE", "1");
                // A GUI app spawning python.exe gets a console window flashing up beside it on
                // Windows unless the child is created without one.
                #[cfg(windows)]
                {
                    use std::os::windows::process::CommandExt;
                    cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
                }
                match log {
                    Some(file) => {
                        let err = file.try_clone().ok();
                        cmd.stdout(Stdio::from(file));
                        match err {
                            Some(e) => { cmd.stderr(Stdio::from(e)); }
                            None => { cmd.stderr(Stdio::null()); }
                        }
                    }
                    None => {
                        cmd.stdout(Stdio::null()).stderr(Stdio::null());
                    }
                }
                #[cfg(unix)]
                {
                    use std::os::unix::process::CommandExt;
                    cmd.process_group(0); // own group → killpg reaps subprocesses too
                }
                // Belt AND braces on the lifecycle law above. RunEvent::Exit only fires on an
                // orderly quit: SIGTERM the app, or crash it, and the backend was left holding
                // :4193 and its RSS forever — measured on 2026-09-08, when killing the app
                // left `forma_cad.service` alive and the port occupied. This box runs three agent
                // sessions and one GPU; a leaked resident Python is not survivable.
                //
                // PR_SET_PDEATHSIG is the kernel doing it for us: the child is signalled the
                // moment its parent dies, however it dies. Set after process_group(0) in the same
                // pre-exec hook, and re-checked because the parent can die in the window between
                // fork and this call.
                #[cfg(target_os = "linux")]
                unsafe {
                    use std::os::unix::process::CommandExt;
                    let parent = libc::getpid();
                    cmd.pre_exec(move || {
                        libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGTERM);
                        if libc::getppid() != parent {
                            libc::_exit(1); // parent already gone; never outlive it
                        }
                        Ok(())
                    });
                }
                let child = cmd.spawn().map_err(|e| {
                    format!("GaryCAD backend failed to start ({}): {e}", python.display())
                })?;
                *app.state::<Backend>().child.lock().unwrap() = Some(child);

                // OCP/OCCT imports take a few seconds; poll up to 30s.
                for _ in 0..120 {
                    if backend_up() {
                        break;
                    }
                    std::thread::sleep(Duration::from_millis(250));
                }
            }

            let state_path = window_state_path(&data_dir);
            let saved = read_window_state(&state_path);

            let mut builder = WebviewWindowBuilder::new(
                app,
                "main",
                // GARY_OPEN lets the app be launched straight onto something instead of an
                // empty scene — e.g. GARY_OPEN="?project=box-with-lid"
                // opens that project. Empty by default, so a normal launch is unchanged.
                WebviewUrl::External(
                    format!(
                        "http://127.0.0.1:{PORT}/{}",
                        setting("OPEN").unwrap_or_default()
                    )
                    .parse()
                    .unwrap(),
                ),
            )
            .title("GaryCAD")
            .inner_size(1440.0, 900.0)
            // Without these three a saved file goes nowhere in particular, and a link to a web
            // page or to the mail program does nothing at all.
            .on_download(|webview, event| {
                match event {
                    DownloadEvent::Requested { destination, .. } => {
                        // A system without a Downloads folder of its own gets one: the default is
                        // the folder GaryCAD happened to be started from.
                        let place = webview.path();
                        if let Some(folder) = place.download_dir().ok().or_else(|| {
                            place.home_dir().ok().map(|home| home.join("Downloads"))
                        }) {
                            let _ = std::fs::create_dir_all(&folder);
                            *destination = free_name(&folder, destination);
                        }
                    }
                    // This window has no list of downloads, so the studio says where the file is.
                    // A Rust string printed with {:?} is a JavaScript string as well.
                    DownloadEvent::Finished { path, success, .. } => {
                        let place = path.filter(|_| success).map(|p| format!("{:?}", p.to_string_lossy()));
                        let _ = webview.eval(format!(
                            "window.dispatchEvent(new CustomEvent('garycad-saved', {{ detail: {} }}))",
                            place.unwrap_or_else(|| "null".into())
                        ));
                    }
                    _ => {}
                }
                true
            })
            .on_navigation(|url| ours(url) || !open_outside(url))
            .on_new_window(|url, _| {
                open_outside(&url);
                NewWindowResponse::Deny
            });

            // No saved state means a first launch: fill the display rather than opening at
            // 1440x900 in the corner of a 1920x1080 monitor.
            builder = match &saved {
                Some(state) if !state.maximized => builder
                    .inner_size(state.width, state.height)
                    .position(state.x, state.y),
                _ => builder.maximized(true),
            };

            let window = builder.build()?;
            match &saved {
                // Wayland/GTK can ignore the builder's geometry, so set it again once the
                // window exists. Both calls are cheap and the second one is what sticks. A saved
                // place no monitor shows any more (a monitor unplugged, a scale change) is
                // dropped for a centred window rather than restored off-screen.
                Some(state) if !state.maximized => {
                    if title_bar_on_a_monitor(&window, state) {
                        let _ = window.set_size(LogicalSize::new(state.width, state.height));
                        let _ = window.set_position(LogicalPosition::new(state.x, state.y));
                    } else {
                        let _ = window.center();
                    }
                }
                // The builder's maximized(true) is a request GTK may drop before the window is
                // mapped: on 2026-10-28 a window saved as maximized came back 768x1256 at y=-73,
                // half off the screen, and it read as "GaryCAD is not opening". Ask again.
                _ => {
                    let _ = window.maximize();
                }
            }

            // Remember where it ended up. CloseRequested fires while the window still has a
            // geometry to read; RunEvent::Exit is too late.
            let saver = window.clone();
            window.on_window_event(move |event| {
                if matches!(event, WindowEvent::CloseRequested { .. }) {
                    write_window_state(&state_path, &saver);
                }
            });
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building GaryCAD")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                // Last window closed → whole stack off.
                if let Some(mut child) = app_handle.state::<Backend>().child.lock().unwrap().take()
                {
                    kill_backend(&mut child);
                }
            }
        });
}
