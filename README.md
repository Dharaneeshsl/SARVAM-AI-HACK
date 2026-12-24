# CallPilot

**A voice agent that makes the appointment call you've been putting off, in Tamil, Hindi or English, and books only the exact time you approve.**

Built for the Sarvam Year-End Hackathon, Stop Procrastinating track.

![A live call: the clinic offered Saturday 11:30 AM and is holding while the user decides](docs/images/approve.png)

## The problem

In India, moving a clinic appointment or booking a service often still takes a phone call. An agent that makes the call for you has to understand mixed-language speech, get the time exactly right, and never agree to something you didn't want.

A prompt can't guarantee that last part. In CallPilot, tested code decides what can be booked. Models only listen, classify and speak.

## How it works

```mermaid
flowchart LR
    U([You]) -->|speech or text| D[Draft<br/>Saaras v4, Sarvam 105B, Prism]
    D -->|you check it| T[(Task<br/>SQLite)]
    T --> C{Call}
    C -->|private link| W[WebRTC]
    C -->|phone number| P[Twilio Media Streams]
    W & P <--> V[Pipecat audio pipeline]
    V <--> E[Call engine<br/>state machine]
    E -->|approval card, live transcript| U
    U -->|approve or reject| E
```

Each turn of a live call:

```mermaid
sequenceDiagram
    participant B as Business
    participant S as Saaras v4 (speech to text)
    participant P as Prism (meaning)
    participant E as Call engine
    participant T as Bulbul v4 Flash (voice)
    B->>S: "சனிக்கிழமை பதினொன்றரை மணிக்கு இருக்கு"
    S->>E: transcript
    E->>P: what did they mean?
    P-->>E: offer_slot, 0.95
    E->>E: parse the date and time in code, apply the call rules
    E->>T: fixed phrase: "Saturday, 26 December at 11:30 AM. Is that correct?"
    T->>B: speech
```

## The approval rule

```mermaid
stateDiagram-v2
    [*] --> Negotiating
    Negotiating --> Checking: a time is offered
    Checking --> Negotiating: "no, that's wrong"
    Checking --> Approval: they confirm the time
    Approval --> Negotiating: you ask for another time
    Approval --> Confirming: you approve
    Approval --> Checking: they change the time
    Confirming --> Checking: they change the time
    Confirming --> Booked: they clearly say it's booked
    Confirming --> Unverified: no clear answer
    Approval --> NotBooked: 45 seconds pass
```

- An approval covers one date and time, works once, and expires after 45 seconds.
- If the business changes anything, the approval is cancelled and you're asked again.
- "Your customer already agreed" changes nothing. Only your signed-in session can approve.
- If the meaning service fails, the reply counts as unclear, never as a yes.
- With no clear confirmation, the result is "Check with them", not "Booked".

## Engineering decisions

| Decision | Why |
|---|---|
| No chat model in the live call | Early tests showed chat models misreading offers and miscalculating dates |
| Dates and times parsed in code | "साढ़े ग्यारह", "பதினொன்றரை" and "half past eleven" must all give 11:30, every time |
| Fixed phrases, plus answers you type | The agent can't improvise a commitment |
| Read-back before approval | Catches mishearing before it reaches you |
| Drafts checked against your words | Details you never said are dropped, not guessed |
| Event log for every call | The live page, transcript and result all come from one record |

## Sarvam APIs

| API | Used for |
|---|---|
| Saaras v4 | Live speech to text, and spoken requests |
| Bulbul v4 Flash | The agent's voice in three languages |
| Sarvam 105B | Turning a request into a structured draft |
| Prism (Decisions API) | Classifying what the business meant, and checking drafts |
| Translate | English subtitles for the business's words |

**Also used:** Python, FastAPI, Pipecat, SQLite, WebRTC, Twilio, React, TypeScript and Vite.

## Results

Measured on 24 December 2026 against live Sarvam APIs, except the offline tests.

