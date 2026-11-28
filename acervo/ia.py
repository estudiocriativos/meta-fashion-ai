"""Chamada ao Claude com saída em JSON (structured outputs).

Credencial: o SDK lê ANTHROPIC_API_KEY (ou um perfil do `ant auth login`).
Sem credencial, o Acervo continua funcionando no modo heurístico (sem IA).
"""

from __future__ import annotations

import json
import os

from .config import MODELO

try:
    import anthropic
except ImportError:  # pragma: no cover
    anthropic = None


class ErroIA(RuntimeError):
    pass


_cliente = None


def disponivel() -> bool:
    if anthropic is None:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                or os.path.isdir(os.path.expanduser("~/.config/anthropic")))


def cliente():
    global _cliente
    if _cliente is None:
        if anthropic is None:
            raise ErroIA("Pacote 'anthropic' não instalado (pip install anthropic).")
        _cliente = anthropic.Anthropic(max_retries=4)
    return _cliente


def json_estruturado(system: str, conteudo: list[dict], schema: dict, esforco: str = "low",
                     max_tokens: int = 16000, cli=None) -> dict:
    """Envia uma mensagem e devolve o JSON validado pelo schema."""
    cli = cli or cliente()
    try:
        # fallbacks="default": se o modelo recusar por algum classificador de segurança,
        # a própria API tenta de novo num modelo alternativo na mesma chamada.
        # streaming evita timeout HTTP em respostas longas (catálogos grandes)
        with cli.beta.messages.stream(
            model=MODELO,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": conteudo}],
            output_config={"effort": esforco, "format": {"type": "json_schema", "schema": schema}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        ) as stream:
            resp = stream.get_final_message()
    except anthropic.AuthenticationError as e:
        raise ErroIA("Chave da Anthropic inválida ou ausente.") from e
    except anthropic.RateLimitError as e:
        raise ErroIA("Limite de uso da API atingido; tente de novo em alguns minutos.") from e
    except anthropic.BadRequestError as e:
        raise ErroIA(f"Requisição recusada pela API: {e.message}") from e
    except anthropic.APIStatusError as e:
        raise ErroIA(f"Erro da API ({e.status_code}): {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise ErroIA("Sem conexão com a API da Anthropic.") from e

    if resp.stop_reason == "refusal":
        raise ErroIA("O modelo recusou analisar este conteúdo.")
    if resp.stop_reason == "max_tokens":
        raise ErroIA("Resposta cortada (max_tokens).")
    texto = next((b.text for b in resp.content if b.type == "text"), None)
    if not texto:
        raise ErroIA("Resposta vazia.")
    return json.loads(texto)
