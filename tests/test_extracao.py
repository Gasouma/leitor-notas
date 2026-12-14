from datetime import date

import pytest

from app import extracao as ex
from app.llm import FakeLLM, LLMIndisponivel
from tests.conftest import bytes_amostra

HOJE = date(2026, 12, 14)
PDFS = ["nfe-metalurgica", "nfe-distribuidora", "nfse-consultoria", "boleto-aluguel", "nfe-chave-invalida"]


@pytest.mark.parametrize("eid", PDFS)
def test_pdf_com_texto_bate_com_o_gabarito(eid, indice):
    item = indice[eid]
    res = ex.processar_arquivo(bytes_amostra(item["arquivo"]), FakeLLM(), hoje=HOJE)
    assert res["origem"] == "regras"  # sem IA
    assert res["tipo"] == item["gabarito"]["tipo"]
    assert res["campos"] == item["gabarito"]["campos"]


def test_nfe_boa_tem_confianca_alta_e_nada_a_revisar(indice):
    res = ex.processar_arquivo(bytes_amostra("nfe-metalurgica.pdf"), FakeLLM(), hoje=HOJE)
    assert res["revisar"] == [] and res["nivel"] == "alta"
    assert res["validacao"]["chave_acesso"]["status"] == "validado"
    assert res["validacao"]["cnpj_emitente"]["status"] == "validado"


def test_chave_com_digito_errado_vai_para_revisao():
    res = ex.processar_arquivo(bytes_amostra("nfe-chave-invalida.pdf"), FakeLLM(), hoje=HOJE)
    assert res["revisar"] == ["chave_acesso"]
    assert "módulo 11" in res["validacao"]["chave_acesso"]["msg"]
    assert res["nivel"] != "alta"


def test_boleto_validado_e_vencimento_conferido():
    res = ex.processar_arquivo(bytes_amostra("boleto-aluguel.pdf"), FakeLLM(), hoje=HOJE)
    v = res["validacao"]
    assert v["linha_digitavel"]["status"] == "validado"
    assert v["vencimento"]["status"] == "validado" and v["valor"]["status"] == "validado"
    assert res["campos"]["banco"] == "999" and res["revisar"] == []


def test_boleto_valor_diferente_da_linha_e_marcado():
    ok = ex.processar_arquivo(bytes_amostra("boleto-aluguel.pdf"), FakeLLM(), hoje=HOJE)
    campos = {**ok["campos"], "valor": "9.999,00"}
    res = ex.montar_resultado("boleto", campos, "regras", hoje=HOJE)
    assert res["validacao"]["valor"]["status"] == "revisar" and "valor" in res["revisar"]


def test_boleto_com_digito_trocado_nao_e_validado():
    ok = ex.processar_arquivo(bytes_amostra("boleto-aluguel.pdf"), FakeLLM(), hoje=HOJE)
    linha = ok["campos"]["linha_digitavel"]
    ruim = linha.replace("17425", "17426", 1)
    res = ex.montar_resultado("boleto", {**ok["campos"], "linha_digitavel": ruim}, "ia", hoje=HOJE)
    assert res["validacao"]["linha_digitavel"]["status"] == "revisar"


def test_boleto_vencido_gera_aviso():
    res = ex.processar_arquivo(bytes_amostra("boleto-aluguel.pdf"), FakeLLM(), hoje=date(2027, 2, 1))
    assert any("vencido" in a for a in res["avisos"])


def test_cnpj_invalido_e_campo_faltando():
    res = ex.montar_resultado("nota", {"numero": "10", "emitente": "X", "cnpj_emitente": "11.222.333/0001-82",
                                       "data_emissao": "01/11/2026", "valor_total": "10,00"}, "regras", hoje=HOJE)
    assert res["validacao"]["cnpj_emitente"]["status"] == "revisar"
    res2 = ex.montar_resultado("nota", {}, "regras", hoje=HOJE)
    assert res2["validacao"]["numero"]["status"] == "faltando" and res2["confianca"] == 0


def test_conversao_de_valor_e_data():
    assert ex.parse_valor("1.234,56") == 1234.56 and ex.parse_valor("R$ 10,5") == 10.5
    assert ex.parse_valor("1.234") == 1234 and ex.parse_valor("12.50") == 12.5 and ex.parse_valor("abc") is None
    assert ex.parse_data("2026-11-05") == date(2026, 11, 5) and ex.parse_data("32/13/2026") is None


def test_imagem_sem_ia_avisa():
    with pytest.raises(LLMIndisponivel):
        ex.processar_arquivo(bytes_amostra("cupom-mercado.png")[:-1] + b"\x00", FakeLLM())  # imagem que não é exemplo


def test_imagem_exemplo_usa_resultado_precalculado(indice):
    res = ex.processar_arquivo(bytes_amostra("cupom-mercado.png"), FakeLLM(), hoje=HOJE)
    assert res["origem"] == "exemplo" and res["campos"] == indice["cupom-mercado"]["gabarito"]["campos"]
    assert res["validacao"]["chave_acesso"]["status"] == "validado"  # validadores rodam de verdade


def test_llm_com_resposta_ruim_e_corrigida_pelos_validadores():
    padrao = {"tipo": "nota", "confianca": 0.99, "campos": {
        "subtipo": "NF-e", "numero": "5", "data_emissao": "2026-11-05", "emitente": "Loja Exemplo",
        "cnpj_emitente": "12.345.678/0001-90", "valor_total": "100.00", "chave_acesso": "1234"}}
    res = ex.processar_arquivo(bytes_amostra("cupom-mercado.png")[:-1] + b"\x00", FakeLLM(padrao), hoje=HOJE)
    assert res["origem"] == "ia" and res["confianca"] <= 0.8
    assert {"cnpj_emitente", "chave_acesso"} <= set(res["revisar"])
    assert res["campos"]["data_emissao"] == "05/11/2026" and res["campos"]["valor_total"] == "100,00"


def test_formatos_invalidos():
    with pytest.raises(ex.ErroDocumento) as e:
        ex.processar_arquivo(b"MZ\x90\x00 isto nao e documento", FakeLLM())
    assert e.value.status == 415
    with pytest.raises(ex.ErroDocumento):
        ex.processar_arquivo(b"%PDF-1.4 lixo", FakeLLM())
