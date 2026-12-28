//! The coach in a small window over the game. It looks at the keyboard, the mouse and the screen like any
//! screenshot tool: nothing is injected into Dota, nothing is read from its memory and nothing is pressed in it.
#![cfg_attr(windows, windows_subsystem = "windows")]
#![cfg_attr(not(windows), allow(dead_code))]

#[cfg(windows)]
mod app;
#[cfg(windows)]
mod logfile;

use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::{fs, io};

use serde::{Deserialize, Serialize};

/// The server appends the settings to the end of the file it hands out: text, its length, this mark.
const MARK: &[u8] = b"DOTACOACH1";

fn settings(file: &[u8]) -> Option<HashMap<String, String>> {
    let body = file.strip_suffix(MARK)?;
    let (body, length) = body.split_last_chunk::<4>()?;
    let start = body.len().checked_sub(u32::from_le_bytes(*length) as usize)?;
    let text = std::str::from_utf8(&body[start..]).ok()?;
    Some(
        text.lines()
            .filter_map(|line| line.split_once('='))
            .map(|(key, value)| (key.trim().to_string(), value.trim().to_string()))
            .collect(),
    )
}

/// Whether the server signed this download with the key it put into the copy the player first got. The program
/// updates itself over plain HTTP at home: without this anyone posing as the server could hand it their own.
fn signed(key: &str, program: &[u8], signature: &str) -> bool {
    use sha2::{Digest, Sha256};
    // HMAC-SHA256 as RFC 2104 has it. A key longer than a block would have to be hashed first: ours is 64 bytes.
    let mut block = [0u8; 64];
    let Some(start) = block.get_mut(..key.len()) else { return false };
    start.copy_from_slice(key.as_bytes());
    let inner = Sha256::new().chain_update(block.map(|byte| byte ^ 0x36)).chain_update(program).finalize();
    let outer = Sha256::new().chain_update(block.map(|byte| byte ^ 0x5c)).chain_update(inner).finalize();
    let expected: String = outer.iter().map(|byte| format!("{byte:02x}")).collect();
    expected == signature
}

/// The address of the coach as the window can open it: "192.168.0.5:8765" typed by hand has no scheme, and
/// with such an address the window would not even start.
fn address(given: &str) -> String {
    let given = given.trim().trim_end_matches('/');
    if given.is_empty() || given.contains("://") {
        given.into()
    } else {
        format!("http://{given}")
    }
}

/// Where the replaced program waits to be deleted: next to the new one.
fn old(exe: &Path) -> PathBuf {
    exe.with_extension("exe.old")
}

/// Puts the new program where the old one was, under the same name. A running .exe can't be written over,
/// but it can be renamed.
fn replace(exe: &Path, program: &[u8]) -> io::Result<()> {
    let new = exe.with_extension("exe.new");
    let old = old(exe);
    let done = fs::write(&new, program).and_then(|()| {
        let _ = fs::remove_file(&old);
        fs::rename(exe, &old)?;
        fs::rename(&new, exe).inspect_err(|_| {
            let _ = fs::rename(&old, exe);
        })
    });
    if done.is_err() {
        let _ = fs::remove_file(&new);
    }
    done
}

/// The file that makes Dota tell the coach about the game. The server hands out the same one.
fn gsi_cfg(url: &str, token: &str) -> String {
    include_str!("../../gsi.cfg").replace("{url}", url).replace("{token}", token)
}

/// The quoted words of a line of Steam's text files, as written there, with the escapes.
fn quoted(line: &str) -> Vec<&str> {
    let mut words = Vec::new();
    let (mut from, mut escaped) = (None, false);
    for (at, symbol) in line.char_indices() {
        match symbol {
            _ if escaped => escaped = false,
            '\\' => escaped = true,
            '"' => match from.take() {
                Some(from) => words.push(&line[from..at]),
                None => from = Some(at + 1),
            },
            _ => {}
        }
    }
    words
}

