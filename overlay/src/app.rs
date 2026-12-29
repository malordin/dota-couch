use std::borrow::Cow;
use std::collections::VecDeque;
use std::ffi::c_void;
use std::mem::{size_of, zeroed};
use std::path::PathBuf;
use std::ptr::{null, null_mut};
use std::sync::atomic::{AtomicBool, AtomicPtr, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use base64::{engine::general_purpose::STANDARD, Engine};
use global_hotkey::hotkey::{Code, HotKey};
use global_hotkey::{GlobalHotKeyEvent, GlobalHotKeyManager, HotKeyState};
use serde_json::{json, Value};
use tao::dpi::{PhysicalPosition, PhysicalSize};
use tao::event::{Event, WindowEvent};
use tao::event_loop::{ControlFlow, EventLoopBuilder, EventLoopProxy};
use tao::platform::windows::{WindowBuilderExtWindows, WindowExtWindows};
use tao::window::{Fullscreen, Window, WindowBuilder};
use tray_icon::menu::{Menu, MenuEvent, MenuItem};
use tray_icon::{Icon, MouseButton, TrayIconBuilder, TrayIconEvent};
use windows_sys::Win32::Foundation::*;
use windows_sys::Win32::Graphics::Dwm::DwmFlush;
use windows_sys::Win32::Graphics::Gdi::*;
use windows_sys::Win32::Media::Audio::{PlaySoundW, SND_ASYNC, SND_MEMORY, SND_NODEFAULT};
use windows_sys::Win32::System::Registry::*;
use windows_sys::Win32::System::Threading::*;
use windows_sys::Win32::UI::Input::KeyboardAndMouse::*;
use windows_sys::Win32::UI::WindowsAndMessaging::*;
use wry::http::{header::CONTENT_TYPE, HeaderValue, Response};
use wry::{PageLoadEvent, WebContext, WebView, WebViewBuilder};

use crate::logfile::{self, note};
use crate::{Area, Config, Launch};

/// One batch of the log on its way to the server at a time; the trouble is written down once, not on every try.
static UPLOADING: AtomicBool = AtomicBool::new(false);
static UPLOAD_FAILS: AtomicBool = AtomicBool::new(false);

/// Held while the program runs, so that there is one; let go before the updated one is started.
static ONLY_ONE: AtomicPtr<c_void> = AtomicPtr::new(null_mut());

/// Runs in every page shown: the errors the player sees only as a red line.
const REPORT: &str = r#"(() => {
  let last = "";
  const say = (text) => {
    if (text !== last && window.ipc) window.ipc.postMessage("log:" + (last = text).slice(0, 2000));
  };
  addEventListener("error", (e) => say("ошибка " + e.message + " " + e.filename + ":" + e.lineno));
  addEventListener("unhandledrejection", (e) => say("ошибка " + e.reason));
  const real = window.fetch;
  window.fetch = (...args) => real(...args).then(
    (response) => {
      if (!response.ok) say("код " + response.status + " " + response.url);
      return response;
    },
    (error) => {
      say("нет связи " + (args[0].url || args[0]) + " " + error);
      throw error;
    },
  );
})();"#;

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain(Some(0)).collect()
}

fn complain(text: &str) {
    unsafe { MessageBoxW(null_mut(), wide(text).as_ptr(), wide("Dota Coach").as_ptr(), MB_ICONWARNING) };
}

pub fn run() {
    std::panic::set_hook(Box::new(|info| note(&format!("ПАНИКА: {info}"))));
    unsafe {
        ONLY_ONE.store(CreateMutexW(null(), 1, wide("DotaCoachOverlay").as_ptr()), Ordering::Relaxed);
        if GetLastError() == ERROR_ALREADY_EXISTS {
            complain("Программа уже запущена: значок у часов. Если это старая версия, выйди из неё и запусти заново.");
            return;
        }
    }
    if let Err(error) = start() {
        note(&format!("не запустилось: {error}"));
        complain(&format!("Не запустилось (нужен Microsoft Edge WebView2 Runtime): {error}"));
    }
}

fn down(key: u16) -> bool {
    unsafe { GetAsyncKeyState(i32::from(key)) as u16 & 0x8000 != 0 }
}

/// The file a running process was started from, in small letters.
fn program_of(id: u32) -> Option<String> {
    unsafe {
        let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, id);
        if process.is_null() {
            return None;
        }
        let mut name = [0u16; 1024];
        let mut length = name.len() as u32;
        let found = QueryFullProcessImageNameW(process, 0, name.as_mut_ptr(), &mut length);
        // A process that has exited still opens while anyone holds on to it.
        let mut code = 0;
        let running = GetExitCodeProcess(process, &mut code) != 0 && code == STILL_ACTIVE as u32;
        CloseHandle(process);
        (found != 0 && running).then(|| String::from_utf16_lossy(&name[..length as usize]).to_lowercase())
    }
}

/// The area of the Dota window on screen, when it is the one being played.
fn dota() -> Option<Area> {
    unsafe {
        let window = GetForegroundWindow();
        if window.is_null() {
            return None; // the lock screen, a UAC prompt
        }
        let mut id = 0;
        GetWindowThreadProcessId(window, &mut id);
        if !program_of(id)?.ends_with("\\dota2.exe") {
            return None;
        }
        area_of(window)
    }
}

/// Where the inside of a window lies on the screen; None for a minimised one.
fn area_of(window: HWND) -> Option<Area> {
    unsafe {
        if window.is_null() || IsIconic(window) != 0 {
            return None;
        }
        let mut corner: POINT = zeroed();
        let mut area: RECT = zeroed();
        // A window being minimised can have a width and no height: cutting zones out of it would crash.
        if GetClientRect(window, &mut area) == 0
            || ClientToScreen(window, &mut corner) == 0
            || area.right <= 0
            || area.bottom <= 0
        {
            return None;
        }
        Some(Area { x: corner.x, y: corner.y, width: area.right, height: area.bottom })
    }
}

/// Whether the game is running at all, in front or not.
fn dota_open() -> bool {
    unsafe { !FindWindowW(null(), wide("Dota 2").as_ptr()).is_null() }
}

/// A value Steam keeps in the registry, written into `into`; returns its size in bytes.
fn steam_value(key: &str, name: &str, kind: u32, into: *mut c_void, mut size: u32) -> Option<u32> {
    let (key, name) = (wide(key), wide(name));
    let failed = unsafe {
        RegGetValueW(HKEY_CURRENT_USER, key.as_ptr(), name.as_ptr(), kind, null_mut(), into, &mut size)
    };
    (failed == 0).then_some(size)
}

