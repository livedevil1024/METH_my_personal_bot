# METH

**METH** is a local, LLM-based Windows assistant that starts as a lightweight terminal application and grows into a voice-controlled action assistant.

> **Core Principle:** *The LLM decides what should happen. Python decides whether it is allowed. Python performs the action.*

---

## Capabilities

**METH will:**
- Run locally on Windows using Ollama.
- Automatically understand and reply in **English**, **Hindi**, and **Hinglish**.
- Handle greetings, basic reasoning, mathematics, and general conversation.
- Write, explain, and debug code.
- Open and close apps, files, folders, and webpages after user permission.
- Run explicit file and project automation tasks only when asked.
- Use minimal VRAM/memory when idle (`keep_alive=0`, short-term memory only).
- Support offline voice input, voice output, and a `"Hey METH"` wake word in later stages.

**METH will not:**
- Fill website forms or type into webpages.
- Automatically manage or index files in the background.
- Store passwords, banking details, or sensitive personal data.
- Run unrestricted shell commands.
- Perform irreversible actions without confirmation.

---

## Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| Language | Python | Main development language |
| Local AI Runtime | Ollama | Runs local LLMs |
| General Model | `llama3.2:3b` | Chat, reasoning, English/Hindi/Hinglish |
| Coding Model | `qwen2.5-coder:3b` | Code writing, explanation, debugging |
| LLM Client | `ollama` | Connects Python to Ollama |
| Terminal UI | `rich` | Clean terminal output and panels |
| Speech-to-Text | `faster-whisper` | Offline voice recognition (INT8) |
| Text-to-Speech | Piper (SAPI fallback) | Offline voice output |
| Wake Word | `openWakeWord` | `"Hey METH"` detection |
| App & Browser Control | `subprocess`, `os`, `pathlib`, `webbrowser` | Open/close apps, files, and URLs |
| Testing | `pytest` | Automated tests |

---

## Project Structure

```text
.
├── meth.py                  # Main entry point
├── config.json              # App, model, and memory settings
├── requirements.txt         # Python dependencies
├── models/                  # Local voice/wake-word models
├── logs/                    # Action and runtime logs
├── actions/                 # Action engine & safety gates
│   ├── apps.py
│   ├── browser.py
│   ├── files.py
│   └── permissions.py
├── core/                    # LLM brain, routing, memory, prompts
│   ├── brain.py
│   ├── memory.py
│   ├── prompts.py
│   └── router.py
├── voice/                   # STT, TTS, and wake-word modules
│   ├── stt.py
│   ├── tts.py
│   └── wakeword.py
└── tests/                   # Automated test suite
    ├── test_actions.py
    ├── test_language.py
    └── test_permissions.py
```

---

## Getting Started

1. **Activate the virtual environment (PowerShell):**
   ```powershell
   .\venv\Scripts\Activate.ps1
   ```

2. **Install base dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

3. **Run METH:**
   ```powershell
   python meth.py
   ```

---

## Development Roadmap

1. **Stage 1:** Terminal chat core (`meth.py`, `rich`, `llama3.2:3b`, 6-message memory)
2. **Stage 2:** Automatic language detection & coding model routing (`qwen2.5-coder:3b`)
3. **Stage 3:** Low-memory & session management (`memory status`, `unload model`, `clear chat`)
4. **Stage 4:** Action engine & 5-level permission gate
5. **Stage 5:** Explicit file and project automation with previews and backups
6. **Stage 6:** Voice output (Piper TTS + Windows SAPI fallback)
7. **Stage 7:** Push-to-talk voice input (`faster-whisper`)
8. **Stage 8:** Wake word (`"Hey METH"` via `openWakeWord`)
9. **Stage 9:** Final unified integration (settings, action logs, error recovery, optional tray icon / executable)
