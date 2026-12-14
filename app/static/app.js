"use strict";
// Interface do Leitor de Notas. Todo texto vindo do servidor entra via textContent/value (sem innerHTML).
const $ = (id) => document.getElementById(id);
const estado = { config: null, resultado: null, arquivo: "", abaAtiva: "nota", planilha: { nota: [], boleto: [] }, urlPrevia: null };
const ROTULOS_ST = { validado: "Validado", lido: "Lido", revisar: "Revisar", faltando: "Faltando" };
const ORIGENS = { regras: "regras (sem IA)", ia: "IA com visão", exemplo: "exemplo pré-calculado" };
const NOMES_TIPO = { nota: "Nota fiscal / cupom", boleto: "Boleto bancário" };
const COLUNAS_TABELA = {
  nota: ["subtipo", "numero", "data_emissao", "emitente", "valor_total", "confianca", "situacao"],
  boleto: ["beneficiario", "vencimento", "valor", "banco", "confianca", "situacao"],
};
const CAMPOS_MONO = ["cnpj_emitente", "doc_destinatario", "chave_acesso", "linha_digitavel", "codigo_barras", "cnpj_beneficiario", "doc_pagador"];
const CAMPOS_LARGOS = ["emitente", "destinatario", "chave_acesso", "descricao", "beneficiario", "pagador", "linha_digitavel", "codigo_barras"];

function el(tag, classe, texto) {
  const e = document.createElement(tag);
  if (classe) e.className = classe;
  if (texto !== undefined) e.textContent = texto;
  return e;
}

async function api(url, opcoes) {
  const r = await fetch(url, opcoes);
  let corpo = null;
  try { corpo = await r.json(); } catch (_) { /* resposta sem JSON */ }
  if (!r.ok) {
    const e = new Error((corpo && corpo.erro) || `Erro ${r.status}`);
    e.tipo = corpo && corpo.tipo_erro;
    throw e;
  }
  return corpo;
}

// ---------------------------------------------------------------- exemplos
async function carregarExemplos() {
  const lista = await api("/api/exemplos");
  const box = $("exemplos");
  box.replaceChildren();
  for (const ex of lista) {
    const b = el("button", "ex");
    b.type = "button";
    b.dataset.id = ex.id;
    const tp = el("span", "tp" + (ex.tipo_arquivo === "imagem" ? " ia" : ""), ex.tipo_arquivo === "imagem" ? "IMG" : "PDF");
    b.append(el("b", "", ex.titulo), el("small", "", ex.descricao), tp);
    b.addEventListener("click", () => usarExemplo(ex));
    box.append(b);
  }
}

async function usarExemplo(ex) {
  marcarExemplo(ex.id);
  mostrarCarregando();
  try {
    const [blob, res] = await Promise.all([
      fetch(`/api/exemplos/${encodeURIComponent(ex.id)}/previa`).then((r) => r.blob()),  // imagem (PNG) do exemplo
      api(`/api/exemplos/${encodeURIComponent(ex.id)}/processar`, { method: "POST" }),
    ]);
    mostrarPrevia(blob, ex.arquivo, false);
    mostrarResultado(res);
  } catch (e) {
    mostrarErro(e);
  }
}

function marcarExemplo(id) {
  document.querySelectorAll(".ex").forEach((b) => b.classList.toggle("ativo", b.dataset.id === id));
}

// ---------------------------------------------------------------- upload
async function enviarArquivo(arquivo) {
  if (!arquivo) return;
  marcarExemplo("");
  mostrarCarregando();
  const fd = new FormData();
  fd.append("arquivo", arquivo);
  const ehPdf = arquivo.type === "application/pdf" || /\.pdf$/i.test(arquivo.name);
  mostrarPrevia(arquivo, arquivo.name, ehPdf);
  try {
    mostrarResultado(await api("/api/processar", { method: "POST", body: fd }));
  } catch (e) {
    mostrarErro(e);
  }
}

