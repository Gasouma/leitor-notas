import io

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.llm import FakeLLM
from app.main import criar_app
from tests.conftest import bytes_amostra


def _enviar(cliente, dados: bytes, nome="doc.pdf", tipo="application/pdf"):
    return cliente.post("/api/processar", files={"arquivo": (nome, dados, tipo)})


def test_health_e_config(cliente):
    assert cliente.get("/health").json()["status"] == "ok"
    cfg = cliente.get("/api/config").json()
    assert cfg["ia_ativa"] is False and "nota" in cfg["esquema"] and "boleto" in cfg["esquema"]


def test_pagina_inicial_e_cabecalhos(cliente):
    r = cliente.get("/")
    assert r.status_code == 200 and "Leitor de Notas" in r.text
    assert r.headers["x-content-type-options"] == "nosniff" and "default-src 'self'" in r.headers["content-security-policy"]


def test_exemplos_listam_8_e_processam(cliente):
    lista = cliente.get("/api/exemplos").json()
    assert len(lista) == 8
    for ex in lista:
        assert cliente.get(f"/api/exemplos/{ex['id']}/arquivo").status_code == 200
        r = cliente.post(f"/api/exemplos/{ex['id']}/processar")
        assert r.status_code == 200, ex["id"]
        assert r.json()["confianca"] > 0.7 or ex["id"] == "nfe-chave-invalida"
    assert cliente.post("/api/exemplos/nao-existe/processar").status_code == 404


def test_upload_de_pdf_com_texto_funciona_sem_ia(cliente):
    r = _enviar(cliente, bytes_amostra("nfse-consultoria.pdf"))
    j = r.json()
    assert r.status_code == 200 and j["origem"] == "regras" and j["campos"]["valor_total"] == "4.850,00"


def test_upload_de_foto_sem_ia_mostra_aviso(cliente):
    r = _enviar(cliente, bytes_amostra("cupom-mercado.png")[:-1] + b"\x00", "foto.png", "image/png")
    assert r.status_code == 503 and r.json()["tipo_erro"] == "sem_ia" and "sem IA" in r.json()["erro"]


def test_upload_de_foto_com_llm_fake_com_resposta():
    padrao = {"tipo": "boleto", "confianca": 0.8, "campos": {"beneficiario": "Fulano Exemplo", "valor": "10,00", "vencimento": "10/01/2027"}}
    c = TestClient(criar_app(FakeLLM(padrao)))
    r = _enviar(c, bytes_amostra("boleto-energia.png")[:-1] + b"\x00", "foto.png", "image/png")
    j = r.json()
    assert r.status_code == 200 and j["origem"] == "ia" and j["tipo"] == "boleto"
    assert j["validacao"]["linha_digitavel"]["status"] == "faltando"  # sem linha digitável: vai para revisão


def test_tipo_e_tamanho_sao_limitados(cliente, monkeypatch):
    r = _enviar(cliente, b"MZ executavel", "virus.pdf")
    assert r.status_code == 415  # a extensão não engana: vale o conteúdo
    monkeypatch.setenv("MAX_UPLOAD_MB", "1")
    c = TestClient(criar_app(FakeLLM()))
    r = _enviar(c, b"%PDF-1.4 " + b"0" * (1024 * 1024 + 10))
    assert r.status_code == 413
    assert _enviar(c, b"").status_code == 400


def test_rate_limit(monkeypatch):
    monkeypatch.setenv("RATE_LIMIT_MAX", "3")
    c = TestClient(criar_app(FakeLLM()))
    codigos = [_enviar(c, b"MZ x").status_code for _ in range(5)]
    assert codigos[:3] == [415] * 3 and codigos[3:] == [429, 429]


def test_validar_endpoint(cliente):
    campos = {"numero": "1", "emitente": "X", "cnpj_emitente": "11.222.333/0001-82", "data_emissao": "05/11/2026", "valor_total": "10"}
    j = cliente.post("/api/validar", json={"tipo": "nota", "campos": campos}).json()
    assert j["validacao"]["cnpj_emitente"]["status"] == "revisar" and j["campos"]["valor_total"] == "10,00"
    assert cliente.post("/api/validar", json={"tipo": "xx", "campos": {}}).status_code == 400


def test_fluxo_adicionar_baixar_excel_e_csv(cliente):
    for eid in ("nfe-metalurgica", "nfe-chave-invalida", "boleto-aluguel"):
        res = cliente.post(f"/api/exemplos/{eid}/processar").json()
        r = cliente.post("/api/planilha/linhas", json={"tipo": res["tipo"], "campos": res["campos"], "arquivo": res["arquivo"], "origem": res["origem"]})
        assert r.status_code == 200
    plan = cliente.get("/api/planilha").json()
    assert len(plan["nota"]) == 2 and len(plan["boleto"]) == 1
    assert [l["situacao"] for l in plan["nota"]] == ["OK", "Revisar"]
    assert "Chave de acesso" in plan["nota"][1]["observacoes"]

    x = cliente.get("/api/planilha.xlsx")
    assert x.status_code == 200 and "spreadsheetml" in x.headers["content-type"]
    wb = load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Notas", "Boletos"]
    assert wb["Notas"].cell(5, 5).value == "Metalúrgica Alfa Exemplo Ltda"

    c = cliente.get("/api/planilha.csv?aba=notas")
    assert c.content.startswith(b"\xef\xbb\xbf") and b"Metal" in c.content and c.text.count("\n") >= 3
    assert cliente.get("/api/planilha.csv?aba=outra").status_code == 400

    cliente.delete("/api/planilha")
    assert cliente.get("/api/planilha").json()["nota"] == []


def test_planilhas_sao_separadas_por_visitante():
    app = criar_app(FakeLLM())
    a, b = TestClient(app), TestClient(app)
    res = a.post("/api/exemplos/nfe-metalurgica/processar").json()
    a.post("/api/planilha/linhas", json={"tipo": "nota", "campos": res["campos"]})
    assert len(a.get("/api/planilha").json()["nota"]) == 1
    assert b.get("/api/planilha").json()["nota"] == []


def test_arquivo_local_recebe_a_linha(tmp_path, monkeypatch):
    destino = tmp_path / "minha.xlsx"
    monkeypatch.setenv("PLANILHA_ARQUIVO", str(destino))
    c = TestClient(criar_app(FakeLLM()))
    res = c.post("/api/exemplos/nfe-metalurgica/processar").json()
    for _ in range(2):
        r = c.post("/api/planilha/linhas", json={"tipo": "nota", "campos": res["campos"]}).json()
    assert "arquivo local" in r["destinos"]
    assert load_workbook(destino)["Notas"].max_row == 6  # cabeçalho na linha 4 + 2 linhas
