//! Minimal out-of-process VST3 host.
//!
//!   vst3probe <plug-in> <outdir> classes
//!   vst3probe <plug-in> <outdir> load <CID hex> [state file [controller state file]]
//!
//! <plug-in> is the DLL on Windows and the .vst3 bundle on macOS.
//! Writes <outdir>/result.json, and for `load` the plug-in's own state as
//! processor.bin / controller.bin. Files are used because plug-ins print to stdout.
//! Host objects are deliberately leaked: the process handles one request and dies.
#![allow(non_snake_case, unknown_lints, function_casts_as_integer)]
use std::collections::HashMap;
use std::ffi::{c_char, c_void, CStr};
use std::fmt::Write as _;
use std::ptr::null_mut;

type P = *mut c_void;
type R = i32;
type Tuid = [u8; 16];
const OK: R = 0;
const FAIL: R = 1;

#[cfg(windows)]
#[path = "windows.rs"]
mod platform;
#[cfg(target_os = "macos")]
#[path = "macos.rs"]
mod platform;
use platform::{com, load, prepare, pump, quit, NO_INTERFACE};

/// Text of every message box a plug-in raised.
static DIALOGS: std::sync::Mutex<Vec<String>> = std::sync::Mutex::new(Vec::new());
fn record_dialog(text: String) {
    let mut seen = DIALOGS.lock().unwrap();
    if !seen.contains(&text) {
        seen.push(text);
    }
}

const fn iid(a: u32, b: u32, c: u32, d: u32) -> Tuid {
    let (a, b, c, d) = (a.to_be_bytes(), b.to_be_bytes(), c.to_be_bytes(), d.to_be_bytes());
    com([a[0], a[1], a[2], a[3], b[0], b[1], b[2], b[3], c[0], c[1], c[2], c[3], d[0], d[1], d[2], d[3]])
}
const FUNKNOWN: Tuid = iid(0, 0, 0xC0000000, 0x46);
const FACTORY2: Tuid = iid(0x0007B650, 0xF24B4C0B, 0xA464EDB9, 0xF00B2ABB);
const FACTORY3: Tuid = iid(0x4555A2AB, 0xC1234E57, 0x9B122910, 0x36878931);
const COMPONENT: Tuid = iid(0xE831FF31, 0xF2D54301, 0x928EBBEE, 0x25697802);
const CONTROLLER: Tuid = iid(0xDCD7BBE3, 0x7742448D, 0xA874AACC, 0x979C759E);
const CONNECTION: Tuid = iid(0x70A4156F, 0x6E6E4026, 0x989148BF, 0xAA60D8D1);
const COMPATIBILITY: Tuid = iid(0x4AFD4B6A, 0x35D7C240, 0xA5C31414, 0xFB7D15E6);
const HOSTAPP: Tuid = iid(0x58E595CC, 0xDB2D4969, 0x8B6AAF8C, 0x36A664E5);
const MESSAGE: Tuid = iid(0x936F033B, 0xC6C047DB, 0xBB0882F8, 0x13C1E613);
const ATTRS: Tuid = iid(0x1E5F0AEB, 0xCC7F4533, 0xA2544011, 0x38AD5EE4);
const HANDLER: Tuid = iid(0x93A0BEA3, 0x0BD045DB, 0x8E890B0C, 0xC1E46AC6);
const STREAM: Tuid = iid(0xC3BF6EA2, 0x30994752, 0x9B6BF990, 0x1EE33E9B);

/// Call slot `$i` of a COM-style object's vtable.
macro_rules! vcall {
    ($o:expr, $i:expr, fn($($t:ty),*) -> $r:ty $(, $a:expr)*) => {{
        let o: P = $o;
        let f: unsafe extern "system" fn(P $(, $t)*) -> $r =
            std::mem::transmute(*(*(o as *const *const usize)).add($i));
        f(o $(, $a)*)
    }};
}

