//! (桌面和接收进程共享本机设置；不让发送方指定落盘位置)。
//! 配置与密钥分离；每笔新传输取一次快照，不重启、不移动文件。
use serde::{Deserialize, Serialize};
use std::{
    fs::{self, File, OpenOptions},
    io::{ErrorKind, Write},
    path::{Component, Path, PathBuf},
    time::{SystemTime, UNIX_EPOCH},
};

const SETTINGS: &str = "inbox-v1.json";
const UNAVAILABLE: &str = "接收文件夹不可用，请连接磁盘或在电脑上更改接收文件夹";
const INVALID: &str = "接收目录设置损坏，请在电脑上重新选择或恢复默认";
const HISTORY: usize = 20;

#[derive(Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Saved {
    selected: Option<PathBuf>,
    history: Vec<PathBuf>,
}

#[derive(Serialize, Debug)]
pub struct View {
    pub path: PathBuf,
    pub previous: Vec<PathBuf>,
    pub custom: bool,
    pub available: bool,
}

pub fn default_dir(state: &Path) -> PathBuf {
    state.parent().unwrap_or(state).join("received")
}

fn local(path: &Path) -> bool {
    #[cfg(windows)]
    if !matches!(path.components().next(), Some(Component::Prefix(p)) if matches!(p.kind(),std::path::Prefix::Disk(_)))
    {
        return false;
    }
    path.is_absolute() && !path.components().any(|c| matches!(c, Component::ParentDir))
}

/// 不将失效磁盘、链接或联接解析成另一份收件箱。
fn validate_dir(dir: &Path) -> Result<(), String> {
    if !local(dir) {
        return Err("请选择本机文件夹".into());
    }
    for path in dir.ancestors() {
        let m = fs::symlink_metadata(path).map_err(|_| UNAVAILABLE.to_string())?;
        if !m.is_dir() || m.file_type().is_symlink() {
            return Err(UNAVAILABLE.into());
        }
        #[cfg(windows)]
        {
            use std::os::windows::fs::MetadataExt;
            if m.file_attributes() & 0x400 != 0 {
                return Err("请选择实际文件夹，而不是链接或联接".into());
            }
        }
    }
    Ok(())
}

fn check_custom(state: &Path, path: &Path) -> Result<(), String> {
    validate_dir(path)?;
    // 不允许本机收件覆盖配对状态或其授权文件。
    #[cfg(windows)]
    let reserved = {
        let s = state.to_string_lossy();
        path.ancestors()
            .any(|p| p.to_string_lossy().eq_ignore_ascii_case(&s))
    };
    #[cfg(not(windows))]
    let reserved = path.starts_with(state);
    if reserved {
        return Err("请选择 Sunday 配置目录以外的文件夹".into());
    }
    Ok(())
}

fn load(state: &Path) -> Result<Saved, String> {
    let path = state.join(SETTINGS);
    let f = match File::open(path) {
        Ok(f) => f,
        Err(e) if e.kind() == ErrorKind::NotFound => return Ok(Saved::default()),
        Err(_) => return Err("无法读取接收目录设置".into()),
    };
    let data: Saved = serde_json::from_reader(std::io::Read::take(f, 1 << 20))
        .map_err(|_| INVALID.to_string())?;
    if data.history.len() > HISTORY || data.selected.iter().chain(&data.history).any(|p| !local(p))
    {
        return Err(INVALID.into());
    }
    Ok(data)
}

/// None 仅表示原来的按日期收件。自选文件夹失效时，不能把新件偷偷存到默认位置。
pub fn destination(state: &Path) -> Result<Option<PathBuf>, String> {
    let selected = load(state)?.selected;
    if let Some(path) = &selected {
        check_custom(state, path)?;
    }
    Ok(selected)
}

pub fn read(state: &Path) -> Result<View, String> {
    let data = load(state)?;
    let custom = data.selected.is_some();
    let path = data.selected.unwrap_or_else(|| default_dir(state));
    let available = !custom || check_custom(state, &path).is_ok();
    let mut previous = data.history;
    if custom && !previous.contains(&default_dir(state)) {
        previous.push(default_dir(state));
    }
    Ok(View {
        path,
        previous,
        custom,
        available,
    })
}

fn scratch(dir: &Path) -> Result<(PathBuf, File), String> {
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    let path = dir.join(format!(".sunday-inbox-{}-{stamp}.tmp", std::process::id()));
    let f = OpenOptions::new()
        .create_new(true)
        .write(true)
        .open(&path)
        .map_err(|_| "无法写入所选文件夹，请检查权限和磁盘空间".to_string())?;
    Ok((path, f))
}

/// folder 只能来自宿主的本机文件夹选择器。写入失败时，继续使用上一份完整设置。
pub fn choose(state: &Path, folder: Option<&Path>) -> Result<View, String> {
    let default = default_dir(state);
    let next = folder.filter(|p| *p != default);
    if let Some(dir) = next {
        check_custom(state, dir)?;
        let (probe, file) = scratch(dir)?;
        drop(file);
        fs::remove_file(probe).map_err(|_| "所选文件夹不允许文件改名或删除".to_string())?;
    }
    let mut data = match load(state) {
        Err(e) if e == INVALID => Saved::default(),
        other => other?,
    };
    let before = data.selected.take().unwrap_or_else(|| default.clone());
    data.history
        .retain(|p| p != &before && p != next.unwrap_or(&default));
    if before != next.unwrap_or(&default) {
        data.history.insert(0, before);
    }
    data.history.truncate(HISTORY);
    data.selected = next.map(Path::to_owned);
    let bytes = serde_json::to_vec(&data).map_err(|_| "无法保存接收文件夹路径".to_string())?;
    fs::create_dir_all(state).map_err(|_| "无法创建设置目录".to_string())?;
    let (temp, mut file) = scratch(state)?;
    let result = file.write_all(&bytes).and_then(|_| file.sync_all());
    drop(file);
    if result
        .and_then(|_| fs::rename(&temp, state.join(SETTINGS)))
        .is_err()
    {
        let _ = fs::remove_file(temp);
        return Err("保存接收目录设置失败".into());
    }
    read(state)
}

/// 只能从本机已设置过的路径打开。调用方不能借此执行任意文件。
pub fn folder_to_open(state: &Path, path: &Path) -> Result<PathBuf, String> {
    let view = read(state)?;
    if path != view.path && !view.previous.iter().any(|p| p == path) {
        return Err("请刷新接收文件夹设置".into());
    }
    if path == default_dir(state) && !path.exists() {
        fs::create_dir_all(path).map_err(|_| UNAVAILABLE.to_string())?;
    }
    check_custom(state, path)?;
    Ok(path.to_owned())
}
