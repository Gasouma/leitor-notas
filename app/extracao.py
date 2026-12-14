"""Extração de campos de notas fiscais e boletos.

Fluxo (nada é gravado em disco; tudo fica em memória durante a requisição):
  1. PDF com texto  -> regras (regex) sobre o texto, sem IA.
  2. Imagem ou PDF escaneado -> LLM com visão, com esquema JSON fixo.
  3. Em qualquer caso, os campos passam por validação (CNPJ, chave NF-e, linha digitável...) e
     recebem um selo por campo e uma confiança geral.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime, timedelta

from app import validadores as v

MAX_PAGINAS = 5

# --------------------------------------------------------------------------- esquema dos campos
# (chave, rótulo, tipo de campo, obrigatório)
ESQUEMA: dict[str, list[tuple[str, str, str, bool]]] = {
    "nota": [
        ("subtipo", "Tipo de documento", "subtipo", False),
        ("numero", "Número", "texto", True),
        ("serie", "Série", "texto", False),
        ("data_emissao", "Data de emissão", "data", True),
        ("emitente", "Emitente / prestador", "texto", True),
        ("cnpj_emitente", "CNPJ do emitente", "doc", True),
        ("destinatario", "Destinatário / tomador", "texto", False),
        ("doc_destinatario", "CNPJ/CPF do destinatário", "doc", False),
        ("valor_total", "Valor total (R$)", "valor", True),
        ("chave_acesso", "Chave de acesso (44 dígitos)", "chave", False),
        ("descricao", "Descrição / itens", "texto", False),
    ],
    "boleto": [
        ("beneficiario", "Beneficiário", "texto", True),
        ("cnpj_beneficiario", "CNPJ/CPF do beneficiário", "doc", False),
        ("pagador", "Pagador", "texto", False),
        ("doc_pagador", "CNPJ/CPF do pagador", "doc", False),
        ("numero_documento", "Nº do documento", "texto", False),
        ("vencimento", "Vencimento", "data", True),
        ("valor", "Valor (R$)", "valor", True),
        ("banco", "Banco (código)", "texto", False),
        ("linha_digitavel", "Linha digitável", "linha", True),
        ("codigo_barras", "Código de barras", "barras", False),
    ],
}
SUBTIPOS = ["NF-e", "NFS-e", "Cupom fiscal", "Outra"]


def chaves(tipo: str) -> list[str]:
    return [c[0] for c in ESQUEMA[tipo]]


class ErroDocumento(Exception):
    """Problema com o arquivo enviado (tipo, tamanho, conteúdo ilegível)."""

    def __init__(self, mensagem: str, status: int = 400):
        super().__init__(mensagem)
        self.status = status


# --------------------------------------------------------------------------- conversões
def parse_valor(s) -> float | None:
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        return float(s)
    t = re.sub(r"[^\d,.\-]", "", str(s))
    if not t:
        return None
    if "," in t:  # formato brasileiro: 1.234,56
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1 or re.fullmatch(r"\d{1,3}\.\d{3}", t):  # 1.234 ou 1.234.567 = milhar
        t = t.replace(".", "")
    try:
        return float(t)
    except ValueError:
        return None


def fmt_valor(x: float) -> str:
    return f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def parse_data(s) -> date | None:
    if isinstance(s, date):
        return s
    t = str(s or "").strip()
    for padrao in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%y", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(t, padrao).date()
        except ValueError:
            continue
    return None


def fmt_data(d: date) -> str:
    return d.strftime("%d/%m/%Y")


# --------------------------------------------------------------------------- validação
def _st(status: str, msg: str = "") -> dict:
    return {"status": status, "msg": msg}


def _limpar(campos: dict, tipo: str) -> dict:
    return {k: ("" if campos.get(k) is None else str(campos.get(k)).strip()) for k in chaves(tipo)}


def validar(tipo: str, campos_in: dict, hoje: date | None = None) -> tuple[dict, dict, list[str]]:
    """Normaliza os campos e valida. Devolve (campos, validação por campo, avisos).

    Status: validado (conferido por algoritmo), lido (presente, sem conferência possível),
    revisar (inconsistente), faltando (obrigatório vazio), vazio (opcional vazio).
    """
    hoje = hoje or date.today()
    c = _limpar(campos_in, tipo)
    val: dict[str, dict] = {}
    avisos: list[str] = []
    if tipo == "nota":
        _validar_nota(c, val, hoje, avisos)
    else:
        _validar_boleto(c, val, hoje, avisos)
    for chave, _rot, _tp, obrig in ESQUEMA[tipo]:
        if chave not in val:
            if c[chave]:
                val[chave] = _st("lido")
            else:
                val[chave] = _st("faltando", "Campo obrigatório não encontrado.") if obrig else _st("vazio")
    return c, val, avisos


def _validar_doc(c, val, chave, rotulo, obrig):
    n = v.so_digitos(c[chave])
    if not c[chave]:
        return
    if len(n) in (11, 14) and v.documento_valido(n):
        c[chave] = v.formatar_documento(n)
        val[chave] = _st("validado", "CPF válido" if len(n) == 11 else "CNPJ com dígito verificador válido")
    else:
        val[chave] = _st("revisar", f"{rotulo} inválido: confira os dígitos.")


def _validar_data(c, val, chave, hoje, futuro_ok: bool):
    if not c[chave]:
        return None
    d = parse_data(c[chave])
    if d is None:
        val[chave] = _st("revisar", "Data não reconhecida (use dd/mm/aaaa).")
        return None
    c[chave] = fmt_data(d)
    if not futuro_ok and d > hoje + timedelta(days=1):
        val[chave] = _st("revisar", "Data de emissão no futuro.")
    elif d.year < 2000:
        val[chave] = _st("revisar", "Data muito antiga.")
    return d


def _validar_valor(c, val, chave):
    if not c[chave]:
        return None
    x = parse_valor(c[chave])
    if x is None or x <= 0:
        val[chave] = _st("revisar", "Valor inválido ou zerado.")
        return None
    c[chave] = fmt_valor(x)
    return x


def _validar_nota(c, val, hoje, avisos):
    if c["subtipo"] not in SUBTIPOS:
        c["subtipo"] = {"nfe": "NF-e", "nfse": "NFS-e", "cupom": "Cupom fiscal", "nfce": "Cupom fiscal"}.get(
            re.sub(r"[^a-z]", "", c["subtipo"].lower()), "Outra" if c["subtipo"] else "")
    _validar_doc(c, val, "cnpj_emitente", "CNPJ do emitente", True)
    _validar_doc(c, val, "doc_destinatario", "CNPJ/CPF do destinatário", False)
    d = _validar_data(c, val, "data_emissao", hoje, futuro_ok=False)
    _validar_valor(c, val, "valor_total")
    if c["chave_acesso"]:
        n = v.so_digitos(c["chave_acesso"])
        if len(n) != 44:
            val["chave_acesso"] = _st("revisar", f"A chave deve ter 44 dígitos (veio {len(n)}).")
        elif not v.chave_nfe_valida(n):
            val["chave_acesso"] = _st("revisar", "Dígito verificador (módulo 11) não confere: possível erro de leitura ou nota adulterada.")
            c["chave_acesso"] = v.formatar_chave(n)
        else:
            c["chave_acesso"] = v.formatar_chave(n)
            p = v.partes_chave_nfe(n)
            problemas = []
            if c["cnpj_emitente"] and v.so_digitos(c["cnpj_emitente"]) != p["cnpj"]:
                problemas.append("CNPJ da chave difere do CNPJ do emitente")
            if d and p["aamm"] != d.strftime("%y%m"):
                problemas.append("mês/ano da chave diferem da data de emissão")
            num = v.so_digitos(c["numero"])
            if num and int(num) != int(p["numero"]):
                problemas.append("número da nota difere do número dentro da chave")
                val["numero"] = _st("revisar", "Número difere do contido na chave de acesso.")
            val["chave_acesso"] = _st("revisar", "Chave válida, mas " + "; ".join(problemas) + ".") if problemas \
                else _st("validado", "Módulo 11 confere; CNPJ, mês e número batem com a nota.")
    elif c["subtipo"] == "NF-e":
        val["chave_acesso"] = _st("faltando", "NF-e normalmente traz chave de acesso de 44 dígitos.")


def _validar_boleto(c, val, hoje, avisos):
    b = None
    origem_num = c["linha_digitavel"] or c["codigo_barras"]
    if origem_num:
        b = v.analisar_boleto(origem_num, hoje)
        if not b.codigo_barras:
            val["linha_digitavel"] = _st("revisar", b.erros[0])
            b = None
        elif b.erros:
            val["linha_digitavel"] = _st("revisar", b.erros[0])
            c["linha_digitavel"] = v.formatar_linha(b.linha) if len(v.so_digitos(c["linha_digitavel"])) == 47 else c["linha_digitavel"]
            b = None  # não confie nos dados de um código com DV errado
        else:
            c["linha_digitavel"] = v.formatar_linha(b.linha)
            val["linha_digitavel"] = _st("validado", "Dígitos verificadores (módulos 10 e 11) conferem.")
            if not c["codigo_barras"]:
                c["codigo_barras"] = b.codigo_barras
            elif v.so_digitos(c["codigo_barras"]) != b.codigo_barras:
                val["codigo_barras"] = _st("revisar", "Código de barras diferente do derivado da linha digitável.")
            else:
                val["codigo_barras"] = _st("validado", "Igual ao derivado da linha digitável.")
            if not c["banco"]:
                c["banco"] = b.banco
    _validar_doc(c, val, "cnpj_beneficiario", "CNPJ/CPF do beneficiário", False)
    _validar_doc(c, val, "doc_pagador", "CNPJ/CPF do pagador", False)
    venc = _validar_data(c, val, "vencimento", hoje, futuro_ok=True)
    valor = _validar_valor(c, val, "valor")
    if b:  # preenche e confere com o que está codificado na linha digitável
        if not c["valor"] and b.valor > 0:
            c["valor"] = fmt_valor(b.valor)
            val["valor"] = _st("validado", "Preenchido a partir da linha digitável.")
        elif valor is not None and b.valor > 0:
            val["valor"] = _st("validado", "Confere com a linha digitável.") if abs(valor - b.valor) < 0.005 \
                else _st("revisar", f"Difere do valor da linha digitável (R$ {fmt_valor(b.valor)}).")
        if not c["vencimento"] and b.vencimento:
            c["vencimento"] = fmt_data(b.vencimento)
            val["vencimento"] = _st("validado", "Preenchido a partir da linha digitável.")
            venc = b.vencimento
        elif venc is not None and b.vencimento:
            val["vencimento"] = _st("validado", "Confere com o fator de vencimento.") if venc == b.vencimento \
                else _st("revisar", f"Difere do vencimento codificado ({fmt_data(b.vencimento)}).")
        if b.fator == 0:
            avisos.append("Boleto sem fator de vencimento (pagável a qualquer tempo).")
        if b.banco and c["banco"] == b.banco:
            val["banco"] = _st("validado", "Igual ao código embutido na linha digitável.")
        elif c["banco"] and c["banco"] != b.banco:
            val["banco"] = _st("revisar", f"Código do banco difere do da linha digitável ({b.banco}).")
    if venc and venc < hoje and val.get("vencimento", {}).get("status") != "revisar":
        avisos.append(f"Boleto vencido há {(hoje - venc).days} dia(s): confira juros e multa antes de pagar.")


# --------------------------------------------------------------------------- confiança
_PESO_STATUS = {"validado": 1.0, "lido": 0.85, "revisar": 0.3, "faltando": 0.0}


def calcular_confianca(tipo: str, val: dict, origem: str, conf_ia: float | None = None) -> float:
    soma = peso = 0.0
    for chave, _rot, _tp, obrig in ESQUEMA[tipo]:
        st = val[chave]["status"]
        if st == "vazio":
            continue
        p = 1.0 if obrig else 0.5
        soma += p * _PESO_STATUS[st]
        peso += p
    conf = soma / peso if peso else 0.0
    if any(x["status"] == "revisar" for x in val.values()):
        conf = min(conf, 0.8)
    if origem == "ia":
        conf = min(conf, 0.92)
        if conf_ia is not None:
            conf = min(conf, max(0.0, min(1.0, conf_ia)))
    return round(conf, 2)


def nivel(conf: float) -> str:
    return "alta" if conf >= 0.85 else "media" if conf >= 0.6 else "baixa"


def montar_resultado(tipo: str, campos: dict, origem: str, conf_ia: float | None = None,
                     hoje: date | None = None, avisos_extra: list[str] | None = None) -> dict:
    c, val, avisos = validar(tipo, campos, hoje)
    conf = calcular_confianca(tipo, val, origem, conf_ia)
    revisar = [k for k, x in val.items() if x["status"] in ("revisar", "faltando")]
    return {"tipo": tipo, "campos": c, "validacao": val, "confianca": conf, "nivel": nivel(conf),
            "origem": origem, "avisos": (avisos_extra or []) + avisos, "revisar": revisar}


# --------------------------------------------------------------------------- regras sobre texto de PDF
_RE_CNPJ = re.compile(r"(?<!\d)\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?!\d)")
_RE_CPF = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
# sem "(?<!\d)" de propósito: no PDF o código do banco pode vir colado à linha ("999-999990.04907...")
_RE_LINHA = re.compile(r"(?=(\d{5}[.\s]?\d{5}\s+\d{5}[.\s]?\d{6}\s+\d{5}[.\s]?\d{6}\s+\d\s+\d{14})(?!\d))")
_RE_CHAVE = re.compile(r"(?<!\d)(?:\d{4}\s?){10}\d{4}(?!\d)")
_RE_VALOR = r"R?\$?\s*(\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2})"


def _primeiro(padrao: str, texto: str, flags=re.I | re.M, grupo: int = 1) -> str:
    m = re.search(padrao, texto, flags)
    return m.group(grupo).strip() if m else ""


def _doc_em(texto: str) -> str:
    for rx in (_RE_CNPJ, _RE_CPF):
        for m in rx.finditer(texto):
            if v.documento_valido(m.group(0)):
                return m.group(0)
    m = _RE_CNPJ.search(texto) or _RE_CPF.search(texto)
    return m.group(0) if m else ""


def detectar_tipo(texto: str) -> str | None:
    t = texto.upper()
    if _RE_LINHA.search(texto) and "DANFE" not in t:
        return "boleto"
    if re.search(r"DANFE|NFS-?E|NFC-?E|NF-?E\b|NOTA FISCAL|CUPOM FISCAL|CF-E", t):
        return "nota"
    if re.search(r"BENEFICI[ÁA]RIO|FICHA DE COMPENSA|RECIBO DO PAGADOR", t):
        return "boleto"
    return None


def extrair_por_regras(texto: str) -> dict | None:
    tipo = detectar_tipo(texto)
    if tipo == "boleto":
        return {"tipo": "boleto", "campos": _regras_boleto(texto)}
    if tipo == "nota":
        return {"tipo": "nota", "campos": _regras_nota(texto)}
    return None


def _regras_boleto(t: str) -> dict:
    achados = [v.so_digitos(m.group(1)) for m in _RE_LINHA.finditer(t)]
    linha = next((x for x in achados if v.analisar_boleto(x).valido), achados[0] if achados else "")
    benef_sec = re.split(r"(?mi)^\s*(?:Pagador|Sacado)\b", t, maxsplit=1)
    antes = benef_sec[0]
    depois = benef_sec[1] if len(benef_sec) > 1 else ""
    benef = _primeiro(r"^\s*(?:Benefici[áa]rio|Cedente)\s*:?\s*\n?\s*([^\n]+)", antes)
    return {
        "beneficiario": benef,
        "cnpj_beneficiario": _doc_em(antes[antes.lower().find("benefici"):] if "benefici" in antes.lower() else antes),
        "pagador": _primeiro(r"^\s*(?:Pagador|Sacado)\s*:?\s*\n?\s*([^\n]+)", t),
        "doc_pagador": _doc_em(depois),
        "numero_documento": _primeiro(r"N[º°o]\.?\s*do\s*documento\s*:?\s*\n?\s*(\S+)", t),
        "vencimento": _primeiro(r"Vencimento\s*:?\s*\n?\s*(\d{2}/\d{2}/\d{4})", t),
        "valor": _primeiro(r"Valor\s*do\s*documento\s*:?\s*\n?\s*" + _RE_VALOR, t),
        "linha_digitavel": linha,
    }


def _regras_nota(t: str) -> dict:
    up = t.upper()
    if re.search(r"NFS-?E|SERVI[ÇC]OS ELETR", up):
        sub = "NFS-e"
    elif re.search(r"NFC-?E|CUPOM FISCAL|CF-E", up):
        sub = "Cupom fiscal"
    else:
        sub = "NF-e"
    partes = re.split(r"(?mi)^\s*(?:DESTINAT[ÁA]RIO|TOMADOR)\b", t, maxsplit=1)
    emit_sec = partes[0]
    dest_sec = partes[1] if len(partes) > 1 else ""
    dest_sec = re.split(r"(?mi)^\s*(?:ITENS|DISCRIMINA[ÇC][ÃA]O|DADOS DO PRODUTO)", dest_sec, maxsplit=1)[0]

    emitente = _primeiro(r"Raz[ãa]o\s*Social\s*:\s*([^\n]+)", emit_sec)
    if not emitente:  # cupom: nome da loja na linha acima do CNPJ
        linhas = [x.strip() for x in emit_sec.splitlines() if x.strip()]
        for i, ln in enumerate(linhas):
            if re.match(r"CNPJ", ln, re.I) and i > 0:
                emitente = linhas[i - 1].title()
                break
    numero = (_primeiro(r"N[úu]mero\s*da\s*Nota\s*:?\s*([\w./-]+)", t)
              or _primeiro(r"(?:NF-?e|NFC-?e)\s*N[º°o]\.?\s*([\d.]+)", t)
              or _primeiro(r"\bN[º°o]\.?\s*:?\s*([\d./]+)", t))
    chave = ""
    m = _RE_CHAVE.search(t)
    if m:
        chave = v.so_digitos(m.group(0))
    valor = (_primeiro(r"VALOR\s*TOTAL\s*(?:DA\s*NOTA|DO\s*SERVI[ÇC]O)\s*:?\s*" + _RE_VALOR, t)
             or _primeiro(r"^\s*TOTAL\s*(?:A\s*PAGAR)?\s*:?\s*" + _RE_VALOR, t)
             or _primeiro(r"VALOR\s*TOTAL\s*:?\s*" + _RE_VALOR, t))
    if not valor:
        todos = [parse_valor(x) for x in re.findall(r"\d{1,3}(?:\.\d{3})*,\d{2}", t)]
        todos = [x for x in todos if x]
        valor = fmt_valor(max(todos)) if todos else ""
    emissao = (_primeiro(r"Emiss[ãa]o\s*:?\s*(\d{2}/\d{2}/\d{4})", t)
               or _primeiro(r"(\d{2}/\d{2}/\d{4})", t))
    if sub == "NFS-e":
        desc = _primeiro(r"DISCRIMINA[ÇC][ÃA]O\s*DO\s*SERVI[ÇC]O\s*\n(.+?)\n\s*(?:ISS|VALOR|TOTAL)", t, re.I | re.S)
        desc = " ".join(desc.split())
    else:
        itens = re.findall(r"(?m)^\s*\d{3}\s+(.+?)\s+(?:UN|CX|PC|KG|M|L|PCT)\s+\d", t)
        desc = "; ".join(i.strip() for i in itens)
    return {
        "subtipo": sub, "numero": numero, "serie": _primeiro(r"S[ée]rie\s*:?\s*(\w+)", t),
        "data_emissao": emissao, "emitente": emitente, "cnpj_emitente": _doc_em(emit_sec),
        "destinatario": _primeiro(r"Raz[ãa]o\s*Social\s*:\s*([^\n]+)", dest_sec),
        "doc_destinatario": _doc_em(dest_sec), "valor_total": valor, "chave_acesso": chave,
        "descricao": desc[:300],
    }


# --------------------------------------------------------------------------- arquivo -> resultado
def detectar_formato(dados: bytes) -> str | None:
    """Confere o tipo real pelo conteúdo (não confia na extensão)."""
    if dados[:5] == b"%PDF-":
        return "pdf"
    if dados[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if dados[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    return None


MIME = {"pdf": "application/pdf", "jpeg": "image/jpeg", "png": "image/png"}


def texto_do_pdf(dados: bytes) -> str:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        leitor = PdfReader(io.BytesIO(dados))
        if leitor.is_encrypted and not leitor.decrypt(""):
            raise ErroDocumento("O PDF está protegido por senha.", 422)
        if len(leitor.pages) > MAX_PAGINAS:
            raise ErroDocumento(f"PDF com muitas páginas (máximo {MAX_PAGINAS} na demonstração).", 413)
        return "\n".join((p.extract_text() or "") for p in leitor.pages)
    except ErroDocumento:
        raise
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError):
        raise ErroDocumento("Não consegui abrir o PDF (arquivo corrompido?).", 422) from None


def processar_arquivo(dados: bytes, llm, hoje: date | None = None) -> dict:
    """Recebe os bytes do arquivo e devolve o resultado completo (ver montar_resultado)."""
    formato = detectar_formato(dados)
    if formato is None:
        raise ErroDocumento("Formato não aceito. Envie PDF, JPG ou PNG.", 415)
    avisos: list[str] = []
    if formato == "pdf":
        texto = texto_do_pdf(dados)
        if len(texto.strip()) >= 40:
            achado = extrair_por_regras(texto)
            if achado:
                res = montar_resultado(achado["tipo"], achado["campos"], "regras", hoje=hoje)
                if res["confianca"] >= 0.5 or not llm.disponivel():
                    return res
                avisos.append("Leitura por regras teve confiança baixa; tentei a IA.")
            elif not llm.disponivel():
                raise ErroDocumento("Não reconheci este PDF como nota fiscal ou boleto.", 422)
        else:
            avisos.append("PDF sem texto (escaneado): leitura por IA com visão.")
    extraido = llm.extrair(dados, MIME[formato])  # pode levantar LLMError / LLMIndisponivel
    tipo = extraido.get("tipo")
    if tipo not in ESQUEMA:
        raise ErroDocumento("A IA não reconheceu o documento como nota fiscal ou boleto.", 422)
    origem = "exemplo" if extraido.get("_exemplo") else "ia"
    return montar_resultado(tipo, extraido.get("campos", {}), origem, extraido.get("confianca"), hoje, avisos)
