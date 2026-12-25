//! Windows: DLL loading, message pump and the hidden desktop that keeps plug-in windows out of sight.
use crate::{record_dialog, text16, Tuid, P, R};
use std::ffi::c_char;
use std::ptr::null_mut;

pub const NO_INTERFACE: R = 0x80004002u32 as i32;

#[link(name = "kernel32")]
extern "system" {
    fn LoadLibraryExW(name: *const u16, file: P, flags: u32) -> P;
    fn GetProcAddress(m: P, name: *const c_char) -> P;
    fn GetLastError() -> u32;
    fn GetCurrentProcess() -> P;
    fn TerminateProcess(p: P, code: u32) -> i32;
    fn SetErrorMode(m: u32) -> u32;
}
#[link(name = "user32")]
extern "system" {
    fn PeekMessageW(m: *mut [u64; 8], w: P, a: u32, b: u32, r: u32) -> i32;
    fn TranslateMessage(m: *const [u64; 8]) -> i32;
    fn DispatchMessageW(m: *const [u64; 8]) -> isize;
    fn CreateDesktopW(name: *const u16, dev: P, mode: P, flags: u32, access: u32, sec: P) -> P;
    fn SetThreadDesktop(d: P) -> i32;
    fn EnumDesktopWindows(d: P, f: unsafe extern "system" fn(P, isize) -> i32, l: isize) -> i32;
    fn EnumChildWindows(w: P, f: unsafe extern "system" fn(P, isize) -> i32, l: isize) -> i32;
    fn GetWindowThreadProcessId(w: P, pid: *mut u32) -> u32;
    fn GetClassNameW(w: P, b: *mut u16, n: i32) -> i32;
    fn GetWindowTextW(w: P, b: *mut u16, n: i32) -> i32;
    fn PostMessageW(w: P, m: u32, a: usize, b: isize) -> i32;
}
unsafe extern "system" fn child_text(w: P, l: isize) -> i32 {
    let mut b = [0u16; 256];
    GetWindowTextW(w, b.as_mut_ptr(), 256);
    let t = text16(&b);
    if t.len() > 4 {
        let out = &mut *(l as *mut String);
        out.push(' ');
        out.push_str(&t);
    }
    1
}
unsafe extern "system" fn close_dialog(w: P, _: isize) -> i32 {
    let (mut pid, mut b) = (0, [0u16; 256]);
    GetWindowThreadProcessId(w, &mut pid);
    GetClassNameW(w, b.as_mut_ptr(), 256);
    if pid == std::process::id() && text16(&b) == "#32770" {
        GetWindowTextW(w, b.as_mut_ptr(), 256);
        let mut t = text16(&b);
        EnumChildWindows(w, child_text, &mut t as *mut String as isize);
        record_dialog(t);
        PostMessageW(w, 0x10, 0, 0); // WM_CLOSE
        PostMessageW(w, 0x111, 1, 0); // OK, for boxes that ignore WM_CLOSE
    }
    1
}
/// Plug-ins run on an invisible desktop; message boxes there, or on the user's
/// desktop if a plug-in thread puts them there, are recorded and closed.
unsafe fn isolate() {
    let name: Vec<u16> = format!("vst3probe{}\0", std::process::id()).encode_utf16().collect();
    let desk = CreateDesktopW(name.as_ptr(), null_mut(), null_mut(), 0, 0x10000000, null_mut());
    if !desk.is_null() {
        SetThreadDesktop(desk);
    }
    let desk = desk as usize;
    std::thread::spawn(move || loop {
        if desk != 0 {
            EnumDesktopWindows(desk as P, close_dialog, 0);
        }
        EnumDesktopWindows(null_mut(), close_dialog, 0);
        std::thread::sleep(std::time::Duration::from_millis(15));
    });
}
#[link(name = "ole32")]
extern "system" {
    fn OleInitialize(r: P) -> i32;
}

/// Canonical (printed) byte order -> in-memory order. VST3 uses COM layout on Windows.
pub const fn com(b: Tuid) -> Tuid {
    [b[3], b[2], b[1], b[0], b[5], b[4], b[7], b[6], b[8], b[9], b[10], b[11], b[12], b[13], b[14], b[15]]
}
pub unsafe fn pump(ms: u64) {
    let end = std::time::Instant::now() + std::time::Duration::from_millis(ms);
    while std::time::Instant::now() < end {
        let mut m = [0u64; 8];
        while PeekMessageW(&mut m, null_mut(), 0, 0, 1) != 0 {
            TranslateMessage(&m);
            DispatchMessageW(&m);
        }
        std::thread::sleep(std::time::Duration::from_millis(5));
    }
}

pub unsafe fn prepare() {
    SetErrorMode(0x8003);
    isolate();
    OleInitialize(null_mut());
}
/// Load the plug-in and return the address of its GetPluginFactory.
pub unsafe fn load(path: &str) -> Result<P, String> {
    let wide: Vec<u16> = path.encode_utf16().chain([0]).collect();
    let module = LoadLibraryExW(wide.as_ptr(), null_mut(), 8);
    if module.is_null() {
        return Err(format!("could not load the plug-in binary (Windows error {})", GetLastError()));
    }
    let init = GetProcAddress(module, c"InitDll".as_ptr());
    if !init.is_null() {
        let f: extern "system" fn() -> bool = std::mem::transmute(init);
        f();
    }
    let get = GetProcAddress(module, c"GetPluginFactory".as_ptr());
    if get.is_null() { Err("not a VST3: no GetPluginFactory".into()) } else { Ok(get) }
}
pub unsafe fn quit(code: u32) {
    TerminateProcess(GetCurrentProcess(), code);
}
