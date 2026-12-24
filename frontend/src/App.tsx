import { type FormEvent, type ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, type Body, type Ev, fmtDate, fmtTime, fmtWindow, type Lang, LANGS, OUTCOMES, REASONS, type Task, title } from "./api";
import Join from "./Join";

export function go(path: string) {
  history.pushState(null, "", path);
  dispatchEvent(new PopStateEvent("popstate"));
  scrollTo(0, 0);
}
const message = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong. Try again.");
const isoDay = (add = 0) => { const d = new Date(Date.now() + add * 864e5); return new Date(d.getTime() - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); };

const TRIES = [
  "என் டென்டிஸ்ட் அப்பாயின்ட்மென்ட்டை சனிக்கிழமை காலைக்கு மாத்தணும்",
  "कल शाम बाल कटवाने का अपॉइंटमेंट बुक करो",
  "Book a bike service for Saturday, between 11 and 2",
];

export default function App() {
  const [path, setPath] = useState(location.pathname);
  const [session, setSession] = useState<{ signed_in: boolean; phone_ready: boolean } | null>(null);
  const [draft, setDraft] = useState<Partial<Body> | null>(null);
  const [down, setDown] = useState("");
  const load = useCallback(() => { setDown(""); api("/session").then(setSession, (e) => setDown(message(e))); }, []);
  useEffect(() => {
    const nav = () => setPath(location.pathname);
    const out = () => setSession((s) => s && { ...s, signed_in: false });
    addEventListener("popstate", nav);
    addEventListener("signed-out", out);
    if (!location.pathname.startsWith("/join/")) load();
    return () => { removeEventListener("popstate", nav); removeEventListener("signed-out", out); };
  }, [load]);

  if (path.startsWith("/join/")) return <Join token={path.slice(6)} />;
  if (down) return <main className="narrow"><p className="error">{down}</p><button onClick={load}>Try again</button></main>;
  if (!session) return null;
  if (!session.signed_in) return <SignIn onDone={load} />;
  const task = path.match(/^\/task\/(\w+)/)?.[1];
  return (
    <>
      <header>
        <a href="/" className="brand" onClick={(e) => { e.preventDefault(); go("/"); }}>CallPilot</a>
        <button className="link" onClick={() => api("/session", "DELETE").then(load)}>Sign out</button>
      </header>
      {task ? <TaskPage key={task} id={task} phoneReady={session.phone_ready} onAgain={(b) => { setDraft(b); go("/new"); }} />
        : path === "/new" ? <Review draft={draft ?? {}} />
        : <Home onDraft={(d) => { setDraft(d); go("/new"); }} />}
    </>
  );
}

function SignIn({ onDone }: { onDone: () => void }) {
  const [pw, setPw] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr("");
    try { await api("/session", "POST", { password: pw }); onDone(); } catch (x) { setErr(message(x)); } finally { setBusy(false); }
  };
  return (
    <main className="narrow signin">
      <h1>CallPilot</h1>
      <p>It makes your appointment calls in Tamil, Hindi or English. Nothing is booked until you approve it.</p>
      <form onSubmit={submit}>
        <Field label="Password"><input name="password" type="password" autoComplete="current-password" autoFocus required value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
        {err && <p className="error" role="alert">{err}</p>}
        <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </main>
  );
}