fn steam_folder() -> Option<PathBuf> {
    let mut text = [0u16; 1024];
    let size = steam_value(r"Software\Valve\Steam", "SteamPath", RRF_RT_REG_SZ, text.as_mut_ptr().cast(), 2048)?;
    Some(String::from_utf16_lossy(&text[..(size as usize / 2).saturating_sub(1)]).into())
}

/// The process of the running Steam. The number in the registry is left behind when Steam crashes.
fn steam_process() -> Option<u32> {
    let mut id = 0u32;
    let into = (&mut id as *mut u32).cast();
    steam_value(r"Software\Valve\Steam\ActiveProcess", "pid", RRF_RT_REG_DWORD, into, 4)?;
    program_of(id)?.ends_with("\\steam.exe").then_some(id)
}

/// While this is under way the program must not be restarted: it may have Steam closed.
static SETTING_UP: AtomicBool = AtomicBool::new(false);

/// Puts in place what makes Dota tell the coach about the game: the file the game reads for that and the launch
/// option. Says what came of it, and whether the player refused to have Steam restarted.
fn connect_dota(url: &str, token: &str, may_ask: bool) -> (String, bool) {
    let said = |text: &str| (text.to_string(), false);
    let Some(steam) = steam_folder() else { return said("Не нашёл Steam на этом компьютере.") };
    let folders = std::fs::read_to_string(steam.join("steamapps/libraryfolders.vdf")).unwrap_or_default();
    let game = std::iter::once(steam.clone())
        .chain(crate::libraries(&folders).into_iter().map(PathBuf::from))
        .map(|library| library.join("steamapps/common/dota 2 beta/game/dota"))
        .find(|game| game.join("cfg").is_dir());
    let Some(game) = game else { return said("Не нашёл папку Dota.") };

    let file = game.join("cfg/gamestate_integration/gamestate_integration_dotacoach.cfg");
    let wanted = crate::gsi_cfg(url, token);
    let mut news = "Файл связи на месте.".to_string();
    if std::fs::read_to_string(&file).ok().as_deref() != Some(wanted.as_str()) {
        let written = file.parent().map_or(Ok(()), std::fs::create_dir_all).and_then(|()| std::fs::write(&file, wanted));
        if let Err(error) = written {
            return (format!("Не смог записать {}: {error}", file.display()), false);
        }
        news = "Файл связи положил.".into();
        if dota_open() {
            news.push_str(" Перезапусти Dota.");
        }
    }

    // Steam has a folder for every account that has ever signed in on this computer, and keeps the current one's
    // number in the registry.
    let mut account = 0u32;
    let into = (&mut account as *mut u32).cast();
    steam_value(r"Software\Valve\Steam\ActiveProcess", "ActiveUser", RRF_RT_REG_DWORD, into, 4);
    let accounts: Vec<PathBuf> = std::fs::read_dir(steam.join("userdata"))
        .map(|found| found.flatten().map(|folder| folder.path().join("config/localconfig.vdf")).collect())
        .unwrap_or_default();
    let accounts: Vec<PathBuf> = accounts.into_iter().filter(|file| crate::signed_in(file, account)).collect();
    let look = || {
        accounts
            .iter()
            .filter_map(|file| Some((file, crate::launch_option(&std::fs::read_to_string(file).ok()?))))
            .collect::<Vec<_>>()
    };
    let found = look();
    if !found.iter().any(|(_, launch)| matches!(launch, Launch::Add(_))) {
        return if found.iter().any(|(_, launch)| *launch == Launch::There) {
            (format!("{news} Параметр запуска стоит."), false)
        } else {
            let by_hand = "Параметр запуска добавь сам: в Steam свойства Dota 2, -gamestateintegration";
            (format!("{news} {by_hand}."), false)
        };
    }

    // Steam writes its settings over the file when it closes, so it has to be closed while the file is changed.
    let running = steam_process();
    if let Some(id) = running {
        if dota_open() {
            return (format!("{news} Закрой Dota и нажми «Настроить Dota»: добавлю параметр запуска."), false);
        }
        if !may_ask {
            return (format!("{news} Параметра запуска нет: нажми «Настроить Dota»."), false);
        }
        let question = "Чтобы тренер видел игру, Dota нужен параметр запуска -gamestateintegration.\n\n\
                        Закрыть Steam, добавить параметр и открыть Steam снова? Всё, что запущено из Steam, закроется.";
        let answer = unsafe {
            MessageBoxW(
                null_mut(),
                wide(question).as_ptr(),
                wide("Dota Coach").as_ptr(),
                MB_YESNO | MB_ICONQUESTION | MB_TOPMOST | MB_SETFOREGROUND,
            )
        };
        if answer != IDYES {
            return (format!("{news} Параметр запуска не добавлен: нажми «Настроить Dota», когда будет удобно."), true);
        }
        if let Err(error) = std::process::Command::new(steam.join("steam.exe")).arg("-shutdown").spawn() {
            return (format!("{news} Не смог закрыть Steam: {error}"), false);
        }
        let asked = Instant::now();
        while program_of(id).is_some_and(|name| name.ends_with("\\steam.exe")) {
            if asked.elapsed() > Duration::from_secs(60) {
                return (format!("{news} Steam не закрылся: закрой его сам и нажми «Настроить Dota»."), false);
            }
            std::thread::sleep(Duration::from_millis(500));
        }
    }

    let mut result = format!("{news} Параметр запуска добавил.");
    // Read anew: Steam has just saved its own.
    for (file, launch) in look() {
        let Launch::Add(changed) = launch else { continue };
        let new = file.with_extension("vdf.new");
        let done = std::fs::copy(file, file.with_extension("vdf.before-dotacoach"))
            .and_then(|_| std::fs::write(&new, changed))
            .and_then(|()| std::fs::rename(&new, file));
        if let Err(error) = done {
            result = format!("{news} Не смог добавить параметр запуска: {error}");
        }
    }
    if running.is_some() {
        if let Err(error) = std::process::Command::new(steam.join("steam.exe")).spawn() {
            result.push_str(&format!(" Steam открой сам: {error}"));
        }
    }
    (result, false)
}

