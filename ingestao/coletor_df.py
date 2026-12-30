#!/usr/bin/env python3
"""Coletor DF do Mandato Medido (ainda não ligado em estadual.py).

Fonte oficial: Portal da Transparência da CLDF > Despesas > Verbas
indenizatórias > Quadro demonstrativo
(https://www.cl.df.gov.br/web/portal-transparencia/quadro-demonstrativo).
A página lista, por ano (select com folderId do Liferay), os PDFs
mensais "Demonstrativo Consolidado das Verbas Indenizatórias" com os
24 deputados distritais e a coluna TOTAL (teto de R$ 20.864,78/mês em
2026; saldo não usado acumula dentro do bimestre/trimestre). Substitui
o CKAN dados.cl.df.gov.br, incompleto (2024 só tinha 4 distritais).

Semântica dos documentos de um mesmo mês, medida em 2026-12-30:
- demonstrativo completo (24 nomes) é a base; retificação completa
  substitui o original;
- retificação/complemento parcial (1 nome, ex.: Robério Negreiros
  mar/2024, Jaqueline Silva dez/2023) sobrescreve só aquele deputado
  na base — a retificação completa nem sempre incorpora a parcial;
- deputado com "*" não teve valor computado no fechamento (Eduardo
  Pedrosa, Jorge Vianna e Wellington Luiz quase todo mês; meses
  recentes vêm provisórios, ex.: set/2026 só 14 de 24 com valor).
  Entra sem valor no mês, nunca como zero inventado: a soma anual é
  do que o demonstrativo computou, limitação declarada da fonte.
- jan–mar/2023 são print do Chrome (Skia) sem coluna TOTAL visível
  (cortada na margem): total = soma das categorias menos a glosa.
  Nos demais (wkhtmltopdf) usa-se a coluna TOTAL e confere-se
  categorias − glosa ≈ total (divergências são erro de digitação da
  fonte, ex.: "5.500.00", ou glosa; só avisa, não rejeita).

Parse de PDF só com biblioteca padrão: objetos, streams FlateDecode,
ToUnicode (bfchar/bfrange) e fragmentos de texto com posição (Tm/Td/
Tj), agrupados em linhas e segmentados em deputados pelo espaçamento
vertical. O _texto_pdf do estadual.py (blocos TJ do TO) não lê este
formato (glifo a glifo via Tj), por isso o extrator vive aqui.

Travas: mês só conta com >= 20 nomes; cobertura >= 95% dos meses de
2023-01 até o mês anterior ao corrente (falha de mês conta como
falha, não vira zero); total mensal acima de R$ 40 mil rejeita o mês.
Cache de mês fechado (com 1 mês de folga, padrão TO/PB) em
/tmp/df-cache.json, chaveado também pelas URLs dos documentos do mês:
se a CLDF publicar retificação nova, o mês é recoletado.
Uso: python3 coletor_df.py [saida.json]   (padrão: /tmp/df.json)
"""
import html
import json
import re
import statistics
import sys
import time
import unicodedata
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import (ANOS, UA_NAV, baixar, conferir_cobertura,  # noqa: E402
                   gravar_atomico, montar as _montar, normalizar_nome)

PAGINA = ("https://www.cl.df.gov.br/web/portal-transparencia/"
          "quadro-demonstrativo")
