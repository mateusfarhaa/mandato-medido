#!/usr/bin/env python3
"""Gasto por vereador de Salvador/BA — Câmara Municipal (fonte oficial).

Desenho de Salvador (provado em 31/12/2026, requisições reais):
custo por vereador = subsídio da lei + Verba Compensatória de
Atividade Parlamentar empenhada em nome do vereador + folha do
gabinete (proventos por centro de custo). É dos desenhos mais
completos: as três parcelas têm valor público por pessoa.

1) Verba: grid de empenhos da Câmara (ScriptCase, HTML paginado
   10/página, sem CSV/API; exportação não respondeu ao POST direto).
   https://cmsalvador.sys.inf.br/ca/gridRegistroEmpenho/
   Empenho de verba = objeto "DESPESAS REFERENTES A VERBA
   COMPENSATÓRIA DE ATIVIDADE PARLAMENTAR DO MÊS DE X/ANO...",
   credor = vereador. Cota R$ 34.000/mês (Lei 9.828/2025, art. 13,
   DOM 09/01/2025); saldo não usado acumula (art. 22) — mês acima
   da cota não é erro. Em 2026 os empenhos chegam a R$ 39.000/mês
   (valor observado na fonte; lei do reajuste não localizada —
   declarado assim, nunca como teto legal).
   A verba só existe a partir de 2025 (lei de 01/01/2025): 2023-2024
   sem verba publicada neste desenho, ausência declarada, não zero.
2) Folha do gabinete: PDF mensal de servidores (nome/cargo/centro
   de custo/proventos) no índice de Recursos Humanos.
   https://www.cms.ba.gov.br/transparencia/recursos-humanos
   Cobertura do índice em 31/12/2026: 2023 jan-mar, 2024 e 2025
   completos, 2026 nenhum mês publicado. Vereador não está na
   folha (só assessores/efetivos). Gabinete da Mesa/Presidência
   inclui cargos da estrutura da Mesa — declarado, não rateado.
   Requer o binário pdftotext (poppler-utils) no PATH.
3) Subsídio: R$ 26.080,98/mês desde 01/02/2025 (Lei 9.825/2024,
   art. 3º, DOM 20/12/2024). Valor de 2023-2024 não confirmado em
   fonte oficial — fica null, nunca estimado.

Cache retomável em /tmp (SALVADOR_CACHE): páginas do grid e PDFs
da folha. A paginação do grid é por registro inicial (rec) com
sessão (cookie); 50/página não se mantém entre POSTs — vai de
10 em 10 até 3 páginas seguidas só com empenhos anteriores a 2023.
Gera ingestao/dados/municipal_gasto_salvador.json
"""
import html
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import (agora, baixar, gravar_atomico, normalizar_nome,  # noqa: E402
                   slug, valor_br)

GRID = "https://cmsalvador.sys.inf.br/ca/gridRegistroEmpenho/"
RH = "https://www.cms.ba.gov.br/transparencia/recursos-humanos"
ANOS = [2023, 2024, 2025, 2026]
CACHE = Path(os.environ.get("SALVADOR_CACHE", "/tmp/salvador-cache"))
SAIDA = Path(__file__).parent / "dados" / "municipal_gasto_salvador.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
# Cota mensal da verba: 2025 é lei; 2026 é valor observado nos
# empenhos (reajuste por Ato da Mesa previsto no art. 13, ato não
# localizado) — teto_ano 2026 é referência observada, não legal.
COTA_MES = {2025: 34000.00, 2026: 39000.00}
SUBSIDIO = {
    "valor_mensal": 26080.98,
    "desde": "2025-02",
    "referencia": "Lei 9.825/2024, art. 3º (DOM 20/12/2024)",
    "nota": "valor da lei para a 20ª legislatura; vereador não "
            "aparece na folha mensal publicada. 2023-2024 sem "
            "valor confirmado em fonte oficial (null).",
}
MESES_NOME = {"janeiro": 1, "fevereiro": 2, "março": 3, "marco": 3,
              "abril": 4, "maio": 5, "junho": 6, "julho": 7,
              "agosto": 8, "setembro": 9, "outubro": 10,
              "novembro": 11, "dezembro": 12}