/// The pixels of the area, four bytes each, blue first, top row first.
fn capture(area: Area) -> Option<Vec<u8>> {
    let mut pixels = vec![0u8; area.width as usize * area.height as usize * 4];
    unsafe {
        let screen = GetDC(null_mut());
        let memory = CreateCompatibleDC(screen);
        let bitmap = CreateCompatibleBitmap(screen, area.width, area.height);
        let before = SelectObject(memory, bitmap);
        let copied = BitBlt(memory, 0, 0, area.width, area.height, screen, area.x, area.y, SRCCOPY);
        SelectObject(memory, before);
        let mut info: BITMAPINFO = zeroed();
        info.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
        info.bmiHeader.biWidth = area.width;
        info.bmiHeader.biHeight = -area.height;
        info.bmiHeader.biPlanes = 1;
        info.bmiHeader.biBitCount = 32;
        let data = pixels.as_mut_ptr().cast::<c_void>();
        let rows = GetDIBits(memory, bitmap, 0, area.height as u32, data, &mut info, DIB_RGB_COLORS);
        DeleteObject(bitmap);
        DeleteDC(memory);
        ReleaseDC(null_mut(), screen);
        (copied != 0 && rows == area.height).then_some(pixels)
    }
}

fn jpeg(pixels: &[u8], width: i32, height: i32) -> Vec<u8> {
    let mut picture = Vec::new();
    let encoder = jpeg_encoder::Encoder::new(&mut picture, 90);
    let _ = encoder.encode(pixels, width as u16, height as u16, jpeg_encoder::ColorType::Bgra);
    picture
}

fn data_url(picture: &[u8]) -> String {
    format!("data:image/jpeg;base64,{}", STANDARD.encode(picture))
}

/// Posts a screenshot and returns what the server said. `test` asks to read it and remember nothing.
fn post(agent: &ureq::Agent, address: &str, token: &str, picture: &[u8], test: bool) -> String {
    let wait = Duration::from_secs(if test { 120 } else { 20 });
    let request = agent.post(address).config().timeout_global(Some(wait)).build();
    let answered = request.header("x-coach", "1").header("x-token", token).send(picture);
    let mut response = match answered {
        Ok(response) => response,
        Err(error) => return format!("нет связи с тренером: {error}"),
    };
    let status = response.status().as_u16();
    let body: Value = response
        .body_mut()
        .read_to_string()
        .ok()
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_default();
    match (status, body["error"].as_str(), body["text"].as_str()) {
        (200, ..) if body["skipped"].is_string() => format!("{SKIPPED}: {}", body["skipped"].as_str().unwrap_or_default()),
        (200, _, Some("")) => "тренер ничего не прочитал".into(),
        (200, _, Some(text)) => text.into(),
        (200, _, None) => "отправлено".into(),
        (_, Some(error), _) => error.into(),
        (403, _, _) => "сервер не узнал программу: скачай её заново".into(),
        _ => format!("ошибка сервера {status}"),
    }
}

/// Asks the server for a newer program than the build this one is. None: this is the newest.
fn newer(agent: &ureq::Agent, address: &str, token: &str, build: &str, key: &str) -> Result<Option<Vec<u8>>, String> {
    let request = agent.post(address).config().timeout_global(Some(Duration::from_secs(60))).build();
    let mut response = request
        .header("x-coach", "1")
        .header("x-token", token)
        .send(build.as_bytes())
        .map_err(|error| format!("нет связи с сервером: {error}"))?;
    match response.status().as_u16() {
        204 => Ok(None),
        200 => {
            let signature = response.headers().get("x-signature").and_then(|value| value.to_str().ok());
            let signature = signature.unwrap_or_default().to_string();
            let program = response.body_mut().read_to_vec().map_err(|error| format!("не скачалось: {error}"))?;
            // A copy downloaded before there were signatures has no key: it takes one update on trust and gets it.
            if !key.is_empty() && !crate::signed(key, &program, &signature) {
                return Err("подпись обновления не сошлась, оставляю как есть: скачай программу заново".into());
            }
            // Cut off or something else than the program: the settings at the very end would not read.
            let whole = program.starts_with(b"MZ")
                && crate::settings(&program).is_some_and(|inside| {
                    inside.contains_key("url")
                        && inside.contains_key("token")
                        && inside.get("build").is_some_and(|new| new != build)
                });
            if whole { Ok(Some(program)) } else { Err("скачалось не то, оставляю как есть".into()) }
        }
        status => Err(format!("сервер ответил кодом {status}")),
    }
}

/// What a screenshot shows of itself by ear.
const TAKEN: usize = 0;
const ALREADY: usize = 1;
const FAILED: usize = 2;

/// How the result of a shot begins when the server had no use for it just now.
const SKIPPED: &str = "пропущено";

/// Tells screenshots apart, across restarts too.
fn stamp() -> u64 {
    SystemTime::now().duration_since(UNIX_EPOCH).map(|t| t.as_millis() as u64).unwrap_or(0)
}

/// The settings page lives inside the program, the coach page on the server; one view shows either.
const SETTINGS: &str = "http://coach.localhost/";

/// What other threads and the pages tell the program.
enum Msg {
    OpenSettings,
    /// A question about the pick: the coach page asks for the screen to go with it.
    Pick,
    Page(String),
    Sent { id: u64, picture: Vec<u8>, result: String },
    /// The server turned out not to have this one: the next click sends it again.
    Forget(u64),
    /// The coach page has loaded and works.
    Up,
    Tested(String),
    Update(Result<Option<Vec<u8>>, String>),
    /// What came of setting Dota up, and whether the player refused the restart of Steam.
    Dota(String, bool),
}

struct Shot {
    id: u64,
    at: u64,
    kind: &'static str,
    picture: Vec<u8>,
    result: String,
}

struct App {
    window: Window,
    page: WebView,
    /// The view shows the settings instead of the coach.
    in_settings: bool,
    /// Where to give the keyboard back when the coach window hides.
    game: HWND,
    config: Config,
    file: Option<PathBuf>,
    default_url: String,
    token: String,
    /// What the server signs updates with. Empty in a copy downloaded before that.
    key: String,
    /// The coach page is loaded. Without it an error page of the browser is what the player sees.
    up: bool,
    /// The file this program runs from, and which build it is.
    exe: PathBuf,
    build: String,
    /// When to look for a newer one, whether a look is under way, and whether the player asked for it.
    check_at: Instant,
    checking: bool,
    asked: bool,
    /// The look right after the start, when a restart interrupts nothing.
    first_check: bool,
    /// The new program has been started: time to leave.
    replaced: bool,
    screen: PhysicalSize<u32>,
    agent: ureq::Agent,
    proxy: EventLoopProxy<Msg>,
    keys: GlobalHotKeyManager,
    toggle: Option<HotKey>,
    escape_taken: bool,
    log: VecDeque<Shot>,
    /// The hero panels sent lately: when, under what number, and what they looked like.
    taken: Vec<(Instant, u64, Vec<u8>)>,
    /// The same for the last scoreboard.
    table: Option<(Instant, u64)>,
    sounds: [Vec<u8>; 3],
    table_since: Option<Instant>,
    table_done: bool,
    mouse_was_down: bool,
    /// The panel at the bottom changes to the clicked hero a moment after the click: when to take it, and
    /// which portrait was clicked, counted from the clock. The server learns whose portrait that is.
    hero_at: Option<(Instant, i32)>,
    /// Where Dota was on screen at the last look, for the log.
    game_area: Option<Area>,
    looked_at: Instant,
    uploaded_at: Instant,
    /// When to take the picture the player asked for in the settings.
    capture_at: Option<Instant>,
    frame: Option<(Vec<u8>, i32, i32)>,
    /// What the last look at Dota's settings found, for the settings page.
    dota_news: String,
}

