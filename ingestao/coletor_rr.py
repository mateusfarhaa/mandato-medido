#!/usr/bin/env python3
"""Coletor RR (ALE-RR) — verba indenizatória por deputado/mês, fonte oficial.

Dois regimes no Portal da Transparência (transparencia.al.rr.leg.br):
- até ago/2025: Download Manager. Os sitemaps wp-sitemap-posts-wpdmpro-*.xml
  listam os demonstrativos (slug dep-<nome>-<mês>[-<ano>][-N]); cada
  deputado-mês tem um par PDF (~437 KB) + ODT (~18 KB) com wpdmdl
  consecutivos. Busca-se a página de um slug do par para achar o wpdmdl e
  baixa-se o ODT (o próprio ou o vizinho ±1), conferindo nome/mês/ano
  dentro do arquivo antes de aceitar o valor.
- set/2025 em diante: widget Drive (sid=9). POST em admin-ajax.php
  (action=wpdf_load_folder_data, wpdf_nonce extraído da página) navega a
  árvore Ano/Mês; baixa-se o ODT de cada deputado.

Valor usado: "DESPESA INDENIZADA NO MÊS" do demonstrativo (cota R$ 50 mil).
Se um regime falhar, coleta o outro e declara a limitação em "observacao".
Uso: python3 coletor_rr.py  (grava /tmp/rr.json e imprime o resumo)
"""
import html as html_mod
import io
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

try:
    from estadual import ANOS, UA, _montar, _valor_br, baixar
except ImportError:  # importado como pacote
    from .estadual import ANOS, UA, _montar, _valor_br, baixar

BASE = "https://transparencia.al.rr.leg.br"
PAGINA_NOVA = BASE + "/execucao-orcamentaria-e-financeira/verbas-indenizatorias-a-partir-de-set25/"

MESES = {"jan": 1, "fev": 2, "mar": 3, "abr": 4, "mai": 5, "jun": 6,
         "jul": 7, "ago": 8, "set": 9, "out": 10, "nov": 11, "dez": 12,
         "janeiro": 1, "fevereiro": 2, "marco": 3, "abril": 4, "maio": 5,
         "junho": 6, "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10,
         "novembro": 11, "dezembro": 12}

# Variantes de slug do mesmo deputado observadas no sitemap.
ALIASES = {
    "jose-hamilton-gomes-loureiro": "jose-hamilton-gomes-loureiro-neto",
    "lucas-souza-goncalves": "lucas-de-souza-goncalves",
    "jorge-everto-barreto-guimaraes": "jorge-everton-barreto-guimaraes",
    "rogerio-borges-da-silva": "rogerio-da-silva-borges",
}


def _norm(texto):
    """Minúsculas sem acento, separadores viram hífen (chave de nome)."""
    t = urllib.parse.unquote(str(texto))
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


def _chave(nome):
    k = _norm(nome)
    return ALIASES.get(k, k)


def _nome_do_slug(chave):
    partes = [p if p in ("de", "da", "do", "das", "dos") else p.capitalize()
              for p in chave.split("-")]
    return " ".join(partes)


def _parse_odt(dados):
    """Extrai parlamentar/mês/ano/valor do demonstrativo ODT; None se não der."""
    try:
        z = zipfile.ZipFile(io.BytesIO(dados))
        raiz = ET.fromstring(z.read("content.xml"))
    except Exception:
        return None
    texto = re.sub(r"\s+", " ", " ".join(raiz.itertext()))
    m_valor = re.search(r"DESPESA INDENIZADA NO M[ÊE]S:?\s*(?:R\$)?\s*([\d.]+,\d{2})",
                        texto, re.I)
    if not m_valor:
        # Alguns demonstrativos deixam o campo em branco (o valor cai no
        # SALDO DO MÊS): indenizada = soma parcial menos o não ressarcido
        # ("Acima do Limite Mensal", negativo quando existe).
        m_soma = re.search(r"SOMA PARCIAL\s*(?:R\$)?\s*([\d.]+,\d{2})", texto, re.I)
        if not m_soma or not re.search(r"DESPESA INDENIZADA NO M[ÊE]S", texto, re.I):
            return None
        m_acima = re.search(r"Acima do Limite Mensal:\s*(-?[\d.]+,\d{2})", texto, re.I)
        valor = _valor_br(m_soma.group(1)) + (
            _valor_br(m_acima.group(1)) if m_acima else 0.0)
    else:
        valor = _valor_br(m_valor.group(1))
    # Mês vem após "Mês:" ou solto após o nome (ex.: "... PICANCO JANEIRO").
    meses_txt = "|".join(k for k in MESES if len(k) > 3)
    cabecalho = "-" + _norm(texto.split("Resolução")[0]) + "-"
    m_mes = re.search(r"-(" + meses_txt + r")-", cabecalho)
    m_ano = re.search(r"PARLAMENTAR-?\s*(20\d{2})", texto, re.I)
    m_nome = re.search(r"Parlamentar:\s*(.+?)(?:\s+M[êe]s:|\s+(?:" +
                       "|".join(k.upper() for k in MESES if len(k) > 3) + r")\b)",
                       texto, re.I)
    if not (m_mes and m_ano):
        return None
    return {"nome": (m_nome.group(1).strip() if m_nome else ""),
            "mes": MESES[m_mes.group(1)], "ano": int(m_ano.group(1)),
            "valor": round(valor, 2)}