function mostrarPrevia(blob, nome, ehPdf) {
  if (estado.urlPrevia) URL.revokeObjectURL(estado.urlPrevia);
  const tipo = ehPdf ? "application/pdf" : blob.type || "image/png";
  estado.urlPrevia = URL.createObjectURL(blob.type === tipo ? blob : new Blob([blob], { type: tipo }));
  const corpo = $("previa-corpo");
  corpo.replaceChildren();
  if (ehPdf) {
    const f = document.createElement("iframe");
    f.src = estado.urlPrevia;
    f.title = "Pré-visualização do PDF";
    corpo.append(f);
  } else {
    const i = document.createElement("img");
    i.src = estado.urlPrevia;
    i.alt = "Pré-visualização do documento enviado";
    corpo.append(i);
  }
  $("previa-t").textContent = nome;
  $("previa").hidden = false;
}

// ---------------------------------------------------------------- resultado
function mostrarCarregando() {
  $("vazio").hidden = true; $("erro").hidden = true; $("resultado").hidden = true;
  $("carregando").hidden = false;
}

function mostrarErro(e) {
  $("carregando").hidden = true; $("resultado").hidden = true; $("vazio").hidden = true;
  const caixa = $("erro");
  caixa.className = "caixa " + (e.tipo === "sem_ia" ? "aviso" : "erro");
  caixa.textContent = e.message;
  caixa.hidden = false;
}

function mostrarResultado(res) {
  estado.resultado = res;
  estado.arquivo = res.arquivo || "";
  $("carregando").hidden = true; $("erro").hidden = true; $("vazio").hidden = true;
  $("r-tipo").textContent = NOMES_TIPO[res.tipo] || res.tipo;
  $("r-origem").textContent = ORIGENS[res.origem] || res.origem;
  atualizarConfianca(res);
  construirForm(res);
  $("msg-add").textContent = "";
  $("resultado").hidden = false;
}

function atualizarConfianca(res) {
  const pct = Math.round(res.confianca * 100);
  $("r-conf-n").textContent = pct + "%";
  $("r-conf-b").style.width = pct + "%";
  $("r-conf-b").parentElement.className = "barra " + res.nivel;
  const falhas = res.revisar.length;
  $("r-conf-nivel").textContent = `Confiança ${res.nivel === "media" ? "média" : res.nivel}` +
    (falhas ? ` - ${falhas} campo(s) para revisar` : " - todos os campos conferem");
  const av = $("r-avisos");
  av.replaceChildren();
  for (const t of res.avisos || []) av.append(el("div", "caixa aviso", t));
  if (res.origem === "exemplo") {
    av.append(el("div", "caixa info", "Modo demonstração: este resultado de imagem é pré-calculado. Com a IA ativada, qualquer foto enviada é lida na hora. As validações abaixo rodam de verdade."));
  }
}

function construirForm(res) {
  const form = $("form");
  form.replaceChildren();
  for (const c of estado.config.esquema[res.tipo]) {
    const wrap = el("div", "campo" + (CAMPOS_LARGOS.includes(c.chave) ? " larga" : ""));
    wrap.dataset.chave = c.chave;
    const rot = el("label", "", c.rotulo + (c.obrigatorio ? " *" : ""));
    rot.htmlFor = "f-" + c.chave;
    rot.append(el("span", "selo-st"));
    let campo;
    if (c.tipo === "subtipo") {
      campo = document.createElement("select");
      for (const s of ["", ...estado.config.subtipos]) campo.append(new Option(s || "(escolha)", s));
    } else if (c.chave === "descricao") {
      campo = document.createElement("textarea");
      campo.rows = 2;
    } else {
      campo = document.createElement("input");
      campo.type = "text";
    }
    campo.id = "f-" + c.chave;
    campo.name = c.chave;
    campo.value = res.campos[c.chave] || "";
    if (CAMPOS_MONO.includes(c.chave)) campo.classList.add("mono");
    campo.addEventListener("change", revalidar);
    wrap.append(rot, campo, el("div", "msg"));
    form.append(wrap);
  }
  pintarStatus(res.validacao);
}

