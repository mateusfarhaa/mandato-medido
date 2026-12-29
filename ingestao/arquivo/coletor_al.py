"""Coletor AL (VIAP) — PDFs mensais por deputado no Plone da ALEAL.

Estrutura oficial (testada em 2026-12-28):
  .../viap-verba-indenizatoria-de-atividade-parlamentar/{ano}/{deputado}/{mes}
  - a página do ano lista os deputados; a do deputado lista os meses
    (links terminados em /view); o mês sem /view é o PDF direto.
  - o PDF traz a tabela de itens e a linha TOTAL; quando há complementar,
    é uma segunda tabela (geralmente 2ª página) com TOTAL próprio no
    mesmo PDF. Somamos todos os TOTALs do PDF (principal + complementar).
  - tabela pode ocupar 2 páginas (TOTAL só na última) e pode haver página
    só de declaração, sem valor.

Limitação conhecida: quase todos os PDFs de 2023-2026 são escaneados sem
camada de texto (amostra de junho/2023: 2 de 9 com texto, e esse texto é
OCR antigo da própria casa). Por isso a extração é: pdftotext quando há
TOTAL legível; senão OCR (pdftoppm 200dpi + tesseract por, psm 4, com
remoção de linhas da tabela via numpy/PIL quando disponíveis).
Dependências de sistema: poppler-utils (pdftotext/pdftoppm) e
tesseract-ocr + tesseract-ocr-por. Sem elas, levanta erro claro.

Outras limitações declaradas:
  - teto mensal de R$ 39.150 aplicado por PDF: quando o TOTAL impresso
    passa do teto, a casa corrige à mão para 39.150 (conferido em PDFs
    de 2023, 2025 e 2026); principal + complementar também é limitado
    ao teto, pois é o máximo reembolsável no mês.
  - OCR pode errar dígito; valores fora de (0, 70 mil] são descartados e
    o PDF entra na lista de falhas impressa ao final. Se >10% dos PDFs
    falharem, a coleta levanta erro em vez de publicar número furado.
  - cache local em /tmp/mandato-al-cache (por URL) só para retomada de
    rodada interrompida; AL_SEM_CACHE=1 desliga. Em CI ele não persiste,
    então a rodada diária re-OCRiza tudo: ~1.214 PDFs (2023-2026).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from estadual import ANOS, UA, _montar, _valor_br, baixar

BASE = ("https://www.al.al.leg.br/transparencia/orcamento-e-financas/"
        "viap-verba-indenizatoria-de-atividade-parlamentar")
CACHE = os.environ.get("AL_CACHE", "/tmp/mandato-al-cache")
DINHEIRO = re.compile(r"\d{1,3}(?:\.\d{3})+,\d{2}|\d+,\d{2}|\d{1,3}\.\d{3}\.\d{2}")
TOTAL = re.compile(r"(?i)\b[TM]OTAL\b")
TETO = 39150.0  # teto mensal da VIAP (correções manuscritas nos PDFs)


def _links(html, prefixo):
    """(url, título) dos links filhos diretos sob prefixo, sem duplicar."""
    vistos = {}
    for href, titulo in re.findall(r'href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        titulo = " ".join(re.sub(r"<[^>]+>", "", titulo).split())
        if (href.startswith(prefixo) and "Leia mais" not in titulo
                and href.rstrip("/") != prefixo.rstrip("/")):
            vistos.setdefault(href, titulo)
    return vistos


def _deputados(ano):
    html = baixar(f"{BASE}/{ano}").decode("utf-8", "replace")
    deps = {}
    for url, nome in _links(html, f"{BASE}/{ano}/").items():
        slug = url.rstrip("/").rsplit("/", 1)[-1]
        if re.fullmatch(r"[a-z0-9-]+", slug) and slug != "rss" and len(nome) < 40:
            deps[url.rstrip("/")] = nome
    if not (20 <= len(deps) <= 45):
        raise ValueError(f"AL {ano}: {len(deps)} deputados, fora do esperado")
    return deps


def _meses(url_dep):
    """URLs dos PDFs mensais do deputado (filhos com link /view)."""
    html = baixar(url_dep).decode("utf-8", "replace")
    return sorted({u[:-len("/view")] for u in _links(html, url_dep + "/")
                   if u.endswith("/view")})


_ALIASES = {"delegado leonan": "delegado leonam",
            "doutor wanderley": "dr wanderley"}


def _canon(nome):
    """Chave estável entre anos (acentos/pontuação variam na listagem)."""
    s = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    s = " ".join(s.split())
    return _ALIASES.get(s, s)


def _dinheiros(texto):
    texto = re.sub(r"(\d)\.\s+(\d{3})", r"\1.\2", texto)
    valores = []
    for m in DINHEIRO.findall(texto):
        if m.count(".") >= 2 and "," not in m:  # OCR: 39.150.00
            m = m.rsplit(".", 1)[0] + "," + m.rsplit(".", 1)[1]
        v = _valor_br(m)
        if 0 < v <= 70000:
            valores.append(v)
    return valores


def _totais_pagina(texto):
    """Valores das linhas TOTAL da página (principal e/ou complementar)."""
    totais = []
    for m in TOTAL.finditer(texto):
        janela = texto[m.end():m.end() + 120]
        valores = _dinheiros(janela)
        if valores:
            totais.append(valores[0])
    return totais


def _valor_texto(paginas, so_explicito=False):
    """Soma dos TOTALs (>= R$ 500; abaixo é resíduo da correção manual).

    Sem TOTAL legível e sem so_explicito, maior valor da página: o TOTAL
    é a soma dos itens, logo >= qualquer item isolado.
    """
    totais = [v for p in paginas for v in _totais_pagina(p) if v >= 500]
    candidatos = [v for p in paginas for v in _dinheiros(p) if v >= 100]
    # TOTAL menor que um item isolado é a subtração manuscrita do teto
    # lida como total (ex.: "- 9.550,87" ao lado do TOTAL de 48.700,87).
    if totais and (not candidatos or sum(totais) >= 0.9 * max(candidatos)):
        return round(sum(totais), 2), "total"
    if so_explicito:
        return None, None
    if candidatos:
        return round(max(candidatos), 2), "maior-valor"
    return None, None


def _pdftotext(pdf):
    if not shutil.which("pdftotext"):
        return []
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(pdf)
        f.flush()
        saida = subprocess.run(["pdftotext", "-layout", f.name, "-"],
                               capture_output=True, text=True, timeout=120)
    return saida.stdout.split("\f")


def _limpar(pgm):
    """Binariza e apaga linhas longas da tabela (melhora o OCR do TOTAL)."""
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return pgm
    im = np.array(Image.open(pgm))
    preto = im < 160
    preto[preto.mean(axis=1) > 0.5, :] = False
    preto[:, preto.mean(axis=0) > 0.5] = False
    destino = pgm.rsplit(".", 1)[0] + "_limpa.png"
    Image.fromarray(np.where(preto, 0, 255).astype("uint8")).save(destino)
    return destino


def _ocr(pdf, psm="4"):
    faltam = [b for b in ("pdftoppm", "tesseract") if not shutil.which(b)]
    if faltam:
        raise RuntimeError(
            f"AL: PDF escaneado e falta {', '.join(faltam)} no sistema "
            "(instalar poppler-utils e tesseract-ocr-por)")
    with tempfile.TemporaryDirectory() as tmp:
        caminho = os.path.join(tmp, "doc.pdf")
        with open(caminho, "wb") as f:
            f.write(pdf)
        subprocess.run(["pdftoppm", "-gray", "-r", "200", caminho,
                        os.path.join(tmp, "pag")],
                       check=True, capture_output=True, timeout=300)
        paginas = []
        for nome in sorted(os.listdir(tmp)):
            if nome.startswith("pag") and nome.endswith(".pgm"):
                imagem = _limpar(os.path.join(tmp, nome))
                saida = subprocess.run(
                    ["tesseract", imagem, "stdout", "-l", "por", "--psm", psm],
                    capture_output=True, text=True, timeout=600)
                paginas.append(saida.stdout)
    return paginas


def _valor_pdf(url):
    """(valor do mês, método) de um PDF; cache local por URL p/ retomada."""
    chave = hashlib.sha1(url.encode()).hexdigest()
    arquivo = os.path.join(CACHE, chave + ".json")
    if not os.environ.get("AL_SEM_CACHE") and os.path.exists(arquivo):
        with open(arquivo) as f:
            d = json.load(f)
        return d["valor"], d["metodo"] + " (cache)"
    pdf = baixar(url)
    if not pdf.startswith(b"%PDF"):
        raise ValueError(f"AL: {url} não devolveu PDF")
    valor, metodo = _valor_texto(_pdftotext(pdf), so_explicito=True)
    if valor is None:
        # Passadas OCR: psm 4 e 6 acham o TOTAL rotulado na maioria;
        # psm 11 (esparso) resgata o maior valor quando o rótulo some.
        maior = None
        for psm in ("4", "6", "11"):
            paginas = _ocr(pdf, psm)
            valor, metodo = _valor_texto(paginas, so_explicito=True)
            if valor is not None:
                metodo = f"ocr{psm}-total"
                break
            candidato, _ = _valor_texto(paginas)
            if candidato and (maior is None or candidato > maior):
                maior = candidato
        if valor is None and maior is not None:
            valor, metodo = maior, "ocr-maior-valor"
    if valor is not None:
        valor = min(valor, TETO)
    if valor is None:
        raise ValueError(f"AL: nenhum TOTAL legível em {url}")
    if not os.environ.get("AL_SEM_CACHE"):
        os.makedirs(CACHE, exist_ok=True)
        with open(arquivo, "w") as f:
            json.dump({"url": url, "valor": valor, "metodo": metodo}, f)
    return valor, metodo


def coletar_al(anos=None, workers=None):
    anos = anos or ANOS
    workers = workers or int(os.environ.get("AL_WORKERS", "4"))
    nomes, listagens = {}, []  # canon -> nome de exibição (1ª forma vista)
    for ano in anos:
        for url_dep, nome in sorted(_deputados(ano).items()):
            nomes.setdefault(_canon(nome), nome)
            listagens.append((ano, _canon(nome), url_dep))
    jobs = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        for (ano, canon, _), meses in zip(
                listagens, ex.map(lambda x: _meses(x[2]), listagens)):
            jobs += [(ano, canon, url) for url in meses]
    print(f"AL: {len(jobs)} PDFs, {len(nomes)} deputados", flush=True)

    def um(job):
        ano, canon, url = job
        try:
            valor, metodo = _valor_pdf(url)
            return ano, canon, valor, metodo, None
        except Exception as e:  # falha isolada não derruba a coleta
            return ano, canon, 0.0, None, f"{url}: {e}"

    somas, falhas, metodos, feitos = {}, [], {}, 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for ano, canon, valor, metodo, erro in ex.map(um, jobs):
            feitos += 1
            if feitos % 100 == 0:
                print(f"AL: {feitos}/{len(jobs)} PDFs", flush=True)
            if erro:
                falhas.append(erro)
                continue
            metodos[metodo] = metodos.get(metodo, 0) + 1
            nome = nomes[canon]
            somas.setdefault(nome, {})
            somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
    print(f"AL: métodos {metodos}; falhas {len(falhas)}/{len(jobs)}", flush=True)
    for falha in falhas[:20]:
        print(f"AL FALHA {falha}", flush=True)
    if len(falhas) > 0.10 * len(jobs):
        raise ValueError(f"AL: {len(falhas)} PDFs ilegíveis, acima de 10%")
    return _montar(
        "AL", "Assembleia Legislativa de Alagoas",
        "Verba indenizatória (VIAP, PDFs mensais com OCR)",
        "Transparência da ALEAL (al.al.leg.br) — PDFs por deputado/mês, "
        "TOTAL principal + complementar via OCR",
        somas, 27, 45, BASE)


if __name__ == "__main__":
    import statistics
    import time
    inicio = time.time()
    resultado = coletar_al()
    with open("/tmp/al.json", "w") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    totais = [d["verba_total"] for d in resultado["deputados"]]
    print(f"AL: {len(totais)} deputados, típico (mediana do mandato) "
          f"R$ {statistics.median(totais):,.2f}, "
          f"{time.time() - inicio:.0f}s -> /tmp/al.json")
    for d in resultado["deputados"]:
        print(d["nome"], d["verba_ano"], d["verba_total"])
