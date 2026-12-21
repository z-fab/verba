import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "skills" / "verba" / "scripts" / "verba.py"
spec = importlib.util.spec_from_file_location("verba", SCRIPT)
verba = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(verba)


class TestVerba(unittest.TestCase):
    def test_fmt_ts(self):
        self.assertEqual(verba.fmt_ts(0), "00:00")
        self.assertEqual(verba.fmt_ts(65), "01:05")
        self.assertEqual(verba.fmt_ts(3661), "01:01:01")

    def test_alucinacao_repetitiva(self):
        self.assertTrue(verba.eh_alucinacao_repetitiva("Legenda Adriana Zanotto Legenda Adriana Zanotto Legenda Adriana Zanotto"))
        self.assertFalse(verba.eh_alucinacao_repetitiva("Acho que esse ponto do roadmap faz sentido para o time."))

    def test_alinhar_filtra_silencio_e_agrupa_mesmo_falante(self):
        whisper_segs = [
            {"start": 0.0, "end": 5.0, "text": "Olá pessoal,"},
            {"start": 5.5, "end": 10.0, "text": "vamos começar o workshop."},
            {"start": 10.5, "end": 15.0, "text": "Beleza, manda ver!"},
            # segmento 200s depois, fora de qualquer intervalo de fala (silêncio)
            {"start": 250.0, "end": 260.0, "text": "Obrigado por assistir."},
            # alucinação repetitiva mesmo dentro de um intervalo
            {"start": 15.0, "end": 19.0, "text": "Legenda Adriana Zanotto Legenda Adriana Zanotto Legenda Adriana Zanotto"},
        ]
        diar_segs = [
            {"start": 0.0, "end": 10.2, "speaker": "SPEAKER_01"},
            {"start": 10.3, "end": 19.0, "speaker": "SPEAKER_02"},
        ]
        turnos, descartados = verba.alinhar_segmentos(whisper_segs, diar_segs)
        self.assertEqual(len(turnos), 2)
        self.assertEqual(descartados, 2)
        self.assertEqual(turnos[0]["speaker"], "SPEAKER_01")
        self.assertEqual(turnos[0]["text"], "Olá pessoal, vamos começar o workshop.")
        self.assertEqual(turnos[1]["speaker"], "SPEAKER_02")
        self.assertEqual(turnos[1]["text"], "Beleza, manda ver!")

    def test_parse_mapa_e_renderizar_markdown(self):
        mapa = verba.parse_mapa("SPEAKER_01=Greice, SPEAKER_02=Gabriel")
        self.assertEqual(mapa, {"SPEAKER_01": "Greice", "SPEAKER_02": "Gabriel"})
        turnos = [
            {"start": 0.0, "end": 4.0, "speaker": "SPEAKER_01", "text": "Bom dia."},
            {"start": 4.5, "end": 8.0, "speaker": "SPEAKER_02", "text": "Bom dia!"},
        ]
        md = verba.renderizar_markdown(turnos, mapa=mapa, titulo="Workshop", data="2026-12-03", duracao_s=8.0)
        self.assertIn('Título: "Workshop"', md)
        self.assertIn("Participantes: [Gabriel, Greice]", md)
        self.assertIn("[00:00 - 00:04] **Greice**: Bom dia.", md)
        self.assertIn("[00:04 - 00:08] **Gabriel**: Bom dia!", md)


if __name__ == "__main__":
    unittest.main()