def _confere(parsed, chave, ano, mes):
    """O arquivo tem de ser daquele deputado-mês (nome interno varia:
    ex. PORTELLA no documento vs Portela no slug — exige 1º nome + outro)."""
    if not parsed or parsed["ano"] != ano or parsed["mes"] != mes:
        return False
    tokens_doc = set(_chave(parsed["nome"]).split("-"))
    tokens_chave = set(chave.split("-"))
    return chave.split("-")[0] in tokens_doc and len(tokens_doc & tokens_chave) >= 2


# ---------------- regime antigo (até ago/2025) ----------------

def _grupos_antigos():
    """(chave, ano, mes) -> [(lastmod, slug)] a partir dos sitemaps."""
    grupos = {}
    with ThreadPoolExecutor(max_workers=4) as ex:
        xmls = list(ex.map(
            lambda i: baixar(f"{BASE}/wp-sitemap-posts-wpdmpro-{i}.xml", 2).decode(
                "utf-8", "replace"), range(1, 5)))
    for i in range(5, 10):  # sitemap pode crescer; 404 encerra
        try:
            xmls.append(baixar(f"{BASE}/wp-sitemap-posts-wpdmpro-{i}.xml", 1).decode(
                "utf-8", "replace"))
        except Exception:
            break
    for xml in xmls:
        for url, lastmod in re.findall(r"<loc>([^<]+)</loc><lastmod>([^<]+)</lastmod>", xml):
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            m = re.match(r"dep-(.+)-(" + "|".join(MESES) + r")(?:-(\d{4}))?(?:-\d+)?$",
                         _norm(slug))
            if not m:
                continue
            chave, mes = _chave(m.group(1)), MESES[m.group(2)]
            if m.group(3):
                ano = int(m.group(3))
            else:  # slug só com mês abreviado: ano vem da data de publicação
                ano = int(lastmod[:4]) - (1 if mes > int(lastmod[5:7]) else 0)
            if ano in ANOS and (ano, mes) < (2025, 9):
                grupos.setdefault((chave, ano, mes), []).append((lastmod, slug))
    return grupos


def _eh_odt(url):
    """HEAD para não baixar PDF de 437 KB à toa; None se HEAD falhar."""
    try:
        req = urllib.request.Request(url, headers=UA, method="HEAD")
        with urllib.request.urlopen(req, timeout=30) as r:
            tipo = (r.headers.get("Content-Type") or "").lower()
            nome = (r.headers.get("Content-Disposition") or "").lower()
        return "opendocument" in tipo or ".odt" in nome
    except Exception:
        return None


