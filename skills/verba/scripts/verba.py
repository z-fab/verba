#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11,<3.14"
# dependencies = [
#   "mlx-whisper>=0.4.0; sys_platform == 'darwin' and platform_machine == 'arm64'",
#   "faster-whisper>=1.1.0; sys_platform != 'darwin' or platform_machine != 'arm64'",
#   "senko>=0.2.0",
#   "soundfile>=0.12.0",
#   "numpy>=1.26.0",
#   "imageio-ffmpeg>=0.5.0",
# ]
# ///
"""
verba — Transcrição e diarização 100% local (macOS Apple Silicon, Linux e Windows).
Sem tokens, sem nuvem, zero custo de API.

Uso:
  uv run verba.py transcrever <video-ou-audio> [--lang pt] [--out-dir <pasta>] [--stereo-me left|right]
  uv run verba.py amostras <arquivo.verba.json>
  uv run verba.py rotular <arquivo.verba.json> --mapa "SPEAKER_01=Greice,SPEAKER_02=Gabriel,SPEAKER_03=Eu" [--out <saida.md>]
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path
from typing import Any


def eh_apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine().lower() in ("arm64", "aarch64")


MODELO_PADRAO = "mlx-community/whisper-large-v3-turbo" if eh_apple_silicon() else "large-v3-turbo"


def fmt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def eh_alucinacao_repetitiva(texto: str) -> bool:
    """Detecta repetições clássicas do Whisper em trechos de silêncio (ex.: 'Legenda X Legenda X ...')."""
    t = re.sub(r"\s+", " ", texto).strip()
    if len(t) < 25:
        return False
    # 3+ repetições seguidas de uma frase de 2-6 palavras
    if re.search(r"\b((?:\S+\s+){1,5}\S+)\s+(?:\1\s*){2,}", t, flags=re.IGNORECASE):
        return True
    return False


def alinhar_segmentos(
    whisper_segs: list[dict[str, Any]],
    diar_segs: list[dict[str, Any]],
    margem_vad: float = 1.0,
    gap_mesmo_falante: float = 2.0,
) -> tuple[list[dict[str, Any]], int]:
    """
    Alinha segmentos do Whisper aos intervalos de fala detectados pelo diarizador.
    Descarta segmentos fora de fala real (sem sobreposição mesmo com margem_vad)
    e alucinações repetitivas de silêncio.
    Retorna (turnos, descartados).
    """
    turnos: list[dict[str, Any]] = []
    descartados = 0

    for seg in whisper_segs:
        s0, s1 = float(seg["start"]), float(seg["end"])
        text = str(seg.get("text", "")).strip()
        if not text or eh_alucinacao_repetitiva(text):
            descartados += 1
            continue

        overlaps: Counter[str] = Counter()
        for d in diar_segs:
            ov = max(0.0, min(s1, float(d["end"])) - max(s0, float(d["start"])))
            if ov > 0:
                overlaps[str(d["speaker"])] += ov

        if overlaps:
            spk = overlaps.most_common(1)[0][0]
        elif diar_segs:
            # Tenta com margem_vad; se fora de qualquer fala real, descarta (silêncio/alucinação)
            best_spk = None
            best_dist = float("inf")
            for d in diar_segs:
                d0, d1 = float(d["start"]), float(d["end"])
                dist = 0.0 if (s0 <= d1 and s1 >= d0) else min(abs(s0 - d1), abs(d0 - s1))
                if dist < best_dist:
                    best_dist = dist
                    best_spk = str(d["speaker"])
            if best_dist > margem_vad or best_spk is None:
                descartados += 1
                continue
            spk = best_spk
        else:
            spk = "SPEAKER_01"

        if turnos and turnos[-1]["speaker"] == spk and s0 - turnos[-1]["end"] <= gap_mesmo_falante:
            turnos[-1]["end"] = max(turnos[-1]["end"], s1)
            turnos[-1]["text"] = (turnos[-1]["text"] + " " + text).strip()
        else:
            turnos.append({"start": round(s0, 2), "end": round(s1, 2), "speaker": spk, "text": text})

    return turnos, descartados


def calcular_amostras(turnos: list[dict[str, Any]], max_amostras: int = 3) -> dict[str, dict[str, Any]]:
    """Seleciona até N falas representativas por falante para facilitar a identificação humana/IA."""
    por_spk: dict[str, list[dict[str, Any]]] = {}
    for t in turnos:
        por_spk.setdefault(t["speaker"], []).append(t)

    resumo: dict[str, dict[str, Any]] = {}
    for spk, lista in sorted(por_spk.items()):
        total_s = sum(max(0.0, t["end"] - t["start"]) for t in lista)
        # Prioriza falas mais informativas (nem curtíssimas de 2 palavras, nem blocos gigantes)
        ordenadas = sorted(lista, key=lambda x: min(len(x["text"]), 260), reverse=True)
        escolhidas = sorted(ordenadas[:max_amostras], key=lambda x: x["start"])
        resumo[spk] = {
            "turnos": len(lista),
            "segundos": round(total_s, 1),
            "amostras": [
                {
                    "ts": f"{fmt_ts(x['start'])} - {fmt_ts(x['end'])}",
                    "texto": x["text"][:240] + ("…" if len(x["text"]) > 240 else ""),
                }
                for x in escolhidas
            ],
        }
    return resumo


def renderizar_markdown(
    turnos: list[dict[str, Any]],
    mapa: dict[str, str] | None = None,
    titulo: str | None = None,
    data: str | None = None,
    origem: str | None = None,
    duracao_s: float | None = None,
) -> str:
    mapa = mapa or {}
    resolvidos = []
    for t in turnos:
        spk = mapa.get(t["speaker"], t["speaker"])
        if resolvidos and resolvidos[-1]["speaker"] == spk and t["start"] - resolvidos[-1]["end"] <= 2.0:
            resolvidos[-1]["end"] = max(resolvidos[-1]["end"], t["end"])
            resolvidos[-1]["text"] = (resolvidos[-1]["text"] + " " + t["text"]).strip()
        else:
            resolvidos.append({"start": t["start"], "end": t["end"], "speaker": spk, "text": t["text"]})

    participantes = sorted({t["speaker"] for t in resolvidos})
    cab = ["---"]
    if titulo:
        cab.append(f'Título: "{titulo}"')
    if data:
        cab.append(f"Data: {data}")
    cab.append(f"Participantes: [{', '.join(participantes)}]")
    if duracao_s is not None:
        cab.append(f"Duração: {fmt_ts(duracao_s)}")
    if origem:
        cab.append(f'Arquivo original: "{origem}"')
    cab.append("Gerado por: verba (mlx-whisper + senko)")
    cab.append("---")
    cab.append("")

    corpo = [f"[{fmt_ts(t['start'])} - {fmt_ts(t['end'])}] **{t['speaker']}**: {t['text']}" for t in resolvidos]
    return "\n".join(cab) + "\n\n".join(corpo) + "\n"


def parse_mapa(s: str) -> dict[str, str]:
    mapa: dict[str, str] = {}
    for par in s.split(","):
        par = par.strip()
        if not par:
            continue
        if "=" not in par:
            raise ValueError(f"Mapeamento inválido '{par}' (use SPEAKER_01=Nome)")
        k, v = par.split("=", 1)
        mapa[k.strip()] = v.strip()
    return mapa


def resolver_ffmpeg() -> str:
    """Usa o ffmpeg do sistema se existir; senão usa o binário estático embutido do imageio-ffmpeg."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise RuntimeError(
            "ffmpeg não encontrado no PATH e não foi possível carregar imageio-ffmpeg."
        ) from exc