impl App {
    fn url(&self) -> String {
        crate::address(if self.config.url.is_empty() { &self.default_url } else { &self.config.url })
    }

    fn load_coach(&mut self) {
        self.up = false;
        let _ = self.page.load_url(&format!("{}/?overlay", self.url()));
    }

    /// The screen without the coach window on it: it often lies right over what is being read.
    fn grab(&self, area: Area) -> Option<Vec<u8>> {
        let window = self.window.hwnd() as HWND;
        let in_the_way = self.window.is_visible();
        if in_the_way {
            unsafe {
                SetWindowDisplayAffinity(window, WDA_EXCLUDEFROMCAPTURE);
                // Two frames of the desktop: the change shows up with the next one drawn.
                DwmFlush();
                DwmFlush();
            }
        }
        let pixels = capture(area);
        if in_the_way {
            // Back to normal, so the player's own screenshots and streams show the coach.
            unsafe { SetWindowDisplayAffinity(window, WDA_NONE) };
        }
        pixels
    }

    fn play(&self, sound: usize) {
        if self.config.sound {
            unsafe { PlaySoundW(self.sounds[sound].as_ptr().cast(), null_mut(), SND_MEMORY | SND_ASYNC | SND_NODEFAULT) };
        }
    }

    /// Nothing new to send: a different sound, and the coach window says which one it was.
    fn already(&self, id: u64, slot: Option<i32>) {
        self.play(ALREADY);
        let slot = slot.map(|slot| format!("&slot={slot}")).unwrap_or_default();
        let address = format!("{}/live/shot?same={id}{slot}", self.url());
        let (agent, token, proxy) = (self.agent.clone(), self.token.clone(), self.proxy.clone());
        std::thread::spawn(move || {
            let request = agent.post(&address).config().timeout_global(Some(Duration::from_secs(10))).build();
            let answered = request.header("x-coach", "1").header("x-token", &token).send(&[][..]);
            let body = answered.ok().and_then(|mut response| response.body_mut().read_to_string().ok());
            let body = body.and_then(|text| serde_json::from_str::<Value>(&text).ok());
            if body.is_some_and(|body| body["resend"] == true) {
                let _ = proxy.send_event(Msg::Forget(id));
            }
        });
    }

    /// A picture the server did not take is not one it already has.
    fn forget(&mut self, id: u64) {
        self.taken.retain(|(_, sent, _)| *sent != id);
        self.table = self.table.filter(|(_, sent)| *sent != id);
    }

    /// The settings take the whole screen while the areas are drawn: a thumbnail is too small for that.
    fn expand(&self, whole: bool) {
        self.window.set_fullscreen(whole.then(|| Fullscreen::Borderless(None)));
        self.tell("full", json!(whole));
    }

    fn flip(&mut self) {
        if self.window.is_visible() {
            self.remember_place();
            if self.window.fullscreen().is_some() {
                self.expand(false);
            }
            // The focus goes back only if it is here: hidden by the hotkey in the middle of a fight, the window
            // must not throw the player out of Dota into whatever was open before it.
            let ours = unsafe { GetForegroundWindow() } == self.window.hwnd() as HWND;
            self.window.set_visible(false);
            if ours {
                unsafe { SetForegroundWindow(self.game) };
            }
            if self.in_settings {
                self.take_hotkey(); // in case it was hidden while a key was being chosen
            }
            note("окно спрятано");
            return;
        }
        note("окно показано");
        if !self.up && !self.in_settings {
            self.load_coach(); // the server or the network was not there when it was loaded
        }
        self.game = unsafe { GetForegroundWindow() };
        self.window.set_visible(true);
        // It may have been minimised before it was hidden, and focus alone does not bring that back.
        self.window.set_minimized(false);
        self.window.set_focus();
        let _ = self.page.focus();
    }

    fn remember_place(&mut self) {
        if self.window.fullscreen().is_some() {
            return;
        }
        if let Ok(at) = self.window.outer_position() {
            let size = self.window.inner_size();
            // A minimised window reports a position far outside the screen.
            if at.x > -10_000 && size.width > 100 {
                self.config.window = Some([at.x, at.y, size.width as i32, size.height as i32]);
                self.save();
            }
        }
    }

    fn save(&self) {
        if let (Some(file), Ok(text)) = (&self.file, serde_json::to_string_pretty(&self.config)) {
            let _ = file.parent().map(std::fs::create_dir_all);
            let _ = std::fs::write(file, text);
        }
    }

    fn take_hotkey(&mut self) {
        self.drop_hotkey();
        match self.config.hotkey.parse::<HotKey>() {
            Ok(key) => match self.keys.register(key) {
                Ok(()) => self.toggle = Some(key),
                Err(error) => note(&format!("клавиша {} не взята: {error}", self.config.hotkey)),
            },
            Err(error) => note(&format!("клавиша {} непонятна: {error}", self.config.hotkey)),
        }
    }

    fn drop_hotkey(&mut self) {
        if let Some(key) = self.toggle.take() {
            let _ = self.keys.unregister(key);
        }
    }

    /// Calls a function of the settings page.
    fn tell(&self, function: &str, value: Value) {
        if self.in_settings {
            let _ = self.page.evaluate_script(&format!("{function}({value})"));
        }
    }

    fn show_state(&self) {
        let (width, height) = match &self.frame {
            Some((_, width, height)) => (*width, *height),
            None => (self.screen.width as i32, self.screen.height as i32),
        };
        let zone = |name| self.config.zone(name, width, height);
        self.tell(
            "state",
            json!({
                "config": self.config,
                "zones": { "portraits": zone("portraits"), "panel": zone("panel"), "table": zone("table") },
                "default_url": self.default_url,
                "hotkey_ok": self.toggle.is_some(),
                "build": self.build,
                "dota": self.dota_news,
            }),
        );
    }

