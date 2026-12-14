"""Gera os documentos de exemplo (100% fictícios) em app/amostras/.

Uso:  .venv\\Scripts\\python scripts\\gerar_exemplos.py

Saída: 8 arquivos (PDF e PNG), mais `indice.json` com o gabarito de cada um (usado como resultado
pré-calculado dos exemplos em imagem, quando não há chave de IA).

Regras de segurança dos dados:
- Empresas e nomes inventados (todos com "Exemplo" no nome); nenhum logo ou marca real.
- CNPJs gerados aleatoriamente (semente fixa) com dígito verificador válido, na faixa de base
  90.000.000 a 99.999.999, e comparados com uma lista de CNPJs de empresas conhecidas.
- Nenhum CPF de pessoa é usado nos exemplos.
- Boletos usam "Banco Exemplo 999" e linha digitável válida pelo algoritmo (módulos 10 e 11).
"""
from __future__ import annotations

import json
import random
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from PIL import Image, ImageDraw, ImageFilter, ImageFont  # noqa: E402
from reportlab.pdfgen import canvas as rl_canvas  # noqa: E402

from app.validadores import (_dv_cnpj, barras_para_linha, data_para_fator, dv_chave_nfe,  # noqa: E402
                             formatar_chave, formatar_cnpj, formatar_linha, modulo11_barras)

SAIDA = RAIZ / "app" / "amostras"
AVISO = "DOCUMENTO FICTÍCIO — DEMONSTRAÇÃO"

# CNPJs de empresas conhecidas que nunca podem aparecer nos exemplos (lista de segurança).
CNPJS_REAIS_CONHECIDOS = {
    "33000167000101", "00000000000191", "06990590000123", "47960950000121", "07526557000100",
    "33592510000154", "60701190000104", "60746948000112", "00360305000104", "00776574000156",
    "71673990000177", "02558157000162", "40432544000147", "33683111000107", "00394460000141",
}


def brl(v: float) -> str:
    return f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def gerar_cnpj(rng: random.Random) -> str:
    while True:
        base = str(rng.randint(90_000_000, 99_999_999)) + "0001"
        cnpj = base + _dv_cnpj(base)
        if cnpj not in CNPJS_REAIS_CONHECIDOS:
            return cnpj


def gerar_chave(rng: random.Random, cnpj: str, modelo: str, numero: int, aamm: str = "2611") -> str:
    base = f"35{aamm}{cnpj}{modelo}001{numero:09d}1{rng.randint(0, 99_999_999):08d}"
    return base + dv_chave_nfe(base)


# ------------------------------------------------------------------ "canvas" com dois backends
class CanvasPDF:
    """Coordenadas em pontos, origem no topo esquerdo (y cresce para baixo)."""

    def __init__(self, caminho: Path, w: int, h: int):
        self.c, self.w, self.h = rl_canvas.Canvas(str(caminho), pagesize=(w, h)), w, h
        self.c.setTitle("Documento fictício - demonstração")

    def texto(self, x, y, s, tam=9, negrito=False, mono=False, cor=(0, 0, 0), alinhar="e"):
        fonte = ("Courier-Bold" if negrito else "Courier") if mono else ("Helvetica-Bold" if negrito else "Helvetica")
        self.c.setFont(fonte, tam)
        self.c.setFillColorRGB(*[v / 255 for v in cor])
        y = self.h - y
        if alinhar == "d":
            self.c.drawRightString(x, y, s)
        elif alinhar == "c":
            self.c.drawCentredString(x, y, s)
        else:
            self.c.drawString(x, y, s)

    def linha(self, x1, y1, x2, y2, esp=0.6):
        self.c.setLineWidth(esp)
        self.c.line(x1, self.h - y1, x2, self.h - y2)

    def retangulo(self, x, y, w, h, preenchido=None):
        if preenchido is not None:
            self.c.setFillColorRGB(*[v / 255 for v in preenchido])
        self.c.rect(x, self.h - y - h, w, h, stroke=0 if preenchido is not None else 1, fill=1 if preenchido is not None else 0)

    def finalizar(self):
        self.c.showPage()
        self.c.save()