def garantir_ffmpeg_no_path() -> None:
    """mlx-whisper chama `ffmpeg` pelo PATH; se só temos o binário do imageio-ffmpeg
    (nome diferente de `ffmpeg`), expõe-o via symlink numa pasta temporária no PATH."""
    if shutil.which("ffmpeg"):
        return
    exe = Path(resolver_ffmpeg())
    pasta = Path(tempfile.mkdtemp(prefix="verba-ffmpeg-"))
    (pasta / "ffmpeg").symlink_to(exe)
    os.environ["PATH"] = f"{pasta}{os.pathsep}{os.environ.get('PATH', '')}"


def extrair_wav(entrada: Path, saida: Path, canal: str | None = None) -> float:
    ffmpeg_bin = resolver_ffmpeg()
    cmd = [ffmpeg_bin, "-y", "-v", "error", "-i", str(entrada), "-vn", "-ar", "16000", "-c:a", "pcm_s16le"]
    if canal == "left":
        cmd += ["-af", "pan=mono|c0=c0"]
    elif canal == "right":
        cmd += ["-af", "pan=mono|c0=c1"]
    else:
        cmd += ["-ac", "1"]
    cmd.append(str(saida))
    subprocess.run(cmd, check=True)
    import soundfile as sf
    info = sf.info(str(saida))
    return float(info.duration)


