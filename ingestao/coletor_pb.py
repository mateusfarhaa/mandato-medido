#!/usr/bin/env python3
"""Coletor PB do Mandato Medido (ainda não ligado em estadual.py).

Fonte oficial: ALPB, Transparência > Deputados > VIAP
(https://www.al.pb.leg.br/transparencia/deputados/viap-v2). A página
deixou de ser vazia: formulário GET tipo_viap=deputados&ano_viap&mes_viap
lista os 36 gabinetes do mês (suplentes entram/saem) e, com &deputado=ID,
linka a planilha de prestação de contas daquele deputado/mês em
wp-content/uploads (viewer do Office em volta; o src= é o arquivo).

Arquivo por deputado/mês, item a item (fornecedor, subitem, valor):
- até ~2025: ODS "AAAAMM-NOME-COMPLETO.ods"
- dez/2025 em diante: XLSX "prestacao_contas_NOME_AAAA_Mes.xlsx"
Ambos trazem "Total de Despesas" e "Reembolso" (crédito de R$ 50 mil/mês
+ saldo anterior); usamos o Reembolso, que é o que a Casa pagou.
Cobertura medida em 2026-12-29: 2023-01 a 2026-11, 36/mês.

Custo: ~47 meses x 36 = ~1,7 mil páginas + ~1,7 mil arquivos de
5-10 KB. Para a coleta diária, cachear meses fechados e baixar só o
mês corrente (e o anterior, que pode ser retificado).

Uso: python3 coletor_pb.py [saida.json]   (padrão: /tmp/pb.json)
"""
import html, io, json, re, sys, time, unicodedata, urllib.parse
import urllib.request, zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from estadual import _montar, _valor_br, ANOS  # noqa: E402

UA = {"User-Agent": "MandatoMedido/1.0 (observabilidade publica)"}
BASE = ("https://www.al.pb.leg.br/transparencia/deputados/viap-v2"
        "?tipo_viap=deputados")


def _baixar(url, tentativas=3):
    url = urllib.parse.quote(url, safe=":/?&=#%+@!$'()*+,;~")
    erro = None
    for i in range(tentativas):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001 - retry generico
            erro = e
            time.sleep(2 * (i + 1))
    raise erro


def _norm(nome):
    s = unicodedata.normalize("NFKD", nome or "")
    s = s.encode("ascii", "ignore").decode().upper()
    return re.sub(r"\s+", " ", s).strip()


def _linhas_ods(dados):
    x = zipfile.ZipFile(io.BytesIO(dados)).read("content.xml").decode(
        "utf-8", "replace")
    linhas = []
    for row in re.findall(r"<table:table-row.*?</table:table-row>", x, re.S):
        celulas = []
        for attrs, inner in re.findall(
                r"<table:table-cell([^>]*)>(.*?)</table:table-cell>",
                row, re.S):
            txt = " ".join(re.findall(r"<text:p[^>]*>(.*?)</text:p>",
                                      inner, re.S))
            txt = html.unescape(re.sub(r"<[^>]+>", "", txt)).strip()
            valor = re.search(r'office:value="([^"]+)"', attrs)
            celulas.append(float(valor.group(1)) if valor else txt)
        linhas.append(celulas)
    return linhas


def _linhas_xlsx(dados):
    z = zipfile.ZipFile(io.BytesIO(dados))
    compartilhadas = []
    if "xl/sharedStrings.xml" in z.namelist():
        x = z.read("xl/sharedStrings.xml").decode("utf-8", "replace")
        compartilhadas = [html.unescape(re.sub(r"<[^>]+>", "", s))
                          for s in re.findall(r"<si>(.*?)</si>", x, re.S)]
    folha = [n for n in z.namelist()
             if re.match(r"xl/worksheets/sheet\d+\.xml", n)][0]
    x = z.read(folha).decode("utf-8", "replace")
    linhas = []
    for row in re.findall(r"<row[^>]*>(.*?)</row>", x, re.S):
        celulas = []
        for attrs, inner in re.findall(r"<c ([^>]*)>(.*?)</c>", row, re.S):
            v = re.search(r"<v>([^<]*)</v>", inner)
            v = v.group(1) if v else ""
            if 't="s"' in attrs and v:
                celulas.append(compartilhadas[int(v)])
            elif 't="inlineStr"' in attrs:
                celulas.append(html.unescape(
                    re.sub(r"<[^>]+>", "", inner)).strip())
            else:
                try:
                    celulas.append(float(v))
                except ValueError:
                    celulas.append(v)
        linhas.append(celulas)
    return linhas