    /// Away from the event loop: closing Steam takes a while, and the question waits for the player.
    fn set_up_dota(&mut self, asked: bool) {
        if SETTING_UP.swap(true, Ordering::Relaxed) {
            return;
        }
        let may_ask = asked || !self.config.steam_declined;
        note("настройка Dota: проверяю"); // on disk before anything of Steam's is touched
        let (url, token, proxy) = (self.url(), self.token.clone(), self.proxy.clone());
        std::thread::spawn(move || {
            let (news, declined) = connect_dota(&url, &token, may_ask);
            SETTING_UP.store(false, Ordering::Relaxed);
            let _ = proxy.send_event(Msg::Dota(news, declined));
        });
    }

    fn dota_set_up(&mut self, news: String, declined: bool) {
        note(&format!("настройка Dota: {news}"));
        if declined && !self.config.steam_declined {
            self.config.steam_declined = true;
            self.save();
        }
        self.tell("connected", json!(news));
        self.dota_news = news;
    }

    fn show_log(&self) {
        if !self.in_settings {
            return; // six pictures turned into text during the game for nobody
        }
        let shots: Vec<Value> = self
            .log
            .iter()
            .filter(|s| !s.picture.is_empty())
            .map(|s| json!({ "at": s.at, "kind": s.kind, "result": s.result, "image": data_url(&s.picture) }))
            .collect();
        self.tell("log", json!(shots));
    }

    fn open_settings(&mut self) {
        if !self.window.is_visible() {
            self.flip();
        }
        if !self.in_settings {
            self.in_settings = true;
            note("открыты настройки");
            let _ = self.page.load_url(SETTINGS);
        }
    }

    fn back(&mut self) {
        self.expand(false);
        self.in_settings = false;
        note("назад к тренеру");
        self.take_hotkey(); // in case a new key was being chosen
        self.load_coach();
    }

    /// A message from the settings page.
    fn told(&mut self, message: &str) {
        let Ok(message) = serde_json::from_str::<Value>(message) else { return };
        note(&format!("настройки: {message}"));
        match message["cmd"].as_str() {
            Some("ready") => {
                self.show_state();
                if let Some((pixels, width, height)) = &self.frame {
                    self.tell("frame", json!(data_url(&jpeg(pixels, *width, *height))));
                }
                self.show_log();
            }
            // While a new key is being chosen the old one must reach the page, not hide the window.
            Some("listen") => self.drop_hotkey(),
            Some("save") => {
                let Ok(mut config) = serde_json::from_value::<Config>(message["config"].clone()) else { return };
                config.window = self.config.window;
                config.steam_declined = self.config.steam_declined;
                config.url = crate::address(&config.url);
                self.config = config;
                self.save();
                self.take_hotkey();
                self.show_state();
            }
            Some("expand") if self.frame.is_some() => self.expand(true),
            Some("shrink") => self.expand(false),
            Some("capture") => {
                // Out of the way, and the game back in front.
                self.expand(false);
                self.window.set_visible(false);
                unsafe {
                    let game = FindWindowW(null(), wide("Dota 2").as_ptr());
                    if !game.is_null() {
                        SetForegroundWindow(game);
                    }
                }
                self.capture_at = Some(Instant::now() + Duration::from_secs(5));
            }
            Some("back") => self.back(),
            Some("logs") => self.open_logs(),
            Some("dota") => self.set_up_dota(true),
            Some("update") => {
                self.asked = true;
                self.look_for_update();
            }
            Some("test") => {
                let name = message["zone"].as_str().unwrap_or("panel");
                let Some((pixels, width, height)) = &self.frame else { return };
                let whole = Area { x: 0, y: 0, width: *width, height: *height };
                let part = whole.cut(self.config.zone(name, *width, *height));
                let pixels = crate::crop(pixels, *width, part);
                let kind = if name == "table" { "tab" } else { "hero" };
                let address = format!("{}/live/shot?kind={kind}&test=1", self.url());
                let (agent, token, proxy) = (self.agent.clone(), self.token.clone(), self.proxy.clone());
                std::thread::spawn(move || {
                    let picture = jpeg(&pixels, part.width, part.height);
                    let started = Instant::now();
                    let result = post(&agent, &address, &token, &picture, true);
                    note(&format!("пробный {kind} {part:?}: {} байт, {} мс, {result}", picture.len(), started.elapsed().as_millis()));
                    let _ = proxy.send_event(Msg::Tested(result));
                });
            }
            _ => {}
        }
    }

    /// Takes the picture now and sends it from another thread. A lost screenshot must not interrupt the game.
    fn send(&mut self, kind: &'static str, area: Area, slot: Option<i32>) {
        let Some(pixels) = self.grab(area) else {
            note(&format!("снимок {kind} не получился: {area:?}"));
            return self.play(FAILED);
        };
        let id = stamp();
        if kind == "hero" {
            // The same panel again: a portrait clicked twice, or an enemy out of sight that left the panel as it was.
            let look = crate::glance(&pixels, area.width, area.height);
            let keep = Duration::from_secs(u64::from(self.config.hero_minutes) * 60);
            self.taken.retain(|(at, ..)| at.elapsed() < keep);
            if let Some(&(_, first, _)) = self.taken.iter().find(|(_, _, seen)| crate::alike(seen, &look)) {
                note("на панели тот же герой, что уже отправлен: не шлю");
                return self.already(first, slot);
            }
            self.taken.push((Instant::now(), id, look));
        } else {
            self.table = Some((Instant::now(), id));
        }
        note(&format!("снимок {kind}: {area:?}"));
        let at = id / 1000;
        self.log.push_front(Shot { id, at, kind, picture: Vec::new(), result: String::new() });
        self.log.truncate(6);
        let clicked = slot.map(|slot| format!("&slot={slot}")).unwrap_or_default();
        let address = format!("{}/live/shot?kind={kind}&id={id}{clicked}", self.url());
        let (agent, token, proxy) = (self.agent.clone(), self.token.clone(), self.proxy.clone());
        std::thread::spawn(move || {
            let picture = jpeg(&pixels, area.width, area.height);
            let started = Instant::now();
            let result = post(&agent, &address, &token, &picture, false);
            note(&format!("снимок {kind}: {} байт, {} мс, {result}", picture.len(), started.elapsed().as_millis()));
            let _ = proxy.send_event(Msg::Sent { id, picture, result });
        });
    }

    /// The screen of the draft for the coach: the game itself tells nothing about it.
    fn pick(&mut self) {
        let front = unsafe { GetForegroundWindow() };
        // Only with the game or the coach in front: never a picture of whatever else is on the screen.
        let picture = (front == self.window.hwnd() as HWND || dota().is_some())
            .then(|| area_of(unsafe { FindWindowW(null(), wide("Dota 2").as_ptr()) }))
            .flatten()
            .and_then(|area| self.grab(area).map(|pixels| data_url(&jpeg(&pixels, area.width, area.height))));
        note(&format!("скрин пика: {}", if picture.is_some() { "снят" } else { "Dota не видно" }));
        self.tell("window.coachShot?.", json!(picture));
    }