def _fonte(tam_px: float, negrito: bool, mono: bool) -> ImageFont.FreeTypeFont:
    nome = {(False, False): "arial.ttf", (True, False): "arialbd.ttf",
            (False, True): "cour.ttf", (True, True): "courbd.ttf"}[(negrito, mono)]
    for pasta in ("C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/"):
        try:
            return ImageFont.truetype(pasta + nome, int(tam_px))
        except OSError:
            continue
    return ImageFont.load_default()


class CanvasPNG:
    def __init__(self, caminho: Path, w: int, h: int, escala: float = 2.0, foto: bool = False, seed: int = 1):
        self.caminho, self.w, self.h, self.k, self.foto, self.seed = caminho, w, h, escala, foto, seed
        self.img = Image.new("RGB", (int(w * escala), int(h * escala)), (252, 252, 250))
        self.d = ImageDraw.Draw(self.img)

    def texto(self, x, y, s, tam=9, negrito=False, mono=False, cor=(0, 0, 0), alinhar="e"):
        f = _fonte(tam * self.k * 1.05, negrito, mono)
        largura = self.d.textlength(s, font=f)
        px = x * self.k - (largura if alinhar == "d" else largura / 2 if alinhar == "c" else 0)
        self.d.text((px, y * self.k), s, font=f, fill=cor, anchor="ls")

    def linha(self, x1, y1, x2, y2, esp=0.6):
        self.d.line([x1 * self.k, y1 * self.k, x2 * self.k, y2 * self.k], fill=(0, 0, 0), width=max(1, round(esp * self.k)))

    def retangulo(self, x, y, w, h, preenchido=None):
        box = [x * self.k, y * self.k, (x + w) * self.k, (y + h) * self.k]
        if preenchido is not None:
            self.d.rectangle(box, fill=preenchido)
        else:
            self.d.rectangle(box, outline=(0, 0, 0), width=max(1, round(0.6 * self.k)))

    def finalizar(self):
        img = self.img
        if self.foto:  # simula foto de celular: leve rotação, desfoque, ruído e fundo de mesa
            rng = random.Random(self.seed)
            img = img.rotate(1.8, expand=True, resample=Image.BICUBIC, fillcolor=(60, 58, 55))
            img = img.filter(ImageFilter.GaussianBlur(0.7))
            px = img.load()
            for _ in range(img.width * img.height // 18):
                x, y = rng.randrange(img.width), rng.randrange(img.height)
                r, g, b = px[x, y]
                n = rng.randint(-18, 18)
                px[x, y] = (max(0, min(255, r + n)), max(0, min(255, g + n)), max(0, min(255, b + n)))
        img.save(self.caminho, optimize=True)


# ------------------------------------------------------------------ código de barras ITF (2 de 5 intercalado)
_ITF = {"0": "nnwwn", "1": "wnnnw", "2": "nwnnw", "3": "wwnnn", "4": "nnwnw",
        "5": "wnwnn", "6": "nwwnn", "7": "nnnww", "8": "wnnwn", "9": "nwnwn"}


def barras_itf(c, x: float, y: float, digitos: str, altura: float = 40, estreita: float = 0.9):
    seq = "nnnn"
    for a, b in zip(digitos[0::2], digitos[1::2]):
        for ba, bb in zip(_ITF[a], _ITF[b]):
            seq += ba + bb
    seq += "wnn"
    pos, barra = x, True
    for ch in seq:
        larg = estreita * (2.5 if ch == "w" else 1)
        if barra:
            c.retangulo(pos, y, larg, altura, preenchido=(0, 0, 0))
        pos += larg
        barra = not barra


# ------------------------------------------------------------------ layouts
def cabecalho_ficticio(c, w):
    c.retangulo(0, 0, w, 20, preenchido=(120, 20, 20))
    c.texto(w / 2, 14, AVISO, 9, True, cor=(255, 255, 255), alinhar="c")


def rodape_ficticio(c, w, h):
    c.texto(w / 2, h - 12, AVISO + " - sem valor fiscal", 7, cor=(120, 20, 20), alinhar="c")


def layout_nfe(c, d):
    w = c.w
    cabecalho_ficticio(c, w)
    c.retangulo(30, 34, w - 60, 770)
    c.texto(45, 62, "DANFE", 20, True)
    c.texto(45, 76, "Documento Auxiliar da Nota Fiscal Eletrônica", 8)
    c.texto(w - 45, 56, f"NF-e Nº {d['numero_fmt']}", 12, True, alinhar="d")
    c.texto(w - 45, 72, f"Série {d['serie']}", 10, alinhar="d")
    c.linha(30, 90, w - 30, 90)
    c.texto(45, 106, "CHAVE DE ACESSO", 8, True)
    c.texto(45, 120, formatar_chave(d["chave"]), 10, mono=True)
    c.texto(45, 140, f"DATA DE EMISSÃO: {d['emissao']}", 10, True)
    c.linha(30, 150, w - 30, 150)
    c.texto(45, 168, "EMITENTE", 8, True)
    c.texto(45, 184, f"Razão Social: {d['emitente']}", 10)
    c.texto(45, 198, f"CNPJ: {formatar_cnpj(d['cnpj_emitente'])}", 10)
    c.texto(45, 212, f"Endereço: {d['end_emitente']}", 9)
    c.linha(30, 224, w - 30, 224)
    c.texto(45, 242, "DESTINATÁRIO / REMETENTE", 8, True)
    c.texto(45, 258, f"Razão Social: {d['destinatario']}", 10)
    c.texto(45, 272, f"CNPJ/CPF: {formatar_cnpj(d['doc_destinatario'])}", 10)
    c.linha(30, 284, w - 30, 284)
    c.texto(45, 302, "ITENS DA NOTA", 8, True)
    c.texto(45, 316, "Cód  Descrição                                  Un   Qtd    Vl. Unit.    Vl. Total", 8, True, mono=True)
    y = 330
    for i, (desc, un, qtd, unit) in enumerate(d["itens"], 1):
        c.texto(45, y, f"{i:03d}  {desc[:38]:<38}  {un:<3}  {qtd:>4}  {brl(unit):>10}  {brl(qtd * unit):>10}", 8, mono=True)
        y += 13
    c.linha(30, y + 4, w - 30, y + 4)
    c.texto(45, y + 24, "CÁLCULO DO IMPOSTO", 8, True)
    c.texto(45, y + 38, f"Base de cálculo ICMS: R$ {brl(d['total'])}   Valor ICMS: R$ {brl(d['total'] * 0.12)}", 9)
    c.texto(45, y + 66, f"VALOR TOTAL DA NOTA: R$ {brl(d['total'])}", 13, True)
    c.texto(45, y + 90, "Informações complementares: documento gerado para demonstração do Leitor de Notas.", 8)
    rodape_ficticio(c, w, c.h)


def layout_nfse(c, d):
    w = c.w
    cabecalho_ficticio(c, w)
    c.retangulo(30, 34, w - 60, 560)
    c.texto(w / 2, 60, "Prefeitura Municipal de Cidade Exemplo", 12, True, alinhar="c")
    c.texto(w / 2, 76, "NFS-e - Nota Fiscal de Serviços Eletrônica", 10, alinhar="c")
    c.linha(30, 90, w - 30, 90)
    c.texto(45, 110, f"Número da Nota: {d['numero']}", 11, True)
    c.texto(w - 45, 110, f"Data de Emissão: {d['emissao']}", 10, alinhar="d")
    c.texto(45, 126, f"Código de Verificação: {d['verificacao']}", 9)
    c.linha(30, 138, w - 30, 138)
    c.texto(45, 156, "PRESTADOR DE SERVIÇOS", 8, True)
    c.texto(45, 172, f"Razão Social: {d['emitente']}", 10)
    c.texto(45, 186, f"CNPJ: {formatar_cnpj(d['cnpj_emitente'])}", 10)
    c.linha(30, 198, w - 30, 198)
    c.texto(45, 216, "TOMADOR DE SERVIÇOS", 8, True)
    c.texto(45, 232, f"Razão Social: {d['destinatario']}", 10)
    c.texto(45, 246, f"CNPJ/CPF: {formatar_cnpj(d['doc_destinatario'])}", 10)
    c.linha(30, 258, w - 30, 258)
    c.texto(45, 276, "DISCRIMINAÇÃO DO SERVIÇO", 8, True)
    y = 292
    for linha in d["servico"]:
        c.texto(45, y, linha, 10)
        y += 14
    c.linha(30, y + 4, w - 30, y + 4)
    c.texto(45, y + 24, f"ISS (5%): R$ {brl(d['total'] * 0.05)}", 10)
    c.texto(45, y + 50, f"VALOR TOTAL DO SERVIÇO: R$ {brl(d['total'])}", 13, True)
    rodape_ficticio(c, w, c.h)


def layout_cupom(c, d):
    w = c.w
    c.retangulo(0, 0, w, 16, preenchido=(120, 20, 20))
    c.texto(w / 2, 11, AVISO, 6.5, True, mono=True, cor=(255, 255, 255), alinhar="c")
    y = 34
    c.texto(w / 2, y, d["emitente"].upper(), 9.5, True, mono=True, alinhar="c")
    c.texto(w / 2, y + 13, f"CNPJ: {formatar_cnpj(d['cnpj_emitente'])}", 8.5, mono=True, alinhar="c")
    c.texto(w / 2, y + 25, d["end_emitente"], 7.5, mono=True, alinhar="c")
    c.linha(10, y + 34, w - 10, y + 34)
    c.texto(w / 2, y + 48, "CUPOM FISCAL ELETRÔNICO - NFC-e", 8.5, True, mono=True, alinhar="c")
    c.texto(10, y + 62, f"NFC-e Nº {d['numero']} Série {d['serie']}", 8, mono=True)
    c.texto(10, y + 74, f"Emissão: {d['emissao']} {d['hora']}", 8, mono=True)
    c.linha(10, y + 82, w - 10, y + 82)
    c.texto(10, y + 94, "COD DESCRIÇÃO         QTD UN  VL UNIT  VL ITEM", 7.5, True, mono=True)
    yy = y + 106
    for i, (desc, qtd, unit) in enumerate(d["itens"], 1):
        c.texto(10, yy, f"{i:03d} {desc[:16]:<16} {qtd:>3} UN {brl(unit):>7} {brl(qtd * unit):>8}", 7.5, mono=True)
        yy += 11
    c.linha(10, yy, w - 10, yy)
    c.texto(10, yy + 16, f"QTD. TOTAL DE ITENS: {len(d['itens'])}", 8, mono=True)
    c.texto(10, yy + 32, "TOTAL R$", 11, True, mono=True)
    c.texto(w - 10, yy + 32, brl(d["total"]), 11, True, mono=True, alinhar="d")
    c.texto(10, yy + 46, "FORMA DE PAGAMENTO: Cartão de débito", 7.5, mono=True)
    c.linha(10, yy + 54, w - 10, yy + 54)
    c.texto(10, yy + 68, "Chave de acesso:", 7.5, True, mono=True)
    ch = formatar_chave(d["chave"]).split()
    for i in range(0, 11, 4):
        c.texto(10, yy + 80 + (i // 4) * 10, " ".join(ch[i:i + 4]), 7.5, mono=True)
    c.texto(10, yy + 114, "CONSUMIDOR NÃO IDENTIFICADO", 7.5, mono=True)
    c.texto(w / 2, yy + 134, AVISO, 6.5, True, mono=True, cor=(120, 20, 20), alinhar="c")
    return int(yy + 146)


def layout_boleto(c, d):
    w = c.w
    cabecalho_ficticio(c, w)
    c.texto(40, 52, "Banco Exemplo 999", 15, True)
    c.texto(190, 52, "999-9", 15, True)
    c.texto(w - 40, 64, formatar_linha(d["linha"]), 10.5, True, mono=True, alinhar="d")
    c.linha(40, 70, w - 40, 70, 1.2)
    c.texto(40, 86, "Local de pagamento", 7)
    c.texto(40, 98, "Pagável em qualquer banco até o vencimento", 9)
    c.texto(w - 200, 86, "Vencimento", 7)
    c.texto(w - 40, 100, d["vencimento"], 11, True, alinhar="d")
    c.linha(40, 106, w - 40, 106)
    c.texto(40, 122, "Beneficiário", 7)
    c.texto(40, 134, d["emitente"], 10, True)
    c.texto(40, 146, f"CNPJ: {formatar_cnpj(d['cnpj_emitente'])}", 9)
    c.texto(w - 200, 122, "Agência / Código do beneficiário", 7)
    c.texto(w - 40, 136, "0001 / 1234567-8", 9, alinhar="d")
    c.linha(40, 154, w - 40, 154)
    c.texto(40, 170, "Data do documento", 7)
    c.texto(40, 182, d["data_doc"], 9)
    c.texto(170, 170, "Nº do documento", 7)
    c.texto(170, 182, d["numero_documento"], 9)
    c.texto(300, 170, "Espécie", 7)
    c.texto(300, 182, "DM", 9)
    c.linha(40, 190, w - 40, 190)
    c.texto(40, 206, "Instruções", 7)
    c.texto(40, 218, d["instrucao"], 9)
    c.texto(40, 230, "Após o vencimento, multa de 2% e juros de 1% ao mês.", 9)
    c.texto(w - 200, 206, "Valor do documento", 7)
    c.texto(w - 40, 222, f"R$ {brl(d['valor'])}", 12, True, alinhar="d")
    c.linha(40, 246, w - 40, 246)
    c.texto(40, 262, "Pagador", 7)
    c.texto(40, 274, d["destinatario"], 10, True)
    c.texto(40, 286, f"CNPJ: {formatar_cnpj(d['doc_destinatario'])}", 9)
    c.linha(40, 296, w - 40, 296, 1.2)
    barras_itf(c, 40, 316, d["barras"], 46, 1.0)
    c.texto(40, 384, "Autenticação mecânica - Ficha de compensação", 7)
    rodape_ficticio(c, w, c.h)


# ------------------------------------------------------------------ dados e geração
def montar() -> list[dict]:
    rng = random.Random(2026)
    cn = [gerar_cnpj(rng) for _ in range(10)]
    docs: list[dict] = []

    def nota_campos(sub, numero, serie, emissao, emit, cnpj_e, dest, doc_d, total, chave="", desc=""):
        return {"tipo": "nota", "campos": {
            "subtipo": sub, "numero": numero, "serie": serie, "data_emissao": emissao, "emitente": emit,
            "cnpj_emitente": formatar_cnpj(cnpj_e), "destinatario": dest, "doc_destinatario": formatar_cnpj(doc_d),
            "valor_total": brl(total), "chave_acesso": formatar_chave(chave) if chave else "", "descricao": desc}}

    # 1) NF-e PDF - metalúrgica
    d = dict(numero_fmt="000.012.345", serie="001", emissao="12/11/2026", emitente="Metalúrgica Alfa Exemplo Ltda",
             cnpj_emitente=cn[0], end_emitente="Rua das Indústrias, 100 - Distrito Industrial - Cidade Exemplo/SP",
             destinatario="Oficina Theta Exemplo Ltda", doc_destinatario=cn[1],
             itens=[("Parafuso sextavado M8 x 40 aço zincado", "CX", 20, 48.90), ("Porca sextavada M8 zincada", "CX", 20, 21.35),
                    ("Arruela lisa M8 inox", "CX", 10, 36.00), ("Chapa de aço 2 mm 1000x500", "PC", 6, 214.50)])
    d["total"] = round(sum(q * u for _, _, q, u in d["itens"]), 2)
    d["chave"] = gerar_chave(rng, cn[0], "55", 12345)
    docs.append(dict(id="nfe-metalurgica", titulo="NF-e (DANFE) - Metalúrgica Alfa", arquivo="nfe-metalurgica.pdf", tam=(595, 842),
                     descricao="DANFE em PDF com texto: lido por regras, sem IA.", layout=layout_nfe, dados=d,
                     gabarito=nota_campos("NF-e", "000.012.345", "001", d["emissao"], d["emitente"], cn[0], d["destinatario"], cn[1],
                                          d["total"], d["chave"], "; ".join(i[0] for i in d["itens"]))))

    # 2) NF-e PDF - distribuidora
    d = dict(numero_fmt="000.087.610", serie="002", emissao="03/12/2026", emitente="Distribuidora Beta Exemplo S.A.",
             cnpj_emitente=cn[2], end_emitente="Av. do Comércio, 2500 - Centro - Cidade Exemplo/MG",
             destinatario="Padaria Iota Exemplo ME", doc_destinatario=cn[3],
             itens=[("Farinha de trigo tipo 1 saco 25 kg", "UN", 40, 118.00), ("Açúcar cristal saco 50 kg", "UN", 8, 232.40),
                    ("Fermento biológico seco 500 g", "UN", 30, 27.90)])
    d["total"] = round(sum(q * u for _, _, q, u in d["itens"]), 2)
    d["chave"] = gerar_chave(rng, cn[2], "55", 87610, "2612")
    docs.append(dict(id="nfe-distribuidora", titulo="NF-e (DANFE) - Distribuidora Beta", arquivo="nfe-distribuidora.pdf", tam=(595, 842),
                     descricao="Outro DANFE em PDF com texto.", layout=layout_nfe, dados=d,
                     gabarito=nota_campos("NF-e", "000.087.610", "002", d["emissao"], d["emitente"], cn[2], d["destinatario"], cn[3],
                                          d["total"], d["chave"], "; ".join(i[0] for i in d["itens"]))))

    # 3) NFS-e PDF
    d = dict(numero="2026/000321", emissao="30/11/2026", verificacao="K7QX-92MD", emitente="Consultoria Gama Exemplo ME",
             cnpj_emitente=cn[4], destinatario="Comercial Ômega Exemplo Ltda", doc_destinatario=cn[5], total=4850.00,
             servico=["Consultoria em organização financeira e fluxo de caixa,", "referente ao mês de novembro de 2026 (40 horas)."])
    docs.append(dict(id="nfse-consultoria", titulo="NFS-e - Consultoria Gama", arquivo="nfse-consultoria.pdf", tam=(595, 640),
                     descricao="Nota de serviço em PDF com texto.", layout=layout_nfse, dados=d,
                     gabarito=nota_campos("NFS-e", "2026/000321", "", d["emissao"], d["emitente"], cn[4], d["destinatario"], cn[5],
                                          d["total"], "", " ".join(d["servico"]))))

    # 4) Cupom PNG (foto)
    d = dict(numero="004512", serie="001", emissao="12/11/2026", hora="18:42:11", emitente="Mercado Bom Preço Exemplo Ltda",
             cnpj_emitente=cn[6], end_emitente="Rua das Flores, 45 - Cidade Exemplo/SP",
             itens=[("Arroz tipo 1 5kg", 1, 27.90), ("Feijão carioca 1kg", 2, 8.49), ("Óleo de soja 900ml", 2, 7.29),
                    ("Café torrado 500g", 1, 19.90), ("Leite integral 1L", 6, 5.19)])
    d["total"] = round(sum(q * u for _, q, u in d["itens"]), 2)
    d["chave"] = gerar_chave(rng, cn[6], "65", 4512)
    docs.append(dict(id="cupom-mercado", titulo="Cupom fiscal (foto) - Mercado Bom Preço", arquivo="cupom-mercado.png", tam=(300, 500),
                     descricao="Foto de cupom NFC-e: exige IA com visão.", layout=layout_cupom, dados=d, foto=True,
                     gabarito=nota_campos("Cupom fiscal", "004512", "001", d["emissao"], d["emitente"], cn[6], "", "", d["total"],
                                          d["chave"], "Arroz, feijão, óleo, café e leite").copy()))
    docs[-1]["gabarito"]["campos"]["doc_destinatario"] = ""
    docs[-1]["gabarito"]["campos"]["destinatario"] = ""

    # 5) NFS-e PNG (escaneada)
    d = dict(numero="2026/001874", emissao="09/12/2026", verificacao="R3TA-55LP", emitente="Agência Delta Exemplo Ltda",
             cnpj_emitente=cn[7], destinatario="Comercial Ômega Exemplo Ltda", doc_destinatario=cn[5], total=2380.50,
             servico=["Criação de peças gráficas e gestão de redes sociais,", "pacote mensal de dezembro de 2026."])
    docs.append(dict(id="nfse-agencia", titulo="NFS-e (escaneada) - Agência Delta", arquivo="nfse-agencia.png", tam=(595, 640),
                     descricao="Nota de serviço escaneada em PNG: exige IA com visão.", layout=layout_nfse, dados=d, foto=False,
                     gabarito=nota_campos("NFS-e", "2026/001874", "", d["emissao"], d["emitente"], cn[7], d["destinatario"], cn[5],
                                          d["total"], "", " ".join(d["servico"]))))

    # 6) Boleto PDF
    def boleto(venc: date, valor: float, livre: str) -> tuple[str, str]:
        corpo = "999" + "9" + f"{data_para_fator(venc):04d}" + f"{round(valor * 100):010d}" + livre
        barras = corpo[:4] + modulo11_barras(corpo) + corpo[4:]
        return barras, barras_para_linha(barras)

    def boleto_campos(d, banco="999"):
        return {"tipo": "boleto", "campos": {
            "banco": banco, "beneficiario": d["emitente"], "cnpj_beneficiario": formatar_cnpj(d["cnpj_emitente"]),
            "pagador": d["destinatario"], "doc_pagador": formatar_cnpj(d["doc_destinatario"]),
            "numero_documento": d["numero_documento"], "vencimento": d["vencimento"], "valor": brl(d["valor"]),
            "linha_digitavel": formatar_linha(d["linha"]), "codigo_barras": d["barras"]}}

    for idn, arq, titulo, emit, cnp_e, dest, cnp_d, venc, valor, ndoc, instr, foto, desc in (
        ("boleto-aluguel", "boleto-aluguel.pdf", "Boleto - Aluguel (Imobiliária Épsilon)", "Imobiliária Épsilon Exemplo Ltda", cn[8],
         "Oficina Theta Exemplo Ltda", cn[1], date(2027, 1, 10), 3250.00, "ALG-2027-01", "Aluguel referente a janeiro de 2027.", None,
         "Boleto em PDF com texto: linha digitável validada pelo algoritmo."),
        ("boleto-energia", "boleto-energia.png", "Boleto (foto) - Companhia de Energia Zeta", "Companhia de Energia Zeta Exemplo S.A.", cn[9],
         "Padaria Iota Exemplo ME", cn[3], date(2026, 12, 28), 1187.64, "FAT-8841230", "Fatura de energia - referência 11/2026.", True,
         "Foto de boleto: exige IA com visão; a linha lida é conferida pelo algoritmo."),
    ):
        barras, linha = boleto(venc, valor, f"{rng.randint(0, 10**25 - 1):025d}")
        dd = dict(emitente=emit, cnpj_emitente=cnp_e, destinatario=dest, doc_destinatario=cnp_d,
                  vencimento=venc.strftime("%d/%m/%Y"), data_doc="01/12/2026", valor=valor, numero_documento=ndoc,
                  instrucao=instr, barras=barras, linha=linha)
        docs.append(dict(id=idn, titulo=titulo, arquivo=arq, tam=(595, 420), descricao=desc, layout=layout_boleto, dados=dd,
                         foto=bool(foto), gabarito=boleto_campos(dd)))

    # 8) NF-e com chave inconsistente (demonstra a revisão humana)
    d = dict(numero_fmt="000.001.208", serie="001", emissao="20/11/2026", emitente="Distribuidora Beta Exemplo S.A.",
             cnpj_emitente=cn[2], end_emitente="Av. do Comércio, 2500 - Centro - Cidade Exemplo/MG",
             destinatario="Comercial Ômega Exemplo Ltda", doc_destinatario=cn[5],
             itens=[("Caixa de papelão 40x30x30 (pct 25)", "PC", 12, 96.00), ("Fita adesiva 48 mm x 100 m", "UN", 36, 7.80)])
    d["total"] = round(sum(q * u for _, _, q, u in d["itens"]), 2)
    boa = gerar_chave(rng, cn[2], "55", 1208, "2611")
    d["chave"] = boa[:43] + str((int(boa[43]) + 3) % 10)  # dígito verificador adulterado de propósito
    docs.append(dict(id="nfe-chave-invalida", titulo="NF-e com erro - chave de acesso inconsistente", arquivo="nfe-chave-invalida.pdf",
                     tam=(595, 842), descricao="DANFE com dígito verificador da chave errado: o sistema marca para revisão.",
                     layout=layout_nfe, dados=d,
                     gabarito=nota_campos("NF-e", "000.001.208", "001", d["emissao"], d["emitente"], cn[2], d["destinatario"], cn[5],
                                          d["total"], d["chave"], "; ".join(i[0] for i in d["itens"]))))
    return docs


def main() -> None:
    SAIDA.mkdir(parents=True, exist_ok=True)
    docs = montar()
    indice = []
    for i, doc in enumerate(docs):
        caminho = SAIDA / doc["arquivo"]
        w, h = doc["tam"]
        if caminho.suffix == ".pdf":
            c = CanvasPDF(caminho, w, h)
            doc["layout"](c, doc["dados"])
            c.finalizar()
            # prévia em PNG do mesmo layout (a página mostra imagem, que funciona em qualquer navegador)
            (SAIDA / "previas").mkdir(exist_ok=True)
            p = CanvasPNG(SAIDA / "previas" / f"{doc['id']}.png", w, h, 1.5)
            doc["layout"](p, doc["dados"])
            p.finalizar()
        else:
            c = CanvasPNG(caminho, w, h, 2.0, foto=doc.get("foto", False), seed=i + 7)
            if doc["layout"] is layout_cupom:  # altura do cupom depende do nº de itens
                tmp = CanvasPNG(caminho, w, h)
                h = doc["layout"](tmp, doc["dados"]) + 6
                c = CanvasPNG(caminho, w, h, 2.0, foto=doc.get("foto", False), seed=i + 7)
                c.h = h
            doc["layout"](c, doc["dados"])
            c.finalizar()
        item = {"id": doc["id"], "titulo": doc["titulo"], "descricao": doc["descricao"], "arquivo": doc["arquivo"],
                "tipo_arquivo": "pdf" if caminho.suffix == ".pdf" else "imagem", "gabarito": doc["gabarito"]}
        indice.append(item)
        print(f"{doc['arquivo']}: {caminho.stat().st_size // 1024} KB")
    (SAIDA / "indice.json").write_text(json.dumps(indice, ensure_ascii=False, indent=1), encoding="utf-8")
    # trava de segurança: nenhum CNPJ conhecido nos exemplos
    texto = json.dumps(indice)
    for cnpj in CNPJS_REAIS_CONHECIDOS:
        assert formatar_cnpj(cnpj) not in texto, f"CNPJ conhecido nos exemplos: {cnpj}"
    print("ok:", len(indice), "documentos")


if __name__ == "__main__":
    main()
