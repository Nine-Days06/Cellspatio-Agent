mod prefs;
mod sidecar;

use std::{
    fs,
    path::{Path, PathBuf},
    sync::Arc,
    time::Duration,
};

use prefs::{path_within, read as read_prefs, resolve_data_dir, write as write_prefs, Prefs};
use serde_json::json;
use sidecar::{
    find_python, free_port, new_token, python_candidates, LaunchSpec, SidecarManager, SidecarStatus,
};
use tauri::menu::{MenuBuilder, MenuItemBuilder, SubmenuBuilder};
use tauri::{Emitter, Manager, State, WebviewUrl, WebviewWindowBuilder};

const PORTABLE_MARKER: &str = "portable.flag";

/// 一条菜单项定义；`forward` 为 true 的动作点击后 emit 给前端，由命令注册表执行。
struct MenuItemDef {
    id: &'static str,
    label: &'static str,
    accelerator: Option<&'static str>,
    forward: bool,
}

/// 子菜单内的一项：普通项、分隔线或系统预定义的编辑动作组。
enum MenuEntry {
    Item(MenuItemDef),
    Separator,
    Edit,
}

struct MenuGroupDef {
    label: &'static str,
    entries: &'static [MenuEntry],
}

/// 五组原生菜单的唯一来源；改动作只改这张表。
const MENU_GROUPS: &[MenuGroupDef] = &[
    MenuGroupDef {
        label: "文件",
        entries: &[
            MenuEntry::Item(MenuItemDef { id: "app.new-session", label: "新建会话", accelerator: Some("CmdOrCtrl+N"), forward: true }),
            MenuEntry::Item(MenuItemDef { id: "app.new-project", label: "新建项目", accelerator: Some("CmdOrCtrl+Shift+N"), forward: true }),
            MenuEntry::Item(MenuItemDef { id: "app.import", label: "导入数据…", accelerator: Some("CmdOrCtrl+O"), forward: true }),
            MenuEntry::Separator,
            MenuEntry::Item(MenuItemDef { id: "file.open-data-dir", label: "打开数据目录", accelerator: None, forward: false }),
            MenuEntry::Item(MenuItemDef { id: "file.open-logs", label: "查看日志", accelerator: None, forward: false }),
            MenuEntry::Separator,
            MenuEntry::Item(MenuItemDef { id: "app.settings", label: "设置…", accelerator: Some("CmdOrCtrl+Comma"), forward: true }),
        ],
    },
    MenuGroupDef { label: "编辑", entries: &[MenuEntry::Edit] },
    MenuGroupDef {
        label: "视图",
        entries: &[
            MenuEntry::Item(MenuItemDef { id: "view.toggle-projects", label: "显示项目栏", accelerator: Some("CmdOrCtrl+Alt+1"), forward: true }),
            MenuEntry::Item(MenuItemDef { id: "view.toggle-spine", label: "显示阶段脊柱", accelerator: Some("CmdOrCtrl+Alt+2"), forward: true }),
            MenuEntry::Item(MenuItemDef { id: "view.toggle-inspector", label: "显示证据检查器", accelerator: Some("CmdOrCtrl+Alt+3"), forward: true }),
            MenuEntry::Separator,
            MenuEntry::Item(MenuItemDef { id: "view.toggle-theme", label: "切换主题", accelerator: Some("CmdOrCtrl+Shift+L"), forward: true }),
        ],
    },
    MenuGroupDef {
        label: "窗口",
        entries: &[
            MenuEntry::Item(MenuItemDef { id: "window.minimize", label: "最小化", accelerator: None, forward: false }),
            MenuEntry::Item(MenuItemDef { id: "window.toggle-maximize", label: "最大化 / 还原", accelerator: None, forward: false }),
            MenuEntry::Separator,
            MenuEntry::Item(MenuItemDef { id: "window.close", label: "关闭窗口", accelerator: None, forward: false }),
        ],
    },
    MenuGroupDef {
        label: "帮助",
        entries: &[
            MenuEntry::Item(MenuItemDef { id: "help.check-updates", label: "检查更新", accelerator: None, forward: false }),
            MenuEntry::Item(MenuItemDef { id: "help.about", label: "关于 CellSpatio", accelerator: None, forward: false }),
            MenuEntry::Separator,
            MenuEntry::Item(MenuItemDef { id: "app.quit", label: "退出", accelerator: Some("CmdOrCtrl+Q"), forward: false }),
        ],
    },
];

fn iter_menu_items() -> impl Iterator<Item = &'static MenuItemDef> {
    MENU_GROUPS
        .iter()
        .flat_map(|group| group.entries.iter())
        .filter_map(|entry| match entry {
            MenuEntry::Item(item) => Some(item),
            _ => None,
        })
}

