#!/usr/bin/env python3
"""Coletor AM do Mandato Medido (ainda não ligado em estadual.py).

O portal da ALEAM (aleam.gov.br/transparencia/controle-de-cota-
parlamentar) não responde de fora do Brasil (conexão encerrada sem
resposta, idem transparencia.am.gov.br e tce.am.gov.br). Quem responde
é o Portal da Transparência Fiscal da SEFAZ-AM
(sistemas.sefaz.am.gov.br/transparencia), com a execução orçamentária
do AFI de todas as UGs, incluindo a ALEAM (UG 001101).

Critério (medido em 2026-12-29): empenhos da UG 001101 na natureza
339093 (Indenizações e Restituições) cuja descrição oficial do empenho
é de cota parlamentar — CEAP (Res. 460/2009, R$ 49.849,65/mês), cota
parlamentar da Res. 1081/2025 (R$ 30.159,03/mês a partir de fev/2025;
em 2026 vem dentro dos empenhos "CEAP (TRANSPORTE)") e cota de
comunicação (Res. 206/1993, R$ 4.500/mês) — somando o valor PAGO por
credor (o deputado) e ano do exercício. Fora do critério ficam
auxílio-funeral, reconhecimento de dívida de empresas etc., que também
caem no 339093. Conferido empenho a empenho nos 4 anos: só descrições
de cota entram, e os totais por deputado fecham com os tetos mensais
(ex.: 2023 típico ~R$ 565 mil; 2025/2026 ~R$ 950 mil, já com a cota
de 2025). Ressalva: ano é o do pagamento no AFI; em 2023 entram
pagamentos da CEAP/comunicação do exercício 2022 (deputados da
legislatura anterior, ~R$ 46 mil cada), como no ES (ano do pagamento).

A API do portal exige os parâmetros criptografados como o front faz:
chave AES-256 aleatória cifrada com a chave pública RSA pública do
portal (/transparencia/public.pem, PKCS#1 v1.5) em `ek` e JSON dos
parâmetros em AES-256-CBC (IV prefixado, base64) em `ed`. Sem isso a
API devolve HTTP 500. RSA e AES aqui são Python puro (só cifrar), sem
dependência nova. O servidor é lento/instável (timeout ocasional):
retry em tudo e detalhe dos empenhos em paralelo (8 threads);
~350 empenhos nos 4 anos levam ~2 min.
Uso: python3 coletor_am.py [saida.json]   (padrão: /tmp/am.json)
"""
import base64, json, os, statistics, sys, time, unicodedata
import urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from estadual import _montar, _valor_br, baixar, ANOS  # noqa: E402,F401

BASE = "https://sistemas.sefaz.am.gov.br"
UA = {"User-Agent": "MandatoMedido/1.0 (observabilidade publica)"}
UG_ALEAM = "001101"
NATUREZA_INDENIZACOES = "339093"

# ---------- AES-256-CBC (só cifrar, Python puro) ----------
def _gf_mul(a, b):
    p = 0
    for _ in range(8):
        if b & 1:
            p ^= a
        hi = a & 0x80
        a = (a << 1) & 0xFF
        if hi:
            a ^= 0x1B
        b >>= 1
    return p


def _gerar_sbox():
    sbox = []
    for i in range(256):
        inv = 0
        if i:
            # i^254 = inverso
            r, b, e = 1, i, 254
            while e:
                if e & 1:
                    r = _gf_mul(r, b)
                b = _gf_mul(b, b)
                e >>= 1
            inv = r
        s = inv
        for rot in (1, 2, 3, 4):
            s ^= ((inv << rot) | (inv >> (8 - rot))) & 0xFF
        sbox.append((s ^ 0x63) & 0xFF)
    return sbox


_SBOX = _gerar_sbox()
_RCON = [1, 2, 4, 8, 16, 32, 64]


