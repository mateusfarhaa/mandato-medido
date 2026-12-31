#!/usr/bin/env python3
"""RS — gastos parlamentares ALRS. Portal bloqueia IP estrangeiro; roda no
PC do Mateus (IP BR). Fluxo mapeado do JS parlamentares-gastos.js:
GET /ajax-gastosParlamentaresListarMes?ano= -> {lista:[{mes,nomeMes}]}
GET /ajax-gastosParlamentaresListarGabinete?ano=&mes=
    -> {lista:[{codProponente,nomeCota}]}
GET /parlamentares/gastos/pesquisa?ano=&mes=&solicitante=cod
    -> linhas .contratos-ativos__row; secao "4- Despesas do Mes" com Total.
Solicitante e obrigatorio (sem ele, 0/48 meses).

Blindado 29/12: retry com backoff, progresso a cada 100 jobs, checkpoint
em dados/cache_rs.json (historico vem do cache; mes atual e anterior sao
sempre buscados de novo e nunca gravados) e trava de erros — erro de
rede/parse nao vira zero silencioso: se passar de max(20, int(0.05 * executados))  # 5%
executados), levanta ValueError e o estadual.py mantem o dado anterior.
Lista de gabinetes de um mes falhando/vazia tambem levanta (era um mes
inteiro sumindo em silencio). Apagar o cache forca revarrer o historico."""
import html as html_mod, json, math, os, re, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from estadual import ANOS, _montar, _valor_br

BASE = "https://transparencia.al.rs.gov.br"
CACHE = Path(__file__).parent / "dados" / "cache_rs.json"
_BLOQUEIO = re.compile(r"forbidden|access denied|acesso negado|cloudflare|"
                       r"captcha|too many requests|service unavailable|"
                       r"bloquead[oa]", re.I)


def _get(url):
    erro = None
    for i in range(3):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0",
                              "X-Requested-With": "XMLHttpRequest"})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as e:
            erro = e
            if i < 2:
                time.sleep(2 ** (i + 1))  # backoff: 2s, 4s
    raise erro


def _hoje():
    return date.today()


def _corte_cache():
    """Mes mais recente que pode vir do cache: dois meses atras. Mes atual
    e anterior sao sempre buscados de novo (e nunca gravados), para a
    coleta diaria pegar o valor que ainda esta fechando."""
    hoje = _hoje()
    ano, mes = hoje.year, hoje.month - 2
    if mes <= 0:
        ano, mes = ano - 1, mes + 12
    return ano, mes