/// 所有菜单动作 id（含 Rust 原生动作），用于唯一性与完整性测试。
#[cfg(test)]
fn all_menu_item_ids() -> Vec<&'static str> {
    iter_menu_items().map(|item| item.id).collect()
}

/// 会转发给前端的动作 id；前端按同名字符串映射到命令。
fn forwarded_menu_action_ids() -> Vec<&'static str> {
    iter_menu_items()
        .filter(|item| item.forward)
        .map(|item| item.id)
        .collect()
}

fn is_forwarded_menu_action(id: &str) -> bool {
    forwarded_menu_action_ids().iter().any(|action| *action == id)
}

/// 按 MENU_GROUPS 构建菜单：文件/编辑/视图/窗口/帮助。
fn build_app_menu(app: &tauri::AppHandle) -> tauri::Result<tauri::menu::Menu<tauri::Wry>> {
    let mut menu = MenuBuilder::new(app);
    for group in MENU_GROUPS {
        let mut submenu = SubmenuBuilder::new(app, group.label);
        for entry in group.entries {
            submenu = match entry {
                MenuEntry::Separator => submenu.separator(),
                MenuEntry::Edit => submenu
                    .separator()
                    .undo()
                    .redo()
                    .separator()
                    .cut()
                    .copy()
                    .paste()
                    .select_all(),
                MenuEntry::Item(item) => {
                    let mut builder = MenuItemBuilder::with_id(item.id, item.label);
                    if let Some(accelerator) = item.accelerator {
                        builder = builder.accelerator(accelerator);
                    }
                    let menu_item = builder.build(app)?;
                    submenu.item(&menu_item)
                }
            };
        }
        let built = submenu.build()?;
        menu = menu.item(&built);
    }
    menu.build()
}

fn handle_menu_event(app: &tauri::AppHandle, event: tauri::menu::MenuEvent) {
    let id = event.id().0.as_str();
    if is_forwarded_menu_action(id) {
        let _ = app.emit("cellspatio://menu", id.to_string());
        return;
    }
    let state = app.state::<DesktopState>();
    match id {
        "file.open-data-dir" => {
            let _ = open_directory(&state.manager.data_dir());
        }
        "file.open-logs" => {
            let _ = open_directory(&state.manager.log_dir());
        }
        "window.minimize" => {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.minimize();
            }
        }
        "window.toggle-maximize" => {
            if let Some(window) = app.get_webview_window("main") {
                if window.is_maximized().unwrap_or(false) {
                    let _ = window.unmaximize();
                } else {
                    let _ = window.maximize();
                }
            }
        }
        "window.close" | "app.quit" => {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.close();
            }
        }
        "help.check-updates" => check_updates(app.clone()),
        "help.about" => show_about(app.clone()),
        _ => {}
    }
}

#[tauri::command]
fn check_updates(app: tauri::AppHandle) {
    use tauri_plugin_dialog::DialogExt;
    let _ = app
        .dialog()
        .message("当前版本未配置更新通道，请从发布页获取新版本。")
        .title("检查更新")
        .blocking_show();
}

#[tauri::command]
fn show_about(app: tauri::AppHandle) {
    use tauri_plugin_dialog::DialogExt;
    let state = app.state::<DesktopState>();
    let snapshot = runtime_snapshot(state.manager.spec());
    let text = format!(
        "CellSpatio {}\nPython: {}\nRscript: {}\nSeurat: {}\n更新通道: 未配置",
        env!("CARGO_PKG_VERSION"),
        snapshot["python"]["version"].as_str().unwrap_or("unknown"),
        snapshot["r"]["path"].as_str().unwrap_or("missing"),
        snapshot["r"]["seurat"].as_str().unwrap_or("missing"),
    );
    let _ = app
        .dialog()
        .message(text)
        .title("关于 CellSpatio")
        .blocking_show();
}

pub struct DesktopState {
    manager: Arc<SidecarManager>,
}

#[tauri::command]
fn sidecar_status(state: State<DesktopState>) -> SidecarStatus {
    state.manager.status()
}

#[tauri::command]
fn restart_sidecar(state: State<DesktopState>) -> Result<SidecarStatus, String> {
    state.manager.start()?;
    Ok(state.manager.status())
}

#[tauri::command]
fn shutdown_sidecar(state: State<DesktopState>) {
    state.manager.stop();
}

#[tauri::command]
fn desktop_paths(state: State<DesktopState>) -> serde_json::Value {
    json!({
        "dataDir": state.manager.data_dir().display().to_string(),
        "logsDir": state.manager.log_dir().display().to_string(),
    })
}

fn hidden_command(program: &Path) -> std::process::Command {
    let mut command = std::process::Command::new(program);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        command.creation_flags(0x0800_0000);
    }
    command
}