# ---------------------------------------------------------------- verba
def baixar_grid():
    """Páginas do grid (HTML) com cache; para antes de 2023."""
    pasta = CACHE / "grid"
    pasta.mkdir(parents=True, exist_ok=True)
    cj = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cj))

    def req(dados=None):
        r = urllib.request.Request(
            GRID,
            data=urllib.parse.urlencode(dados).encode() if dados else None,
            headers=UA)
        with op.open(r, timeout=90) as resp:
            return resp.read().decode("utf-8", "replace")

    paginas = []
    velhas = 0
    rec = 1
    while rec <= 6000:
        arq = pasta / f"r{rec:04d}.html"
        if arq.exists() and arq.stat().st_size > 10000:
            texto = arq.read_text(encoding="utf-8", errors="replace")
        else:
            if rec == 1:
                texto = req()
            else:
                if not paginas:  # sessão nova precisa do GET inicial
                    req()
                erro = None
                for tent in range(4):
                    try:
                        texto = req({"script_case_init": "365",
                                     "nmgp_opcao": "rec",
                                     "rec": str(rec)})
                        break
                    except Exception as e:  # rede instável: retry
                        erro = e
                        time.sleep(min(30, 2 ** (tent + 1)))
                else:
                    raise erro
                time.sleep(0.2)
            arq.write_text(texto, encoding="utf-8")
        paginas.append(texto)
        anos = [int(x[:4]) for x in set(re.findall(r"\d{4}NE\d{6}", texto))]
        velhas = velhas + 1 if anos and max(anos) < min(ANOS) else 0
        if rec % 501 == 1:
            print(f"grid rec={rec}: anos {sorted(set(anos))}", flush=True)
        if velhas >= 3:
            break
        rec += 10
    print(f"grid: {len(paginas)} páginas (cache em {pasta})", flush=True)
    return paginas


def parse_empenhos(paginas):
    """Registros do grid: rótulo/valor; objeto é o texto após
    'Elemento de Despesa:' (o elemento vem vazio na fonte)."""
    recs = {}
    for pagina in paginas:
        txt = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", pagina,
                     flags=re.S)
        txt = html.unescape(re.sub(r"<[^>]+>", "\n", txt))
        linhas = [l.strip() for l in txt.splitlines()
                  if l.strip() and l.strip() != "&nbsp;"]
        inicios = [i for i in range(len(linhas) - 1)
                   if linhas[i] == "Empenho:"
                   and re.fullmatch(r"\d{4}NE\d+", linhas[i + 1])]
        for k, s in enumerate(inicios):
            e = inicios[k + 1] if k + 1 < len(inicios) else len(linhas)
            bloco = linhas[s:e]
            r = {"empenho": bloco[1]}
            i = 2
            while i < len(bloco):
                if bloco[i].endswith(":"):
                    rotulo = bloco[i][:-1]
                    if rotulo == "Elemento de Despesa":
                        r["objeto"] = " ".join(bloco[i + 1:])
                        break
                    r[rotulo] = (bloco[i + 1]
                                 if i + 1 < len(bloco)
                                 and not bloco[i + 1].endswith(":") else "")
                    i += 2 if r[rotulo] else 1
                else:
                    i += 1
            recs[r["empenho"]] = r
    # Alguns registros vêm embutidos no objeto do anterior, inline
    # e com NE em minúsculas ('Empenho: 2026ne000279 Modalidade: ...').
    # Recupera o registro e trunca o objeto do hospedeiro.
    for r in list(recs.values()):
        objeto = r.get("objeto", "")
        for m in re.finditer(
                r"Empenho:\s*(\d{4})ne(\d{6})\s+Modalidade:\s*(.+?)\s+"
                r"Tipo:\s*(.+?)\s+Data de Emissão:\s*(\d{2}/\d{2}/\d{4})\s+"
                r"Valor R\$:\s*([\d.]+,\d{2})\s+CNPJCPF:\s*\S*\s+"
                r"Credor:\s*(.+?)\s+Fonte de Recurso:.*?"
                r"Elemento de Despesa:\s*(.+)$", objeto):
            ne = f"{m.group(1)}NE{m.group(2)}"
            if ne not in recs:
                recs[ne] = {"empenho": ne, "Modalidade": m.group(3),
                            "Tipo": m.group(4),
                            "Data de Emissão": m.group(5),
                            "Valor R$": m.group(6),
                            "Credor": m.group(7).strip(),
                            "objeto": m.group(8).strip()}
            r["objeto"] = objeto[:m.start()].strip()
    return list(recs.values())