def _extrair(dados):
    """Planilha -> (nome_completo, reembolso)."""
    nomes = zipfile.ZipFile(io.BytesIO(dados)).namelist()
    ods = "content.xml" in nomes
    linhas = _linhas_ods(dados) if ods else _linhas_xlsx(dados)
    nome, reembolso, col_nome = None, None, 1
    for celulas in linhas:
        cab = [_norm(c) if isinstance(c, str) else "" for c in celulas]
        if "COMPETENCIA" in cab:  # cabecalho define a coluna do nome
            for alvo in ("NOME COMPLETO", "DEPUTADO", "NOME"):
                if alvo in cab:
                    col_nome = cab.index(alvo)
                    break
            continue
        textos = [c for c in celulas if isinstance(c, str) and c.strip()]
        if any(t.strip().lower().startswith("reembolso") for t in textos):
            numeros = [c for c in celulas if isinstance(c, float)]
            if numeros:
                reembolso = numeros[-1]
            else:  # valor como texto BR na mesma linha
                for t in textos:
                    v = _valor_br(t.split(":")[-1])
                    if v:
                        reembolso = v
        if nome is None and textos and re.search(r"de \d{4}", textos[0]) \
                and col_nome < len(celulas) \
                and isinstance(celulas[col_nome], str):
            nome = celulas[col_nome]
    if reembolso is None:
        raise ValueError("sem linha Reembolso")
    return nome, reembolso


def _deputados_do_mes(ano, mes):
    pagina = _baixar(f"{BASE}&ano_viap={ano}&mes_viap={mes}").decode(
        "utf-8", "replace")
    m = re.search(r'<select name="deputado".*?</select>', pagina, re.S)
    if not m:
        return []
    return re.findall(r"<option\s+value='(\d+)'>([^<]*)", m.group(0))


def _coletar_um(tarefa):
    ano, mes, dep_id, rotulo = tarefa
    pagina = _baixar(
        f"{BASE}&ano_viap={ano}&mes_viap={mes}&deputado={dep_id}"
    ).decode("utf-8", "replace")
    links = [urllib.parse.unquote(l)
             for l in re.findall(r"src=([^'\"&]+)", pagina)]
    links = [l for l in links if "/wp-content/uploads/" in l]
    if not links:
        return ano, mes, rotulo, None, None, "sem arquivo linkado"
    try:
        nome, reembolso = _extrair(_baixar(links[0]))
    except Exception as e:  # noqa: BLE001 - vira falha registrada
        return ano, mes, rotulo, None, None, f"{links[0]}: {e}"
    return ano, mes, rotulo, nome, reembolso, None


