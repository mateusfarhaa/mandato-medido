"use strict";
/* Mandato Medido — lê os JSONs oficiais commitados pela coleta diária.
   Referência da Casa: deputados em exercício (com e-mail oficial no
   cadastro). Perfis: todos que exerceram mandato na legislatura. */
const app = document.getElementById("app");
let DEPUTADOS = [], COLETA = {}, EM_EXERCICIO = new Set();

const fmtR$ = v => v == null ? "não localizado"
  : v.toLocaleString("pt-BR", {style:"currency", currency:"BRL", maximumFractionDigits:0});
const fmtN = v => v == null ? "não localizado" : v.toLocaleString("pt-BR");
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function evento(nome){ if (window.umami) umami.track(nome); }

function mediana(xs){ const s=[...xs].sort((a,b)=>a-b); const m=s.length>>1;
  return s.length%2 ? s[m] : (s[m-1]+s[m])/2; }
function referencia(valores){ // valores: Map id->numero (só em exercício)
  const xs=[...valores.values()].filter(v=>v!=null);
  return {media: xs.reduce((a,b)=>a+b,0)/xs.length, mediana: mediana(xs),
          percentil: v => v==null?null:Math.round(100*xs.filter(x=>x<v).length/xs.length)};
}
const verba = d => d.verba_gabinete ?? null;
const salario = d => d.salario ?? null;
function custo2026(d){ const v=verba(d), s=salario(d);
  return (v==null||s==null) ? null : d.ceap_2026+v+s*12; }
function refDe(fn){ const map=new Map();
  for (const d of DEPUTADOS) if (d.em_exercicio) { const v=fn(d); if(v!=null) map.set(d.id,v); }
  return referencia(map); }
const meritoTotal = d => Object.values(d.producao).reduce((a,v)=>a+v[0],0);

async function carregar(){
  const [dep, col] = await Promise.all([
    fetch("ingestao/dados/site.json").then(r=>r.json()),
    fetch("ingestao/dados/coleta.json").then(r=>r.json())]);
  DEPUTADOS = dep; COLETA = col;
  EM_EXERCICIO = new Set(dep.filter(d=>d.em_exercicio).map(d=>String(d.id)));
  document.getElementById("coleta-info").textContent =
    `Última coleta oficial: ${new Date(col.coletado_em).toLocaleDateString("pt-BR")}.`;
  rotear();
}

function cartaoDep(d){
  const selo = EM_EXERCICIO.has(String(d.id)) ? "" : '<span class="selo cinza">fora do mandato</span>';
  return `<a class="dep" href="#/deputado/${d.id}">
    <img src="${esc(d.foto)}" alt="" loading="lazy">
    <div><div class="nome">${esc(d.nome)}</div>
    <div class="meta">${esc(d.partido)} · ${esc(d.uf)} ${selo}</div>
    <div class="meta">CEAP na legislatura: ${fmtR$(d.ceap_total)}</div></div></a>`;
}

