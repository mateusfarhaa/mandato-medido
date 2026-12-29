import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import comum


class TestIdentidade(unittest.TestCase):
    def test_normalizar_funde_grafias(self):
        self.assertEqual(comum.normalizar_nome("DEP. SERGIO AGUIAR."),
                         comum.normalizar_nome("Sergio Aguiar"))
        self.assertEqual(comum.normalizar_nome("Dep. Adolfo Brito 55"),
                         "adolfo brito")
        self.assertEqual(comum.normalizar_nome("FÁBIO FELIX SILVEIRA"),
                         comum.normalizar_nome("Fábio Félix Silveira"))

    def test_fundir_somas_df(self):
        somas = {"CHICO VIGILANTE": {"2023": 100}, "Chico Vigilante": {"2025": 50},
                 "FÁBIO FELIX SILVEIRA": {"2023": 10}, "Fábio Félix": {"2024": 5}}
        fundido = comum.fundir_somas(somas)
        self.assertEqual(len(fundido), 2)  # subset + anos disjuntos funde
        chico = next(v for k, v in fundido.items() if "Chico" in k)
        self.assertEqual(chico, {"2023": 100, "2025": 50})

    def test_fundir_deputados_rs(self):
        deps = [{"id": "a", "nome": "Dep. Adolfo Brito", "partido": None,
                 "verba_ano": {"2023": 100}, "verba_total": 100, "fonte": "x"},
                {"id": "b", "nome": "Dep. Adolfo Brito 55", "partido": "PP",
                 "verba_ano": {"2024": 50}, "verba_total": 50, "fonte": "x"}]
        saida = comum.fundir_deputados(deps)
        self.assertEqual(len(saida), 1)
        self.assertEqual(saida[0]["verba_total"], 150)
        self.assertEqual(saida[0]["partido"], "PP")
        self.assertNotIn("55", saida[0]["nome"])

    def test_duplicado_aproximado_avisa_sem_fundir(self):
        deps = [{"nome": "Eduardo Carneiro"}, {"nome": "Eduardo Carneiro de Brito"},
                {"nome": "Maria Silva"}]
        self.assertEqual(len(comum.duplicados_aproximados(deps)), 1)

    def test_valor_br(self):
        self.assertEqual(comum.valor_br("1.234,56"), 1234.56)
        self.assertEqual(comum.valor_br("R$ 50.000,00"), 50000.0)
        self.assertEqual(comum.valor_br("lixo"), 0.0)


if __name__ == "__main__":
    unittest.main()
