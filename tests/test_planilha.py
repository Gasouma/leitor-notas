import io

from openpyxl import load_workbook

from app import planilha as pl

NOTA = {"subtipo": "NF-e", "numero": "1", "serie": "1", "data_emissao": "05/11/2026", "emitente": "Empresa Exemplo",
        "cnpj_emitente": "11.222.333/0001-81", "destinatario": "", "doc_destinatario": "", "valor_total": "1.234,56",
        "chave_acesso": "", "descricao": "Itens", "confianca": 0.9, "situacao": "OK", "observacoes": "",
        "arquivo": "a.pdf", "incluido_em": "01/12/2026 10:00"}
BOLETO = {"beneficiario": "Imob Exemplo", "vencimento": "10/01/2027", "valor": "3.250,00", "banco": "999",
          "linha_digitavel": "x", "confianca": 0.7, "situacao": "Revisar", "observacoes": "Linha: revisar", "arquivo": "b.pdf"}


def test_excel_tem_abas_formatos_e_totais():
    wb = load_workbook(io.BytesIO(pl.montar_xlsx([NOTA, {**NOTA, "valor_total": "100,00"}], [BOLETO])))
    ws = wb["Notas"]
    assert wb.sheetnames == ["Notas", "Boletos"]
    assert ws.cell(4, 1).value == "Tipo" and ws.freeze_panes == "A5" and ws.auto_filter.ref
    assert ws["B2"].value.startswith("=SUM(I5:I5000)")
    assert ws.cell(5, 9).value == 1234.56 and ws.cell(5, 9).number_format == '"R$" #,##0.00'
    assert ws.cell(5, 4).number_format == "dd/mm/yyyy" and ws.cell(5, 4).value.year == 2026
    assert ws.cell(5, 12).number_format == "0%"
    b = wb["Boletos"]
    assert b.cell(5, 7).value == 3250.0
    assert b.cell(5, 1).fill.fgColor.rgb.endswith("FFF4D6")  # linha a revisar fica destacada


def test_texto_do_documento_nao_vira_formula():
    wb = load_workbook(io.BytesIO(pl.montar_xlsx([{**NOTA, "emitente": '=HYPERLINK("http://x","clique")'}], [])))
    c = wb["Notas"].cell(5, 5)
    assert c.data_type == "s" and c.value.startswith("'=")
    assert pl.montar_csv("nota", [{**NOTA, "emitente": "=1+1"}]).decode("utf-8-sig").count("'=1+1") == 1


def test_csv_formato_brasileiro():
    txt = pl.montar_csv("nota", [NOTA]).decode("utf-8-sig")
    linhas = txt.strip().split("\r\n")
    assert linhas[0].startswith("Tipo;Número;Série") and "1.234,56" in linhas[1] and "0,90" in linhas[1]


def test_anexar_ao_arquivo_acumula(tmp_path):
    destino = tmp_path / "pasta" / "p.xlsx"
    assert pl.anexar_ao_arquivo(destino, "nota", NOTA) == 5
    assert pl.anexar_ao_arquivo(destino, "nota", NOTA) == 6
    assert pl.anexar_ao_arquivo(destino, "boleto", BOLETO) == 5
    assert load_workbook(destino)["Notas"].max_row == 6


def test_google_sheets_com_cliente_falso(monkeypatch):
    enviados = []

    class Aba:
        def append_row(self, linha, value_input_option=None):
            enviados.append((linha, value_input_option))

    class Planilha:
        def worksheet(self, nome):
            raise KeyError(nome)

        def add_worksheet(self, title, rows, cols):
            enviados.append(("aba", title))
            return Aba()

    class Cliente:
        def open_by_key(self, chave):
            assert chave == "ID123"
            return Planilha()

    monkeypatch.setenv("GOOGLE_SHEET_ID", "ID123")
    assert pl.enviar_google_sheets("nota", NOTA, cliente=Cliente())
    assert enviados[0] == ("aba", "Notas") and enviados[-1][1] == "RAW" and enviados[-1][0][1] == "1"
    monkeypatch.delenv("GOOGLE_SHEET_ID")
    assert pl.enviar_google_sheets("nota", NOTA) is False  # sem configuração, não faz nada
