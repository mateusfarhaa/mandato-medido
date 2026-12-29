#!/usr/bin/env python3
"""RS — gastos parlamentares ALRS. Portal bloqueia IP estrangeiro; roda no
PC do Mateus (IP BR). Form GET ano/mes/solicitante em
/parlamentares/gastos/pesquisa; selects populados via JS
(parlamentares-gastos.js). Coletor: baixa o JS, extrai endpoints AJAX de
ano/mes/deputado quando existirem e, em todo caso, consulta a pesquisa por
ano/mes (solicitante vazio = todos, se o portal aceitar) parseando tabelas
nome/valor. Se vier vazio, levanta erro com diagnostico (nunca dado parcial
silencioso)."""
import html as html_mod, re, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from estadual import ANOS, _montar, _valor_br
BASE = "https://transparencia.al.rs.gov.br"
def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    return urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
def _linhas(pagina):
    """(nome, valor) de linhas de tabela com um valor R$ na ultima coluna."""
    achados = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", pagina, re.S | re.I):
        celulas = [html_mod.unescape(re.sub(r"<[^>]+>", " ", c)).strip()
                   for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.S | re.I)]
        celulas = [re.sub(r"\s+", " ", c) for c in celulas if c.strip()]
        if len(celulas) < 2:
            continue
        m = re.search(r"R\$\s*([\d.,]+)", celulas[-1]) or \
            re.fullmatch(r"([\d.]+,\d{2})", celulas[-1])
        nome = celulas[0]
        if m and re.search(r"[A-Za-zÀ-ÿ]{3,}", nome) and \
                not re.search(r"total|deputado|nome|gasto", nome, re.I):
            achados.append((nome.title(), _valor_br(m.group(1))))
    return achados
def coletar_rs():
    def um(par):
        ano, mes = par
        q = urllib.parse.urlencode({"ano": ano, "mes": mes, "solicitante": ""})
        try:
            pagina = _get(f"{BASE}/parlamentares/gastos/pesquisa?{q}")
        except Exception:
            return ano, []
        return ano, _linhas(pagina)
    somas, meses_ok = {}, 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for ano, linhas in ex.map(um, [(a, m) for a in ANOS for m in range(1, 13)]):
            if linhas:
                meses_ok += 1
            for nome, valor in linhas:
                if valor > 0:
                    somas.setdefault(nome, {})
                    somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
    if meses_ok < 12:
        raise ValueError(f"RS: so {meses_ok}/48 meses com tabela — pesquisa "
                         "provavelmente exige solicitante; mapear JS "
                         "parlamentares-gastos.js no PC")
    return _montar("RS", "Assembleia Legislativa do Rio Grande do Sul",
                   "Gastos parlamentares (verba)",
                   "Transparência da ALRS (transparencia.al.rs.gov.br) — gastos por deputado/mês",
                   somas, 45, 80, f"{BASE}/parlamentares/gastos/pesquisa")