CACHE = Path("/tmp/df-cache.json")
MESES = {"janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4,
         "maio": 5, "junho": 6, "julho": 7, "agosto": 8,
         "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12}

# Nome de exibição por chave normalizada; variantes abreviadas ou com
# erro da fonte (medidas nos 67 PDFs de 2023–2026) apontam pro mesmo.
NOMES = {
    "chico vigilante": "Chico Vigilante",
    "daniel donizet": "Daniel Donizet",
    "dayse amarilio": "Dayse Amarílio Donetts Diniz",
    "dayse amarilio donetts diniz": "Dayse Amarílio Donetts Diniz",
    "dra jane": "Dra. Jane",
    "eduardo pedrosa": "Eduardo Pedrosa",
    "fabio felix": "Fábio Félix",
    "gabriel magno": "Gabriel Magno",
    "hermeto": "Hermeto",
    "iolando almeida": "Iolando Almeida",
    "jaqueline silva": "Jaqueline Silva",
    "joao cardoso": "João Cardoso",
    "joaquim roriz neto": "Joaquim Domingos Roriz Neto",
    "joaquim domingos roriz neto": "Joaquim Domingos Roriz Neto",
    "jorge vianna": "Jorge Vianna",
    "marcos martins": "Marcos Martins Machado",
    "marcos martins machado": "Marcos Martins Machado",
    "max maciel": "Max Maciel",
    "pastor daniel de castro": "Pastor Daniel de Castro",
    "paula belmnte": "Paula Belmonte",  # erro de digitação da fonte
    "paula belmonte": "Paula Belmonte",
    "pedro paulo": "Pedro Paulo de Oliveira",
    "pedro paulo de oliveira": "Pedro Paulo de Oliveira",
    "pepa": "Pedro Paulo de Oliveira",  # apelido usado em fev/2023
    "ricardo vale": "Ricardo Vale",
    "roberio negreiros": "Robério Negreiros",
    "rogerio morro da cruz": "Rogério Morro da Cruz",
    "roosevelt vilela": "Roosevelt Vilela",
    "thiago manzoni": "Thiago Manzoni",
    "wellington luiz": "Wellington Luiz",
}


def _baixar(url):
    """baixar() com espera em 429: a CLDF limita rajada de PDFs."""
    import urllib.error
    for tentativa in range(5):
        try:
            return baixar(url, headers=UA_NAV)
        except urllib.error.HTTPError as e:
            if e.code != 429 or tentativa == 4:
                raise
            time.sleep(5 * (tentativa + 1))


def _sem_acento(texto):
    return unicodedata.normalize("NFKD", texto or "").encode(
        "ascii", "ignore").decode().lower()


# ---------------- índice oficial ----------------
def _documentos():
    """{(ano, mes): [{rotulo, url, tipo, versao}]} do quadro oficial.

    A pasta de 2024 também guarda as retificações de 2023, por isso o
    mês/ano vem do rótulo do link, nunca da pasta nem do prefixo
    numérico (que em 2024 é só sequência da pasta)."""
    pagina = _baixar(PAGINA).decode("utf-8", "replace")
    m = re.search(r'data-folder-class-pk="(\d+)"', pagina)
    if not m:
        raise ValueError("DF: select de anos não encontrado no quadro")
    classpk = m.group(1)
    pastas = {int(ano): fid for fid, ano in re.findall(
        r'<option value="(\d+)">(\d{4})</option>', pagina)}
    docs = {}
    for ano in ANOS:
        if ano not in pastas:
            print(f"DF: ano {ano} sem pasta no quadro oficial",
                  file=sys.stderr, flush=True)
            continue
        url = f"{PAGINA}?classpk={classpk}&folderId={pastas[ano]}"
        lista = _baixar(url).decode("utf-8", "replace")
        for href, rotulo in re.findall(
                r'href="([^"]+/documents/[^"]+)"[^>]*>.*?'
                r'<p class="small">([^<]+)</p>', lista, re.S):
            rotulo = html.unescape(rotulo).strip()
            chave = _sem_acento(rotulo)
            mes = next((n for nome, n in MESES.items() if nome in chave),
                       None)
            ano_doc = re.search(r"(20\d{2})", chave)
            if not mes or not ano_doc:
                print(f"DF: rótulo sem mês/ano ignorado: {rotulo!r}",
                      file=sys.stderr, flush=True)
                continue
            if "complemento" in chave and "retifica" in chave:
                tipo, ordem = "complemento_retificacao", 1
            elif "complemento" in chave:
                tipo, ordem = "complemento", 0
            elif "retifica" in chave:
                tipo, ordem = "retificacao", 2
            else:
                tipo, ordem = "original", 0
            versao = re.search(r"retifica\w*\s*(\d+)", chave)
            doc = {"rotulo": rotulo, "url": html.unescape(href),
                   "tipo": tipo, "ordem": ordem,
                   "versao": int(versao.group(1)) if versao else 1}
            lista_mes = docs.setdefault((int(ano_doc.group(1)), mes), [])
            if doc["url"] not in {d["url"] for d in lista_mes}:
                lista_mes.append(doc)
    return docs


# ---------------- extração de texto do PDF (stdlib) ----------------
def _objetos(dados):
    return {int(m.group(1)): m.group(2) for m in
            re.finditer(rb"(\d+) 0 obj(.*?)endobj", dados, re.S)}


def _stream(corpo):
    m = re.search(rb"stream\r?\n(.*?)endstream", corpo, re.S)
    if not m:
        return b""
    try:
        return zlib.decompress(m.group(1))
    except Exception:
        return m.group(1)


def _cmap(texto):
    mapa = {}
    for ini, _fim, lista in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*\[(.*?)\]",
            texto, re.S):
        for i, u in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", lista)):
            mapa[int(ini, 16) + i] = bytes.fromhex(
                u.decode()).decode("utf-16-be", "replace")
    sem_array = re.sub(rb"\[.*?\]", b"", texto, flags=re.S)
    for ini, fim, base in re.findall(
            rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>",
            sem_array):
        ini, fim, base = int(ini, 16), int(fim, 16), int(base, 16)
        if fim - ini < 1000:
            for cod in range(ini, fim + 1):
                mapa[cod] = chr(base + cod - ini)
    for bloco in re.findall(rb"beginbfchar(.*?)endbfchar", texto, re.S):
        for cod, u in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>",
                                 bloco):
            mapa[int(cod, 16)] = bytes.fromhex(
                u.decode()).decode("utf-16-be", "replace")
    return mapa