fn command_text(command: &mut std::process::Command) -> Option<String> {
    let output = command.output().ok()?;
    let text = if output.stdout.is_empty() {
        String::from_utf8_lossy(&output.stderr)
    } else {
        String::from_utf8_lossy(&output.stdout)
    };
    Some(text.trim().to_string())
}

fn runtime_snapshot(spec: LaunchSpec) -> serde_json::Value {
    let python_ok = spec.python.is_file();
    let r_home = spec.r_home.as_ref();
    let rscript = r_home.map(|home| home.join("bin").join("Rscript.exe"));
    // 与 sidecar 用同一个 tmp：部分机器系统 TMP 下 R 会启动崩溃，导致误报 Seurat 缺失。
    let r_tmp = spec.data_dir.join("tmp");
    let _ = fs::create_dir_all(&r_tmp);
    let python_version = python_ok
        .then(|| command_text(hidden_command(&spec.python).arg("--version")))
        .flatten()
        .map(|text| text.trim_start_matches("Python ").to_string());
    let seurat_version = rscript.as_ref().and_then(|path| {
        path.is_file().then(|| {
            let mut command = hidden_command(path);
            command
                .args(["-e", "cat(as.character(packageVersion('Seurat')))"])
                .env("TEMP", &r_tmp)
                .env("TMP", &r_tmp);
            if let Some(home) = r_home {
                command.env("R_HOME", home);
            }
            command_text(&mut command)
                .filter(|text| text.chars().next().is_some_and(|ch| ch.is_ascii_digit()))
        })?
    });
    json!({
        "python": {
            "path": spec.python.display().to_string(),
            "present": python_ok,
            "version": python_version,
        },
        "r": {
            "path": rscript.as_ref().map(|path| path.display().to_string()),
            "present": rscript.as_ref().is_some_and(|path| path.is_file()),
            "seurat": seurat_version,
        },
        "requirements": "Python 3.13、R 4.6.1、Seurat 5.6.0",
    })
}

#[tauri::command]
async fn runtime_report(state: State<'_, DesktopState>) -> Result<serde_json::Value, String> {
    let spec = state.manager.spec();
    tauri::async_runtime::spawn_blocking(move || runtime_snapshot(spec))
        .await
        .map_err(|error| error.to_string())
}

/// 生成可粘贴的支持信息；不包含宿主令牌或模型密钥。
#[tauri::command]
async fn diagnostics(state: State<'_, DesktopState>) -> Result<String, String> {
    let manager = Arc::clone(&state.manager);
    tauri::async_runtime::spawn_blocking(move || {
        let snapshot = runtime_snapshot(manager.spec());
        let status = manager.status();
        format!(
            "CellSpatio {}\n数据目录: {}\n日志目录: {}\n端口: {}\nsidecar: {}\nPython: {} ({})\nRscript: {}\nSeurat: {}\n最后日志:\n{}",
            env!("CARGO_PKG_VERSION"),
            manager.data_dir().display(),
            manager.log_dir().display(),
            status.port,
            if status.running { "running" } else { "stopped" },
            snapshot["python"]["version"].as_str().unwrap_or("unknown"),
            snapshot["python"]["path"].as_str().unwrap_or("missing"),
            snapshot["r"]["path"].as_str().unwrap_or("missing"),
            snapshot["r"]["seurat"].as_str().unwrap_or("missing"),
            status.log_tail.join("\n"),
        )
    })
    .await
    .map_err(|error| error.to_string())
}

fn portable_root_from(exe: &Path) -> Option<PathBuf> {
    let dir = exe.parent()?;
    dir.join(PORTABLE_MARKER)
        .is_file()
        .then(|| dir.to_path_buf())
}

fn portable_root() -> Option<PathBuf> {
    portable_root_from(&std::env::current_exe().ok()?)
}

/// 便携模式的偏好文件也放在便携目录内，安装版仍使用系统配置目录。
fn prefs_path(app: &tauri::AppHandle, portable: Option<&Path>) -> Result<PathBuf, String> {
    if let Some(root) = portable {
        return Ok(root.join("data").join("desktop.json"));
    }
    app.path()
        .app_config_dir()
        .map(|path| path.join("desktop.json"))
        .map_err(|error| error.to_string())
}

