"use strict";
/* Mandato Medido — lê os JSONs oficiais commitados pela coleta diária.
   Referência da Casa: deputados em exercício (com e-mail oficial no
   cadastro). Perfis: todos que exerceram mandato na legislatura. */
const app = document.getElementById("app");
let DEPUTADOS = [], COLETA = {}, EM_EXERCICIO = new Set();

const fmtR$ = v => v == null ? "não localizado"
  : v.toLocaleString("pt-BR", {style:"currency", currency:"BRL", maximumFractionDigits:0});
const fmtN = v => v == null ? "não localizado" : v.toLocaleString("pt-BR");
const fmtMi = v => (v/1e6).toLocaleString("pt-BR",{minimumFractionDigits:2,maximumFractionDigits:2})+" mi";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
function evento(nome){ if (window.umami) umami.track(nome); }

function mediana(xs){ const s=[...xs].sort((a,b)=>a-b); const m=s.length>>1;
  return s.length%2 ? s[m] : (s[m-1]+s[m])/2; }
function referencia(valores){ // valores: Map id->numero (só em exercício)
  const xs=[...valores.values()].filter(v=>v!=null);
  return {tipico: mediana(xs), total: xs.length,
          maisQue: v => v==null?null:xs.filter(x=>x<v).length,   // quantos gastam menos
          posicao: v => v==null?null:xs.filter(x=>x>v).length+1}; // 1 = o que mais gasta
}
const normalizar=t=>(t||'').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'');
const deCada10 = (ref,v) => Math.min(9, Math.round(10*ref.maisQue(v)/ref.total));
const verba = d => (d.verba_gabinete>0 ? d.verba_gabinete : null);
const salario = d => d.salario ?? null;
const auxilioValor = d => (d.auxilio_moradia_valor>0 ? d.auxilio_moradia_valor : null);
function custo2026(d){ const v=verba(d), s=salario(d), a=auxilioValor(d);
  return (v==null||s==null) ? null : d.ceap_2026+v+s*12+(a?a*12:0); }
const diasPlenario = d => (d.presenca||[]).reduce((a,v)=>a+(v||0),0);
const periodoCheio2026 = d => diasPlenario(d)>=90;
function refDe(fn){ const map=new Map();
  for (const d of DEPUTADOS) if (d.em_exercicio) { const v=fn(d); if(v!=null) map.set(d.id,v); }
  return referencia(map); }
const meritoTotal = d => Object.values(d.producao).reduce((a,v)=>a+v[0],0);
const emExercicio = d => EM_EXERCICIO.has(String(d.id));
const dataBR = iso => new Date(iso).toLocaleDateString("pt-BR",{timeZone:"America/Sao_Paulo"});

async function carregar(){
  const dep = await fetch("ingestao/dados/site.json")
    .then(r=>{ if(!r.ok) throw new Error(r.status); return r.json(); });
  DEPUTADOS = dep;
  EM_EXERCICIO = new Set(dep.filter(d=>d.em_exercicio).map(d=>String(d.id)));
  try{
    const col = await fetch("ingestao/dados/coleta.json")
      .then(r=>{ if(!r.ok) throw new Error(r.status); return r.json(); });
    COLETA = col;
    if(col.coletado_em) document.getElementById("coleta-info").textContent =
      `Última coleta oficial: ${dataBR(col.coletado_em)}.`;
  }catch(e){ /* sem a data da coleta o site continua de pé */ }
  rotear();
}

/* ---------- peças visuais reaproveitadas ---------- */
// Barra horizontal com a marca vertical do deputado típico.
const trilho=(v,max,tip)=>`<div class="trilho" aria-hidden="true"><i style="width:${Math.max(0,Math.min(100,100*v/max))}%"></i>${
  tip!=null?`<b style="left:${Math.min(100,100*tip/max)}%"></b>`:""}</div>`;
// "R$ 73.654 acima do típico (R$ 2.063.444)"
const difTipico=(v,tip,fmt=fmtR$,comTipico=true)=>{const acima=v>tip;
  return `<em class="${acima?"acima-t":"abaixo-t"}">${fmt(Math.abs(v-tip))} ${acima?"acima":"abaixo"}</em> do típico${comTipico?` (${fmt(tip)})`:""}`;};
const foto=d=>`<img src="${esc(d.foto)}" alt="" loading="lazy">`;
const LUPA=`<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>`;

const GLOSSARIO=`<details class="glossario"><summary>O que quer dizer cada palavra?</summary>
  <dl>
    <dt>Cota parlamentar (CEAP)</dt><dd>Dinheiro que a Câmara reembolsa pro deputado
      gastar com passagem, combustível, escritório, divulgação etc. Não inclui salário.</dd>
    <dt>Equipe do gabinete</dt><dd>Salário dos assessores que o deputado contrata.</dd>
    <dt>Deputado típico</dt><dd>O do meio da lista: metade gasta menos que ele, metade
      gasta mais. Serve de régua pra saber se um número é alto ou baixo.</dd>
    <dt>Fundo eleitoral</dt><dd>Dinheiro público que o partido repassa pra campanha.</dd>
    <dt>Em exercício</dt><dd>Quem está no cargo hoje. Suplente que já saiu e quem
      renunciou aparecem como “fora do mandato”.</dd>
  </dl></details>`;

const NOMES_UF={AC:"Acre",AL:"Alagoas",AP:"Amapá",AM:"Amazonas",BA:"Bahia",CE:"Ceará",
DF:"Distrito Federal",ES:"Espírito Santo",GO:"Goiás",MA:"Maranhão",MT:"Mato Grosso",
MS:"Mato Grosso do Sul",MG:"Minas Gerais",PA:"Pará",PB:"Paraíba",PR:"Paraná",
PE:"Pernambuco",PI:"Piauí",RJ:"Rio de Janeiro",RN:"Rio Grande do Norte",
RS:"Rio Grande do Sul",RO:"Rondônia",RR:"Roraima",SC:"Santa Catarina",SP:"São Paulo",
SE:"Sergipe",TO:"Tocantins"};
const opcoesUF=(sel,rotuloVazio)=>`<option value="">${rotuloVazio}</option>`+Object.keys(NOMES_UF)
  .sort((a,b)=>NOMES_UF[a].localeCompare(NOMES_UF[b])).map(u=>`<option value="${u}" ${u===sel?"selected":""}>${NOMES_UF[u]}</option>`).join("");

/* ---------- mapa ---------- */
// posição aproximada da sigla dentro de cada estado (viewBox 760x757)
const SIGLA_XY={"RO": [210, 310], "AC": [64, 284], "AM": [185, 165], "RR": [236, 59], "PA": [421, 149], "AP": [423, 72], "TO": [504, 287], "MA": [557, 194], "PI": [604, 240], "CE": [667, 207], "RN": [720, 220], "PB": [718, 240], "PE": [699, 263], "AL": [724, 285], "SE": [708, 306], "BA": [624, 345], "MG": [558, 469], "ES": [641, 483], "RJ": [598, 535], "SP": [498, 535], "PR": [438, 580], "SC": [448, 631], "RS": [408, 683], "MS": [372, 496], "MT": [350, 360], "GO": [481, 411], "DF": [507, 410]};
async function garantirMapa(){
  if(window.MAPA_BRASIL) return;
  await new Promise((ok,erro)=>{ const sc=document.createElement("script");
    sc.src="assets/mapa.js"; sc.onload=ok; sc.onerror=erro; document.head.appendChild(sc); });
}
// Mediana da medida entre os deputados em exercício de cada estado.
function valoresPorUF(fn){
  const porUF={};
  for(const d of DEPUTADOS){ if(!d.em_exercicio) continue;
    const v=fn(d); if(v==null) continue; (porUF[d.uf]=porUF[d.uf]||[]).push(v); }
  return Object.fromEntries(Object.entries(porUF).map(([uf,xs])=>[uf,{valor:mediana(xs),n:xs.length}]));
}
// Cinco faixas com o mesmo número de estados em cada uma (0 = menores).
function faixas(valores){
  const ord=Object.entries(valores).sort((a,b)=>a[1].valor-b[1].valor).map(([uf])=>uf);
  return uf=>{const i=ord.indexOf(uf); return i<0?null:Math.min(4,Math.floor(5*i/ord.length));};
}
function svgMapa(valores,{mini=false,ufAtual=null,fmt=fmtR$}={}){
  const q=faixas(valores);
  return `<svg class="mapa-svg${mini?" mini":""}" viewBox="0 0 ${MAPA_BRASIL.largura} ${MAPA_BRASIL.altura}"
    ${mini?'aria-hidden="true"':'role="group" aria-label="Mapa do Brasil: escolha um estado"'}>
    ${Object.entries(MAPA_BRASIL.caminhos).map(([uf,d])=>{const v=valores[uf];
      if(!v) return `<path d="${d}" class="sem"${mini?"":` data-uf="${uf}" tabindex="0" role="button" aria-label="${NOMES_UF[uf]}: sem dados"`}><title>${NOMES_UF[uf]}: sem dados</title></path>`;
      if(mini) return `<path d="${d}" class="q${q(uf)}"></path>`;
      const rot=`${NOMES_UF[uf]}: ${fmt(v.valor)}`;
      return `<path d="${d}" class="q${q(uf)}${uf===ufAtual?" selecionado":""}" data-uf="${uf}" tabindex="0" role="button"
        aria-label="${rot}" aria-pressed="${uf===ufAtual}"><title>${rot}</title></path>`;}).join("")}
    ${mini?"":Object.entries(SIGLA_XY).map(([uf,[x,y]])=>`<text x="${x}" y="${y}" class="t${valores[uf]?q(uf):"s"}">${uf}</text>`).join("")}
  </svg>`;
}