/// The folders Steam keeps games in, from its libraryfolders.vdf.
fn libraries(folders: &str) -> Vec<String> {
    folders
        .lines()
        .filter_map(|line| match quoted(line)[..] {
            ["path", path] => Some(path.replace("\\\\", "\\")),
            _ => None,
        })
        .collect()
}

/// What Dota needs on its command line to send anything at all.
const OPTION: &str = "-gamestateintegration";

#[derive(Debug, PartialEq)]
enum Launch {
    /// The option is there already.
    There,
    /// The whole localconfig.vdf with the option added.
    Add(String),
    /// Dota was never started under this account.
    NoDota,
}

/// Whether this localconfig.vdf is the one to look at: the signed-in account's, or anyone's while nobody is signed
/// in. Others that ever used this computer may well lack the option, and that is none of the coach's business.
fn signed_in(file: &Path, account: u32) -> bool {
    account == 0 || file.ends_with(format!("userdata/{account}/config/localconfig.vdf"))
}

/// Looks for Dota's launch options in an account's localconfig.vdf. Nothing but the one line changes: the file
/// holds all the rest of the player's Steam settings.
fn launch_option(vdf: &str) -> Launch {
    const DOTA: [&str; 6] = ["UserLocalConfigStore", "Software", "Valve", "Steam", "apps", "570"];
    let newline = if vdf.contains("\r\n") { "\r\n" } else { "\n" };
    let mut open: Vec<&str> = Vec::new();
    let (mut key, mut at) = ("", 0);
    for line in vdf.split_inclusive('\n') {
        let inside = open.len() == DOTA.len() && open.iter().zip(DOTA).all(|(a, b)| a.eq_ignore_ascii_case(b));
        match (line.trim(), &quoted(line)[..]) {
            ("{", _) => open.push(key),
            ("}", _) if inside => {
                // The block ends without any launch options: they go right before the brace.
                let indent = &line[..line.len() - line.trim_start().len()];
                let added = format!("{indent}\t\"LaunchOptions\"\t\t\"{OPTION}\"{newline}");
                return Launch::Add(format!("{}{added}{}", &vdf[..at], &vdf[at..]));
            }
            ("}", _) => {
                open.pop();
            }
            (_, &[name]) => key = name,
            (_, &[name, value]) if inside && name.eq_ignore_ascii_case("LaunchOptions") => {
                if value.contains(OPTION) {
                    return Launch::There;
                }
                let end = at + line.rfind('"').unwrap_or_default(); // the closing quote of the value
                let space = if value.is_empty() { "" } else { " " };
                return Launch::Add(format!("{}{space}{OPTION}{}", &vdf[..end], &vdf[end..]));
            }
            _ => {}
        }
        at += line.len();
    }
    Launch::NoDota
}

/// x, y, width and height as parts of the game window, so it holds at any resolution.
type Zone = [f64; 4];

/// What the player changed in the settings window. Kept in %LOCALAPPDATA%\DotaCoach.
#[derive(Serialize, Deserialize, Clone, PartialEq, Debug)]
#[serde(default)]
struct Config {
    /// Empty: the address the program was downloaded from.
    url: String,
    hotkey: String,
    /// Windows virtual key code of "show the scoreboard" in Dota.
    table_key: u16,
    table_key_name: String,
    auto_table: bool,
    auto_hero: bool,
    /// The same hero is not sent again sooner than this.
    hero_minutes: u32,
    /// A short sound when a screenshot is taken, is already there, or didn't go.
    sound: bool,
    /// None until the player draws their own.
    portraits: Option<Zone>,
    panel: Option<Zone>,
    table: Option<Zone>,
    /// Position and size of the coach window.
    window: Option<[i32; 4]>,
    /// The player said no to restarting Steam: not asked again unless they press the button.
    steam_declined: bool,
}

