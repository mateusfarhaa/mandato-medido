#!/usr/bin/env python3
"""Coletor PI do Mandato Medido (ainda não ligado em estadual.py).

Fonte oficial: Portal da Transparência da ALEPI, grid ScriptCase
"Verbas Indenizatórias" (grid_transp_publico_gecop), item a item por
parlamentar/competência/subcota, com o PDF do documento de cada item
(../_lib/file/doc/gecop/AAAAMM_<id>_<hash>.pdf). É a CEAP do Ato da
Mesa Diretora nº 649/2023; a própria grid avisa que o valor definitivo
só fecha após o prazo de apresentação da documentação (§ 11, art. 4º).

Correção do levantamento anterior: o menu existe sim (currency_exchange
"Verbas Indenizatórias" em control_publicados). A API de dados abertos
(/api/documentation) só expõe /despesas, execução orçamentária agregada
por elemento, sem favorecido — não serve por deputado. A exportação CSV
da grid responde 500 na geração (testado 2026-12-29, filtrado e com os
campos completos do formulário), então a coleta pagina a grid.

Mecânica ScriptCase (sessão com cookies):
1. GET grid -> script_case_init da sessão.
2. POST index.php nmgp_opcao=ajax_navigate&opc=interativ_search com
   parm=mv_legis__DL__Legislatura__DL__nn__DL__5##@@20a Legislatura
   (2023 a 2026)__DL__S__DL__N  (filtro da 20ª legislatura; sem ele são
   62.414 registros desde 2011, com ele 11.348 em 2026-12-29).
3. opc=muda_qt_linhas&parm=2000 (aceita além dos 80 do select) e
   opc=rec&parm=<primeiro registro da página> para paginar.
4. Linhas vêm em sc_grid_body com spans id_sc_field_mv_{legis,
   parlamentar,competencia,subcota,valor}_<n>.

Competência de 01/2023 a 11/2026 na data do teste (dez/2026 ainda não
publicado). Valor somado por ano da competência, não do pagamento.
Uso: python3 coletor_pi.py [saida.json]   (padrão: /tmp/pi.json)
"""
import html as html_mod
import http.cookiejar
import json
import re
import statistics
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from estadual import _montar, _valor_br, ANOS  # noqa: E402

BASE = "https://transparencia.al.pi.leg.br/grid_transp_publico_gecop/"
UA = {"User-Agent": "Mozilla/5.0 (MandatoMedido/1.0; observabilidade publica)"}
POR_PAGINA = 2000
FILTRO_LEGISLATURA = ("mv_legis__DL__Legislatura__DL__nn__DL__"
                      "5##@@20a Legislatura (2023 a 2026)__DL__S__DL__N")
PARTICULAS = {"de", "da", "do", "das", "dos", "e"}


def _nome_titulo(nome):
    return " ".join(p if p in PARTICULAS else p.capitalize()
                    for p in nome.strip().lower().split())


class _Sessao:
    def __init__(self):
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.init = None

    def _req(self, url, data=None):
        erro = None
        for tentativa in range(3):
            try:
                req = urllib.request.Request(url, data=data, headers=UA)
                with self.opener.open(req, timeout=180) as resp:
                    return resp.read()
            except Exception as e:  # servidor lento/instável: tenta de novo
                erro = e
                time.sleep(3 * (tentativa + 1))
        raise erro

    def abrir_grid(self):
        texto = self._req(BASE).decode("utf-8", "replace")
        m = re.search(r'name="script_case_init" value="(\d+)"', texto)
        if not m:
            raise ValueError("PI: script_case_init não encontrado na grid")
        self.init = m.group(1)

    def ajax(self, opc, parm):
        dados = urllib.parse.urlencode({
            "nmgp_opcao": "ajax_navigate", "script_case_init": self.init,
            "opc": opc, "parm": parm}).encode()
        resposta = json.loads(self._req(BASE + "index.php", dados))
        campos = {x["field"]: x["value"] for x in resposta.get("setValue", [])}
        if "sc_grid_body" not in campos:
            raise ValueError(f"PI: ajax {opc} sem sc_grid_body")
        return campos


