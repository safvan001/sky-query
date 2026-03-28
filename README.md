# Sky Query — Voice-enabled Airline Assistant

A Flask-based voice and text chatbot for airline queries. Ask about flight status, baggage, check-in, cancellations, and more — via text or microphone. Powered by **Google Gemini** or **OpenAI GPT-4o-mini** with function calling.

---

## Features

- **Chat UI** at `http://localhost:5000` — type or speak your query
- **Voice input** — records audio, transcribes via Google Speech Recognition
- **Voice output** — optional TTS reply (MP3 via gTTS)
- **Live flight data** via [AeroDataBox (RapidAPI)](https://rapidapi.com/aerodatabox/api/aerodatabox)
- **Airline policies** — baggage, check-in, cancellation, change, upgrade (BA, EK, AI, VS, QF)
- **LLM function calling** — Gemini or OpenAI GPT-4o-mini (switchable via `.env`)
- **Conversation memory** — each browser tab keeps its own session history
- **Swagger UI** at `http://localhost:5000/apidocs`

---

## Project Layout

```
sky-query/
├── app/
│   ├── routes/
│   │   └── api.py               # /query, /flight, /health, /session/clear
│   ├── services/
│   │   ├── llm_router.py        # routes to Gemini or OpenAI based on LLM_PROVIDER
│   │   ├── gemini_handler.py    # Gemini function-calling + session memory
│   │   ├── openai_handler.py    # OpenAI GPT-4o-mini function-calling + session memory
│   │   ├── context_builder.py   # detects intent/airline, builds system prompt
│   │   ├── flight_service.py    # AeroDataBox live flight lookup
│   │   ├── voice_service.py     # STT (SpeechRecognition) + TTS (gTTS/pyttsx3)
│   │   ├── query_parser.py      # regex flight number extraction
│   │   └── airport_data.py      # static Heathrow (LHR) airport data
│   ├── templates/
│   │   └── chat.html            # chat UI
│   └── static/
│       ├── css/chat.css
│       └── js/chat.js           # sends text/voice, plays TTS, manages session_id
├── data/
│   ├── airline_data.json        # airline policies (baggage, check-in, etc.)
│   └── heathrow_airport.json    # terminal/gate reference data
├── config.py
├── run.py
├── requirements.txt
└── .env
```

---

## Setup

**Python 3.11+ required** (3.12 recommended).

```bash
cd sky-query

python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

---

## Environment Variables

Create a `.env` file in the project root:

```env
# ── Flask ─────────────────────────────────────────────────────────────────────
SECRET_KEY=your-secret-key-here
FLASK_ENV=development
FLASK_DEBUG=true
LOG_LEVEL=INFO

# ── AeroDataBox via RapidAPI (live flight data) ───────────────────────────────
# Get your key at https://rapidapi.com/aerodatabox/api/aerodatabox
# Without this key, mock flight data is returned instead.
RAPIDAPI_KEY=your_rapidapi_key_here
AERODATABOX_BASE_URL=https://aerodatabox.p.rapidapi.com
AERODATABOX_HOST=aerodatabox.p.rapidapi.com
AERODATABOX_CACHE_TTL=60

# ── LLM Provider ──────────────────────────────────────────────────────────────
# Set to 'gemini' or 'openai'  (default: gemini)
LLM_PROVIDER=gemini

# ── Google Gemini ─────────────────────────────────────────────────────────────
# Get your key at https://aistudio.google.com/app/apikey
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-2.5-flash-lite

# ── OpenAI (alternative to Gemini) ───────────────────────────────────────────
# Get your key at https://platform.openai.com/api-keys
OPENAI_API_KEY=your_openai_api_key_here
OPENAI_MODEL=gpt-4o-mini

# ── Voice / TTS ───────────────────────────────────────────────────────────────
# gtts (online, default) or pyttsx3 (offline)
TTS_ENGINE=gtts
DEFAULT_AUDIO_LANGUAGE=en
```

> You only need **one of** `GEMINI_API_KEY` or `OPENAI_API_KEY` depending on which `LLM_PROVIDER` you set.

---

## Run

```bash
python run.py
```

Open the chat UI: **http://127.0.0.1:5000**  
Open Swagger docs: **http://127.0.0.1:5000/apidocs**

---

## How It Works

```
User types/speaks a query
        ↓
POST /query  (text or audio)
        ↓
context_builder  →  detects airline + intent  →  builds system prompt
        ↓
llm_router  →  picks Gemini or OpenAI based on LLM_PROVIDER
        ↓
LLM sends back a tool call (e.g. get_flight_status)
        ↓
Tool runs  →  hits AeroDataBox API or reads airline_data.json
        ↓
Tool result sent back to LLM  →  LLM returns final spoken answer
        ↓
(optional) TTS  →  base64 MP3 played in browser
```

Each browser tab gets a unique `session_id` (UUID), so the LLM remembers earlier messages in the same tab.

---

## API Endpoints

| Method | Path | Description |
|--------|------|-------------|
| `POST` | `/query` | Main chat endpoint (text or voice) |
| `GET` | `/flight/<number>` | Direct flight status lookup |
| `POST` | `/session/clear` | Clear conversation history for a session |
| `GET` | `/health` | Health check |
| `GET` | `/apidocs` | Swagger UI |

### POST `/query` — example

```bash
curl -X POST http://127.0.0.1:5000/query \
  -H "Content-Type: application/json" \
  -d '{"text": "Where is flight 6E571?", "session_id": "abc123"}'
```

Response:
```json
{
  "ok": true,
  "message": "Flight 6E571 is expected to depart from Calicut at 20:45.",
  "audio_base64": null
}
```

Add `?tts=true` (or `"tts": true` in the body) to get a spoken MP3 reply in `audio_base64`.

---

## Switching LLM Provider

In `.env`:

```env
LLM_PROVIDER=gemini   # uses Gemini (default)
LLM_PROVIDER=openai   # uses GPT-4o-mini
```

Restart the server after changing. No code changes needed.

---

## License

Example project — use and modify freely.