/* ---------- início ---------- */
async function telaInicio(){
  evento("inicio");
  const emEx=DEPUTADOS.filter(emExercicio);
  const refCusto=refDe(custo2026);
  const porUF={}; for(const d of emEx) porUF[d.uf]=(porUF[d.uf]||0)+1;
  const [ufMaior,nMaior]=Object.entries(porUF).sort((a,b)=>b[1]-a[1])[0]||["",0];
  const top=emEx.filter(d=>custo2026(d)!=null).sort((a,b)=>custo2026(b)-custo2026(a)).slice(0,3);
  // Dupla de exemplo sorteada a cada visita: nenhum deputado fica "em destaque".
  const sorteio=[...emEx].sort(()=>Math.random()-.5).slice(0,2);
  app.innerHTML=`
    <section class="hero">
      <p class="selo-dado"><i></i>Dados oficiais da Câmara, do TSE e das assembleias${COLETA.coletado_em?` · última coleta em ${dataBR(COLETA.coletado_em)}`:""}</p>
      <h1 tabindex="-1">Quanto custa e como trabalha quem te representa</h1>
      <p class="lead">Custo, presença e projetos de deputados federais e estaduais, sempre comparados com o deputado típico. Só número oficial.</p>
      <form class="busca-hero" role="search" id="form-inicio">
        ${LUPA}
        <input type="search" id="q-inicio" autocomplete="off" aria-label="Buscar deputado federal ou estadual"
          aria-controls="sugestoes" placeholder="${innerWidth<480?"Buscar pelo nome":"Buscar deputado federal ou estadual"}">
        <select id="uf-inicio" aria-label="Ver os deputados federais do seu estado">${opcoesUF("","Seu estado")}</select>
      </form>
      <div class="sugestoes" id="sugestoes" aria-live="polite"></div>
    </section>
    <div class="numeros">
      <div><b class="num">${fmtR$(refCusto.tipico)}</b><span>custo típico de um deputado federal em 2026</span></div>
      <div><b class="num">${EM_EXERCICIO.size}</b><span>deputados federais em exercício</span></div>
      <div><b class="num" id="n-assembleias">—</b><span>assembleias estaduais acompanhadas</span></div>
    </div>
    <section class="entradas" aria-label="Por onde começar">
      <a class="entrada" href="#/federais">
        <span class="rotulo">Câmara dos Deputados</span>
        <h2>Deputados federais</h2>
        <p>Os ${EM_EXERCICIO.size} deputados de Brasília: quanto custam, quanto faltam e o que apresentam. Filtre pelo seu estado.</p>
        <ul class="fatos"><li><b class="num">${fmtMi(refCusto.tipico)}</b>custo típico em 2026</li>
          <li><b class="num">${nMaior}</b>deputados de ${ufMaior}, o maior estado</li></ul>
        <span class="ir">Ver deputados federais →</span>
      </a>
      <a class="entrada" href="#/estadual">
        <span class="rotulo">Assembleias legislativas</span>
        <h2>Deputados estaduais</h2>
        <p>A verba que cada assembleia paga aos seus deputados, estado a estado, com a fonte de cada número.</p>
        <ul class="fatos" id="fatos-estaduais"><li>Carregando…</li></ul>
        <span class="ir">Ver deputados estaduais →</span>
      </a>
    </section>
    <section class="secao" aria-labelledby="t-comp">
      <div class="secao-cab"><div><h2 id="t-comp">Comparativos</h2><p>Os deputados federais lado a lado, por estado e por medida.</p></div>
        <a href="#/rankings">Ver todos os comparativos →</a></div>
      <div class="cards">
        <a class="card" href="#/rankings">
          <div><h3>Rankings</h3><p>Quem mais custa em 2026</p></div>
          <ol class="mini-rank">${top.map((d,i)=>`<li><span><em>${i+1}º</em>${esc(d.nome)} · ${d.uf}</span><b class="num">${fmtMi(custo2026(d))}</b></li>`).join("")}</ol>
          <span class="ir">Ver rankings →</span>
        </a>
        <a class="card" href="#/mapa">
          <div><h3>Mapa por estado</h3><p>Custo típico dos deputados de cada estado</p></div>
          <div id="mini-mapa"></div>
          <span class="ir">Abrir o mapa →</span>
        </a>
        <a class="card" href="#/comparar">
          <div><h3>Lado a lado</h3><p>Escolha dois deputados e compare custo, presença e projetos.</p></div>
          <div class="duelo">${sorteio.map(foto).join("<span>×</span>")}</div>
          <span class="ir">Comparar dois deputados →</span>
        </a>
      </div>
    </section>
    <section class="secao" aria-labelledby="t-metodo">
      <div class="secao-cab"><div><h2 id="t-metodo">Como medimos</h2><p>Três regras valem para todo número do site.</p></div>
        <a href="#/metodologia">Ler a metodologia →</a></div>
      <div class="regras">
        <div><h3>Só fonte oficial</h3><p>Câmara dos Deputados, TSE e os portais das assembleias. Se a fonte não publica, aparece “não localizado”, nunca um chute.</p></div>
        <div><h3>Comparação com o típico</h3><p>O deputado típico fica no meio: metade gasta menos que ele, metade gasta mais. Um valor muito alto não distorce a régua.</p></div>
        <div><h3>Data sempre visível</h3><p>As páginas mostram quando os dados foram coletados pela última vez.</p></div>
      </div>
    </section>`;

  const q=document.getElementById("q-inicio"), caixa=document.getElementById("sugestoes");
  const buscar=()=>{
    const t=normalizar(q.value.trim());
    if(t.length<2){ caixa.innerHTML=""; return; }
    const fed=DEPUTADOS.filter(d=>normalizar(d.nome).includes(t))
      .sort((a,b)=>(emExercicio(b)-emExercicio(a))||a.nome.localeCompare(b.nome)).slice(0,6)
      .map(d=>`<a href="#/deputado/${d.id}"><b>${esc(d.nome)}</b><span>Deputado federal · ${esc(d.partido)} · ${d.uf}${emExercicio(d)?"":" · fora do mandato"}</span></a>`);
    const est=ESTADUAL?Object.values(ESTADUAL).flatMap(e=>e.deputados.filter(d=>normalizar(d.nome).includes(t)).map(d=>[e.uf,d]))
      .slice(0,4).map(([uf,d])=>`<a href="#/estadual/${uf}/${d.id}"><b>${esc(d.nome)}</b><span>Deputado estadual · ${d.partido?esc(d.partido)+" · ":""}${uf}</span></a>`):[];
    caixa.innerHTML=[...fed,...est].join("")||`<p>Ninguém com esse nome. Tente só parte do nome, como “Silva”.</p>`;
  };
  q.addEventListener("input",()=>{evento("busca-inicio");buscar();});
  document.getElementById("form-inicio").onsubmit=ev=>{ev.preventDefault();
    const primeiro=caixa.querySelector("a"); if(primeiro) location.hash=primeiro.getAttribute("href");};
  document.getElementById("uf-inicio").onchange=ev=>{ if(ev.target.value){ evento("busca-estado");
    location.hash=`#/federais?uf=${ev.target.value}`; } };

  carregarEstadual().then(dados=>{
    const ligados=Object.keys(dados), sem=Object.keys(NOMES_UF).filter(u=>!dados[u]).sort();
    const n=document.getElementById("n-assembleias"); if(!n) return;
    n.textContent=`${ligados.length} de 27`;
    document.getElementById("fatos-estaduais").innerHTML=`<li><b class="num">${ligados.length}</b>assembleias com dados</li>`
      +(sem.length?`<li>${sem.map(u=>NOMES_UF[u]).join(" e ")} ainda sem dados</li>`:"");
    if(q.value) buscar();
  });
  garantirMapa().then(()=>{const m=document.getElementById("mini-mapa");
    if(m) m.innerHTML=svgMapa(valoresPorUF(custo2026),{mini:true});}).catch(()=>{});
}

/* ---------- deputados federais ---------- */
function telaLista(params){
  evento("lista-deputados");
  const partidos=[...new Set(DEPUTADOS.map(d=>d.partido))].sort();
  const refCusto=refDe(custo2026);
  const maxCusto=Math.max(...DEPUTADOS.filter(emExercicio).map(custo2026).filter(v=>v!=null));
  app.innerHTML=`
    <div class="pagina-cab">
      <h1 tabindex="-1">Deputados federais</h1>
      <p>Os ${EM_EXERCICIO.size} deputados em exercício na Câmara: quanto cada um custa, quantas vezes faltou e quantos projetos apresentou. Clique num nome pra ver o perfil.</p>
    </div>
    <form class="filtros" role="search" onsubmit="return false">
      <label class="campo"><span>Nome</span><input id="q" type="search" placeholder="Buscar pelo nome" value="${esc(params.get("q")||"")}"></label>
      <label class="campo"><span>Estado</span><select id="uf">${opcoesUF(params.get("uf")||"","Todos")}</select></label>
      <label class="campo"><span>Partido</span><select id="partido"><option value="">Todos</option>
        ${partidos.map(p=>`<option>${esc(p)}</option>`).join("")}</select></label>
      <label class="check"><input type="checkbox" id="ex"> Incluir quem já saiu do mandato</label>
    </form>
    ${GLOSSARIO}
    <div class="lista-cab">
      <div><h2 id="titulo-lista"></h2><p id="contagem" role="status"></p></div>
      <label>Ordenar por <select id="ordem" class="select">
        <option value="custo-desc">Maior custo</option><option value="custo-asc">Menor custo</option>
        <option value="presenca">Mais presença</option><option value="projetos">Mais projetos</option>
        <option value="nome">Nome</option></select></label>
    </div>
    <div id="resultado"></div>`;
  const $=id=>document.getElementById(id);
  let limite=60;
  const pctPresenca=d=>{const t=diasPlenario(d);return t?(d.presenca[0]||0)/t:-1;};
  const ordens={
    "custo-desc":(a,b)=>(custo2026(b)??-1)-(custo2026(a)??-1),
    "custo-asc":(a,b)=>(custo2026(a)??Infinity)-(custo2026(b)??Infinity),
    "presenca":(a,b)=>pctPresenca(b)-pctPresenca(a),
    "projetos":(a,b)=>meritoTotal(b)-meritoTotal(a),
    "nome":(a,b)=>a.nome.localeCompare(b.nome),
  };
  const linha=d=>{
    const c=custo2026(d), ex=emExercicio(d), tot=diasPlenario(d), comparar=ex&&c!=null;
    const acima=comparar&&c>refCusto.tipico, cls=acima?"acima-t":"abaixo-t", dif=comparar?Math.abs(c-refCusto.tipico):0;
    return `<tr class="linha-dep">
      <td><div class="quem">${foto(d)}<div><a href="#/deputado/${d.id}">${esc(d.nome)}</a>
        <small>${esc(d.partido)} · ${esc(d.uf)}${ex?"":` · <span class="tag cinza">fora do mandato</span>`}</small></div></div></td>
      <td class="dir"><b>${fmtR$(c)}</b>${comparar?`<span class="dif-mob ${cls}">${fmtR$(dif)} ${acima?"acima":"abaixo"} do típico</span>`:""}</td>
      <td class="col-opc">${comparar?`<div class="vs">${trilho(c,maxCusto,refCusto.tipico)}<small class="${cls}">${fmtR$(dif)} ${acima?"acima":"abaixo"} do típico</small></div>`
        :`<span class="nota" style="margin:0">${ex?"sem comparação":"fora do mandato: sem comparação"}</span>`}</td>
      <td class="dir col-opc">${tot?`${d.presenca[0]} de ${tot}`:"—"}</td>
      <td class="dir col-opc">${fmtN(meritoTotal(d))}</td></tr>`;
  };
  const desenhar=()=>{
    const q=normalizar($("q").value), p=$("partido").value, u=$("uf").value, ex=$("ex").checked;
    const lista=DEPUTADOS.filter(d=>(!q||normalizar(d.nome).includes(q))
      &&(!p||d.partido===p)&&(!u||d.uf===u)&&(ex||emExercicio(d))).sort(ordens[$("ordem").value]);
    $("titulo-lista").textContent=u?`Deputados de ${NOMES_UF[u]}`:"Todos os deputados federais";
    const filtros=[q&&`“${$("q").value}”`,p].filter(Boolean);
    $("contagem").textContent = lista.length
      ? `${lista.length} deputado${lista.length>1?"s":""}${ex?" (contando quem já saiu)":" em exercício"}${filtros.length?` · ${filtros.join(" · ")}`:""} · a marca na barra é o deputado típico`
      : "Nenhum deputado encontrado.";
    if(!lista.length){
      $("resultado").innerHTML=`<div class="vazio"><p>Nenhum deputado com esses filtros${ex?"":" em exercício"}.</p>
        <p class="nota">Dica: busque só parte do nome (ex.: “Silva”)${ex?"":" ou marque “incluir quem já saiu”"}.</p>
        <button type="button" class="btn" id="limpar">Limpar filtros</button></div>`;
      $("limpar").onclick=()=>{$("q").value="";$("partido").value="";$("uf").value="";desenhar();$("q").focus();};
      return;
    }
    $("resultado").innerHTML=`<table class="tab">
      <thead><tr><th>Deputado</th><th class="dir">Custo em 2026</th><th class="col-opc">Comparado ao típico (${fmtR$(refCusto.tipico)})</th>
        <th class="dir col-opc">Presença no plenário</th><th class="dir col-opc">Projetos</th></tr></thead>
      <tbody>${lista.slice(0,limite).map(linha).join("")}</tbody></table>`
      +(lista.length>limite?`<div class="mais-wrap"><button type="button" class="btn" id="mais">
        Mostrar mais (${Math.min(60,lista.length-limite)} de ${lista.length-limite} restantes)</button></div>`:"");
    if($("mais")) $("mais").onclick=()=>{limite+=60;desenhar();};
  };
  for (const id of ["q","partido","uf","ex","ordem"])
    $(id).addEventListener("input",()=>{evento(id==="ordem"?"lista-ordem":"busca");limite=60;desenhar();});
  desenhar();
}

