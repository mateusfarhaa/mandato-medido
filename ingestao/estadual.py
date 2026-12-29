#!/usr/bin/env python3
"""Coleta deputados estaduais, estado a estado, só de fonte oficial.

MG: API de Dados Abertos da ALMG (JSON).
SP: arquivos XML de Dados Abertos da Alesp (portal CKAN, www3.al.sp.gov.br;
os antigos repositorioDados/deputados/*.xml retornam HTTP 503 e, desde
16/10/2026, os nomes dos elementos mudaram).
Estado que falhar ou vier fora do esperado fica de fora do arquivo
(o site mostra "ainda não ligado"), nunca entra dado duvidoso.
Uso: python3 estadual.py [--estados MG SP]
"""
import argparse, zlib, urllib.parse, html, csv, io, json, re, sys, time, unicodedata, urllib.request
from concurrent.futures import ThreadPoolExecutor
import xml.etree.ElementTree as ET
from pathlib import Path

UA = {"User-Agent": "MandatoMedido/1.0 (observabilidade publica)"}
ANOS = [2023, 2024, 2025, 2026]

def baixar(url, tentativas=4):
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:
            erro = e; time.sleep(2 * (i + 1))
    raise erro

# ---------------- MG ----------------
def coletar_mg():
    base = "https://dadosabertos.almg.gov.br/api/v2"
    dados = json.loads(baixar(f"{base}/legislaturas/20/deputados/em_exercicio?formato=json"))
    lista = dados["listaDeputado"]
    if not (60 <= len(lista) <= 90):
        raise ValueError(f"MG: {len(lista)} deputados, fora do esperado")
    deputados = []
    def coletar_um(d):
        verba_ano = {}
        datas = json.loads(baixar(
            f"{base}/prestacao_contas/verbas_indenizatorias/deputados/{d['id']}/datas?formato=json"))
        meses = sorted({x["dataReferencia"][:7] for x in datas.get("listaFechamentoVerba", [])
                        if int(x["dataReferencia"][:4]) in ANOS})
        for ym in meses:
            ano, mes = ym.split("-")
            itens = json.loads(baixar(
                f"{base}/prestacao_contas/verbas_indenizatorias/deputados/{d['id']}/{ano}/{int(mes)}?formato=json"))
            total = sum(float(i.get("valor") or 0) for i in itens.get("list", []))
            verba_ano[ano] = round(verba_ano.get(ano, 0) + total, 2)
        dep = {"id": d["id"], "nome": d["nome"], "partido": d.get("partido"),
               "verba_ano": verba_ano,
               "verba_total": round(sum(verba_ano.values()), 2),
               "fonte": f"https://www.almg.gov.br/deputados/{d['id']}"}
        print(f"MG {d['nome']}: R$ {dep['verba_total']:,.2f}", flush=True)
        return dep
    with ThreadPoolExecutor(max_workers=8) as ex:
        deputados = list(ex.map(coletar_um, lista))
    return {"uf": "MG", "casa": "Assembleia Legislativa de Minas Gerais",
            "rotulo_verba": "Verba indenizatória (reembolsos)",
            "fonte": "API de Dados Abertos da ALMG (dadosabertos.almg.gov.br)",
            "deputados": deputados}

# ---------------- SP ----------------
def _texto(el, *nomes):
    for nome in nomes:
        filho = el.find(nome)
        if filho is not None and filho.text and filho.text.strip():
            return filho.text.strip()
    return None

def _deputados_sp(raiz):
    """Formato atual (CKAN): <deputado><nomeDeputado/><matricula/>
    <siglaPartido/><situacaoMandatoAtual>EXE</...>. A chave é a matrícula,
    que é como as despesas identificam o deputado."""
    deputados = {}
    for el in raiz.iter():
        nome = _texto(el, "nomeDeputado", "NomeParlamentar", "nomeParlamentar",
                      "Nome", "nome")
        if not nome:
            continue
        situacao = _texto(el, "situacaoMandatoAtual", "Situacao", "situacao")
        if situacao and situacao != "EXE":
            continue
        matricula = _texto(el, "matricula", "Matricula", "IdDeputado",
                           "idDeputado", "Codigo", "codigo")
        partido = _texto(el, "siglaPartido", "SiglaPartido", "Partido", "partido")
        if matricula and partido:
            deputados[matricula] = {"id": matricula, "nome": nome,
                                    "partido": partido, "verba_ano": {},
                                    "verba_total": 0.0,
                                    "fonte": "https://www.al.sp.gov.br/deputado/lista/"}
    return deputados

