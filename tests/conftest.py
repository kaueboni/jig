import pytest

from firma import notificacao


@pytest.fixture(autouse=True)
def avisos(monkeypatch):
    """Nenhum teste mostra aviso de verdade: os avisos ficam nesta lista."""
    lista = []
    monkeypatch.setattr(notificacao, "_envio", lambda titulo, texto, abrir, urgente, fixo: lista.append((titulo, texto, abrir, urgente, fixo)))
    monkeypatch.delenv("FIRMA_NOTIFICAR", raising=False)
    return lista
