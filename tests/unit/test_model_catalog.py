"""models.dev 模型目录：裁剪、能力映射、缓存读写与失败回退。"""

from pathlib import Path

from src.model_catalog import ModelCatalog, build_catalog

_PAYLOAD = {
    "openai": {
        "models": {
            "gpt-5.4": {
                "id": "gpt-5.4",
                "name": "GPT-5.4",
                "reasoning_options": {"type": "effort", "values": ["none", "low", "high"]},
            },
            "gpt-4o": {"id": "gpt-4o", "name": "GPT-4o"},
            "text-embedding-3-large": {
                "id": "text-embedding-3-large",
                "name": "Embedding",
                "modalities": {"input": ["text"], "output": ["embedding"]},
            },
            "gpt-image-2": {
                "id": "gpt-image-2",
                "name": "Image",
                "modalities": {"input": ["text"], "output": ["image"]},
            },
        }
    },
    "zhipuai": {
        "models": {
            "glm-4.7": {
                "id": "glm-4.7",
                "name": "GLM-4.7",
                "reasoning_options": [{"type": "toggle"}],
            },
            "glm-5.3": {
                "id": "glm-5.3",
                "name": "GLM-5.3",
                "reasoning_options": {"type": "effort", "values": ["low", "high", "max"]},
            },
        }
    },
    "not-a-preset": {"models": {"x": {"id": "x"}}},
}


def test_build_catalog_crops_unknown_providers_and_maps_efforts():
    catalog = build_catalog(_PAYLOAD)

    assert set(catalog) == {"openai", "zhipu"}
    openai = {model["id"]: model for model in catalog["openai"]}
    assert openai["gpt-5.4"]["efforts"] == ["none", "low", "high"]
    assert openai["gpt-5.4"]["effort_param"] == "reasoning_effort"
    assert openai["gpt-4o"]["efforts"] == []
    assert set(openai) == {"gpt-5.4", "gpt-4o"}


def test_build_catalog_maps_toggle_to_on():
    zhipu = {model["id"]: model for model in build_catalog(_PAYLOAD)["zhipu"]}

    assert zhipu["glm-4.7"]["efforts"] == ["on"]
    assert zhipu["glm-4.7"]["effort_param"] == "thinking"
    # 智谱客户端只支持 thinking 开关，目录里的 effort 档位降为开关。
    assert zhipu["glm-5.3"]["efforts"] == ["on"]
    assert zhipu["glm-5.3"]["effort_param"] == "thinking"


def test_fetch_failure_falls_back_to_static(tmp_path: Path):
    def offline(url: str) -> dict:
        raise OSError("offline")

    catalog = ModelCatalog(tmp_path / "models_dev.json", fetcher=offline)

    assert catalog.refresh_now() is False
    assert catalog.models_for("openai") is None


def test_cache_is_reused_without_network(tmp_path: Path):
    path = tmp_path / "models_dev.json"
    assert ModelCatalog(path, fetcher=lambda url: _PAYLOAD).refresh_now() is True

    def no_fetch(url: str) -> dict:
        raise AssertionError("cache hit must not fetch")

    reloaded = ModelCatalog(path, fetcher=no_fetch)

    assert reloaded.models_for("openai")[0]["id"] == "gpt-5.4"


def test_legacy_cache_without_version_is_discarded(tmp_path: Path):
    path = tmp_path / "models_dev.json"
    path.write_text(
        '{"providers": {"openai": [{"id": "text-embedding-3-large"}]}}',
        encoding="utf-8",
    )

    catalog = ModelCatalog(path, fetcher=lambda url: _PAYLOAD)

    assert catalog.models_for("openai") is None