def mes_referencia(objeto, data_emissao):
    """Mês de referência da verba pelo objeto; fallback = emissão.
    'MESES DE MARÇO E ABRIL/2025' atribui ao último mês citado."""
    o = objeto.upper()
    m = re.search(r"M[ÊE]S(?:ES)? DE\s+([A-ZÇ]+)(?:\s+E\s+([A-ZÇ]+))?"
                  r"\s*/\s*(\d{2,4})", o)
    if m:
        nome = (m.group(2) or m.group(1)).lower()
        ano = int(m.group(3))
        ano = ano + 2000 if ano < 100 else ano
        if nome in MESES_NOME:
            return ano, MESES_NOME[nome]
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", data_emissao or "")
    if m:
        return int(m.group(3)), int(m.group(2))
    return None


def coletar_verba(avisos):
    empenhos = parse_empenhos(baixar_grid())
    print(f"empenhos parseados: {len(empenhos)}", flush=True)
    # Objeto padrão da verba (com typos da fonte: REFERETES, AVERBA).
    # Objeto que só cita "verba" no meio (compra de pen drives) fora.
    verba = [r for r in empenhos if re.search(
        r"DESPESAS REFER\w*\s+A\s*VERBA COMPENSAT",
        r.get("objeto", "").upper())]
    por_credor = {}
    for r in verba:
        valor = valor_br(r.get("Valor R$"))
        if valor < 0:
            raise ValueError(f"verba negativa {r['empenho']}")
        tipo = (r.get("Tipo") or "").strip()
        if "Anula" in tipo:  # anulação de verba abate, nunca soma
            valor = -valor
            avisos.append(f"anulação de verba {r['empenho']} "
                          f"{r.get('Credor')} R$ {valor:,.2f}")
        ref = mes_referencia(r.get("objeto", ""),
                             r.get("Data de Emissão"))
        if not ref or ref[0] not in ANOS:
            avisos.append(f"verba sem mês de referência válido: "
                          f"{r['empenho']} {r.get('Credor')}")
            continue
        ano, mes = ref
        credor = re.sub(r"\s+", " ", r.get("Credor", "")).strip()
        if credor.startswith("XX"):  # 'XXXXMARCELE MORAES' na fonte
            credor = re.sub(r"^X{2,}", "", credor).title()
            credor = {"Marcele Moraes": "Marcelle Moraes"}.get(
                credor, credor)
        reg = por_credor.setdefault(credor, {
            "verba_ano": defaultdict(float),
            "verba_mes": defaultdict(float), "empenhos": 0})
        reg["verba_ano"][str(ano)] += valor
        reg["verba_mes"][f"{ano}-{mes:02d}"] += valor
        reg["empenhos"] += 1
        cota = COTA_MES.get(ano)
        if cota and valor > 4 * cota:  # saldo acumula até ~4 meses
            avisos.append(f"verba acima de 4 cotas: {credor} "
                          f"{ano}-{mes:02d} R$ {valor:,.2f} "
                          f"({r['empenho']})")
    print(f"empenhos de verba: {len(verba)}, "
          f"credores: {len(por_credor)}", flush=True)
    return por_credor


# ---------------------------------------------------------------- folha
def indice_folha():
    """{(ano, mes): url} do índice de RH, preferindo a relação de
    servidores (aniversariantes/estagiários têm o mesmo rótulo)."""
    pagina = baixar(RH, headers=UA).decode("utf-8", "replace")
    achados = {}
    for m in re.finditer(r'<a[^>]+href="([^"]+\.pdf[^"]*)"[^>]*>(.*?)</a>',
                         pagina, re.S | re.I):
        href, rotulo = m.group(1), html.unescape(
            re.sub(r"<[^>]+>", " ", m.group(2))).strip().lower()
        mm = re.fullmatch(
            r"(janeiro|fevereiro|março|abril|maio|junho|julho|agosto|"
            r"setembro|outubro|novembro|dezembro)\s+(202[3-6])", rotulo)
        if not mm:
            continue
        chave = (int(mm.group(2)), MESES_NOME[mm.group(1)])
        nome = href.upper()
        if "ESTAGI" in nome or "ANIVERSARIANTES" in nome:
            continue
        achados[chave] = urllib.parse.quote(
            urllib.parse.urljoin(RH, href), safe=":/?&=%")
    return achados