def transcrever_whisper(wav: Path, modelo: str, lang: str) -> list[dict[str, Any]]:
    if eh_apple_silicon():
        garantir_ffmpeg_no_path()
        import mlx_whisper
        # verbose=False ativa a barra de progresso tqdm no stderr sem despejar cada frase
        res = mlx_whisper.transcribe(
            str(wav),
            path_or_hf_repo=modelo,
            language=lang,
            condition_on_previous_text=False,
            verbose=False,
        )
        return list(res.get("segments", []))

    from faster_whisper import WhisperModel
    device = os.environ.get("VERBA_DEVICE", "auto")
    compute = "float16" if device == "cuda" else "int8"
    model = WhisperModel(modelo, device=device, compute_type=compute)
    segs, info = model.transcribe(str(wav), language=lang, condition_on_previous_text=False)
    out = []
    dur = float(getattr(info, "duration", 0.0) or 0.0)
    ultimo_pct = -10
    for s in segs:
        out.append({"start": float(s.start), "end": float(s.end), "text": s.text})
        if dur > 0:
            pct = int(min(100, (s.end / dur) * 100))
            if pct >= ultimo_pct + 10:
                ultimo_pct = pct
                print(f"[verba] Transcrição: {pct}% ({fmt_ts(s.end)}/{fmt_ts(dur)})", file=sys.stderr, flush=True)
    return out


def diarizar_senko(wav: Path) -> list[dict[str, Any]]:
    import senko
    diarizer = senko.Diarizer(device="auto", warmup=False, quiet=True)
    res = diarizer.diarize(str(wav), accurate=True)
    raw = res.get("merged_segments") or res.get("raw_segments") or []
    return [{"start": float(x["start"]), "end": float(x["end"]), "speaker": str(x["speaker"])} for x in raw]


def imprimir_amostras(amostras: dict[str, dict[str, Any]]) -> None:
    print("\n=== FALANTES DETECTADOS ===")
    for spk, info in amostras.items():
        print(f"\n{spk} ({info['turnos']} turnos · {fmt_ts(info['segundos'])} falados):")
        for am in info["amostras"]:
            print(f"  [{am['ts']}] {am['texto']}")


def cmd_transcrever(args: argparse.Namespace) -> int:
    entrada = Path(args.arquivo).expanduser().resolve()
    if not entrada.exists():
        print(f"erro: arquivo não encontrado: {entrada}", file=sys.stderr)
        return 1

    out_dir = Path(args.out_dir).expanduser().resolve() if args.out_dir else entrada.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    base = entrada.stem

    t_total = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="verba-") as tmp:
        tmp_dir = Path(tmp)
        if args.stereo_me:
            canal_eu = args.stereo_me
            canal_outros = "right" if canal_eu == "left" else "left"
            wav_eu = tmp_dir / "eu.wav"
            wav_outros = tmp_dir / "outros.wav"
            print(f"[verba] Extraindo canais separados ({canal_eu}={args.eu_nome}, {canal_outros}=outros)...", file=sys.stderr)
            dur = extrair_wav(entrada, wav_eu, canal=canal_eu)
            extrair_wav(entrada, wav_outros, canal=canal_outros)

            print("[verba] Transcrevendo sua voz...", file=sys.stderr)
            segs_eu = transcrever_whisper(wav_eu, args.model, args.lang)
            diar_eu = diarizar_senko(wav_eu)
            for d in diar_eu:
                d["speaker"] = args.eu_nome
            turnos_eu, desc_eu = alinhar_segmentos(segs_eu, diar_eu)

            print("[verba] Transcrevendo e diarizando outros participantes...", file=sys.stderr)
            segs_outros = transcrever_whisper(wav_outros, args.model, args.lang)
            diar_outros = diarizar_senko(wav_outros)
            turnos_outros, desc_outros = alinhar_segmentos(segs_outros, diar_outros)

            turnos = sorted(turnos_eu + turnos_outros, key=lambda x: x["start"])
            descartados = desc_eu + desc_outros
        else:
            wav = tmp_dir / "audio.wav"
            print(f"[verba] [1/3] Extraindo áudio de {entrada.name}...", file=sys.stderr, flush=True)
            t_etapa = time.perf_counter()
            dur = extrair_wav(entrada, wav)
            print(f"[verba] [1/3] Áudio extraído ({fmt_ts(dur)}) em {time.perf_counter() - t_etapa:.1f}s.", file=sys.stderr, flush=True)

            print("[verba] [2/3] Diarizando com senko...", file=sys.stderr, flush=True)
            t_etapa = time.perf_counter()
            diar = diarizar_senko(wav)
            n_spks = len({d["speaker"] for d in diar})
            print(f"[verba] [2/3] Diarização concluída ({n_spks} falantes) em {time.perf_counter() - t_etapa:.1f}s.", file=sys.stderr, flush=True)

            print(f"[verba] [3/3] Transcrevendo com {'mlx-whisper' if eh_apple_silicon() else 'faster-whisper'} ({args.model}, lang={args.lang})...", file=sys.stderr, flush=True)
            t_etapa = time.perf_counter()
            segs = transcrever_whisper(wav, args.model, args.lang)
            print(f"[verba] [3/3] Transcrição concluída ({len(segs)} segmentos) em {time.perf_counter() - t_etapa:.1f}s.", file=sys.stderr, flush=True)
            turnos, descartados = alinhar_segmentos(segs, diar)

    amostras = calcular_amostras(turnos)
    data_arq = dt.date.fromtimestamp(entrada.stat().st_mtime).isoformat()
    dados = {
        "versao": 1,
        "arquivo_original": str(entrada),
        "nome_original": entrada.name,
        "data": data_arq,
        "duracao_s": round(dur, 2),
        "idioma": args.lang,
        "modelo": args.model,
        "descartados_silencio": descartados,
        "amostras": amostras,
        "turnos": turnos,
    }

    json_path = out_dir / f"{base}.verba.json"
    md_path = out_dir / f"{base}.rascunho.md"
    json_path.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(
        renderizar_markdown(turnos, titulo=base, data=data_arq, origem=entrada.name, duracao_s=dur),
        encoding="utf-8",
    )

    dt_total = time.perf_counter() - t_total
    print(f"Concluído em {dt_total:.1f}s ({len(turnos)} turnos, {descartados} segmentos de silêncio/alucinação descartados)")
    print(f"JSON:     {json_path}")
    print(f"Rascunho: {md_path}")
    imprimir_amostras(amostras)
    return 0


