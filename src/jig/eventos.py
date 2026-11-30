"""Registro do que o Jig faz: um arquivo JSONL por dia e o feed no terminal."""

from __future__ import annotations

import json
import time
from datetime import datetime
from pathlib import Path
from typing import Callable

from jig.registro import home_jig


def pasta_logs() -> Path:
    return home_jig() / "logs"


def arquivo_do_dia(dia: datetime | None = None) -> Path:
    return pasta_logs() / f"{(dia or datetime.now()):%Y-%m-%d}.jsonl"


def formatar(ev: dict) -> str:
    hora = ev.get("hora", "")[11:16]
    origem = " · ".join(x for x in (ev.get("prd"), ev.get("papel")) if x)
    return f"{hora} {origem:24} {ev.get('texto', '')}"


class Registro:
    def __init__(self, mostrar: Callable[[str], None] | None = print, arquivo: Path | None = None):
        self.mostrar = mostrar
        self.arquivo = arquivo or arquivo_do_dia()
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)

    def __call__(self, texto: str, prd: str = "", papel: str = "", **dados) -> dict:
        quieto = dados.pop("quieto", False)  # só no arquivo (ex.: a fala dos agentes sem --detalhe)
        ev = {"hora": datetime.now().isoformat(timespec="seconds"), "prd": prd, "papel": papel, "texto": texto, **dados}
        with self.arquivo.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        if self.mostrar and not quieto:
            self.mostrar(formatar(ev))
        return ev


def seguir(parar: Callable[[], bool] = lambda: False, intervalo: float = 1.0, desde_o_fim: int = 20):
    """Gera linhas formatadas do log do dia, como um `tail -f` (troca de arquivo na virada do dia)."""
    atual = arquivo_do_dia()
    posicao = 0
    if atual.exists():
        linhas = atual.read_text(encoding="utf-8").splitlines()
        for linha in linhas[-desde_o_fim:]:
            yield formatar(json.loads(linha))
        posicao = atual.stat().st_size
    while not parar():
        hoje = arquivo_do_dia()
        if hoje != atual:
            atual, posicao = hoje, 0
        if atual.exists() and atual.stat().st_size > posicao:
            with atual.open("r", encoding="utf-8") as f:
                f.seek(posicao)
                for linha in f:
                    if linha.strip():
                        yield formatar(json.loads(linha))
                posicao = f.tell()
        time.sleep(intervalo)


class LeitorLog:
    """Lê os eventos dos últimos dias com cache incremental por arquivo (o painel lê a cada 2 s)."""

    def __init__(self) -> None:
        self._cache: dict[Path, tuple[int, list[dict]]] = {}

    def _arquivo(self, caminho: Path) -> list[dict]:
        try:
            tamanho = caminho.stat().st_size
        except OSError:
            self._cache.pop(caminho, None)
            return []
        posicao, eventos = self._cache.get(caminho, (0, []))
        if tamanho < posicao:  # o arquivo encolheu (apagado e recriado): relê do zero
            posicao, eventos = 0, []
        if tamanho > posicao:
            eventos = list(eventos)
            with caminho.open("rb") as f:
                f.seek(posicao)
                bruto = f.read()
            fim = bruto.rfind(b"\n") + 1  # só linhas completas
            for linha in bruto[:fim].decode("utf-8", errors="replace").splitlines():
                if linha.strip():
                    try:
                        eventos.append(json.loads(linha))
                    except json.JSONDecodeError:
                        continue
            posicao += fim
            self._cache[caminho] = (posicao, eventos)
        return eventos

    def arquivos(self, dias: int) -> list[Path]:
        from datetime import timedelta

        hoje = datetime.now()
        return [arquivo_do_dia(hoje - timedelta(days=d)) for d in range(dias - 1, -1, -1)]

    def eventos(self, dias: int = 14) -> list[dict]:
        saida: list[dict] = []
        for caminho in self.arquivos(dias):
            saida.extend(self._arquivo(caminho))
        return saida


def ler_desde(arquivo: str | None, desde: int) -> tuple[str, int, list[dict]]:
    """Eventos novos de um arquivo do log a partir de um deslocamento em bytes (o feed ao vivo do
    painel). Sem arquivo, o de hoje. Devolve (arquivo, novo deslocamento, eventos)."""
    import re

    if arquivo and not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.jsonl", Path(arquivo).name):
        return Path(arquivo).name, 0, []
    caminho = arquivo_do_dia() if not arquivo else pasta_logs() / Path(arquivo).name
    nome = caminho.name
    try:
        tamanho = caminho.stat().st_size
    except OSError:
        return nome, 0, []
    if desde > tamanho or desde < 0:
        desde = 0
    with caminho.open("rb") as f:
        f.seek(desde)
        bruto = f.read()
    fim = bruto.rfind(b"\n") + 1
    eventos = []
    for linha in bruto[:fim].decode("utf-8", errors="replace").splitlines():
        if linha.strip():
            try:
                eventos.append(json.loads(linha))
            except json.JSONDecodeError:
                continue
    return nome, desde + fim, eventos
