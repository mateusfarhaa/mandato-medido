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
      `Última coleta oficial: ${new Date(col.coletado_em).toLocaleDateString("pt-BR")}.`;
  }catch(e){ /* sem a data da coleta o site continua de pé */ }
  rotear();
}

function cartaoDep(d){
  const selo = EM_EXERCICIO.has(String(d.id)) ? "" : '<span class="selo cinza">fora do mandato</span>';
  return `<a class="dep" href="#/deputado/${d.id}">
    <img src="${esc(d.foto)}" alt="" loading="lazy">
    <div><div class="nome">${esc(d.nome)}</div>
    <div class="meta">${esc(d.partido)} · ${esc(d.uf)} ${selo}</div>
    <div class="meta">Gastou da cota no mandato: ${fmtR$(d.ceap_total)}</div></div></a>`;
}

function telaLista(){
  evento("lista-deputados");
  const partidos=[...new Set(DEPUTADOS.map(d=>d.partido))].sort();
  const ufs=[...new Set(DEPUTADOS.map(d=>d.uf))].sort();
  const refCusto = refDe(custo2026), refCeap = refDe(d=>d.ceap_total);
  app.innerHTML = `
    <h1>Quanto custa um deputado federal?</h1>
    <p class="sub">Quanto cada deputado custa, quantas vezes faltou e quantos
    projetos apresentou. Só números oficiais da Câmara — clique num nome pra ver.</p>
    <div class="kpis">
      <div class="kpi"><div class="rotulo">Um deputado típico custa</div>
        <div class="valor">${fmtR$(refCusto.tipico)}</div>
        <div class="detalhe">em 2026: cota + gabinete + salário + auxílio-moradia de quem recebe. Metade custa menos que isso, metade custa mais.</div></div>
      <div class="kpi"><div class="rotulo">Cota típica no mandato</div>
        <div class="valor">${fmtR$(refCeap.tipico)}</div>
        <div class="detalhe">só a cota parlamentar (CEAP), somando 2023 a 2026.</div></div>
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
    const q=normalizar(document.getElementById("q").value);
    const p=document.getElementById("partido").value, u=document.getElementById("uf").value;
    const lista=DEPUTADOS.filter(d=>(!q||normalizar(d.nome).includes(q))
      &&(!p||d.partido===p)&&(!u||d.uf===u));
    grade.innerHTML=(lista.slice(0,120).map(cartaoDep).join("")
      ||'<p class="nota">Nenhum deputado encontrado.</p>')
      +(lista.length>120?`<p class="nota">Mostrando 120 de ${lista.length} — refine a busca pra ver os outros.</p>`:"");
  };
  for (const id of ["q","partido","uf"])
    document.getElementById(id).addEventListener("input",()=>{evento("busca");desenhar();});
  desenhar();
}

function graficoComparativo(titulo, valor, ref, nome, verbo="Gasta"){
  if (valor==null) return `<div class="comp"><div class="titulo"><b>${titulo}</b>
    <span class="nota">não localizado na fonte oficial</span></div></div>`;
  const teto = Math.max(valor, ref.tipico)*1.08;
  const acima = valor > ref.tipico;
  const dif = Math.abs(valor-ref.tipico);
  return `<div class="comp">
    <div class="titulo"><b>${titulo}</b><span class="valor">${fmtR$(valor)}</span></div>
    <div class="linha-barra"><span class="quem">${esc(nome.split(" ")[0])}</span>
      <div class="trilho"><i class="${acima?"acima":""}" style="width:${100*valor/teto}%"></i></div></div>
    <div class="linha-barra"><span class="quem">deputado típico</span>
      <div class="trilho"><i class="tipico" style="width:${100*ref.tipico/teto}%"></i></div></div>
    <p class="frase">${acima
      ? `<span class="mais">${fmtR$(dif)} a mais</span> que o deputado típico (${fmtR$(ref.tipico)}).`
      : `<span class="menos">${fmtR$(dif)} a menos</span> que o deputado típico (${fmtR$(ref.tipico)}).`}
      ${verbo} mais que <b>${deCada10(ref,valor)} de cada 10</b> deputados —
      é o <b>${Math.min(ref.posicao(valor),ref.total)}º</b> da lista, entre os
      ${ref.total} em exercício com esse dado.</p></div>`;
}

function barraPresenca(titulo, valores, unidade){
  const [pres, just, naoJust] = valores||[];
  const total=(pres||0)+(just||0)+(naoJust||0);
  if(!total) return "";
  const pct=n=>100*(n||0)/total;
  return `<p style="margin:16px 0 8px"><b>${titulo}</b>
    <span class="nota">— ${pres} de ${total} ${unidade}</span></p>
    <div class="empilhada">
      <i style="width:${pct(pres)}%;background:var(--destaque)"></i>
      <i style="width:${pct(just)}%;background:var(--ambar)"></i>
      <i style="width:${pct(naoJust)}%;background:var(--alerta)"></i></div>
    <div class="legenda">
      <span><i class="ponto" style="background:var(--destaque)"></i>presente <b>${pres}</b></span>
      <span><i class="ponto" style="background:var(--ambar)"></i>faltou com justificativa <b>${just}</b></span>
      <span><i class="ponto" style="background:var(--alerta)"></i>faltou sem justificativa <b>${naoJust}</b></span>
    </div>`;
}

function telaPerfil(id){
  evento("perfil-deputado");
  const d=DEPUTADOS.find(x=>String(x.id)===id);
  if(!d){ app.innerHTML="<p>Deputado não encontrado.</p>"; return; }
  const [presencas, just, naoJust] = d.presenca;
  const refCusto=refDe(custo2026), refCeap=refDe(x=>x.ceap_total), refVerba=refDe(verba),
        refFundo=refDe(x=>x.fundo_eleitoral ?? null), refFundo26=refDe(x=>x.fundo_eleitoral_2026 ?? null);
  const prod=Object.entries(d.producao).sort();
  const merito=prod.reduce((a,[,v])=>a+v[0],0);
  const coautoria=prod.reduce((a,[,v])=>a+v[1],0);
  const situacoes=d.situacoes||{};
  const custo=custo2026(d);
  const imovel=d.imovel_funcional?.faz_uso
    ? `<span class="selo">mora em imóvel da Câmara desde ${esc(d.imovel_funcional.desde||"")}</span>` : "";
  const auxV=auxilioValor(d);
  const aux=auxV?`auxílio-moradia de ${fmtR$(auxV)} por mês (entra no custo)`
    :d.auxilio_moradia?"recebe auxílio-moradia (valor não localizado — fora do custo)"
    :"não recebe auxílio-moradia";
  const totalDias=(presencas||0)+(just||0)+(naoJust||0);
  const pct=n=>totalDias?100*(n||0)/totalDias:0;
  const maiorAno=Math.max(1,...prod.map(([,v])=>v[0]));
  app.innerHTML=`
    <div class="perfil-cabeca"><img src="${esc(d.foto)}" alt="">
      <div><h1>${esc(d.nome)}</h1>
      <p class="sub" style="margin:0">${esc(d.partido)} · ${esc(d.uf)} ·
      ${EM_EXERCICIO.has(id)?"deputado em exercício":"fora do mandato"} ${imovel}</p></div></div>
    <div class="kpis">
      <div class="kpi"><div class="rotulo">Custa em 2026</div>
        <div class="valor">${fmtR$(custo)}</div>
        <div class="detalhe">cota + gabinete + salário${auxV?" + auxílio-moradia":""} do ano</div>
        ${custo!=null?`<p class="frase">Gasta mais que <b>${deCada10(refCusto,custo)} de cada 10</b> deputados.</p>`:""}</div>
      <div class="kpi"><div class="rotulo">Foi trabalhar em 2026</div>
        <div class="valor">${presencas==null?"—":presencas+" dias"}</div>
        <div class="detalhe">de ${totalDias||"—"} dias de sessão no plenário</div>
        ${naoJust!=null?`<p class="frase">${naoJust===0
          ? '<span class="menos">Nenhuma falta sem justificativa.</span>'
          : `<span class="mais">${naoJust} falta${naoJust>1?"s":""} sem justificativa.</span>`}</p>`:""}</div>
      <div class="kpi"><div class="rotulo">Projetos apresentados</div>
        <div class="valor">${fmtN(merito)}</div>
        <div class="detalhe">projetos de verdade (PL, PEC…) no mandato, mais ${fmtN(coautoria)} assinados junto com outros</div></div>
    </div>

    <div class="cartao"><h2>Quanto custa, comparado com os outros</h2>
      <p class="explica">A barra cinza é o deputado típico: metade gasta menos que ele, metade gasta mais.</p>
      ${graficoComparativo("Custo total em 2026", custo, refCusto, d.nome)}
      ${graficoComparativo("Cota parlamentar no mandato inteiro (2023–2026)", d.ceap_total, refCeap, d.nome)}
      ${graficoComparativo("Equipe do gabinete em 2026", verba(d), refVerba, d.nome)}
      <p class="nota">Salário: ${fmtR$(salario(d))} por mês (×12 no custo, sem 13º nem descontos) · ${aux}.
      O gasto com a equipe cobre ${d.verba_gabinete_meses?`os ${d.verba_gabinete_meses} meses`:"os meses"} que a Câmara já publicou em 2026 (pode estar parcial).
      Mostramos o valor cheio, sem desconto por estado: quem gasta mais, aparece gastando mais.</p></div>

    <div class="cartao"><h2>Dinheiro da campanha de 2022</h2>
      <p class="explica">Quanto recebeu do fundo eleitoral (dinheiro público que
      o partido repassa pra campanha), segundo a prestação de contas oficial no TSE.</p>
      ${graficoComparativo("Fundo eleitoral recebido em 2022", d.fundo_eleitoral ?? null, refFundo, d.nome, "Recebeu")}
      ${d.total_campanha!=null?`<p class="nota">A campanha inteira arrecadou
        ${fmtR$(d.total_campanha)}${d.fundo_eleitoral!=null&&d.total_campanha>0
          ? ` — o fundo eleitoral foi ${Math.round(100*d.fundo_eleitoral/d.total_campanha)}% disso` : ""}.
        ${d.fundo_partidario>0?`Do fundo partidário (outro dinheiro público) foram ${fmtR$(d.fundo_partidario)}. `:""}
        Fonte: TSE, prestação de contas eleitorais 2022.</p>`:""}
      ${d.fundo_eleitoral_2026!=null?`
      <h3 style="margin-top:20px">E na campanha de 2026</h3>
      ${graficoComparativo("Fundo eleitoral recebido em 2026", d.fundo_eleitoral_2026, refFundo26, d.nome, "Recebeu")}
      <p class="nota">A campanha de 2026 arrecadou ${fmtR$(d.total_campanha_2026)}.
        Fonte: TSE, prestação de contas eleitorais 2026.</p>`
      :`<p class="nota">Sem campanha de 2026 localizada para este deputado
        (não concorreu a deputado federal ou não casamos o nome no TSE).</p>`}
    </div>

    <div class="cartao"><h2>Presença em 2026: plenário e comissões</h2>
      <p class="explica">Atenção ao truque: no plenário, a Câmara só conta os dias
      com votação${totalDias>=90?` — em 2026 foram ${totalDias} dias no ano inteiro`
        :` — para este deputado foram ${totalDias} dias no período dele em 2026 (entrou ou saiu no meio do ano)`},
      e basta registrar presença naquele dia. Nas comissões é onde o trabalho de
      verdade acontece toda semana, então olhe os dois juntos.</p>
      ${barraPresenca("Plenário (dias de votação)", d.presenca, "dias")}
      ${barraPresenca("Comissões (reuniões)", d.comissoes, "reuniões")}
      ${!(d.comissoes||[]).some(v=>v>0)?'<p class="nota">Sem reuniões de comissão registradas para este deputado (não é membro de comissão ou a Câmara não publicou).</p>':""}
    </div>

    <div class="cartao"><h2>Projetos por ano</h2>
      <p class="explica">Só projetos de verdade (lei, PEC…), sem contar requerimento e homenagem.</p>
      <div class="colunas">${[2023,2024,2025,2026].map(ano=>{const v=d.producao[ano]||[0,0];return `
        <div class="coluna"><span class="n">${v[0]}</span>
        <div class="barra-v" style="height:${Math.max(3,100*v[0]/maiorAno)}%"></div>
        <span class="ano">${ano}</span></div>`;}).join("")}</div>
      ${Object.keys(situacoes).length?`<p class="nota">Onde estão hoje os projetos
        que ele apresentou ou assinou junto:
        ${Object.entries(situacoes).sort((a,b)=>b[1]-a[1]).slice(0,5)
          .map(([s,n])=>`${esc(s)} (${n})`).join(" · ")}</p>`:""}
      ${d.outras_producao?`<p class="nota">Fora do número principal (requerimento,
        homenagem etc.): ${Object.entries(d.outras_producao).sort((a,b)=>b[1]-a[1])
          .map(([t,n])=>`${esc(t)} ${n}`).join(" · ")}.</p>`:""}
    </div>
    <p class="nota">Confira na fonte: <a href="${esc(d.fonte)}">cadastro oficial na Câmara</a>
    ${d.pagina_fonte?`· <a href="${esc(d.pagina_fonte)}">página oficial do deputado</a>`:""}</p>`;
}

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
  app.innerHTML=`<h1>Rankings</h1><p class="sub">Os 50 primeiros de cada lista, só deputados em exercício hoje.</p>
    <div class="abas">${Object.keys(criterios).map((c,i)=>
      `<button data-c="${esc(c)}" class="${i===0?"ativa":""}">${esc(c)}</button>`).join("")}</div>
    <div id="tabela"></div>`;
  const desenhar=nome=>{
    const [fn,ordem,filtro,nota]=criterios[nome];
    const linhas=DEPUTADOS.filter(d=>EM_EXERCICIO.has(String(d.id))&&(!filtro||filtro(d)))
      .map(d=>[d,fn(d)]).filter(([,v])=>v!=null)
      .sort((a,b)=>ordem==="desc"?b[1]-a[1]:a[1]-b[1]).slice(0,50);
    const dinheiro = nome.includes("custa")||nome.includes("cota")||nome.includes("fundo");
    const teto = Math.max(1,...linhas.map(([,v])=>v));
    let posicao=0, anterior=null;
    const comPosicao=linhas.map(([d,v],i)=>{
      if(v!==anterior){posicao=i+1;anterior=v;} return [d,v,posicao];});
    document.getElementById("tabela").innerHTML=
      (nota?`<p class="nota">${nota}</p>`:"")+`<table>
      <tr><th></th><th>Deputado</th><th>Partido/UF</th><th class="num">Total</th></tr>
      ${comPosicao.map(([d,v,pos])=>`<tr><td class="pos">${pos}º</td>
        <td><a href="#/deputado/${d.id}">${esc(d.nome)}</a></td>
        <td>${esc(d.partido)}/${esc(d.uf)}</td>
        <td class="num">${nome.includes("comissões")
          ?`${d.comissoes[2]} de ${(d.comissoes[0]||0)+(d.comissoes[1]||0)+(d.comissoes[2]||0)} (${Math.round(v*100)}%)`
          :dinheiro?fmtR$(v):fmtN(v)}
          <div class="mini"><i style="width:${100*v/teto}%"></i></div></td></tr>`).join("")}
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
    <p class="sub">Escolha dois nomes. O número em negrito é o maior dos dois.</p>
    <div class="busca"><select id="a">${opcoes}</select><select id="b">${opcoes}</select></div>
    <div id="resultado"></div>`;
  const desenhar=()=>{
    const ids=[document.getElementById("a").value,document.getElementById("b").value];
    const linhas=[
      ["Custa em 2026",custo2026,fmtR$],
      ["Gastou da cota no mandato",d=>d.ceap_total,fmtR$],
      ["Equipe do gabinete em 2026",verba,fmtR$],
      ["Salário por mês",salario,fmtR$],
      ["Dias presente no plenário em 2026",d=>d.presenca[0],fmtN],
      ["Faltas no plenário com justificativa",d=>d.presenca[1],fmtN],
      ["Faltas no plenário sem justificativa",d=>d.presenca[2],fmtN],
      ["Reuniões de comissão presente",d=>(d.comissoes||[])[0] ?? null,fmtN],
      ["Faltas em comissões com justificativa",d=>(d.comissoes||[])[1] ?? null,fmtN],
      ["Faltas em comissões sem justificativa",d=>(d.comissoes||[])[2] ?? null,fmtN],
      ["Fundo eleitoral recebido em 2022",d=>d.fundo_eleitoral ?? null,fmtR$],
      ["Fundo eleitoral recebido em 2026",d=>d.fundo_eleitoral_2026 ?? null,fmtR$],
      ["Total arrecadado na campanha 2022",d=>d.total_campanha ?? null,fmtR$],
      ["Projetos apresentados",meritoTotal,fmtN],
    ];
    document.getElementById("resultado").innerHTML=`<table>
      <tr><th>Métrica</th>${ids.map(id=>`<th class="num">${esc(DEPUTADOS.find(d=>String(d.id)===id).nome)}</th>`).join("")}</tr>
      ${linhas.map(([r,fn,fmt])=>{
        const vals=ids.map(id=>fn(DEPUTADOS.find(x=>String(x.id)===id)));
        const maior=Math.max(...vals.filter(v=>v!=null));
        return `<tr><td>${r}</td>${vals.map(v=>
          `<td class="num" ${v===maior&&vals[0]!==vals[1]?'style="font-weight:800"':""}>${fmt(v)}</td>`).join("")}</tr>`;}).join("")}
      </table>`;
  };
  document.getElementById("a").onchange=document.getElementById("b").onchange=desenhar;
  document.getElementById("b").selectedIndex=1; desenhar();
}


const NOMES_UF={AC:"Acre",AL:"Alagoas",AP:"Amapá",AM:"Amazonas",BA:"Bahia",CE:"Ceará",
DF:"Distrito Federal",ES:"Espírito Santo",GO:"Goiás",MA:"Maranhão",MT:"Mato Grosso",
MS:"Mato Grosso do Sul",MG:"Minas Gerais",PA:"Pará",PB:"Paraíba",PR:"Paraná",
PE:"Pernambuco",PI:"Piauí",RJ:"Rio de Janeiro",RN:"Rio Grande do Norte",
RS:"Rio Grande do Sul",RO:"Rondônia",RR:"Roraima",SC:"Santa Catarina",SP:"São Paulo",
SE:"Sergipe",TO:"Tocantins"};
// posição aproximada da sigla dentro de cada estado (viewBox 760x757)
const SIGLA_XY={"RO": [210, 310], "AC": [64, 284], "AM": [185, 165], "RR": [236, 59], "PA": [421, 149], "AP": [423, 72], "TO": [504, 287], "MA": [557, 194], "PI": [604, 240], "CE": [667, 207], "RN": [720, 220], "PB": [718, 240], "PE": [699, 263], "AL": [724, 285], "SE": [708, 306], "BA": [624, 345], "MG": [558, 469], "ES": [641, 483], "RJ": [598, 535], "SP": [498, 535], "PR": [438, 580], "SC": [448, 631], "RS": [408, 683], "MS": [372, 496], "MT": [350, 360], "GO": [481, 411], "DF": [507, 410]};

function corMapa(t){ // 0..1 : verde-azulado -> verde -> amarelo -> vermelho
  const paradas=[[18,60,58],[45,212,191],[251,191,36],[248,113,113]];
  const x=Math.min(.999,Math.max(0,t))*3, i=Math.floor(x), f=x-i;
  const c=paradas[i].map((v,j)=>Math.round(v+(paradas[i+1][j]-v)*f));
  return `rgb(${c.join(",")})`;
}

async function telaMapa(){
  evento("mapa");
  if(!window.MAPA_BRASIL){
    await new Promise(ok=>{ const sc=document.createElement("script");
      sc.src="assets/mapa.js"; sc.onload=ok; document.head.appendChild(sc); });
  }
  const metricas={
    "Quanto custa um deputado típico em 2026":[custo2026,fmtR$],
    "Cota típica no mandato":[d=>d.ceap_total,fmtR$],
    "Fundo eleitoral típico em 2022":[d=>d.fundo_eleitoral ?? null,fmtR$],
    "Faltas em comissões (típico)":[d=>(d.comissoes||[])[2] ?? null,fmtN],
    "Projetos apresentados (típico)":[meritoTotal,fmtN],
  };
  app.innerHTML=`<h1>O Brasil no mapa</h1>
    <p class="sub">Escolha o que medir e clique num estado. A cor mostra o
    deputado típico de cada estado — quanto mais vermelho, maior o número.</p>
    <div class="abas">${Object.keys(metricas).map((c,i)=>
      `<button data-c="${esc(c)}" class="${i===0?"ativa":""}">${esc(c)}</button>`).join("")}</div>
    <div class="mapa-wrap">
      <div><div id="mapa"></div>
        <div class="legenda-mapa"><span>menor</span><div class="gradiente"></div><span>maior</span></div></div>
      <div class="painel-uf" id="painel"></div>
    </div>`;
  let metricaAtual=Object.keys(metricas)[0], ufAtual=null;
  const valoresUF=()=>{
    const [fn]=metricas[metricaAtual], porUF={};
    for(const d of DEPUTADOS){
      if(!d.em_exercicio) continue;
      const v=fn(d); if(v==null) continue;
      (porUF[d.uf]=porUF[d.uf]||[]).push(v);
    }
    const saida={};
    for(const [uf,xs] of Object.entries(porUF))
      saida[uf]={valor:mediana(xs), n:xs.length};
    return saida;
  };
  const desenharPainel=()=>{
    const painel=document.getElementById("painel");
    if(!ufAtual){ painel.innerHTML=`<h2>Clique num estado</h2>
      <p class="nota">Você vê os números dos deputados de lá e quem são eles.</p>`; return; }
    const deps=DEPUTADOS.filter(d=>d.uf===ufAtual&&d.em_exercicio);
    const tipico=fn=>{ const xs=deps.map(fn).filter(v=>v!=null);
      return xs.length?mediana(xs):null; };
    const linhas=[
      ["Deputados em exercício",deps.length,fmtN],
      ["Custo típico em 2026",tipico(custo2026),fmtR$],
      ["Cota típica no mandato",tipico(d=>d.ceap_total),fmtR$],
      ["Fundo eleitoral típico 2022",tipico(d=>d.fundo_eleitoral ?? null),fmtR$],
      ["Faltas em comissões (típico)",tipico(d=>(d.comissoes||[])[2] ?? null),fmtN],
      ["Projetos apresentados (típico)",tipico(meritoTotal),fmtN],
    ];
    painel.innerHTML=`<h2>${NOMES_UF[ufAtual]} <span class="nota">(${ufAtual})</span></h2>
      ${linhas.map(([r,v,fmt])=>`<div class="linha"><span>${r}</span><b>${fmt(v)}</b></div>`).join("")}
      <p style="margin:16px 0 8px"><b>Quem são</b></p>
      ${deps.sort((a,b)=>a.nome.localeCompare(b.nome)).map(d=>
        `<div class="linha"><a href="#/deputado/${d.id}">${esc(d.nome)}</a>
         <span class="nota">${esc(d.partido)}</span></div>`).join("")}`;
  };
  const desenharMapa=()=>{
    const valores=valoresUF();
    const xs=Object.values(valores).map(v=>v.valor);
    const min=Math.min(...xs), max=Math.max(...xs);
    const [,fmt]=metricas[metricaAtual];
    document.getElementById("mapa").innerHTML=`
      <svg class="mapa-svg" viewBox="0 0 ${MAPA_BRASIL.largura} ${MAPA_BRASIL.altura}"
           role="img" aria-label="Mapa do Brasil por estado">
      ${Object.entries(MAPA_BRASIL.caminhos).map(([uf,d])=>{
        const v=valores[uf];
        const t=v?(v.valor-min)/((max-min)||1):0;
        return `<path d="${d}" data-uf="${uf}" fill="${v?corMapa(t):"#1c2636"}"
          class="${uf===ufAtual?"selecionado":""}" tabindex="0" role="button"
          aria-label="${NOMES_UF[uf]}: ${v?fmt(v.valor):"sem dados"}">
          <title>${NOMES_UF[uf]}: ${v?fmt(v.valor):"sem dados"}</title></path>`;}).join("")}
      ${Object.entries(SIGLA_XY).map(([uf,[x,y]])=>
        `<text x="${x}" y="${y}">${uf}</text>`).join("")}
      </svg>`;
    document.querySelectorAll("#mapa path").forEach(p=>{
      const escolher=()=>{ufAtual=p.dataset.uf; evento("mapa-estado");
        desenharMapa(); desenharPainel();};
      p.onclick=escolher;
      p.onkeydown=ev=>{if(ev.key==="Enter"||ev.key===" "){ev.preventDefault();escolher();}};
    });
  };
  document.querySelectorAll(".abas button").forEach(b=>b.onclick=()=>{
    document.querySelectorAll(".abas button").forEach(x=>x.classList.remove("ativa"));
    b.classList.add("ativa"); metricaAtual=b.dataset.c; evento("mapa-metrica");
    desenharMapa();});
  desenharMapa(); desenharPainel();
}


let ESTADUAL=null;
async function carregarEstadual(){
  if(ESTADUAL) return ESTADUAL;
  try{ ESTADUAL=await (await fetch("ingestao/dados/estadual.json")).json(); }
  catch(e){ ESTADUAL={}; }
  return ESTADUAL;
}
const seletorEsfera=ativa=>`<div class="esferas">
  <a href="#/" class="${ativa==="federal"?"ativa":""}">Deputados federais</a>
  <a href="#/estadual" class="${ativa==="estadual"?"ativa":""}">Deputados estaduais</a>
  <a href="#/municipal" class="${ativa==="municipal"?"ativa":""}">Prefeitos e vereadores</a>
</div>`;

const ESTADOS_SEM_DADO={
  AC:"a verba fica dentro da folha agregada, sem separar por deputado",
  MT:"paga a verba em lote, sem separar por deputado",
};
// Auditoria de 29/12/2026: estes números estão errados ou congelados.
// RJ/DF/RS têm o valor escondido até corrigir e validar. RN validou em 30/12/2026.
const ESTADOS_EM_REVISAO={
  RJ:"a gente somou o campo errado da fonte oficial e o total saiu inflado",
  DF:"a fonte oficial em arquivo aberto está incompleta (faltam distritais)",
};
const REVISAO_GRAVE=new Set(["RJ","DF"]);
const ESTADOS_MANUAIS=new Set(["AP","MA","RS"]); // portal bloqueia coleta automática
const ESTADOS_NOTAS={
  RR:"Quase todos os deputados ficam no teto de R$ 50 mil/mês — o ranking discrimina pouco.",
  AM:"O ano é o do pagamento, não o da despesa: pagamento atrasado cai no ano seguinte.",
  ES:"A série oficial só começa em agosto de 2024.",
};
const avisoRevisao=uf=>ESTADOS_EM_REVISAO[uf]?`<div class="aviso-revisao">
  <b>Número em revisão.</b> Neste estado, ${ESTADOS_EM_REVISAO[uf]}.
  ${REVISAO_GRAVE.has(uf)?"Por isso a gente escondeu os valores até corrigir — número errado a gente não mostra como se fosse certo."
    :"Use com cuidado até a coleta voltar."}</div>`:"";
const baseTipicoEstadual=e=>{
  const completos=e.deputados.filter(d=>anosDoDeputado(d).length>=4);
  return completos.length>=5?completos:e.deputados;
};
const dataColeta=e=>e.coletado_em
  ?`Atualizado em ${new Date(e.coletado_em).toLocaleDateString("pt-BR")}.`
  :"Sem data de coleta registrada (coleta manual ou anterior a esta marcação).";
const anosDoDeputado=d=>Object.keys(d.verba_ano||{}).sort();
function periodoTexto(uf,d){
  const anos=anosDoDeputado(d);
  if(uf==="ES") return "série oficial só começa em agosto de 2024 — não é o mandato inteiro";
  if(anos.length>=4) return "de 2023 a 2026, reembolsos da assembleia";
  return `só tem dado de ${anos.join(", ")} (${anos.length} de 4 anos) — não é o mandato inteiro`;
}
const AVISO_COMPARABILIDADE=`<p class="sub">Aqui entra <b>só a verba da assembleia</b>
  (sem salário e sem equipe do gabinete) e cada estado tem sua regra e seu teto:
  <b>não dá pra comparar um estado com o outro</b>, nem com o custo do deputado
  federal, como se fosse a mesma coisa.</p>`;
async function telaEstadual(){
  evento("estadual");
  const dados=await carregarEstadual();
  const ligados=Object.values(dados).sort((a,b)=>a.uf.localeCompare(b.uf));
  const semDado=Object.keys(NOMES_UF).filter(uf=>!dados[uf]).sort();
  app.innerHTML=`${seletorEsfera("estadual")}
    <h1>Deputados estaduais, estado a estado</h1>
    <p class="sub">Cada assembleia publica do seu jeito. A gente liga um estado
    de cada vez, só com fonte oficial — onde a assembleia não publica em
    formato utilizável, a gente diz isso em vez de inventar número.</p>
    ${AVISO_COMPARABILIDADE}
    <div class="grade">
    ${ligados.map(e=>`<a class="estado-card" href="#/estadual/${e.uf}">
      <h3>${NOMES_UF[e.uf]} <span class="nota">(${e.uf})</span></h3>
      <p class="nota">${e.casa}</p>
      <p><b>${e.deputados.length}</b> deputados medidos</p>
      ${REVISAO_GRAVE.has(e.uf)
        ?`<p class="nota selo-revisao">número em revisão — valor escondido até corrigir</p>`
        :`<p class="nota">${esc(e.rotulo_verba)}: deputado típico
          <b>${fmtR$(mediana(baseTipicoEstadual(e).map(d=>d.verba_total)))}</b> no mandato</p>
          ${ESTADOS_EM_REVISAO[e.uf]?`<p class="nota selo-revisao">coleta travada — número pode estar velho</p>`:""}`}
      <p class="nota">${dataColeta(e)}</p>
    </a>`).join("")}
    </div>
    <h2 style="margin-top:32px">Estados sem número pra mostrar</h2>
    <p class="sub">Não é falta de vontade: é o que cada assembleia publica.
    Quando a fonte melhorar, o estado entra.</p>
    <div class="grade">
    ${semDado.map(uf=>`<div class="estado-card">
      <h3>${NOMES_UF[uf]} <span class="nota">(${uf})</span></h3>
      <p class="nota">${ESTADOS_SEM_DADO[uf]||"ainda não ligado"}</p>
    </div>`).join("")}
    </div>`;
}

async function telaEstado(uf){
  evento("estadual-estado");
  const dados=await carregarEstadual();
  const e=dados[uf];
  if(!e){ app.innerHTML=`${seletorEsfera("estadual")}<h1>${NOMES_UF[uf]||uf}</h1>
    <p class="sub">Este estado ainda não está ligado: ou a assembleia não
    publica os dados em formato utilizável, ou a gente ainda não chegou nele.</p>`; return; }
  const tipico=mediana(baseTipicoEstadual(e).map(d=>d.verba_total));
  const ordenados=[...e.deputados].sort((a,b)=>b.verba_total-a.verba_total);
  const max=ordenados[0]?.verba_total||1;
  const grave=REVISAO_GRAVE.has(uf);
  app.innerHTML=`${seletorEsfera("estadual")}
    <h1>Deputados estaduais de ${NOMES_UF[uf]}</h1>
    ${avisoRevisao(uf)}
    <p class="sub">${e.casa}. ${esc(e.rotulo_verba)} de 2023 a 2026${grave?"":", do maior pro menor"}.
    ${grave?"":`O deputado típico (entre quem tem dado dos 4 anos) usou <b>${fmtR$(tipico)}</b>.`}
    Fonte: ${esc(e.fonte)}. ${dataColeta(e)}
    ${ESTADOS_MANUAIS.has(uf)?"Este estado é coletado à mão, porque o portal bloqueia a coleta automática.":""}</p>
    ${ESTADOS_NOTAS[uf]?`<p class="sub">${ESTADOS_NOTAS[uf]}</p>`:""}
    ${AVISO_COMPARABILIDADE}
    <input class="busca" id="busca-est" type="search" placeholder="Buscar pelo nome…">
    <div id="lista-est"></div>`;
  const desenhar=q=>{
    const lista=ordenados.filter(d=>normalizar(d.nome).includes(normalizar(q||"")));
    document.getElementById("lista-est").innerHTML=lista.map((d,i)=>`
      <a class="linha-ranking" href="#/estadual/${uf}/${d.id}">
        <span class="pos">${grave?"–":ordenados.indexOf(d)+1}</span>
        <span class="nome">${esc(d.nome)} <span class="nota">${esc(d.partido||"")}</span>
          ${anosDoDeputado(d).length<4?`<span class="nota">(dado de ${anosDoDeputado(d).length} de 4 anos)</span>`:""}
          ${grave?"":`<span class="mini-barra"><span style="width:${Math.max(2,d.verba_total/max*100)}%"></span></span>`}</span>
        <b>${grave?"em revisão":fmtR$(d.verba_total)}</b>
      </a>`).join("")||`<p class="nota">Ninguém com esse nome.</p>`;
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
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto" role="img">
    ${ticks.map(v=>`
      <line x1="${P}" x2="${W-PR}" y1="${y(v)}" y2="${y(v)}" stroke="rgba(148,163,184,.18)"/>
      <text x="${P-10}" y="${y(v)+5}" text-anchor="end" fill="#8fa3bf" font-size="13">${rotulo(v)}</text>`).join("")}
    <line x1="${P}" x2="${P}" y1="${PT}" y2="${H-PB}" stroke="rgba(148,163,184,.45)"/>
    <line x1="${P}" x2="${W-PR}" y1="${H-PB}" y2="${H-PB}" stroke="rgba(148,163,184,.45)"/>
    ${series.map(s=>{
      const segmentos=[]; let atual=[];
      anos.forEach((a,i)=>{ if(s.valores[a]!=null) atual.push(`${x(i)},${y(s.valores[a])}`);
        else if(atual.length){segmentos.push(atual);atual=[];} });
      if(atual.length) segmentos.push(atual);
      return segmentos.filter(seg=>seg.length>1).map(seg=>
        `<polyline points="${seg.join(" ")}" fill="none" stroke="${s.cor}"
          stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>`).join("");
    }).join("")}
    ${series.map(s=>anos.map((a,i)=>s.valores[a]==null?"":`
      <circle cx="${x(i)}" cy="${y(s.valores[a])}" r="4.5" fill="#0b1220" stroke="${s.cor}" stroke-width="3">
      <title>${s.rotulo} ${a}: ${fmtR$(s.valores[a])}</title></circle>`).join("")).join("")}
    ${anos.map((a,i)=>`<text x="${x(i)}" y="${H-14}" text-anchor="middle" fill="#8fa3bf" font-size="14">${a}</text>`).join("")}
    ${anos.map((a,i)=>{
      const largura=150, altura=26+series.length*20;
      const bx=Math.min(Math.max(x(i)-largura/2,P),W-PR-largura);
      return `<g class="ponto-hover">
      <rect x="${x(i)-(W-P-PR)/Math.max(1,anos.length-1)/2}" y="${PT}" width="${(W-P-PR)/Math.max(1,anos.length-1)}" height="${H-PT-PB}" fill="transparent"/>
      <line class="guia" x1="${x(i)}" x2="${x(i)}" y1="${PT}" y2="${H-PB}" stroke="rgba(229,237,247,.5)" stroke-dasharray="4 4"/>
      <g class="caixa">
        <rect x="${bx}" y="${PT+4}" width="${largura}" height="${altura}" rx="8" fill="#0f1b2d" stroke="rgba(148,163,184,.5)"/>
        <text x="${bx+12}" y="${PT+24}" fill="#e5edf7" font-size="14" font-weight="700">${a}</text>
        ${series.map((sr,j)=>`<circle cx="${bx+16}" cy="${PT+42+j*20}" r="4" fill="${sr.cor}"/>
          <text x="${bx+28}" y="${PT+47+j*20}" fill="#e5edf7" font-size="13">${sr.valores[a]!=null?fmtR$(sr.valores[a]):"—"}</text>`).join("")}
      </g></g>`;}).join("")}
  </svg>
  <style>.ponto-hover .guia,.ponto-hover .caixa{opacity:0;pointer-events:none;transition:opacity .12s}
  .ponto-hover:hover .guia,.ponto-hover:hover .caixa{opacity:1}</style>
  <p class="nota" style="display:flex;gap:18px;flex-wrap:wrap">${series.map(s=>
    `<span><span style="display:inline-block;width:22px;height:3px;background:${s.cor};vertical-align:middle;margin-right:6px"></span>${esc(s.rotulo)}</span>`).join("")}</p>`;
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
  if(!d){ app.innerHTML=`<p>Deputado não localizado.</p>`; return; }
  const base=baseTipicoEstadual(e);
  const valores=base.map(x=>x.verba_total);
  const tipico=mediana(valores);
  const acima=valores.filter(v=>v<d.verba_total).length;
  const deCada10=Math.min(9,Math.round(acima/valores.length*10));
  const anos=Object.entries(d.verba_ano).sort();
  const maxAno=Math.max(...anos.map(([,v])=>v),1);
  const posicao=[...valores].sort((a,b)=>b-a).indexOf(d.verba_total)+1;
  const meses=anos.length*12;
  app.innerHTML=`${seletorEsfera("estadual")}
    <p><a href="#/estadual/${uf}">← Deputados de ${NOMES_UF[uf]}</a></p>
    <h1>${esc(d.nome)}</h1>
    <p class="sub">Deputado estadual${d.partido?` · ${esc(d.partido)}`:""} · ${NOMES_UF[uf]} (${uf}) · ${esc(e.casa)}</p>
    ${avisoRevisao(uf)}
    ${REVISAO_GRAVE.has(uf)?`<p class="sub">Os valores deste estado ficam escondidos até a gente corrigir a coleta. ${dataColeta(e)}</p>`:`
    <div class="kpis">
      <div class="kpi"><div class="rotulo">${esc(e.rotulo_verba)} no mandato</div>
        <div class="valor">${fmtR$(d.verba_total)}</div>
        <div class="detalhe">${periodoTexto(uf,d)}</div>
        <p class="frase">Usou mais que <b>${deCada10} de cada 10</b> deputados de ${NOMES_UF[uf]} com dado dos 4 anos.</p></div>
      <div class="kpi"><div class="rotulo">Posição no estado</div>
        <div class="valor">${posicao}º <span style="font-size:16px;color:var(--muted)">de ${valores.length}</span></div>
        <div class="detalhe">do que mais usou pro que menos usou</div>
        <p class="frase">O deputado típico (4 anos de dado) usou <b>${fmtR$(tipico)}</b>.</p></div>
      <div class="kpi"><div class="rotulo">Por mês, em média</div>
        <div class="valor">${fmtR$(d.verba_total/meses)}</div>
        <div class="detalhe">total do mandato dividido por ${meses} meses</div></div>
    </div>
    <div class="cartao"><h2>Comparado com os outros de ${NOMES_UF[uf]}</h2>
      <p class="explica">A barra cinza é o deputado típico: metade usa menos que ele, metade usa mais.</p>
      <div class="grafico">
        <div class="barra-linha"><span>${esc(d.nome.split(" ").slice(0,2).join(" "))}</span>
          <div class="barra"><div style="width:${Math.min(100,d.verba_total/Math.max(...valores)*100)}%"></div></div>
          <b>${fmtR$(d.verba_total)}</b></div>
        <div class="barra-linha"><span>Deputado típico</span>
          <div class="barra cinza"><div style="width:${Math.min(100,tipico/Math.max(...valores)*100)}%"></div></div>
          <b>${fmtR$(tipico)}</b></div>
      </div>
    </div>
    <div class="cartao"><h2>Ano a ano</h2>
      ${graficoLinha([
        {rotulo:d.nome.split(" ").slice(0,2).join(" "),cor:"#2dd4bf",valores:d.verba_ano},
        {rotulo:`Média de ${NOMES_UF[uf]}`,cor:"#fbbf24",valores:mediaPorAno(e.deputados)},
        {rotulo:"Média do Brasil (estados medidos)",cor:"#94a3b8",
         valores:mediaPorAno(Object.values(dados).filter(x=>!REVISAO_GRAVE.has(x.uf)).flatMap(x=>x.deputados))},
      ])}
      <p class="nota">A linha cinza mistura estados com regras e tetos diferentes
      (e períodos diferentes, como o ES, que só tem dado de ago/2024 em diante) —
      serve de referência grossa, não de comparação justa. Estados em revisão
      (RJ, DF, RS) ficam fora dela.</p>
      ${ESTADOS_NOTAS[uf]?`<p class="nota">${ESTADOS_NOTAS[uf]}</p>`:""}
      <p class="nota">Fonte oficial: ${esc(e.fonte)}. ${dataColeta(e)}
      <a href="${d.fonte}" target="_blank" rel="noopener">${e.deputados.some(x=>x.fonte!==d.fonte)
        ?"Conferir na fonte oficial":"Página da fonte oficial (consulta geral da casa)"}</a></p>
    </div>`}`;
}


