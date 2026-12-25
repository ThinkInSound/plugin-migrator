//! macOS: bundle loading, run loop, and Objective-C patches that keep plug-in windows out of sight.
use crate::{record_dialog, Tuid, P, R};
use std::ffi::{c_char, CStr};
use std::ptr::null_mut;

pub const NO_INTERFACE: R = -1;

#[link(name = "CoreFoundation", kind = "framework")]
extern "C" {
    static kCFRunLoopDefaultMode: P;
    fn CFRunLoopRunInMode(mode: P, seconds: f64, return_after_source: u8) -> i32;
    fn CFURLCreateFromFileSystemRepresentation(a: P, path: *const u8, len: isize, is_dir: u8) -> P;
    fn CFBundleCreate(a: P, url: P) -> P;
    fn CFBundleLoadExecutableAndReturnError(b: P, err: *mut P) -> u8;
    fn CFBundleGetFunctionPointerForName(b: P, name: P) -> P;
    fn CFStringCreateWithCString(a: P, s: *const c_char, enc: u32) -> P;
    fn CFStringGetCString(s: P, b: *mut c_char, n: isize, enc: u32) -> u8;
    fn CFErrorCopyDescription(e: P) -> P;
}
#[link(name = "AppKit", kind = "framework")]
extern "C" {
    fn NSApplicationLoad() -> i8;
}
#[link(name = "objc")]
extern "C" {
    fn objc_getClass(name: *const c_char) -> P;
    fn sel_registerName(name: *const c_char) -> P;
    fn objc_msgSend();
    fn class_getInstanceMethod(class: P, sel: P) -> P;
    fn class_replaceMethod(class: P, sel: P, imp: P, types: *const c_char) -> P;
    fn method_getTypeEncoding(m: P) -> *const c_char;
    fn objc_autoreleasePoolPush() -> P;
    fn objc_autoreleasePoolPop(pool: P);
}
extern "C" {
    fn _exit(code: i32) -> !;
}
const UTF8: u32 = 0x08000100;

/// Class IDs are stored in the order they are printed; only Windows uses the COM layout.
pub const fn com(b: Tuid) -> Tuid {
    b
}

unsafe fn send(o: P, sel: &CStr) -> P {
    let f: unsafe extern "C" fn(P, P) -> P = std::mem::transmute(objc_msgSend as *const ());
    f(o, sel_registerName(sel.as_ptr()))
}
unsafe fn string(s: P) -> String {
    let mut b = vec![0 as c_char; 4096];
    if s.is_null() || CFStringGetCString(s, b.as_mut_ptr(), b.len() as isize, UTF8) == 0 {
        return String::new();
    }
    CStr::from_ptr(b.as_ptr()).to_string_lossy().into_owned()
}

// Replacements for the methods that show something. An answered alert gets its first (default) button.
const FIRST_BUTTON: isize = 1000;
const MODAL_ABORT: isize = -1001;

unsafe fn record_alert(alert: P) {
    let text = format!("{} {}", string(send(alert, c"messageText")), string(send(alert, c"informativeText")));
    record_dialog(text.trim().to_string());
}
unsafe extern "C" fn alert_run(this: P, _: P) -> isize {
    record_alert(this);
    FIRST_BUTTON
}
unsafe extern "C" fn alert_sheet(this: P, _: P, _window: P, done: P) {
    record_alert(this);
    if !done.is_null() {
        // Block layout: isa, flags + reserved, invoke.
        let invoke: unsafe extern "C" fn(P, isize) = std::mem::transmute(*(done as *const P).add(2));
        invoke(done, FIRST_BUTTON);
    }
}
unsafe extern "C" fn run_modal(_: P, _: P, window: P) -> isize {
    record_dialog(string(send(window, c"title")));
    MODAL_ABORT
}
unsafe extern "C" fn nothing() {}

unsafe fn replace(class: &CStr, sel: &CStr, imp: P) {
    let (class, sel) = (objc_getClass(class.as_ptr()), sel_registerName(sel.as_ptr()));
    let method = class_getInstanceMethod(class, sel);
    if !method.is_null() {
        class_replaceMethod(class, sel, imp, method_getTypeEncoding(method));
    }
}

pub unsafe fn prepare() {
    objc_autoreleasePoolPush(); // never popped: the process handles one request and dies
    NSApplicationLoad();
    let app = send(objc_getClass(c"NSApplication".as_ptr()), c"sharedApplication");
    let policy: unsafe extern "C" fn(P, P, isize) -> i8 = std::mem::transmute(objc_msgSend as *const ());
    policy(app, sel_registerName(c"setActivationPolicy:".as_ptr()), 2); // Prohibited: no Dock icon, no focus
    replace(c"NSAlert", c"runModal", alert_run as P);
    replace(c"NSAlert", c"beginSheetModalForWindow:completionHandler:", alert_sheet as P);
    replace(c"NSApplication", c"runModalForWindow:", run_modal as P);
    for sel in [c"orderWindow:relativeTo:", c"orderFront:", c"orderFrontRegardless", c"makeKeyAndOrderFront:"] {
        replace(c"NSWindow", sel, nothing as P);
    }
}

/// Load the bundle and return the address of its GetPluginFactory.
pub unsafe fn load(path: &str) -> Result<P, String> {
    let url = CFURLCreateFromFileSystemRepresentation(null_mut(), path.as_ptr(), path.len() as isize, 1);
    let bundle = if url.is_null() { null_mut() } else { CFBundleCreate(null_mut(), url) };
    if bundle.is_null() {
        return Err("not a plug-in bundle".into());
    }
    let mut err = null_mut();
    if CFBundleLoadExecutableAndReturnError(bundle, &mut err) == 0 {
        let why = if err.is_null() { String::new() } else { string(CFErrorCopyDescription(err)) };
        return Err(format!("could not load the plug-in binary ({why})"));
    }
    let symbol = |name: &CStr| {
        CFBundleGetFunctionPointerForName(bundle, CFStringCreateWithCString(null_mut(), name.as_ptr(), UTF8))
    };
    let entry = symbol(c"bundleEntry");
    if !entry.is_null() {
        let f: extern "C" fn(P) -> bool = std::mem::transmute(entry);
        if !f(bundle) {
            return Err("the plug-in refused to start".into());
        }
    }
    let get = symbol(c"GetPluginFactory");
    if get.is_null() { Err("not a VST3: no GetPluginFactory".into()) } else { Ok(get) }
}

pub unsafe fn pump(ms: u64) {
    let end = std::time::Instant::now() + std::time::Duration::from_millis(ms);
    while std::time::Instant::now() < end {
        let pool = objc_autoreleasePoolPush();
        CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.005, 0);
        objc_autoreleasePoolPop(pool);
        std::thread::sleep(std::time::Duration::from_millis(1)); // returns at once if the loop is empty
    }
}

pub unsafe fn quit(code: u32) {
    _exit(code as i32)
}