def _fragmentos(dados):
    """[(x, y_para_baixo, tamanho_fonte, texto)] de todos os Tj."""
    objs = _objetos(dados)
    fontes = {}
    for corpo in objs.values():
        for nome, num in re.findall(rb"/(F\d+)\s+(\d+) 0 R", corpo):
            fontes.setdefault(nome.decode(), int(num))
    cmaps = {}
    for nome, num in fontes.items():
        m = re.search(rb"/ToUnicode\s+(\d+) 0 R", objs.get(num, b""))
        if m and int(m.group(1)) in objs:
            cmaps[nome] = _cmap(_stream(objs[int(m.group(1))]))
    frags = []
    for corpo in objs.values():
        texto = _stream(corpo)
        if b" Tj" not in texto:
            continue
        for bloco in re.findall(rb"BT(.*?)ET", texto, re.S):
            mf = re.search(rb"/(F\d+)\s+([\d.]+) Tf", bloco)
            if not mf:
                continue
            fonte, tam = mf.group(1).decode(), float(mf.group(2))
            x = y = x0 = y0 = 0.0
            atual = ""
            for tok in re.finditer(
                    rb"1 0 0 -1 (-?[\d.]+) (-?[\d.]+) Tm"
                    rb"|(-?[\d.]+)\s+(-?[\d.]+)\s+Td"
                    rb"|<([0-9A-Fa-f]+)>\s*Tj", bloco):
                if tok.group(1) is not None:
                    if atual:
                        frags.append((x0, y0, tam, atual))
                        atual = ""
                    x, y = float(tok.group(1)), float(tok.group(2))
                elif tok.group(5) is not None:
                    if not atual:
                        x0, y0 = x, y
                    cod = tok.group(5).decode()
                    cmapa = cmaps.get(fonte, {})
                    if len(cod) % 4 == 0 and cmapa:
                        atual += "".join(
                            cmapa.get(int(cod[i:i + 4], 16), "?")
                            for i in range(0, len(cod), 4))
                    else:  # fonte sem ToUnicode (rodapé Helvetica)
                        atual += bytes.fromhex(cod).decode(
                            "latin-1", "replace")
                else:
                    if atual:
                        frags.append((x0, y0, tam, atual))
                        atual = ""
                    # wkhtml: Td com dy negativo a partir de Tm 0;
                    # Chrome: Tm já traz o y. y cresce para baixo.
                    x += float(tok.group(3))
                    y -= float(tok.group(4))
            if atual:
                frags.append((x0, y0, tam, atual))
    # Negrito falso: mesmo glifo desenhado 2x com dx ~0,5 (fev/2024).
    saida = []
    for frag in sorted(frags, key=lambda f: (round(f[1], 1), f[0])):
        if (saida and frag[3] == saida[-1][3]
                and abs(frag[1] - saida[-1][1]) < 0.6
                and abs(frag[0] - saida[-1][0]) < 0.25 * frag[2]):
            continue
        saida.append(frag)
    return saida


