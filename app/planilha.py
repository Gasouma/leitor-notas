"""Saída em planilha: Excel (openpyxl), CSV e, opcionalmente, Google Sheets (gspread).

Cada linha guardada é um dict com os campos extraídos mais: confianca, revisar (bool),
observacoes, arquivo e incluido_em.
"""
from __future__ import annotations

import csv
import io
import os
import tempfile
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.extracao import parse_data, parse_valor

# (chave do campo, título da coluna, tipo, largura)
COLUNAS: dict[str, list[tuple[str, str, str, int]]] = {
    "nota": [
        ("subtipo", "Tipo", "texto", 13), ("numero", "Número", "texto", 14), ("serie", "Série", "texto", 8),
        ("data_emissao", "Emissão", "data", 12), ("emitente", "Emitente / prestador", "texto", 34),
        ("cnpj_emitente", "CNPJ do emitente", "texto", 20), ("destinatario", "Destinatário / tomador", "texto", 30),
        ("doc_destinatario", "CNPJ/CPF do destinatário", "texto", 22), ("valor_total", "Valor total", "valor", 15),
        ("chave_acesso", "Chave de acesso", "texto", 52), ("descricao", "Descrição", "texto", 44),
        ("confianca", "Confiança", "pct", 11), ("situacao", "Situação", "texto", 11),
        ("observacoes", "Observações", "texto", 40), ("arquivo", "Arquivo", "texto", 26), ("incluido_em", "Incluído em", "texto", 17),
    ],
    "boleto": [
        ("beneficiario", "Beneficiário", "texto", 34), ("cnpj_beneficiario", "CNPJ/CPF do beneficiário", "texto", 24),
        ("pagador", "Pagador", "texto", 30), ("doc_pagador", "CNPJ/CPF do pagador", "texto", 22),
        ("numero_documento", "Nº do documento", "texto", 16), ("vencimento", "Vencimento", "data", 12),
        ("valor", "Valor", "valor", 15), ("banco", "Banco", "texto", 8), ("linha_digitavel", "Linha digitável", "texto", 56),
        ("codigo_barras", "Código de barras", "texto", 48), ("confianca", "Confiança", "pct", 11),
        ("situacao", "Situação", "texto", 11), ("observacoes", "Observações", "texto", 40),
        ("arquivo", "Arquivo", "texto", 26), ("incluido_em", "Incluído em", "texto", 17),
    ],
}
ABAS = {"nota": "Notas", "boleto": "Boletos"}
TITULOS = {"nota": "Notas fiscais", "boleto": "Boletos"}
COL_VALOR = {"nota": "valor_total", "boleto": "valor"}
LINHA_CABECALHO, PRIMEIRA, ULTIMA = 4, 5, 5000

AZUL = "1F2A37"
_FINA = Side(style="thin", color="D5D2C8")


def _seguro(texto: str) -> str:
    """Evita injeção de fórmula: texto vindo de documento nunca vira fórmula no Excel/CSV."""
    return "'" + texto if texto[:1] in ("=", "+", "-", "@", "\t", "\r") else texto


def _col(tipo: str, chave: str) -> str:
    return get_column_letter([c[0] for c in COLUNAS[tipo]].index(chave) + 1)


def _preparar_aba(ws, tipo: str) -> None:
    cols = COLUNAS[tipo]
    ws["A1"] = f"{TITULOS[tipo]} lidas pelo Leitor de Notas - dados de demonstração"
    ws["A1"].font = Font(bold=True, size=14, color=AZUL)
    letra_v, letra_s = _col(tipo, COL_VALOR[tipo]), _col(tipo, "situacao")
    ws["A2"], ws["B2"] = "Total lançado", f"=SUM({letra_v}{PRIMEIRA}:{letra_v}{ULTIMA})"
    ws["C2"], ws["D2"] = "Documentos", f"=COUNTA({letra_s}{PRIMEIRA}:{letra_s}{ULTIMA})"
    ws["E2"], ws["F2"] = "A revisar", f'=COUNTIF({letra_s}{PRIMEIRA}:{letra_s}{ULTIMA},"Revisar")'
    for ref in ("A2", "C2", "E2"):
        ws[ref].font = Font(bold=True, color="5B6573")
        ws[ref].alignment = Alignment(horizontal="right")
    ws["B2"].number_format = '"R$" #,##0.00'
    for ref in ("B2", "D2", "F2"):
        ws[ref].font = Font(bold=True, size=12, color=AZUL)
        ws[ref].alignment = Alignment(horizontal="left")
    for i, (_k, titulo, _t, larg) in enumerate(cols, 1):
        c = ws.cell(row=LINHA_CABECALHO, column=i, value=titulo)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=AZUL)
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = larg
    ws.row_dimensions[LINHA_CABECALHO].height = 30
    ws.freeze_panes = f"A{PRIMEIRA}"
    ws.auto_filter.ref = f"A{LINHA_CABECALHO}:{get_column_letter(len(cols))}{LINHA_CABECALHO}"
    ws.sheet_view.showGridLines = False


