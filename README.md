# Hey Delta: a full-duplex voice agent for a Raspberry Pi 5

An interruptible voice AI agent for the Raspberry Pi 5 (AI231 ME3, Arvir Jane R. Redondo). It builds on the
"Hey Delta" wake word from ME2 ([Hey-Delta-Voice-Command-Device](https://github.com/cabbagespinach/Hey-Delta-Voice-Command-Device)):
say "Hey Delta" once, then talk normally. The agent answers, uses tools, and builds web pages, documents and
slides with a coding agent. You can talk over it while it speaks.

## How it works

```
mic -> PipeWire echo cancel -> wake word (BC-ResNet-6, on the Pi) -> Silero VAD + Smart Turn -> loudness gate
    -> Deepgram streaming ASR (own MCP server) -> LLM (gpt-oss-120b via OpenRouter: Groq, Cerebras as backup)
    -> tools (own MCP server) / Qwen Code for longer tasks -> Piper TTS (own MCP server, on the Pi) -> speaker
```

| Part | Where |
|---|---|
| Voice loop: wake word, VAD, turn end, loudness gate, playback | [agent/voice_agent.py](agent/voice_agent.py), [agent/wakeword.py](agent/wakeword.py), [agent/me3_voice.py](agent/me3_voice.py) (entry point) |
| Conversation logic: talk-through, pause/resume, "quiet", queued requests | [agent/me3_agent.py](agent/me3_agent.py), prompts in [agent/design_prompts.py](agent/design_prompts.py) |
| Tool choice (router, top-k tools per turn) | [agent/router.py](agent/router.py), [agent/tool_catalog.py](agent/tool_catalog.py) |
| Longer tasks (web pages, Word, Excel, PowerPoint) with Qwen Code in a sandbox, published to GitHub Pages | [agent/task_agent.py](agent/task_agent.py), [agent/qwen_wall.py](agent/qwen_wall.py), [agent/github_publish.py](agent/github_publish.py) |
| Questions about a prepared document folder | [agent/me4_prepare.py](agent/me4_prepare.py), [agent/me4_data.py](agent/me4_data.py) |
| MCP servers: ASR, TTS, tools (timers, alarms, reminders, notes, music, volume, weather, places, web search, Calendar, Gmail, simulated smart home) | [mcp_servers/](mcp_servers) |
| Home dashboard (browser) | [dashboard/](dashboard) |

## Documents

| Document | What |
|---|---|
| [docs/DESIGN.md](docs/DESIGN.md) | the design (FINALv21): every state and what happens in each situation |
| [docs/PLAN.md](docs/PLAN.md) | the project plan and decisions, with progress |
| [docs/CONTEXT_FOLDER_PLAN.md](docs/CONTEXT_FOLDER_PLAN.md) | the plan for answering questions about a given folder of files |
| [docs/literature_review_document_qa.md](docs/literature_review_document_qa.md) | literature review: question answering over documents |
| [docs/KIT_README.txt](docs/KIT_README.txt) | notes for each Pi test kit, newest first (what changed, how it was tested) |

## Running it on the Pi

1. Python 3.11 environment: `pip install -r requirements.txt`. Qwen Code (`npm install -g @qwen-code/qwen-code@0.25.1`),
   `mpv` and `bubblewrap` for the tasks and music.
2. Keys: copy [.env.example](.env.example) to `/home/heydelta/ME3/.env` and fill it in.
3. Wake word model: `heydelta_bcresnet6.onnx` + `deploy_config.json` from `AI231ME2RedondoModelWeights.zip` in the
   [ME2 release v1.1](https://github.com/cabbagespinach/Hey-Delta-Voice-Command-Device/releases/tag/v1.1), into
   `models/wakeword/`. Licence CC BY-NC 4.0.
4. Piper voice: `python -m piper.download_voices en_US-amy-medium --data-dir voices`.
5. Optional, a document folder: `python agent/me4_prepare.py <folder>` writes `data/me4/`.
6. Run: `python agent/me3_voice.py` (say "Hey Delta"), or `--start-on` to skip the wake word.
   `python agent/me3_voice.py --help` lists the options.

The demo-day documents, recordings and logs are not in this repository.

## Licence

Code: MIT ([LICENSE](LICENSE)). The ME2 wake word model keeps its own licence (CC BY-NC 4.0).