let MUNICIPAL=null; const MUNICIPAL_UF={};
async function carregarMunicipal(){
  if(MUNICIPAL) return MUNICIPAL;
  MUNICIPAL=await (await fetch("ingestao/dados/municipal/indice.json")).json();
  return MUNICIPAL;
}
const AVISO_MUNICIPAL=`<p class="sub">Quem é prefeito e vereador vem da eleição de 2024
  (TSE): se um suplente assumiu depois, aqui ainda aparece o eleito.
  O custo é o da <b>câmara inteira</b> no ano (SICONFI/Tesouro), dividido por
  habitante e por vereador só pra comparar cidades — <b>não é o gasto de cada
  vereador</b>. Salário e verba por pessoa não têm fonte nacional: entram depois,
  estado a estado e cidade a cidade.</p>`;
const linhaCidade=m=>`<a class="linha-ranking" href="#/municipal/${m.uf}/${m.cod_ibge}">
  <span class="nome"><b>${esc(m.nome)}/${m.uf}</b>
  <span class="nota">· ${fmtN(m.populacao)} hab. · prefeito ${esc(m.prefeito?.nome_urna||"não localizado")}</span></span>
  <span><b>${m.custo_por_habitante!=null?fmtR$(m.custo_por_habitante)+"/hab.":"sem custo"}</b>
  <span class="nota">${m.custo_por_vereador!=null?"· "+fmtR$(m.custo_por_vereador)+"/vereador":""}</span></span></a>`;
