from datetime import date

from app import validadores as v
from tests.conftest import AMOSTRAS


def test_cnpj_valido_e_invalido():
    assert v.cnpj_valido("11.222.333/0001-81")  # exemplo clássico de DV correto (fictício)
    assert not v.cnpj_valido("11.222.333/0001-82")
    assert not v.cnpj_valido("00000000000000")
    assert not v.cnpj_valido("123")
    assert v.formatar_cnpj("11222333000181") == "11.222.333/0001-81"


def test_cpf():
    assert v.cpf_valido("529.982.247-25")  # CPF de exemplo amplamente usado em documentação
    assert not v.cpf_valido("529.982.247-26")
    assert not v.cpf_valido("111.111.111-11")
    assert v.documento_valido("529.982.247-25") and v.documento_valido("11.222.333/0001-81")


def test_chave_nfe():
    base = "3526119199850000011755001000012345198051283"
    chave = base + v.dv_chave_nfe(base)
    assert v.chave_nfe_valida(chave)
    errada = chave[:-1] + str((int(chave[-1]) + 1) % 10)
    assert not v.chave_nfe_valida(errada)
    assert not v.chave_nfe_valida(chave[:-1])
    p = v.partes_chave_nfe(chave)
    assert p["cnpj"] == "91998500000117" and p["numero"] == "000012345" and p["aamm"] == "2611"


def test_modulo10_conhecido():
    # exemplo clássico: 001905009 -> DV 5 (módulo 10 da FEBRABAN)
    assert v.modulo10("001905009") == "5"


def _boleto_exemplo():
    corpo = "9999" + f"{v.data_para_fator(date(2027, 1, 10)):04d}" + "0000325000" + "0123456789012345678901234"
    barras = corpo[:4] + v.modulo11_barras(corpo) + corpo[4:]
    return barras, v.barras_para_linha(barras)


def test_boleto_linha_valida_e_campos():
    barras, linha = _boleto_exemplo()
    assert len(linha) == 47
    b = v.analisar_boleto(linha, hoje=date(2026, 12, 14))
    assert b.valido and b.codigo_barras == barras
    assert b.valor == 3250.00 and b.vencimento == date(2027, 1, 10) and b.banco == "999"
    assert v.analisar_boleto(barras, hoje=date(2026, 12, 14)).linha == linha  # aceita também o código de barras
    assert v.analisar_boleto(v.formatar_linha(linha)).valido  # com pontos e espaços


def test_boleto_digito_errado_e_detectado():
    _, linha = _boleto_exemplo()
    for pos in (3, 12, 27, 40):  # troca um dígito em lugares diferentes
        ruim = linha[:pos] + str((int(linha[pos]) + 1) % 10) + linha[pos + 1:]
        assert not v.analisar_boleto(ruim).valido, pos
    assert v.analisar_boleto("123").erros


def test_fator_vencimento_ciclo_novo():
    assert v.data_para_fator(date(2025, 2, 22)) == 1000  # o fator reiniciou em 22/02/2025
    assert v.fator_para_data(1000, hoje=date(2025, 3, 1)) == date(2025, 2, 22)
    assert v.fator_para_data(4789, hoje=date(2010, 6, 1)) == date(1997, 10, 7) + __import__("datetime").timedelta(days=4789)  # ciclo antigo
    assert v.fator_para_data(0) is None


def test_amostras_usam_apenas_documentos_validos(indice):
    import re
    for item in indice.values():
        c = item["gabarito"]["campos"]
        for k, val in c.items():
            if k.startswith(("cnpj", "doc_")) and val:
                assert v.cnpj_valido(val), (item["id"], k)
        if item["gabarito"]["tipo"] == "boleto":
            b = v.analisar_boleto(c["linha_digitavel"], hoje=date(2026, 12, 14))
            assert b.valido and b.codigo_barras == c["codigo_barras"]
            assert b.banco == "999"
    # nenhuma amostra usa CNPJ de empresa conhecida
    from scripts.gerar_exemplos import CNPJS_REAIS_CONHECIDOS
    texto = "".join(p.read_text(encoding="utf-8") for p in AMOSTRAS.glob("indice.json"))
    digitos = re.sub(r"\D", "", texto)
    assert not any(cnpj in digitos for cnpj in CNPJS_REAIS_CONHECIDOS)