/* ---------- perfil federal ---------- */
function linhaComparativa(titulo, valor, ref, verbo="Gasta"){
  if (valor==null) return `<div class="comp"><span>${titulo}</span><span class="nota" style="grid-column:2/-1;margin:0">não localizado na fonte oficial</span></div>`;
  const teto=Math.max(valor, ref.tipico)*1.08;
  return `<div class="comp"><span>${titulo}</span>${trilho(valor,teto,ref.tipico)}<b>${fmtR$(valor)}</b>
    <span class="dif">${difTipico(valor,ref.tipico)}. ${verbo} mais que <b>${deCada10(ref,valor)} de cada 10</b> —
      é o ${Math.min(ref.posicao(valor),ref.total)}º entre os ${ref.total} em exercício com esse dado.</span></div>`;
}

function barraPresenca(titulo, valores, unidade){
  const [pres, just, naoJust] = valores||[];
  const total=(pres||0)+(just||0)+(naoJust||0);
  if(!total) return "";
  return `<div class="pres-titulo"><b>${titulo}</b><span class="num">${pres} de ${total} ${unidade} com presença</span></div>
    <div class="empilha" role="img" aria-label="${pres} presenças, ${just} faltas com justificativa, ${naoJust} faltas sem justificativa">
      ${pres?`<i style="flex:${pres};background:var(--abaixo)"></i>`:""}${just?`<i style="flex:${just};background:var(--barra)"></i>`:""}${naoJust?`<i style="flex:${naoJust};background:var(--acima)"></i>`:""}</div>
    <div class="legenda">
      <span><i style="background:var(--abaixo)"></i>Presente <b>${pres}</b></span>
      <span><i style="background:var(--barra)"></i>Falta com justificativa <b>${just}</b></span>
      <span><i style="background:var(--acima)"></i>Falta sem justificativa <b>${naoJust}</b></span>
    </div>`;
}

function telaPerfil(id){
  evento("perfil-deputado");
  const d=DEPUTADOS.find(x=>String(x.id)===id);
  if(!d){ app.innerHTML=`<div class="pagina-cab"><h1 tabindex="-1">Deputado não encontrado</h1>
    <p>Esse endereço não corresponde a nenhum deputado. <a href="#/federais">Ver a lista de deputados federais</a>.</p></div>`; return; }
  const [presencas, just, naoJust] = d.presenca;
  const refCusto=refDe(custo2026), refCeap=refDe(x=>x.ceap_total), refVerba=refDe(verba),
        refFundo=refDe(x=>x.fundo_eleitoral ?? null), refFundo26=refDe(x=>x.fundo_eleitoral_2026 ?? null);
  const prod=Object.entries(d.producao).sort();
  const merito=prod.reduce((a,[,v])=>a+v[0],0);
  const coautoria=prod.reduce((a,[,v])=>a+v[1],0);
  const situacoes=d.situacoes||{};
  const custo=custo2026(d), ex=emExercicio(d);
  const auxV=auxilioValor(d);
  const aux=auxV?`auxílio-moradia de ${fmtR$(auxV)} por mês (entra no custo)`
    :d.auxilio_moradia?"recebe auxílio-moradia (valor não localizado — fora do custo)"
    :"não recebe auxílio-moradia";
  const totalDias=(presencas||0)+(just||0)+(naoJust||0);
  const maiorAno=Math.max(1,...prod.map(([,v])=>v[0]));
  const partes=custo==null?[]:[
    ["Equipe do gabinete",verba(d),"var(--acento)"],
    [`Salário (12 × ${fmtR$(salario(d))})`,salario(d)*12,"var(--valor)"],
    ["Cota parlamentar em 2026",d.ceap_2026,"var(--barra)"],
    ...(auxV?[[`Auxílio-moradia (12 × ${fmtR$(auxV)})`,auxV*12,"var(--serie2)"]]:[]),
  ];
  app.innerHTML=`
    <a class="voltar" href="#/federais?uf=${esc(d.uf)}">← Deputados de ${esc(NOMES_UF[d.uf]||d.uf)}</a>
    <div class="perfil-cab">
      <div class="quem"><img src="${esc(d.foto)}" alt="">
        <div><h1 tabindex="-1">${esc(d.nome)}</h1>
          <div class="tags">${esc(d.partido)} · ${esc(NOMES_UF[d.uf]||d.uf)}
            <span class="tag${ex?"":" cinza"}">${ex?"Em exercício":"Fora do mandato"}</span>
            ${d.imovel_funcional?.faz_uso?`<span class="tag">Mora em imóvel da Câmara${d.imovel_funcional.desde?` desde ${esc(d.imovel_funcional.desde)}`:""}</span>`:""}</div></div></div>
      <div class="acoes">
        <button type="button" class="btn" id="compartilhar">Compartilhar</button>
        <a class="btn pri" href="#/comparar/${d.id}">Comparar com outro</a>
      </div>
    </div>
    <nav class="secoes" aria-label="Seções do perfil">
      <a href="#sec-custo" aria-current="true">Custo</a><a href="#sec-presenca">Presença</a>
      <a href="#sec-projetos">Projetos</a><a href="#sec-campanha">Campanha</a>
    </nav>
    <div class="stats">
      <div><span>Custo em 2026</span><b class="num">${fmtR$(custo)}</b>
        ${custo!=null&&ex?`<small class="${custo>refCusto.tipico?"acima-t":"abaixo-t"}">${custo>refCusto.tipico?"Acima":"Abaixo"} do típico · gasta mais que ${deCada10(refCusto,custo)} de cada 10</small>`
          :`<small class="nota" style="margin:0">cota + gabinete + salário${auxV?" + auxílio-moradia":""} do ano</small>`}</div>
      <div><span>Presença no plenário em 2026</span><b class="num">${presencas==null?"—":`${presencas} <small>de ${totalDias} dias</small>`}</b>
        ${naoJust!=null?`<small class="${naoJust?"acima-t":"abaixo-t"}">${naoJust===0?"Nenhuma falta sem justificativa":`${naoJust} falta${naoJust>1?"s":""} sem justificativa`}</small>`:""}</div>
      <div><span>Projetos apresentados</span><b class="num">${fmtN(merito)}</b>
        <small style="color:var(--mudo)">projetos de lei, PEC… no mandato, mais ${fmtN(coautoria)} assinados com outros</small></div>
    </div>
    ${GLOSSARIO}

    <section class="bloco" id="sec-custo"><h2>Custo em 2026</h2>
      <p class="explica">Tudo o que o mandato custou no ano, somando as partes. A comparação é com o deputado típico: metade gasta menos que ele, metade gasta mais.</p>
      ${partes.length?`<div class="empilha" role="img" aria-label="${partes.map(([r,v])=>`${r}: ${fmtR$(v)}`).join(", ")}">
        ${partes.map(([,v,c])=>`<i style="flex:${Math.max(0,v)};background:${c}"></i>`).join("")}</div>
      <div class="legenda">${partes.map(([r,v,c])=>`<span><i style="background:${c}"></i>${r} <b class="num">${fmtR$(v)}</b></span>`).join("")}</div>`:""}
      <h3>Comparado ao deputado típico</h3>
      <p class="nota" style="margin:0 0 8px">A marca vertical em cada barra é o deputado típico.</p>
      ${linhaComparativa("Custo total em 2026", custo, refCusto)}
      ${linhaComparativa("Cota no mandato inteiro (2023–2026)", d.ceap_total, refCeap)}
      ${linhaComparativa("Equipe do gabinete em 2026", verba(d), refVerba)}
      <p class="nota">Salário: ${fmtR$(salario(d))} por mês (×12 no custo, sem 13º nem descontos) · ${aux}.
      O gasto com a equipe cobre ${d.verba_gabinete_meses?`os ${d.verba_gabinete_meses} meses`:"os meses"} que a Câmara já publicou em 2026 (pode estar parcial).
      Mostramos o valor cheio, sem desconto por estado: quem gasta mais, aparece gastando mais.</p>
    </section>

    <section class="bloco" id="sec-presenca"><h2>Presença em 2026: plenário e comissões</h2>
      <p class="explica">Atenção ao truque: no plenário, a Câmara só conta os dias
      com votação${totalDias>=90?` — em 2026 foram ${totalDias} dias no ano inteiro`
        :` — para este deputado foram ${totalDias} dias no período dele em 2026 (entrou ou saiu no meio do ano)`},
      e basta registrar presença naquele dia. Nas comissões é onde o trabalho de
      verdade acontece toda semana, então olhe os dois juntos.</p>
      ${barraPresenca("Plenário · dias de votação", d.presenca, "dias")}
      ${barraPresenca("Comissões · reuniões", d.comissoes, "reuniões")}
      ${!(d.comissoes||[]).some(v=>v>0)?'<p class="nota">Sem reuniões de comissão registradas para este deputado (não é membro de comissão ou a Câmara não publicou).</p>':""}
    </section>

    <section class="bloco" id="sec-projetos"><h2>Projetos por ano</h2>
      <p class="explica">Só projetos de verdade (lei, PEC…), sem contar requerimento e homenagem.</p>
      <div class="anos">${[2023,2024,2025,2026].map(ano=>{const v=d.producao[ano]||[0,0];return `
        <div class="ano"><b class="num">${v[0]}</b><i style="height:${Math.max(2,78*v[0]/maiorAno)}%"></i><span>${ano}</span></div>`;}).join("")}</div>
      ${Object.keys(situacoes).length?`<p class="nota">Onde estão hoje os projetos
        que ele apresentou ou assinou junto:
        ${Object.entries(situacoes).sort((a,b)=>b[1]-a[1]).slice(0,5)
          .map(([s,n])=>`${esc(s)} (${n})`).join(" · ")}</p>`:""}
      ${d.outras_producao?`<p class="nota">Fora do número principal (requerimento,
        homenagem etc.): ${Object.entries(d.outras_producao).sort((a,b)=>b[1]-a[1])
          .map(([t,n])=>SIGLAS[t]?`<abbr title="${SIGLAS[t]}">${esc(t)}</abbr> (${SIGLAS[t].toLowerCase()}) ${n}`:`${esc(t)} ${n}`).join(" · ")}.</p>`:""}
    </section>

    <section class="bloco" id="sec-campanha"><h2>Dinheiro da campanha</h2>
      <p class="explica">Quanto recebeu do fundo eleitoral (dinheiro público que
      o partido repassa pra campanha), segundo a prestação de contas oficial no TSE.</p>
      ${linhaComparativa("Fundo eleitoral em 2022", d.fundo_eleitoral ?? null, refFundo, "Recebeu")}
      ${d.total_campanha!=null?`<p class="nota">A campanha inteira arrecadou
        ${fmtR$(d.total_campanha)}${d.fundo_eleitoral!=null&&d.total_campanha>0
          ? ` — o fundo eleitoral foi ${Math.round(100*d.fundo_eleitoral/d.total_campanha)}% disso` : ""}.
        ${d.fundo_partidario>0?`Do fundo partidário (outro dinheiro público) foram ${fmtR$(d.fundo_partidario)}. `:""}
        Fonte: TSE, prestação de contas eleitorais 2022.</p>`:""}
      ${d.fundo_eleitoral_2026!=null?`
      <h3>E na campanha de 2026</h3>
      ${linhaComparativa("Fundo eleitoral em 2026", d.fundo_eleitoral_2026, refFundo26, "Recebeu")}
      <p class="nota">A campanha de 2026 arrecadou ${fmtR$(d.total_campanha_2026)}.
        Fonte: TSE, prestação de contas eleitorais 2026.</p>`
      :`<p class="nota">Sem campanha de 2026 localizada para este deputado
        (não concorreu a deputado federal ou não casamos o nome no TSE).</p>`}
    </section>
    <p class="nota">Confira na fonte: <a href="${esc(d.fonte)}">cadastro oficial na Câmara</a>
    ${d.pagina_fonte?`· <a href="${esc(d.pagina_fonte)}">página oficial do deputado</a>`:""}</p>`;
  // Seções: rolar sem trocar o hash (o hash é a rota do site) e marcar a seção visível.
  const links=[...document.querySelectorAll(".secoes a")];
  const marcar=idSec=>links.forEach(a=>a.setAttribute("aria-current",String(a.getAttribute("href")==="#"+idSec)));
  links.forEach(a=>a.onclick=ev=>{ ev.preventDefault();
    document.querySelector(a.getAttribute("href")).scrollIntoView({behavior:"smooth"}); });
  if("IntersectionObserver" in window){
    const obs=new IntersectionObserver(es=>es.forEach(e=>{if(e.isIntersecting)marcar(e.target.id);}),{rootMargin:"-30% 0px -60% 0px"});
    document.querySelectorAll(".bloco[id]").forEach(s=>obs.observe(s));
  }
  document.getElementById("compartilhar").onclick=async()=>{
    evento("compartilhar");
    const url=location.href, texto=`${d.nome} (${d.partido}/${d.uf}) no Mandato Medido — custo, presença e projetos com dado oficial.`;
    const btn=document.getElementById("compartilhar");
    try{
      if(navigator.share){ await navigator.share({title:document.title,text:texto,url}); return; }
      await navigator.clipboard.writeText(url); btn.textContent="Link copiado ✓";
    }catch(e){ if(e.name!=="AbortError") btn.textContent="Copie o endereço da barra"; }
  };
}
// Só as siglas da Câmara que têm significado inequívoco; as demais ficam como vêm.
const SIGLAS={REQ:"Requerimento",RIC:"Requerimento de informação",INC:"Indicação",
  EMC:"Emenda na comissão",EMP:"Emenda de plenário",PRL:"Parecer do relator",
  SBT:"Substitutivo",REC:"Recurso"};

