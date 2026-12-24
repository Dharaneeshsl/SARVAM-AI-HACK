# CallPilot: architecture

**Track:** Stop Procrastinating (Sarvam Year-End Hackathon, Dec 25-30, 2026)

**Goal:** The user says "move my dentist appointment to Saturday" in Tamil, Hindi, English or a mix. The agent calls the clinic, agrees a time, gets the user's approval, confirms the booking and reports back.

**Scope:** booking and moving appointments with any business that takes them by phone.

## Flow

```
User speaks or types a request
  -> draft {business, service, acceptable days and times}, which the user checks and edits
  -> call: phone (Twilio) or private browser link (WebRTC)
  -> business offers a time -> agent reads it back -> business agrees
  -> user gets an approval card: Approve, or Ask for another time
  -> agent asks the business to book it -> business confirms -> booked
```

## Components

| Part | Choice | Code |
|---|---|---|
| Call rules | State machine, no audio or web code in it | `callpilot/engine.py` |
| Dates and times | Deterministic parser for Tamil, Hindi and English | `callpilot/timeparse.py` |
| What the business meant | `sarvam-prism` (Decisions API): intent and question type | `callpilot/sarvam.py` |
| What the agent says | Fixed phrases in three languages | `callpilot/phrases.py` |
| Live audio | Pipecat, `saaras:v4` realtime, `bulbul:v4-flash` | `callpilot/voice.py` |
| Request to draft | `saaras:v4`, `sarvam-105b`, then each detail checked with `sarvam-prism` | `callpilot/sarvam.py` |
| English subtitles | Sarvam Translate for the business. The agent's lines have exact English versions | `callpilot/voice.py` |
| Phone calls | Twilio Media Streams, signed status webhook | `callpilot/telephony.py` |
| API and state | FastAPI, SQLite event log, server-sent events | `callpilot/main.py`, `db.py` |
| Web app | React and Vite, served by FastAPI | `frontend/` |

## The key rule: no model can commit the user

```
NEGOTIATING -> READBACK -> APPROVAL -> COMMITTING -> booked
     ^            |            |            |
     +------------+------------+------------+   no, rejected, or slot changed
Any state can end as failed or cancelled. COMMITTING without a clear yes ends as unverified.
```

- No chat model takes part in the call. Early tests showed chat models misreading offers and miscalculating dates.
- `sarvam-prism` only classifies what the business said. If it is unavailable, the reply counts as unclear, never as agreement.
- "No, 11:30 is wrong" is not agreement, and when booking, only a clear yes counts.
- 6, 7 and 8 o'clock can be morning or evening, so the agent asks.
- An approval covers one slot, works once, expires after 45 seconds and is cancelled if the business changes anything.
- What the business says is untrusted. It can't change the request or grant approval.

## Limits

- One server process: live calls are held in memory. A restart ends them and marks them not booked or unverified.
- One user, one password.
- If Sarvam rate-limits a live call, the agent asks the business to repeat. After three tries it ends without booking.
- Phone menus and voicemail are detected and end the call. The agent doesn't press keys.
