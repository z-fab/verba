---
name: verba
description: >
  Transcreve e separa falantes (diarização) 100% localmente (macOS Apple Silicon, Linux e Windows; mlx-whisper ou
  faster-whisper + senko, sem tokens nem nuvem) a partir de gravações de reunião em vídeo ou áudio (.mov, .mp4, .m4a,
  .wav, .mp3), inferindo quem é cada participante com confirmação rápida do usuário. Use SEMPRE que o usuário pedir para
  transcrever uma reunião, gravação, vídeo ou áudio, ou separar quem falou o quê antes de guardar/analisar uma conversa.
---

# verba

Transcreve e identifica quem falou o quê em reuniões gravadas — 100% local, sem tokens de API e sem enviar áudio para
a nuvem.

## Pré-requisitos locais

- Apenas **`uv`** (`brew install uv` ou `curl -LsSf https://astral.sh/uv/install.sh | sh`).
- **`ffmpeg` não precisa estar instalado**: se existir no `PATH`, o `verba` usa o do sistema; senão, usa automaticamente o
  binário estático embutido via `imageio-ffmpeg`.
- O cabeçalho PEP 723 do `scripts/verba.py` fixa `requires-python = ">=3.11,<3.14"` (porque `coremltools`/`senko` ainda
  quebram em Python 3.15+) e escolhe `mlx-whisper` no Apple Silicon ou `faster-whisper` no Linux/Windows/Intel.

## Onde está o script

Resolva o caminho absoluto de `scripts/verba.py` a partir da pasta desta `SKILL.md` (ex.: `PLUGIN/skills/verba/scripts/verba.py`).

## Regras de execução (MUITO IMPORTANTE para processos longos)

Reuniões de 30–60 min levam ~2 a 15 minutos para processar (especialmente na primeira execução, quando o `uv` baixa
dependências e o modelo Whisper).

- **NUNCA use `nohup ... &` nem `&` do shell!** Isso faz o comando retornar imediatamente e quebra o aviso automático de
  conclusão, deixando o usuário no escuro.
- **Use sempre o mecanismo nativo de background da sua ferramenta de terminal** (ex.: `run_in_background` no Claude
  Code / `WaitMsBeforeAsync` no Antigravity) e aguarde a notificação real de término do processo.
- Antes de disparar, informe ao usuário a estimativa aproximada (ex.: ~1/4 a 1/3 da duração do vídeo) e que você vai
  avisá-lo assim que terminar.
- Se o processo falhar, leia o stderr/log completo antes de reportar status ao usuário.

## Fluxo obrigatório (3 passos)

1. **Transcrever e diarizar localmente:**
   ```bash
   uv run --python 3.12 <caminho>/verba.py transcrever "<arquivo>" --lang pt --out-dir /tmp/verba-out
   ```
   - Opcional: se a gravação é estéreo com a voz do usuário isolada num dos canais (microfone de um lado, áudio da
     chamada do outro), passe `--stereo-me left` (ou `right`) e `--eu-nome "<Nome>"` para rotular essa voz direto.
   - O script extrai o áudio, roda `senko` (VAD + diarização) e Whisper com progresso no stderr, descarta trechos de
     silêncio/alucinação fora do VAD e imprime **amostras de fala de cada `SPEAKER_XX`**.

2. **Confirmar falantes + metadados numa única pergunta (obrigatório antes de rotular):**
   - Use as amostras impressas (e os nomes que o usuário tiver mencionado) para propor o mapeamento de cada `SPEAKER_XX`
     com 1 trecho característico por pessoa.
   - **Na mesma mensagem**, confirme também:
     - **Título** da reunião
     - **Data real** da reunião (não presuma que a data de modificação do arquivo é a data da reunião!)
     - **Caminho de destino** do `.md` final (se o usuário ainda não informou)
   - Exemplo:
     ```
     SPEAKER_01 → Ana (37 min: "então, sobre o cronograma do projeto…")
     SPEAKER_02 → Eu (10 min: "beleza, deixa eu confirmar um ponto…")

     Confirma esse mapeamento? Pode confirmar também o título, a data da reunião e onde salvar o .md?
     ```

3. **Gerar a transcrição final limpa:**
   ```bash
   uv run --python 3.12 <caminho>/verba.py rotular /tmp/verba-out/<base>.verba.json \
     --mapa "SPEAKER_01=Ana,SPEAKER_02=Eu" \
     --titulo "<Título confirmado>" \
     --data <AAAA-MM-DD> \
     --out "<caminho-final.md>" \
     --limpar
   ```

## Comandos da CLI

| Comando | Para quê |
|---|---|
| `transcrever <midia> [--lang pt] [--out-dir D] [--stereo-me left\|right]` | Extrai áudio, diariza (`senko`), transcreve (`mlx-whisper`/`faster-whisper`), filtra silêncio e imprime amostras |
| `amostras <arquivo.verba.json>` | Reimprime amostras de fala de cada `SPEAKER_XX` |
| `rotular <arquivo.verba.json> --mapa "SPEAKER_01=A,..." [--out F] [--limpar]` | Substitui os rótulos pelos nomes confirmados e gera o Markdown final |