# Formato novo (2024-2025): data admissão, cód. centro de custo,
# GAB. VER. NOME, proventos com milhar.
RE_FOLHA_NOVA = re.compile(
    r"\d{2}/\d{2}/\d{4}\s+(\d{5,8})\s*-\s*(.*?)GAB\.\s*VER(?:EADOR)?\.?"
    r"\s+(.+?)\s{2,}([\d.]+,\d{2})\s*$")
# Formato antigo (2023, mar/2024): sem código, valor sem milhar,
# nome do gabinete às vezes truncado pela largura da coluna.
RE_FOLHA_ANTIGA = re.compile(
    r"(.*?)GAB\.\s*VER(?:EADOR)?\.?\s+(.+?)\s{2,}([\d]+,\d{1,2}|\d+)\s*$")
# Unidades da estrutura da Casa chefiadas por vereador: a folha
# delas não é gabinete parlamentar (nome vem truncado/vazio).
PREFIXOS_ESTRUTURA = ("CENTRO DE CULTURA", "SECRETARIA DE COMUNICA")


def limpar_gabinete(nome):
    """'ORLANDO PALHINHA (SUP. VER. X)' -> 'ORLANDO PALHINHA';
    'EDUARDO SANCHES - 0110' -> 'EDUARDO SANCHES'."""
    nome = re.sub(r"\s*\(.*$", "", nome)
    nome = re.sub(r"\s+(SUP|SUPLENTE)\b.*$", "", nome)
    nome = re.sub(r"\s+\S+\)$", "", nome)  # resto de '(SUP. ...)' quebrado
    nome = re.sub(r"^DR\.?\s+", "", nome, flags=re.I)
    nome = re.sub(r"\s*-\s*\d+\s*$", "", nome)
    return re.sub(r"\s+", " ", nome).strip(" -")


def parse_folha(pdf_bytes):
    """{nome_gabinete: (total_proventos, n_servidores)} do mês."""
    proc = subprocess.run(["pdftotext", "-layout", "-", "-"],
                          input=pdf_bytes, capture_output=True)
    if proc.returncode != 0:
        raise ValueError("pdftotext falhou (poppler-utils instalado?)")
    linhas = proc.stdout.decode("utf-8", "replace").splitlines()
    gabinetes = defaultdict(lambda: [0.0, 0])
    for i, linha in enumerate(linhas):
        if "GAB. VER" not in linha:
            continue
        m = RE_FOLHA_NOVA.search(linha)
        if m:
            prefixo, nome, valor = m.group(2), m.group(3), valor_br(m.group(4))
        else:
            m = RE_FOLHA_ANTIGA.search(linha)
            if not m:
                continue
            prefixo, nome, valor = m.group(1), m.group(2), valor_br(m.group(3))
        if any(p in prefixo.upper() for p in PREFIXOS_ESTRUTURA):
            continue
        nome = limpar_gabinete(re.sub(r"\s+", " ", nome).strip(" -"))
        if len(nome) < 3:  # truncamento da coluna, sem identidade
            continue
        # nome pode quebrar para a linha seguinte (continuação)
        if i + 1 < len(linhas):
            prox = linhas[i + 1]
            if (prox.strip() and not re.match(r"\s*\d{3,}\s", prox)
                    and "Página" not in prox and "Matrícula" not in prox
                    and "Filtros" not in prox and "CADASTRO" not in prox):
                cont = prox[110:].strip()
                if cont and not re.search(r"[\d.]+,\d{2}$", cont):
                    nome = limpar_gabinete(f"{nome} {cont}")
        if valor < 0:
            raise ValueError(f"provento negativo no gabinete {nome}")
        gabinetes[nome][0] += valor
        gabinetes[nome][1] += 1
    return gabinetes