impl Default for Config {
    fn default() -> Self {
        Config {
            url: String::new(),
            hotkey: "F8".into(),
            table_key: 9,
            table_key_name: "Tab".into(),
            auto_table: true,
            auto_hero: true,
            hero_minutes: 3,
            sound: true,
            portraits: None,
            panel: None,
            table: None,
            window: None,
            steam_declined: false,
        }
    }
}

impl Config {
    fn zone(&self, name: &str, width: i32, height: i32) -> Zone {
        let saved = match name {
            "portraits" => self.portraits,
            "panel" => self.panel,
            _ => self.table,
        };
        // The HUD scales with the height and stays centred. Measured on real 2560x1440 frames.
        let centred = |heights: f64, y: f64, tall: f64| {
            let half = heights * f64::from(height) / f64::from(width.max(1));
            [(0.5 - half).max(0.0), y, (2.0 * half).min(1.0), tall]
        };
        saved.unwrap_or_else(|| match name {
            "portraits" => centred(0.4, 0.0, 0.05),
            // The hero's name, portrait, abilities and inventory: wider for a hero with more abilities.
            "panel" => centred(0.45, 0.84, 0.16),
            _ => [0.0, 0.0, 1.0, 1.0],
        })
    }
}

/// A part of the screen, in pixels.
#[derive(Clone, Copy, PartialEq, Debug)]
struct Area {
    x: i32,
    y: i32,
    width: i32,
    height: i32,
}

impl Area {
    /// The zone inside this area, never outside it and never empty.
    fn cut(self, zone: Zone) -> Area {
        let part = |share: f64, of: i32| (share.clamp(0.0, 1.0) * f64::from(of)).round() as i32;
        let x = part(zone[0], self.width).min(self.width - 1);
        let y = part(zone[1], self.height).min(self.height - 1);
        Area {
            x: self.x + x,
            y: self.y + y,
            width: part(zone[2], self.width).clamp(1, self.width - x),
            height: part(zone[3], self.height).clamp(1, self.height - y),
        }
    }

    fn holds(self, x: i32, y: i32) -> bool {
        (self.x..self.x + self.width).contains(&x) && (self.y..self.y + self.height).contains(&y)
    }
}

/// Which hero portrait was clicked, counted from the clock: the same one isn't sent twice in a row.
fn column(x: i32, width: i32, height: i32) -> i32 {
    ((f64::from(x) - f64::from(width) / 2.0) / (f64::from(height) * 0.058)).round() as i32
}

/// Whether that column of the top bar is a hero: the clock takes the middle.
fn portrait(column: i32) -> bool {
    column.abs() >= 2
}

/// The pixels (four bytes each) of a part of a picture `width` pixels wide.
fn crop(pixels: &[u8], width: i32, part: Area) -> Vec<u8> {
    let row = width as usize * 4;
    let (from, take) = (part.x as usize * 4, part.width as usize * 4);
    pixels
        .chunks_exact(row)
        .skip(part.y as usize)
        .take(part.height as usize)
        .flat_map(|line| &line[from..from + take])
        .copied()
        .collect()
}

/// A small grey copy of the middle of a hero panel: enough to tell whose it is. The sides and the top are left
/// out, the game shows through there.
fn glance(pixels: &[u8], width: i32, height: i32) -> Vec<u8> {
    const COLUMNS: usize = 48;
    const ROWS: usize = 8;
    let (width, height) = (width as usize, height as usize);
    let (left, right, top) = (width / 10, width - width / 10, height / 5);
    let mut cells = Vec::with_capacity(COLUMNS * ROWS);
    for row in 0..ROWS {
        for column in 0..COLUMNS {
            let span = |from: usize, to: usize, n: usize, of: usize| {
                let start = from + (to - from) * n / of;
                start..(from + (to - from) * (n + 1) / of).max(start + 1).min(to)
            };
            let (mut sum, mut count) = (0u64, 0u64);
            for y in span(top, height, row, ROWS) {
                for x in span(left, right, column, COLUMNS) {
                    let Some([blue, green, red, _]) = pixels.get((y * width + x) * 4..(y * width + x) * 4 + 4) else {
                        continue;
                    };
                    sum += (u64::from(*red) * 299 + u64::from(*green) * 587 + u64::from(*blue) * 114) / 1000;
                    count += 1;
                }
            }
            cells.push((sum / count.max(1)) as u8);
        }
    }
    cells
}

