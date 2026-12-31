#!/usr/bin/env python3
"""Gasto por vereador de Curitiba/PR — Câmara Municipal (fonte oficial).

Desenho de Curitiba (≠ SP capital): sem verba indenizatória/de gabinete
em dinheiro e sem cartão corporativo (o portal declara a inexistência
dos dois). Custo honesto por vereador = subsídio (remuneração bruta
real mês a mês, dezembro inclui 13º) + folha do gabinete (remuneração
bruta real dos servidores lotados em "GAB. VER. <nome>", dezembro
inclui 13º) + diárias/viagens quando a fonte publica (só 2026).

Fonte: Portal da Transparência da CMC na Betha Cloud
(transparencia.betha.cloud, portal pYH4AbLiIyAHwETflX8gpQ==), API
oficial api.transparencia.betha.cloud com token anônimo público
(scope transparencia.public, o mesmo do navegador do cidadão).
Consultas: 360083 Vereadores-Remunerações, 360084 Servidores e
Estagiários-Remunerações (organograma identifica o gabinete),
324825 Diárias (ano=2026; anos anteriores só no SGP da Prefeitura,
que responde 403 a esta VM, e no PIT/TCE-PR).

O site cmc.pr.gov.br responde 403 a User-Agent genérico, mas 200 com
UA completo de navegador — filtro de WAF, não bloqueio de IP.

Cache mensal retomável em /tmp (CURITIBA_CACHE): competência fechada
não rebusca; mês corrente e anterior sempre rebuscam (folha republica).
Gera ingestao/dados/municipal_gasto_curitiba.json
"""
import base64
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from comum import agora, gravar_atomico, normalizar_nome, slug  # noqa: E402

API = "https://api.transparencia.betha.cloud/transparencia"
OAUTH = "https://plataforma-oauth.betha.cloud/auth/oauth2/authorize"
PORTAL_HASH = "pYH4AbLiIyAHwETflX8gpQ=="
CLIENT_ID = "91a97459-f1d8-4b29-b5fa-2e51d1692623"  # público, do front
CONS_VEREADORES = 360083
CONS_SERVIDORES = 360084
CONS_DIARIAS = 324825
ANOS = [2023, 2024, 2025, 2026]
CACHE = Path(os.environ.get("CURITIBA_CACHE", "/tmp/curitiba-cache"))
SAIDA = Path(__file__).parent / "dados" / "municipal_gasto_curitiba.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"}
CTX = base64.b64encode(
    json.dumps({"portal": PORTAL_HASH}).encode()).decode()
# Subsídio mensal modal observado na fonte (prova 31/12/2026, junho de
# cada ano); presidente recebe gratificação acima disso. Trava larga.
SUBSIDIO_MES = {2023: 18649.89, 2024: 19617.82,
                2025: 20484.93, 2026: 21398.56}

_token = None


class _SemRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def token(forcar=False):
    """Token anônimo público: authorize sem silent devolve 303 com
    #access_token= no fragmento (com silent=true a Betha dá 400)."""
    global _token
    if _token and not forcar:
        return _token
    q = urllib.parse.urlencode({
        "client_id": CLIENT_ID, "response_type": "token",
        "redirect_uri": "https://transparencia.betha.cloud/"
                        "auth-callback.html",
        "scope": "transparencia.public", "access_mode": "anonymous"})
    op = urllib.request.build_opener(_SemRedirect)
    try:
        with op.open(urllib.request.Request(f"{OAUTH}?{q}", headers=UA),
                     timeout=30) as r:
            loc = r.headers.get("Location")
    except urllib.error.HTTPError as e:
        loc = e.headers.get("Location")
    frag = urllib.parse.parse_qs(urllib.parse.urlparse(loc or "").fragment)
    if "access_token" not in frag:
        raise RuntimeError(f"token anônimo Betha falhou: {loc!r:.120}")
    _token = frag["access_token"][0]
    return _token