// ---------------------------------------------------------------- host objects
#[repr(C)]
struct Obj<T> {
    vtbl: *const usize,
    iid: Tuid,
    data: T,
}
unsafe extern "system" fn query(this: P, want: *const Tuid, out: *mut P) -> R {
    // `iid` sits right after the vtable pointer whatever T is.
    let own = *((this as *const u8).add(8) as *const Tuid);
    if *want == own || *want == FUNKNOWN {
        *out = this;
        OK
    } else {
        *out = null_mut();
        NO_INTERFACE
    }
}
unsafe extern "system" fn refcount(_: P) -> u32 {
    1
}
fn make<T>(id: Tuid, methods: &[usize], data: T) -> P {
    let mut v = vec![query as usize, refcount as usize, refcount as usize];
    v.extend_from_slice(methods);
    let vtbl = Box::leak(v.into_boxed_slice()).as_ptr();
    Box::into_raw(Box::new(Obj { vtbl, iid: id, data })) as P
}
unsafe fn data<'a, T>(this: P) -> &'a mut T {
    &mut (*(this as *mut Obj<T>)).data
}

#[derive(Default)]
struct Mem {
    buf: Vec<u8>,
    pos: usize,
}
unsafe extern "system" fn s_read(t: P, b: *mut u8, n: i32, done: *mut i32) -> R {
    let m = data::<Mem>(t);
    let k = (n.max(0) as usize).min(m.buf.len().saturating_sub(m.pos));
    std::ptr::copy_nonoverlapping(m.buf.as_ptr().add(m.pos.min(m.buf.len())), b, k);
    m.pos += k;
    if !done.is_null() {
        *done = k as i32;
    }
    OK
}
unsafe extern "system" fn s_write(t: P, b: *const u8, n: i32, done: *mut i32) -> R {
    let m = data::<Mem>(t);
    let k = n.max(0) as usize;
    if m.buf.len() < m.pos + k {
        m.buf.resize(m.pos + k, 0);
    }
    std::ptr::copy_nonoverlapping(b, m.buf.as_mut_ptr().add(m.pos), k);
    m.pos += k;
    if !done.is_null() {
        *done = n;
    }
    OK
}
unsafe extern "system" fn s_seek(t: P, off: i64, mode: i32, res: *mut i64) -> R {
    let m = data::<Mem>(t);
    let base = match mode {
        0 => 0,
        1 => m.pos as i64,
        _ => m.buf.len() as i64,
    };
    m.pos = (base + off).clamp(0, m.buf.len() as i64) as usize;
    if !res.is_null() {
        *res = m.pos as i64;
    }
    OK
}
unsafe extern "system" fn s_tell(t: P, res: *mut i64) -> R {
    *res = data::<Mem>(t).pos as i64;
    OK
}
fn stream(buf: Vec<u8>) -> P {
    make(STREAM, &[s_read as usize, s_write as usize, s_seek as usize, s_tell as usize], Mem { buf, pos: 0 })
}