def _total_registros(campos):
    bot = re.sub(r"<[^>]+>", " ", campos.get("sc_grid_toobar_bot", ""))
    m = re.search(r"\[\s*1 a\s+(\d+)\s+de\s+(\d+)\s*\]", bot)
    if not m:
        raise ValueError("PI: total de registros não encontrado na grid")
    return int(m.group(2))


def _linhas(corpo):
    """[(legislatura, parlamentar, competencia, valor)] da página."""
    colunas = {}
    for campo in ("mv_legis", "mv_parlamentar", "mv_competencia", "mv_valor"):
        colunas[campo] = re.findall(
            r'id_sc_field_%s_\d+">([^<]+)</span>' % campo, corpo)
    tamanhos = {len(v) for v in colunas.values()}
    if len(tamanhos) != 1:
        raise ValueError(f"PI: colunas desencontradas {tamanhos}")
    return list(zip(colunas["mv_legis"], colunas["mv_parlamentar"],
                    colunas["mv_competencia"], colunas["mv_valor"]))


def coletar_pi():
    sessao = _Sessao()
    sessao.abrir_grid()
    campos = sessao.ajax("interativ_search", FILTRO_LEGISLATURA)
    total = _total_registros(campos)
    if not (5_000 <= total <= 30_000):
        raise ValueError(f"PI: {total} registros, fora do esperado")

    somas, meses, registros = {}, set(), 0
    inicio = 1
    while inicio <= total:
        if inicio == 1:
            campos = sessao.ajax("muda_qt_linhas", str(POR_PAGINA))
        else:
            campos = sessao.ajax("rec", str(inicio))
        linhas = _linhas(campos["sc_grid_body"])
        esperado = min(POR_PAGINA, total - inicio + 1)
        if len(linhas) != esperado:
            raise ValueError(
                f"PI: página do registro {inicio} com {len(linhas)} "
                f"linhas, esperado {esperado}")
        for legis, nome, competencia, valor in linhas:
            if "20a Legislatura" not in html_mod.unescape(legis):
                raise ValueError(f"PI: legislatura inesperada {legis!r}")
            m = re.fullmatch(r"(\d{2})/(\d{4})", competencia.strip())
            if not m or int(m.group(2)) not in ANOS:
                raise ValueError(f"PI: competência inesperada {competencia!r}")
            mes, ano = m.group(1), m.group(2)
            meses.add(f"{ano}-{mes}")
            nome = _nome_titulo(html_mod.unescape(nome))
            somas.setdefault(nome, {})
            somas[nome][ano] = somas[nome].get(ano, 0) + _valor_br(valor)
            registros += 1
        print(f"PI: {registros}/{total} registros", flush=True)
        inicio += POR_PAGINA

    resultado = _montar(
        "PI", "Assembleia Legislativa do Piauí",
        "Verba indenizatória / CEAP (reembolsos por competência)",
        "Transparência da ALEPI (transparencia.al.pi.leg.br, "
        "grid_transp_publico_gecop)",
        somas, 28, 60, BASE)
    resultado["cobertura"] = {
        "registros": registros,
        "meses": sorted(meses),
    }
    return resultado


def main():
    inicio = time.time()
    resultado = coletar_pi()
    saida = sys.argv[1] if len(sys.argv) > 1 else "/tmp/pi.json"
    with open(saida, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    totais = sorted(d["verba_total"] for d in resultado["deputados"])
    cob = resultado["cobertura"]
    por_ano = {}
    for d in resultado["deputados"]:
        for ano, v in d["verba_ano"].items():
            por_ano[ano] = por_ano.get(ano, 0) + v
    print(f"PI: {len(totais)} deputados, típico "
          f"R$ {statistics.median(totais):,.2f}, {cob['registros']} registros, "
          f"meses {cob['meses'][0]}..{cob['meses'][-1]} ({len(cob['meses'])}), "
          f"{time.time() - inicio:.0f}s -> {saida}")
    print("por ano:", {a: round(v, 2) for a, v in sorted(por_ano.items())})


if __name__ == "__main__":
    main()
