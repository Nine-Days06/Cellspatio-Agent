use std::{
    collections::VecDeque,
    fs::{self, File, OpenOptions},
    io::{BufRead, BufReader, Read, Write},
    net::{SocketAddr, TcpListener, TcpStream},
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
    sync::{Arc, Mutex},
    thread,
    time::{Duration, Instant},
};

use rand::{rngs::OsRng, RngCore};
use serde::Serialize;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

const LOG_TAIL: usize = 40;
const LOG_ROTATE_BYTES: u64 = 5 * 1024 * 1024;

/// 一次启动所需的全部路径与端口。
#[derive(Clone, Debug)]
pub struct LaunchSpec {
    pub python: PathBuf,
    pub app_root: PathBuf,
    pub data_dir: PathBuf,
    pub log_path: PathBuf,
    pub r_home: Option<PathBuf>,
    pub args: Vec<String>,
    pub port: u16,
    pub token: String,
}

impl LaunchSpec {
    /// 构造 sidecar 命令；测试可直接检查注入的环境变量。
    pub fn command(&self) -> Command {
        crate::migrate_legacy_llm_key(&self.data_dir);
        let mut command = Command::new(&self.python);
        if self.args.is_empty() {
            command.arg("-m").arg("src.api");
        } else {
            command.args(&self.args);
        }
        command
            .current_dir(&self.data_dir)
            .env("CELLSPATIO_LOCAL", "1")
            .env("CELLSPATIO_DESKTOP", "1")
            .env("CELLSPATIO_NO_BROWSER", "1")
            .env("CELLSPATIO_PORT", self.port.to_string())
            .env("CELLSPATIO_HOST_TOKEN", &self.token)
            .env("PYTHONPATH", &self.app_root)
            .env("TEMP", self.data_dir.join("tmp"))
            .env("TMP", self.data_dir.join("tmp"))
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        if let Some(r_home) = &self.r_home {
            command.env("R_HOME", r_home);
        }
        let keys = crate::llm_keys();
        if !keys.is_empty() {
            let map: serde_json::Map<String, serde_json::Value> = keys
                .into_iter()
                .map(|(provider, key)| (provider, serde_json::Value::String(key)))
                .collect();
            command.env(
                "CELLSPATIO_LLM_KEYS",
                serde_json::Value::Object(map).to_string(),
            );
        }
        if let Some(key) = crate::llm_key() {
            command.env("CELLSPATIO_LLM_API_KEY", key);
        }
        #[cfg(windows)]
        command.creation_flags(CREATE_NO_WINDOW);
        command
    }
}

#[derive(Debug, Serialize)]
pub struct SidecarStatus {
    pub running: bool,
    pub port: u16,
    pub log_path: String,
    pub last_error: Option<String>,
    pub log_tail: Vec<String>,
}

pub struct SidecarManager {
    spec: LaunchSpec,
    child: Mutex<Option<Child>>,
    lines: Arc<Mutex<VecDeque<String>>>,
    last_error: Mutex<Option<String>>,
}

impl SidecarManager {
    pub fn new(spec: LaunchSpec) -> Self {
        Self {
            spec,
            child: Mutex::new(None),
            lines: Arc::new(Mutex::new(VecDeque::with_capacity(LOG_TAIL))),
            last_error: Mutex::new(None),
        }
    }

    /// 启动 sidecar 并把 stdout/stderr 追加到日志文件。
    pub fn start(&self) -> Result<(), String> {
        self.stop();
        fs::create_dir_all(&self.spec.data_dir).map_err(|e| e.to_string())?;
        fs::create_dir_all(self.spec.data_dir.join("tmp")).map_err(|e| e.to_string())?;
        if let Some(parent) = self.spec.log_path.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        rotate_log(&self.spec.log_path);
        let log = Arc::new(Mutex::new(
            OpenOptions::new()
                .create(true)
                .append(true)
                .open(&self.spec.log_path)
                .map_err(|e| e.to_string())?,
        ));
        let mut child = self.spec.command().spawn().map_err(|e| e.to_string())?;
        if let Some(stdout) = child.stdout.take() {
            self.pipe(stdout, log.clone());
        }
        if let Some(stderr) = child.stderr.take() {
            self.pipe(stderr, log);
        }
        *self.child.lock().unwrap() = Some(child);
        *self.last_error.lock().unwrap() = None;
        Ok(())
    }

    pub fn data_dir(&self) -> PathBuf {
        self.spec.data_dir.clone()
    }

    pub fn spec(&self) -> LaunchSpec {
        self.spec.clone()
    }

    pub fn log_dir(&self) -> PathBuf {
        self.spec
            .log_path
            .parent()
            .map(Path::to_path_buf)
            .unwrap_or_else(|| self.spec.data_dir.join("logs"))
    }