/* ---------- comparativos ---------- */
const cabComparativos=ativa=>`
  <div class="pagina-cab"><h1 tabindex="-1">Comparativos</h1>
    <p>Os deputados federais em exercício comparados entre si. Escolha a forma de ver.</p></div>
  <nav class="subabas" aria-label="Tipo de comparativo">${[["rankings","Rankings"],["mapa","Mapa por estado"],["comparar","Lado a lado"]]
    .map(([r,t])=>`<a href="#/${r}"${r===ativa?' aria-current="page"':""}>${t}</a>`).join("")}</nav>`;

function telaRankings(){
  evento("rankings");
  const cheio=d=>periodoCheio2026(d);
  const taxaComissao=d=>{const c=d.comissoes||[];const t=(c[0]||0)+(c[1]||0)+(c[2]||0);
    return t>=20?(c[2]||0)/t:null;};
  // [função, ordem, filtro extra, nota da base]
  const criterios={
    "Quem mais custa em 2026": [custo2026,"desc",null,""],
    "Quem menos custa em 2026": [custo2026,"asc",cheio,
      "Só quem estava em exercício o ano quase todo — quem entrou no meio não entra, pra não premiar ausência."],
    "Quem mais gastou da cota no mandato": [d=>d.ceap_total,"desc",null,""],
    "Quem menos gastou da cota no mandato": [d=>d.ceap_total,"asc",
      d=>cheio(d)&&d.ceap_total>0,
      "Só quem estava em exercício o ano quase todo e gastou alguma cota."],
    "Quem mais faltou sem justificativa": [d=>d.presenca[2] ?? null,"desc",null,
      "Faltas em dias de votação no plenário."],
    "Quem mais faltou em comissões": [taxaComissao,"desc",null,
      "Proporção de faltas sem justificativa nas reuniões de comissão (só quem tem 20+ reuniões)."],
    "Quem mais recebeu do fundo eleitoral": [d=>d.fundo_eleitoral ?? null,"desc",null,""],
    "Quem menos recebeu do fundo eleitoral": [d=>d.fundo_eleitoral ?? null,"asc",
      d=>d.total_campanha>0,
      "Só quem tem campanha localizada no TSE — sem receita localizada não vira zero."],
    "Quem mais recebeu do fundo eleitoral em 2026": [d=>d.fundo_eleitoral_2026 ?? null,"desc",null,""],
    "Quem menos recebeu do fundo eleitoral em 2026": [d=>d.fundo_eleitoral_2026 ?? null,"asc",
      d=>d.total_campanha_2026>0,
      "Só quem concorreu e tem campanha localizada no TSE em 2026."],
    "Quem mais apresentou projetos": [meritoTotal,"desc",null,""],
    "Quem menos apresentou projetos": [meritoTotal,"asc",cheio,
      "Só quem estava em exercício o ano quase todo."],
  };
  const temas={
    "Custo":["Quem mais custa em 2026","Quem menos custa em 2026",
      "Quem mais gastou da cota no mandato","Quem menos gastou da cota no mandato"],
    "Presença":["Quem mais faltou sem justificativa","Quem mais faltou em comissões"],
    "Projetos":["Quem mais apresentou projetos","Quem menos apresentou projetos"],
    "Campanha":["Quem mais recebeu do fundo eleitoral","Quem menos recebeu do fundo eleitoral",
      "Quem mais recebeu do fundo eleitoral em 2026","Quem menos recebeu do fundo eleitoral em 2026"],
  };
  app.innerHTML=`${cabComparativos("rankings")}
    <div class="sub-corpo rank-grade">
      <div class="criterios">${Object.entries(temas).map(([t,cs])=>`<div role="group" aria-label="${t}"><h3>${t}</h3>
        ${cs.map(c=>`<button type="button" data-c="${esc(c)}" aria-pressed="false">${esc(c)}</button>`).join("")}</div>`).join("")}</div>
      <div>
        <div class="rank-cab"><div><h2 id="rank-titulo"></h2><p id="rank-nota"></p></div>
          <select class="select" id="rank-uf" aria-label="Estado">${opcoesUF("","Todos os estados")}</select></div>
        <div id="tabela"></div>
      </div>
    </div>`;
  let atual="Quem mais custa em 2026";
  const desenhar=()=>{
    const [fn,ordem,filtro,nota]=criterios[atual], uf=document.getElementById("rank-uf").value;
    document.querySelectorAll(".criterios button").forEach(b=>b.setAttribute("aria-pressed",String(b.dataset.c===atual)));
    const linhas=DEPUTADOS.filter(d=>emExercicio(d)&&(!filtro||filtro(d))&&(!uf||d.uf===uf))
      .map(d=>[d,fn(d)]).filter(([,v])=>v!=null)
      .sort((a,b)=>ordem==="desc"?b[1]-a[1]:a[1]-b[1]).slice(0,50);
    const dinheiro=atual.includes("custa")||atual.includes("cota")||atual.includes("fundo");
    const comissao=atual.includes("comissões");
    const tip0=refDe(fn).tipico, tip=Number.isFinite(tip0)?tip0:null;
    const teto=Math.max(1,tip||0,...linhas.map(([,v])=>v))*1.04;
    const fmt=v=>dinheiro?fmtR$(v):comissao?`${Math.round(v*100)}%`:fmtN(v);
    let posicao=0, anterior=null;
    document.getElementById("rank-titulo").textContent=atual+(uf?` · ${NOMES_UF[uf]}`:"");
    document.getElementById("rank-nota").textContent=`${nota?nota+" ":""}${uf?`Deputados de ${NOMES_UF[uf]}`:"Os 50 primeiros"}, só quem está em exercício hoje.`;
    document.getElementById("tabela").innerHTML=linhas.length?`<table class="tab">
      <thead><tr><th class="pos">#</th><th>Deputado</th><th class="barra-col"><span class="visually-hidden">Barra</span></th><th class="dir">Total</th></tr></thead>
      <tbody>${linhas.map(([d,v],i)=>{ if(v!==anterior){posicao=i+1;anterior=v;}
        return `<tr class="linha-dep"><td class="pos">${posicao}º</td>
        <td><div class="quem">${foto(d)}<div><a href="#/deputado/${d.id}">${esc(d.nome)}</a><small>${esc(d.partido)} · ${esc(d.uf)}</small></div></div></td>
        <td class="barra-col">${trilho(v,teto,tip)}</td>
        <td class="dir"><b>${comissao?`${d.comissoes[2]} de ${(d.comissoes[0]||0)+(d.comissoes[1]||0)+(d.comissoes[2]||0)} (${fmt(v)})`:fmt(v)}</b></td></tr>`;}).join("")}</tbody></table>
      ${tip!=null?`<p class="nota">A marca vertical na barra é o deputado típico entre todos em exercício (${fmt(tip)}).</p>`:""}`
      :`<div class="vazio"><p>Ninguém nesta lista${uf?` em ${NOMES_UF[uf]}`:""}.</p></div>`;
  };
  document.querySelector(".criterios").addEventListener("click",ev=>{const b=ev.target.closest("button");
    if(b){atual=b.dataset.c; evento("ranking-troca"); desenhar();}});
  document.getElementById("rank-uf").onchange=()=>{evento("ranking-estado");desenhar();};
  desenhar();
}