async function telaMunicipal(){
  evento("municipal");
  const dados=await carregarMunicipal();
  const muns=dados.municipios;
  const comCusto=muns.filter(m=>m.custo_por_habitante!=null&&m.ano_recente===2025);
  const tipicoHab=mediana(comCusto.map(m=>m.custo_por_habitante));
  const ordenado=[...comCusto].sort((a,b)=>b.custo_por_habitante-a.custo_por_habitante);
  app.innerHTML=`${seletorEsfera("municipal")}
    <h1>Prefeitos e vereadores, cidade a cidade</h1>
    ${AVISO_MUNICIPAL}
    <div class="kpis">
      <div class="kpi"><div class="rotulo">Câmara típica custa</div>
        <div class="valor">${fmtR$(tipicoHab)}</div>
        <div class="detalhe">por habitante em 2025. Metade das cidades custa menos que isso, metade custa mais.</div></div>
      <div class="kpi"><div class="rotulo">Cidades medidas</div>
        <div class="valor">${fmtN(muns.length)}</div>
        <div class="detalhe">${fmtN(comCusto.length)} com custo da câmara de 2025 publicado no SICONFI.</div></div>
      <div class="kpi"><div class="rotulo">Vereadores eleitos</div>
        <div class="valor">${fmtN(muns.reduce((a,m)=>a+m.n_vereadores,0))}</div>
        <div class="detalhe">na eleição de 2024, segundo o TSE.</div></div>
    </div>
    <div class="busca"><input id="busca-cidade" type="search"
      placeholder="Buscar cidade ou prefeito…" aria-label="Buscar cidade"></div>
    <div id="resultado-cidades"></div>
    <h2 style="margin-top:36px">Câmara mais cara por habitante (2025)</h2>
    <p class="sub">Cidade pequena tem custo fixo de câmara dividido por pouca gente:
    o topo é quase sempre cidadezinha. Por isso mostramos os dois lados.</p>
    ${ordenado.slice(0,10).map(linhaCidade).join("")}
    <h2 style="margin-top:28px">Câmara mais barata por habitante (2025)</h2>
    ${ordenado.slice(-10).reverse().map(linhaCidade).join("")}`;
  const desenhar=()=>{
    const q=normalizar(document.getElementById("busca-cidade").value.trim());
    const alvo=document.getElementById("resultado-cidades");
    if(q.length<2){ alvo.innerHTML=""; return; }
    const achados=muns.filter(m=>normalizar(m.nome).includes(q)
      ||normalizar(m.prefeito?.nome_urna||"").includes(q)).slice(0,30);
    alvo.innerHTML=achados.length?achados.map(linhaCidade).join("")
      :`<p class="nota">Nenhuma cidade encontrada.</p>`;
  };
  document.getElementById("busca-cidade").addEventListener("input",()=>{evento("busca-municipal");desenhar();});
}
const detalhePolitico=p=>`
  <p>Fundo eleitoral 2024: <b>${p.sem_receita_localizada?"sem receita localizada":fmtR$(p.fundo_eleitoral_2024)}</b>
  ${p.total_campanha_2024!=null?`<span class="nota">· campanha total ${fmtR$(p.total_campanha_2024)}</span>`:""}</p>
  <p>Bens declarados na eleição: <b>${p.sem_bens?"nenhum bem declarado":fmtR$(p.bens_total)}</b></p>
  ${p.bens_itens?.length?`<p class="nota">${p.bens_itens.map(b=>`${esc(b.tipo)}: ${fmtR$(b.valor)}`).join(" · ")}</p>`:""}`;