def busca(consulta, filtro, sort="nomeServidor", limit=5000):
    """POST /api/busca-textual/{id} com retry; 401 renova o token."""
    url = (f"{API}/api/busca-textual/{consulta}?sortBy={sort}"
           f"&sortDirection=ASC&offset=0&limit={limit}&hiperlink=false")
    corpo = json.dumps(filtro).encode()
    erro = None
    for i in range(5):
        req = urllib.request.Request(url, data=corpo, method="POST",
                                     headers={**UA,
                                              "Authorization":
                                              f"Bearer {token()}",
                                              "App-Context": CTX,
                                              "Content-Type":
                                              "application/json",
                                              "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                dados = json.loads(r.read())
            if len(dados.get("hits", [])) < dados.get("totalHits", 0):
                raise ValueError(
                    f"consulta {consulta} truncada: "
                    f"{len(dados['hits'])}/{dados['totalHits']}")
            return [h["sourceAsMap"] for h in dados["hits"]]
        except urllib.error.HTTPError as e:
            erro = e
            if e.code == 401:
                token(forcar=True)
            elif e.code < 500:
                raise
        except Exception as e:  # rede, timeout, JSON truncado
            erro = e
        if i < 4:
            time.sleep(min(30, 2 ** (i + 1)))
    raise RuntimeError(f"consulta {consulta} {filtro}: {erro}")


def mes_cache(nome, rebuscar, buscar):
    CACHE.mkdir(parents=True, exist_ok=True)
    arq = CACHE / nome
    if arq.exists() and arq.stat().st_size > 2 and not rebuscar:
        return json.loads(arq.read_text(encoding="utf-8"))
    dados = buscar()
    tmp = arq.with_suffix(".tmp")
    tmp.write_text(json.dumps(dados, ensure_ascii=False),
                   encoding="utf-8")
    os.replace(tmp, arq)
    return dados


def nome_gabinete(organograma):
    """'GAB. VER. NOME COMPLETO (APELIDO)' -> 'NOME COMPLETO'.
    A fonte trunca o organograma em 50 caracteres, então o apelido
    pode vir cortado ('...(AND'); a identidade boa vem do mapa
    organograma->vereador montado da própria folha de vereadores."""
    m = re.match(r"GAB\.\s*VER\.\s*(.+)$", organograma or "")
    if not m:
        return None
    return re.sub(r"\s*\(.*$", "", m.group(1)).strip()


def main():
    hoje = date.today()
    competencias = [(ano, mes) for ano in ANOS for mes in range(1, 13)
                    if (ano, mes) <= (hoje.year, hoje.month)]
    vereadores = {}   # chave normalizada -> registro
    nao_atribuida = defaultdict(float)  # mesa + lideranças/blocos

    def reg(nome):
        chave = normalizar_nome(nome)
        return vereadores.setdefault(chave, {
            "id": slug(nome), "nome": nome.title(),
            "nome_fonte": nome, "subsidio": {}, "folha_gabinete": {},
            "diarias": {}})

    # Passada 1: baixar/cachear tudo e mapear organograma do gabinete
    # para o nome completo do vereador (a fonte trunca em 50 chars e
    # usa nome parlamentar em alguns gabinetes, ex. GIORGIA PRATES).
    meses = {}
    mapa_gabinete = {}
    for ano, mes in competencias:
        comp = f"{mes:02d}/{ano}"
        recuo = (hoje.year - ano) * 12 + (hoje.month - mes)
        rebuscar = recuo <= 1  # mês corrente/anterior republicam
        vers = mes_cache(
            f"vereadores-{ano}-{mes:02d}.json", rebuscar,
            lambda c=comp: busca(CONS_VEREADORES, {"competencia": [c]}))
        servs = mes_cache(
            f"servidores-{ano}-{mes:02d}.json", rebuscar,
            lambda c=comp: busca(CONS_SERVIDORES, {"competencia": [c]}))
        if not 30 <= len(vers) <= 45:
            raise ValueError(f"{comp}: {len(vers)} vereadores na folha "
                             f"(esperado 30-45, 38 cadeiras)")
        if len(servs) < 400:
            raise ValueError(f"{comp}: só {len(servs)} servidores")
        meses[(ano, mes)] = (vers, servs)
        for v in vers:
            org = v.get("organograma") or ""
            if org.startswith("GAB. VER."):
                mapa_gabinete[org] = v["nomeServidor"]

    # Passada 2: agregar
    for (ano, mes), (vers, servs) in sorted(meses.items()):
        comp = f"{mes:02d}/{ano}"
        for v in vers:
            r = reg(v["nomeServidor"])
            a = r["subsidio"].setdefault(str(ano), {
                "total_bruto": 0.0, "total_liquido": 0.0, "meses": []})
            a["total_bruto"] += v.get("valorRemuneracaoBruta") or 0
            a["total_liquido"] += v.get("valorRemuneracaoLiquida") or 0
            a["meses"].append(mes)

        gabinetes = set()
        for s in servs:
            org = s.get("organograma") or ""
            bruto = s.get("valorRemuneracaoBruta") or 0
            if bruto < 0:
                raise ValueError(f"folha negativa {s['nomeServidor']} {comp}")
            dono = mapa_gabinete.get(org) or nome_gabinete(org)
            if dono:
                gabinetes.add(normalizar_nome(dono))
                r = reg(dono)
                a = r["folha_gabinete"].setdefault(str(ano), {
                    "total_bruto": 0.0, "meses": set(),
                    "servidores_max": 0, "por_cargo": defaultdict(float),
                    "_contagem_mes": Counter()})
                a["total_bruto"] += bruto
                a["meses"].add(mes)
                a["_contagem_mes"][mes] += 1
                a["por_cargo"][s.get("cargoAtual") or "?"] += bruto
            elif org.startswith(("GAB. LIDERANÇA", "GABINETE DA",
                                 "PRESIDÊNCIA", "BLOCO PARLAMENTAR",
                                 "FEDERAÇÃO")):
                nao_atribuida[str(ano)] += bruto
        if len(gabinetes) < 30:
            raise ValueError(f"{comp}: só {len(gabinetes)} gabinetes "
                             f"de vereador na folha (esperado ≥30)")
        print(f"{comp}: {len(vers)} vereadores, {len(servs)} servidores, "
              f"{len(gabinetes)} gabinetes", flush=True)

    # Diárias/viagens: a consulta só tem ano=2026 (bucket conferido);
    # tentar todos os anos e declarar os vazios, nunca inventar.
    diarias_anos = {}
    for ano in ANOS:
        itens = mes_cache(
            f"diarias-{ano}.json", ano == hoje.year,
            lambda a=ano: busca(CONS_DIARIAS, {"ano": [str(a)]},
                                sort="credor"))
        diarias_anos[str(ano)] = len(itens)
        for d in itens:
            if d.get("cargoCredor") not in (
                    "VEREADOR", "PRESIDENTE DA CÂMARA MUNICIPAL"):
                continue
            componentes = sum(d.get(k) or 0 for k in (
                "valorTotal", "valorPassagem", "valorHospedagem",
                "valorInscricaoEvento"))
            total = max(d.get("valorTotalViagem") or 0, componentes)
            r = reg(d["credor"])
            a = r["diarias"].setdefault(str(ano), {
                "total": 0.0, "itens": 0, "diarias": 0.0,
                "passagens": 0.0, "hospedagem": 0.0, "inscricao": 0.0})
            a["total"] += total
            a["itens"] += 1
            a["diarias"] += d.get("valorTotal") or 0
            a["passagens"] += d.get("valorPassagem") or 0
            a["hospedagem"] += d.get("valorHospedagem") or 0
            a["inscricao"] += d.get("valorInscricaoEvento") or 0
        print(f"diárias {ano}: {len(itens)} registros na fonte",
              flush=True)

    # Fecha registros, travas de sanidade
    saida_ver = []
    for r in vereadores.values():
        for a in r["subsidio"].values():
            a["total_bruto"] = round(a["total_bruto"], 2)
            a["total_liquido"] = round(a["total_liquido"], 2)
            a["meses"] = sorted(set(a["meses"]))
        for ano, a in r["folha_gabinete"].items():
            a["total_bruto"] = round(a["total_bruto"], 2)
            a["meses"] = sorted(a["meses"])
            a["servidores_max"] = max(a.pop("_contagem_mes").values())
            a["por_cargo"] = {k: round(v, 2) for k, v in
                              sorted(a["por_cargo"].items())}
            # teto largo: 15 servidores x R$ 35 mil x meses (13º incluso)
            teto = 15 * 35000 * len(a["meses"]) * 1.2
            if a["total_bruto"] > teto:
                raise ValueError(f"folha gabinete implausível: "
                                 f"{r['nome']} {ano} {a['total_bruto']}")
        for a in r["diarias"].values():
            for k in ("total", "diarias", "passagens", "hospedagem",
                      "inscricao"):
                a[k] = round(a[k], 2)
        if r["subsidio"] or r["folha_gabinete"]:
            saida_ver.append(r)
    saida_ver.sort(key=lambda v: v["nome"])

    for ano in ANOS:
        com_sub = [v for v in saida_ver if str(ano) in v["subsidio"]]
        # 38 cadeiras, mas licenciados p/ secretaria saem da folha da
        # Câmara (2025/26: 36/mês) mantendo gabinete: mínimo 36.
        if len(com_sub) < 36:
            raise ValueError(f"{ano}: só {len(com_sub)} vereadores com "
                             f"subsídio no ano")
        modal = Counter()
        for v in com_sub:
            a = v["subsidio"][str(ano)]
            if len(a["meses"]) == 12:
                modal[round(a["total_bruto"] / 13)] += 1
        print(f"{ano}: {len(com_sub)} vereadores c/ subsídio; "
              f"bruto anual/13 modal ≈ {modal.most_common(1)} "
              f"(subsídio mensal de referência "
              f"R$ {SUBSIDIO_MES[ano]:,.2f})", flush=True)

    saida = {
        "cidade": "Curitiba", "uf": "PR", "cod_ibge": "4106902",
        "coletado_em": agora(),
        "fonte": "Câmara Municipal de Curitiba — Portal da "
                 "Transparência (transparencia.betha.cloud/"
                 "#/pYH4AbLiIyAHwETflX8gpQ==), API oficial Betha "
                 "(consultas 360083/360084/324825)",
        "desenho": "Sem verba indenizatória/de gabinete em dinheiro e "
                   "sem cartão corporativo (inexistência declarada no "
                   "portal): custo por vereador = subsídio (remuneração "
                   "bruta real, dezembro inclui 13º) + folha do "
                   "gabinete (bruto real dos servidores em 'GAB. VER. "
                   "<nome>', dezembro inclui 13º, estagiários "
                   "incluídos) + diárias/viagens (só 2026 nesta "
                   "fonte). Não comparável a SP capital sem declarar "
                   "o desenho.",
        "limite": "Diárias/viagens de 2023-2025 não estão na Betha "
                  "(consulta começa em 2026); a rota anterior é o SGP "
                  "da Prefeitura (transparencia.curitiba.pr.gov.br), "
                  "que responde 403 a coleta automatizada — diárias "
                  "desses anos ficam fora, nunca estimadas. Folha dos "
                  "gabinetes de liderança partidária não é atribuída "
                  "a vereador (total em folha_mesa_liderancas_nao_atribuida). Encargos "
                  "patronais não entram: é remuneração bruta, não "
                  "custo total do empregador.",
        "subsidio_mensal_referencia": {str(k): v for k, v in
                                       SUBSIDIO_MES.items()},
        "diarias_registros_fonte": diarias_anos,
        "folha_mesa_liderancas_nao_atribuida": {
            k: round(v, 2) for k, v in sorted(nao_atribuida.items())},
        "vereadores": saida_ver,
    }
    gravar_atomico(SAIDA, saida)
    print(f"gravado {SAIDA}: {len(saida_ver)} vereadores, "
          f"{SAIDA.stat().st_size / 1024:.0f} KB", flush=True)


if __name__ == "__main__":
    main()