def _cache_carregar():
    corte = _corte_cache()
    try:
        bruto = json.loads(CACHE.read_text(encoding="utf-8"))
        jobs = bruto.get("jobs", {}) if isinstance(bruto, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        print(f"aviso: cache {CACHE} ilegivel ({e}); recomecando do zero",
              flush=True)
        return {}
    limpo = {}
    for chave, valor in jobs.items():
        try:
            ano, mes = int(chave[:4]), int(chave[5:7])
        except Exception:
            continue
        # Mes recente/futuro nunca fica no cache: se ficasse, viraria
        # "historico" parcial quando o mes envelhecesse.
        if (ano, mes) <= corte and isinstance(valor, list) and len(valor) == 2 \
                and (valor[0] is None or isinstance(valor[0], str)) \
                and isinstance(valor[1], (int, float)):
            limpo[chave] = valor
    return limpo


def _cache_salvar(cache):
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps({"versao": 1, "jobs": cache},
                                  ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, CACHE)  # atomico: nao corrompe se cair no meio
    except Exception as e:
        print(f"aviso: nao gravou cache {CACHE} ({e})", flush=True)


def _rodar(uf, jobs, chave, um):
    """Executa jobs (ano, mes, ...) com cache, progresso e trava de erros.
    um(job) -> (nome, ano, valor, erro); erro None = resolvido (zero
    legitimo incluido), texto = falha de rede/parse (nao entra no cache).
    Levanta ValueError se erros passam do limite de 5%."""
    cache = _cache_carregar()
    corte = _corte_cache()
    somas, com_valor, do_cache = {}, 0, 0
    pendentes = []
    for job in jobs:
        guardado = cache.get(chave(job)) if (job[0], job[1]) <= corte else None
        if guardado is None:
            pendentes.append(job)
        else:
            do_cache += 1
            nome, valor = guardado
            if nome and valor > 0:
                com_valor += 1
                somas.setdefault(nome, {})
                somas[nome][str(job[0])] = somas[nome].get(str(job[0]), 0) + valor
    # limite sobre o total de jobs, nao sobre os pendentes: com cache
    # cheio o resto encolhe e a trava falha por 1 pagina (RS 30/12/2026)
    limite = max(20, math.ceil(0.05 * len(jobs)))
    print(f"{uf}: {len(jobs)} jobs ({do_cache} do cache, "
          f"{len(pendentes)} na rede; falha se erros > {limite})", flush=True)
    inicio, feitos, erros = time.monotonic(), do_cache, 0
    amostra_erros = []
    ex = ThreadPoolExecutor(max_workers=8)
    try:
        futuros = {ex.submit(um, job): job for job in pendentes}
        for fut in as_completed(futuros):
            job = futuros[fut]
            try:
                nome, ano, valor, erro = fut.result()
            except Exception as e:  # um() ja trata; cinto e suspensorio
                nome, ano, valor, erro = None, job[0], 0.0, \
                    f"{type(e).__name__}: {e}"
            feitos += 1
            if erro:
                erros += 1
                if len(amostra_erros) < 5:
                    amostra_erros.append(f"{job}: {erro}")
            else:
                if (job[0], job[1]) <= corte:
                    cache[chave(job)] = [nome, valor]
                if nome and valor > 0:
                    com_valor += 1
                    somas.setdefault(nome, {})
                    somas[nome][str(ano)] = somas[nome].get(str(ano), 0) + valor
            if feitos % 100 == 0:
                _cache_salvar(cache)  # checkpoint junto com o progresso
                print(f"{uf}: {feitos}/{len(jobs)} jobs "
                      f"({feitos - erros} ok, {erros} erros, "
                      f"{time.monotonic() - inicio:.0f}s)", flush=True)
            if erros > limite:
                break  # ja falhou; nao gastar horas no resto
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
        _cache_salvar(cache)
    for a in amostra_erros:
        print(f"{uf} erro amostra: {a}", flush=True)
    print(f"{uf}: {com_valor}/{len(jobs)} paginas com valor "
          f"({do_cache} do cache, {erros} erros, "
          f"{time.monotonic() - inicio:.0f}s)", flush=True)
    if erros > limite:
        raise ValueError(f"{uf}: {erros} erros em {len(pendentes)} jobs "
                         f"executados (limite {limite}) — mantem o dado "
                         f"anterior; cache guardou os resolvidos p/ retomar")
    return somas


def _lista(url):
    """Lista do AJAX. Erro de rede/JSON sobe (quem chama decide); antes
    virava [] e um mes inteiro sumia da coleta sem ninguem ver."""
    dados = json.loads(_get(url))
    lista = dados.get("lista") if isinstance(dados, dict) else dados
    if not isinstance(lista, list):
        raise ValueError(f"RS: resposta sem lista em {url}")
    return lista


def _nome(bruto):
    nome = re.sub(r"^(gabinete|dep\.?|deputad[oa])\s+(d[oa]\s+)?", "",
                  str(bruto).strip(), flags=re.I)
    return re.sub(r"\s+", " ", nome).strip().title()


def _total(pagina):
    """Total das despesas do mes (secao 4). Pagina real: cada rubrica traz
    o valor duplicado (mobile/desktop) com sinal negativo e a linha
    "Total: - R$X - R$ X" fecha a secao — usar essa linha, nao somar."""
    secao = re.search(r"Despesas do M[êe]s", pagina, re.I)
    trecho = pagina[secao.start():] if secao else pagina
    fim = re.search(r"Outros Cr[ée]ditos|Saldo Atual", trecho, re.I)
    if fim:
        trecho = trecho[:fim.start()]
    texto = re.sub(r"\s+", " ", html_mod.unescape(
        re.sub(r"<[^>]+>", " ", trecho)))
    m = re.search(r"\bTotal\s*:\s*-?\s*R\$\s*([\d.]+,\d{2})", texto, re.I)
    if m:
        return _valor_br(m.group(1))
    soma = 0.0
    for linha in re.findall(
            r'class="[^"]*contratos-ativos__row[^"]*"[^>]*>(.*?)'
            r'(?=class="[^"]*contratos-ativos__row|</section>|</table>|$)',
            trecho, re.S | re.I):
        t = re.sub(r"\s+", " ", html_mod.unescape(
            re.sub(r"<[^>]+>", " ", linha))).strip()
        if re.search(r"\btotal\b", t, re.I):
            continue
        valores = re.findall(r"R\$\s*([\d.]+,\d{2})", t)
        if valores:
            soma += _valor_br(valores[0])
    return soma


def _erro_parse(pagina):
    """None = pagina reconhecivel (zero legitimo incluido); texto = erro.
    Sem a secao "Despesas do Mes" e sem aviso de "sem despesas", a pagina
    nao e a esperada: erro, nao zero."""
    texto = html_mod.unescape(re.sub(r"<[^>]+>", " ", pagina or ""))
    texto = re.sub(r"\s+", " ", texto)
    if len(texto.strip()) < 20 or _BLOQUEIO.search(texto[:2000]):
        return "parse: pagina vazia ou bloqueio"
    if not re.search(r"Despesas do M[êe]s", pagina or "", re.I) and not \
            re.search(r"nenhum|sem despesas|sem registros|n[aã]o h[aá]|n[aã]o foram encontradas ocorr",
                      texto, re.I):
        return "parse: sem secao Despesas do Mes"
    return None


def coletar_rs():
    hoje = _hoje()
    jobs = []
    for ano in ANOS:
        try:
            meses = [int(m["mes"]) for m in
                     _lista(f"{BASE}/ajax-gastosParlamentaresListarMes?ano={ano}")
                     if str(m.get("mes", "")).isdigit()]
        except Exception as e:
            # Fallback nao subconta (so consulta meses a mais); quem manda
            # nos jobs e a lista de gabinetes, que falha alto abaixo.
            print(f"RS: lista de meses {ano} falhou ({e}); "
                  f"tentando 1-12", flush=True)
            meses = []
        meses = sorted({m for m in (meses or list(range(1, 13)))
                        if 1 <= m <= 12 and (ano, m) <= (hoje.year, hoje.month)})
        for mes in meses:
            q = urllib.parse.urlencode({"ano": ano, "mes": mes})
            try:
                gabinetes = _lista(
                    f"{BASE}/ajax-gastosParlamentaresListarGabinete?{q}")
            except Exception as e:
                raise ValueError(f"RS: lista de gabinetes {ano}-{mes:02d} "
                                 f"falhou ({e}) — mantem o dado anterior")
            if not gabinetes:
                raise ValueError(f"RS: lista de gabinetes {ano}-{mes:02d} "
                                 f"vazia — mantem o dado anterior")
            for g in gabinetes:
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
            pagina = _get(f"{BASE}/parlamentares/gastos/pesquisa?{q}")
        except Exception as e:
            return nome, ano, 0.0, f"rede: {e}"
        erro = _erro_parse(pagina)
        return nome, ano, 0.0 if erro else _total(pagina), erro

    somas = _rodar("RS", jobs, lambda j: f"{j[0]}-{j[1]:02d}-{j[2]}", um)
    return _montar("RS", "Assembleia Legislativa do Rio Grande do Sul",
                   "Gastos parlamentares (despesas do mês)",
                   "Transparência da ALRS (transparencia.al.rs.gov.br) — gastos por deputado/mês",
                   somas, 45, 80, f"{BASE}/parlamentares/gastos/pesquisa")