const cartaoPolitico=(titulo,p)=>!p?`<div class="cartao"><h2>${titulo}</h2>
  <p class="nota">Sem eleito registrado no arquivo do TSE (cassação ou recontagem
  pendente na geração do arquivo). A gente não inventa nome.</p></div>`
  :`<div class="cartao"><h2>${titulo}: ${esc(p.nome_urna)} <span class="nota">(${esc(p.partido)})</span></h2>
  <p class="nota">${esc(p.nome)}</p>${detalhePolitico(p)}</div>`;
async function telaCidade(uf,cod){
  evento("municipal-cidade");
  if(!MUNICIPAL_UF[uf])
    MUNICIPAL_UF[uf]=await (await fetch(`ingestao/dados/municipal/${uf.toLowerCase()}.json`)).json();
  const m=MUNICIPAL_UF[uf].municipios.find(x=>x.cod_ibge===cod);
  if(!m){ app.innerHTML=`${seletorEsfera("municipal")}<p>Cidade não encontrada.</p>`; return; }
  const anos=Object.entries(m.siconfi_anos||{}).sort();
  const recente=anos.length?anos[anos.length-1]:null;
  app.innerHTML=`${seletorEsfera("municipal")}
    <p><a href="#/municipal">← Prefeitos e vereadores</a></p>
    <h1>${esc(m.nome)}/${m.uf}</h1>
    <p class="sub">${fmtN(m.populacao)} habitantes · ${m.vereadores.length} vereadores eleitos em 2024</p>
    <div class="kpis">
      <div class="kpi"><div class="rotulo">Câmara em ${recente?recente[0]:"—"}</div>
        <div class="valor">${recente?fmtR$(recente[1].camara):"não entregue"}</div>
        <div class="detalhe">custo da câmara inteira no ano, despesas pagas (SICONFI).</div></div>
      <div class="kpi"><div class="rotulo">Por habitante</div>
        <div class="valor">${recente?fmtR$(recente[1].camara/m.populacao):"—"}</div>
        <div class="detalhe">média pra comparar cidades, não é o gasto de cada vereador.</div></div>
      <div class="kpi"><div class="rotulo">Por vereador (média)</div>
        <div class="valor">${recente&&m.vereadores.length?fmtR$(recente[1].camara/m.vereadores.length):"—"}</div>
        <div class="detalhe">câmara inteira dividida pelo número de vereadores eleitos.</div></div>
    </div>
    ${cartaoPolitico("Prefeito",m.prefeito)}
    ${cartaoPolitico("Vice",m.vice)}
    <div class="cartao"><h2>Custo da câmara ano a ano</h2>
    ${anos.length?anos.map(([ano,a])=>`<p>${ano}: <b>${fmtR$(a.camara)}</b>
      <span class="nota">· ${fmtR$(a.camara/m.populacao)} por habitante</span></p>`).join("")
      :`<p class="nota">A cidade não entregou a prestação ao Tesouro (SICONFI) — sem número, sem chute.</p>`}
    <p class="nota">Fonte: SICONFI/Tesouro Nacional, despesas pagas da função Legislativa.</p></div>
    <h2 style="margin-top:36px">Vereadores eleitos em 2024</h2>
    <p class="sub">Fundo eleitoral e bens declarados vêm do TSE. Clique não abre perfil:
    salário e verba por vereador ainda não têm fonte nacional.</p>
    ${m.vereadores.length?`<div class="grade">${m.vereadores.map(v=>`
      <div class="estado-card"><h3>${esc(v.nome_urna)}</h3>
      <p class="nota">${esc(v.partido)} · ${esc(v.nome)}</p>
      <p>Fundo 2024: <b>${v.sem_receita_localizada?"sem receita localizada":fmtR$(v.fundo_eleitoral_2024)}</b></p>
      <p>Bens declarados: <b>${v.sem_bens?"nenhum":fmtR$(v.bens_total)}</b></p></div>`).join("")}</div>`
      :`<p class="nota">Sem vereadores eleitos registrados no arquivo do TSE.</p>`}
    ${AVISO_MUNICIPAL}`;
}