    fn take_frame(&mut self) {
        self.capture_at = None;
        let taken = dota().and_then(|screen| self.grab(screen).map(|pixels| (pixels, screen.width, screen.height)));
        note(&match &taken {
            Some((_, width, height)) => format!("кадр для настроек: {width}x{height}"),
            None => "кадр для настроек не снят: Dota не на экране".into(),
        });
        self.window.set_visible(true);
        self.window.set_focus();
        let _ = self.page.focus();
        match taken {
            Some((pixels, width, height)) => {
                let url = data_url(&jpeg(&pixels, width, height));
                self.frame = Some((pixels, width, height));
                self.show_state();
                self.tell("frame", json!(url));
                if self.in_settings {
                    self.expand(true);
                }
            }
            None => self.tell("problem", json!("Через 5 секунд Dota не была на экране. Нажми ещё раз и переключись в неё.")),
        }
    }

    fn open_logs(&self) {
        if let Some(folder) = self.file.as_ref().and_then(|file| file.parent()) {
            let _ = std::process::Command::new("explorer").arg(folder).spawn();
        }
    }

    fn look_for_update(&mut self) {
        self.check_at = Instant::now() + Duration::from_secs(600);
        if self.checking {
            return;
        }
        self.checking = true;
        // What the last update left, once the old program has closed.
        let _ = std::fs::remove_file(crate::old(&self.exe));
        let address = format!("{}/live/update", self.url());
        let (agent, token, build, proxy) = (self.agent.clone(), self.token.clone(), self.build.clone(), self.proxy.clone());
        let key = self.key.clone();
        std::thread::spawn(move || {
            let _ = proxy.send_event(Msg::Update(newer(&agent, &address, &token, &build, &key)));
        });
    }

    fn updated(&mut self, found: Result<Option<Vec<u8>>, String>) {
        self.checking = false;
        let asked = std::mem::take(&mut self.asked);
        let first = std::mem::take(&mut self.first_check);
        // At the start, once it is clear no restart is coming: it would cut the setting up in half.
        if first && !matches!(found, Ok(Some(_))) {
            self.set_up_dota(false);
        }
        let program = match found {
            Ok(Some(program)) => program,
            Ok(None) => {
                if asked {
                    note("обновлений нет");
                    self.tell("update", json!("Стоит последняя версия."));
                }
                return;
            }
            Err(trouble) => {
                note(&format!("проверка обновления: {trouble}"));
                return self.tell("update", json!(trouble));
            }
        };
        // Unasked it restarts only when that interrupts nothing: not over a game and not under the player's hands.
        let playing = dota_open();
        let in_use = self.window.is_visible() && unsafe { GetForegroundWindow() } == self.window.hwnd() as HWND;
        if SETTING_UP.load(Ordering::Relaxed) || (!(asked || first) && (playing || in_use)) {
            return note("есть новая версия: поставлю, когда Dota будет закрыта");
        }
        if let Err(error) = crate::replace(&self.exe, &program) {
            note(&format!("обновление не встало: {error}"));
            return self.tell("update", json!(format!("Не смог заменить файл {}: {error}", self.exe.display())));
        }
        note("обновление встало, перезапускаюсь");
        self.restart();
    }

    fn restart(&mut self) {
        self.remember_place();
        // The new program needs the keys and the right to be the only one.
        self.drop_hotkey();
        if std::mem::take(&mut self.escape_taken) {
            let _ = self.keys.unregister(HotKey::new(None, Code::Escape));
        }
        unsafe { CloseHandle(ONLY_ONE.swap(null_mut(), Ordering::Relaxed)) };
        let mut command = std::process::Command::new(&self.exe);
        if !self.window.is_visible() {
            command.arg("--hidden");
        }
        if let Err(error) = command.spawn() {
            note(&format!("новая версия не запустилась: {error}"));
            complain("Обновление поставлено, но само не запустилось. Запусти программу заново.");
        }
        self.replaced = true;
    }

    /// Sends what was written to the log since the last time.
    fn upload(&mut self) {
        if self.uploaded_at.elapsed() < Duration::from_secs(3) || UPLOADING.load(Ordering::Relaxed) {
            return;
        }
        self.uploaded_at = Instant::now();
        let Some(lines) = logfile::take() else { return };
        UPLOADING.store(true, Ordering::Relaxed);
        let address = format!("{}/live/log", self.url());
        let (agent, token) = (self.agent.clone(), self.token.clone());
        std::thread::spawn(move || {
            let request = agent.post(&address).config().timeout_global(Some(Duration::from_secs(10))).build();
            let answered = request.header("x-coach", "1").header("x-token", &token).send(lines.as_bytes());
            let trouble = match answered {
                Ok(response) if response.status().as_u16() == 200 => None,
                Ok(response) => Some(format!("код {}", response.status().as_u16())),
                Err(error) => Some(error.to_string()),
            };
            match trouble {
                None => UPLOAD_FAILS.store(false, Ordering::Relaxed),
                Some(trouble) => {
                    logfile::give_back(&lines);
                    if !UPLOAD_FAILS.swap(true, Ordering::Relaxed) {
                        note(&format!("лог не уходит на сервер: {trouble}"));
                    }
                }
            }
            UPLOADING.store(false, Ordering::Relaxed);
        });
    }