def cmd_amostras(args: argparse.Namespace) -> int:
    p = Path(args.json_file).expanduser().resolve()
    dados = json.loads(p.read_text(encoding="utf-8"))
    imprimir_amostras(dados.get("amostras") or calcular_amostras(dados.get("turnos", [])))
    return 0


def cmd_rotular(args: argparse.Namespace) -> int:
    p = Path(args.json_file).expanduser().resolve()
    dados = json.loads(p.read_text(encoding="utf-8"))
    mapa = parse_mapa(args.mapa)
    titulo = args.titulo or Path(dados.get("nome_original", p.stem)).stem
    data = args.data or dados.get("data") or dt.date.today().isoformat()
    md = renderizar_markdown(
        dados.get("turnos", []),
        mapa=mapa,
        titulo=titulo,
        data=data,
        origem=dados.get("nome_original"),
        duracao_s=dados.get("duracao_s"),
    )
    out = Path(args.out).expanduser().resolve() if args.out else p.with_name(f"{titulo}.md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    if args.limpar:
        p.unlink(missing_ok=True)
        rasc = p.with_name(p.name.replace(".verba.json", ".rascunho.md"))
        rasc.unlink(missing_ok=True)
    print(f"Transcrição rotulada salva em: {out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="verba", description="Transcrição e diarização local em Apple Silicon")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_tr = sub.add_parser("transcrever", help="Transcreve e diariza vídeo ou áudio localmente")
    p_tr.add_argument("arquivo", help="Caminho do vídeo ou áudio (.mov, .mp4, .m4a, .wav, .mp3)")
    p_tr.add_argument("--lang", default="pt", help="Idioma (padrão: pt)")
    p_tr.add_argument("--model", default=MODELO_PADRAO, help=f"Modelo MLX Whisper (padrão: {MODELO_PADRAO})")
    p_tr.add_argument("--out-dir", help="Pasta de saída (padrão: mesma pasta do arquivo)")
    p_tr.add_argument("--stereo-me", choices=["left", "right"], help="Canal estéreo (L/R) que tem só a sua voz, em gravações com o microfone isolado num canal")
    p_tr.add_argument("--eu-nome", default="Eu", help="Nome para a sua voz no modo --stereo-me (padrão: Eu)")
    p_tr.set_defaults(func=cmd_transcrever)

    p_am = sub.add_parser("amostras", help="Mostra amostras de fala de cada SPEAKER_XX")
    p_am.add_argument("json_file", help="Arquivo .verba.json gerado por transcrever")
    p_am.set_defaults(func=cmd_amostras)

    p_rot = sub.add_parser("rotular", help="Aplica nomes reais aos SPEAKER_XX e gera o Markdown final")
    p_rot.add_argument("json_file", help="Arquivo .verba.json gerado por transcrever")
    p_rot.add_argument("--mapa", required=True, help='Mapeamento, ex.: "SPEAKER_01=Greice,SPEAKER_02=Gabriel,SPEAKER_03=Eu"')
    p_rot.add_argument("--out", help="Caminho do arquivo .md final")
    p_rot.add_argument("--titulo", help="Título da reunião no cabeçalho")
    p_rot.add_argument("--data", help="Data da reunião (AAAA-MM-DD)")
    p_rot.add_argument("--limpar", action="store_true", help="Remove os arquivos temporários (.verba.json e .rascunho.md)")
    p_rot.set_defaults(func=cmd_rotular)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
