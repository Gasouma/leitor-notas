"""Validadores de documentos brasileiros: CNPJ, CPF, chave de acesso da NF-e e boleto bancário.

Tudo aqui é função pura (sem rede, sem arquivos), fácil de testar.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta


def so_digitos(texto: str | None) -> str:
    return re.sub(r"\D", "", texto or "")


# ----------------------------------------------------------------- CNPJ / CPF
def _dv_cnpj(base: str) -> str:
    """Calcula os 2 dígitos verificadores a partir dos 12 primeiros dígitos (módulo 11)."""
    pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    out = ""
    for _ in range(2):
        soma = sum(int(d) * p for d, p in zip(base, pesos))
        resto = soma % 11
        dv = "0" if resto < 2 else str(11 - resto)
        base += dv
        out += dv
        pesos = [6] + pesos
    return out


def cnpj_valido(valor: str | None) -> bool:
    n = so_digitos(valor)
    if len(n) != 14 or len(set(n)) == 1:
        return False
    return _dv_cnpj(n[:12]) == n[12:]


def formatar_cnpj(valor: str) -> str:
    n = so_digitos(valor)
    return f"{n[:2]}.{n[2:5]}.{n[5:8]}/{n[8:12]}-{n[12:]}" if len(n) == 14 else valor


def _dv_cpf(base: str) -> str:
    out = ""
    for _ in range(2):
        soma = sum(int(d) * p for d, p in zip(base, range(len(base) + 1, 1, -1)))
        resto = (soma * 10) % 11
        dv = "0" if resto == 10 else str(resto)
        base += dv
        out += dv
    return out


def cpf_valido(valor: str | None) -> bool:
    n = so_digitos(valor)
    if len(n) != 11 or len(set(n)) == 1:
        return False
    return _dv_cpf(n[:9]) == n[9:]


def formatar_cpf(valor: str) -> str:
    n = so_digitos(valor)
    return f"{n[:3]}.{n[3:6]}.{n[6:9]}-{n[9:]}" if len(n) == 11 else valor


def documento_valido(valor: str | None) -> bool:
    """CPF (11 dígitos) ou CNPJ (14 dígitos)."""
    n = so_digitos(valor)
    return cpf_valido(n) if len(n) == 11 else cnpj_valido(n)


def formatar_documento(valor: str) -> str:
    n = so_digitos(valor)
    return formatar_cpf(n) if len(n) == 11 else formatar_cnpj(n)


# ----------------------------------------------------------------- Chave NF-e
def dv_chave_nfe(chave43: str) -> str:
    """Módulo 11, pesos 2 a 9 da direita para a esquerda."""
    soma, peso = 0, 2
    for d in reversed(chave43):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    resto = soma % 11
    return "0" if resto < 2 else str(11 - resto)


def chave_nfe_valida(valor: str | None) -> bool:
    n = so_digitos(valor)
    return len(n) == 44 and dv_chave_nfe(n[:43]) == n[43]


def partes_chave_nfe(valor: str) -> dict:
    """Quebra a chave: UF, ano/mês, CNPJ do emitente, modelo, série, número."""
    n = so_digitos(valor)
    return {"uf": n[0:2], "aamm": n[2:6], "cnpj": n[6:20], "modelo": n[20:22],
            "serie": n[22:25], "numero": n[25:34]}


def formatar_chave(valor: str) -> str:
    n = so_digitos(valor)
    return " ".join(n[i:i + 4] for i in range(0, len(n), 4))


# ----------------------------------------------------------------- Boleto
BASE_FATOR = date(1997, 10, 7)  # fator 0; a partir de 22/02/2025 o fator reinicia em 1000


def modulo10(numero: str) -> str:
    soma, peso = 0, 2
    for d in reversed(numero):
        p = int(d) * peso
        soma += p // 10 + p % 10
        peso = 1 if peso == 2 else 2
    return str((10 - soma % 10) % 10)


def modulo11_barras(numero43: str) -> str:
    soma, peso = 0, 2
    for d in reversed(numero43):
        soma += int(d) * peso
        peso = 2 if peso == 9 else peso + 1
    dv = 11 - soma % 11
    return "1" if dv in (0, 10, 11) else str(dv)


def fator_para_data(fator: int, hoje: date | None = None) -> date | None:
    """Converte o fator de vencimento em data (escolhe o ciclo de 9000 dias mais próximo de hoje)."""
    if fator == 0:
        return None
    hoje = hoje or date.today()
    base = BASE_FATOR + timedelta(days=fator)
    candidatas = [base + timedelta(days=9000 * k) for k in range(0, 4)]
    return min(candidatas, key=lambda d: abs((d - hoje).days))


def data_para_fator(d: date) -> int:
    dias = (d - BASE_FATOR).days
    while dias > 9999:
        dias -= 9000
    return dias


@dataclass
class Boleto:
    linha: str                 # 47 dígitos
    codigo_barras: str         # 44 dígitos
    banco: str
    moeda: str
    fator: int
    valor: float
    vencimento: date | None
    campo_livre: str
    erros: list[str]

    @property
    def valido(self) -> bool:
        return not self.erros


def linha_para_barras(linha: str) -> str:
    """Converte os 47 dígitos da linha digitável nos 44 do código de barras."""
    return linha[0:4] + linha[32] + linha[33:47] + linha[4:9] + linha[10:20] + linha[21:31]


def barras_para_linha(barras: str) -> str:
    """Faz o caminho inverso, calculando os dígitos verificadores dos 3 campos."""
    livre = barras[19:44]
    c1 = barras[0:4] + livre[0:5]
    c2 = livre[5:15]
    c3 = livre[15:25]
    return c1 + modulo10(c1) + c2 + modulo10(c2) + c3 + modulo10(c3) + barras[4] + barras[5:19]


def formatar_linha(linha: str) -> str:
    n = so_digitos(linha)
    if len(n) != 47:
        return linha
    return f"{n[0:5]}.{n[5:10]} {n[10:15]}.{n[15:21]} {n[21:26]}.{n[26:32]} {n[32]} {n[33:]}"


def analisar_boleto(texto: str, hoje: date | None = None) -> Boleto:
    """Aceita linha digitável (47 dígitos) ou código de barras (44) e valida os dígitos.

    Boletos de arrecadação/convênio (48 dígitos, começam com 8) não são tratados nesta demo.
    """
    n = so_digitos(texto)
    erros: list[str] = []
    if len(n) == 47:
        linha, barras = n, linha_para_barras(n)
        for nome, ini, fim in (("1º", 0, 9), ("2º", 10, 20), ("3º", 21, 31)):
            if modulo10(n[ini:fim]) != n[fim]:
                erros.append(f"Dígito verificador do {nome} campo da linha digitável não confere.")
    elif len(n) == 44:
        barras = n
        linha = barras_para_linha(barras)
    else:
        return Boleto(n, "", "", "", 0, 0.0, None, "", [f"Esperado 47 dígitos (linha digitável) ou 44 (código de barras); veio {len(n)}."])
    if modulo11_barras(barras[:4] + barras[5:]) != barras[4]:
        erros.append("Dígito verificador geral (módulo 11) não confere.")
    fator = int(barras[5:9])
    valor = int(barras[9:19]) / 100
    return Boleto(linha, barras, barras[0:3], barras[3], fator, valor,
                  fator_para_data(fator, hoje), barras[19:], erros)