function Home({ onDraft }: { onDraft: (d: Partial<Body>) => void }) {
  const [text, setText] = useState(""), [err, setErr] = useState(""), [busy, setBusy] = useState("");
  const [tasks, setTasks] = useState<Task[] | null>(null);
  const lang = useRef<Lang>("en");
  const rec = useRef<MediaRecorder | null>(null);
  const [recording, setRecording] = useState(false);
  useEffect(() => { api<Task[]>("/tasks").then(setTasks, (e) => setErr(message(e))); return () => rec.current?.stream.getTracks().forEach((t) => t.stop()); }, []);

  const understand = async (t: string) => {
    setBusy("Reading your request…"); setErr("");
    try {
      const d = await api("/draft", "POST", { text: t });
      if (d.kind === "unsupported") { setErr("CallPilot can move or book appointments. Try something like “Move my dentist appointment to Saturday morning”."); return; }
      const clean = Object.fromEntries(Object.entries(d).filter(([, v]) => v)) as Partial<Body>;
      onDraft({ ...clean, language: lang.current });
    } catch (e) { setErr(message(e)); } finally { setBusy(""); }
  };
  const record = async () => {
    if (recording) { rec.current?.stop(); return; }
    setErr("");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const r = (rec.current = new MediaRecorder(stream)), parts: Blob[] = [];
      const limit = setTimeout(() => r.state === "recording" && r.stop(), 28000);
      r.ondataavailable = (e) => parts.push(e.data);
      r.onstop = async () => {
        clearTimeout(limit); setRecording(false); stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(parts, { type: r.mimeType });
        if (blob.size < 1500) { setErr("That was too short. Press the button, speak, then press it again."); return; }
        setBusy("Writing down what you said…");
        try {
          const f = new FormData();
          f.append("file", blob, r.mimeType.includes("mp4") ? "request.mp4" : "request.webm");
          const d = await api("/transcribe", "POST", f);
          if (!d.text.trim()) { setErr("No speech was heard. Check your microphone and try again."); setBusy(""); return; }
          if (d.language in LANGS) lang.current = d.language;
          setText(d.text); await understand(d.text);
        } catch (e) { setErr(message(e)); setBusy(""); }
      };
      r.start(); setRecording(true);
    } catch { setErr("CallPilot can't use the microphone. Allow it in your browser, or type your request."); }
  };
  return (
    <main className="home">
      <h1>Which call have you been putting off?</h1>
      <form className="ask" onSubmit={(e) => { e.preventDefault(); if (/[\u0b80-\u0bff]/.test(text)) lang.current = "ta"; else if (/[\u0900-\u097f]/.test(text)) lang.current = "hi"; understand(text); }}>
        <label className="sr" htmlFor="ask">Your request</label>
        <textarea id="ask" rows={3} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} disabled={!!busy || recording}
          placeholder="Move my dentist appointment at City Dental to Saturday, after 10 in the morning" />
        <div className="row">
          <button type="button" className={recording ? "rec on" : "rec"} onClick={record} disabled={!!busy} aria-pressed={recording}>{recording ? "Stop and use this" : "Speak"}</button>
          <button className="primary" disabled={!!busy || recording || text.trim().length < 3}>{busy || "Continue"}</button>
          <button type="button" className="link own" onClick={() => onDraft({})}>Fill in the details yourself</button>
        </div>
        {err && <p className="error" role="alert">{err}</p>}
      </form>
      {tasks?.length === 0 && (
        <section className="tries">
          <h2>Or start from one of these</h2>
          <ul>{TRIES.map((x) => <li key={x}><button className="link" disabled={!!busy || recording} onClick={() => { setText(x); document.getElementById("ask")?.focus(); }}>{x}</button></li>)}</ul>
        </section>
      )}
      {tasks && tasks.length > 0 && (
        <section className="past">
          <h2>Your calls</h2>
          <ul className="calls">
            {tasks.map((t) => (
              <li key={t.id}><a href={`/task/${t.id}`} onClick={(e) => { e.preventDefault(); go(`/task/${t.id}`); }}>
                <span><strong>{title(t.body)}</strong><small>{t.result?.slot ? `${fmtDate(t.result.slot.date)}, ${fmtTime(t.result.slot.time)}` : fmtWindow(t.body)}</small></span>
                <span className={`status ${t.status}`}>{OUTCOMES[t.status]}</span>
              </a></li>
            ))}
          </ul>
        </section>
      )}
    </main>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

