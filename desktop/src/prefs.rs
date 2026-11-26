//! 桌面偏好：只保存数据目录，避免把令牌或运行时状态写入配置。

use std::{
    fs,
    path::{Path, PathBuf},
};

use serde::{Deserialize, Serialize};

#[derive(Debug, Default, Deserialize, PartialEq, Serialize)]
pub struct Prefs {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub data_dir: Option<PathBuf>,
}

/// 读取偏好；损坏或缺失时回到默认值，不影响启动。
pub fn read(path: &Path) -> Prefs {
    fs::read(path)
        .ok()
        .and_then(|bytes| serde_json::from_slice(&bytes).ok())
        .unwrap_or_default()
}

/// 原子替换偏好文件，避免写到一半留下坏 JSON。
pub fn write(path: &Path, prefs: &Prefs) -> std::io::Result<()> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent)?;
    }
    let temporary = path.with_extension("json.tmp");
    fs::write(&temporary, serde_json::to_vec_pretty(prefs)?)?;
    fs::rename(temporary, path)
}

/// 环境变量优先，其次用户选择，最后才是默认目录。
pub fn resolve_data_dir(
    env: Option<PathBuf>,
    stored: Option<PathBuf>,
    default: PathBuf,
) -> PathBuf {
    env.or(stored).unwrap_or(default)
}

/// 只允许打开数据或日志目录内的路径；调用方传入固定目录，不接受前端任意路径。
pub fn path_within(root: &Path, target: &Path) -> bool {
    match (root.canonicalize(), target.canonicalize()) {
        (Ok(root), Ok(target)) => target.starts_with(root),
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn prefs_round_trip_with_chinese_and_spaces() {
        let dir = std::env::temp_dir().join(format!("cellspatio-prefs-{}", std::process::id()));
        let path = dir.join("desktop.json");
        let prefs = Prefs {
            data_dir: Some(PathBuf::from("D:/研究 数据/cellspatio")),
        };
        write(&path, &prefs).unwrap();
        assert_eq!(read(&path), prefs);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn damaged_prefs_fall_back_to_default() {
        let dir = std::env::temp_dir().join(format!("cellspatio-bad-{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let path = dir.join("desktop.json");
        fs::write(&path, b"not json").unwrap();
        assert_eq!(read(&path), Prefs::default());
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn data_dir_precedence_is_env_then_stored_then_default() {
        let env = Some(PathBuf::from("env"));
        let stored = Some(PathBuf::from("stored"));
        assert_eq!(
            resolve_data_dir(env, stored.clone(), PathBuf::from("default")),
            PathBuf::from("env")
        );
        assert_eq!(
            resolve_data_dir(None, stored, PathBuf::from("default")),
            PathBuf::from("stored")
        );
        assert_eq!(
            resolve_data_dir(None, None, PathBuf::from("default")),
            PathBuf::from("default")
        );
    }

    #[test]
    fn path_within_rejects_sibling_and_outside_paths() {
        let root = std::env::temp_dir().join(format!("cellspatio-root-{}", std::process::id()));
        let inside = root.join("logs").join("desktop.log");
        let outside = root.with_extension("other");
        fs::create_dir_all(root.join("logs")).unwrap();
        fs::write(&inside, b"x").unwrap();
        fs::create_dir_all(&outside).unwrap();
        assert!(path_within(&root, &inside));
        assert!(!path_within(&root, &outside));
    }
}