/// Whether two glances show the same hero. Measured on real panels: the same one differs in at most 11% of the
/// cells (its portrait moves), two heroes in 26% or more.
fn alike(one: &[u8], other: &[u8]) -> bool {
    let differ = one.iter().zip(other).filter(|(a, b)| a.abs_diff(**b) > 8).count();
    one.len() == other.len() && differ * 100 < one.len() * 18
}

/// A sound as the bytes of a .wav file: soft notes, one after the other.
fn tone(notes: &[(f64, u32)]) -> Vec<u8> {
    const RATE: u32 = 22050;
    let mut samples = Vec::new();
    for &(pitch, millis) in notes {
        let count = RATE * millis / 1000;
        for n in 0..count {
            // Faded in and out, or it clicks.
            let edge = f64::from(n.min(count - n)) / f64::from(RATE / 200);
            let wave = (f64::from(n) * pitch * std::f64::consts::TAU / f64::from(RATE)).sin();
            samples.extend_from_slice(&((wave * edge.min(1.0) * 5000.0) as i16).to_le_bytes());
        }
    }
    let size = samples.len() as u32;
    let mut file = b"RIFF".to_vec();
    file.extend_from_slice(&(36 + size).to_le_bytes());
    file.extend_from_slice(b"WAVEfmt ");
    for part in [16u32.to_le_bytes(), [1, 0, 1, 0], RATE.to_le_bytes(), (RATE * 2).to_le_bytes(), [2, 0, 16, 0]] {
        file.extend_from_slice(&part);
    }
    file.extend_from_slice(b"data");
    file.extend_from_slice(&size.to_le_bytes());
    file.extend_from_slice(&samples);
    file
}

/// How much of the text fits in `most` bytes without cutting a line in half.
fn lines_within(text: &str, most: usize) -> usize {
    if text.len() <= most {
        return text.len();
    }
    text.as_bytes()[..most].iter().rposition(|&byte| byte == b'\n').map_or(0, |at| at + 1)
}

fn main() {
    #[cfg(windows)]
    app::run();
}

#[cfg(test)]
mod tests {
    use super::*;

    fn with_settings(text: &str) -> Vec<u8> {
        let mut file = b"MZ the program itself".to_vec();
        file.extend_from_slice(text.as_bytes());
        file.extend_from_slice(&(text.len() as u32).to_le_bytes());
        file.extend_from_slice(MARK);
        file
    }

    #[test]
    fn reads_the_appended_settings() {
        let found = settings(&with_settings("url=http://10.0.0.1:8765\ntoken=abc\n")).unwrap();
        assert_eq!(found["url"], "http://10.0.0.1:8765");
        assert_eq!(found["token"], "abc");
        assert!(settings(b"MZ the program itself").is_none());
        assert!(settings(b"\xff\xff\xff\xffDOTACOACH1").is_none());
    }

    #[test]
    fn only_a_signed_download_is_taken() {
        let signature = "f7bc83f430538424b13298e6aa6fb143ef4d59a14946175997479dbc2d1a3cd8";
        let program = b"The quick brown fox jumps over the lazy dog";
        assert!(signed("key", program, signature));
        assert!(!signed("key", b"something else", signature));
        assert!(!signed("another key", program, signature));
        assert!(!signed("key", program, ""));
    }

    #[test]
    fn a_typed_address_gets_a_scheme() {
        assert_eq!(address(" 192.168.0.5:8765/ "), "http://192.168.0.5:8765");
        assert_eq!(address("https://coach.example"), "https://coach.example");
        assert_eq!(address(""), "");
    }