function pintarStatus(validacao) {
  document.querySelectorAll("#form .campo").forEach((w) => {
    const v = validacao[w.dataset.chave] || { status: "vazio", msg: "" };
    w.classList.remove("revisar", "faltando");
    if (v.status === "revisar" || v.status === "faltando") w.classList.add(v.status);
    const s = w.querySelector(".selo-st");
    s.className = "selo-st" + (ROTULOS_ST[v.status] ? " st-" + v.status : "");
    s.textContent = ROTULOS_ST[v.status] || "";
    w.querySelector(".msg").textContent = v.msg || "";
  });
}

function camposDoForm() {
  const out = {};
  document.querySelectorAll("#form [name]").forEach((i) => { out[i.name] = i.value; });
  return out;
}

async function revalidar() {
  if (!estado.resultado) return;
  try {
    const res = await api("/api/validar", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tipo: estado.resultado.tipo, campos: camposDoForm(), origem: estado.resultado.origem === "ia" ? "ia" : "regras" }),
    });
    for (const [k, v] of Object.entries(res.campos)) {
      const i = $("f-" + k);
      if (i && i.value !== v) i.value = v;  // normaliza formato (datas, CNPJ, valores)
    }
    estado.resultado = { ...estado.resultado, ...res, arquivo: estado.arquivo };
    atualizarConfianca(estado.resultado);
    pintarStatus(res.validacao);
  } catch (e) {
    $("msg-add").textContent = e.message;
  }
}

async function adicionar() {
  const btn = $("btn-add");
  btn.disabled = true;
  try {
    const r = await api("/api/planilha/linhas", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tipo: estado.resultado.tipo, campos: camposDoForm(), arquivo: estado.arquivo, origem: estado.resultado.origem }),
    });
    $("msg-add").textContent = `Linha adicionada (${r.linha.situacao === "OK" ? "conferida" : "marcada para revisão"}). Veja na planilha abaixo.` + (r.aviso ? " " + r.aviso : "");
    estado.abaAtiva = estado.resultado.tipo;
    await carregarPlanilha();
    $("t3").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (e) {
    $("msg-add").textContent = e.message;
  } finally {
    btn.disabled = false;
  }
}

function descartar() {
  estado.resultado = null;
  $("resultado").hidden = true; $("erro").hidden = true; $("previa").hidden = true; $("vazio").hidden = false;
  marcarExemplo("");
}

// ---------------------------------------------------------------- planilha
function brl(n) { return n.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }); }
function numeroBR(s) { const n = parseFloat(String(s || "").replace(/\./g, "").replace(",", ".")); return isNaN(n) ? 0 : n; }

async function carregarPlanilha() {
  const dados = await api("/api/planilha");
  estado.planilha = dados;
  estado.titulos = dados.colunas;
  desenharTabela();
}