def novo_workbook() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = ABAS["nota"]
    _preparar_aba(ws, "nota")
    _preparar_aba(wb.create_sheet(ABAS["boleto"]), "boleto")
    return wb


def adicionar_linha(wb: Workbook, tipo: str, linha: dict) -> int:
    """Acrescenta uma linha no fim da aba e devolve o número da linha."""
    ws = wb[ABAS[tipo]]
    n = max(ws.max_row + 1, PRIMEIRA)
    revisar = linha.get("situacao") == "Revisar"
    for i, (chave, _t, kind, _l) in enumerate(COLUNAS[tipo], 1):
        valor = linha.get(chave, "")
        if kind == "data":
            valor = parse_data(valor) or valor
        elif kind == "valor":
            x = parse_valor(valor)
            valor = x if x is not None else valor
        elif kind == "pct":
            valor = float(valor or 0)
        elif isinstance(valor, str):
            valor = _seguro(valor)
        c = ws.cell(row=n, column=i, value=valor)
        c.border = Border(bottom=_FINA)
        c.alignment = Alignment(vertical="top", wrap_text=(chave in ("observacoes", "descricao")))
        if kind == "data":
            c.number_format, c.alignment = "dd/mm/yyyy", Alignment(horizontal="center", vertical="top")
        elif kind == "valor":
            c.number_format = '"R$" #,##0.00'
        elif kind == "pct":
            c.number_format, c.alignment = "0%", Alignment(horizontal="center", vertical="top")
        if revisar:
            c.fill = PatternFill("solid", fgColor="FFF4D6")
    return n


def montar_xlsx(notas: list[dict], boletos: list[dict]) -> bytes:
    wb = novo_workbook()
    for linha in notas:
        adicionar_linha(wb, "nota", linha)
    for linha in boletos:
        adicionar_linha(wb, "boleto", linha)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def anexar_ao_arquivo(caminho: str | Path, tipo: str, linha: dict) -> int:
    """Modo local: acrescenta a linha num .xlsx do disco (cria se não existir)."""
    caminho = Path(caminho)
    wb = load_workbook(caminho) if caminho.exists() else novo_workbook()
    n = adicionar_linha(wb, tipo, linha)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=caminho.parent)
    os.close(fd)
    try:
        wb.save(tmp)
        os.replace(tmp, caminho)  # troca atômica: nunca deixa a planilha pela metade
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return n


def montar_csv(tipo: str, linhas: list[dict]) -> bytes:
    """CSV para Excel brasileiro: separador ';', UTF-8 com BOM, vírgula decimal."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow([c[1] for c in COLUNAS[tipo]])
    for linha in linhas:
        w.writerow([_seguro(str(linha.get(c[0], ""))) if c[2] != "pct" else f"{float(linha.get(c[0]) or 0):.2f}".replace(".", ",")
                    for c in COLUNAS[tipo]])
    return buf.getvalue().encode("utf-8-sig")


def valores_da_linha(tipo: str, linha: dict) -> list[str]:
    return [str(linha.get(c[0], "")) for c in COLUNAS[tipo]]


def enviar_google_sheets(tipo: str, linha: dict, cliente=None) -> bool:
    """Opcional: acrescenta a linha numa planilha do Google (veja o README).

    Ativa quando GOOGLE_SHEET_ID e GOOGLE_CREDENTIALS_FILE (JSON da conta de serviço) estão definidos.
    Devolve True se enviou. `cliente` existe só para testes.
    """
    id_planilha = os.getenv("GOOGLE_SHEET_ID")
    if cliente is None:
        arquivo = os.getenv("GOOGLE_CREDENTIALS_FILE")
        if not (id_planilha and arquivo):
            return False
        import gspread  # pip install gspread

        cliente = gspread.service_account(filename=arquivo)
    planilha = cliente.open_by_key(id_planilha)
    try:
        aba = planilha.worksheet(ABAS[tipo])
    except Exception:  # aba ainda não existe: cria com cabeçalho
        aba = planilha.add_worksheet(title=ABAS[tipo], rows=1000, cols=len(COLUNAS[tipo]))
        aba.append_row([c[1] for c in COLUNAS[tipo]], value_input_option="RAW")
    aba.append_row([_seguro(x) for x in valores_da_linha(tipo, linha)], value_input_option="RAW")
    return True