function Review({ draft }: { draft: Partial<Body> }) {
  const saved = JSON.parse(localStorage.getItem("callpilot-me") || "{}");
  const [b, setB] = useState<Body>(() => {
    const from = draft.date_from ?? isoDay(1);
    return {
      kind: draft.kind === "book" ? "book" : "reschedule", user_name: draft.user_name ?? saved.user_name ?? "", callback: draft.callback ?? saved.callback ?? "",
      business: draft.business ?? "", phone: draft.phone ?? "", service: draft.service ?? "", language: draft.language ?? "en",
      current_date: draft.current_date ?? null, current_time: draft.current_time ?? null,
      date_from: from, date_to: draft.date_to && draft.date_to >= from ? draft.date_to : from, time_from: draft.time_from ?? "09:00", time_to: draft.time_to ?? "18:00",
    };
  });
  const [err, setErr] = useState(""), [busy, setBusy] = useState(false);
  const set = (k: keyof Body) => (e: { target: { value: string } }) => setB((x) => ({ ...x, [k]: e.target.value || (k.startsWith("current") ? null : "") }));
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setErr(""); setBusy(true);
    try {
      const t = await api<Task>("/tasks", "POST", b.kind === "book" ? { ...b, current_date: null, current_time: null } : b);
      localStorage.setItem("callpilot-me", JSON.stringify({ user_name: b.user_name, callback: b.callback }));
      go(`/task/${t.id}`);
    } catch (x) { setErr(message(x)); setBusy(false); }
  };
  return (
    <main className="narrow">
      <h1>Check the details</h1>
      <p>CallPilot tells them only what's on this page, plus anything you answer during the call.</p>
      <form onSubmit={submit}>
        <fieldset className="choice"><legend>What do you need?</legend>
          {(["reschedule", "book"] as const).map((k) => <label key={k}><input type="radio" name="kind" checked={b.kind === k} onChange={() => setB({ ...b, kind: k })} />{k === "book" ? "Book a new appointment" : "Move an appointment"}</label>)}
        </fieldset>
        <Field label="Business"><input required maxLength={80} value={b.business} onChange={set("business")} /></Field>
        <Field label="What it's for" hint="For example: dental, bike service, haircut"><input required maxLength={60} value={b.service} onChange={set("service")} /></Field>
        <Field label="Their phone number" hint="Leave empty if you'll send them a call link instead"><input type="tel" maxLength={24} value={b.phone} onChange={set("phone")} placeholder="+91" /></Field>
        <fieldset className="choice"><legend>Language to start in</legend>
          {(Object.keys(LANGS) as Lang[]).map((l) => <label key={l}><input type="radio" name="lang" checked={b.language === l} onChange={() => setB({ ...b, language: l })} />{LANGS[l]}</label>)}
        </fieldset>
        {b.kind === "reschedule" && <div className="pair">
          <Field label="Current date" hint="Optional"><input type="date" value={b.current_date ?? ""} onChange={set("current_date")} /></Field>
          <Field label="Current time" hint="Optional"><input type="time" value={b.current_time ?? ""} onChange={set("current_time")} /></Field>
        </div>}
        <div className="pair">
          <Field label="Earliest day"><input type="date" required min={isoDay()} value={b.date_from} onChange={(e) => setB({ ...b, date_from: e.target.value, date_to: b.date_to < e.target.value ? e.target.value : b.date_to })} /></Field>
          <Field label="Latest day"><input type="date" required min={b.date_from} value={b.date_to} onChange={set("date_to")} /></Field>
          <Field label="Not before"><input type="time" required value={b.time_from} onChange={set("time_from")} /></Field>
          <Field label="Not after"><input type="time" required value={b.time_to} onChange={set("time_to")} /></Field>
        </div>
        <div className="pair">
          <Field label="Your name"><input required maxLength={60} autoComplete="name" value={b.user_name} onChange={set("user_name")} /></Field>
          <Field label="Your contact number" hint="Shared only if they ask"><input type="tel" maxLength={24} autoComplete="tel" value={b.callback} onChange={set("callback")} /></Field>
        </div>
        {err && <p className="error" role="alert">{err}</p>}
        <button className="primary" disabled={busy}>{busy ? "Saving…" : "Save"}</button>
      </form>
    </main>
  );
}