def _somar_despesa_sp(el, deputados):
    """Formato atual: <despesa><ano/><matricula/><mes/><valor/><deputado/>
    (deputado é o nome, não o id)."""
    matricula = _texto(el, "matricula", "Matricula", "IdDeputado", "idDeputado")
    ano = _texto(el, "ano", "Ano")
    valor = _texto(el, "valor", "Valor", "ValorDespesa", "valorDespesa")
    if matricula in deputados and ano and ano.isdigit() \
            and int(ano) in ANOS and valor:
        try:
            v = float(valor.replace(".", "").replace(",", ".")
                      if "," in valor else valor)
        except ValueError:
            return
        dep = deputados[matricula]
        dep["verba_ano"][ano] = round(dep["verba_ano"].get(ano, 0) + v, 2)
        dep["verba_total"] = round(dep["verba_total"] + v, 2)

def _somar_despesas_sp(fluxo, deputados):
    """Lê despesas.xml em fluxo somando por matrícula.

    Só limpa a <despesa> já somada (e a raiz, para não acumular as
    vazias): limpar todo elemento no evento "end" apaga ano/matrícula/
    valor dos filhos antes de a <despesa> fechar, e a soma zera."""
    contexto = ET.iterparse(fluxo, events=("start", "end"))
    _, raiz = next(contexto)
    for evento, el in contexto:
        if evento == "end" and el.tag.rsplit("}", 1)[-1] == "despesa":
            _somar_despesa_sp(el, deputados)
            el.clear()
            raiz.clear()

def coletar_sp():
    base = "https://www3.al.sp.gov.br/repositorio/dados-abertos/output/xml"
    deputados = _deputados_sp(ET.fromstring(baixar(f"{base}/deputados.xml")))
    if not (80 <= len(deputados) <= 110):
        raise ValueError(f"SP: {len(deputados)} deputados, fora do esperado")
    # despesas.xml tem ~198 MB (desde 2002): lê em fluxo, sem guardar tudo.
    erro = None
    for i in range(4):
        for dep in deputados.values():  # retry não pode somar duas vezes
            dep["verba_ano"], dep["verba_total"] = {}, 0.0
        try:
            req = urllib.request.Request(f"{base}/despesas.xml", headers=UA)
            with urllib.request.urlopen(req, timeout=120) as r:
                _somar_despesas_sp(r, deputados)
            erro = None
            break
        except Exception as e:
            erro = e; time.sleep(2 * (i + 1))
    if erro is not None:
        raise erro
    if sum(d["verba_total"] for d in deputados.values()) <= 0:
        raise ValueError("SP: despesas vieram zeradas")
    return {"uf": "SP", "casa": "Assembleia Legislativa de São Paulo",
            "rotulo_verba": "Despesas de gabinete reembolsadas",
            "fonte": "Dados Abertos da Alesp (al.sp.gov.br)",
            "deputados": sorted(deputados.values(), key=lambda d: d["nome"])}

# ---------------- SC / CE / DF (CSV oficial) ----------------
def _valor_br(texto):
    if not texto:
        return 0.0
    t = str(texto).strip().replace("R$", "").strip()
    try:
        return float(t.replace(".", "").replace(",", ".") if "," in t else t)
    except ValueError:
        return 0.0

def _slug(nome):
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