function telaLista(){
  evento("lista-deputados");
  const partidos=[...new Set(DEPUTADOS.map(d=>d.partido))].sort();
  const ufs=[...new Set(DEPUTADOS.map(d=>d.uf))].sort();
  const refCusto = refDe(custo2026), refCeap = refDe(d=>d.ceap_total);
  app.innerHTML = `
    <h1>Quanto custa um deputado federal?</h1>
    <p class="sub">Presença, faltas, produção e custo total dos ${DEPUTADOS.length}
    deputados da legislatura 57 — só dados oficiais da Câmara, comparados com a Casa.</p>
    <div class="kpis">
      <div class="kpi"><div class="rotulo">Custo mediano 2026</div>
        <div class="valor">${fmtR$(refCusto.mediana)}</div>
        <div class="detalhe">por deputado em exercício (CEAP + gabinete + salário)</div></div>
      <div class="kpi"><div class="rotulo">CEAP mediana na legislatura</div>
        <div class="valor">${fmtR$(refCeap.mediana)}</div>
        <div class="detalhe">cota parlamentar acumulada 2023–2026</div></div>
      <div class="kpi"><div class="rotulo">Deputados medidos</div>
        <div class="valor">${DEPUTADOS.length}</div>
        <div class="detalhe">${EM_EXERCICIO.size} em exercício hoje</div></div>
    </div>
    <div class="busca">
      <input id="q" type="search" placeholder="Buscar por nome…" aria-label="Buscar deputado">
      <select id="partido" aria-label="Partido"><option value="">Todos os partidos</option>
        ${partidos.map(p=>`<option>${esc(p)}</option>`).join("")}</select>
      <select id="uf" aria-label="UF"><option value="">Todas as UFs</option>
        ${ufs.map(u=>`<option>${esc(u)}</option>`).join("")}</select>
    </div>
    <div class="grade" id="grade"></div>`;
  const grade=document.getElementById("grade");
  const desenhar=()=>{
    const q=document.getElementById("q").value.toLowerCase();
    const p=document.getElementById("partido").value, u=document.getElementById("uf").value;
    const lista=DEPUTADOS.filter(d=>(!q||d.nome.toLowerCase().includes(q))
      &&(!p||d.partido===p)&&(!u||d.uf===u));
    grade.innerHTML=lista.map(cartaoDep).join("")||'<p class="nota">Nenhum deputado encontrado.</p>';
  };
  for (const id of ["q","partido","uf"])
    document.getElementById(id).addEventListener("input",()=>{evento("busca");desenhar();});
  desenhar();
}

function linhaBarra(rotulo, valor, ref, formato=fmtR$){
  if (valor==null) return `<div class="barra-linha"><span>${rotulo}</span>
    <span class="nota">não localizado na fonte oficial</span><span></span></div>`;
  const pct = Math.min(100, 100*valor/(ref.mediana*1.6||1));
  const acima = valor > ref.mediana;
  return `<div class="barra-linha"><span>${rotulo}</span>
    <div class="barra"><i class="${acima?"alerta":""}" style="width:${pct}%"></i></div>
    <span class="num">${formato(valor)}</span></div>
    <p class="nota" style="margin:0 0 8px">Mediana da Casa: ${formato(ref.mediana)} ·
    percentil ${ref.percentil(valor)} (gasta mais que ${ref.percentil(valor)}% dos deputados em exercício)</p>`;
}

