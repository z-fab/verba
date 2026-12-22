# verba

**Local-first meeting transcription & speaker diarization for macOS, Linux & Windows — zero API keys, zero cloud, zero Hugging Face tokens.**

`verba` combines [`mlx-whisper`](https://github.com/ml-explore/mlx-examples/tree/main/whisper) (on Apple Silicon GPU) or [`faster-whisper`](https://github.com/SYSTRAN/faster-whisper) (on Linux, Windows & Intel Mac, CUDA or CPU) with [`senko`](https://github.com/narcotic-sh/senko) (speaker diarization + VAD) into a single self-contained Python CLI runnable via `uv run`.

## Features

- **100% local & private:** Audio never leaves your machine.
- **Cross-platform:** Automatically selects `mlx-whisper` on Apple Silicon and `faster-whisper` on Linux/Windows/Intel via PEP 723 platform markers.
- **Zero tokens / zero setup:** Uses PEP 723 inline dependencies (`uv run`) and open models without gated Hugging Face tokens.
- **Automatic speaker count:** Detects speakers automatically without forcing `k` upfront.
- **Silence hallucination filter:** Uses `senko`'s VAD speech segments + repetition filtering to strip Whisper's classic silence hallucinations.
- **Optional stereo mode (`--stereo-me left|right`):** If a recording has your mic on one stereo channel and the call audio on the other, your voice is labeled deterministically while other speakers are diarized separately.
- **Agent-friendly workflow:** Outputs structured `.verba.json` + representative speaker samples so an AI agent can propose a speaker-to-name mapping for you to confirm in 5 seconds.

## Requirements

- macOS (Apple Silicon or Intel), Linux, or Windows
- `uv` (`brew install uv` / `pip install uv`)
- `ffmpeg` is **optional** (uses system `ffmpeg` if installed, otherwise automatically falls back to the bundled binary from `imageio-ffmpeg`)

## Usage

```bash
# 1. Transcribe & diarize any video or audio file (.mov, .mp4, .m4a, .wav, .mp3)
uv run skills/verba/scripts/verba.py transcrever meeting.mov --lang pt --out-dir /tmp/verba

# 2. Label speakers after confirming who is who
uv run skills/verba/scripts/verba.py rotular /tmp/verba/meeting.verba.json \
  --mapa "SPEAKER_01=Alice,SPEAKER_02=Bob,SPEAKER_03=Me" \
  --titulo "Product Workshop" \
  --out meeting-transcript.md \
  --limpar
```

### Stereo recording with your mic isolated on one channel (optional)

```bash
uv run skills/verba/scripts/verba.py transcrever call.mov --lang pt --stereo-me left --eu-nome "Me"
```

## Install as a plugin

Claude Code:

```bash
claude plugin marketplace add z-fab/verba
claude plugin install verba@verba --scope user
```

Codex:

```bash
codex plugin marketplace add z-fab/verba
codex plugin add verba@verba
```

Cursor: `agent plugin marketplace add https://github.com/z-fab/verba`. Antigravity: clone the repo and run `agy plugin install <path-to-clone>`.

The plugin is also listed in the `zfab-skills` marketplace (`verba@zfab-skills`), where this repo is a git submodule.

## License

[MIT](LICENSE)