    #[test]
    fn the_game_is_told_where_the_coach_is() {
        let file = gsi_cfg("http://10.0.0.1:8765", "abc");
        assert!(file.contains("\"http://10.0.0.1:8765/gsi\"") && file.contains("\"token\" \"abc\""));
    }

    #[test]
    fn steam_libraries_are_found() {
        let folders = "\"libraryfolders\"\n{\n\t\"0\"\n\t{\n\t\t\"path\"\t\t\"D:\\\\Games\\\\Steam\"\n\t}\n}\n";
        assert_eq!(libraries(folders), vec![r"D:\Games\Steam"]);
    }

    /// A localconfig.vdf with the given lines inside Dota's block, and a look-alike block elsewhere.
    fn local_config(dota: &str) -> String {
        let text = format!(
            "\"UserLocalConfigStore\"\n{{\n\t\"apps\"\n\t{{\n\t\t\"570\"\n\t\t{{\n\t\t}}\n\t}}\n\
             \t\"Software\"\n\t{{\n\t\t\"Valve\"\n\t\t{{\n\t\t\t\"Steam\"\n\t\t\t{{\n\t\t\t\t\"Apps\"\n\t\t\t\t{{\n\
             \t\t\t\t\t\"730\"\n\t\t\t\t\t{{\n\t\t\t\t\t\t\"LaunchOptions\"\t\t\"-novid\"\n\t\t\t\t\t}}\n\
             \t\t\t\t\t\"570\"\n\t\t\t\t\t{{\n{dota}\t\t\t\t\t}}\n\t\t\t\t}}\n\t\t\t}}\n\t\t}}\n\t}}\n}}\n"
        );
        text.replace('\n', "\r\n")
    }