enum Val {
    Int(i64),
    Float(f64),
    Str(Vec<u16>),
    Bin(Vec<u8>),
}
type Map = HashMap<Vec<u8>, Val>;
unsafe fn key(k: *const c_char) -> Vec<u8> {
    CStr::from_ptr(k).to_bytes().to_vec()
}
unsafe extern "system" fn a_set_int(t: P, k: *const c_char, v: i64) -> R {
    data::<Map>(t).insert(key(k), Val::Int(v));
    OK
}
unsafe extern "system" fn a_get_int(t: P, k: *const c_char, v: *mut i64) -> R {
    if let Some(Val::Int(x)) = data::<Map>(t).get(&key(k)) {
        *v = *x;
        return OK;
    }
    FAIL
}
unsafe extern "system" fn a_set_float(t: P, k: *const c_char, v: f64) -> R {
    data::<Map>(t).insert(key(k), Val::Float(v));
    OK
}
unsafe extern "system" fn a_get_float(t: P, k: *const c_char, v: *mut f64) -> R {
    if let Some(Val::Float(x)) = data::<Map>(t).get(&key(k)) {
        *v = *x;
        return OK;
    }
    FAIL
}
unsafe extern "system" fn a_set_str(t: P, k: *const c_char, v: *const u16) -> R {
    let mut s = vec![];
    let mut p = v;
    while *p != 0 {
        s.push(*p);
        p = p.add(1);
    }
    s.push(0);
    data::<Map>(t).insert(key(k), Val::Str(s));
    OK
}
unsafe extern "system" fn a_get_str(t: P, k: *const c_char, v: *mut u16, bytes: u32) -> R {
    if let Some(Val::Str(s)) = data::<Map>(t).get(&key(k)) {
        let n = s.len().min(bytes as usize / 2);
        if n > 0 {
            std::ptr::copy_nonoverlapping(s.as_ptr(), v, n);
            *v.add(n - 1) = 0;
        }
        return OK;
    }
    FAIL
}
unsafe extern "system" fn a_set_bin(t: P, k: *const c_char, v: *const u8, n: u32) -> R {
    let bytes = if n == 0 { vec![] } else { std::slice::from_raw_parts(v, n as usize).to_vec() };
    data::<Map>(t).insert(key(k), Val::Bin(bytes));
    OK
}
unsafe extern "system" fn a_get_bin(t: P, k: *const c_char, v: *mut *const u8, n: *mut u32) -> R {
    if let Some(Val::Bin(b)) = data::<Map>(t).get(&key(k)) {
        *v = b.as_ptr();
        *n = b.len() as u32;
        return OK;
    }
    FAIL
}
fn attributes() -> P {
    make(
        ATTRS,
        &[a_set_int as usize, a_get_int as usize, a_set_float as usize, a_get_float as usize,
          a_set_str as usize, a_get_str as usize, a_set_bin as usize, a_get_bin as usize],
        Map::new(),
    )
}

struct Msg {
    id: Vec<u8>,
    attrs: P,
}
unsafe extern "system" fn m_get_id(t: P) -> *const u8 {
    data::<Msg>(t).id.as_ptr()
}
unsafe extern "system" fn m_set_id(t: P, id: *const c_char) {
    let mut k = if id.is_null() { vec![] } else { key(id) };
    k.push(0);
    data::<Msg>(t).id = k;
}
unsafe extern "system" fn m_attrs(t: P) -> P {
    data::<Msg>(t).attrs
}

unsafe extern "system" fn h_name(_: P, out: *mut u16) -> R {
    for (i, c) in "PluginMigrator\0".encode_utf16().enumerate() {
        *out.add(i) = c;
    }
    OK
}
unsafe extern "system" fn h_create(_: P, _cid: *const Tuid, id: *const Tuid, out: *mut P) -> R {
    if *id == MESSAGE {
        let msg = Msg { id: vec![0], attrs: attributes() };
        *out = make(MESSAGE, &[m_get_id as usize, m_set_id as usize, m_attrs as usize], msg);
        OK
    } else if *id == ATTRS {
        *out = attributes();
        OK
    } else {
        *out = null_mut();
        NO_INTERFACE
    }
}
unsafe extern "system" fn c_edit(_: P, _id: u32) -> R {
    OK
}
unsafe extern "system" fn c_perform(_: P, _id: u32, _v: f64) -> R {
    OK
}
unsafe extern "system" fn c_restart(_: P, _f: i32) -> R {
    OK
}