def coletar_folha(avisos):
    indice = indice_folha()
    pasta = CACHE / "folha"
    pasta.mkdir(parents=True, exist_ok=True)
    por_gabinete = {}
    cobertura = {}
    for (ano, mes), url in sorted(indice.items()):
        if ano not in ANOS:
            continue
        arq = pasta / f"{ano}-{mes:02d}.pdf"
        if arq.exists() and arq.stat().st_size > 100000:
            pdf = arq.read_bytes()
        else:
            pdf = baixar(url, headers=UA)
            arq.write_bytes(pdf)
        gabinetes = parse_folha(pdf)
        cobertura[f"{ano}-{mes:02d}"] = {
            "gabinetes": len(gabinetes),
            "proventos_gabinetes": round(
                sum(v[0] for v in gabinetes.values()), 2),
            "fonte_url": url}
        if len(gabinetes) < 35:
            avisos.append(f"folha {ano}-{mes:02d}: só "
                          f"{len(gabinetes)} gabinetes (esperado ~43)")
        for nome, (total, n) in gabinetes.items():
            # identidade sem acento/caixa: 'SABÁ' e 'SABA' são um só
            chave = normalizar_nome(nome)
            reg = por_gabinete.setdefault(chave, {
                "nomes": [], "folha_ano": defaultdict(float),
                "folha_mes": defaultdict(float),
                "servidores_mes": defaultdict(int)})
            reg["nomes"].append(nome)
            reg["folha_ano"][str(ano)] += total
            reg["folha_mes"][f"{ano}-{mes:02d}"] += total
            reg["servidores_mes"][f"{ano}-{mes:02d}"] += n
        print(f"folha {ano}-{mes:02d}: {len(gabinetes)} gabinetes, "
              f"R$ {cobertura[f'{ano}-{mes:02d}']['proventos_gabinetes']:,.0f}",
              flush=True)
    return fundir_truncados(por_gabinete), cobertura


def fundir_truncados(por_gabinete):
    """Nome truncado pela coluna ('alexandre alel', 'balbino de c')
    funde no nome completo único do qual é prefixo."""
    for chave in sorted(por_gabinete, key=len):
        if chave not in por_gabinete or len(chave) < 6:
            continue
        candidatos = [c for c in por_gabinete
                      if c != chave and c.startswith(chave)]
        if len(candidatos) != 1:
            continue
        destino = por_gabinete[candidatos[0]]
        origem = por_gabinete.pop(chave)
        destino["nomes"] += origem["nomes"]
        for campo in ("folha_ano", "folha_mes", "servidores_mes"):
            for k, v in origem[campo].items():
                destino[campo][k] += v
    return {max(reg["nomes"], key=len): reg
            for reg in por_gabinete.values()}


# ------------------------------------------------------------ identidade
# Nome parlamentar (gabinete na folha) x nome civil (credor do
# empenho) que nenhuma regra de tokens resolve. Só pares sem
# ambiguidade; o resto fica sem casar e aparece em avisos.
ALIASES = {
    "beca": "everaldo lopes beca",
    "theofilo virgilio de senna": "theo senna",
    "cristiane correia de andrade": "cris correia",
    "jorge silva de araujo": "jorge araujo reporter",
    "aladilce souza": "maria aladilce",
    "duda sanches": "eduardo sanches",
    "hamilton moreira de assis": "professor hamilton",
}


def fundir_credores(por_credor):
    """Variantes do mesmo credor ('David Rios'/'David Silva Rios'):
    tokens de um contidos no outro, mesmo primeiro nome."""
    for credor in sorted(por_credor, key=lambda c: len(c.split())):
        if credor not in por_credor:
            continue
        ct = set(normalizar_nome(credor).split())
        candidatos = [c for c in por_credor if c != credor
                      and ct < set(normalizar_nome(c).split())
                      and normalizar_nome(c).split()[0]
                      == normalizar_nome(credor).split()[0]]
        if len(candidatos) != 1:
            continue
        destino = por_credor[candidatos[0]]
        origem = por_credor.pop(credor)
        for campo in ("verba_ano", "verba_mes"):
            for k, v in origem[campo].items():
                destino[campo][k] += v
        destino["empenhos"] += origem["empenhos"]
    return por_credor