fn save_data_dir(app: &tauri::AppHandle, path: PathBuf) -> Result<(), String> {
    let prefs = Prefs {
        data_dir: Some(path),
    };
    write_prefs(&prefs_path(app, portable_root().as_deref())?, &prefs)
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn pick_data_dir(app: tauri::AppHandle) -> Result<Option<String>, String> {
    use tauri_plugin_dialog::DialogExt;

    let Some(folder) = app.dialog().file().blocking_pick_folder() else {
        return Ok(None);
    };
    let path = folder.into_path().map_err(|error| error.to_string())?;
    let canonical = path.canonicalize().unwrap_or(path);
    std::fs::create_dir_all(&canonical).map_err(|error| error.to_string())?;
    save_data_dir(&app, canonical.clone())?;
    Ok(Some(canonical.display().to_string()))
}

#[tauri::command]
fn pick_input(app: tauri::AppHandle, kind: String) -> Result<Option<String>, String> {
    use tauri_plugin_dialog::DialogExt;

    let path = if kind == "file" {
        app.dialog().file().blocking_pick_file()
    } else {
        app.dialog().file().blocking_pick_folder()
    };
    let Some(path) = path else {
        return Ok(None);
    };
    let path = path.into_path().map_err(|error| error.to_string())?;
    let canonical = path.canonicalize().unwrap_or(path);
    Ok(Some(canonical.display().to_string()))
}

#[tauri::command]
fn open_data_dir(state: State<DesktopState>) -> Result<(), String> {
    open_directory(&state.manager.data_dir())
}

#[tauri::command]
fn open_logs(state: State<DesktopState>) -> Result<(), String> {
    open_directory(&state.manager.log_dir())
}

#[tauri::command]
fn reveal_path(state: State<DesktopState>, path: String) -> Result<(), String> {
    let target = PathBuf::from(path);
    let data_dir = state.manager.data_dir();
    let log_dir = state.manager.log_dir();
    if !path_within(&data_dir, &target) && !path_within(&log_dir, &target) {
        return Err("只能定位数据目录或日志目录内的路径".to_string());
    }
    #[cfg(windows)]
    {
        std::process::Command::new("explorer")
            .arg(format!("/select,\"{}\"", target.display()))
            .spawn()
            .map(|_| ())
            .map_err(|error| error.to_string())
    }
    #[cfg(not(windows))]
    {
        let _ = target;
        Err("仅支持 Windows".to_string())
    }
}

fn knowledge_entry() -> Result<keyring::Entry, String> {
    keyring::Entry::new("CellSpatioKnowledge", "remote-token").map_err(|error| error.to_string())
}

#[tauri::command]
fn save_knowledge_token(token: String) -> Result<(), String> {
    knowledge_entry()?
        .set_password(&token)
        .map_err(|error| error.to_string())
}

#[tauri::command]
fn load_knowledge_token() -> Result<Option<String>, String> {
    match knowledge_entry()?.get_password() {
        Ok(token) => Ok(Some(token)),
        Err(keyring::Error::NoEntry) => Ok(None),
        Err(error) => Err(error.to_string()),
    }
}

#[tauri::command]
fn clear_knowledge_token() -> Result<(), String> {
    match knowledge_entry()?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(error) => Err(error.to_string()),
    }
}

const LLM_SERVICE: &str = "CellSpatioLLM";
const LLM_LEGACY_ACCOUNT: &str = "api-key";
const LLM_INDEX_ACCOUNT: &str = "providers";

fn llm_key_entry(account: &str) -> Result<keyring::Entry, String> {
    keyring::Entry::new(LLM_SERVICE, account).map_err(|error| error.to_string())
}

fn delete_credential(account: &str) -> Result<(), String> {
    match llm_key_entry(account)?.delete_credential() {
        Ok(()) | Err(keyring::Error::NoEntry) => Ok(()),
        Err(error) => Err(error.to_string()),
    }
}

/// 旧版单条 Key；保留环境变量注入以兼容未迁移的安装。
pub(crate) fn llm_key() -> Option<String> {
    llm_key_entry(LLM_LEGACY_ACCOUNT).ok()?.get_password().ok()
}

fn llm_provider_ids() -> Vec<String> {
    llm_key_entry(LLM_INDEX_ACCOUNT)
        .ok()
        .and_then(|entry| entry.get_password().ok())
        .and_then(|raw| serde_json::from_str::<Vec<String>>(&raw).ok())
        .unwrap_or_default()
}

fn save_provider_ids(ids: &[String]) -> Result<(), String> {
    let raw = serde_json::to_string(ids).map_err(|error| error.to_string())?;
    llm_key_entry(LLM_INDEX_ACCOUNT)?
        .set_password(&raw)
        .map_err(|error| error.to_string())
}

/// 已保存的供应商 Key；sidecar 以 JSON Map 注入，不明文落盘。
pub(crate) fn llm_keys() -> Vec<(String, String)> {
    llm_provider_ids()
        .into_iter()
        .filter_map(|provider| {
            let key = llm_key_entry(&provider).ok()?.get_password().ok()?;
            Some((provider, key))
        })
        .collect()
}