// ---------------------------------------------------------------- helpers
unsafe fn cast(o: P, id: &Tuid) -> Option<P> {
    let mut out = null_mut();
    let r = vcall!(o, 0, fn(*const Tuid, *mut P) -> R, id, &mut out);
    (r == OK && !out.is_null()).then_some(out)
}
unsafe fn create(factory: P, cid: &Tuid, id: &Tuid) -> Option<P> {
    let mut out = null_mut();
    let r = vcall!(factory, 6, fn(*const Tuid, *const Tuid, *mut P) -> R, cid, id, &mut out);
    (r == OK && !out.is_null()).then_some(out)
}
unsafe fn state_of(comp: P) -> Vec<u8> {
    let s = stream(vec![]);
    vcall!(comp, 13, fn(P) -> R, s);
    std::mem::take(&mut data::<Mem>(s).buf)
}
/// Some plug-ins (Massive XL) accept a patch at once but apply it a second or more later.
/// Wait until the saved state has moved away from `before` and then stood still.
unsafe fn settle(comp: P, before: &[u8]) {
    let start = std::time::Instant::now();
    let (mut last, mut still) = (state_of(comp), 0);
    while start.elapsed().as_secs() < 5 && (last == before || still < 4) {
        pump(200);
        let now = state_of(comp);
        still = if now == last { still + 1 } else { 0 };
        last = now;
    }
}
fn hex(t: &Tuid) -> String {
    com(*t).iter().map(|b| format!("{b:02X}")).collect() // com() is its own inverse
}
fn quote(s: &str) -> String {
    let mut o = String::from("\"");
    for c in s.chars() {
        match c {
            '"' => o.push_str("\\\""),
            '\\' => o.push_str("\\\\"),
            c if (c as u32) < 0x20 => {
                let _ = write!(o, "\\u{:04x}", c as u32);
            }
            c => o.push(c),
        }
    }
    o.push('"');
    o
}
fn text8(b: &[u8]) -> String {
    let n = b.iter().position(|c| *c == 0).unwrap_or(b.len());
    String::from_utf8_lossy(&b[..n]).into_owned()
}
fn text16(b: &[u16]) -> String {
    let n = b.iter().position(|c| *c == 0).unwrap_or(b.len());
    String::from_utf16_lossy(&b[..n])
}
fn num(v: f64) -> String {
    if v.is_finite() { format!("{v}") } else { "null".into() }
}

#[repr(C)]
struct ClassInfo {
    cid: Tuid,
    cardinality: i32,
    category: [u8; 32],
    name: [u8; 64],
}
#[repr(C)]
struct ClassInfo2 {
    base: ClassInfo,
    flags: u32,
    subcategories: [u8; 128],
    vendor: [u8; 64],
    version: [u8; 64],
    sdk: [u8; 64],
}
#[repr(C)]
struct ParamInfo {
    id: u32,
    title: [u16; 128],
    short: [u16; 128],
    units: [u16; 128],
    steps: i32,
    default: f64,
    unit: i32,
    flags: i32,
}