def _expandir_chave(chave):
    w = [list(chave[i:i + 4]) for i in range(0, 32, 4)]
    for i in range(8, 60):
        temp = list(w[i - 1])
        if i % 8 == 0:
            temp = [_SBOX[temp[1]] ^ _RCON[i // 8 - 1],
                    _SBOX[temp[2]], _SBOX[temp[3]], _SBOX[temp[0]]]
        elif i % 8 == 4:
            temp = [_SBOX[b] for b in temp]
        w.append([w[i - 8][j] ^ temp[j] for j in range(4)])
    return w


def _cifrar_bloco(bloco, w):
    s = [[bloco[r + 4 * c] for c in range(4)] for r in range(4)]

    def add_round(rnd):
        for c in range(4):
            for r in range(4):
                s[r][c] ^= w[rnd * 4 + c][r]

    add_round(0)
    for rnd in range(1, 15):
        for r in range(4):
            for c in range(4):
                s[r][c] = _SBOX[s[r][c]]
        for r in range(1, 4):  # ShiftRows
            s[r] = s[r][r:] + s[r][:r]
        if rnd < 14:  # MixColumns
            for c in range(4):
                a = [s[r][c] for r in range(4)]
                s[0][c] = _gf_mul(a[0], 2) ^ _gf_mul(a[1], 3) ^ a[2] ^ a[3]
                s[1][c] = a[0] ^ _gf_mul(a[1], 2) ^ _gf_mul(a[2], 3) ^ a[3]
                s[2][c] = a[0] ^ a[1] ^ _gf_mul(a[2], 2) ^ _gf_mul(a[3], 3)
                s[3][c] = _gf_mul(a[0], 3) ^ a[1] ^ a[2] ^ _gf_mul(a[3], 2)
        add_round(rnd)
    return bytes(s[r][c] for c in range(4) for r in range(4))


def _aes_cbc_cifrar(chave, iv, dados):
    pad = 16 - len(dados) % 16
    dados = dados + bytes([pad]) * pad
    w = _expandir_chave(chave)
    saida, anterior = b"", iv
    for i in range(0, len(dados), 16):
        bloco = bytes(a ^ b for a, b in zip(dados[i:i + 16], anterior))
        anterior = _cifrar_bloco(bloco, w)
        saida += anterior
    return saida

# ---------- RSA público do portal (PKCS#1 v1.5, só cifrar) ----------

def _der_tlv(b, i):
    tag = b[i]
    i += 1
    l = b[i]
    i += 1
    if l >= 128:
        n = l & 0x7F
        l = int.from_bytes(b[i:i + n], "big")
        i += n
    return tag, b[i:i + l], i + l


def _chave_publica():
    pem = baixar(f"{BASE}/transparencia/public.pem").decode()
    b64 = "".join(l.strip() for l in pem.splitlines()
                  if l.strip() and not l.startswith("---"))
    der = base64.b64decode(b64)
    _, seq, _ = _der_tlv(der, 0)
    _, _alg, i = _der_tlv(seq, 0)
    _, bits, _ = _der_tlv(seq, i)
    _, rsa, _ = _der_tlv(bits, 1)  # bits[0] é o byte de unused-bits
    _, nb, i = _der_tlv(rsa, 0)
    _, eb, _ = _der_tlv(rsa, i)
    return int.from_bytes(nb, "big"), int.from_bytes(eb, "big")


_CHAVE = None


def _rsa_cifrar(msg):
    global _CHAVE
    if _CHAVE is None:
        _CHAVE = _chave_publica()
    n, e = _CHAVE
    k = (n.bit_length() + 7) // 8
    ps = bytes(b for b in os.urandom(2 * (k - len(msg) - 3))
               if b != 0)[:k - len(msg) - 3]
    em = b"\x00\x02" + ps + b"\x00" + msg
    return pow(int.from_bytes(em, "big"), e, n).to_bytes(k, "big")


def _api(caminho, params, tentativas=4):
    erro = None
    for i in range(tentativas):
        try:
            chave, iv = os.urandom(32), os.urandom(16)
            ct = _aes_cbc_cifrar(
                chave, iv,
                json.dumps(params, separators=(",", ":")).encode())
            ek = base64.b64encode(_rsa_cifrar(chave.hex().encode())).decode()
            ed = base64.b64encode(iv + ct).decode()
            url = (BASE + caminho + "?"
                   + urllib.parse.urlencode({"ek": ek, "ed": ed}))
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read())
        except Exception as e:  # servidor instável: timeout/500 ocasional
            erro = e
            time.sleep(2 * (i + 1))
    raise erro


def _sem_acento(texto):
    return unicodedata.normalize("NFKD", texto or "") \
        .encode("ascii", "ignore").decode().upper()


def _coletar_ano(ano):
    """{nome: pago} das cotas do ano, via empenho a empenho."""
    empenhos = _api("/transparencia/api/despesas", {
        "exercicio": str(ano), "mesinicio": "01", "mesfim": "12",
        "covid": 0, "pagamento": 0,
        "p_ug": UG_ALEAM, "p_nd": NATUREZA_INDENIZACOES, "campos": "ne"})
    empenhos = [e for e in empenhos if (e.get("pago") or 0) > 0]
    if not empenhos:
        raise ValueError(f"AM {ano}: nenhum empenho 339093 da ALEAM")

    def detalhe(e):
        det = _api("/transparencia/api/documento/ne",
                   {"orgao": UG_ALEAM, "nune": e["nudocumento"]},
                   tentativas=3)
        return e, det.get("descricaoEmpenho") or ""

    somas = {}
    with ThreadPoolExecutor(max_workers=8) as ex:
        for e, descricao in ex.map(detalhe, empenhos):
            if "COTA" not in _sem_acento(descricao):
                continue  # auxílio-funeral, dívida de empresa etc.
            nome = (e.get("nocredor") or "").strip().title()
            if nome:
                somas[nome] = somas.get(nome, 0) + float(e["pago"])
    print(f"AM {ano}: {len(empenhos)} empenhos, {len(somas)} deputados, "
          f"R$ {sum(somas.values()):,.2f}", flush=True)
    return somas


def coletar_am():
    somas = {}
    for ano in ANOS:
        for nome, total in _coletar_ano(ano).items():
            somas.setdefault(nome, {})[str(ano)] = total
    return _montar(
        "AM", "Assembleia Legislativa do Amazonas",
        "Cotas indenizatórias pagas, pelo ano do pagamento (CEAP, cota e comunicação)",
        "Portal da Transparência Fiscal da SEFAZ-AM, execução "
        "orçamentária AFI (sistemas.sefaz.am.gov.br)",
        somas, 24, 45,
        "https://sistemas.sefaz.am.gov.br/transparencia/despesas")


if __name__ == "__main__":
    inicio = time.time()
    resultado = coletar_am()
    saida = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/am.json")
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1))
    totais = sorted(d["verba_total"] for d in resultado["deputados"])
    print(f"AM: {len(totais)} deputados, típico (mediana) "
          f"R$ {statistics.median(totais):,.2f}, "
          f"min R$ {totais[0]:,.2f}, max R$ {totais[-1]:,.2f}, "
          f"total {time.time() - inicio:.0f}s -> {saida}")