function desenharTabela() {
  const tipo = estado.abaAtiva;
  document.querySelectorAll(".aba").forEach((a) => {
    const ativa = a.dataset.aba === tipo;
    a.classList.toggle("ativa", ativa);
    a.setAttribute("aria-selected", ativa);
  });
  $("n-nota").textContent = estado.planilha.nota.length;
  $("n-boleto").textContent = estado.planilha.boleto.length;
  const linhas = estado.planilha[tipo];
  const cols = COLUNAS_TABELA[tipo];
  const titulo = (k) => (estado.titulos[tipo].find((c) => c.chave === k) || { titulo: k }).titulo;
  const chaveValor = tipo === "nota" ? "valor_total" : "valor";
  const t = $("tabela");
  t.replaceChildren();
  const cab = el("tr");
  cols.forEach((k) => cab.append(el("th", k === chaveValor ? "d" : "", titulo(k))));
  const thead = el("thead");
  thead.append(cab);
  t.append(thead);
  const corpo = el("tbody");
  if (!linhas.length) {
    const tr = el("tr"), td = el("td", "vz", "Nenhuma linha ainda. Processe um documento e clique em \"Adicionar à planilha\".");
    td.colSpan = cols.length;
    tr.append(td); corpo.append(tr);
  }
  let total = 0;
  for (const l of linhas) {
    const tr = el("tr", l.situacao === "Revisar" ? "rev" : "");
    total += numeroBR(l[chaveValor]);
    for (const k of cols) {
      let txt = l[k] ?? "";
      let cls = "";
      if (k === "confianca") txt = Math.round(txt * 100) + "%";
      if (k === chaveValor) { txt = brl(numeroBR(txt)); cls = "d"; }
      if (k === "situacao") cls = txt === "OK" ? "ok" : "rv";
      tr.append(el("td", cls, txt));
    }
    if (l.observacoes) tr.title = l.observacoes;
    corpo.append(tr);
  }
  t.append(corpo);
  const tot = $("total-aba");
  tot.replaceChildren(document.createTextNode(`${linhas.length} documento(s) - total `), el("b", "", brl(total)));
}

async function limpar() {
  await api("/api/planilha", { method: "DELETE" });
  await carregarPlanilha();
}

// ---------------------------------------------------------------- início
async function iniciar() {
  estado.config = await api("/api/config");
  $("max-mb").textContent = estado.config.max_mb;
  $("aviso-ia").textContent = estado.config.ia_ativa
    ? "Leitura por IA ativa: fotos e PDFs escaneados enviados por você são lidos pelo modelo e depois conferidos pelas validações."
    : "Modo demonstração sem IA: PDFs com texto e os exemplos funcionam; fotos e PDFs escaneados enviados por você mostram um aviso.";
  await carregarExemplos();
  await carregarPlanilha();

  const input = $("arquivo"), caixa = $("soltar");
  input.addEventListener("change", () => { enviarArquivo(input.files[0]); input.value = ""; });
  caixa.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  ["dragenter", "dragover"].forEach((ev) => caixa.addEventListener(ev, (e) => { e.preventDefault(); caixa.classList.add("sobre"); }));
  ["dragleave", "drop"].forEach((ev) => caixa.addEventListener(ev, (e) => { e.preventDefault(); caixa.classList.remove("sobre"); }));
  caixa.addEventListener("drop", (e) => enviarArquivo(e.dataTransfer.files[0]));
  window.addEventListener("dragover", (e) => e.preventDefault());
  window.addEventListener("drop", (e) => e.preventDefault());

  $("btn-add").addEventListener("click", adicionar);
  $("btn-descartar").addEventListener("click", descartar);
  $("btn-limpar").addEventListener("click", limpar);
  document.querySelectorAll(".aba").forEach((a) => a.addEventListener("click", () => { estado.abaAtiva = a.dataset.aba; desenharTabela(); }));

  // Atalhos para prints/demonstração: ?preencher=id1,id2 já lança esses exemplos na planilha; ?exemplo=id abre um exemplo.
  const params = new URLSearchParams(location.search);
  for (const id of (params.get("preencher") || "").split(",").filter(Boolean)) {
    const res = await api(`/api/exemplos/${encodeURIComponent(id)}/processar`, { method: "POST" }).catch(() => null);
    if (res) await api("/api/planilha/linhas", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tipo: res.tipo, campos: res.campos, arquivo: res.arquivo, origem: res.origem }) });
  }
  await carregarPlanilha();
  const pedido = params.get("exemplo");
  if (pedido) {
    const lista = await api("/api/exemplos");
    const ex = lista.find((x) => x.id === pedido);
    if (ex) await usarExemplo(ex);
  }
}

iniciar().catch((e) => mostrarErro(e));