unsafe fn run(args: &[String]) -> Result<String, String> {
    let (path, outdir, mode) = (&args[1], &args[2], args[3].as_str());
    prepare();
    let get: extern "system" fn() -> P = std::mem::transmute(load(path)?);
    let factory = get();
    if factory.is_null() {
        return Err("plug-in returned no factory".into());
    }
    let host = make(HOSTAPP, &[h_name as usize, h_create as usize], ());
    if let Some(f3) = cast(factory, &FACTORY3) {
        vcall!(f3, 9, fn(P) -> R, host);
    }

    if mode == "classes" {
        let f2 = cast(factory, &FACTORY2);
        let mut classes = vec![];
        let mut compat = String::from("null");
        for i in 0..vcall!(factory, 4, fn() -> i32) {
            let mut c: ClassInfo = std::mem::zeroed();
            if vcall!(factory, 5, fn(i32, *mut ClassInfo) -> R, i, &mut c) != OK {
                continue;
            }
            let category = text8(&c.category);
            if category == "Plugin Compatibility Class" {
                if let Some(o) = create(factory, &c.cid, &COMPATIBILITY) {
                    let s = stream(vec![]);
                    if vcall!(o, 3, fn(P) -> R, s) == OK {
                        compat = quote(&text8(&data::<Mem>(s).buf));
                    }
                }
            }
            let mut c2: ClassInfo2 = std::mem::zeroed();
            let sub = match f2 {
                Some(f) if vcall!(f, 7, fn(i32, *mut ClassInfo2) -> R, i, &mut c2) == OK => quote(&text8(&c2.subcategories)),
                _ => "null".into(),
            };
            classes.push(format!(
                "{{\"cid\":\"{}\",\"category\":{},\"name\":{},\"subcategories\":{}}}",
                hex(&c.cid), quote(&category), quote(&text8(&c.name)), sub
            ));
        }
        return Ok(format!("{{\"classes\":[{}],\"compatibility\":{}}}", classes.join(","), compat));
    }

    let want = args.get(4).ok_or("missing class id")?;
    if want.len() != 32 || !want.is_ascii() {
        return Err("bad class id".into());
    }
    let mut cid = [0u8; 16];
    for (i, b) in cid.iter_mut().enumerate() {
        *b = u8::from_str_radix(&want[i * 2..i * 2 + 2], 16).map_err(|e| e.to_string())?;
    }
    let cid = com(cid);
    let comp = create(factory, &cid, &COMPONENT).ok_or("plug-in refused to create the class")?;
    if vcall!(comp, 3, fn(P) -> R, host) != OK {
        return Err("plug-in failed to initialise".into());
    }
    let ctl = match cast(comp, &CONTROLLER) {
        Some(c) => c,
        None => {
            let mut id: Tuid = [0; 16];
            vcall!(comp, 5, fn(*mut Tuid) -> R, &mut id);
            let c = create(factory, &id, &CONTROLLER).ok_or("plug-in has no edit controller")?;
            if vcall!(c, 3, fn(P) -> R, host) != OK {
                return Err("edit controller failed to initialise".into());
            }
            c
        }
    };
    let handler = make(HANDLER, &[c_edit as usize, c_perform as usize, c_edit as usize, c_restart as usize], ());
    vcall!(ctl, 16, fn(P) -> R, handler);
    if let (Some(a), Some(b)) = (cast(comp, &CONNECTION), cast(ctl, &CONNECTION)) {
        if a != b {
            vcall!(a, 3, fn(P) -> R, b);
            vcall!(b, 3, fn(P) -> R, a);
        }
    }
    pump(100);

    let before = state_of(comp);
    let mut set = OK;
    let bytes = match args.get(5) {
        Some(f) => {
            let b = std::fs::read(f).map_err(|e| e.to_string())?;
            set = vcall!(comp, 12, fn(P) -> R, stream(b.clone()));
            b
        }
        None => before.clone(),
    };
    vcall!(ctl, 5, fn(P) -> R, stream(bytes));
    if let Some(f) = args.get(6) {
        let b = std::fs::read(f).map_err(|e| e.to_string())?;
        vcall!(ctl, 6, fn(P) -> R, stream(b));
    }
    pump(400);
    if args.len() > 5 && set == OK && DIALOGS.lock().unwrap().is_empty() {
        settle(comp, &before);
    } else if args.len() <= 5 {
        pump(1000); // the reference must be complete, or late start-up work looks like a loaded patch
    }

    let mut params = vec![];
    for i in 0..vcall!(ctl, 8, fn() -> i32) {
        let mut p: ParamInfo = std::mem::zeroed();
        if vcall!(ctl, 9, fn(i32, *mut ParamInfo) -> R, i, &mut p) != OK {
            continue;
        }
        let v = vcall!(ctl, 14, fn(u32) -> f64, p.id);
        params.push(format!(
            "{{\"id\":{},\"title\":{},\"value\":{},\"flags\":{}}}",
            p.id, quote(&text16(&p.title)), num(v), p.flags
        ));
    }
    for (o, slot, file) in [(comp, 13, "processor.bin"), (ctl, 7, "controller.bin")] {
        let s = stream(vec![]);
        let r = vcall!(o, slot, fn(P) -> R, s);
        let buf: &[u8] = if r == OK { &data::<Mem>(s).buf } else { &[] };
        std::fs::write(format!("{outdir}/{file}"), buf).map_err(|e| e.to_string())?;
    }
    let dialogs: Vec<String> = DIALOGS.lock().unwrap().iter().map(|d| quote(d)).collect();
    Ok(format!("{{\"set_state\":{},\"dialogs\":[{}],\"params\":[{}]}}", set, dialogs.join(","), params.join(",")))
}

fn main() {
    let args: Vec<String> = std::env::args().collect();
    if args.len() < 4 {
        eprintln!("usage: vst3probe <plug-in> <outdir> classes | load <CID> [state [controller state]]");
        std::process::exit(2);
    }
    let out = unsafe { run(&args) }.unwrap_or_else(|e| format!("{{\"error\":{}}}", quote(&e)));
    let ok = std::fs::write(format!("{}/result.json", args[2]), out).is_ok();
    // Skip plug-in teardown: nothing left to gain, and many crash there.
    unsafe { quit(if ok { 0 } else { 3 }) }
}
