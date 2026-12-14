"""API FastAPI do Leitor de Notas: upload, validação, planilha (Excel/CSV) e exemplos prontos.

Privacidade: o arquivo enviado é lido em memória, processado e descartado; nada é gravado em disco.
As linhas da planilha ficam só na memória da sessão (1 h) e somem quando o servidor reinicia.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import extracao as ex
from app import planilha as pl
from app.llm import AMOSTRAS, LLM, FakeLLM, LLMError, carregar_indice, obter_llm

STATIC = Path(__file__).resolve().parent / "static"
log = logging.getLogger("leitor")
BRASILIA = timezone(timedelta(hours=-3))
MAX_LINHAS = 200  # por aba e por sessão


class LimiteTaxa:
    """Janela deslizante por IP (em memória; suficiente para uma instância)."""

    def __init__(self, maximo: int, janela_s: int):
        self.maximo, self.janela, self.hist, self.trava = maximo, janela_s, defaultdict(deque), threading.Lock()

    def permitir(self, chave: str) -> bool:
        agora = time.monotonic()
        with self.trava:
            q = self.hist[chave]
            while q and agora - q[0] > self.janela:
                q.popleft()
            if len(q) >= self.maximo:
                return False
            q.append(agora)
            if len(self.hist) > 5000:  # evita crescer sem fim
                for k in [k for k, d in self.hist.items() if not d]:
                    del self.hist[k]
            return True


class Sessoes:
    """Linhas da planilha por visitante, só em memória, com validade."""

    def __init__(self, ttl_s: int = 3600, maximo: int = 500):
        self.ttl, self.maximo, self.dados, self.trava = ttl_s, maximo, {}, threading.Lock()

    def obter(self, sid: str) -> dict:
        agora = time.time()
        with self.trava:
            for k in [k for k, s in self.dados.items() if agora - s["t"] > self.ttl]:
                del self.dados[k]
            if sid not in self.dados and len(self.dados) >= self.maximo:
                del self.dados[min(self.dados, key=lambda k: self.dados[k]["t"])]
            s = self.dados.setdefault(sid, {"nota": [], "boleto": [], "t": agora})
            s["t"] = agora
            return s


def _ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for")
    return xff.split(",")[0].strip() if xff else (request.client.host if request.client else "?")


def _nome_seguro(nome: str | None) -> str:
    nome = Path(nome or "documento").name
    return re.sub(r"[^\w .()\-]", "_", nome)[:80] or "documento"


def _erro(msg: str, status: int, tipo: str = "erro") -> JSONResponse:
    return JSONResponse({"erro": msg, "tipo_erro": tipo}, status_code=status)


def criar_app(llm: LLM | None = None) -> FastAPI:
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    app = FastAPI(title="Leitor de Notas Fiscais e Boletos (demonstração)", docs_url=None, redoc_url=None)
    if llm is None:
        try:
            llm = obter_llm()
        except LLMError as e:  # ex.: provider gemini sem chave: sobe em modo demonstração
            log.warning("%s Subindo em modo demonstração (sem IA).", e)
            llm = FakeLLM()
    exemplo_llm = FakeLLM()  # exemplos em imagem usam o resultado pré-calculado (não gastam a cota da IA)
    indice = {i["id"]: i for i in carregar_indice()}
    max_bytes = int(os.getenv("MAX_UPLOAD_MB") or 8) * 1024 * 1024
    limite_upload = LimiteTaxa(int(os.getenv("RATE_LIMIT_MAX") or 15), int(os.getenv("RATE_LIMIT_JANELA_S") or 600))
    limite_geral = LimiteTaxa(120, 600)
    sessoes = Sessoes(int(os.getenv("SESSAO_TTL_S") or 3600))
    arquivo_local = os.getenv("PLANILHA_ARQUIVO")  # modo local: também grava num .xlsx do seu disco

    @app.middleware("http")
    async def cabecalhos(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; frame-src blob:; object-src blob:; base-uri 'none'")
        return resp

    def sessao(request: Request, response: Response) -> dict:
        sid = request.cookies.get("sid") or secrets.token_urlsafe(16)
        https = request.headers.get("x-forwarded-proto", request.url.scheme) == "https"
        response.set_cookie("sid", sid, max_age=3600, httponly=True, samesite="lax", secure=https)
        return sessoes.obter(sid)

    @app.get("/health")
    def health():
        return {"status": "ok", "llm": type(llm).__name__, "ia_ativa": llm.disponivel()}

    @app.get("/api/config")
    def config():
        return {"ia_ativa": llm.disponivel(), "max_mb": max_bytes // (1024 * 1024),
                "esquema": {t: [{"chave": c, "rotulo": r, "tipo": k, "obrigatorio": o} for c, r, k, o in lista]
                            for t, lista in ex.ESQUEMA.items()},
                "subtipos": ex.SUBTIPOS}

    # ------------------------------------------------------------ exemplos
    @app.get("/api/exemplos")
    def exemplos():
        return [{k: i[k] for k in ("id", "titulo", "descricao", "tipo_arquivo", "arquivo")} for i in indice.values()]

    @app.get("/api/exemplos/{eid}/arquivo")
    def exemplo_arquivo(eid: str):
        item = indice.get(eid)
        if not item:
            raise HTTPException(404, "Exemplo não encontrado.")
        return FileResponse(AMOSTRAS / item["arquivo"])

    @app.get("/api/exemplos/{eid}/previa")
    def exemplo_previa(eid: str):
        item = indice.get(eid)
        if not item:
            raise HTTPException(404, "Exemplo não encontrado.")
        previa = AMOSTRAS / "previas" / f"{eid}.png"
        return FileResponse(previa if previa.exists() else AMOSTRAS / item["arquivo"])

    @app.post("/api/exemplos/{eid}/processar")
    async def exemplo_processar(eid: str):
        item = indice.get(eid)
        if not item:
            return _erro("Exemplo não encontrado.", 404)
        dados = (AMOSTRAS / item["arquivo"]).read_bytes()
        res = await run_in_threadpool(ex.processar_arquivo, dados, exemplo_llm)
        return {**res, "arquivo": item["arquivo"]}

    # ------------------------------------------------------------ upload
    @app.post("/api/processar")
    async def processar(request: Request, arquivo: UploadFile):
        if not limite_upload.permitir(_ip(request)):
            return _erro("Muitos envios em pouco tempo. Aguarde alguns minutos e tente de novo.", 429)
        tam = request.headers.get("content-length")
        if tam and tam.isdigit() and int(tam) > max_bytes + 4096:
            return _erro(f"Arquivo grande demais (máximo {max_bytes // (1024 * 1024)} MB).", 413)
        dados = await arquivo.read(max_bytes + 1)
        if len(dados) > max_bytes:
            return _erro(f"Arquivo grande demais (máximo {max_bytes // (1024 * 1024)} MB).", 413)
        if not dados:
            return _erro("Arquivo vazio.", 400)
        try:
            res = await run_in_threadpool(ex.processar_arquivo, dados, llm)
        except ex.ErroDocumento as e:
            return _erro(str(e), e.status)
        except LLMError as e:
            semia = not llm.disponivel()
            return _erro(str(e), 503 if semia else 502, "sem_ia" if semia else "ia")
        finally:
            del dados  # o arquivo não é guardado em lugar nenhum
        return {**res, "arquivo": _nome_seguro(arquivo.filename)}

    # ------------------------------------------------------------ edição e planilha
    @app.post("/api/validar")
    async def validar(request: Request):
        try:
            d = await request.json()
            tipo, campos = d["tipo"], d["campos"]
            assert tipo in ex.ESQUEMA and isinstance(campos, dict)
        except (ValueError, KeyError, AssertionError, TypeError):
            return _erro("Requisição inválida.", 400)
        return ex.montar_resultado(tipo, campos, "regras" if d.get("origem") != "ia" else "ia")

    @app.post("/api/planilha/linhas")
    async def adicionar(request: Request, response: Response):
        if not limite_geral.permitir(_ip(request)):
            return _erro("Muitas requisições. Aguarde alguns minutos.", 429)
        try:
            d = await request.json()
            tipo, campos = d["tipo"], d["campos"]
            assert tipo in ex.ESQUEMA and isinstance(campos, dict)
        except (ValueError, KeyError, AssertionError, TypeError):
            return _erro("Requisição inválida.", 400)
        origem = d.get("origem") if d.get("origem") in ("regras", "ia", "exemplo") else "regras"
        res = ex.montar_resultado(tipo, campos, origem)
        obs = [f"{dict((c[0], c[1]) for c in ex.ESQUEMA[tipo])[k]}: {res['validacao'][k]['msg'] or 'revisar'}" for k in res["revisar"]]
        linha = {**res["campos"], "confianca": res["confianca"],
                 "situacao": "Revisar" if res["revisar"] else "OK",
                 "observacoes": " | ".join(obs + res["avisos"]), "arquivo": _nome_seguro(d.get("arquivo")),
                 "incluido_em": datetime.now(BRASILIA).strftime("%d/%m/%Y %H:%M")}
        s = sessao(request, response)
        if len(s[tipo]) >= MAX_LINHAS:
            return _erro(f"Limite de {MAX_LINHAS} linhas por aba na demonstração. Baixe o Excel e limpe a planilha.", 409)
        s[tipo].append(linha)
        destinos = ["sessão"]
        try:
            if arquivo_local:
                pl.anexar_ao_arquivo(arquivo_local, tipo, linha)
                destinos.append("arquivo local")
            if pl.enviar_google_sheets(tipo, linha):
                destinos.append("Google Sheets")
        except Exception as e:  # falha em destino opcional não perde a linha da sessão
            log.exception("falha ao gravar em destino opcional")
            return {"linha": linha, "total": len(s[tipo]), "destinos": destinos, "aviso": f"Linha guardada, mas houve falha em outro destino: {e}"}
        return {"linha": linha, "total": len(s[tipo]), "destinos": destinos}

    @app.get("/api/planilha")
    def ver_planilha(request: Request, response: Response):
        s = sessao(request, response)
        return {"nota": s["nota"], "boleto": s["boleto"],
                "colunas": {t: [{"chave": c[0], "titulo": c[1], "tipo": c[2]} for c in pl.COLUNAS[t]] for t in pl.COLUNAS}}

    @app.delete("/api/planilha")
    def limpar(request: Request, response: Response):
        s = sessao(request, response)
        s["nota"].clear()
        s["boleto"].clear()
        return {"ok": True}

    @app.get("/api/planilha.xlsx")
    def baixar_xlsx(request: Request, response: Response):
        s = sessao(request, response)
        corpo = pl.montar_xlsx(s["nota"], s["boleto"])
        return Response(corpo, headers={"Content-Disposition": 'attachment; filename="leitor-notas.xlsx"'},
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    @app.get("/api/planilha.csv")
    def baixar_csv(request: Request, response: Response, aba: str = "notas"):
        tipo = {"notas": "nota", "boletos": "boleto"}.get(aba)
        if not tipo:
            raise HTTPException(400, "Use aba=notas ou aba=boletos.")
        s = sessao(request, response)
        return Response(pl.montar_csv(tipo, s[tipo]), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{aba}.csv"'})

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
