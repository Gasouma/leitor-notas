# Leitor de Notas Fiscais e Boletos

Você manda a foto ou o PDF da nota fiscal ou do boleto, e os dados caem numa linha da planilha, já conferidos. Chega de digitar número, CNPJ e vencimento à mão.

![Demonstração](docs/demo.gif)

**Demo ao vivo:** https://leitor-notas-demo.onrender.com (dados 100% fictícios; no plano gratuito o primeiro acesso pode levar até 1 minuto). Para rodar no seu PC: veja "Rodar localmente".

## O problema

Escritórios contábeis e pequenas empresas recebem dezenas de notas e boletos por semana, em foto de celular, PDF ou papel. Alguém digita tudo na planilha: é lento, e um dígito trocado no código de barras ou no CNPJ vira dor de cabeça (pagamento errado, lançamento errado).

## A solução

- **Lê o documento** (NF-e/DANFE, NFS-e, cupom fiscal, boleto) em foto JPG/PNG ou PDF.
- **Confere o que leu**: CNPJ/CPF com dígito verificador, chave de acesso da NF-e (44 dígitos, módulo 11, e se bate com CNPJ, mês e número da nota), linha digitável do boleto (módulos 10 e 11), vencimento pelo fator e valor codificado.
- **Mostra a confiança** e marca com "Revisar" cada campo que falhou, para uma pessoa olhar só o que importa.
- **Grava na planilha**: Excel com abas Notas e Boletos (formatado, com totais), CSV e, opcionalmente, Google Sheets.

## Como funciona

```mermaid
flowchart LR
    A[Foto / PDF] --> B{PDF com texto?}
    B -- sim --> C[Regras sobre o texto<br/>sem IA]
    B -- não --> D[IA com visão<br/>JSON de esquema fixo]
    C --> E[Validadores<br/>CNPJ, chave NF-e, boleto]
    D --> E
    E --> F[Revisão humana<br/>selos e confiança]
    F --> G[Excel / CSV / Google Sheets]
```

1. PDF com texto: leitura por regras, sem custo de IA e sem enviar nada a terceiros.
2. Foto ou PDF escaneado: modelo com visão (Gemini `gemini-3.5-flash-lite`, plano grátis de cerca de 20 pedidos por dia), configurado por `LLM_PROVIDER`.
3. A IA nunca é a palavra final: tudo passa pelos validadores. Tudo o que não confere vira "Revisar".
4. Você edita o que quiser na tela e clica em "Adicionar à planilha".

## Para quem é

Escritórios de contabilidade, lojas e prestadores de serviço, financeiro de pequenas empresas, condomínios e imobiliárias: quem lida com muitas notas e boletos e hoje digita tudo.

## Preço sugerido

**A partir de R$ 600** (implantação adaptada ao seu fluxo: modelos de nota que você recebe, formato da planilha, Google Sheets ou arquivo na rede). Custo de operação baixo: PDFs com texto não usam IA.

## Contato

Gabriel Martins · WhatsApp [(27) 99994-1688](https://wa.me/5527999941688) · sgabrielm2001@hotmail.com

## Rodar localmente

Pré-requisito: Python 3.10 ou mais novo (Windows).

```powershell
py -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\python -m uvicorn app.main:criar_app --factory --port 8000
```

Abra http://localhost:8000. Sem chave, os exemplos e os PDFs com texto funcionam; fotos enviadas por você mostram um aviso. Para ativar a IA, copie `.env.example` para `.env`, use `LLM_PROVIDER=gemini` e preencha `GEMINI_API_KEY` (chave grátis no Google AI Studio). O `.env` nunca vai para o git.

Testes: `.venv\Scripts\python -m pytest` (42 testes, sem rede). Regerar os exemplos: `.venv\Scripts\python scripts\gerar_exemplos.py`.

### Gravar num Excel do seu disco

Defina `PLANILHA_ARQUIVO=C:\caminho\notas.xlsx` no `.env`: cada "Adicionar" acrescenta a linha nesse arquivo (criado se não existir).

### Google Sheets (opcional)

1. `pip install gspread`
2. No Google Cloud, crie uma conta de serviço, gere a chave JSON e guarde fora do repositório.
3. Compartilhe a planilha com o e-mail da conta de serviço (permissão de editor).
4. No `.env`: `GOOGLE_SHEET_ID=<id da URL>` e `GOOGLE_CREDENTIALS_FILE=<caminho do JSON>`.

As abas Notas e Boletos são criadas se faltarem. Falha no Google não perde a linha da sessão.

## Segurança e LGPD

- Arquivos são lidos em memória e descartados; nada é gravado em disco no servidor.
- Limite de tamanho (8 MB), de páginas (5) e de tipo (confere o conteúdo real: PDF, JPG ou PNG), com limite de envios por IP.
- Texto vindo do documento nunca vira fórmula no Excel/CSV.
- A página avisa para não enviar documentos reais na demonstração. Com a IA ativa, a imagem é enviada ao Google para leitura; em uso real avalie o contrato de tratamento de dados.

## Dados da demonstração

8 exemplos (PDF e PNG) de empresas inventadas, marcados "DOCUMENTO FICTÍCIO — DEMONSTRAÇÃO". CNPJs gerados aleatoriamente com dígito verificador válido, na faixa de base 90.000.000 a 99.999.999, e checados contra uma lista de CNPJs conhecidos; não há CPFs. Boletos do "Banco Exemplo 999" têm linha digitável válida pelo algoritmo. Um dos exemplos tem a chave da NF-e adulterada de propósito, para mostrar a revisão.

## Limitações

- Regras de PDF foram calibradas nos layouts de exemplo; outros leiautes caem na IA (se ativa) ou pedem revisão.
- Boletos de arrecadação/convênio (48 dígitos) não são tratados.
- Sem IA ativa, fotos enviadas não são lidas (os exemplos em imagem usam resultado pré-calculado).
- O plano grátis do Gemini tem cota diária; o app tem um teto próprio (`LIMITE_IA_DIA`).
- No Render grátis a planilha da sessão se perde ao reiniciar; o primeiro acesso pode demorar.

Todos os direitos reservados; código público apenas para portfólio (veja LICENSE).
