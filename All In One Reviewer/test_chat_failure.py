from types import SimpleNamespace

import pytest

from andyhub_api.persistence import ApiRepository
from andyhub_api.services import ChatService, ModuleService
from andyhub_api.settings import Settings


def _make_chat_env(tmp_path, monkeypatch):
    settings = Settings(
        database_path=tmp_path / "reviewer.db",
        uploads_directory=tmp_path / "uploads",
        extraction_cache_directory=tmp_path / "cache",
    )
    repository = ApiRepository(settings.database_path)
    settings.uploads_directory.mkdir(parents=True, exist_ok=True)
    (settings.uploads_directory / "x.pdf").write_bytes(b"%PDF-1.4\nx")
    module = repository.create_module("notes.pdf", "x.pdf", "application/pdf", 10, "sha256:x")
    module_service = ModuleService(settings, repository)
    service = ChatService(settings, repository, module_service)
    monkeypatch.setattr("andyhub_api.services.process_module_file_v2", lambda _: "Module text")
    return module.id, repository, service


def _fake_client(create_fn):
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create_fn)))


def test_failed_reply_does_not_save_user_message(tmp_path, monkeypatch):
    module_id, repository, service = _make_chat_env(tmp_path, monkeypatch)

    def fail(**_kwargs):
        raise RuntimeError("groq down")

    monkeypatch.setattr("andyhub_api.services._get_client", lambda: _fake_client(fail))

    with pytest.raises(RuntimeError, match="groq down"):
        list(service.stream_reply(module_id, "Explain limits", None))

    assert repository.list_chat_messages(module_id) == []


def test_successful_reply_saves_user_then_assistant(tmp_path, monkeypatch):
    module_id, repository, service = _make_chat_env(tmp_path, monkeypatch)
    chunk = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Tutor reply"))])
    monkeypatch.setattr(
        "andyhub_api.services._get_client",
        lambda: _fake_client(lambda **_kwargs: iter([chunk])),
    )

    chunks = list(service.stream_reply(module_id, "Explain limits", None))

    assert chunks == ["Tutor reply"]
    messages = repository.list_chat_messages(module_id)
    assert [m.role for m in messages] == ["user", "assistant"]
    assert [m.content for m in messages] == ["Explain limits", "Tutor reply"]