def _linhas(dados):
    grupos = {}
    for x, y, tam, txt in _fragmentos(dados):
        grupos.setdefault(round(y, 1), []).append((x, tam, txt))
    linhas = []
    for y in sorted(grupos):
        partes = sorted(grupos[y])
        linhas.append({"y": y, "partes": partes,
                       "texto": "".join(t for _x, _t, t in partes)})
    return linhas


def _x_da_palavra(linhas, *variantes):
    """x onde começa a palavra do cabeçalho (aceita letra duplicada)."""
    for linha in linhas:
        for x, segmento in _segmentos(linha):
            if segmento in variantes:
                return x
    return None


_DINHEIRO = re.compile(
    r"\d{1,3}(?:\.\d{3})*,\d{2}|\d+,\d{2}"
    r"|\d+\.\d{3}\.\d{2}|\d{1,3}(?:\.\d{3})+")


def _dinheiro(texto):
    """'5.874,88'/'5.500'/'5.500.00'(erro da fonte) -> float."""
    t = texto.strip()
    if re.fullmatch(r"\d+\.\d{3}\.\d{2}", t):  # último ponto é decimal
        t = t.replace(".", "", 1).replace(".", ",")
    if "," in t:
        return float(t.replace(".", "").replace(",", "."))
    return float(t.replace(".", ""))


def _segmentos(linha):
    """[(x, texto)] separando colunas por espaço ou salto de x."""
    segmentos, atual, x_ini, x_ant, tam_ant = [], "", None, None, 0
    for x, tam, txt in linha["partes"]:
        if not txt.strip() or (x_ant is not None
                               and x - x_ant > 0.75 * tam_ant):
            if atual.strip():
                segmentos.append((x_ini, atual.strip()))
            atual, x_ini = "", None
            if not txt.strip():
                x_ant, tam_ant = x, tam
                continue
        if x_ini is None:
            x_ini = x
        atual += txt
        x_ant, tam_ant = x, tam
    if atual.strip():
        segmentos.append((x_ini, atual.strip()))
    return segmentos


