import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fundo_eleitoral as fundo


def candidato(sq, urna, nome, partido="PT", situacao="ELEITO"):
    return {"sq": sq, "nome_urna": urna, "partido": partido,
            "situacao": situacao,
            "nomes": [fundo.tokens(urna), fundo.tokens(nome)]}


class TestCasamento(unittest.TestCase):
    def test_prefixo_dr_nao_impede_casamento(self):
        dep = {"nome": "Dr. Zacharias Calil", "partido": "UB"}
        cands = [candidato("1", "ZACHARIAS CALIL", "ZACHARIAS CALIL NETO")]
        self.assertEqual(fundo.casar(dep, cands)["sq"], "1")

    def test_ambiguo_nao_casa(self):
        dep = {"nome": "João Silva", "partido": "PT"}
        cands = [candidato("1", "JOÃO SILVA", "JOÃO SILVA SOUZA"),
                 candidato("2", "JOÃO SILVA", "JOÃO SILVA LIMA", partido="PT")]
        self.assertIsNone(fundo.casar(dep, cands))

    def test_desempate_eleito(self):
        dep = {"nome": "João Silva", "partido": "XX"}
        cands = [candidato("1", "JOÃO SILVA", "JOÃO SILVA SOUZA",
                           situacao="NÃO ELEITO"),
                 candidato("2", "JOÃO SILVA", "JOÃO SILVA LIMA")]
        self.assertEqual(fundo.casar(dep, cands)["sq"], "2")


if __name__ == "__main__":
    unittest.main()
