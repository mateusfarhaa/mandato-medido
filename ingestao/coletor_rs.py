#!/usr/bin/env python3
"""RS — gastos parlamentares ALRS. Portal bloqueia IP estrangeiro; roda no
PC do Mateus (IP BR). Fluxo mapeado do JS parlamentares-gastos.js:
GET /ajax-gastosParlamentaresListarMes?ano= -> {lista:[{mes,nomeMes}]}
GET /ajax-gastosParlamentaresListarGabinete?ano=&mes=
    -> {lista:[{codProponente,nomeCota}]}
GET /parlamentares/gastos/pesquisa?ano=&mes=&solicitante=cod
    -> linhas .contratos-ativos__row; secao "4- Despesas do Mes" com Total.
Solicitante e obrigatorio (sem ele, 0/48 meses)."""
import html as html_mod, json, re, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from estadual import ANOS, _montar, _valor_br
BASE = "https://transparencia.al.rs.gov.br"
def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0",
                                               "X-Requested-With": "XMLHttpRequest"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
def _lista(url):
    try:
        dados = json.loads(_get(url))
    except Exception:
        return []
    lista = dados.get("lista") if isinstance(dados, dict) else dados
    return lista if isinstance(lista, list) else []
def _nome(bruto):
    nome = re.sub(r"^(gabinete|dep\.?|deputad[oa])\s+(d[oa]\s+)?", "",
                  str(bruto).strip(), flags=re.I)
    return re.sub(r"\s+", " ", nome).strip().title()
def _total(pagina):
    """Total das despesas do mes: soma das linhas da secao 4 (sem a linha
    Total); sem linhas, o valor apos o rotulo Total da secao."""
    secao = re.search(r"Despesas do M[êe]s", pagina, re.I)
    trecho = pagina[secao.start():] if secao else pagina
    soma = 0.0
    for linha in re.findall(
            r'class="[^"]*contratos-ativos__row[^"]*"[^>]*>(.*?)'
            r'(?=class="[^"]*contratos-ativos__row|</section>|</table>|$)',
            trecho, re.S | re.I):
        texto = re.sub(r"\s+", " ", html_mod.unescape(
            re.sub(r"<[^>]+>", " ", linha))).strip()
        if re.search(r"\btotal\b", texto, re.I):
            continue
        valores = re.findall(r"R\$\s*([\d.]+,\d{2})", texto)
        if valores:
            soma += _valor_br(valores[-1])
    if soma > 0:
        return soma
    texto = re.sub(r"\s+", " ", html_mod.unescape(
        re.sub(r"<[^>]+>", " ", trecho)))
    m = re.search(r"\bTotal\b[^R]{0,40}R\$\s*([\d.]+,\d{2})", texto, re.I)
    return _valor_br(m.group(1)) if m else 0.0
def coletar_rs():
    jobs = []
    for ano in ANOS:
        meses = [int(m["mes"]) for m in
                 _lista(f"{BASE}/ajax-gastosParlamentaresListarMes?ano={ano}")
                 if str(m.get("mes", "")).isdigit()] or list(range(1, 13))
        for mes in meses:
            q = urllib.parse.urlencode({"ano": ano, "mes": mes})
            for g in _lista(f"{BASE}/ajax-gastosParlamentaresListarGabinete?{q}"):
                cod = g.get("codProponente") or g.get("codigo") or g.get("cod")
                nome = _nome(g.get("nomeCota") or g.get("nome") or "")
                if cod is not None and nome:
                    jobs.append((ano, mes, cod, nome))
    if not jobs:
        raise ValueError("RS: lista de gabinetes vazia — endpoints AJAX "
                         "mudaram; remapear parlamentares-gastos.js no PC")
    def um(par):
        ano, mes, cod, nome = par
        q = urllib.parse.urlencode({"ano": ano, "mes": mes, "solicitante": cod})
        try:
            return nome, ano, _total(_get(f"{BASE}/parlamentares/gastos/pesquisa?{q}"))
        except Exception:
            return nome, ano, 0.0
    somas, ok = {}, 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for nome, ano, valor in ex.map(um, jobs):
            if valor > 0:
                ok += 1
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
    print(f"RS: {ok}/{len(jobs)} paginas com valor", flush=True)
    return _montar("RS", "Assembleia Legislativa do Rio Grande do Sul",
                   "Gastos parlamentares (despesas do mês)",
                   "Transparência da ALRS (transparencia.al.rs.gov.br) — gastos por deputado/mês",
                   somas, 45, 80, f"{BASE}/parlamentares/gastos/pesquisa")