function TaskPage({ id, phoneReady, onAgain }: { id: string; phoneReady: boolean; onAgain: (b: Body) => void }) {
  const [t, setT] = useState<Task | null>(null), [ev, setEv] = useState<Ev[]>([]), [err, setErr] = useState("");
  const [busy, setBusy] = useState(false), [consent, setConsent] = useState(false), [live, setLive] = useState(true), [copied, setCopied] = useState(false);
  const [now, setNow] = useState(Date.now() / 1000);
  const [reply, setReply] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const load = useCallback(() => api<Task>(`/tasks/${id}`).then(setT, (e) => setErr(message(e))), [id]);
  useEffect(() => {
    load();
    const es = new EventSource(`/api/tasks/${id}/events`);
    es.onopen = () => { setLive(true); load(); };
    es.onerror = () => setLive(false);
    es.onmessage = (m) => {
      const e: Ev = JSON.parse(m.data);
      setEv((x) => (x.some((y) => y.id === e.id) ? x : [...x, e]));
      if (["call", "ended", "state"].includes(e.type)) load();
      if (e.type === "proposal" && Date.now() / 1000 < e.data.expires && document.hidden && "Notification" in window && Notification.permission === "granted")
        new Notification("Approve this slot?", { body: `${fmtDate(e.data.date, true)}, ${fmtTime(e.data.time)}`, requireInteraction: true });
    };
    const c = setInterval(() => setNow(Date.now() / 1000), 500);
    return () => { es.close(); clearInterval(c); };
  }, [id, load]);

  const calling = t?.status === "calling";
  const mine = ev.filter((e) => e.call_id === t?.call?.id);
  const last = (f: (e: Ev) => boolean) => mine.findLast(f);
  const prop = last((e) => e.type === "proposal");
  const open = calling && prop && now < prop.data.expires && !mine.some((e) => e.id > prop.id && ["decision", "approval_void", "ended"].includes(e.type)) ? prop : null;
  const q = last((e) => e.type === "question");
  const asking = calling && q && !mine.some((e) => e.id > q.id && ["answered", "question_expired", "ended", "decision"].includes(e.type)) ? q : null;
  const english = new Map(mine.filter((e) => e.type === "translation").map((e) => [e.data.of, e.data.text]));
  const lines = mine.filter((e) => ["agent", "business", "decision", "approval_void", "warning"].includes(e.type));
  useEffect(() => { document.title = open ? "Approve a slot? CallPilot" : "CallPilot"; return () => { document.title = "CallPilot"; }; }, [open]);
  const needsYou = open?.id ?? asking?.id;
  useEffect(() => {
    // A decision has a deadline, so bring it into view and hold the page still. Otherwise follow the call.
    if (needsYou) document.querySelector(".board, .question")?.scrollIntoView({ block: "start" });
    else if (calling) end.current?.scrollIntoView({ block: "nearest" });
  }, [lines.length, calling, needsYou]);

  const act = async (f: () => Promise<unknown>) => { setBusy(true); setErr(""); try { await f(); await load(); } catch (e) { setErr(message(e)); } finally { setBusy(false); } };
  const call = (channel: "phone" | "browser") => act(() => {
    if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
    return api(`/tasks/${id}/call`, "POST", { channel, consent });
  });
  if (!t) return <main className="narrow">{err ? <p className="error" role="alert">{err}</p> : null}</main>;
  const link = t.call?.token ? `${location.origin}/join/${t.call.token}` : "";
  const state = last((e) => e.type === "state")?.data.state;
  const doing = t.call?.status === "dialing" ? "Ringing…" : t.call?.status === "waiting" ? "Waiting for them to open the link"
    : open ? "They're holding. Your turn" : ({ negotiating: "Finding a time", checking: "Checking the time back with them", confirming: "Asking them to book it" } as Record<string, string>)[state] ?? "Connecting…";
  const heard = open && last((e) => e.type === "business" && e.id < open.id && /\d/.test(e.data.text + (english.get(e.id) ?? "")));

  return (
    <main className="task">
      <div aria-live="assertive">
        {open && (
          <section className="board" aria-label="Slot to approve">
            <div className="slot"><span>{fmtDate(open.data.date, true)}</span><b>{fmtTime(open.data.time)}</b></div>
            {open.data.outside && <p className="outside">This is outside the times you asked for.</p>}
            {heard && <p>They said: {english.get(heard.id) ?? heard.data.text}</p>}
            <div className="row">
              <button className="approve" disabled={busy} onClick={() => act(() => api(`/tasks/${id}/decision`, "POST", { proposal_id: open.data.id, approve: true }))}>Approve</button>
              <button className="reject" disabled={busy} onClick={() => act(() => api(`/tasks/${id}/decision`, "POST", { proposal_id: open.data.id, approve: false }))}>Ask for another time</button>
              <span className="count">{Math.max(0, Math.floor(open.data.expires - now))} seconds left</span>
            </div>
            <div className="left" aria-hidden="true"><i style={{ width: `${Math.max(0, Math.min(100, ((open.data.expires - now) / (open.data.expires - open.ts)) * 100))}%` }} /></div>
          </section>
        )}
        {asking && (
          <form className="question" onSubmit={(e) => { e.preventDefault(); act(() => api(`/tasks/${id}/answer`, "POST", { text: reply })).then(() => setReply("")); }}>
            <Field label={`They're asking: ${english.get(asking.id) ?? asking.data.text}`} hint="CallPilot will read your answer out exactly as you type it">
              <input name="answer" autoComplete="off" autoFocus required maxLength={200} value={reply} onChange={(e) => setReply(e.target.value)} />
            </Field>
            <button className="primary" disabled={busy}>Send answer</button>
          </form>
        )}
      </div>

      <div className={lines.length ? "sides talking" : "sides"}>
      <div className="control">
      <h1>{title(t.body)}</h1>
      <p className="want">You asked for {fmtWindow(t.body)}</p>
      {err && <p className="error" role="alert">{err}</p>}
      {calling && !live && <p className="error" role="status">Connection lost. Reconnecting…</p>}

      {t.result && !calling && (
        <section className={`result ${t.result.outcome}`}>
          <h2>{OUTCOMES[t.result.outcome]}{t.result.slot && `: ${fmtDate(t.result.slot.date, true)}, ${fmtTime(t.result.slot.time)}`}</h2>
          <p>{t.result.outcome === "unverified" ? REASONS.not_acknowledged : REASONS[t.result.reason] ?? t.result.reason}</p>
        </section>
      )}

      {calling ? (
        <div className="now"><p role="status">{doing}</p><button className="danger" disabled={busy} onClick={() => act(() => api(`/tasks/${id}/stop`, "POST"))}>End call</button></div>
      ) : t.status !== "booked" && (
        <section className="start">
          <div>
            <label className="check"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />I'm a customer of this business and want CallPilot to call them for me</label>
            <button className="primary" disabled={busy || !phoneReady || !t.body.phone || !consent} onClick={() => call("phone")}>Call {t.body.phone || "them"}</button>
            {!phoneReady ? <small>Phone calls need a Twilio account. The README explains how to connect one.</small> : !t.body.phone && <small>Add their phone number to call them.</small>}
          </div>
          <div>
            <p>Or send them a private link. They talk to CallPilot in their browser, with no app to install.</p>
            <button disabled={busy} onClick={() => call("browser")}>Create call link</button>
          </div>
        </section>
      )}
      {calling && link && t.call?.status === "waiting" && (
        <div className="share">
          <Field label="Send this link to the business" hint="It works once and expires in 30 minutes. Keep this page open so you can approve the time."><input readOnly value={link} onFocus={(e) => e.target.select()} /></Field>
          <div className="row">
            <button onClick={() => navigator.clipboard.writeText(link).then(() => { setCopied(true); setTimeout(() => setCopied(false), 2000); }, () => setErr("Couldn't copy. Select the link and copy it."))}>{copied ? "Copied" : "Copy link"}</button>
            <a className="button" target="_blank" rel="noreferrer" href={`https://wa.me/${t.body.phone.replace(/\D/g, "")}?text=${encodeURIComponent(`Hello, this is ${t.body.user_name}. Please open this link to arrange my ${t.body.service} appointment with my assistant: ${link}`)}`}>Send on WhatsApp</a>
          </div>
        </div>
      )}

      {!calling && <div className="row foot">
        <button className="link" onClick={() => onAgain(t.body)}>Edit as a new call</button>
        <button className="link del" onClick={() => confirm("Delete this call and its transcript?") && act(async () => { await api(`/tasks/${id}`, "DELETE"); go("/"); })}>Delete</button>
      </div>}
      </div>

      {lines.length > 0 && (
        <section>
          <h2 className="sr">The call</h2>
          <ol className="talk">
            {lines.map((e) => e.type === "agent" || e.type === "business" ? (
              <li key={e.id} className={e.type}><strong>{e.type === "agent" ? "CallPilot" : t.body.business}</strong><p>{e.data.text}</p>{(e.data.en ?? english.get(e.id)) && <p className="en">{e.data.en ?? english.get(e.id)}</p>}</li>
            ) : (
              <li key={e.id} className="note">{e.type === "decision" ? (e.data.approved ? "You approved this slot" : "You asked for another time") : e.type === "warning" ? e.data.message : `${e.data.reason}, so the earlier offer no longer counts`}</li>
            ))}
          </ol>
          <div ref={end} />
        </section>
      )}
      </div>
    </main>
  );
}