    /// Watches the keyboard and the mouse and decides when a screenshot is worth sending.
    fn watch(&mut self) {
        self.upload();
        // Minimised there is nothing to click to get it back: the window has no button on the taskbar. So the
        // minimise button hides it, and the hotkey shows it again.
        if self.window.is_visible() && self.window.is_minimized() {
            note("окно свёрнуто: прячу, вернётся по клавише");
            self.window.set_visible(false);
            if self.in_settings {
                self.take_hotkey();
            }
        }
        if Instant::now() >= self.check_at {
            // Not over a game: the download would be thrown away and only cost the ping.
            if !self.first_check && dota_open() {
                self.check_at = Instant::now() + Duration::from_secs(600);
            } else {
                self.look_for_update();
            }
        }
        if self.looked_at.elapsed() >= Duration::from_secs(2) {
            self.looked_at = Instant::now();
            let area = dota();
            if area != self.game_area {
                self.game_area = area;
                note(&match area {
                    Some(area) => format!("Dota на экране: {area:?}"),
                    None => "Dota больше не активное окно".into(),
                });
            }
        }
        if self.capture_at.is_some_and(|at| Instant::now() >= at) {
            self.take_frame();
        }
        if let Some((_, slot)) = self.hero_at.take_if(|(at, _)| Instant::now() >= *at) {
            match dota() {
                Some(screen) => {
                    let panel = screen.cut(self.config.zone("panel", screen.width, screen.height));
                    self.send("hero", panel, Some(slot));
                }
                None => note("закуп не снят: Dota уже не на экране"),
            }
        }

        let table = self.config.auto_table && down(self.config.table_key) && !down(VK_MENU); // not Alt+Tab
        let mouse = down(VK_LBUTTON);
        let clicked = mouse && !self.mouse_was_down && self.config.auto_hero;
        self.mouse_was_down = mouse;
        if !table {
            self.table_since = None;
            self.table_done = false;
        }
        if !table && !clicked {
            return;
        }
        let Some(screen) = dota() else { return };

        if table {
            let since = *self.table_since.get_or_insert_with(Instant::now);
            // Held long enough for the table to be drawn.
            if !self.table_done && since.elapsed() > Duration::from_millis(350) {
                self.table_done = true;
                match self.table.filter(|(at, _)| at.elapsed() < Duration::from_secs(90)) {
                    Some((_, first)) => {
                        note("таблица: уже отправлял меньше 90 с назад");
                        self.already(first, None);
                    }
                    None => {
                        let area = screen.cut(self.config.zone("table", screen.width, screen.height));
                        self.send("tab", area, None);
                    }
                }
            }
        }

        if clicked {
            let mut at: POINT = unsafe { zeroed() };
            unsafe { GetCursorPos(&mut at) };
            let portraits = screen.cut(self.config.zone("portraits", screen.width, screen.height));
            if portraits.holds(at.x, at.y) {
                let hero = crate::column(at.x - screen.x, screen.width, screen.height);
                if crate::portrait(hero) {
                    note(&format!("клик {},{} по портрету {hero}", at.x, at.y));
                    // The panel of the click before is still waited for: take it now or it is lost. Without the
                    // portrait's number, for the game may already show this one: the abilities say whose it is.
                    let early = self.hero_at.take().filter(|(due, _)| {
                        due.saturating_duration_since(Instant::now()) <= Duration::from_millis(200)
                    });
                    if early.is_some() {
                        let panel = screen.cut(self.config.zone("panel", screen.width, screen.height));
                        self.send("hero", panel, None);
                    }
                    // Dota redraws the panel at once; a longer wait lets the next click overtake this one.
                    self.hero_at = Some((Instant::now() + Duration::from_millis(300), hero));
                } else {
                    note(&format!("клик {},{} по часам", at.x, at.y));
                }
            } else if at.y < screen.y + screen.height / 10 {
                // Only near misses, to check the area by: every click of a match was sent to the server.
                note(&format!("клик {},{} не по портретам {portraits:?}", at.x, at.y));
            }
        }
    }
}

fn icon() -> Result<Icon, tray_icon::BadIcon> {
    let mut pixels = Vec::with_capacity(32 * 32 * 4);
    for y in 0..32i32 {
        for x in 0..32i32 {
            let inside = (x - 16).pow(2) + (y - 16).pow(2) <= 15 * 15;
            pixels.extend_from_slice(&[0x86, 0xa8, 0xff, if inside { 0xff } else { 0 }]);
        }
    }
    Icon::from_rgba(pixels, 32, 32)
}

