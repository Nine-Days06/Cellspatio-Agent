"""Windows 桌面包必须携带方法卡片，且从安装目录解析。"""

import json
from pathlib import Path


def test_build_staging_copies_method_cards() -> None:
    """构建脚本复制代码资源目录，而不是依赖用户数据目录。"""
    build = (Path(__file__).resolve().parents[2] / "desktop" / "build-staging.ps1").read_text(
        encoding="utf-8"
    )
    commands = [
        line.strip()
        for line in build.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert any(
        'Copy-Tree -Source (Join-Path $root "knowledge_base_methods_cards")' in line
        for line in commands
    )


def test_agent_reads_method_cards_from_package_root() -> None:
    """方法卡片路径相对 src 的父目录，开发与桌面包一致。"""
    main = (Path(__file__).resolve().parents[2] / "src" / "main.py").read_text(encoding="utf-8")
    assert 'Path(__file__).resolve().parents[1] / "knowledge_base_methods_cards"' in main


def test_tauri_bundle_reads_desktop_staging() -> None:
    """Tauri 资源只从统一暂存目录取，避免新旧打包路径并存。"""
    root = Path(__file__).resolve().parents[2]
    config = json.loads((root / "desktop" / "tauri.conf.json").read_text(encoding="utf-8"))
    assert set(config["bundle"]["resources"]) == {
        "../dist/desktop/staging/app/",
        "../dist/desktop/staging/runtime/",
    }