function telaComparar(idInicial){
  evento("comparar");
  const rotulo=d=>`${d.nome} (${d.partido}/${d.uf})${emExercicio(d)?"":" — fora do mandato"}`;
  // Em exercício primeiro na lista de sugestões: é quem o visitante mais procura.
  const ordem=[...DEPUTADOS].sort((a,b)=>(emExercicio(b)-emExercicio(a))||a.nome.localeCompare(b.nome));
  const porRotulo=new Map(ordem.map(d=>[rotulo(d),d]));
  const inicial=DEPUTADOS.find(d=>String(d.id)===String(idInicial));
  app.innerHTML=`${cabComparativos("comparar")}
    <div class="sub-corpo">
      <p class="sub" style="margin-bottom:20px">Digite dois nomes e escolha na lista. O selo <span class="selo" style="margin:0">melhor</span>
      aparece só onde há um lado claramente melhor pro público: custar menos, faltar menos, apresentar mais projetos. Linhas sem selo são só informação.</p>
      <datalist id="nomes">${ordem.map(d=>`<option value="${esc(rotulo(d))}"></option>`).join("")}</datalist>
      <div class="lado-campos">
        <label class="campo"><span>1º deputado</span><input id="a" list="nomes" type="search" autocomplete="off"
          placeholder="Digite um nome…" value="${inicial?esc(rotulo(inicial)):""}"></label>
        <span class="xis">comparado com</span>
        <label class="campo"><span>2º deputado</span><input id="b" list="nomes" type="search" autocomplete="off"
          placeholder="Digite outro nome…"></label>
      </div>
      <div id="resultado" aria-live="polite"></div>
    </div>`;
  // sentido: +1 maior é melhor, -1 maior é pior, 0 só informação
  const linhas=[
    ["Custo em 2026",custo2026,fmtR$,-1],
    ["Cota gasta no mandato",d=>d.ceap_total,fmtR$,-1],
    ["Equipe do gabinete em 2026",verba,fmtR$,-1],
    ["Salário por mês",salario,fmtR$,0],
    ["Dias presente no plenário em 2026",d=>d.presenca[0],fmtN,1],
    ["Faltas no plenário com justificativa",d=>d.presenca[1],fmtN,0],
    ["Faltas no plenário sem justificativa",d=>d.presenca[2],fmtN,-1],
    ["Reuniões de comissão com presença",d=>(d.comissoes||[])[0] ?? null,fmtN,1],
    ["Faltas em comissões com justificativa",d=>(d.comissoes||[])[1] ?? null,fmtN,0],
    ["Faltas em comissões sem justificativa",d=>(d.comissoes||[])[2] ?? null,fmtN,-1],
    ["Projetos apresentados",meritoTotal,fmtN,1],
    ["Fundo eleitoral recebido em 2022",d=>d.fundo_eleitoral ?? null,fmtR$,0],
    ["Fundo eleitoral recebido em 2026",d=>d.fundo_eleitoral_2026 ?? null,fmtR$,0],
    ["Total arrecadado na campanha 2022",d=>d.total_campanha ?? null,fmtR$,0],
    ["Mora em imóvel da Câmara",d=>d.imovel_funcional?.faz_uso?1:0,v=>v?"Sim":"Não",0],
  ];
  const desenhar=()=>{
    const deps=["a","b"].map(id=>porRotulo.get(document.getElementById(id).value));
    const res=document.getElementById("resultado");
    if(!deps[0]||!deps[1]){
      res.innerHTML=`<div class="vazio"><p>${deps[0]||deps[1]
        ?"Agora escolha o segundo deputado."
        :"Escolha dois deputados para ver lado a lado."}</p></div>`; return; }
    if(deps[0]===deps[1]){ res.innerHTML=`<div class="vazio"><p>Escolha dois deputados diferentes.</p></div>`; return; }
    evento("comparar-par");
    res.innerHTML=`<table class="tab tab-lado">
      <thead><tr><th>Medida</th>${deps.map(d=>`<th><a href="#/deputado/${d.id}">${esc(d.nome)}</a></th>`).join("")}</tr></thead>
      <tbody>${linhas.map(([r,fn,fmt,sentido])=>{
        const vals=deps.map(fn);
        const ok=vals.every(v=>v!=null)&&vals[0]!==vals[1]&&sentido!==0;
        const melhor=i=>ok&&((vals[i]>vals[1-i])===(sentido>0));
        return `<tr><td>${r}</td>${vals.map((v,i)=>`<td class="num"><b>${fmt(v)}</b>${melhor(i)?'<span class="selo">melhor</span>':""}</td>`).join("")}</tr>`;}).join("")}</tbody>
      </table>`;
  };
  for(const id of ["a","b"]) document.getElementById(id).addEventListener("input",desenhar);
  desenhar();
}

async function telaMapa(){
  evento("mapa");
  await garantirMapa();
  const metricas={
    "Custo típico em 2026":[custo2026,fmtR$],
    "Cota típica no mandato":[d=>d.ceap_total,fmtR$],
    "Fundo eleitoral típico em 2022":[d=>d.fundo_eleitoral ?? null,fmtR$],
    "Faltas em comissões (típico)":[d=>(d.comissoes||[])[2] ?? null,fmtN],
    "Projetos apresentados (típico)":[meritoTotal,fmtN],
  };
  app.innerHTML=`${cabComparativos("mapa")}
    <div class="sub-corpo">
      <div class="metrica"><label for="metrica">Medida</label>
        <select class="select" id="metrica">${Object.keys(metricas).map(m=>`<option>${esc(m)}</option>`).join("")}</select>
</div>
      <p class="nota" style="margin:-8px 0 20px">A cor mostra o deputado típico de cada estado: quanto mais escuro, maior o número. Clique num estado pra ver os detalhes.</p>
      <div class="mapa-grade">
        <div><div id="mapa"></div><div class="escala" id="escala"></div></div>
        <div><div class="painel" id="painel" aria-live="polite"></div>
          <details class="tabela"><summary>Ver todos os estados em lista</summary><table class="tab" style="margin-top:8px"><tbody id="lista-uf"></tbody></table></details></div>
      </div>
    </div>`;
  let metricaAtual=Object.keys(metricas)[0], ufAtual=null;
  const desenharPainel=valores=>{
    const painel=document.getElementById("painel");
    const [fn,fmt]=metricas[metricaAtual];
    if(!ufAtual){ painel.innerHTML=`<h2>Clique num estado</h2>
      <p class="nota">Você vê os números dos deputados de lá e quem são eles.</p>`; return; }
    const deps=DEPUTADOS.filter(d=>d.uf===ufAtual&&d.em_exercicio);
    const v=valores[ufAtual], nacional=refDe(fn).tipico;
    const ord=Object.entries(valores).sort((a,b)=>b[1].valor-a[1].valor).map(([u])=>u);
    const tipico=f=>{ const xs=deps.map(f).filter(x=>x!=null); return xs.length?mediana(xs):null; };
    const linhas=[
      ["Custo típico em 2026",tipico(custo2026),fmtR$],
      ["Cota típica no mandato",tipico(d=>d.ceap_total),fmtR$],
      ["Fundo eleitoral típico 2022",tipico(d=>d.fundo_eleitoral ?? null),fmtR$],
      ["Faltas em comissões (típico)",tipico(d=>(d.comissoes||[])[2] ?? null),fmtN],
      ["Projetos apresentados (típico)",tipico(meritoTotal),fmtN],
    ];
    painel.innerHTML=`<h2>${NOMES_UF[ufAtual]}</h2>
      ${v?`<p class="grande num">${fmt(v.valor)}</p><span class="nota" style="margin:0">${esc(metricaAtual.toLowerCase())} entre os deputados do estado</span>
      <span class="dif">${v.valor===nacional?"Igual ao típico nacional":difTipico(v.valor,nacional,fmt,false)+` nacional (${fmt(nacional)})`}</span>`
        :`<p class="nota">Sem dado desta medida para o estado.</p>`}
      <div class="linha"><span>Posição entre os estados</span><b>${v?`${ord.indexOf(ufAtual)+1}º de ${ord.length}`:"—"}</b></div>
      <div class="linha"><span>Deputados em exercício</span><b>${deps.length}</b></div>
      ${linhas.filter(([r])=>r!==metricaAtual).map(([r,x,f])=>`<div class="linha"><span>${r}</span><b>${f(x)}</b></div>`).join("")}
      <details><summary>Quem são os ${deps.length} deputados</summary>
        ${deps.sort((a,b)=>a.nome.localeCompare(b.nome)).map(d=>`<div class="linha"><a href="#/deputado/${d.id}">${esc(d.nome)}</a><span>${esc(d.partido)}</span></div>`).join("")}</details>
      <a class="btn" href="#/federais?uf=${ufAtual}">Ver os deputados de ${NOMES_UF[ufAtual]} na lista →</a>`;
  };
  const desenhar=()=>{
    const [fn,fmt]=metricas[metricaAtual], valores=valoresPorUF(fn);
    document.getElementById("mapa").innerHTML=svgMapa(valores,{ufAtual,fmt});
    const xs=Object.values(valores).map(v=>v.valor);
    document.getElementById("escala").innerHTML=`<span>${fmt(Math.min(...xs))}</span>${[0,1,2,3,4].map(i=>`<i class="q${i}"></i>`).join("")}<span>${fmt(Math.max(...xs))}</span>`;
    document.getElementById("lista-uf").innerHTML=Object.entries(valores).sort((a,b)=>b[1].valor-a[1].valor)
      .map(([u,v],i)=>`<tr><td class="pos">${i+1}º</td><td>${NOMES_UF[u]}</td><td class="dir">${fmt(v.valor)}</td></tr>`).join("");
    desenharPainel(valores);
  };
  const escolher=(p,teclado)=>{ ufAtual=p.dataset.uf; evento("mapa-estado"); desenhar();
    // o SVG é recriado: devolve o foco ao estado escolhido
    if(teclado) document.querySelector(`#mapa path[data-uf="${ufAtual}"]`)?.focus(); };
  const mapa=document.getElementById("mapa");
  mapa.addEventListener("click",ev=>{const p=ev.target.closest("path[data-uf]"); if(p) escolher(p,false);});
  mapa.addEventListener("keydown",ev=>{const p=ev.target.closest("path[data-uf]");
    if(p&&(ev.key==="Enter"||ev.key===" ")){ev.preventDefault();escolher(p,true);}});
  document.getElementById("metrica").onchange=ev=>{metricaAtual=ev.target.value; evento("mapa-metrica"); desenhar();};
  desenhar();
}

/* ---------- deputados estaduais ---------- */
let ESTADUAL=null;
async function carregarEstadual(){
  if(ESTADUAL) return ESTADUAL;
  try{ ESTADUAL=await (await fetch("ingestao/dados/estadual.json")).json(); }
  catch(e){ ESTADUAL={}; }
  return ESTADUAL;
}
const ESTADOS_SEM_DADO={
  AC:"a verba fica dentro da folha agregada, sem separar por deputado",
  MT:"paga a verba em lote, sem separar por deputado",
};
// Auditoria de 29/12/2026: números errados ou congelados ficaram escondidos
// até validar. RN validou em 30/12, RS e DF em 31/12/2026 e RJ em 01/01/2027
// (coleta nova somando as categorias certas: ~R$ 73,9 mi). Nenhum em revisão.
const ESTADOS_EM_REVISAO={};
const REVISAO_GRAVE=new Set();
const ESTADOS_MANUAIS=new Set(["AP","MA","RS"]); // portal bloqueia coleta automática
const ESTADOS_NOTAS={
  RR:"Quase todos os deputados ficam no teto de R$ 50 mil/mês — o ranking discrimina pouco.",
  AM:"O ano é o do pagamento, não o da despesa: pagamento atrasado cai no ano seguinte.",
  ES:"A série oficial só começa em agosto de 2024.",
};
const avisoRevisao=uf=>ESTADOS_EM_REVISAO[uf]?`<div class="aviso">
  <b>Número em revisão.</b> Neste estado, ${ESTADOS_EM_REVISAO[uf]}.
  ${REVISAO_GRAVE.has(uf)?"Por isso a gente escondeu os valores até corrigir — número errado a gente não mostra como se fosse certo."
    :"Use com cuidado até a coleta voltar."}</div>`:"";
const baseTipicoEstadual=e=>{
  const completos=e.deputados.filter(d=>anosDoDeputado(d).length>=4);
  return completos.length>=5?completos:e.deputados;
};
const dataColeta=e=>e.coletado_em
  ?`Atualizado em ${dataBR(e.coletado_em)}.`
  :"Sem data de coleta registrada (coleta manual ou anterior a esta marcação).";
const anosDoDeputado=d=>Object.keys(d.verba_ano||{}).sort();
function periodoTexto(uf,d){
  const anos=anosDoDeputado(d);
  if(uf==="ES") return "série oficial só começa em agosto de 2024 — não é o mandato inteiro";
  if(anos.length>=4) return "de 2023 a 2026, reembolsos da assembleia";
  return `só tem dado de ${anos.join(", ")} (${anos.length} de 4 anos) — não é o mandato inteiro`;
}
const AVISO_COMPARABILIDADE=`<div class="aviso">Aqui entra <b>só a verba da assembleia</b>
  (sem salário e sem equipe do gabinete) e cada estado tem sua regra e seu teto:
  <b>não dá pra comparar um estado com o outro</b>, nem com o custo do deputado
  federal, como se fosse a mesma coisa.</div>`;