def casar(credores, gabinetes, avisos):
    """Une credor da verba e gabinete da folha da mesma pessoa.

    Regras, nesta ordem: nome normalizado igual; tokens de um
    contidos no outro; primeiro+último token iguais (único).
    Apelido no gabinete ('CLISTENES BISPO - KIKI') entra como
    tokens extras — a contenção resolve. Sem casamento, o registro
    sai só com a parcela que tem e entra em avisos."""
    gab_norm = {normalizar_nome(g): g for g in gabinetes}
    usados = set()
    pares = {}  # credor -> gabinete
    for credor in credores:
        alvo = ALIASES.get(normalizar_nome(credor))
        if alvo and alvo in gab_norm and gab_norm[alvo] not in usados:
            pares[credor] = gab_norm[alvo]
            usados.add(gab_norm[alvo])
    for credor in credores:
        if credor in pares:
            continue
        cn = normalizar_nome(credor)
        if cn in gab_norm and gab_norm[cn] not in usados:
            pares[credor] = gab_norm[cn]
            usados.add(gab_norm[cn])
    for credor in credores:
        if credor in pares:
            continue
        ct = set(normalizar_nome(credor).split())
        candidatos = [g for gn, g in gab_norm.items()
                      if g not in usados
                      and (ct <= set(gn.split())
                           or set(gn.split()) <= ct)]
        if len(candidatos) == 1:
            pares[credor] = candidatos[0]
            usados.add(candidatos[0])
    for credor in credores:
        if credor in pares:
            continue
        ct = normalizar_nome(credor).split()
        if len(ct) < 2:
            continue
        candidatos = [g for gn, g in gab_norm.items()
                      if g not in usados
                      and gn.split()[0] == ct[0]
                      and gn.split()[-1] == ct[-1]]
        if len(candidatos) == 1:
            pares[credor] = candidatos[0]
            usados.add(candidatos[0])
    for credor in credores:
        if credor not in pares:
            avisos.append(f"verba sem gabinete casado: {credor}")
    for gabinete in gabinetes:
        # gabinete só até 2024 é legislatura anterior: a verba só
        # existe de 2025 em diante, ausência esperada, sem aviso.
        if gabinete not in usados and any(
                int(a) >= 2025 for a in gabinetes[gabinete]["folha_ano"]):
            avisos.append(f"gabinete sem verba casada: {gabinete}")
    return pares