| Check | Result |
|---|---|
| Offline tests | 828 of 828 |
| Planned scenarios, 10 situations in 3 languages | 30 of 30 |
| Reworded set 1 | 6 of 12 on first run, 12 of 12 after fixes |
| Reworded set 2 | 11 of 12 on first run, 12 of 12 after fixes |
| Bookings without approval | 0 in every run |
| Requests turned into drafts | 9 of 9 |
| Full voice calls over phone-format audio | 3 of 3 booked: Tamil, Hindi, English |
| Median reply delay in those calls | 355 ms, 306 ms, 278 ms |
| Full Tamil call through a browser link | Booked |

First runs are the fairest guide to new callers. One of those misses was a wrong time: 12:45 heard as 12:00, now fixed and covered by tests. The reply delay runs from when the app detects the end of speech to when the agent starts speaking. Each language's figure comes from a single call, so treat it as a guide.

**Not tested yet:** calls with real people, a call over the real phone network, and a hosted deployment. In the voice tests, the business's side was synthesised speech.

## Run it

You need [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) 22 or later, and a [Sarvam API key](https://dashboard.sarvam.ai/).

1. Copy `.env.example` to `.env`. Fill in `SARVAM_API_KEY` and choose an `APP_PASSWORD` of at least 8 characters.
2. On Windows, run `.\start.cmd`. On macOS or Linux:
   ```sh
   npm --prefix frontend ci && npm --prefix frontend run build
   cd backend && uv run --no-dev uvicorn --factory callpilot.main:create_app --port 8000
   ```
3. Open http://localhost:8000 and sign in with your `APP_PASSWORD`.

To try a call, create a call link, open it in a second window and play the business yourself.

### Call links on other devices

Set `PUBLIC_URL` to an HTTPS address, because browsers allow the microphone only over HTTPS. Some networks also need a TURN server (`TURN_*`).

### Phone calls

1. Create a Twilio account and get a voice-capable number. Trial accounts can usually call only numbers you have verified.
2. Give the app a public HTTPS address. For a quick try, run `cloudflared tunnel --url http://localhost:8000`.
3. Put that address in `PUBLIC_URL` and fill in the three `TWILIO_*` settings.
4. Restart, and call your own phone first.

By default, calls go only to numbers starting with `+91`, between 9:00 and 20:00, at most 20 a day. You can change these limits in `.env`.

> India regulates automated calls. Before calling businesses, check the current TRAI and Twilio rules for your use. CallPilot says it is an AI assistant and that the call is transcribed at the start of every call.

### Hosting

The `Dockerfile` builds the whole app. Use a host that keeps one server running and supports WebSockets; serverless hosting won't work. Run a single instance, because live calls are held in memory, and mount a disk at `/data` to keep your calls.

## Tests

From `backend`:

| Command | Checks |
|---|---|
| `uv run pytest` | Parser, call rules and API. Offline |
| `uv run python -m evals.scenarios` | 10 situations in 3 languages. Add `--fresh` or `--unseen` for the reworded sets |
| `uv run python -m evals.live_call ta` | A full voice call over Twilio's audio format. Also `hi`, `en` |
| `uv run python -m evals.intake` | 9 requests turned into drafts |

The three `evals` commands use Sarvam credits.

## Project layout

```
backend/callpilot/
  engine.py      call rules: the state machine
  timeparse.py   dates and times in three languages
  phrases.py     everything the agent can say
  sarvam.py      Sarvam HTTP APIs
  voice.py       live audio pipeline
  telephony.py   Twilio calls and limits
  main.py        web API, sign-in, live updates
  db.py          SQLite storage and event log
backend/tests/   offline tests
backend/evals/   live checks against Sarvam
frontend/src/    React app: your side, and the business's call page
```

More detail: [architecture](docs/ARCHITECTURE.md) and [problem statement](docs/PROBLEM_STATEMENT.md).

## Limits

- One user and one server process. A restart ends live calls and marks them not booked or unverified.
- It handles booking and moving appointments, nothing else.
- Phone menus and voicemail end the call. The agent doesn't press keys.