def coletar_pb():
    tarefas, meses = [], []
    for ano in ANOS:
        for mes in range(1, 13):
            deputados = _deputados_do_mes(ano, mes)
            if not deputados:
                continue
            meses.append(f"{ano}-{mes:02d}")
            tarefas += [(ano, mes, dep_id, rotulo)
                        for dep_id, rotulo in deputados]
    if len(meses) < 36:
        raise ValueError(f"PB: só {len(meses)} meses com deputados")

    # cache por deputado-mes: a coleta e longa e o site, lento;
    # retomar nao rebaixa o que ja veio (apagar /tmp/pb-cache.json
    # para forcar coleta limpa)
    cache_path = Path("/tmp/pb-cache.json")
    cache = json.loads(cache_path.read_text()) if cache_path.exists() \
        else {}
    from datetime import date
    hoje = date.today()
    corte = hoje.year * 12 + hoje.month - 1
    pendentes = [t for t in tarefas
                 if f"{t[0]}-{t[1]:02d}-{t[2]}" not in cache
                 or t[0] * 12 + t[1] >= corte]  # mês recente nunca congela
    print(f"PB: {len(tarefas)} deputado-mês, {len(pendentes)} a baixar",
          file=sys.stderr)
    with ThreadPoolExecutor(max_workers=12) as ex:
        for i, (ano, mes, dep_id, rotulo, nome, valor, erro) in enumerate(
                ex.map(lambda t: (*t, *_coletar_um(t)[3:]), pendentes), 1):
            cache[f"{ano}-{mes:02d}-{dep_id}"] = [rotulo, nome, valor, erro]
            if i % 100 == 0:
                cache_path.write_text(json.dumps(cache, ensure_ascii=False))
                print(f"PB: {i}/{len(pendentes)}", file=sys.stderr)
    cache_path.write_text(json.dumps(cache, ensure_ascii=False))

    somas, rotulos, falhas, por_mes = {}, {}, [], Counter()
    for ano, mes, dep_id, rotulo in tarefas:
        rotulo, nome, valor, erro = cache[f"{ano}-{mes:02d}-{dep_id}"]
        if erro or valor is None:
            falhas.append(f"{ano}-{mes:02d} {rotulo}: {erro}")
            continue
        chave = _norm(nome) or _norm(rotulo)
        rotulos.setdefault(chave, Counter())[rotulo.strip()] += 1
        anos = somas.setdefault(chave, {})
        anos[str(ano)] = anos.get(str(ano), 0.0) + valor
        por_mes[f"{ano}-{mes:02d}"] += 1

    somas = {rotulos[chave].most_common(1)[0][0]: anos
             for chave, anos in somas.items()}
    resultado = _montar(
        "PB", "Assembleia Legislativa da Paraíba",
        "VIAP reembolsada pela Casa (teto R$ 50 mil/mês + saldo)",
        "ALPB, Transparência > VIAP, planilhas de prestação de contas "
        "por deputado/mês (al.pb.leg.br)",
        somas, 36, 80,
        "https://www.al.pb.leg.br/transparencia/deputados/viap-v2")
    if tarefas and len(falhas) / len(tarefas) > 0.05:
        raise ValueError(
            f"PB: {len(falhas)}/{len(tarefas)} deputado-mês com falha "
            "(acima de 5%) — coleta rejeitada, mantém o dado anterior")
    resultado["cobertura"] = {
        "meses": meses, "deputado_meses": sum(por_mes.values()),
        "por_mes": dict(sorted(por_mes.items())), "falhas": falhas}
    if falhas:
        resultado["observacao"] = (
            f"Coleta parcial: {len(falhas)} deputado-mês sem arquivo/"
            "reembolso (ver cobertura.falhas)")
    return resultado


def main():
    inicio = time.time()
    resultado = coletar_pb()
    saida = sys.argv[1] if len(sys.argv) > 1 else "/tmp/pb.json"
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    totais = sorted(d["verba_total"] for d in resultado["deputados"])
    tipico = totais[len(totais) // 2] if len(totais) % 2 else \
        (totais[len(totais) // 2 - 1] + totais[len(totais) // 2]) / 2
    cob = resultado["cobertura"]
    print(f"PB: {len(totais)} deputados, típico R$ {tipico:,.2f}, "
          f"{cob['deputado_meses']} deputado-mês, meses "
          f"{cob['meses'][0]}..{cob['meses'][-1]} ({len(cob['meses'])}), "
          f"falhas {len(cob['falhas'])}, {time.time() - inicio:.0f}s")
    for falha in cob["falhas"][:20]:
        print("FALHA", falha, file=sys.stderr)
    if "observacao" in resultado:
        print(resultado["observacao"], file=sys.stderr)


if __name__ == "__main__":
    main()