#[tauri::command]
fn save_llm_key(provider: String, key: String) -> Result<(), String> {
    let provider = provider.trim();
    if provider.is_empty() {
        return Err("未指定供应商".into());
    }
    llm_key_entry(provider)?
        .set_password(&key)
        .map_err(|error| error.to_string())?;
    let mut ids = llm_provider_ids();
    if !ids.iter().any(|id| id == provider) {
        ids.push(provider.to_string());
        save_provider_ids(&ids)?;
    }
    Ok(())
}

#[tauri::command]
fn clear_llm_key(provider: Option<String>) -> Result<(), String> {
    let clear_all = provider.is_none();
    let targets = match provider {
        Some(provider) => vec![provider],
        None => llm_provider_ids(),
    };
    for target in &targets {
        delete_credential(target)?;
    }
    let remaining: Vec<String> = llm_provider_ids()
        .into_iter()
        .filter(|id| !targets.contains(id))
        .collect();
    save_provider_ids(&remaining)?;
    if clear_all {
        delete_credential(LLM_LEGACY_ACCOUNT)?;
    }
    Ok(())
}

/// 旧版单条 Key 归入 llm.json 当前供应商；无法确定供应商时保留旧注入。
pub(crate) fn migrate_legacy_llm_key(data_dir: &Path) {
    let Some(legacy) = llm_key() else {
        return;
    };
    let provider = fs::read_to_string(data_dir.join("llm.json"))
        .ok()
        .and_then(|raw| serde_json::from_str::<serde_json::Value>(&raw).ok())
        .and_then(|value| {
            value
                .get("provider")
                .and_then(|provider| provider.as_str())
                .map(str::to_string)
        })
        .unwrap_or_default();
    if provider.is_empty() {
        return;
    }
    if save_llm_key(provider, legacy).is_ok() {
        let _ = delete_credential(LLM_LEGACY_ACCOUNT);
    }
}

#[tauri::command]
fn window_minimize(window: tauri::WebviewWindow) -> Result<(), String> {
    window.minimize().map_err(|error| error.to_string())
}

#[tauri::command]
fn window_toggle_maximize(window: tauri::WebviewWindow) -> Result<(), String> {
    if window.is_maximized().map_err(|error| error.to_string())? {
        window.unmaximize().map_err(|error| error.to_string())
    } else {
        window.maximize().map_err(|error| error.to_string())
    }
}

#[tauri::command]
fn window_close(window: tauri::WebviewWindow) -> Result<(), String> {
    window.close().map_err(|error| error.to_string())
}

/// 窗口尺寸/位置记忆：写入数据目录的 window.json，便携版与安装版都生效。
fn load_window_rect(data_dir: &Path) -> Option<(f64, f64, f64, f64)> {
    let text = fs::read_to_string(data_dir.join("window.json")).ok()?;
    let value: serde_json::Value = serde_json::from_str(&text).ok()?;
    Some((
        value.get("width")?.as_f64()?,
        value.get("height")?.as_f64()?,
        value.get("x")?.as_f64()?,
        value.get("y")?.as_f64()?,
    ))
}

fn save_window_rect(window: &tauri::Window, data_dir: &Path) {
    let (Ok(position), Ok(size)) = (window.outer_position(), window.inner_size()) else {
        return;
    };
    // inner_size/outer_position 返回物理像素，而恢复时按逻辑像素使用，这里统一换算成逻辑值。
    let Ok(scale) = window.scale_factor() else {
        return;
    };
    let value = json!({
        "width": size.width as f64 / scale,
        "height": size.height as f64 / scale,
        "x": position.x as f64 / scale,
        "y": position.y as f64 / scale,
    });
    let _ = fs::write(data_dir.join("window.json"), value.to_string());
}

fn open_directory(path: &Path) -> Result<(), String> {
    if !path.is_dir() {
        return Err(format!("目录不存在：{}", path.display()));
    }
    #[cfg(windows)]
    {
        std::process::Command::new("explorer")
            .arg(path)
            .spawn()
            .map(|_| ())
            .map_err(|error| error.to_string())
    }
    #[cfg(not(windows))]
    {
        let _ = path;
        Err("仅支持 Windows".to_string())
    }
}