def _parse_demonstrativo(dados):
    """{nome_bruto: total_ou_None} de um PDF do demonstrativo."""
    linhas = _linhas(dados)
    ini = next((i for i, l in enumerate(linhas)
                if "DEPUTADO" in l["texto"]
                or "DDEEPPUUTTAADDO" in l["texto"]), None)
    if ini is None:
        raise ValueError("DF: cabeçalho DEPUTADO não encontrado no PDF")
    cab = next((i for i, l in enumerate(linhas)
                if i > ini and ("MATERIAIS" in l["texto"]
                                or "MMAATTEERRIIAAIIS" in l["texto"])), ini)
    fim = next((i for i, l in enumerate(linhas)
                if i > ini and l["texto"].strip().startswith("( ¹")),
               len(linhas))
    x_total = _x_da_palavra(linhas[ini:cab + 1], "TOTAL", "TTOOTTAALL")
    x_glosa = _x_da_palavra(linhas[ini:cab + 1], "GLOSA", "GGLLOOSSA",
                            "GLOS")
    tabela = [l for l in linhas[cab + 1:fim]
              if "http" not in l["texto"] and l["texto"].strip()]
    if not tabela:
        raise ValueError("DF: tabela vazia no PDF")
    # Fonte do nome é a menor da tabela (valores vêm maiores).
    tam = min(p[1] for l in tabela for p in l["partes"])
    # Dentro do deputado as linhas distam <= 1,3x a fonte; entre
    # deputados, >= 1,4x (medido nos dois layouts e nas escalas).
    blocos, atual = [], []
    for linha in tabela:
        if atual and linha["y"] - atual[-1]["y"] > 1.35 * tam:
            blocos.append(atual)
            atual = []
        atual.append(linha)
    if atual:
        blocos.append(atual)
    resultado = {}
    for bloco in blocos:
        nome_partes, categorias, glosa, total = [], 0.0, 0.0, None
        for linha in bloco:
            # Nome: texto da linha sem os valores (segmentar por x
            # quebra o "M" largo: "M AX M ACIEL").
            sem_valor = _DINHEIRO.sub(" ", linha["texto"])
            sem_valor = " ".join(sem_valor.replace("R$", " ")
                                 .replace("*", " ").split())
            if sem_valor and not any(c.isdigit() for c in sem_valor):
                nome_partes.append(sem_valor)
            for x, segmento in _segmentos(linha):
                # Colunas vizinhas às vezes colam num segmento só
                # ("7.118,09300,00"): cada valor é um match.
                for m in _DINHEIRO.finditer(segmento):
                    valor = _dinheiro(m.group())
                    x_valor = x + m.start() * tam * 0.5
                    if x_total is not None and x_valor >= x_total - tam:
                        total = valor
                    elif x_glosa is not None and x_valor >= x_glosa - tam:
                        glosa += valor
                    else:
                        categorias += valor
        nome = " ".join(nome_partes)
        if not nome:
            continue
        if total is None and (categorias or glosa):
            total = round(categorias - glosa, 2)  # print sem TOTAL
        elif total is not None and categorias:
            esperado = categorias - glosa
            if abs(esperado - total) > 1.0:
                print(f"DF aviso: {nome}: categorias-glosa "
                      f"R$ {esperado:,.2f} != TOTAL R$ {total:,.2f} "
                      f"(vale o TOTAL)", file=sys.stderr, flush=True)
        if total is not None and total > 40000:
            raise ValueError(f"DF: total implausível de {nome}: {total}")
        resultado[nome] = total
    return resultado