def _valor_antigo(item):
    """Um deputado-mês do regime antigo -> (chave, ano, mes, valor) ou erro."""
    (chave, ano, mes), slugs = item
    ultimo_erro = "sem slug"
    for _lastmod, slug in sorted(slugs, reverse=True):  # republicação mais nova 1º
        try:
            pagina = baixar(f"{BASE}/download/{slug}/", 3).decode("utf-8", "replace")
            m = re.search(r"wpdmdl=(\d+)", pagina)
            if not m:
                ultimo_erro = f"{slug}: sem wpdmdl"
                continue
            wid = int(m.group(1))
            tamanho = re.search(r"([\d.,]+)\s*KB", pagina)
            eh_odt = tamanho and _valor_br(tamanho.group(1)) < 100
            # Par PDF+ODT tem ids consecutivos; ordem varia.
            candidatos = [wid] if eh_odt else [wid + 1, wid - 1, wid]
            for cand in candidatos:
                url = f"{BASE}/?wpdmdl={cand}"
                if _eh_odt(url) is False:
                    continue
                parsed = _parse_odt(baixar(url, 3))
                if _confere(parsed, chave, ano, mes):
                    return (chave, ano, mes, parsed["valor"], None)
                ultimo_erro = f"{slug}: arquivo {cand} não confere"
        except Exception as e:
            ultimo_erro = f"{slug}: {e}"
    return (chave, ano, mes, None, ultimo_erro)


def _coletar_antigo():
    grupos = _grupos_antigos()
    if len(grupos) < 100:
        raise ValueError(f"RR antigo: só {len(grupos)} deputado-mês nos sitemaps")
    valores, falhas, pendentes = {}, [], []
    feitos = 0
    with ThreadPoolExecutor(max_workers=16) as ex:
        for item, (chave, ano, mes, valor, erro) in zip(
                sorted(grupos.items()),
                ex.map(_valor_antigo, sorted(grupos.items()))):
            feitos += 1
            if feitos % 200 == 0:
                print(f"RR antigo: {feitos}/{len(grupos)}", flush=True)
            if valor is None:
                pendentes.append(item)
            else:
                valores[(chave, ano, mes)] = valor
    # O servidor devolve 500 sob carga em algumas páginas; segunda passada
    # sequencial (sem concorrência) costuma resolver.
    for item in pendentes:
        chave, ano, mes, valor, erro = _valor_antigo(item)
        if valor is None:
            falhas.append(f"{chave} {ano}-{mes:02d}: {erro}")
        else:
            valores[(chave, ano, mes)] = valor
    return valores, falhas


# ---------------- regime novo (set/2025+) ----------------

def _post_pasta(nonce, nome, caminho):
    dados = urllib.parse.urlencode({
        "action": "wpdf_load_folder_data", "sid": "9", "wpdf_nonce": nonce,
        "folder_name": nome, "folder_path": caminho}).encode()
    erro = None
    for i in range(3):
        try:
            req = urllib.request.Request(BASE + "/wp-admin/admin-ajax.php",
                                         data=dados, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())["inner_content"]
        except Exception as e:
            erro = e
            time.sleep(2 * (i + 1))
    raise erro


def _arquivos_novos():
    """[(nome_arquivo, url)] dos ODT da árvore Ano/Mês do widget Drive."""
    pagina = baixar(PAGINA_NOVA, 2).decode("utf-8", "replace")
    m = re.search(r'wpdf_nonce["\']?\s*[:=]\s*["\']([^"\']+)', pagina)
    if not m:
        raise ValueError("RR novo: wpdf_nonce não encontrado na página")
    nonce = m.group(1)
    arquivos, pilha = [], [("", "")]
    while pilha:
        nome, caminho = pilha.pop()
        conteudo = _post_pasta(nonce, nome, caminho)
        for pasta, caminho_pasta in re.findall(
                r'data-type="folder" data-name="([^"]+)" data-path="([^"]+)"', conteudo):
            pilha.append((html_mod.unescape(pasta),
                          html_mod.unescape(caminho_pasta).rstrip("/")))
        for arquivo, href in re.findall(
                r'data-name="([^"]+\.odt)"[^>]*>.*?href="([^"]*wpdf_download[^"]*)"',
                conteudo, re.S):
            arquivos.append((html_mod.unescape(arquivo), html_mod.unescape(href)))
    if not arquivos:
        raise ValueError("RR novo: nenhum ODT na árvore")
    return arquivos


