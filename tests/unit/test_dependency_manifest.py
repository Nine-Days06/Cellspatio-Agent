"""回归守卫：运行时依赖在 pyproject 与 requirements.txt 中保持一致。

便携版按 requirements.txt 安装运行时；只写在 pyproject 里的依赖会缺包。
"""

import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_TOML_NAME = re.compile(r"^\s*[\"']([A-Za-z0-9][A-Za-z0-9._-]*)")
_REQ_NAME = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")


def _normalize(name: str) -> str:
    return name.lower().replace("_", "-").replace(".", "-")


def _pyproject_dependencies() -> set[str]:
    text = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    block = re.search(r"^dependencies\s*=\s*\[(.*?)^\]", text, re.M | re.S)
    assert block, "pyproject.toml 缺少 [project] dependencies"
    names = (_TOML_NAME.match(line) for line in block.group(1).splitlines())
    return {_normalize(match.group(1)) for match in names if match}


def _requirement_names() -> set[str]:
    names: set[str] = set()
    for line in (_ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        match = _REQ_NAME.match(line)
        if match:
            names.add(_normalize(match.group(1)))
    return names


def test_runtime_dependencies_match_requirements() -> None:
    """pyproject 声明的运行时依赖必须都在 requirements.txt 里。"""
    missing = _pyproject_dependencies() - _requirement_names()
    assert not missing, f"requirements.txt 缺少运行时依赖: {sorted(missing)}"