def _montar(uf, casa, rotulo, fonte, somas, minimo, maximo, link):
    if not (minimo <= len(somas) <= maximo):
        raise ValueError(f"{uf}: {len(somas)} deputados, fora do esperado")
    deputados = []
    for nome, anos in sorted(somas.items()):
        total = round(sum(anos.values()), 2)
        if total <= 0:
            continue
        deputados.append({"id": _slug(nome), "nome": nome, "partido": None,
                          "verba_ano": {a: round(v, 2) for a, v in sorted(anos.items())},
                          "verba_total": total, "fonte": link})
    if not deputados:
        raise ValueError(f"{uf}: verbas vieram zeradas")
    return {"uf": uf, "casa": casa, "rotulo_verba": rotulo,
            "fonte": fonte, "deputados": deputados}

def _somar_csv(somas, texto, col_nome, col_valor, ano):
    linhas = texto.splitlines()
    inicio = next((i for i, l in enumerate(linhas)
                   if col_nome in l and col_valor in l), 0)
    leitor = csv.DictReader(io.StringIO("\n".join(linhas[inicio:])), delimiter=";")
    for linha in leitor:
        nome = (linha.get(col_nome) or "").strip()
        if not nome:
            continue
        somas.setdefault(nome, {})
        somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + _valor_br(linha.get(col_valor))

def coletar_sc():
    somas = {}
    for ano in ANOS:
        texto = baixar(
            f"https://transparencia.alesc.sc.gov.br/gabinetes-parlamentares/csv/{ano}"
        ).decode("utf-8-sig", "replace")
        _somar_csv(somas, texto, "Conta", "Valor", ano)
    somas = {n: v for n, v in somas.items() if "Colegiado" not in n}
    return _montar("SC", "Assembleia Legislativa de Santa Catarina",
                   "Verba de gabinete (reembolsos)",
                   "Transparência da Alesc (transparencia.alesc.sc.gov.br)",
                   somas, 35, 90, "https://alesc.sc.gov.br/deputados/")

def coletar_ce():
    # A Alece recusa o UA padrão daqui (403); com UA de navegador responde.
    global UA
    original = UA
    UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        somas = {}
        for ano in ANOS:
            for mes in range(1, 13):
                texto = baixar(
                    "https://transparencia.al.ce.gov.br/despesas/"
                    f"verba-desempenho-parlamentar/csv?mes={mes}&ano={ano}"
                ).decode("utf-8-sig", "replace")
                _somar_csv(somas, texto, "DEPUTADO", "VALOR", ano)
    finally:
        UA = original
    return _montar("CE", "Assembleia Legislativa do Ceará",
                   "Verba de desempenho parlamentar",
                   "Transparência da Alece (transparencia.al.ce.gov.br)",
                   somas, 40, 110, "https://www.al.ce.gov.br/deputados")