def _valor_novo(item):
    arquivo, url = item
    m = re.match(r"Dep\.\s*(.+?)\s*-\s*([A-Za-zçÇ]+)\s+(\d{4})\s*\.odt$", arquivo)
    if not m:
        return (None, None, None, None, f"nome inesperado: {arquivo}")
    nome, mes, ano = m.group(1).strip(), MESES.get(_norm(m.group(2))), int(m.group(3))
    chave = _chave(nome)
    try:
        parsed = _parse_odt(baixar(url, 3))
    except Exception as e:
        return (chave, ano, mes, None, f"{arquivo}: {e}")
    if not mes and parsed:  # erro de digitação no nome (ex.: "Setembo")
        mes, ano = parsed["mes"], parsed["ano"]
    if not mes or ano not in ANOS:
        return (chave, ano, mes, None, f"fora do período: {arquivo}")
    if not _confere(parsed, chave, ano, mes):
        return (chave, ano, mes, None, f"{arquivo}: conteúdo não confere ({parsed})")
    return (chave, ano, mes, parsed["valor"], nome)


def _coletar_novo():
    arquivos = _arquivos_novos()
    valores, falhas, nomes = {}, [], {}
    with ThreadPoolExecutor(max_workers=16) as ex:
        for chave, ano, mes, valor, extra in ex.map(_valor_novo, arquivos):
            if valor is None:
                falhas.append(str(extra))
            else:
                valores[(chave, ano, mes)] = valor
                nomes[chave] = extra  # nome com acento do arquivo
    return valores, falhas, nomes


# ---------------- junção ----------------

def coletar_rr():
    valores, falhas, nomes, regimes, limitacoes = {}, [], {}, {}, []
    try:
        antigos, falhas_antigos = _coletar_antigo()
        valores.update(antigos)
        falhas += falhas_antigos
        regimes["ate_ago2025"] = len(antigos)
        for chave, _ano, _mes in antigos:
            nomes.setdefault(chave, _nome_do_slug(chave))
    except Exception as e:
        limitacoes.append(f"regime até ago/2025 falhou: {e}")
    try:
        novos, falhas_novos, nomes_novos = _coletar_novo()
        for k, v in novos.items():
            valores.setdefault(k, v)  # sem dupla contagem se houver sobreposição
        falhas += falhas_novos
        regimes["desde_set2025"] = len(novos)
        nomes.update(nomes_novos)
    except Exception as e:
        limitacoes.append(f"regime desde set/2025 falhou: {e}")
    if not valores:
        raise ValueError("RR: nenhum regime coletou (" + "; ".join(limitacoes) + ")")

    somas = {}
    for (chave, ano, _mes), valor in valores.items():
        somas.setdefault(nomes[chave], {})
        somas[nomes[chave]][str(ano)] = somas[nomes[chave]].get(str(ano), 0) + valor
    resultado = _montar(
        "RR", "Assembleia Legislativa de Roraima",
        "Verba indenizatória (despesa indenizada; quase todos no teto de R$ 50 mil/mês)",
        "Transparência da ALE-RR (transparencia.al.rr.leg.br)",
        somas, 20, 40, BASE + "/download-category/verbas-indenizatorias/")
    meses = sorted({f"{ano}-{mes:02d}" for _c, ano, mes in valores})
    por_mes = {}
    for _c, ano, mes in valores:
        por_mes[f"{ano}-{mes:02d}"] = por_mes.get(f"{ano}-{mes:02d}", 0) + 1
    resultado["cobertura"] = {
        "meses": meses, "deputado_meses": len(valores), "regimes": regimes,
        "por_mes": dict(sorted(por_mes.items())), "falhas": falhas}
    if limitacoes:
        resultado["observacao"] = "Coleta parcial: " + "; ".join(limitacoes)
    return resultado


def main():
    inicio = time.time()
    resultado = coletar_rr()
    with open("/tmp/rr.json", "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    totais = sorted(d["verba_total"] for d in resultado["deputados"])
    tipico = totais[len(totais) // 2] if len(totais) % 2 else \
        (totais[len(totais) // 2 - 1] + totais[len(totais) // 2]) / 2
    cob = resultado["cobertura"]
    print(f"RR: {len(totais)} deputados, típico R$ {tipico:,.2f}, "
          f"{cob['deputado_meses']} deputado-mês, meses {cob['meses'][0]}..{cob['meses'][-1]} "
          f"({len(cob['meses'])} meses), regimes {cob['regimes']}, "
          f"falhas {len(cob['falhas'])}, {time.time() - inicio:.0f}s")
    for falha in cob["falhas"][:20]:
        print("FALHA", falha, file=sys.stderr)
    if "observacao" in resultado:
        print(resultado["observacao"], file=sys.stderr)


if __name__ == "__main__":
    main()