fn start() -> Result<(), Box<dyn std::error::Error>> {
    let exe = std::env::current_exe()?;
    let Some(mut inside) = crate::settings(&std::fs::read(&exe)?)
        .filter(|found| found.contains_key("url") && found.contains_key("token"))
    else {
        complain("В этом файле нет адреса тренера. Скачай программу заново со страницы тренера, «Настройка».");
        return Ok(());
    };
    let default_url = inside.remove("url").unwrap_or_default();
    let token = inside.remove("token").unwrap_or_default();
    let key = inside.remove("key").unwrap_or_default();
    let build = inside.remove("build").unwrap_or_default();
    // Started by an update of a hidden program: stay out of the way.
    let hidden = std::env::args().any(|argument| argument == "--hidden");

    let data = std::env::var_os("LOCALAPPDATA").map(|folder| PathBuf::from(folder).join("DotaCoach"));
    if let Some(folder) = &data {
        logfile::open(folder);
    }
    let file = data.as_ref().map(|folder| folder.join("settings.json"));
    let config: Config = file
        .as_ref()
        .and_then(|file| std::fs::read_to_string(file).ok())
        .and_then(|text| serde_json::from_str(&text).ok())
        .unwrap_or_default();

    let events = EventLoopBuilder::<Msg>::with_user_event().build();
    let monitor = events.primary_monitor().ok_or("нет монитора")?;
    let (corner, size) = (monitor.position(), monitor.size());
    let width = (520.0 * monitor.scale_factor()).min(f64::from(size.width) / 3.0) as i32;
    let default_place = [
        corner.x + size.width as i32 - width - 16,
        corner.y + size.height as i32 / 14,
        width,
        size.height as i32 * 8 / 10,
    ];
    // A remembered place on a monitor that is no longer there would hide the window for good.
    let [left, top, width, height] = config
        .window
        .filter(|&[x, y, w, _]| unsafe { !MonitorFromPoint(POINT { x: x + w / 2, y: y + 10 }, MONITOR_DEFAULTTONULL).is_null() })
        .unwrap_or(default_place);
    let window = WindowBuilder::new()
        .with_title("Dota Coach")
        .with_inner_size(PhysicalSize::new(width, height))
        .with_position(PhysicalPosition::new(left, top))
        .with_always_on_top(true)
        .with_visible(!hidden)
        .with_skip_taskbar(true)
        .build(&events)?;

    let url = crate::address(if config.url.is_empty() { &default_url } else { &config.url });
    note(&format!(
        "запуск: сборка {build}, файл {}, экран {}x{}, масштаб {}, окно {width}x{height} в {left},{top}, тренер {url}, настройки {}",
        exe.display(),
        size.width,
        size.height,
        monitor.scale_factor(),
        serde_json::to_string(&config).unwrap_or_default()
    ));
    let mut context = WebContext::new(data);
    let told = events.create_proxy();
    let page = WebViewBuilder::new_with_web_context(&mut context)
        // Served under an address of its own: the settings must be told apart from the server's page.
        .with_custom_protocol("coach".into(), |_, _| {
            let mut page = Response::new(Cow::Borrowed(include_bytes!("settings.html").as_slice()));
            page.headers_mut().insert(CONTENT_TYPE, HeaderValue::from_static("text/html; charset=utf-8"));
            page
        })
        .with_url(format!("{url}/?overlay"))
        .with_initialization_script(REPORT)
        .with_on_page_load_handler(|event, url| {
            let what = match event {
                PageLoadEvent::Started => "грузится",
                PageLoadEvent::Finished => "загружена",
            };
            // Without what follows "?": a Steam sign-in carries its proof there.
            note(&format!("страница {what}: {}", url.split(['?', '#']).next().unwrap_or_default()));
        })
        .with_ipc_handler(move |request| {
            if let Some(text) = request.body().strip_prefix("log:") {
                note(&format!("страница: {text}"));
            } else if request.uri().host() == Some("coach.localhost") {
                let _ = told.send_event(Msg::Page(request.into_body()));
            } else if request.body() == "settings" {
                // The server's page may ask for this and for the Dota window during the pick, nothing else.
                let _ = told.send_event(Msg::OpenSettings);
            } else if request.body() == "pick" {
                let _ = told.send_event(Msg::Pick);
            } else if request.body() == "up" {
                let _ = told.send_event(Msg::Up);
            }
        })
        .build(&window)?;

    let menu = Menu::new();
    let show = MenuItem::new("Показать или скрыть", true, None);
    let setup = MenuItem::new("Настройки", true, None);
    let logs = MenuItem::new("Папка с логом", true, None);
    let quit = MenuItem::new("Выход", true, None);
    menu.append(&show)?;
    menu.append(&setup)?;
    menu.append(&logs)?;
    menu.append(&quit)?;
    let tray = TrayIconBuilder::new()
        .with_menu(Box::new(menu))
        .with_menu_on_left_click(false)
        .with_tooltip("Dota Coach")
        .with_icon(icon()?)
        .build()?;

    let tls = ureq::tls::TlsConfig::builder()
        .provider(ureq::tls::TlsProvider::NativeTls)
        .root_certs(ureq::tls::RootCerts::PlatformVerifier)
        .build();
    let agent: ureq::Agent = ureq::Agent::config_builder()
        .http_status_as_error(false) // the server says in words what is wrong
        .max_redirects(0) // the token goes to the coach's address and nowhere it might point to
        .tls_config(tls)
        .build()
        .into();

    let mut app = App {
        window,
        page,
        in_settings: false,
        game: null_mut(),
        config,
        file,
        default_url,
        token,
        key,
        up: false,
        exe,
        build,
        check_at: Instant::now(),
        checking: false,
        asked: false,
        first_check: true,
        replaced: false,
        screen: size,
        agent,
        proxy: events.create_proxy(),
        keys: GlobalHotKeyManager::new()?,
        toggle: None,
        escape_taken: false,
        log: VecDeque::new(),
        taken: Vec::new(),
        table: None,
        sounds: [
            crate::tone(&[(1200.0, 70)]),
            crate::tone(&[(700.0, 50), (700.0, 50)]),
            crate::tone(&[(400.0, 120), (300.0, 160)]),
        ],
        table_since: None,
        table_done: false,
        mouse_was_down: false,
        hero_at: None,
        game_area: None,
        looked_at: Instant::now(),
        uploaded_at: Instant::now(),
        capture_at: None,
        frame: None,
        dota_news: String::new(),
    };
    let escape = HotKey::new(None, Code::Escape);
    app.take_hotkey();
    if app.toggle.is_none() {
        complain("Клавиша окна занята другой программой. Выбери другую в настройках.");
        let _ = app.proxy.send_event(Msg::OpenSettings);
    }

    events.run(move |event, _, flow| {
        *flow = ControlFlow::WaitUntil(Instant::now() + Duration::from_millis(30));
        // Both live as long as the loop.
        let _ = (&tray, &context);

        match event {
            // The cross only hides; the tray menu quits.
            Event::WindowEvent { event: WindowEvent::CloseRequested, .. } => {
                app.take_hotkey(); // in case it was closed while choosing a key
                app.flip();
            }
            Event::UserEvent(Msg::OpenSettings) => app.open_settings(),
            Event::UserEvent(Msg::Pick) => app.pick(),
            Event::UserEvent(Msg::Page(message)) => app.told(&message),
            Event::UserEvent(Msg::Tested(text)) => app.tell("tested", json!(text)),
            Event::UserEvent(Msg::Update(found)) => app.updated(found),
            Event::UserEvent(Msg::Forget(id)) => app.forget(id),
            Event::UserEvent(Msg::Dota(news, declined)) => app.dota_set_up(news, declined),
            Event::UserEvent(Msg::Up) => app.up = true,
            Event::UserEvent(Msg::Sent { id, picture, result }) => {
                // The sound follows the answer: it says the coach has the picture.
                if result == "отправлено" {
                    app.play(TAKEN);
                } else if result.starts_with(SKIPPED) {
                    app.forget(id);
                } else {
                    app.forget(id); // the next click tries again
                    app.play(FAILED);
                }
                if let Some(shot) = app.log.iter_mut().find(|shot| shot.id == id) {
                    shot.picture = picture;
                    shot.result = result;
                }
                app.show_log();
            }
            _ => {}
        }
        while let Ok(key) = GlobalHotKeyEvent::receiver().try_recv() {
            // Esc pressed twice in a hurry: the second one must not bring the window back over the fight.
            if key.state == HotKeyState::Pressed && (key.id != escape.id() || app.window.is_visible()) {
                app.flip();
            }
        }
        while let Ok(chosen) = MenuEvent::receiver().try_recv() {
            if chosen.id == *show.id() {
                app.flip();
            } else if chosen.id == *setup.id() {
                app.open_settings();
            } else if chosen.id == *logs.id() {
                app.open_logs();
            } else if chosen.id == *quit.id() {
                app.remember_place();
                note("выход");
                *flow = ControlFlow::Exit;
            }
        }
        while let Ok(clicked) = TrayIconEvent::receiver().try_recv() {
            if let TrayIconEvent::DoubleClick { button: MouseButton::Left, .. } = clicked {
                app.flip();
            }
        }

        // Esc is taken from the whole system, so only while the coach window is the one in use: the game needs it.
        // In the settings Esc belongs to the page: it goes back or cancels the choice of a key.
        let ours = !app.in_settings
            && app.window.is_visible()
            && unsafe { GetForegroundWindow() } == app.window.hwnd() as HWND;
        if ours != app.escape_taken {
            let _ = if ours { app.keys.register(escape) } else { app.keys.unregister(escape) };
            app.escape_taken = ours;
        }

        app.watch();
        if app.replaced {
            let _ = tray.set_visible(false); // or its icon would stay by the clock until pointed at
            *flow = ControlFlow::Exit;
        }
    });
}