# ---------------- coleta ----------------
def _meses_esperados():
    hoje = date.today()
    fim = min(hoje.year * 12 + hoje.month - 1, ANOS[-1] * 12 + 12)
    meses, atual = [], ANOS[0] * 12 + 1
    while atual <= fim:
        meses.append(((atual - 1) // 12, (atual - 1) % 12 + 1))
        atual += 1
    return meses


def _coletar_mes(ano, mes, docs):
    """{nome_exibicao: total_ou_None} do mês, base + parciais."""
    parsed = []
    for doc in docs:
        valores = _parse_demonstrativo(_baixar(doc["url"]))
        parsed.append((doc, valores))
    completos = [(d, v) for d, v in parsed if len(v) >= 20]
    if not completos:
        raise ValueError(f"DF {ano}-{mes:02d}: nenhum demonstrativo "
                         f"completo ({[len(v) for _d, v in parsed]} "
                         f"nomes por documento)")
    # Base: retificação completa vence original; maior versão vence.
    completos.sort(key=lambda dv: (dv[0]["tipo"] == "retificacao",
                                   dv[0]["versao"]))
    _doc_base, valores = completos[-1]
    valores = dict(valores)
    parciais = [(d, v) for d, v in parsed if len(v) < 20]
    for _doc, parcial in sorted(
            parciais, key=lambda dv: (dv[0]["ordem"], dv[0]["versao"])):
        valores.update(parcial)  # sobrescreve só o deputado do parcial
    if len(valores) < 20:
        raise ValueError(f"DF {ano}-{mes:02d}: só {len(valores)} nomes")
    return valores


def coletar_df():
    docs_por_mes = _documentos()
    esperados = _meses_esperados()
    hoje = date.today()
    corte = hoje.year * 12 + hoje.month - 1
    fechado = lambda ano, mes: ano * 12 + mes < corte  # noqa: E731
    cache = {}
    if CACHE.exists():
        try:
            cache = json.loads(CACHE.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    def um(par):
        ano, mes = par
        docs = docs_por_mes.get(par) or []
        if not docs:
            return par, None, "sem documento no índice oficial"
        chave = f"{ano}-{mes:02d}"
        urls = sorted(d["url"] for d in docs)
        guardado = cache.get(chave) or {}
        if fechado(ano, mes) and guardado.get("docs") == urls:
            return par, guardado["valores"], None
        try:
            valores = _coletar_mes(ano, mes, docs)
        except Exception as e:  # mês que falhou conta, não vira zero
            return par, None, f"{type(e).__name__}: {e}"
        if fechado(ano, mes):
            cache[chave] = {"docs": urls, "valores": valores}
            gravar_atomico(CACHE, cache)  # progresso não se perde
        return par, valores, None

    with ThreadPoolExecutor(max_workers=2) as ex:
        resultados = list(ex.map(um, esperados))
    gravar_atomico(CACHE, cache)

    somas, ok, falhas, nao_mapeados = {}, [], {}, set()
    for (ano, mes), valores, erro in resultados:
        if erro:
            falhas[f"{ano}-{mes:02d}"] = erro
            print(f"DF {ano}-{mes:02d}: FALHOU ({erro})", flush=True)
            continue
        ok.append(f"{ano}-{mes:02d}")
        com_valor = 0
        for nome_bruto, total in valores.items():
            nome = NOMES.get(normalizar_nome(nome_bruto))
            if nome is None:
                nao_mapeados.add(nome_bruto)
                nome = nome_bruto.title()
            if total:
                com_valor += 1
                somas.setdefault(nome, {})
                somas[nome][str(ano)] = somas[nome].get(str(ano), 0) \
                    + total
        print(f"DF {ano}-{mes:02d}: {len(valores)} nomes, "
              f"{com_valor} com valor", flush=True)
    conferir_cobertura("DF", len(ok), len(esperados))
    resultado = _montar(
        "DF", "Câmara Legislativa do Distrito Federal",
        "Verba indenizatória (demonstrativos mensais; quem está com * "
        "no demonstrativo não teve valor computado no mês)",
        "Portal da Transparência da CLDF, quadro demonstrativo "
        "(cl.df.gov.br)",
        somas, 20, 35, PAGINA)
    resultado["cobertura"] = {
        "meses_ok": ok, "meses_esperados": len(esperados),
        "falhas": falhas, "nomes_nao_mapeados": sorted(nao_mapeados)}
    return resultado


def main():
    inicio = time.time()
    resultado = coletar_df()
    saida = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/df.json")
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1),
                     encoding="utf-8")
    deputados = resultado["deputados"]
    totais = sorted(d["verba_total"] for d in deputados)
    print(f"DF: {len(deputados)} deputados, típico (mediana) "
          f"R$ {statistics.median(totais):,.2f}, "
          f"{time.time() - inicio:.0f}s -> {saida}")
    for ano in ANOS:
        valores = [d["verba_ano"].get(str(ano), 0) for d in deputados]
        com = sum(1 for v in valores if v)
        print(f"DF {ano}: {com} deputados com valor, total "
              f"R$ {sum(valores):,.2f}")
    cob = resultado["cobertura"]
    print(f"DF cobertura: {len(cob['meses_ok'])}/"
          f"{cob['meses_esperados']} meses, falhas {cob['falhas']}, "
          f"não mapeados {cob['nomes_nao_mapeados']}")


if __name__ == "__main__":
    main()