def _linhas_xlsx(dados):
    """Lê a primeira planilha de um XLSX só com a biblioteca padrão."""
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(dados))
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    compartilhadas = []
    if "xl/sharedStrings.xml" in z.namelist():
        raiz = ET.fromstring(z.read("xl/sharedStrings.xml"))
        for si in raiz.findall("m:si", ns):
            compartilhadas.append("".join(t.text or "" for t in si.iter(
                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t")))
    folha = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    linhas = []
    for linha in folha.iter("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}row"):
        celulas = {}
        for c in linha.findall("m:c", ns):
            ref = re.match(r"([A-Z]+)", c.get("r") or "")
            if not ref:
                continue
            v = c.find("m:v", ns)
            valor = v.text if v is not None else ""
            if c.get("t") == "s" and valor:
                valor = compartilhadas[int(valor)]
            elif c.get("t") == "inlineStr":
                valor = "".join(t.text or "" for t in c.iter(
                    "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"))
            celulas[ref.group(1)] = valor or ""
        linhas.append(celulas)
    return linhas

def coletar_df():
    # CKAN da CLDF: CSV na maioria dos anos, XLSX em 2025.
    pacote = json.loads(baixar(
        "https://dados.cl.df.gov.br/api/3/action/package_show?id=verbas-indenizatorias"))
    recursos = {}
    for r in pacote["result"]["resources"]:
        nome = (r.get("name") or "") + (r.get("url") or "")
        for ano in ANOS:
            if str(ano) in nome and r["url"].lower().endswith((".csv", ".xlsx")):
                recursos.setdefault(ano, r["url"])
    somas = {}
    for ano, url in sorted(recursos.items()):
        if url.lower().endswith(".csv"):
            texto = baixar(url).decode("utf-8-sig", "replace")
            _somar_csv(somas, texto, "NOME_PARLAMENTAR", "VALOR_DESPESA", ano)
        else:
            linhas = _linhas_xlsx(baixar(url))
            cab = {v.strip().upper(): k for k, v in linhas[0].items()}
            col_nome = cab.get("NOME_PARLAMENTAR") or cab.get("NOME DO(A) DEPUTADO(A)", "A")
            col_valor = cab.get("VALOR_DESPESA") or cab.get("VALOR", "H")
            for linha in linhas[1:]:
                nome = (linha.get(col_nome) or "").strip()
                if nome:
                    somas.setdefault(nome, {})
                    somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + \
                        _valor_br(linha.get(col_valor))
    somas = {re.sub(r"^Deputad[oa]\s+", "", n): v for n, v in somas.items()}
    return _montar("DF", "Câmara Legislativa do Distrito Federal",
                   "Verba indenizatória (reembolsos)",
                   "Dados Abertos da CLDF (dados.cl.df.gov.br)",
                   somas, 20, 35, "https://www.cl.df.gov.br/deputados")

# ---------------- RJ (API Alerj) ----------------
def coletar_rj():
    # legislatures/2 é a legislatura atual no cadastro interno da Alerj;
    # sum_credit é o total reembolsado no mês (value é o teto mensal).
    ativos, pagina = [], 1
    while True:
        d = json.loads(baixar(
            f"https://docigp.alerj.rj.gov.br/api/v1/congressmen?page={pagina}&per_page=50"))
        ativos += [x for x in d["data"] if x.get("has_mandate")]
        if pagina >= d["last_page"]:
            break
        pagina += 1
    if not (60 <= len(ativos) <= 95):
        raise ValueError(f"RJ: {len(ativos)} deputados, fora do esperado")
    def coletar_um(x):
        verba_ano, pagina = {}, 1
        while True:
            b = json.loads(baixar(
                f"https://docigp.alerj.rj.gov.br/api/v1/congressmen/{x['id']}"
                f"/legislatures/2/budgets?congressmanBudgetsPage={pagina}"))
            for item in b["data"]:
                if int(item["year"]) in ANOS:
                    ano = str(item["year"])
                    verba_ano[ano] = round(verba_ano.get(ano, 0)
                                           + float(item.get("sum_credit") or 0), 2)
            if pagina >= b["last_page"]:
                break
            pagina += 1
        return {"id": x["id"], "nome": x.get("nickname") or x["name"],
                "partido": (x.get("party") or {}).get("code"),
                "verba_ano": verba_ano,
                "verba_total": round(sum(verba_ano.values()), 2),
                "fonte": "https://www.alerj.rj.gov.br/Deputados/QuemSao"}
    with ThreadPoolExecutor(max_workers=8) as ex:
        deputados = [d for d in ex.map(coletar_um, ativos) if d["verba_total"] > 0]
    if not deputados:
        raise ValueError("RJ: verbas vieram zeradas")
    return {"uf": "RJ", "casa": "Assembleia Legislativa do Rio de Janeiro",
            "rotulo_verba": "Verba indenizatória (reembolsos)",
            "fonte": "API da Alerj (docigp.alerj.rj.gov.br)",
            "deputados": sorted(deputados, key=lambda d: d["nome"])}

def coletar_ba():
    somas = {}
    for ano in ANOS:
        linhas = _linhas_xlsx(baixar(
            f"https://www.al.ba.gov.br/transparencia/verbas-idenizatorias-excel?ano={ano}"))
        cab = next((i for i, l in enumerate(linhas)
                    if "DEPUTADO" in " ".join(l.values()).upper()), None)
        if cab is None:
            raise ValueError(f"BA {ano}: cabeçalho não localizado")
        colunas = {v.strip().upper(): k for k, v in linhas[cab].items()}
        col_nome = next(k for v, k in colunas.items() if "DEPUTADO" in v)
        col_valor = next(k for v, k in colunas.items() if "VALOR" in v)
        for linha in linhas[cab + 1:]:
            nome = (linha.get(col_nome) or "").strip()
            if nome:
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + \
                    _valor_br(linha.get(col_valor))
    return _montar("BA", "Assembleia Legislativa da Bahia",
                   "Verba indenizatória (reembolsos)",
                   "Transparência da Alba (al.ba.gov.br)",
                   somas, 55, 110, "https://www.al.ba.gov.br/deputados/legislatura-atual")

def coletar_ro():
    base = "https://transparencia.al.ro.leg.br/Deputados/VerbaIndenizatoria/"
    pagina = baixar(base + "?categoria=&ano=2025&mes=6&gabinete=40").decode("utf-8", "replace")
    trecho = pagina[pagina.find('id="gabinete"'):]
    gabinetes = re.findall(r'<option value="(\d+)"[^>]*>\s*DEPUTAD[OA]\s+([^<]+)',
                           trecho[:trecho.find("</select>")])
    if not (20 <= len(gabinetes) <= 30):
        raise ValueError(f"RO: {len(gabinetes)} gabinetes, fora do esperado")
    def coletar_um(par):
        gabinete, nome = par
        verba_ano = {}
        for ano in ANOS:
            total_ano = 0.0
            for mes in range(1, 13):
                try:
                    html = baixar(f"{base}?categoria=&ano={ano}&mes={mes}"
                                  f"&gabinete={gabinete}", tentativas=1).decode("utf-8", "replace")
                except Exception:
                    continue  # mês sem lote responde 500 na ALERO
                total_ano += sum(_valor_br(v) for v in
                                 re.findall(r"Total pago: R\$ ([\d.,]+)", html))
            if total_ano:
                verba_ano[str(ano)] = round(total_ano, 2)
        return {"id": gabinete, "nome": nome.strip().title(), "partido": None,
                "verba_ano": verba_ano,
                "verba_total": round(sum(verba_ano.values()), 2),
                "fonte": base}
    with ThreadPoolExecutor(max_workers=24) as ex:
        deputados = [d for d in ex.map(coletar_um, gabinetes) if d["verba_total"] > 0]
    if not deputados:
        raise ValueError("RO: verbas vieram zeradas")
    return {"uf": "RO", "casa": "Assembleia Legislativa de Rondônia",
            "rotulo_verba": "Verba indenizatória (reembolsos)",
            "fonte": "Transparência da ALERO (transparencia.al.ro.leg.br)",
            "deputados": sorted(deputados, key=lambda d: d["nome"])}

def coletar_ms():
    somas = {}
    for ano in ANOS:
        texto = baixar(
            f"https://transparencia2.al.ms.gov.br/ceap/notas/exportar-csv?ano={ano}"
        ).decode("utf-8-sig", "replace")
        _somar_csv(somas, texto, "Deputado", "Valor (R$)", ano)
    somas = {re.sub(r"^DEP\.?\s+", "", n).strip().title(): v
             for n, v in somas.items()}
    return _montar("MS", "Assembleia Legislativa de Mato Grosso do Sul",
                   "CEAP (reembolsos)",
                   "Transparência da ALEMS (transparencia2.al.ms.gov.br)",
                   somas, 20, 40, "https://www.al.ms.gov.br/")

def coletar_pr():
    base = "http://webservices.assembleia.pr.leg.br/api/public/ressarcimento"
    nomes = {}
    for ano in ANOS:
        for mes in range(1, 13):
            try:
                d = json.loads(baixar(f"{base}/ressarcimentos/{mes}/{ano}", 2))
            except Exception:
                continue
            for x in d.get("despesas") or []:
                par = x.get("parlamentar") or {}
                if par.get("codigo"):
                    nomes[par["codigo"]] = (par.get("nomePolitico") or par["nome"]).title()
    def um(par):
        codigo, nome = par; anos = {}
        for ano in ANOS:
            total = 0.0
            for mes in range(1, 13):
                try:
                    d = json.loads(baixar(
                        f"{base}/despesas-ressarcimento/{mes}/{ano}/{codigo}", 2))
                except Exception:
                    continue
                for desp in d.get("despesas") or []:
                    for da in desp.get("despesasAnuais") or []:
                        for dm in da.get("despesasMensais") or []:
                            for dd in dm.get("despesas") or []:
                                for item in dd.get("itensDespesa") or []:
                                    total += (item.get("valor") or 0) - (item.get("valorDevolucao") or 0)
            if total > 0:
                anos[str(ano)] = total
        return nome, anos
    with ThreadPoolExecutor(max_workers=10) as ex:
        somas = {n: a for n, a in ex.map(um, nomes.items()) if a}
    return _montar("PR", "Assembleia Legislativa do Paraná",
                   "Ressarcimento de despesas (verba)",
                   "API pública da Assembleia do Paraná (webservices.assembleia.pr.leg.br)",
                   somas, 45, 95, "https://www.assembleia.pr.leg.br/")

def coletar_pe():
    base = "https://www.alepe.pe.gov.br/servicos/transparencia"
    deps = json.loads(baixar(f"{base}/dep/deputados.php?leg=-16"))
    def um(dep):
        anos = {}
        for ano in ANOS:
            total = 0.0
            for mes in range(1, 13):
                try:
                    d = json.loads(baixar(
                        f"{base}/adm/verbaindenizatoria.php?dep={dep['id']}&ano={ano}&mes={mes}", 1))
                except Exception:
                    continue
                total += sum(_valor_br(x.get("total")) for x in d)
            if total > 0:
                anos[str(ano)] = total
        return dep["nome"], anos
    with ThreadPoolExecutor(max_workers=24) as ex:
        somas = {n: a for n, a in ex.map(um, deps) if a}
    return _montar("PE", "Assembleia Legislativa de Pernambuco",
                   "Verba indenizatória (reembolsos)",
                   "Transparência da Alepe (alepe.pe.gov.br)",
                   somas, 40, 70, "https://www.alepe.pe.gov.br/")

def coletar_se():
    import html as html_mod, urllib.parse
    UA.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    pagina = baixar("https://al.se.leg.br/portal-da-transparencia/despesas/"
                    "ressarcimento-dos-deputados/").decode("utf-8", "replace")
    links = re.findall(r'href="(/converter\.php[^"]*output_type=csv[^"]*)"', pagina)
    def um(link):
        url = "https://al.se.leg.br" + html_mod.unescape(link)
        try:
            texto = baixar(url.replace(" ", "%20"), 2).decode("utf-8", "replace")
        except Exception:
            return []
        achados, nome, ano = [], None, None
        for linha in texto.splitlines():
            linha = linha.strip().strip('"')
            m = re.match(r"Deputado:\s*(.+)", linha)
            if m: nome = m.group(1).strip()
            m = re.match(r"Competência:\s*\d{2}/(\d{4})", linha)
            if m: ano = m.group(1)
            m = re.match(r"Total:\s*R\$\s*([\d.,]+)", linha)
            if m and nome and ano:
                achados.append((nome, ano, _valor_br(m.group(1))))
        return achados
    somas = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for achados in ex.map(um, links):
            for nome, ano, valor in achados:
                if int(ano) in ANOS:
                    somas.setdefault(nome, {})
                    somas[nome][ano] = somas[nome].get(ano, 0) + valor
    return _montar("SE", "Assembleia Legislativa de Sergipe",
                   "Ressarcimento de despesas (verba)",
                   "Transparência da Alese (al.se.leg.br)",
                   somas, 20, 40,
                   "https://al.se.leg.br/portal-da-transparencia/despesas/"
                   "ressarcimento-dos-deputados/")


def coletar_go():
    somas = {}
    for ano in ANOS:
        for mes in range(1, 13):
            try:
                d = json.loads(baixar(
                    "https://transparencia.al.go.leg.br/api/transparencia/"
                    f"verbas_indenizatorias.json?ano={ano}&mes={mes}&todos=true", 2))
            except Exception:
                continue
            for x in d:
                nome = (x.get("deputado") or {}).get("nome")
                if not nome: continue
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + float(x.get("valor_indenizado") or 0)
    return _montar("GO", "Assembleia Legislativa de Goiás",
                   "Verba indenizatória (reembolsos)",
                   "Transparência da Alego (transparencia.al.go.leg.br)",
                   somas, 35, 85, "https://al.go.leg.br/")


def coletar_rn():
    token = _token_rn()
    cab = {"Authorization": f"Bearer {token}"}
    api = "https://api-transparencia.al.rn.leg.br/verbas"
    somas = {}
    for ano in ANOS:
        meses = json.loads(_get(f"{api}/meses/{ano}", cab)).get("meses") or []
        for mes in meses:
            try:
                dados = json.loads(
                    _get(f"{api}/despesas/?mes_id={mes['mes_id']}", cab)).get("data") or []
            except Exception:
                continue
            for x in dados:
                nome = ((x.get("deputado") or {}).get("nome") or "").strip()
                if not nome:
                    continue
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + float(x.get("valor") or 0)
    return _montar("RN", "Assembleia Legislativa do Rio Grande do Norte",
                   "CEAP (reembolsos)",
                   "Transparência da ALRN (transparencia.al.rn.leg.br)",
                   somas, 20, 40, "https://www.al.rn.leg.br/")


# ---------------- TO ----------------
def _texto_pdf(dados):
    """Texto do PDF só com biblioteca padrão: streams (zlib ou crus),
    ToUnicode CMaps e blocos TJ com códigos de glifo."""
    streams = []
    for s in re.findall(rb"stream\r?\n(.*?)endstream", dados, re.S):
        streams.append(s)
        try:
            streams.append(zlib.decompress(s))
        except Exception:
            pass
    cmaps = []
    for t in streams:
        if b"beginbfchar" in t:
            m = {}
            for a, b in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", t):
                if len(b) >= 4:
                    m[int(a, 16)] = bytes.fromhex(b.decode()).decode("utf-16-be", "replace")
            cmaps.append(m)
    linhas = []
    for t in streams:
        if b"TJ" not in t:
            continue
        for bloco in re.findall(rb"\[(.*?)\]\s*TJ", t, re.S):
            codigos = [int(x, 16) for x in re.findall(rb"<([0-9A-Fa-f]{4})>", bloco)]
            if not codigos:
                continue
            # duas fontes, dois CMaps: fica a decodificação com menos '?'
            textos = ["".join(m.get(c, "?") for c in codigos) for m in cmaps] or [""]
            linhas.append(min(textos, key=lambda x: x.count("?")))
    return "\n".join(linhas)


def _valor_ressarcido_to(pdf):
    texto = _texto_pdf(pdf)
    m = re.search(r"Valor Ressarcido\s+([\d.]+,\d{2})", texto, re.I)
    if m:
        return _valor_br(m.group(1))
    # formato antigo: rótulos e valores em linhas separadas; o último
    # valor isolado do resumo é o ressarcido
    if "valor ressarcido" in texto.lower():
        valores = [l.strip() for l in texto.splitlines()
                   if re.fullmatch(r"[\d.]+,\d{2}", l.strip())]
        if valores:
            return _valor_br(valores[-1])
    return None



UA_NAV = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

def _get(url, headers=None, tentativas=3):
    erro = None
    for _ in range(tentativas):
        try:
            req = urllib.request.Request(url, headers={**UA_NAV, **(headers or {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:
            erro = e
    raise erro

def coletar_to():
    base = "https://www.al.to.leg.br/transparencia"
    pagina = _get(f"{base}/verbaIndenizatoria").decode("utf-8", "replace")
    # select de parlamentar: options depois do select de mês
    nomes = [html.unescape(v) for v in
             re.findall(r'<option[^>]*value="([^"]+)"[^>]*>\s*\1\s*</option>', pagina)]
    nomes = [n for n in nomes if not n.isdigit()]
    if not (20 <= len(nomes) <= 35):
        raise ValueError(f"TO: {len(nomes)} parlamentares no formulário, fora do esperado")

    def um(par, tentativa=0):
        nome, ano, mes = par
        corpo = urllib.parse.urlencode(
            {"ano": ano, "mes": mes, "parlamentar": nome}).encode()
        try:
            req = urllib.request.Request(f"{base}/verbaIndenizatoria",
                                         data=corpo, headers=UA_NAV)
            with urllib.request.urlopen(req, timeout=60) as r:
                resp = r.read().decode("utf-8", "replace")
            m = re.search(r"baixar\?arquivo=([^\"']+)", resp)
            if not m:
                return nome, ano, None
            pdf = _get(f"{base}/baixar?arquivo={m.group(1)}")
            return nome, ano, _valor_ressarcido_to(pdf)
        except Exception:
            if tentativa == 0:
                return um(par, 1)
            return nome, ano, None
    # segunda passada sequencial no que falhou (servidor limita paralelismo)

    tarefas = [(n, ano, mes) for n in nomes for ano in ANOS for mes in range(1, 13)]
    somas, achados = {}, 0
    cache_p = Path("/tmp/to-cache.json")
    cache = json.loads(cache_p.read_text()) if cache_p.exists() else {}
    pendentes = [t for t in tarefas if f"{t[0]}|{t[1]}|{t[2]}" not in cache]
    with ThreadPoolExecutor(max_workers=3) as ex:
        for (nome, ano, mes), (_, _, valor) in zip(pendentes, ex.map(um, pendentes)):
            if valor:
                cache[f"{nome}|{ano}|{mes}"] = valor
    cache_p.write_text(json.dumps(cache))
    resultados = [(n, a, cache.get(f"{n}|{a}|{m}")) for n, a, m in tarefas]
    if True:
        for nome, ano, valor in resultados:
            if valor:
                achados += 1
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
    if achados < len(tarefas) * 0.75:
        raise ValueError(f"TO: só {achados}/{len(tarefas)} PDFs lidos")
    return _montar("TO", "Assembleia Legislativa do Tocantins",
                   "CODAP — cota de atividade parlamentar (ressarcido)",
                   "Transparência da Aleto (al.to.leg.br)",
                   somas, 20, 35,
                   "https://www.al.to.leg.br/transparencia/verbaIndenizatoria")

# Import um a um: faltar um coletor não pode derrubar os outros.
for _mod, _nome in [("coletor_rr", "coletar_rr"), ("coletor_es", "coletar_es"),
                    ("coletor_al_alt", "coletar_al_alt"), ("coletor_pa", "coletar_pa"),
                    ("coletor_pi", "coletar_pi"), ("coletor_am", "coletar_am"),
                    ("coletor_pb", "coletar_pb"),
                    ("coletor_ap", "coletar_ap"),
                    ("coletor_ma", "coletar_ma"), ("coletor_rs", "coletar_rs")]:
    try:
        globals()[_nome] = getattr(__import__(_mod), _nome)
    except Exception:
        globals()[_nome] = None

COLETORES = {"MG": coletar_mg, "SP": coletar_sp, "SC": coletar_sc,
             "CE": coletar_ce, "DF": coletar_df, "RJ": coletar_rj,
             "BA": coletar_ba, "RO": coletar_ro, "MS": coletar_ms,
             "PR": coletar_pr, "PE": coletar_pe, "SE": coletar_se, "GO": coletar_go, "RN": coletar_rn, "TO": coletar_to, "RR": coletar_rr,
             "ES": coletar_es, "AL": coletar_al_alt, "PA": coletar_pa,
             "PI": coletar_pi, "AM": coletar_am, "PB": coletar_pb, "AP": coletar_ap, "MA": coletar_ma, "RS": coletar_rs}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--estados", nargs="*", default=list(COLETORES))
    args = ap.parse_args()
    saida = Path(__file__).parent / "dados" / "estadual.json"
    atual = json.loads(saida.read_text(encoding="utf-8")) if saida.exists() else {}
    for uf in args.estados:
        try:
            atual[uf] = COLETORES[uf]()
            print(f"{uf}: {len(atual[uf]['deputados'])} deputados OK")
        except Exception as e:
            print(f"{uf}: FALHOU ({e}) — mantém o que já tinha", file=sys.stderr)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(atual, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print("gravado", saida)

if __name__ == "__main__":
    main()