function telaMetodologia(){
  evento("metodologia");
  app.innerHTML=`<h1>Como a gente mede</h1>
  <div class="cartao">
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
    barra cinza compara.</p>
    <p><strong>Fundo eleitoral</strong> vem da prestação de contas oficial do
    TSE, das eleições de 2022 (a que elegeu esta legislatura) e de 2026: é
    quanto cada deputado declarou ter recebido do fundo público de campanha.
    Quem não casamos com segurança no cadastro do TSE, ou não concorreu a
    deputado federal naquela eleição, aparece sem número — a gente não chuta.</p>
    <p><strong>Estadual é só a verba da assembleia</strong> (sem salário e sem
    equipe do gabinete), e cada estado tem sua regra e seu teto: não dá pra
    comparar um estado com o outro, nem com o custo federal, como se fosse a
    mesma coisa. Nem todo deputado tem dado dos 4 anos — suplente e quem saiu
    no meio aparecem com o período que têm, avisado no perfil. O Espírito
    Santo só tem série oficial de agosto de 2024 em diante.</p>
    <p><strong>Estados em revisão:</strong> numa auditoria em 29/12/2026 a gente
    achou erro no número do RJ e do DF. Os dois ficam com o valor
    escondido até corrigir e validar a coleta nova.
    AC e MT não publicam a verba por deputado, então ficam sem número.</p>
    <p><strong>Municipal é foto da eleição + custo da câmara.</strong> Prefeito,
    vice e vereadores são os eleitos em 2024 no arquivo oficial do TSE (com
    eleições suplementares até a geração do arquivo); suplente que assumiu
    depois não aparece. Fundo eleitoral e bens declarados vêm do mesmo TSE.
    O custo da câmara é a despesa paga da função Legislativa no SICONFI
    (Tesouro), ano a ano — em São Paulo e Rio de Janeiro sem o tribunal de
    contas do município. Dividido por habitante e por vereador é só média
    pra comparar cidades, não o gasto de cada vereador. Cidade que não
    entregou a prestação ao Tesouro fica sem número. Salário e verba por
    pessoa não têm fonte nacional e entram depois.</p>
    <p>Os dados federais e de 21 estados são recolhidos todo dia, direto da
    fonte. AP, MA e RS são coletados à mão, porque o portal bloqueia a coleta
    automática — a data da última coleta aparece em cada estado. Se uma coleta
    falhar, a gente mantém o dado anterior e marca a falha, em vez de publicar
    número parcial como se fosse total.
    Última coleta federal: ${esc(COLETA.coletado_em||"não registrada")}.</p>
  </div>`;
}

function rotear(){
  const rota=location.hash.replace(/^#/,"")||"/";
  if (rota==="/") telaLista();
  else if (rota.startsWith("/deputado/")) telaPerfil(rota.split("/")[2]);
  else if (rota==="/rankings") telaRankings();
  else if (rota==="/comparar") telaComparar();
  else if (rota==="/mapa") telaMapa();
  else if (rota==="/estadual") telaEstadual();
  else if (rota.startsWith("/estadual/")){
    const [, , uf, id]=rota.split("/");
    if(id) telaDeputadoEstadual(uf,id); else telaEstado(uf);
  }
  else if (rota==="/municipal") telaMunicipal();
  else if (rota.startsWith("/municipal/")){
    const [, , uf, cod]=rota.split("/");
    telaCidade(uf,cod);
  }
  else if (rota==="/metodologia") telaMetodologia();
  else telaLista();
  window.scrollTo(0,0);
}
window.addEventListener("hashchange",rotear);
carregar().catch(()=>{ app.innerHTML="<p>Não foi possível carregar os dados oficiais agora.</p>"; });