    fn pipe<R: std::io::Read + Send + 'static>(&self, stream: R, log: Arc<Mutex<File>>) {
        let tail = self.lines.clone();
        let token = self.spec.token.clone();
        let app_root = self.spec.app_root.clone();
        let data_dir = self.spec.data_dir.clone();
        let path = self.spec.log_path.clone();
        thread::spawn(move || {
            for line in BufReader::new(stream).lines().map_while(Result::ok) {
                let line = redact_line(&line, &token, &app_root, &data_dir);
                if let Ok(mut file) = log.lock() {
                    append_line(&mut file, &path, &line);
                }
                if let Ok(mut tail) = tail.lock() {
                    if tail.len() == LOG_TAIL {
                        tail.pop_front();
                    }
                    tail.push_back(line);
                }
            }
        });
    }

    pub fn stop(&self) {
        let mut guard = self.child.lock().unwrap();
        if let Some(mut child) = guard.take() {
            let _ = request_shutdown(self.spec.port, &self.spec.token);
            let deadline = Instant::now() + Duration::from_secs(5);
            let mut exited = false;
            while Instant::now() < deadline {
                if let Ok(Some(_)) = child.try_wait() {
                    exited = true;
                    break;
                }
                thread::sleep(Duration::from_millis(100));
            }
            if !exited {
                kill_tree(&mut child);
            }
            let _ = child.wait();
        }
    }

    pub fn set_error(&self, error: String) {
        *self.last_error.lock().unwrap() = Some(error);
    }

    /// 追加桌面生命周期事件；不记录 token。
    pub fn log_event(&self, message: &str) {
        rotate_log(&self.spec.log_path);
        let _ = OpenOptions::new()
            .create(true)
            .append(true)
            .open(&self.spec.log_path)
            .and_then(|mut file| {
                let stamp = std::time::SystemTime::now()
                    .duration_since(std::time::UNIX_EPOCH)
                    .map(|duration| duration.as_secs())
                    .unwrap_or(0);
                writeln!(file, "[{stamp}] {message}")
            });
    }

    /// 等待 /health 返回 200；子进程提前退出时立即失败。
    pub fn wait_healthy(&self, timeout: Duration) -> Result<(), String> {
        let deadline = Instant::now() + timeout;
        loop {
            {
                let mut guard = self.child.lock().unwrap();
                if let Some(child) = guard.as_mut() {
                    if let Some(status) = child.try_wait().map_err(|e| e.to_string())? {
                        *guard = None;
                        return Err(format!("本地服务已退出（{}）", status));
                    }
                } else {
                    return Err("本地服务未启动".to_string());
                }
            }
            if health_ok(self.spec.port) {
                return Ok(());
            }
            if Instant::now() >= deadline {
                return Err("等待本地服务健康检查超时".to_string());
            }
            thread::sleep(Duration::from_millis(250));
        }
    }

    pub fn status(&self) -> SidecarStatus {
        let mut running = false;
        {
            let mut guard = self.child.lock().unwrap();
            if let Some(child) = guard.as_mut() {
                match child.try_wait() {
                    Ok(None) => running = true,
                    Ok(Some(status)) => {
                        *guard = None;
                        self.set_error(format!("本地服务已退出（{}）", status));
                    }
                    Err(error) => self.set_error(error.to_string()),
                }
            }
        }
        SidecarStatus {
            running,
            port: self.spec.port,
            log_path: self.spec.log_path.display().to_string(),
            last_error: self.last_error.lock().unwrap().clone(),
            log_tail: self.lines.lock().unwrap().iter().cloned().collect(),
        }
    }

    /// 查询所有工作区的运行中阶段，关闭窗口前用来决定是否弹确认。
    pub fn active_run_count(&self) -> usize {
        active_run_count(self.spec.port, &self.spec.token)
    }
}

fn redact_line(line: &str, token: &str, app_root: &Path, data_dir: &Path) -> String {
    let mut text = if token.is_empty() {
        line.to_string()
    } else {
        line.replace(token, "<token>")
    };
    let root = app_root.to_string_lossy();
    if !root.is_empty() {
        text = text.replace(root.as_ref(), "<app>");
        text = text.replace(&root.replace('\\', "/"), "<app>");
    }
    let folders = [
        data_dir.to_string_lossy().to_string(),
        data_dir.to_string_lossy().replace('\\', "/"),
    ];
    for folder in folders {
        if !folder.is_empty() {
            text = text.replace(&folder, "<data>");
        }
    }
    for marker in ["sk-", "xoxb-", "AIza"] {
        while let Some(start) = text.find(marker) {
            let end = text[start..]
                .find(|ch: char| ch.is_whitespace() || "\"',)".contains(ch))
                .map(|offset| start + offset)
                .unwrap_or(text.len());
            text.replace_range(start..end, "<key>");
        }
    }
    text
}