fn resolve_spec(app: &tauri::AppHandle, port: u16, token: String) -> Result<LaunchSpec, String> {
    let portable = portable_root();
    let resource_dir = app.path().resource_dir().ok();
    let repo_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .map(Path::to_path_buf)
        .expect("desktop crate must live under the repository root");
    let app_root = std::env::var_os("CELLSPATIO_APP_ROOT")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            if cfg!(debug_assertions) {
                repo_root.clone()
            } else {
                resource_dir
                    .clone()
                    .unwrap_or_else(|| repo_root.clone())
                    .join("app")
            }
        });
    let candidates = python_candidates(&app_root, resource_dir.as_deref());
    let python = std::env::var_os("CELLSPATIO_PYTHON")
        .map(PathBuf::from)
        .or_else(|| find_python(&candidates))
        .or_else(|| candidates.into_iter().next())
        .ok_or_else(|| "缺少 Python 运行时".to_string())?;
    let stored = prefs_path(app, portable.as_deref())
        .ok()
        .map(|path| read_prefs(&path).data_dir)
        .flatten();
    let default_data_dir = match &portable {
        Some(root) => root.join("data"),
        None => app
            .path()
            .app_local_data_dir()
            .map(|path| path.join("data"))
            .map_err(|error| error.to_string())?,
    };
    let data_dir = resolve_data_dir(
        std::env::var_os("CELLSPATIO_HOME").map(PathBuf::from),
        stored,
        default_data_dir,
    );
    let r_home = std::env::var_os("R_HOME").map(PathBuf::from).or_else(|| {
        resource_dir
            .map(|root| root.join("runtime").join("R"))
            .filter(|path| path.join("bin").join("Rscript.exe").is_file())
    });
    Ok(LaunchSpec {
        python,
        app_root,
        data_dir: data_dir.clone(),
        log_path: data_dir.join("logs").join("desktop.log"),
        r_home,
        args: Vec::new(),
        port,
        token,
    })
}

fn bridge_script(port: u16, token: &str) -> String {
    let host = json!({
        "apiBase": format!("http://127.0.0.1:{port}"),
        "token": token,
        "startup": true,
    });
    format!("window.__CELLSPATIO_HOST__ = Object.freeze({host});")
}

pub fn run() {
    let portable = portable_root();
    let builder = tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.show();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init());
    // 窗口状态插件固定写系统配置目录；便携模式不加载，避免在文件夹外留状态。
    let builder = if portable.is_some() {
        builder
    } else {
        builder.plugin(tauri_plugin_window_state::Builder::default().build())
    };
    let app = builder
        .invoke_handler(tauri::generate_handler![
            sidecar_status,
            restart_sidecar,
            shutdown_sidecar,
            desktop_paths,
            runtime_report,
            diagnostics,
            pick_data_dir,
            pick_input,
            open_data_dir,
            open_logs,
            reveal_path,
            save_knowledge_token,
            load_knowledge_token,
            clear_knowledge_token,
            save_llm_key,
            clear_llm_key,
            window_minimize,
            window_toggle_maximize,
            window_close,
            check_updates,
            show_about
        ])
        .setup(|app| {
            let port = free_port().map_err(std::io::Error::other)?;
            let token = new_token();
            let spec =
                resolve_spec(app.handle(), port, token.clone()).map_err(std::io::Error::other)?;
            let manager = Arc::new(SidecarManager::new(spec));
            app.manage(DesktopState {
                manager: manager.clone(),
            });
            let menu = build_app_menu(app.handle())?;
            app.set_menu(menu)?;
            app.on_menu_event(handle_menu_event);
            let webview_data = manager.data_dir().join("webview");
            fs::create_dir_all(&webview_data).map_err(std::io::Error::other)?;
            let mut window_builder = WebviewWindowBuilder::new(app, "main", WebviewUrl::default())
                .title("CellSpatio")
                .decorations(false)
                .visible(false)
                .min_inner_size(720.0, 480.0)
                .data_directory(webview_data)
                .initialization_script(bridge_script(port, &token));
            // 窗口尺寸用逻辑像素：默认与记忆值都夹到 1100×680，避免在 150% 缩放的
            // 笔记本上把逻辑尺寸换算成超过屏幕的物理像素，导致右侧窗口按钮被裁掉。
            window_builder = match load_window_rect(&manager.data_dir()) {
                Some((w, h, x, y)) => window_builder
                    .inner_size(w.min(1100.0), h.min(680.0))
                    .position(x, y),
                None => window_builder.inner_size(1100.0, 680.0),
            };
            let window = window_builder.build()?;
            // 无边框窗口在 Windows 上仍会单独绘制一条原生菜单栏；改用自绘标题栏，
            // 先隐藏菜单再显示窗口，避免启动瞬间闪出「文件/编辑/视图…」。
            app.hide_menu()?;
            let _ = window.show();
            if manager.spec().python.is_file() {
                std::thread::spawn(move || {
                    manager.log_event("starting sidecar");
                    if let Err(error) = manager
                        .start()
                        .and_then(|()| manager.wait_healthy(Duration::from_secs(90)))
                    {
                        manager.log_event(&format!("sidecar failed: {error}"));
                        manager.set_error(error);
                    } else {
                        manager.log_event("sidecar ready");
                    }
                });
            } else {
                let error = format!(
                    "缺少 Python 运行时。请重新安装 CellSpatio，或设置 CELLSPATIO_PYTHON。候选：{:?}",
                    python_candidates(&manager.spec().app_root, None)
                );
                manager.log_event(&error);
                manager.set_error(error);
            }
            Ok(())
        })
        .on_window_event(|window, event| match event {
            tauri::WindowEvent::CloseRequested { api, .. } => {
                let manager = &window.state::<DesktopState>().manager;
                save_window_rect(window, &manager.data_dir());
                if manager.active_run_count() > 0 && !confirm_exit() {
                    api.prevent_close();
                }
            }
            tauri::WindowEvent::DragDrop(tauri::DragDropEvent::Drop { paths, .. }) => {
                let paths: Vec<String> = paths
                    .iter()
                    .map(|path| path.display().to_string())
                    .collect();
                if !paths.is_empty() {
                    let _ = window.emit("cellspatio://drop", paths);
                }
            }
            _ => {}
        })
        .build(tauri::generate_context!())
        .expect("failed to build CellSpatio desktop application");
    app.run(|app, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            let manager = &app.state::<DesktopState>().manager;
            manager.log_event("application exit");
            manager.stop();
        }
    });
}