def main():
    avisos = []
    verba = fundir_credores(coletar_verba(avisos))
    folha, cobertura_folha = coletar_folha(avisos)
    pares = casar(verba, folha, avisos)

    vereadores = []
    gabinetes_casados = set(pares.values())
    for credor, reg in verba.items():
        gabinete = pares.get(credor)
        f = folha.get(gabinete, {}) if gabinete else {}
        vereadores.append({
            "id": slug(credor),
            "nome": credor,
            "nome_gabinete_folha": gabinete,
            "verba_ano": {a: round(v, 2) for a, v in
                          sorted(reg["verba_ano"].items())},
            "verba_mes": {m: round(v, 2) for m, v in
                          sorted(reg["verba_mes"].items())},
            "empenhos_verba": reg["empenhos"],
            "folha_gabinete_ano": {a: round(v, 2) for a, v in
                                   sorted(f.get("folha_ano", {})
                                          .items())},
            "folha_gabinete_mes": {m: round(v, 2) for m, v in
                                   sorted(f.get("folha_mes", {})
                                          .items())},
            "servidores_gabinete_mes": dict(sorted(
                f.get("servidores_mes", {}).items())),
        })
    for gabinete, f in folha.items():
        if gabinete in gabinetes_casados:
            continue
        vereadores.append({
            "id": slug(gabinete),
            "nome": gabinete.title(),
            "nome_gabinete_folha": gabinete,
            "verba_ano": {}, "verba_mes": {}, "empenhos_verba": 0,
            "folha_gabinete_ano": {a: round(v, 2) for a, v in
                                   sorted(f["folha_ano"].items())},
            "folha_gabinete_mes": {m: round(v, 2) for m, v in
                                   sorted(f["folha_mes"].items())},
            "servidores_gabinete_mes": dict(
                sorted(f["servidores_mes"].items())),
        })
    vereadores.sort(key=lambda v: v["nome"])

    # Travas de sanidade: 43 cadeiras; suplente transitório pode
    # somar nomes, nunca faltar titular com verba/folha em 2025.
    com_verba_2025 = [v for v in vereadores
                      if v["verba_ano"].get("2025", 0) > 0]
    if len(com_verba_2025) < 40:
        raise ValueError(f"só {len(com_verba_2025)} vereadores com "
                         f"verba em 2025 (esperado ≥40 de 43)")
    dez2025 = cobertura_folha.get("2025-12", {})
    if dez2025.get("gabinetes", 0) < 40:
        raise ValueError(f"folha dez/2025 com "
                         f"{dez2025.get('gabinetes')} gabinetes "
                         f"(esperado ≥40 de 43)")
    for v in vereadores:
        for ano, total in v["verba_ano"].items():
            if int(ano) in COTA_MES and total > COTA_MES[int(ano)] * 12:
                avisos.append(
                    f"verba {ano} acima de 12 cotas: {v['nome']} "
                    f"R$ {total:,.2f} (teto R$ "
                    f"{COTA_MES[int(ano)] * 12:,.2f})")
        for mes, total in v["folha_gabinete_mes"].items():
            if total > 300000:
                avisos.append(f"folha de gabinete acima de R$ 300 mil: "
                              f"{v['nome']} {mes} R$ {total:,.2f}")

    saida = {
        "cidade": "Salvador", "uf": "BA", "cod_ibge": "2927408",
        "coletado_em": agora(),
        "fonte": "Câmara Municipal de Salvador — empenhos da Verba "
                 "Compensatória (gridRegistroEmpenho) e folha mensal "
                 "de servidores por centro de custo (Recursos "
                 "Humanos); subsídio e cota das leis no DOM",
        "fonte_url": GRID,
        "fonte_folha_url": RH,
        "metrica": "Custo por vereador = subsídio da lei "
                   "(R$ 26.080,98/mês desde fev/2025) + Verba "
                   "Compensatória empenhada em nome do vereador "
                   "(mês de referência do objeto do empenho) + "
                   "proventos da folha do gabinete (centro de "
                   "custo GAB. VER.).",
        "desenho": "Verba Compensatória de Atividade Parlamentar "
                   "(Lei 9.828/2025): reembolso com nota fiscal, "
                   "cota R$ 34.000/mês em 2025, saldo acumula "
                   "entre meses; 2026 empenha até R$ 39.000/mês "
                   "(observado, lei do reajuste não localizada). "
                   "Folha inclui cargos da Mesa no gabinete de "
                   "quem ocupa a Mesa/Presidência.",
        "limite": "Verba só existe de 2025 em diante (lei de "
                  "01/01/2025) — 2023-2024 sem verba neste desenho, "
                  "não é zero. Folha publicada: 2023 jan-mar, "
                  "2024-2025 completos, 2026 nenhum mês no índice "
                  "em 31/12/2026. Empenho mostra o valor "
                  "reembolsado, não o item comprado (detalhamento "
                  "fica no processo de cada pagamento). Subsídio "
                  "de 2023-2024 sem valor confirmado em fonte "
                  "oficial.",
        "cota_verba_mes": {str(a): v for a, v in COTA_MES.items()},
        "teto_ano": {str(a): (COTA_MES[a] * 12 if a in COTA_MES
                              else None) for a in ANOS},
        "subsidio_vereador": SUBSIDIO,
        "cobertura_folha": cobertura_folha,
        "avisos": avisos,
        "vereadores": vereadores,
    }
    gravar_atomico(SAIDA, saida)
    print(f"gravado {SAIDA}: {len(vereadores)} registros, "
          f"{len(com_verba_2025)} com verba em 2025, "
          f"{len(avisos)} avisos, "
          f"{SAIDA.stat().st_size / 1024:.0f} KB", flush=True)
    for aviso in avisos:
        print("AVISO:", aviso, flush=True)


if __name__ == "__main__":
    main()
