"""桌面模型设置：读取预设、保存设置、热切换与测试连接的契约。"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from src.api.app import create_app
from src.llm_settings import PRESETS, LlmSettingsStore
from src.main import CellSpatioAgent
from src.model_catalog import ModelCatalog
from tests.unit.fakes import FakeAgent

_AUTH = {"Authorization": "Bearer host-token"}


def _client(
    tmp_path: Path, monkeypatch, catalog: ModelCatalog | None = None
) -> tuple[TestClient, SimpleNamespace]:
    """构造桌面客户端；设置文件放临时目录，避免污染用户数据。"""
    monkeypatch.setenv("CELLSPATIO_DESKTOP", "1")
    monkeypatch.setenv("CELLSPATIO_HOST_TOKEN", "host-token")
    agent = FakeAgent()
    agent.llm_settings_store = LlmSettingsStore(tmp_path / "llm.json")
    agent.model_catalog = catalog
    agent.llm_api_keys = {}
    agent.connected_providers = lambda: [
        preset["id"]
        for preset in PRESETS
        if not preset.get("requires_key", True) or preset["id"] in agent.llm_api_keys
    ]
    agent.llm_configured = False
    switched: list[tuple[str, str]] = []
    efforts: list[str | None] = []

    def apply_llm(
        provider: str,
        model: str,
        base_url: str = "",
        api_key: str = "",
        reasoning_effort: str | None = None,
    ) -> None:
        switched.append((provider, model))
        efforts.append(reasoning_effort)
        if api_key:
            agent.llm_api_keys[provider] = api_key
        agent.llm_model = model or "resolved"
        agent.llm_configured = True

    agent.apply_llm = apply_llm

    def clear_llm_key(provider: str | None = None) -> None:
        if provider:
            agent.llm_api_keys.pop(provider, None)
        else:
            agent.llm_api_keys.clear()

    agent.clear_llm_key = clear_llm_key
    return TestClient(create_app(agent)), SimpleNamespace(
        agent=agent, switched=switched, efforts=efforts
    )


def test_llm_settings_expose_presets(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    response = client.get("/api/llm/settings", headers=_AUTH)

    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    providers = {preset["id"] for preset in body["presets"]}
    assert {"zhipu", "openai", "deepseek", "custom"} <= providers
    assert "api_key" not in body


def test_llm_presets_fall_back_to_static_models(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    body = client.get("/api/llm/settings", headers=_AUTH).json()

    openai = next(preset for preset in body["presets"] if preset["id"] == "openai")
    assert openai["models"][0] == {
        "id": "gpt-4o",
        "name": "gpt-4o",
        "efforts": [],
        "effort_param": "reasoning_effort",
    }


def test_llm_presets_use_catalog_model_capabilities(tmp_path: Path, monkeypatch) -> None:
    catalog = ModelCatalog(
        tmp_path / "models_dev.json",
        fetcher=lambda url: {
            "openai": {
                "models": {
                    "gpt-5.4": {
                        "id": "gpt-5.4",
                        "name": "GPT-5.4",
                        "reasoning_options": {"type": "effort", "values": ["low", "high"]},
                    }
                }
            }
        },
    )
    assert catalog.refresh_now() is True
    client, _ = _client(tmp_path, monkeypatch, catalog)

    body = client.get("/api/llm/settings", headers=_AUTH).json()

    openai = next(preset for preset in body["presets"] if preset["id"] == "openai")
    assert openai["models"] == [
        {
            "id": "gpt-5.4",
            "name": "GPT-5.4",
            "efforts": ["low", "high"],
            "effort_param": "reasoning_effort",
        }
    ]


def test_llm_connected_providers_exclude_keyless_and_never_leak_keys(
    tmp_path: Path, monkeypatch
) -> None:
    client, ctx = _client(tmp_path, monkeypatch)
    ctx.agent.llm_api_keys["deepseek"] = "sk-secret"

    response = client.get("/api/llm/settings", headers=_AUTH)

    body = response.json()
    assert set(body["connected"]) == {"deepseek", "ollama"}
    deepseek = next(preset for preset in body["presets"] if preset["id"] == "deepseek")
    assert deepseek["connected"] is True
    assert "sk-secret" not in response.text


def test_llm_clear_key_only_targets_provider(tmp_path: Path, monkeypatch) -> None:
    client, ctx = _client(tmp_path, monkeypatch)
    ctx.agent.llm_api_keys.update({"deepseek": "sk-a", "openai": "sk-b"})

    response = client.post("/api/llm/clear-key", headers=_AUTH, json={"provider": "deepseek"})

    assert set(response.json()["connected"]) == {"openai", "ollama"}
    assert ctx.agent.llm_api_keys == {"openai": "sk-b"}


def test_llm_settings_save_switches_and_persists(tmp_path: Path, monkeypatch) -> None:
    client, ctx = _client(tmp_path, monkeypatch)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "deepseek", "model": "deepseek-chat", "api_key": "sk-test"},
    )

    assert response.status_code == 200
    assert ctx.switched == [("deepseek", "deepseek-chat")]
    assert response.json()["configured"] is True
    saved = LlmSettingsStore(tmp_path / "llm.json").get()
    assert (saved.provider, saved.model) == ("deepseek", "deepseek-chat")
    assert "sk-test" not in (tmp_path / "llm.json").read_text(encoding="utf-8")


def test_llm_reasoning_effort_round_trips(tmp_path: Path, monkeypatch) -> None:
    catalog = ModelCatalog(
        tmp_path / "models_dev.json",
        fetcher=lambda url: {
            "openai": {
                "models": {
                    "gpt-5.4": {
                        "id": "gpt-5.4",
                        "name": "GPT-5.4",
                        "reasoning_options": {"type": "effort", "values": ["low", "high"]},
                    }
                }
            }
        },
    )
    assert catalog.refresh_now() is True
    client, ctx = _client(tmp_path, monkeypatch, catalog)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "openai", "model": "gpt-5.4", "reasoning_effort": " high "},
    )

    assert response.status_code == 200
    assert response.json()["reasoning_effort"] == "high"
    assert ctx.efforts == ["high"]
    saved = LlmSettingsStore(tmp_path / "llm.json").get()
    assert saved.reasoning_effort == "high"


def test_llm_clears_unsupported_reasoning_effort(tmp_path: Path, monkeypatch) -> None:
    catalog = ModelCatalog(
        tmp_path / "models_dev.json",
        fetcher=lambda url: {
            "openai": {
                "models": {
                    "gpt-5.4": {
                        "id": "gpt-5.4",
                        "reasoning_options": {"type": "effort", "values": ["low", "high"]},
                    },
                    "gpt-4o": {"id": "gpt-4o"},
                }
            }
        },
    )
    assert catalog.refresh_now() is True
    client, ctx = _client(tmp_path, monkeypatch, catalog)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "openai", "model": "gpt-5.4", "reasoning_effort": "max"},
    )
    assert response.json()["reasoning_effort"] == ""
    assert ctx.efforts == [""]

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "openai", "model": "gpt-5.4", "reasoning_effort": "high"},
    )
    assert response.json()["reasoning_effort"] == "high"

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "openai", "model": "gpt-4o"},
    )
    assert response.json()["reasoning_effort"] == ""
    assert ctx.efforts == ["", "high", ""]


def test_llm_normalizes_effort_against_default_model(tmp_path: Path, monkeypatch) -> None:
    catalog = ModelCatalog(
        tmp_path / "models_dev.json",
        fetcher=lambda url: {
            "openai": {
                "models": {
                    "gpt-4o": {
                        "id": "gpt-4o",
                        "reasoning_options": {"type": "effort", "values": ["low", "high"]},
                    },
                    "gpt-5.4": {
                        "id": "gpt-5.4",
                        "reasoning_options": {"type": "effort", "values": ["low", "high"]},
                    },
                }
            }
        },
    )
    assert catalog.refresh_now() is True
    client, ctx = _client(tmp_path, monkeypatch, catalog)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "openai", "model": "", "reasoning_effort": "high"},
    )

    assert response.json()["reasoning_effort"] == "high"
    assert ctx.efforts == ["high"]


def test_llm_disabled_models_round_trip(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={
            "provider": "openai",
            "model": "gpt-4o",
            "api_key": "sk-test",
            "disabled_models": {"openai": ["gpt-4o-mini"]},
        },
    )

    assert response.status_code == 200
    assert response.json()["disabled_models"] == {"openai": ["gpt-4o-mini"]}
    saved = LlmSettingsStore(tmp_path / "llm.json").get()
    assert saved.disabled_models == {"openai": ["gpt-4o-mini"]}


def test_llm_rejects_disabled_models_for_unconnected_provider(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={
            "provider": "openai",
            "model": "gpt-4o",
            "api_key": "sk-test",
            "disabled_models": {"deepseek": ["deepseek-chat"]},
        },
    )

    assert response.status_code == 400
    assert "未连接" in response.json()["detail"]


def test_llm_keeps_stale_disabled_entries_after_key_removal(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)
    saved = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={
            "provider": "openai",
            "model": "gpt-4o",
            "api_key": "sk-test",
            "disabled_models": {"openai": ["gpt-4o-mini"]},
        },
    )
    assert saved.status_code == 200
    client.post("/api/llm/clear-key", headers=_AUTH, json={"provider": "openai"})

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={
            "provider": "ollama",
            "model": "llama3.2",
            "disabled_models": {"openai": ["gpt-4o-mini"]},
        },
    )

    assert response.status_code == 200
    assert response.json()["disabled_models"] == {"openai": ["gpt-4o-mini"]}

    rejected = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={
            "provider": "ollama",
            "model": "llama3.2",
            "disabled_models": {"deepseek": ["deepseek-chat"]},
        },
    )
    assert rejected.status_code == 400
    assert "未连接" in rejected.json()["detail"]


def test_llm_rejects_unknown_disabled_model(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={
            "provider": "openai",
            "model": "gpt-4o",
            "api_key": "sk-test",
            "disabled_models": {"openai": ["not-a-model"]},
        },
    )

    assert response.status_code == 400
    assert "模型不存在" in response.json()["detail"]


def test_llm_rejects_disabling_current_model(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={
            "provider": "openai",
            "model": "gpt-4o",
            "api_key": "sk-test",
            "disabled_models": {"openai": ["gpt-4o"]},
        },
    )

    assert response.status_code == 400
    assert "先切换" in response.json()["detail"]


def test_llm_test_reports_failure_without_raising(tmp_path: Path, monkeypatch) -> None:
    client, _ = _client(tmp_path, monkeypatch)

    response = client.post(
        "/api/llm/test",
        headers=_AUTH,
        json={"provider": "custom", "model": "m", "base_url": "", "api_key": "k"},
    )

    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert response.json()["error"]


def test_llm_test_redacts_stored_provider_key(tmp_path: Path, monkeypatch) -> None:
    client, ctx = _client(tmp_path, monkeypatch)
    ctx.agent.llm_api_keys["openai"] = "sk-stored-secret"

    def explode(*args: object) -> None:
        raise RuntimeError("invalid key sk-stored-secret")

    monkeypatch.setattr("src.api.routes_llm.build_llm_client", explode)
    response = client.post(
        "/api/llm/test",
        headers=_AUTH,
        json={"provider": "openai", "model": "gpt-4o"},
    )

    assert response.status_code == 200
    assert "sk-stored-secret" not in response.text
    assert "***" in response.json()["error"]


def test_llm_save_without_key_still_applies_and_persists_onboarding(
    tmp_path: Path, monkeypatch
) -> None:
    client, ctx = _client(tmp_path, monkeypatch)

    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "openai", "model": "gpt-4o", "onboarded": True},
    )

    assert response.status_code == 200
    assert ctx.switched == [("openai", "gpt-4o")]
    saved = LlmSettingsStore(tmp_path / "llm.json").get()
    assert saved.onboarded is True


def test_llm_save_without_key_persists_selection_when_key_missing(
    tmp_path: Path, monkeypatch
) -> None:
    client, ctx = _client(tmp_path, monkeypatch)

    def fail(
        provider: str,
        model: str,
        base_url: str = "",
        api_key: str = "",
        reasoning_effort: str | None = None,
    ) -> None:
        raise ValueError("缺少 API Key")

    ctx.agent.apply_llm = fail
    response = client.put(
        "/api/llm/settings",
        headers=_AUTH,
        json={"provider": "openai", "model": "gpt-4o", "onboarded": True},
    )

    assert response.status_code == 200
    assert response.json()["configured"] is False
    saved = LlmSettingsStore(tmp_path / "llm.json").get()
    assert (saved.provider, saved.model, saved.onboarded) == ("openai", "gpt-4o", True)


def test_apply_llm_reuses_in_memory_key(monkeypatch) -> None:
    """首次保存 Key 后未重启时，留空再保存应复用内存中的 Key。"""
    agent = CellSpatioAgent.__new__(CellSpatioAgent)
    agent.llm_api_key = "sk-memory"
    agent.llm_api_keys = {}
    for name in (
        "intent_parser",
        "r_script_generator",
        "result_explainer",
        "code_repairer",
        "agent_runtime",
    ):
        setattr(agent, name, SimpleNamespace())
    captured: list[str] = []

    def fake_build(provider: str, model: str, base_url: str, api_key: str):
        captured.append(api_key)
        return object(), model or "resolved"

    monkeypatch.setattr("src.main.build_llm_client", fake_build)
    agent.apply_llm("openai", "gpt-4o", "https://api.openai.com/v1")

    assert captured == ["sk-memory"]
    assert agent.llm_configured is True


def test_apply_llm_prefers_provider_key_then_legacy(monkeypatch) -> None:
    """每个供应商先用自己的 Key，找不到再回退旧版单 Key。"""
    agent = CellSpatioAgent.__new__(CellSpatioAgent)
    agent.llm_api_key = "sk-legacy"
    agent.llm_api_keys = {"deepseek": "sk-deep"}
    for name in (
        "intent_parser",
        "r_script_generator",
        "result_explainer",
        "code_repairer",
        "agent_runtime",
    ):
        setattr(agent, name, SimpleNamespace())
    captured: list[str] = []

    def fake_build(provider: str, model: str, base_url: str, api_key: str):
        captured.append(api_key)
        return object(), model or "resolved"

    monkeypatch.setattr("src.main.build_llm_client", fake_build)

    agent.apply_llm("deepseek", "deepseek-chat")
    agent.apply_llm("openai", "gpt-4o")

    assert captured == ["sk-deep", "sk-legacy"]


def test_connected_providers_counts_keyless_and_can_clear_one() -> None:
    agent = CellSpatioAgent.__new__(CellSpatioAgent)
    agent.llm_api_keys = {"openai": "sk"}
    agent.llm_api_key = ""

    assert agent.connected_providers() == ["openai", "ollama"]

    agent.clear_llm_key("openai")

    assert agent.connected_providers() == ["ollama"]


def test_apply_llm_syncs_reasoning_effort_to_runtime(monkeypatch) -> None:
    """保存强度后运行时立即使用；参数样式由供应商预设决定。"""
    agent = CellSpatioAgent.__new__(CellSpatioAgent)
    agent.llm_api_key = "sk"
    agent.llm_api_keys = {}
    for name in (
        "intent_parser",
        "r_script_generator",
        "result_explainer",
        "code_repairer",
        "agent_runtime",
    ):
        setattr(agent, name, SimpleNamespace())

    monkeypatch.setattr("src.main.build_llm_client", lambda *args: (object(), "resolved"))
    agent.apply_llm("openai", "gpt-4o", reasoning_effort="high")

    assert agent.agent_runtime.reasoning_effort == "high"
    assert agent.agent_runtime.effort_style == "reasoning_effort"

    agent.apply_llm("zhipu", "glm-4.6", reasoning_effort="medium")

    assert agent.agent_runtime.reasoning_effort == "medium"
    assert agent.agent_runtime.effort_style == "thinking"


def test_startup_drops_effort_not_in_catalog(tmp_path: Path) -> None:
    catalog = ModelCatalog(
        tmp_path / "models_dev.json",
        fetcher=lambda url: {
            "openai": {
                "models": {
                    "gpt-5.4": {
                        "id": "gpt-5.4",
                        "reasoning_options": {"type": "effort", "values": ["high"]},
                    }
                }
            }
        },
    )
    assert catalog.refresh_now() is True
    agent = CellSpatioAgent.__new__(CellSpatioAgent)
    agent.model_catalog = catalog

    assert agent._valid_effort("openai", "gpt-5.4", "high") == "high"
    assert agent._valid_effort("openai", "gpt-5.4", "low") == ""
    assert agent._valid_effort("openai", "gpt-4o", "high") == ""