function telaPerfil(id){
  evento("perfil-deputado");
  const d=DEPUTADOS.find(x=>String(x.id)===id);
  if(!d){ app.innerHTML="<p>Deputado não encontrado.</p>"; return; }
  const pres={presencas_dias:d.presenca[0],faltas_justificadas_dias:d.presenca[1],
              faltas_nao_justificadas_dias:d.presenca[2]};
  const refCusto=refDe(custo2026), refCeap=refDe(x=>x.ceap_total),
        refVerba=refDe(verba);
  const prod=Object.entries(d.producao);
  const merito=prod.reduce((a,[,v])=>a+v[0],0);
  const coautoria=prod.reduce((a,[,v])=>a+v[1],0);
  const situacoes=d.situacoes||{};
  const imovel=d.imovel_funcional?.faz_uso
    ? `<span class="selo">imóvel funcional desde ${esc(d.imovel_funcional.desde||"")}</span>` : "";
  const aux=d.auxilio_moradia ? "recebe auxílio-moradia" : "não recebe auxílio-moradia";
  app.innerHTML=`
    <div class="perfil-cabeca"><img src="${esc(d.foto)}" alt="">
      <div><h1>${esc(d.nome)}</h1>
      <p class="sub" style="margin:0">${esc(d.partido)} · ${esc(d.uf)} ·
      ${EM_EXERCICIO.has(id)?"em exercício":"fora do mandato"} ${imovel}</p></div></div>
    <div class="kpis">
      <div class="kpi"><div class="rotulo">Custo total 2026</div>
        <div class="valor">${fmtR$(custo2026(d))}</div>
        <div class="detalhe">CEAP + verba de gabinete + salário anual</div></div>
      <div class="kpi"><div class="rotulo">Presença em plenário 2026</div>
        <div class="valor">${pres.presencas_dias==null?"—":pres.presencas_dias+" dias"}</div>
        <div class="detalhe">${fmtN(pres.faltas_justificadas_dias)} faltas justificadas ·
        ${fmtN(pres.faltas_nao_justificadas_dias)} não justificadas</div></div>
      <div class="kpi"><div class="rotulo">Projetos de mérito</div>
        <div class="valor">${fmtN(merito)}</div>
        <div class="detalhe">autoria na legislatura · ${fmtN(coautoria)} em coautoria</div></div>
    </div>
    <div class="cartao"><h2 style="margin-top:0">Custo, parcela a parcela</h2>
      ${linhaBarra("Custo total 2026", custo2026(d), refCusto)}
      ${linhaBarra("CEAP na legislatura", d.ceap_total, refCeap)}
      ${linhaBarra("Verba de gabinete 2026", verba(d), refVerba)}
      <p class="nota">Salário mensal bruto: ${fmtR$(salario(d))} · ${aux}.
      A verba de gabinete oficial de 2026 cobre os meses publicados pela Câmara
      (pode estar parcial). Valores absolutos, sem normalizar por UF.</p></div>
    <div class="cartao"><h2 style="margin-top:0">Produção legislativa</h2>
      <table><tr><th>Ano</th><th class="num">Mérito (autoria)</th>
      <th class="num">Mérito (coautoria)</th></tr>
      ${prod.map(([ano,v])=>`<tr><td>${ano}</td><td class="num">${v[0]}</td>
        <td class="num">${v[1]}</td></tr>`).join("")}</table>
      ${Object.keys(situacoes).length?`<p class="nota">Situação atual dos projetos de mérito:
        ${Object.entries(situacoes).sort((a,b)=>b[1]-a[1]).slice(0,5)
          .map(([s,n])=>`${esc(s)} (${n})`).join(" · ")}</p>`:""}
    </div>
    <p class="nota">Fontes oficiais: <a href="${esc(d.fonte)}">cadastro na API da Câmara</a>
    ${d.pagina_fonte?`· <a href="${esc(d.pagina_fonte)}">página oficial do deputado</a>`:""}</p>`;
}

function telaRankings(){
  evento("rankings");
  const criterios={
    "Maior custo total 2026": custo2026,
    "Maior CEAP na legislatura": d=>d.ceap_total,
    "Mais faltas não justificadas (2026)": d=>d.presenca[2] ?? null,
    "Mais projetos de mérito": meritoTotal,
  };
  app.innerHTML=`<h1>Rankings</h1><p class="sub">Só deputados em exercício.</p>
    <div class="abas">${Object.keys(criterios).map((c,i)=>
      `<button data-c="${esc(c)}" class="${i===0?"ativa":""}">${esc(c)}</button>`).join("")}</div>
    <div id="tabela"></div>`;
  const desenhar=nome=>{
    const fn=criterios[nome];
    const linhas=DEPUTADOS.filter(d=>EM_EXERCICIO.has(String(d.id)))
      .map(d=>[d,fn(d)]).filter(([,v])=>v!=null)
      .sort((a,b)=>b[1]-a[1]).slice(0,50);
    document.getElementById("tabela").innerHTML=`<table>
      <tr><th>#</th><th>Deputado</th><th>Partido/UF</th><th class="num">Valor</th></tr>
      ${linhas.map(([d,v],i)=>`<tr><td>${i+1}</td>
        <td><a href="#/deputado/${d.id}">${esc(d.nome)}</a></td>
        <td>${esc(d.partido)}/${esc(d.uf)}</td>
        <td class="num">${nome.includes("custo")||nome.includes("CEAP")?fmtR$(v):fmtN(v)}</td></tr>`).join("")}
      </table>`;
  };
  document.querySelectorAll(".abas button").forEach(b=>b.onclick=()=>{
    document.querySelectorAll(".abas button").forEach(x=>x.classList.remove("ativa"));
    b.classList.add("ativa"); evento("ranking-troca"); desenhar(b.dataset.c);});
  desenhar(Object.keys(criterios)[0]);
}

