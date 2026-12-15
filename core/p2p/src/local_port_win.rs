//! Exact-local Windows duplex carrier for the card's private binary protocol.
//! No HTTP, ordinary IPC, logs, account data, or renderer callbacks.
#![cfg(windows)]
use std::{
    ffi::c_void,
    io,
    os::windows::io::{AsRawHandle, FromRawHandle, OwnedHandle},
    time::Duration,
};
type H = *mut c_void;
type Int = i32;
const PIPE_ACCESS_DUPLEX: u32 = 3;
const FILE_FLAG_FIRST_PIPE_INSTANCE: u32 = 0x00080000;
const PIPE_NOWAIT: u32 = 1;
const PIPE_REJECT_REMOTE_CLIENTS: u32 = 8;
const ERROR_PIPE_CONNECTED: i32 = 535;
const ERROR_PIPE_LISTENING: i32 = 536;
const ERROR_NO_DATA: i32 = 232;
const GENERIC_READ: u32 = 0x80000000;
const GENERIC_WRITE: u32 = 0x40000000;
const SECURITY_SQOS_PRESENT: u32 = 0x00100000;
const SECURITY_IDENTIFICATION: u32 = 0x00010000;
const OPEN_EXISTING: u32 = 3;
const TOKEN_QUERY: u32 = 8;
const TOKEN_USER: i32 = 1;
const SYNCHRONIZE: u32 = 0x00100000;
const PROCESS_QUERY_LIMITED_INFORMATION: u32 = 0x1000;
const WAIT_TIMEOUT: u32 = 258;
const T32: u32 = 2;
const CRYPTPROTECTMEMORY_SAME_LOGON: u32 = 2;
#[repr(C)]
struct SecurityAttributes {
    size: u32,
    sd: H,
    inherit: Int,
}
#[repr(C)]
struct TokenUser {
    sid: H,
    attributes: u32,
}
#[repr(C)]
#[derive(Copy, Clone, PartialEq, Eq, Default)]
struct FileTime {
    lo: u32,
    hi: u32,
}
#[repr(C)]
struct ProcessEntry {
    size: u32,
    usage: u32,
    id: u32,
    heap: usize,
    module: u32,
    threads: u32,
    parent: u32,
    base: i32,
    flags: u32,
    exe: [u16; 260],
}
#[link(name = "kernel32")]
unsafe extern "system" {
    fn GetCurrentProcess() -> H;
    fn GetCurrentProcessId() -> u32;
    fn LocalFree(p: H) -> H;
    fn OpenProcess(desired: u32, inherit: Int, pid: u32) -> H;
    fn GetProcessId(p: H) -> u32;
    fn WaitForSingleObject(h: H, ms: u32) -> u32;
    fn ProcessIdToSessionId(pid: u32, session: *mut u32) -> Int;
    fn GetProcessTimes(
        h: H,
        creation: *mut FileTime,
        exit: *mut FileTime,
        kernel: *mut FileTime,
        user: *mut FileTime,
    ) -> Int;
    fn CreateToolhelp32Snapshot(flags: u32, pid: u32) -> H;
    fn Process32FirstW(snapshot: H, entry: *mut ProcessEntry) -> Int;
    fn Process32NextW(snapshot: H, entry: *mut ProcessEntry) -> Int;
    fn CreateNamedPipeW(
        name: *const u16,
        open: u32,
        mode: u32,
        instances: u32,
        out: u32,
        input: u32,
        timeout: u32,
        attributes: *mut SecurityAttributes,
    ) -> H;
    fn ConnectNamedPipe(handle: H, overlapped: H) -> Int;
    fn CreateFileW(
        name: *const u16,
        access: u32,
        share: u32,
        attributes: H,
        creation: u32,
        flags: u32,
        template: H,
    ) -> H;
    fn GetNamedPipeServerProcessId(handle: H, id: *mut u32) -> Int;
    fn GetNamedPipeClientProcessId(handle: H, id: *mut u32) -> Int;
    fn SetNamedPipeHandleState(
        handle: H,
        mode: *mut u32,
        max_count: *mut u32,
        timeout: *mut u32,
    ) -> Int;
    fn ReadFile(handle: H, data: H, size: u32, observed: *mut u32, overlapped: H) -> Int;
    fn WriteFile(
        handle: H,
        data: *const c_void,
        size: u32,
        written: *mut u32,
        overlapped: H,
    ) -> Int;
}
#[link(name = "advapi32")]
unsafe extern "system" {
    fn OpenProcessToken(h: H, access: u32, token: *mut H) -> Int;
    fn GetTokenInformation(token: H, kind: i32, out: H, len: u32, needed: *mut u32) -> Int;
    fn ConvertSidToStringSidW(sid: H, string: *mut *mut u16) -> Int;
    fn ConvertStringSecurityDescriptorToSecurityDescriptorW(
        sddl: *const u16,
        revision: u32,
        out: *mut H,
        bytes: *mut u32,
    ) -> Int;
}
#[link(name = "bcrypt")]
unsafe extern "system" {
    fn BCryptGenRandom(alg: H, output: *mut u8, len: u32, flags: u32) -> i32;
}
#[link(name = "crypt32")]
unsafe extern "system" {
    fn CryptProtectMemory(data: H, len: u32, flags: u32) -> Int;
    fn CryptUnprotectMemory(data: H, len: u32, flags: u32) -> Int;
}
fn nil() -> H {
    std::ptr::null_mut()
}
fn fail() -> io::Error {
    io::Error::last_os_error()
}
fn denied() -> io::Error {
    io::ErrorKind::PermissionDenied.into()
}
fn okay(n: Int) -> io::Result<()> {
    if n == 0 { Err(fail()) } else { Ok(()) }
}
fn checked(h: H) -> io::Result<OwnedHandle> {
    if h.is_null() || h as isize == -1 {
        Err(fail())
    } else {
        Ok(unsafe { OwnedHandle::from_raw_handle(h) })
    }
}
fn win(s: &str) -> Vec<u16> {
    s.encode_utf16().chain([0]).collect()
}
pub fn pid() -> u32 {
    unsafe { GetCurrentProcessId() }
}
struct Local(H);
impl Drop for Local {
    fn drop(&mut self) {
        unsafe {
            LocalFree(self.0);
        }
    }
}
fn ensure_sid() -> io::Result<Vec<u16>> {
    let mut raw = nil();
    okay(unsafe { OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &mut raw) })?;
    let tok = checked(raw)?;
    let mut bytes = 0;
    unsafe { GetTokenInformation(tok.as_raw_handle(), TOKEN_USER, nil(), 0, &mut bytes) };
    if bytes < std::mem::size_of::<TokenUser>() as u32 || bytes > 4096 {
        return Err(denied());
    }
    let mut aligned = vec![0usize; (bytes as usize).div_ceil(std::mem::size_of::<usize>())];
    okay(unsafe {
        GetTokenInformation(
            tok.as_raw_handle(),
            TOKEN_USER,
            aligned.as_mut_ptr().cast(),
            bytes,
            &mut bytes,
        )
    })?;
    let t = unsafe { &*aligned.as_ptr().cast::<TokenUser>() };
    let mut value = std::ptr::null_mut();
    okay(unsafe { ConvertSidToStringSidW(t.sid, &mut value) })?;
    let _keep = Local(value.cast());
    let mut n = 0usize;
    while n < 192 && unsafe { *value.add(n) } != 0 {
        n += 1
    }
    if n == 192 {
        return Err(denied());
    }
    Ok(unsafe { std::slice::from_raw_parts(value, n) }.to_vec())
}
fn owner_sd() -> io::Result<Local> {
    let sid = String::from_utf16(&ensure_sid()?).map_err(|_| denied())?;
    let sddl = win(&format!("D:P(A;;GA;;;{sid})"));
    let mut raw = nil();
    okay(unsafe {
        ConvertStringSecurityDescriptorToSecurityDescriptorW(
            sddl.as_ptr(),
            1,
            &mut raw,
            std::ptr::null_mut(),
        )
    })?;
    Ok(Local(raw))
}
pub struct Process {
    handle: OwnedHandle,
    creation: FileTime,
    id: u32,
}
impl Process {
    pub fn open(id: u32) -> io::Result<Self> {
        let h = checked(unsafe {
            OpenProcess(SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION, 0, id)
        })?;
        let create = created(h.as_raw_handle())?;
        let p = Self {
            handle: h,
            creation: create,
            id,
        };
        if !p.same_live(id) {
            return Err(denied());
        }
        Ok(p)
    }
    pub fn same_live(&self, got: u32) -> bool {
        if got != self.id || unsafe { GetProcessId(self.handle.as_raw_handle()) } != self.id {
            return false;
        }
        if unsafe { WaitForSingleObject(self.handle.as_raw_handle(), 0) } != WAIT_TIMEOUT {
            return false;
        }
        if created(self.handle.as_raw_handle()).ok() != Some(self.creation) {
            return false;
        }
        let mut me = 0;
        let mut peer = 0;
        unsafe {
            ProcessIdToSessionId(pid(), &mut me) != 0
                && ProcessIdToSessionId(self.id, &mut peer) != 0
                && me != 0
                && me == peer
        }
    }
    pub fn id(&self) -> u32 {
        self.id
    }
}
fn created(h: H) -> io::Result<FileTime> {
    let (mut t, mut e, mut k, mut u) = (
        FileTime::default(),
        FileTime::default(),
        FileTime::default(),
        FileTime::default(),
    );
    okay(unsafe { GetProcessTimes(h, &mut t, &mut e, &mut k, &mut u) })?;
    Ok(t)
}
pub fn parent_pid() -> io::Result<u32> {
    let sn = checked(unsafe { CreateToolhelp32Snapshot(T32, 0) })?;
    let self_id = pid();
    let mut p: ProcessEntry = unsafe { std::mem::zeroed() };
    p.size = std::mem::size_of::<ProcessEntry>() as u32;
    let mut step = unsafe { Process32FirstW(sn.as_raw_handle(), &mut p) };
    while step != 0 {
        if p.id == self_id && p.parent != 0 {
            return Ok(p.parent);
        }
        step = unsafe { Process32NextW(sn.as_raw_handle(), &mut p) };
    }
    Err(denied())
}
const PREFIX: &str = r"\\.\pipe\Sunday.PasswordCard.v1.";
fn name_valid(s: &str) -> bool {
    s.strip_prefix(PREFIX).is_some_and(|suffix| {
        suffix.len() == 48
            && suffix
                .bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
    })
}
fn fresh_name() -> io::Result<String> {
    let mut key = [0u8; 24];
    if unsafe { BCryptGenRandom(nil(), key.as_mut_ptr(), key.len() as u32, 2) } != 0 {
        return Err(denied());
    }
    let mut s = PREFIX.to_owned();
    use std::fmt::Write;
    for b in key {
        write!(&mut s, "{b:02x}").map_err(|_| denied())?;
    }
    Ok(s)
}
// No debugging trait: the rendezvous name must not go to logs.
pub struct Server {
    pipe: OwnedHandle,
    name: String,
}
impl Server {
    pub fn create() -> io::Result<Self> {
        let name = fresh_name()?;
        let descriptor = owner_sd()?;
        let mut attr = SecurityAttributes {
            size: std::mem::size_of::<SecurityAttributes>() as u32,
            sd: descriptor.0,
            inherit: 0,
        };
        let pipe = checked(unsafe {
            CreateNamedPipeW(
                win(&name).as_ptr(),
                PIPE_ACCESS_DUPLEX | FILE_FLAG_FIRST_PIPE_INSTANCE,
                PIPE_NOWAIT | PIPE_REJECT_REMOTE_CLIENTS,
                1,
                512,
                512,
                0,
                &mut attr,
            )
        })?;
        Ok(Self { pipe, name })
    }
    pub fn name_for_parent_sidecar_start(&self) -> &str {
        &self.name
    }
    pub fn accept(&self, child: &Process, time_limit: Duration) -> io::Result<()> {
        let t = std::time::Instant::now();
        loop {
            if !child.same_live(child.id()) {
                return Err(denied());
            }
            let raw = self.pipe.as_raw_handle();
            if unsafe { ConnectNamedPipe(raw, nil()) } == 0 {
                match fail().raw_os_error() {
                    Some(ERROR_PIPE_CONNECTED) => {}
                    Some(ERROR_PIPE_LISTENING) => {
                        if t.elapsed() >= time_limit {
                            return Err(io::ErrorKind::TimedOut.into());
                        }
                        std::thread::sleep(Duration::from_millis(8));
                        continue;
                    }
                    _ => return Err(denied()),
                }
            }
            let mut actual = 0;
            if unsafe { GetNamedPipeClientProcessId(raw, &mut actual) } == 0
                || !child.same_live(actual)
            {
                return Err(denied());
            }
            return Ok(());
        }
    }
    pub fn protected_frame_io(&self) -> &OwnedHandle {
        &self.pipe
    }
}
pub fn owner_connect_to_parent(name: &str, parent: &Process) -> io::Result<OwnedHandle> {
    if !name_valid(name) || parent_pid().ok() != Some(parent.id()) || !parent.same_live(parent.id())
    {
        return Err(denied());
    }
    let pipe = checked(unsafe {
        CreateFileW(
            win(name).as_ptr(),
            GENERIC_READ | GENERIC_WRITE,
            0,
            nil(),
            OPEN_EXISTING,
            SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION,
            nil(),
        )
    })?;
    let mut peer = 0;
    if unsafe { GetNamedPipeServerProcessId(pipe.as_raw_handle(), &mut peer) } == 0
        || !parent.same_live(peer)
    {
        return Err(denied());
    }
    let mut mode = PIPE_NOWAIT;
    okay(unsafe {
        SetNamedPipeHandleState(
            pipe.as_raw_handle(),
            &mut mode,
            std::ptr::null_mut(),
            std::ptr::null_mut(),
        )
    })?;
    Ok(pipe)
}
// The wire is fixed 32 bytes; partial writes are fatal. It never accepts more,
// and a protected packet is not returned in plaintext if decryption fails.
pub(crate) fn put(h: &OwnedHandle, packet: &crate::typed_port::Packet) -> io::Result<()> {
    let mut b = crate::typed_port::WipeOnDrop(*packet.as_bytes());
    okay(unsafe {
        CryptProtectMemory(b.0.as_mut_ptr().cast(), 32, CRYPTPROTECTMEMORY_SAME_LOGON)
    })?;
    let mut n = 0;
    okay(unsafe { WriteFile(h.as_raw_handle(), b.0.as_ptr().cast(), 32, &mut n, nil()) })?;
    if n == 32 { Ok(()) } else { Err(denied()) }
}
pub(crate) fn take(
    h: &OwnedHandle,
    dir: crate::typed_port::Direction,
    time_limit: Duration,
) -> io::Result<crate::typed_port::Packet> {
    let start = std::time::Instant::now();
    let mut b = crate::typed_port::WipeOnDrop([0; 32]);
    let mut at = 0usize;
    while at < 32 {
        let mut n = 0;
        if unsafe {
            ReadFile(
                h.as_raw_handle(),
                b.0[at..].as_mut_ptr().cast(),
                (32 - at) as u32,
                &mut n,
                nil(),
            )
        } == 0
        {
            if fail().raw_os_error() != Some(ERROR_NO_DATA) {
                return Err(denied());
            }
        } else if n == 0 {
            return Err(denied());
        } else {
            at += n as usize;
        }
        if at < 32 {
            if start.elapsed() >= time_limit {
                return Err(io::ErrorKind::TimedOut.into());
            }
            std::thread::sleep(Duration::from_millis(8));
        }
    }
    okay(unsafe {
        CryptUnprotectMemory(b.0.as_mut_ptr().cast(), 32, CRYPTPROTECTMEMORY_SAME_LOGON)
    })?;
    crate::typed_port::Packet::parse(b, dir).map_err(|_| denied())
}