pub fn health_ok(port: u16) -> bool {
    matches!(
        request(port, "GET", "/health", None, Duration::from_millis(800)),
        Some(response) if response.starts_with("HTTP/1.1 200") || response.starts_with("HTTP/1.0 200")
    )
}

fn request(
    port: u16,
    method: &str,
    path: &str,
    token: Option<&str>,
    timeout: Duration,
) -> Option<String> {
    let address = SocketAddr::from(([127, 0, 0, 1], port));
    let mut stream = TcpStream::connect_timeout(&address, timeout).ok()?;
    let _ = stream.set_read_timeout(Some(timeout));
    let auth = token
        .map(|token| format!("Authorization: Bearer {token}\r\n"))
        .unwrap_or_default();
    let request = format!(
        "{method} {path} HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n{auth}Content-Length: 0\r\n\r\n"
    );
    stream.write_all(request.as_bytes()).ok()?;
    let mut response = String::new();
    stream.read_to_string(&mut response).ok()?;
    Some(response)
}

fn request_shutdown(port: u16, token: &str) -> bool {
    request(
        port,
        "POST",
        "/api/desktop/shutdown",
        Some(token),
        Duration::from_millis(800),
    )
    .map(|response| response.starts_with("HTTP/1.1 200") || response.starts_with("HTTP/1.0 200"))
    .unwrap_or(false)
}

fn active_run_count(port: u16, token: &str) -> usize {
    let Some(response) = request(
        port,
        "GET",
        "/api/desktop/active-runs",
        Some(token),
        Duration::from_millis(800),
    ) else {
        return 0;
    };
    let Some(body) = response.split_once("\r\n\r\n").map(|(_, body)| body) else {
        return 0;
    };
    serde_json::from_str::<serde_json::Value>(body)
        .ok()
        .and_then(|value| value["active"].as_array().map(Vec::len))
        .unwrap_or(0)
}

fn rotate_log(path: &Path) {
    let Ok(metadata) = fs::metadata(path) else {
        return;
    };
    if metadata.len() < LOG_ROTATE_BYTES {
        return;
    }
    let old = path.with_extension("log.1");
    let _ = fs::remove_file(&old);
    let _ = fs::rename(path, old);
}

fn append_line(file: &mut File, path: &Path, line: &str) {
    if file
        .metadata()
        .map(|meta| meta.len() >= LOG_ROTATE_BYTES)
        .unwrap_or(false)
    {
        rotate_log(path);
        if let Ok(fresh) = OpenOptions::new().create(true).append(true).open(path) {
            *file = fresh;
        }
    }
    let _ = writeln!(file, "{line}");
}

fn kill_tree(child: &mut Child) {
    #[cfg(windows)]
    {
        let pid = child.id().to_string();
        let mut command = Command::new("taskkill");
        command
            .args(["/PID", &pid, "/T", "/F"])
            .creation_flags(CREATE_NO_WINDOW);
        let _ = command.status();
    }
    #[cfg(not(windows))]
    {
        let _ = child.kill();
    }
}

pub fn free_port() -> Result<u16, String> {
    let listener = TcpListener::bind("127.0.0.1:0").map_err(|e| e.to_string())?;
    let port = listener.local_addr().map_err(|e| e.to_string())?.port();
    drop(listener);
    Ok(port)
}

pub fn new_token() -> String {
    let mut bytes = [0u8; 32];
    OsRng.fill_bytes(&mut bytes);
    bytes.iter().map(|byte| format!("{byte:02x}")).collect()
}

pub fn find_python(candidates: &[PathBuf]) -> Option<PathBuf> {
    candidates.iter().find(|path| path.is_file()).cloned()
}

pub fn python_candidates(app_root: &Path, resource_dir: Option<&Path>) -> Vec<PathBuf> {
    let mut candidates = vec![
        app_root.join(".venv").join("Scripts").join("python.exe"),
        app_root.join("runtime").join("python").join("python.exe"),
        app_root
            .join("runtime")
            .join("venv")
            .join("Scripts")
            .join("python.exe"),
    ];
    if let Some(resource) = resource_dir {
        candidates.push(resource.join("runtime").join("python").join("python.exe"));
        candidates.push(
            resource
                .join("runtime")
                .join("venv")
                .join("Scripts")
                .join("python.exe"),
        );
    }
    candidates
}

#[cfg(test)]
mod tests {
    use super::redact_line;
    use std::path::Path;

    #[test]
    fn redacts_host_token_and_api_keys() {
        let text = redact_line(
            r"token=abc123 key=sk-live-42 root=D:\Project\App\src data=D:\Project\Data\knowledge",
            "abc123",
            Path::new(r"D:\Project\App"),
            Path::new(r"D:\Project\Data"),
        );
        assert_eq!(
            text,
            "token=<token> key=<key> root=<app>\\src data=<data>\\knowledge"
        );
    }
}