    #[test]
    fn the_launch_option_is_added_once_and_to_dota_only() {
        let line = |value: &str| format!("\t\t\t\t\t\t\"LaunchOptions\"\t\t\"{value}\"\n");
        let empty = local_config("");
        assert_eq!(launch_option(&empty), Launch::Add(local_config(&line("-gamestateintegration"))));
        let own = local_config(&line(r#"-novid +exec \"my cfg\""#));
        let added = local_config(&line(r#"-novid +exec \"my cfg\" -gamestateintegration"#));
        assert_eq!(launch_option(&own), Launch::Add(added.clone()));
        assert_eq!(launch_option(&added), Launch::There);
        assert_eq!(launch_option(&local_config(&line(""))), Launch::Add(local_config(&line("-gamestateintegration"))));
        assert_eq!(launch_option("\"UserLocalConfigStore\"\n{\n}\n"), Launch::NoDota);
    }

    #[test]
    fn only_the_signed_in_account_is_looked_at() {
        let file = |account: &str| Path::new("Steam/userdata").join(account).join("config/localconfig.vdf");
        assert!(signed_in(&file("123"), 123));
        assert!(!signed_in(&file("1234"), 123));
        assert!(signed_in(&file("1234"), 0));
    }

    #[test]
    fn zones_follow_the_game_window() {
        let game = Area { x: 100, y: 50, width: 1920, height: 1080 };
        let config = Config::default();
        let portraits = game.cut(config.zone("portraits", 1920, 1080));
        assert_eq!(portraits, Area { x: 628, y: 50, width: 864, height: 54 });
        assert!(portraits.holds(1060, 60) && !portraits.holds(1060, 500) && !portraits.holds(200, 60));
        assert_eq!(game.cut(config.zone("panel", 1920, 1080)), Area { x: 574, y: 957, width: 972, height: 173 });
        // Where a real 2560x1440 game was clicked and where its hero panel was.
        let real = Area { x: 0, y: 0, width: 2560, height: 1440 };
        let portraits = real.cut(config.zone("portraits", 2560, 1440));
        assert!(portraits.holds(854, 25) && portraits.holds(1790, 43));
        let panel = real.cut(config.zone("panel", 2560, 1440));
        assert!(panel.holds(700, 1223) && panel.holds(1856, 1439));
        assert_eq!(game.cut(config.zone("table", 1920, 1080)), game);
        // A rectangle drawn past the edge stays on the screen.
        assert_eq!(game.cut([0.9, 0.9, 0.5, 0.5]), Area { x: 1828, y: 1022, width: 192, height: 108 });
        assert_eq!(column(960 - 130, 1920, 1080), -2);
        // Real clicks at 2560x1440: the clock, then the first and the last portraits.
        assert!(!portrait(column(1252, 2560, 1440)) && !portrait(column(1344, 2560, 1440)));
        for x in [854, 1096, 1445, 1796] {
            assert!(portrait(column(x, 2560, 1440)), "{x}");
        }
    }

    #[test]
    fn crops_rows_and_columns() {
        let picture: Vec<u8> = (0..3 * 2 * 4).collect();
        let part = Area { x: 1, y: 1, width: 2, height: 1 };
        assert_eq!(crop(&picture, 3, part), (16..24).collect::<Vec<u8>>());
    }

    #[test]
    fn the_new_program_takes_the_place_of_the_old() {
        let folder = std::env::temp_dir().join(format!("dotacoach-test-{}", std::process::id()));
        fs::create_dir_all(&folder).unwrap();
        let exe = folder.join("DotaCoach (1).exe");
        fs::write(&exe, "first").unwrap();
        replace(&exe, b"second").unwrap();
        replace(&exe, b"third").unwrap();
        assert_eq!(fs::read(&exe).unwrap(), b"third");
        assert_eq!(fs::read(old(&exe)).unwrap(), b"second");
        assert_eq!(fs::read_dir(&folder).unwrap().count(), 2);
        assert!(replace(&folder.join("missing.exe"), b"x").is_err());
        assert_eq!(fs::read_dir(&folder).unwrap().count(), 2, "a failed update leaves nothing behind");
        fs::remove_dir_all(&folder).unwrap();
    }

    /// A panel 200x100: a flat picture with a block of another shade where its "abilities" are.
    fn panel(block: usize) -> Vec<u8> {
        (0..200 * 100)
            .flat_map(|n| {
                let (x, y) = (n % 200, n / 200);
                let shade = if y >= 40 && (block..block + 60).contains(&x) { 200 } else { 40 };
                [shade, shade, shade, 255]
            })
            .collect()
    }

    #[test]
    fn a_panel_is_told_from_another() {
        let first = glance(&panel(40), 200, 100);
        assert!(alike(&first, &glance(&panel(40), 200, 100)));
        assert!(alike(&first, &glance(&panel(42), 200, 100)), "a small change is the same hero");
        assert!(!alike(&first, &glance(&panel(110), 200, 100)));
        assert_eq!(first.len(), 384);
        // A rectangle drawn tiny by mistake must not fall over.
        assert_eq!(glance(&[0; 4 * 3 * 2], 3, 2).len(), 384);
    }

    #[test]
    fn tones_are_wav_files() {
        let sound = tone(&[(1000.0, 100), (500.0, 100)]);
        assert_eq!(&sound[..4], b"RIFF");
        assert_eq!(sound.len(), 44 + 2 * 2 * 2205);
        assert_eq!(u32::from_le_bytes(sound[40..44].try_into().unwrap()) as usize, sound.len() - 44);
    }

    #[test]
    fn log_batches_end_on_a_line() {
        assert_eq!(lines_within("раз\nдва\n", 100), 14);
        assert_eq!(lines_within("раз\nдва\n", 10), 7);
        assert_eq!(lines_within("раз\nдва\n", 3), 0);
    }

    #[test]
    fn old_settings_files_still_load() {
        let config: Config = serde_json::from_str(r#"{"hotkey":"alt+KeyK"}"#).unwrap();
        assert_eq!(config, Config { hotkey: "alt+KeyK".into(), ..Config::default() });
    }
}