async function telaEstadual(){
  evento("estadual");
  const dados=await carregarEstadual();
  const ligados=Object.values(dados).sort((a,b)=>NOMES_UF[a.uf].localeCompare(NOMES_UF[b.uf]));
  const semDado=Object.keys(NOMES_UF).filter(uf=>!dados[uf]).sort();
  app.innerHTML=`
    <div class="pagina-cab"><h1 tabindex="-1">Deputados estaduais</h1>
      <p>Cada assembleia publica do seu jeito. A gente liga um estado
      de cada vez, só com fonte oficial — onde a assembleia não publica em
      formato utilizável, a gente diz isso em vez de inventar número.</p></div>
    ${AVISO_COMPARABILIDADE}
    <div class="grade">
    ${ligados.map(e=>`<a class="estado-card" href="#/estadual/${e.uf}">
      <h3>${NOMES_UF[e.uf]}</h3>
      <p>${esc(e.casa)}</p>
      <p><b>${e.deputados.length}</b> deputados medidos</p>
      ${REVISAO_GRAVE.has(e.uf)
        ?`<p class="revisao">Número em revisão — valor escondido até corrigir</p>`
        :`<p>${esc(e.rotulo_verba)}: deputado típico
          <b>${fmtR$(mediana(baseTipicoEstadual(e).map(d=>d.verba_total)))}</b> no mandato</p>
          ${ESTADOS_EM_REVISAO[e.uf]?`<p class="revisao">Coleta travada — número pode estar velho</p>`:""}`}
      <p>${dataColeta(e)}</p>
    </a>`).join("")}
    </div>
    ${semDado.length?`<div class="secao"><div class="secao-cab"><div><h2>Estados sem número pra mostrar</h2>
      <p>Não é falta de vontade: é o que cada assembleia publica. Quando a fonte melhorar, o estado entra.</p></div></div>
    <div class="grade" style="margin-top:0">
    ${semDado.map(uf=>`<div class="estado-card"><h3>${NOMES_UF[uf]}</h3>
      <p>${ESTADOS_SEM_DADO[uf]||"ainda não ligado"}</p></div>`).join("")}
    </div></div>`:""}`;
}

async function telaEstado(uf){
  evento("estadual-estado");
  const dados=await carregarEstadual();
  const e=dados[uf];
  if(!e){ app.innerHTML=`<a class="voltar" href="#/estadual">← Deputados estaduais</a>
    <h1 tabindex="-1">${NOMES_UF[uf]||esc(uf)}</h1>
    <p class="sub">Este estado ainda não está ligado: ou a assembleia não
    publica os dados em formato utilizável, ou a gente ainda não chegou nele.</p>`; return; }
  const tipico=mediana(baseTipicoEstadual(e).map(d=>d.verba_total));
  const ordenados=[...e.deputados].sort((a,b)=>b.verba_total-a.verba_total);
  const max=ordenados[0]?.verba_total||1;
  const grave=REVISAO_GRAVE.has(uf);
  app.innerHTML=`<a class="voltar" href="#/estadual">← Deputados estaduais</a>
    <h1 tabindex="-1">Deputados estaduais de ${NOMES_UF[uf]}</h1>
    <p class="sub">${esc(e.casa)}. ${esc(e.rotulo_verba)} de 2023 a 2026${grave?"":", do maior pro menor"}.
    ${grave?"":`O deputado típico (entre quem tem dado dos 4 anos) usou <b>${fmtR$(tipico)}</b>.`}</p>
    <p class="nota">Fonte: ${esc(e.fonte)}. ${dataColeta(e)}
    ${ESTADOS_MANUAIS.has(uf)?"Este estado é coletado à mão, porque o portal bloqueia a coleta automática.":""}
    ${ESTADOS_NOTAS[uf]?ESTADOS_NOTAS[uf]:""}</p>
    ${avisoRevisao(uf)}
    ${AVISO_COMPARABILIDADE}
    <div class="busca-simples"><label class="campo"><span>Nome</span>
      <input id="busca-est" type="search" placeholder="Buscar pelo nome…" aria-label="Buscar deputado estadual"></label></div>
    <div id="lista-est"></div>`;
  const desenhar=q=>{
    const lista=ordenados.filter(d=>normalizar(d.nome).includes(normalizar(q||"")));
    document.getElementById("lista-est").innerHTML=lista.length?`<table class="tab"><thead><tr><th class="pos">#</th><th>Deputado</th>
      <th class="dir">${esc(e.rotulo_verba)}</th></tr></thead><tbody>${lista.map(d=>`
      <tr class="linha-dep"><td class="pos">${grave?"–":ordenados.indexOf(d)+1+"º"}</td>
        <td class="quem" style="display:table-cell"><a href="#/estadual/${uf}/${d.id}">${esc(d.nome)}</a>
          <small>${esc(d.partido||"")}${anosDoDeputado(d).length<4?` · dado de ${anosDoDeputado(d).length} de 4 anos`:""}</small>
          ${grave?"":`<span class="mini-barra" aria-hidden="true"><i style="width:${Math.max(2,d.verba_total/max*100)}%"></i></span>`}</td>
        <td class="dir"><b>${grave?"em revisão":fmtR$(d.verba_total)}</b></td></tr>`).join("")}</tbody></table>`
      :`<div class="vazio"><p>Ninguém com esse nome.</p></div>`;
  };
  desenhar("");
  document.getElementById("busca-est").oninput=ev=>desenhar(ev.target.value);
}

function graficoLinha(series){
  const anos=[...new Set(series.flatMap(s=>Object.keys(s.valores)))].sort();
  const W=700,H=300,P=86,PR=24,PT=18,PB=42;
  const valores=series.flatMap(s=>Object.values(s.valores));
  const bruto=Math.max(...valores,1);
  const passo0=bruto/4, mag=Math.pow(10,Math.floor(Math.log10(passo0)));
  const passo=[1,2,2.5,5,10].map(m=>m*mag).find(p=>p>=passo0)||10*mag;
  const max=Math.ceil(bruto/passo)*passo;
  const ticks=[]; for(let v=0;v<=max+1;v+=passo) ticks.push(v);
  const x=i=>P+i*(W-P-PR)/Math.max(1,anos.length-1);
  const y=v=>H-PB-(v/max)*(H-PT-PB);
  const rotulo=v=>v>=1e6?`R$ ${(v/1e6).toFixed(v%1e6?1:0).replace(".",",")} mi`
    :v>=1e3?`R$ ${Math.round(v/1e3)} mil`:`R$ ${Math.round(v)}`;
  const resumo=series.map(s=>`${s.rotulo}: `+anos.filter(a=>s.valores[a]!=null)
    .map(a=>`${a} ${fmtR$(s.valores[a])}`).join(", ")).join(". ");
  return `<svg class="grafico-linha" viewBox="0 0 ${W} ${H}" style="width:100%;height:auto" role="img"
    aria-label="Gráfico ano a ano. ${esc(resumo)}">
    ${ticks.map(v=>`
      <line class="grade-l" x1="${P}" x2="${W-PR}" y1="${y(v)}" y2="${y(v)}"/>
      <text x="${P-10}" y="${y(v)+5}" text-anchor="end" font-size="13">${rotulo(v)}</text>`).join("")}
    <line class="eixo" x1="${P}" x2="${P}" y1="${PT}" y2="${H-PB}"/>
    <line class="eixo" x1="${P}" x2="${W-PR}" y1="${H-PB}" y2="${H-PB}"/>
    ${series.map(s=>{
      const segmentos=[]; let atual=[];
      anos.forEach((a,i)=>{ if(s.valores[a]!=null) atual.push(`${x(i)},${y(s.valores[a])}`);
        else if(atual.length){segmentos.push(atual);atual=[];} });
      if(atual.length) segmentos.push(atual);
      return segmentos.filter(seg=>seg.length>1).map(seg=>
        `<polyline points="${seg.join(" ")}" fill="none" style="stroke:${s.cor}"
          stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>`).join("");
    }).join("")}
    ${series.map(s=>anos.map((a,i)=>s.valores[a]==null?"":`
      <circle class="ponto" cx="${x(i)}" cy="${y(s.valores[a])}" r="4.5" style="stroke:${s.cor}" stroke-width="3">
      <title>${s.rotulo} ${a}: ${fmtR$(s.valores[a])}</title></circle>`).join("")).join("")}
    ${anos.map((a,i)=>`<text x="${x(i)}" y="${H-14}" text-anchor="middle" font-size="14">${a}</text>`).join("")}
    ${anos.map((a,i)=>{
      const largura=150, altura=26+series.length*20;
      const bx=Math.min(Math.max(x(i)-largura/2,P),W-PR-largura);
      return `<g class="ponto-hover">
      <rect x="${x(i)-(W-P-PR)/Math.max(1,anos.length-1)/2}" y="${PT}" width="${(W-P-PR)/Math.max(1,anos.length-1)}" height="${H-PT-PB}" fill="transparent"/>
      <line class="guia" x1="${x(i)}" x2="${x(i)}" y1="${PT}" y2="${H-PB}" stroke-dasharray="4 4"/>
      <g class="caixa">
        <rect x="${bx}" y="${PT+4}" width="${largura}" height="${altura}" rx="8"/>
        <text x="${bx+12}" y="${PT+24}" font-size="14" font-weight="600">${a}</text>
        ${series.map((sr,j)=>`<circle cx="${bx+16}" cy="${PT+42+j*20}" r="4" style="fill:${sr.cor}"/>
          <text x="${bx+28}" y="${PT+47+j*20}" font-size="13">${sr.valores[a]!=null?fmtR$(sr.valores[a]):"—"}</text>`).join("")}
      </g></g>`;}).join("")}
  </svg>
  <div class="legenda" style="margin-top:8px">${series.map(s=>
    `<span><i style="background:${s.cor};height:3px;width:22px"></i>${esc(s.rotulo)}</span>`).join("")}</div>`;
}
function mediaPorAno(deputados){
  const soma={},n={};
  for(const d of deputados) for(const [ano,v] of Object.entries(d.verba_ano||{})){
    soma[ano]=(soma[ano]||0)+v; n[ano]=(n[ano]||0)+1;
  }
  return Object.fromEntries(Object.keys(soma).map(a=>[a,soma[a]/n[a]]));
}
async function telaDeputadoEstadual(uf,id){
  evento("estadual-perfil");
  const dados=await carregarEstadual();
  const e=dados[uf]; const d=e?.deputados.find(x=>String(x.id)===String(id));
  if(!d){ app.innerHTML=`<a class="voltar" href="#/estadual">← Deputados estaduais</a><h1 tabindex="-1">Deputado não localizado</h1>`; return; }
  const base=baseTipicoEstadual(e);
  const valores=base.map(x=>x.verba_total);
  const tipico=mediana(valores);
  const acima=valores.filter(v=>v<d.verba_total).length;
  const deCada10=Math.min(9,Math.round(acima/valores.length*10));
  const anos=Object.entries(d.verba_ano).sort();
  const posicao=[...valores].sort((a,b)=>b-a).indexOf(d.verba_total)+1;
  const meses=anos.length*12;
  const maxV=Math.max(...valores,d.verba_total);
  const nomeCurto=d.nome.split(" ").slice(0,2).join(" ");
  app.innerHTML=`<a class="voltar" href="#/estadual/${uf}">← Deputados de ${NOMES_UF[uf]}</a>
    <div class="perfil-cab"><div><h1 tabindex="-1">${esc(d.nome)}</h1>
      <div class="tags">Deputado estadual${d.partido?` · ${esc(d.partido)}`:""} · ${NOMES_UF[uf]} · ${esc(e.casa)}</div></div></div>
    ${avisoRevisao(uf)}
    ${REVISAO_GRAVE.has(uf)?`<p class="sub" style="margin-top:20px">Os valores deste estado ficam escondidos até a gente corrigir a coleta. ${dataColeta(e)}</p>`:`
    <div class="stats">
      <div><span>${esc(e.rotulo_verba)} no mandato</span><b class="num">${fmtR$(d.verba_total)}</b>
        <small style="color:var(--mudo)">${periodoTexto(uf,d)}</small>
        <small class="${d.verba_total>tipico?"acima-t":"abaixo-t"}">Usou mais que ${deCada10} de cada 10 deputados de ${NOMES_UF[uf]} com dado dos 4 anos</small></div>
      <div><span>Posição no estado</span><b class="num">${posicao}º <small>de ${valores.length}</small></b>
        <small style="color:var(--mudo)">do que mais usou pro que menos usou · típico: ${fmtR$(tipico)}</small></div>
      <div><span>Por mês, em média</span><b class="num">${fmtR$(d.verba_total/meses)}</b>
        <small style="color:var(--mudo)">total do mandato dividido por ${meses} meses</small></div>
    </div>
    <section class="bloco"><h2>Comparado com os outros de ${NOMES_UF[uf]}</h2>
      <p class="explica">A marca vertical é o deputado típico: metade usa menos que ele, metade usa mais.</p>
      <div class="comp"><span>${esc(nomeCurto)}</span>${trilho(d.verba_total,maxV*1.04,tipico)}<b>${fmtR$(d.verba_total)}</b>
        <span class="dif">${difTipico(d.verba_total,tipico)}</span></div>
    </section>
    <section class="bloco"><h2>Ano a ano</h2>
      ${graficoLinha([
        {rotulo:nomeCurto,cor:"var(--acento)",valores:d.verba_ano},
        {rotulo:`Média de ${NOMES_UF[uf]}`,cor:"var(--serie2)",valores:mediaPorAno(e.deputados)},
        {rotulo:"Média do Brasil (estados medidos)",cor:"var(--mudo)",
         valores:mediaPorAno(Object.values(dados).filter(x=>!REVISAO_GRAVE.has(x.uf)).flatMap(x=>x.deputados))},
      ])}
      <p class="nota">A linha cinza mistura estados com regras e tetos diferentes
      (e períodos diferentes, como o ES, que só tem dado de ago/2024 em diante) —
      serve de referência grossa, não de comparação justa. Estado em revisão,
      se houver, fica fora dela.</p>
      ${ESTADOS_NOTAS[uf]?`<p class="nota">${ESTADOS_NOTAS[uf]}</p>`:""}
      <p class="nota">Fonte oficial: ${esc(e.fonte)}. ${dataColeta(e)}
      <a href="${esc(d.fonte)}" target="_blank" rel="noopener">${e.deputados.some(x=>x.fonte!==d.fonte)
        ?"Conferir na fonte oficial":"Página da fonte oficial (consulta geral da casa)"}</a></p>
    </section>`}`;
}

