import { useEffect, useRef, useState } from "react";
import { api } from "./api";

type Info = { business: string; user_name: string; status: string; ice: RTCIceServer[] };

/** What the business sees: one button that starts an audio call with CallPilot. */
export default function Join({ token }: { token: string }) {
  const [info, setInfo] = useState<Info | null>(null), [err, setErr] = useState("");
  const [phase, setPhase] = useState<"idle" | "connecting" | "live" | "ended">("idle");
  const audio = useRef<HTMLAudioElement>(null), pc = useRef<RTCPeerConnection | null>(null), mic = useRef<MediaStream | null>(null);
  const finish = () => { mic.current?.getTracks().forEach((t) => t.stop()); pc.current?.close(); setPhase("ended"); };
  useEffect(() => { api<Info>(`/join/${token}`).then(setInfo, (e) => setErr(e.message)); return () => { mic.current?.getTracks().forEach((t) => t.stop()); pc.current?.close(); }; }, [token]);

  useEffect(() => {
    if (phase !== "live") return;
    // The browser can take a long time to notice a closed connection, so ask.
    const t = setInterval(() => api<Info>(`/join/${token}`).then((i) => { if (i.status !== "live") finish(); }, () => {}), 2000);
    return () => clearInterval(t);
  }, [phase, token]);

  const start = async () => {
    setErr(""); setPhase("connecting");
    try {
      mic.current = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
    } catch { setErr("Allow the microphone in your browser, then try again."); setPhase("idle"); return; }
    try {
      const c = (pc.current = new RTCPeerConnection({ iceServers: info!.ice }));
      c.addTrack(mic.current.getAudioTracks()[0], mic.current);
      c.ontrack = (e) => { audio.current!.srcObject = e.streams[0] ?? new MediaStream([e.track]); audio.current!.play().catch(() => {}); };
      c.onconnectionstatechange = () => {
        if (c.connectionState === "connected") setPhase("live");
        else if (c.connectionState === "failed") { finish(); setErr("The audio connection failed. Try another network."); }
        else if (["closed", "disconnected"].includes(c.connectionState)) finish();
      };
      await c.setLocalDescription(await c.createOffer());
      await new Promise<void>((ok) => {
        if (c.iceGatheringState === "complete") return ok();
        const t = setTimeout(ok, 1500);
        c.onicegatheringstatechange = () => { if (c.iceGatheringState === "complete") { clearTimeout(t); ok(); } };
      });
      await c.setRemoteDescription(await api(`/join/${token}/offer`, "POST", { sdp: c.localDescription!.sdp, type: "offer" }));
    } catch (e) { finish(); setErr(e instanceof Error ? e.message : "The call couldn't start."); }
  };

  if (!info) return <main className="narrow join">{err && <p className="error">{err}</p>}</main>;
  const over = phase === "ended" || (phase === "idle" && info.status !== "waiting");
  return (
    <main className="narrow join">
      <h1>{over ? "This call has ended" : `A call about ${info.user_name}'s appointment`}</h1>
      {!over && <p>You'll speak with CallPilot, an AI assistant acting for {info.user_name}. Your speech is written down so {info.user_name} can read what was agreed. The audio isn't saved.</p>}
      {err && <p className="error" role="alert">{err}</p>}
      {over ? <p>You can close this page.</p>
        : phase === "live" ? <><p className="onair" role="status">Connected. Speak normally, in Tamil, Hindi or English.</p><button className="danger" onClick={finish}>End call</button></>
        : <button className="primary big" disabled={phase === "connecting"} onClick={start}>{phase === "connecting" ? "Connecting…" : "Start talking"}</button>}
      <audio ref={audio} autoPlay />
    </main>
  );
}