function telaComparar(){
  evento("comparar");
  const opcoes=DEPUTADOS.map(d=>`<option value="${d.id}">${esc(d.nome)} (${esc(d.partido)}/${esc(d.uf)})</option>`).join("");
  app.innerHTML=`<h1>Comparar deputados</h1>
    <div class="busca"><select id="a">${opcoes}</select><select id="b">${opcoes}</select></div>
    <div id="resultado"></div>`;
  const desenhar=()=>{
    const ids=[document.getElementById("a").value,document.getElementById("b").value];
    const linhas=[
      ["Custo total 2026",d=>fmtR$(custo2026(d))],
      ["CEAP na legislatura",d=>fmtR$(d.ceap_total)],
      ["Verba de gabinete 2026",d=>fmtR$(verba(d))],
      ["Presença 2026 (dias)",d=>fmtN(d.presenca[0])],
      ["Faltas não justificadas",d=>fmtN(d.presenca[2])],
      ["Projetos de mérito (autoria)",d=>fmtN(meritoTotal(d))],
    ];
    document.getElementById("resultado").innerHTML=`<table>
      <tr><th>Métrica</th>${ids.map(id=>`<th class="num">${esc(DEPUTADOS.find(d=>String(d.id)===id).nome)}</th>`).join("")}</tr>
      ${linhas.map(([r,fn])=>`<tr><td>${r}</td>${ids.map(id=>`<td class="num">${fn(DEPUTADOS.find(x=>String(x.id)===id))}</td>`).join("")}</tr>`).join("")}
      </table>`;
  };
  document.getElementById("a").onchange=document.getElementById("b").onchange=desenhar;
  document.getElementById("b").selectedIndex=1; desenhar();
}

function telaMetodologia(){
  evento("metodologia");
  app.innerHTML=`<h1>Metodologia</h1>
  <div class="cartao">
    <p><strong>Regra de ouro:</strong> só dado de fonte oficial do governo
    brasileiro — API de Dados Abertos da Câmara, arquivos oficiais em lote
    (CEAP e proposições) e a página oficial de cada deputado. Nada é estimado:
    o que a fonte não publica aparece como “não localizado”.</p>
    <p><strong>Custo total</strong> é a soma em valor absoluto de CEAP, verba de
    gabinete e salário, com cada parcela visível. Não normalizamos por UF nem
    justificamos o gasto: mostramos quanto custa. Imóvel funcional entra como
    selo, sem valor estimado.</p>
    <p><strong>Presença</strong> é só de plenário, em dias, separando faltas
    justificadas e não justificadas. <strong>Produção</strong> conta no número
    principal só proposições de mérito (PL, PLP, PEC etc.), separando autoria
    de coautoria.</p>
    <p><strong>Referência da Casa</strong> (mediana e percentil) é calculada
    sobre os deputados em exercício. Perfis existem para todos que exerceram
    mandato na legislatura.</p>
    <p>A coleta roda todo dia e guarda o snapshot bruto oficial com data e
    hash para auditoria. Última coleta: ${esc(COLETA.coletado_em||"")}.</p>
  </div>`;
}

function rotear(){
  const rota=location.hash.replace(/^#/,"")||"/";
  if (rota==="/") telaLista();
  else if (rota.startsWith("/deputado/")) telaPerfil(rota.split("/")[2]);
  else if (rota==="/rankings") telaRankings();
  else if (rota==="/comparar") telaComparar();
  else if (rota==="/metodologia") telaMetodologia();
  else telaLista();
  window.scrollTo(0,0);
}
window.addEventListener("hashchange",rotear);
carregar().catch(()=>{ app.innerHTML="<p>Não foi possível carregar os dados oficiais agora.</p>"; });