/* ---------- metodologia e 404 ---------- */

/* ---------- municipal ---------- */
let MUNICIPAL=null; const MUNICIPAL_UF={};
async function carregarMunicipal(){
  if(MUNICIPAL) return MUNICIPAL;
  MUNICIPAL=await (await fetch("ingestao/dados/municipal/indice.json")).json();
  return MUNICIPAL;
}
const AVISO_MUNICIPAL=`<div class="aviso">Quem é prefeito e vereador vem da eleição de 2024
  (TSE): se um suplente assumiu depois, aqui ainda aparece o eleito.
  O custo é o da <b>câmara inteira</b> no ano (SICONFI/Tesouro), dividido por
  habitante e por vereador só pra comparar cidades — <b>não é o gasto de cada
  vereador</b>. Salário e verba por pessoa não têm fonte nacional: entram depois,
  estado a estado e cidade a cidade.</div>`;
const tabelaCidades=(lista,max)=>`<table class="tab"><thead><tr><th>Cidade</th>
  <th class="dir">Câmara por habitante</th><th class="dir">Por vereador (média)</th></tr></thead>
  <tbody>${lista.map(m=>`<tr class="linha-dep">
    <td class="quem" style="display:table-cell"><a href="#/municipal/${m.uf}/${m.cod_ibge}">${esc(m.nome)}/${m.uf}</a>
      <small>${fmtN(m.populacao)} hab. · prefeito ${esc(m.prefeito?.nome_urna||"não localizado")}</small>
      ${m.custo_por_habitante!=null&&max?`<span class="mini-barra" aria-hidden="true"><i style="width:${Math.max(2,m.custo_por_habitante/max*100)}%"></i></span>`:""}</td>
    <td class="dir"><b>${m.custo_por_habitante!=null?fmtR$(m.custo_por_habitante):"sem custo"}</b></td>
    <td class="dir">${m.custo_por_vereador!=null?fmtR$(m.custo_por_vereador):"—"}</td></tr>`).join("")}</tbody></table>`;
async function telaMunicipal(){
  evento("municipal");
  const dados=await carregarMunicipal();
  const muns=dados.municipios;
  const comCusto=muns.filter(m=>m.custo_por_habitante!=null&&m.ano_recente===2025);
  const ordenado=[...comCusto].sort((a,b)=>b.custo_por_habitante-a.custo_por_habitante);
  app.innerHTML=`
    <div class="pagina-cab"><h1 tabindex="-1">Prefeitos e vereadores</h1>
      <p>${fmtN(muns.length)} cidades medidas. A câmara típica custa
      <b>${fmtR$(mediana(comCusto.map(m=>m.custo_por_habitante)))}</b> por habitante em 2025 —
      metade das cidades custa menos que isso, metade custa mais.</p></div>
    ${AVISO_MUNICIPAL}
    <div class="busca-simples"><label class="campo"><span>Cidade ou prefeito</span>
      <input id="busca-cidade" type="search" placeholder="Buscar…" aria-label="Buscar cidade"></label></div>
    <div id="resultado-cidades"></div>
    <div class="secao"><div class="secao-cab"><div><h2>Câmara mais cara por habitante (2025)</h2>
      <p>Cidade pequena tem custo fixo de câmara dividido por pouca gente: o topo é quase
      sempre cidadezinha. Por isso mostramos os dois lados.</p></div></div>
    ${tabelaCidades(ordenado.slice(0,10),ordenado[0].custo_por_habitante)}</div>
    <div class="secao"><div class="secao-cab"><div><h2>Câmara mais barata por habitante (2025)</h2></div></div>
    ${tabelaCidades(ordenado.slice(-10).reverse(),ordenado[0].custo_por_habitante)}</div>`;
  const desenhar=()=>{
    const q=normalizar(document.getElementById("busca-cidade").value.trim());
    const alvo=document.getElementById("resultado-cidades");
    if(q.length<2){ alvo.innerHTML=""; return; }
    const achados=muns.filter(m=>normalizar(m.nome).includes(q)
      ||normalizar(m.prefeito?.nome_urna||"").includes(q)).slice(0,30);
    alvo.innerHTML=achados.length?tabelaCidades(achados,ordenado[0].custo_por_habitante)
      :`<div class="vazio"><p>Nenhuma cidade encontrada.</p></div>`;
  };
  document.getElementById("busca-cidade").addEventListener("input",()=>{evento("busca-municipal");desenhar();});
}
const detalhePolitico=p=>`
  <p>Fundo eleitoral 2024: <b>${p.sem_receita_localizada?"sem receita localizada":fmtR$(p.fundo_eleitoral_2024)}</b>
  ${p.total_campanha_2024!=null?`<span class="nota">· campanha total ${fmtR$(p.total_campanha_2024)}</span>`:""}</p>
  <p>Bens declarados na eleição: <b>${p.sem_bens?"nenhum bem declarado":fmtR$(p.bens_total)}</b></p>
  ${p.bens_itens?.length?`<p class="nota">${p.bens_itens.map(b=>`${esc(b.tipo)}: ${fmtR$(b.valor)}`).join(" · ")}</p>`:""}`;
const cartaoPolitico=(titulo,p)=>!p?`<div class="secao"><div class="secao-cab"><div><h2>${titulo}</h2>
  <p>Sem eleito registrado no arquivo do TSE (cassação ou recontagem pendente na geração
  do arquivo). A gente não inventa nome.</p></div></div></div>`
  :`<div class="secao"><div class="secao-cab"><div><h2>${titulo}: ${esc(p.nome_urna)} (${esc(p.partido)})</h2>
  <p>${esc(p.nome)}</p></div></div>${detalhePolitico(p)}</div>`;

const GASTO_CIDADE={"3550308":"sp","2304400":"fortaleza","3509502":"campinas","2927408":"salvador","4106902":"curitiba","3106200":"bh"};
async function secaoGastoVereador(cod){
  const slug=GASTO_CIDADE[cod]; if(!slug) return "";
  let d; try{ d=await (await fetch(`ingestao/dados/municipal_gasto_${slug}.json`)).json(); }
  catch(e){ return ""; }
  const ano="2025";
  const valor=v=> slug==="sp"?v.verba_ano?.[ano]
    : slug==="fortaleza"?v.sdp_anos?.[ano]?.total
    : slug==="salvador"?((v.verba_ano?.[ano]||0)+(v.folha_gabinete_ano?.[ano]||0)||null)
    : slug==="curitiba"?(((v.subsidio?.[ano]?.total_bruto||0)+(v.folha_gabinete?.[ano]?.total_bruto||0))||null)
    : slug==="bh"?v.custeio_publicado?.[ano]?.total_publicado
    : v.folha_gabinete?.[ano]?.total;
  const lista=d.vereadores.map(v=>[v,valor(v)]).filter(([,x])=>x!=null)
    .sort((a,b)=>b[1]-a[1]);
  const max=lista[0]?.[1]||1;
  const rotulo=slug==="campinas"?"Folha do gabinete em 2025":slug==="salvador"?"Verba + folha do gabinete em 2025":slug==="curitiba"?"Salário + folha do gabinete em 2025":slug==="bh"?"Custeio publicado em 2025":"Verba usada em 2025";
  return `<div class="secao"><div class="secao-cab"><div><h2>Quanto cada vereador gastou</h2>
    <p>${esc(d.metrica||d.desenho||"")} ${esc(d.limite||d.limite_ausencia||"")} Fonte: ${esc(d.fonte||"câmara municipal")}.
    Atualizado em ${dataBR(d.coletado_em)}.</p></div></div>
    <table class="tab"><thead><tr><th class="pos">#</th><th>Vereador</th>
    <th class="dir">${rotulo}</th></tr></thead><tbody>
    ${lista.map(([v,x],i)=>`<tr class="linha-dep"><td class="pos">${i+1}º</td>
      <td class="quem" style="display:table-cell">${esc(v.nome_api||v.nome)}
      <span class="mini-barra" aria-hidden="true"><i style="width:${Math.max(2,x/max*100)}%"></i></span></td>
      <td class="dir"><b>${fmtR$(x)}</b></td></tr>`).join("")}
    </tbody></table></div>`;
}