#[cfg(windows)]
fn confirm_exit() -> bool {
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        MessageBoxW, IDYES, MB_ICONWARNING, MB_YESNO,
    };
    let text: Vec<u16> = "有分析正在运行。仍要退出并终止本地服务吗？\0"
        .encode_utf16()
        .collect();
    let title: Vec<u16> = "CellSpatio\0".encode_utf16().collect();
    unsafe {
        MessageBoxW(
            std::ptr::null_mut(),
            text.as_ptr(),
            title.as_ptr(),
            MB_YESNO | MB_ICONWARNING,
        ) == IDYES
    }
}

#[cfg(not(windows))]
fn confirm_exit() -> bool {
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        fs,
        io::Write,
        net::TcpListener,
        thread,
        time::{Duration, Instant},
    };

    #[test]
    fn bridge_script_carries_base_token_and_startup() {
        let script = bridge_script(9123, "secret-token");
        assert!(script.contains("\"apiBase\":\"http://127.0.0.1:9123\""));
        assert!(script.contains("\"token\":\"secret-token\""));
        assert!(script.contains("\"startup\":true"));
    }

    #[test]
    fn token_is_hex_and_per_call() {
        let first = new_token();
        let second = new_token();
        assert_eq!(first.len(), 64);
        assert!(first.chars().all(|ch| ch.is_ascii_hexdigit()));
        assert_ne!(first, second);
    }

    #[test]
    fn free_port_is_loopback_and_nonzero() {
        let port = free_port().unwrap();
        assert!(port > 0);
    }

    #[test]
    fn find_python_prefers_first_existing_candidate() {
        let root = std::env::temp_dir().join(format!("cellspatio-python-{}", std::process::id()));
        let first = root.join("first.exe");
        let second = root.join("second.exe");
        fs::create_dir_all(&root).unwrap();
        fs::write(&second, b"x").unwrap();
        assert_eq!(
            find_python(&[first.clone(), second.clone()]),
            Some(second.clone())
        );
        fs::write(&first, b"x").unwrap();
        assert_eq!(find_python(&[first.clone(), second]), Some(first));
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn python_candidates_cover_portable_runtime() {
        let candidates = python_candidates(Path::new("app"), Some(Path::new("resource")));
        assert!(candidates
            .iter()
            .any(|path| path.ends_with("runtime/python/python.exe")));
        assert!(candidates.iter().any(|path| path.starts_with("resource")));
    }

    #[test]
    fn portable_root_requires_marker_next_to_exe() {
        let root = std::env::temp_dir().join(format!("cellspatio-portable-{}", std::process::id()));
        let exe = root.join("CellSpatio.exe");
        fs::create_dir_all(&root).unwrap();
        assert_eq!(portable_root_from(&exe), None);
        fs::write(root.join(PORTABLE_MARKER), b"").unwrap();
        assert_eq!(portable_root_from(&exe), Some(root.clone()));
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn command_injects_desktop_environment() {
        let spec = LaunchSpec {
            python: PathBuf::from("python.exe"),
            app_root: PathBuf::from("app"),
            data_dir: PathBuf::from("data"),
            log_path: PathBuf::from("data/logs/desktop.log"),
            r_home: Some(PathBuf::from("runtime/R")),
            args: Vec::new(),
            port: 9123,
            token: "secret".to_string(),
        };
        let command = spec.command();
        let envs: Vec<_> = command
            .get_envs()
            .map(|(key, value)| {
                (
                    key.to_string_lossy().into_owned(),
                    value.map(|value| value.to_string_lossy().into_owned()),
                )
            })
            .collect();
        assert!(envs.contains(&("CELLSPATIO_DESKTOP".into(), Some("1".into()))));
        assert!(envs.contains(&("CELLSPATIO_LOCAL".into(), Some("1".into()))));
        assert!(envs.contains(&("CELLSPATIO_PORT".into(), Some("9123".into()))));
        assert!(envs.contains(&("CELLSPATIO_HOST_TOKEN".into(), Some("secret".into()))));
        assert!(envs.contains(&("R_HOME".into(), Some("runtime/R".into()))));
    }

    fn test_python() -> Option<PathBuf> {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .parent()?
            .to_path_buf();
        find_python(&python_candidates(&root, None))
    }

    fn fake_spec(python: PathBuf, args: Vec<String>, data_dir: PathBuf) -> LaunchSpec {
        LaunchSpec {
            python,
            app_root: data_dir.clone(),
            log_path: data_dir.join("logs").join("desktop.log"),
            data_dir,
            r_home: None,
            args,
            port: free_port().unwrap(),
            token: "smoke".to_string(),
        }
    }

    #[test]
    fn wait_healthy_reports_early_exit() {
        let Some(python) = test_python() else {
            return;
        };
        let data = std::env::temp_dir().join(format!("cellspatio-early-{}", std::process::id()));
        let manager = SidecarManager::new(fake_spec(
            python,
            vec!["-c".into(), "import sys; sys.exit(3)".into()],
            data,
        ));
        manager.start().unwrap();
        let error = manager
            .wait_healthy(Duration::from_secs(3))
            .expect_err("exited child must not become healthy");
        assert!(error.contains("已退出"), "{error}");
        manager.stop();
    }

    #[test]
    fn stop_requests_graceful_shutdown() {
        let Some(python) = test_python() else {
            return;
        };
        let data = std::env::temp_dir().join(format!("cellspatio-stop-{}", std::process::id()));
        let script = r#"
import http.server, sys, threading
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
    def do_POST(self):
        self.send_response(200); self.end_headers()
        threading.Thread(target=self.server.shutdown).start()
    def log_message(self, *args):
        pass
http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"#;
        let port = free_port().unwrap();
        let mut spec = fake_spec(
            python,
            vec!["-c".into(), script.into(), port.to_string()],
            data,
        );
        spec.port = port;
        let manager = SidecarManager::new(spec);
        manager.start().unwrap();
        manager.wait_healthy(Duration::from_secs(10)).unwrap();
        manager.stop();
        assert!(!sidecar::health_ok(port));
    }

    #[test]
    fn health_ok_accepts_200() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let handle = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut request = [0u8; 256];
            let _ = std::io::Read::read(&mut stream, &mut request);
            stream
                .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n")
                .unwrap();
        });
        let deadline = Instant::now() + Duration::from_secs(3);
        while !sidecar::health_ok(port) {
            assert!(Instant::now() < deadline);
            thread::sleep(Duration::from_millis(20));
        }
        handle.join().unwrap();
    }

    #[test]
    fn menu_action_ids_are_unique() {
        let ids = all_menu_item_ids();
        let mut unique = ids.clone();
        unique.sort_unstable();
        unique.dedup();
        assert_eq!(ids.len(), unique.len(), "菜单动作 id 必须唯一");
    }

    #[test]
    fn menu_has_five_groups() {
        let labels: Vec<&str> = MENU_GROUPS.iter().map(|group| group.label).collect();
        assert_eq!(labels, vec!["文件", "编辑", "视图", "窗口", "帮助"]);
    }

    #[test]
    fn forwarded_ids_match_expected_set() {
        assert_eq!(
            forwarded_menu_action_ids(),
            vec![
                "app.new-session",
                "app.new-project",
                "app.import",
                "app.settings",
                "view.toggle-projects",
                "view.toggle-spine",
                "view.toggle-inspector",
                "view.toggle-theme",
            ]
        );
    }

    #[test]
    fn native_actions_are_not_forwarded() {
        for id in [
            "file.open-data-dir",
            "file.open-logs",
            "window.minimize",
            "window.toggle-maximize",
            "window.close",
            "help.check-updates",
            "help.about",
            "app.quit",
        ] {
            assert!(!is_forwarded_menu_action(id), "{id} 应由 Rust 原生处理");
        }
    }

    #[test]
    fn accelerators_do_not_conflict() {
        let mut accelerators: Vec<&str> = iter_menu_items()
            .filter_map(|item| item.accelerator)
            .collect();
        let total = accelerators.len();
        accelerators.sort_unstable();
        accelerators.dedup();
        assert_eq!(total, accelerators.len(), "accelerator 不能重复");
    }
}