async function telaCidade(uf,cod){
  evento("municipal-cidade");
  if(!MUNICIPAL_UF[uf])
    MUNICIPAL_UF[uf]=await (await fetch(`ingestao/dados/municipal/${uf.toLowerCase()}.json`)).json();
  const m=MUNICIPAL_UF[uf].municipios.find(x=>x.cod_ibge===cod);
  if(!m){ app.innerHTML=`<a class="voltar" href="#/municipal">← Prefeitos e vereadores</a>
    <h1 tabindex="-1">Cidade não encontrada</h1>`; return; }
  const anos=Object.entries(m.siconfi_anos||{}).sort();
  const recente=anos.length?anos[anos.length-1]:null;
  app.innerHTML=`<a class="voltar" href="#/municipal">← Prefeitos e vereadores</a>
    <div class="pagina-cab"><h1 tabindex="-1">${esc(m.nome)}/${m.uf}</h1>
    <p>${fmtN(m.populacao)} habitantes · ${m.vereadores.length} vereadores eleitos em 2024.
    ${recente?`A câmara custou <b>${fmtR$(recente[1].camara)}</b> em ${recente[0]} —
    ${fmtR$(recente[1].camara/m.populacao)} por habitante${m.vereadores.length?
    ` e ${fmtR$(recente[1].camara/m.vereadores.length)} por vereador, na média`:""}.`
    :"A cidade não entregou a prestação ao Tesouro (SICONFI) — sem número, sem chute."}</p></div>
    ${AVISO_MUNICIPAL}
    ${cartaoPolitico("Prefeito",m.prefeito)}
    ${cartaoPolitico("Vice",m.vice)}
    <div class="secao"><div class="secao-cab"><div><h2>Custo da câmara ano a ano</h2>
    <p>Fonte: SICONFI/Tesouro Nacional, despesas pagas da função Legislativa.</p></div></div>
    ${anos.length?`<table class="tab"><thead><tr><th>Ano</th><th class="dir">Câmara inteira</th>
      <th class="dir">Por habitante</th></tr></thead><tbody>
      ${anos.map(([ano,a])=>`<tr class="linha-dep"><td>${ano}</td>
        <td class="dir"><b>${fmtR$(a.camara)}</b></td>
        <td class="dir">${fmtR$(a.camara/m.populacao)}</td></tr>`).join("")}</tbody></table>`
      :`<div class="vazio"><p>Sem prestação entregue ao Tesouro.</p></div>`}</div>
    ${await secaoGastoVereador(cod)}
    <div class="secao"><div class="secao-cab"><div><h2>Vereadores eleitos em 2024</h2>
    <p>Fundo eleitoral e bens declarados vêm do TSE. Salário e verba por vereador
    ainda não têm fonte nacional.</p></div></div>
    ${m.vereadores.length?`<div class="grade">${m.vereadores.map(v=>`
      <div class="estado-card"><h3>${esc(v.nome_urna)}</h3>
      <p>${esc(v.partido)} · ${esc(v.nome)}</p>
      <p>Fundo 2024: <b>${v.sem_receita_localizada?"sem receita localizada":fmtR$(v.fundo_eleitoral_2024)}</b></p>
      <p>Bens declarados: <b>${v.sem_bens?"nenhum":fmtR$(v.bens_total)}</b></p></div>`).join("")}</div>`
      :`<div class="vazio"><p>Sem vereadores eleitos registrados no arquivo do TSE.</p></div>`}</div>`;
}

function telaMetodologia(){
  evento("metodologia");
  app.innerHTML=`<div class="pagina-cab"><h1 tabindex="-1">Como a gente mede</h1></div>
  <div class="texto">
    <p><strong>Só número oficial.</strong> O federal vem da própria Câmara dos
    Deputados (cadastro oficial, arquivos de gastos e de projetos e a página
    oficial de cada deputado) e o estadual, da assembleia de cada estado.
    Se a fonte não publica, a gente escreve “não localizado” — nunca chuta
    um número.</p>
    <p><strong>Custo é o valor cheio.</strong> Somamos cota parlamentar,
    equipe do gabinete, salário (mensal ×12, sem a parcela de dezembro nem
    descontos) e o auxílio-moradia de quem recebe, mostrando cada parte
    separada. O ano da cota é o do arquivo de reembolso da Câmara: estorno
    de ano anterior pode aparecer como valor negativo. Não
    descontamos nada por causa do estado do deputado: quem gasta mais,
    aparece gastando mais. Quem mora em imóvel da Câmara ganha um selo, sem
    inventarmos um preço pra isso.</p>
    <p><strong>Presença</strong> conta só os dias de sessão no plenário,
    separando falta com e sem justificativa. <strong>Projetos</strong> contam
    só os de verdade (projeto de lei, PEC…), sem requerimento nem homenagem,
    e separamos quem apresentou de quem só assinou junto.</p>
    <p><strong>“Deputado típico”</strong> é o do meio: metade dos deputados
    em exercício gasta menos que ele, metade gasta mais. É com ele que cada
    barra compara — ele aparece como a marca vertical.</p>
    <p><strong>Fundo eleitoral</strong> vem da prestação de contas oficial do
    TSE, das eleições de 2022 (a que elegeu esta legislatura) e de 2026: é
    quanto cada deputado declarou ter recebido do fundo público de campanha.
    Quem não casamos com segurança no cadastro do TSE, ou não concorreu a
    deputado federal naquela eleição, aparece sem número — a gente não chuta.</p>
    <p><strong>No mapa</strong>, cada estado mostra o deputado típico de lá, e
    as cores dividem os estados em cinco faixas com o mesmo número de estados
    em cada uma: quanto mais escuro, maior o número.</p>
    <p><strong>Estadual é só a verba da assembleia</strong> (sem salário e sem
    equipe do gabinete), e cada estado tem sua regra e seu teto: não dá pra
    comparar um estado com o outro, nem com o custo federal, como se fosse a
    mesma coisa. Nem todo deputado tem dado dos 4 anos — suplente e quem saiu
    no meio aparecem com o período que têm, avisado no perfil. O Espírito
    Santo só tem série oficial de agosto de 2024 em diante.</p>
    <p><strong>Estados em revisão:</strong> numa auditoria em 29/12/2026 a gente
    achou erro no número de alguns estados; eles ficaram com o valor escondido
    até corrigir e validar a coleta nova. Hoje nenhum estado está em revisão.
    AC e MT não publicam a verba por deputado, então ficam sem número.</p>
    <p>Os dados federais e de 21 estados são recolhidos todo dia, direto da
    fonte. AP, MA e RS são coletados à mão, porque o portal bloqueia a coleta
    automática — a data da última coleta aparece em cada estado. Se uma coleta
    falhar, a gente mantém o dado anterior e marca a falha, em vez de publicar
    número parcial como se fosse total.
    Última coleta federal: ${COLETA.coletado_em
      ? esc(new Date(COLETA.coletado_em).toLocaleString("pt-BR",{dateStyle:"short",timeStyle:"short",timeZone:"America/Sao_Paulo"}))+" (horário de Brasília)"
      : "não registrada"}.</p>
  </div>`;
}

function telaNaoEncontrada(){
  app.innerHTML=`<div class="pagina-cab"><h1 tabindex="-1">Página não encontrada</h1>
    <p>Esse endereço não existe no Mandato Medido. Talvez você queira:</p></div>
    <ul class="lista-links">
      <li><a href="#/">Início</a></li>
      <li><a href="#/federais">Deputados federais</a></li>
      <li><a href="#/estadual">Deputados estaduais</a></li>
      <li><a href="#/rankings">Comparativos</a></li>
    </ul>`;
}

/* ---------- tema claro/escuro ---------- */
function iniciarTema(){
  const raiz=document.documentElement, botao=document.getElementById("tema");
  if(!botao) return;
  const sistema=matchMedia("(prefers-color-scheme: dark)");
  const atual=()=>raiz.dataset.tema||(sistema.matches?"escuro":"claro");
  const aplicar=()=>{ const escuro=atual()==="escuro";
    raiz.classList.toggle("escuro-ativo",escuro);
    const rot=escuro?"Mudar para o tema claro":"Mudar para o tema escuro";
    botao.setAttribute("aria-label",rot); botao.title=rot; };
  botao.onclick=()=>{ const novo=atual()==="escuro"?"claro":"escuro";
    raiz.dataset.tema=novo; try{ localStorage.setItem("mm-tema",novo); }catch(e){}
    evento("tema-"+novo); aplicar(); };
  sistema.addEventListener?.("change",()=>{ if(!raiz.dataset.tema) aplicar(); });
  aplicar();
}

/* ---------- rotas ---------- */
const APELIDOS={"/estaduais":"/estadual","/ranking":"/rankings","/inicio":"/","/comparativos":"/rankings","/deputados":"/federais"};
const SITE="Mandato Medido";
async function rotear(ev){
  let [rota,qs]=(location.hash.replace(/^#/,"")||"/").split("?");
  if (APELIDOS[rota]){ rota=APELIDOS[rota]; history.replaceState(null,"","#"+rota+(qs?"?"+qs:"")); }
  const params=new URLSearchParams(qs||"");
  let titulo=SITE+" — deputados medidos com dados oficiais", secao="/";
  if (rota==="/") await telaInicio();
  else if (rota==="/federais"){ telaLista(params); titulo=`Deputados federais — ${SITE}`; secao=rota; }
  else if (rota.startsWith("/deputado/")){
    const id=rota.split("/")[2]; telaPerfil(id);
    const d=DEPUTADOS.find(x=>String(x.id)===id);
    if(d) titulo=`${d.nome} (${d.partido}/${d.uf}) — ${SITE}`; secao="/federais"; }
  else if (rota==="/rankings"){ telaRankings(); titulo=`Rankings — ${SITE}`; secao="/rankings"; }
  else if (rota==="/comparar"||rota.startsWith("/comparar/")){
    telaComparar(rota.split("/")[2]); titulo=`Comparar deputados — ${SITE}`; secao="/rankings"; }
  else if (rota==="/mapa"){ await telaMapa(); titulo=`Mapa por estado — ${SITE}`; secao="/rankings"; }
  else if (rota==="/estadual"){ await telaEstadual(); titulo=`Deputados estaduais — ${SITE}`; secao=rota; }
  else if (rota.startsWith("/estadual/")){
    const [, , uf, id]=rota.split("/");
    if(id) await telaDeputadoEstadual(uf,id); else await telaEstado(uf);
    titulo=`${app.querySelector("h1")?.textContent||"Estaduais"} — ${SITE}`; secao="/estadual"; }
  else if (rota==="/municipal"){ await telaMunicipal(); titulo=`Prefeitos e vereadores — ${SITE}`; secao=rota; }
  else if (rota.startsWith("/municipal/")){
    const [, , uf, cod]=rota.split("/");
    await telaCidade(uf,cod);
    titulo=`${app.querySelector("h1")?.textContent||"Municipal"} — ${SITE}`; secao="/municipal"; }
  else if (rota==="/metodologia"){ telaMetodologia(); titulo=`Como medimos — ${SITE}`; secao=rota; }
  else { telaNaoEncontrada(); titulo=`Página não encontrada — ${SITE}`; secao=null; }
  document.title=titulo;
  document.querySelectorAll(".topo nav a").forEach(a=>{
    if(a.getAttribute("href")==="#"+secao) a.setAttribute("aria-current","page");
    else a.removeAttribute("aria-current");});
  // No celular o menu rola de lado: deixa o item da seção atual à vista.
  const nav=document.querySelector(".topo nav"), ativo=nav?.querySelector("[aria-current]");
  if(nav&&ativo&&nav.scrollWidth>nav.clientWidth) nav.scrollLeft=ativo.offsetLeft-nav.offsetLeft-24;
  window.scrollTo(0,0);
  // Em navegação (não na primeira carga), leva o foco ao título da tela nova
  // para o leitor de tela anunciar a mudança.
  if(ev){ const h1=app.querySelector("h1");
    if(h1){ h1.setAttribute("tabindex","-1"); h1.focus({preventScroll:true}); } }
}
window.addEventListener("hashchange",rotear);
// O hash é a rota do site: o link de pular só move o foco, sem trocar o hash.
document.querySelector(".pular")?.addEventListener("click",ev=>{
  ev.preventDefault(); (app.querySelector("h1")||app).focus(); });
iniciarTema();
carregar().catch(()=>{ app.innerHTML=`<div class="pagina-cab"><h1>Não foi possível carregar os dados oficiais agora</h1>
  <p>Tente de novo em alguns minutos.</p></div>`; });
