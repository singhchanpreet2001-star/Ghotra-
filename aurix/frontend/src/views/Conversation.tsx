import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type ChatMessage,
  type ConversationDetail,
  type ConversationSummary,
  type Source,
  type StreamEvent,
  type Tier,
  type TurnResult,
} from "../api";
import { core, textVoice, trackLevel } from "../core";
import { SentenceSplitter } from "../speech";
import { ApprovalCard } from "./ApprovalCard";
import { Core, useCorePhase } from "./Core";

const LANG: Record<string, string> = { nl: "Nederlands", en: "English", pa: "ਪੰਜਾਬੀ" };

/** What the console shows while a turn is running. */
interface Live {
  text: string;
  activity: string[];
}

function describe(e: StreamEvent): string | null {
  if (e.type === "server_tool") {
    if (e.name === "web_search") return `Searching the web: ${String(e.input.query ?? "")}`;
    if (e.name === "web_fetch") return `Reading ${String(e.input.url ?? "a page")}`;
    return `Using ${e.name}`;
  }
  if (e.type === "server_tool_result") {
    return e.error ? `${e.name} failed (${e.error})` : e.name === "web_search" ? `${e.count} results` : null;
  }
  if (e.type === "tool" && e.status === "running") return `Running ${e.name}`;
  if (e.type === "tool" && e.status === "error") return `${e.name} failed`;
  if (e.type === "paused") return "Continuing a long search…";
  return null;
}

function host(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

function Sources({ sources }: { sources: Source[] }) {
  const safe = sources.filter((s) => /^https?:\/\//i.test(s.url));
  if (safe.length === 0) return null;
  const shown = safe.slice(0, 10);
  return (
    <details className="sources" open={safe.some((s) => s.cited)}>
      <summary>
        Sources ({safe.filter((s) => s.cited).length} cited, {safe.length} consulted)
      </summary>
      <ol>
        {shown.map((s) => (
          <li key={s.url} className={s.cited ? "cited" : ""}>
            <a href={s.url} target="_blank" rel="noopener noreferrer">
              {s.title || s.url}
            </a>{" "}
            <span className="muted">{host(s.url)}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}

function pendingUser(text: string): ChatMessage {
  return { id: "pending", role: "user", text, tools: [], model: null, created_at: "" };
}

const SPEAK_KEY = "aurix.speakReplies";

let playing: { audio: HTMLAudioElement; done: () => void } | null = null;
let audioCtx: AudioContext | null = null;

/** Stop a reply that is being read aloud in the browser. */
export function stopPlayback() {
  speaker?.cancel();
  speaker = null;
  playing?.audio.pause();
  playing?.done();
}

/** Play one spoken clip; resolves when it ends or is stopped. */
function playBlob(blob: Blob): Promise<void> {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(blob);
    const audio = new Audio(url);
    audioCtx ??= new AudioContext();
    const src = audioCtx.createMediaElementSource(audio);
    src.connect(audioCtx.destination);
    const untrack = trackLevel(audioCtx, src, "speaking"); // the core swells with AURIX's voice
    const done = () => {
      untrack();
      src.disconnect();
      URL.revokeObjectURL(url);
      core.setLocal(null);
      if (playing?.audio === audio) playing = null;
      resolve();
    };
    playing = { audio, done };
    audio.onended = done;
    audio.play().catch((e) => {
      done();
      reject(e);
    });
  });
}

async function playReply(r: TurnResult) {
  if (!r.reply || !r.language) return;
  stopPlayback();
  try {
    await playBlob(await api.speak(r.reply, r.language));
  } catch {
    core.setLocal(null);
    /* no voice for this language, or voice not ready: the text is on screen */
  }
}

/** Speaks a streamed reply sentence by sentence: the next sentence is synthesised while this one plays. */
class SentenceSpeaker {
  private split = new SentenceSplitter();
  private chain: Promise<void> = Promise.resolve();
  private cancelled = false;
  spoke = false;
  constructor(private language: string) {}
  feed(piece: string) {
    this.split.feed(piece).forEach((s) => this.say(s));
  }
  finish() {
    this.split.flush().forEach((s) => this.say(s));
  }
  cancel() {
    this.cancelled = true;
  }
  private say(sentence: string) {
    this.spoke = true;
    const clip = api.speak(sentence, this.language).catch(() => null); // starts now, in parallel
    this.chain = this.chain.then(async () => {
      const blob = await clip;
      if (blob && !this.cancelled) await playBlob(blob).catch(() => undefined);
    });
  }
}

let speaker: SentenceSpeaker | null = null;
let speakNext = false; // read the coming reply aloud; the speaker starts once the reply's language is known

/** On the home screen the core is large; with the chat open it moves up and gets smaller, but stays in view. */
function useCoreSize(big: boolean): number {
  const calc = () =>
    Math.round(
      big
        ? Math.min(430, Math.max(200, Math.min(window.innerHeight * 0.52, window.innerWidth * 0.3)))
        : Math.min(190, Math.max(110, window.innerHeight * 0.2)),
    );
  const [size, setSize] = useState(calc);
  useEffect(() => {
    const f = () => setSize(calc());
    window.addEventListener("resize", f);
    return () => window.removeEventListener("resize", f);
  }, [big]);
  useEffect(() => setSize(calc()), [big]); // eslint-disable-line react-hooks/exhaustive-deps
  return size;
}

export function Conversation({
  onChange,
  voiceReady,
  openRequest,
}: {
  onChange: () => void;
  voiceReady?: boolean;
  openRequest?: { id: string; n: number } | null;
}) {
  const [list, setList] = useState<ConversationSummary[]>([]);
  const [current, setCurrent] = useState<ConversationDetail | null>(null);
  const [input, setInput] = useState("");
  const [tier, setTier] = useState<Tier | "auto">("auto");
  const [busy, setBusy] = useState(false);
  const [live, setLive] = useState<Live | null>(null);
  const [last, setLast] = useState<TurnResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [recording, setRecording] = useState<"idle" | "recording" | "transcribing">("idle");
  const [speakReplies, setSpeakReplies] = useState(() => localStorage.getItem(SPEAK_KEY) === "1");
  const recorder = useRef<MediaRecorder | null>(null);
  const phase = useCorePhase();
  const [chatOpen, setChatOpen] = useState(false);
  const [showList, setShowList] = useState(false);
  const coreSize = useCoreSize(!chatOpen || !current);
  const endRef = useRef<HTMLDivElement>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const refreshList = useCallback(() => api.conversations().then(setList).catch(() => {}), []);
  const open = useCallback(async (id: string) => {
    setCurrent(await api.conversation(id));
    setLast(null);
    setChatOpen(true);
    setShowList(false);
  }, []);

  useEffect(() => {
    refreshList();
  }, [refreshList]);
  useEffect(() => {
    if (openRequest) open(openRequest.id).catch(() => setError("Dat gesprek bestaat niet meer."));
  }, [openRequest, open]);
  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [current, busy, live]);

  const onEvent = useCallback((e: StreamEvent) => {
    // the core speaks the words as they arrive, and thinks again while a tool runs
    if (e.type === "start" && speakNext) {
      speakNext = false;
      speaker = new SentenceSpeaker(e.language || "nl");
    } else if (e.type === "text") {
      textVoice.feed(e.text);
      speaker?.feed(e.text);
    }
    else if (e.type === "server_tool" || (e.type === "tool" && e.status === "running")) core.setLocal("thinking");
    setLive((l) => {
      const cur = l ?? { text: "", activity: [] };
      if (e.type === "text") return { ...cur, text: cur.text + e.text };
      const line = describe(e);
      if (!line) return cur;
      // Keep text written before a tool call; start what follows on a new paragraph.
      const text = cur.text && !cur.text.endsWith("\n\n") ? cur.text + "\n\n" : cur.text;
      return { text, activity: [...cur.activity, line] };
    });
  }, []);

  async function afterTurn(r: TurnResult) {
    if (core.get().phase === "writing") textVoice.finish();
    else core.setLocal(null);
    if (speaker?.spoke) {
      speaker.finish(); // the rest of the last sentence; the reply was already being read aloud
    } else if (speakReplies) {
      textVoice.stop();
      playReply(r);
    }
    setLast(r);
    await open(r.conversation_id);
    setLast(r);
    setLive(null);
    setBusy(false);
    refreshList();
    onChange();
  }

  async function send(spoken?: string, spokenLanguage?: string) {
    const text = (spoken ?? input).trim();
    if (!text || busy) return;
    stopPlayback();
    // Spoken questions (or "read aloud" on) start talking after the first sentence of the answer.
    speakNext = Boolean(speakReplies && voiceReady);
    core.setLocal("thinking");
    setBusy(true);
    setError(null);
    setInfo(null);
    setInput("");
    setChatOpen(true);
    if (textRef.current) textRef.current.style.height = "";
    setLive({ text: "", activity: [] });
    setCurrent((c) =>
      c
        ? { ...c, messages: [...c.messages, pendingUser(text)] }
        : { id: "", title: text, state: "running", language: null, updated_at: "", approvals: [],
            messages: [pendingUser(text)] },
    );
    try {
      await afterTurn(
        await api.chatStream(
          text,
          onEvent,
          current?.id || undefined,
          tier === "auto" ? undefined : tier,
          spoken ? spokenLanguage : undefined,
        ),
      );
    } catch (e) {
      core.setLocal(null);
      setError((e as Error).message);
      if (!spoken) setInput(text);
      setLive(null);
      setBusy(false);
      if (current?.id) open(current.id);
    }
  }

  async function toggleRecording() {
    if (recording === "recording") {
      recorder.current?.stop();
      return;
    }
    setError(null);
    stopPlayback();
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setError("No microphone access. Allow the microphone for this page in the browser.");
      return;
    }
    const rec = new MediaRecorder(stream);
    const chunks: Blob[] = [];
    audioCtx ??= new AudioContext();
    const mic = audioCtx.createMediaStreamSource(stream);
    const untrack = trackLevel(audioCtx, mic, "awake"); // the core listens, and moves with your voice
    rec.ondataavailable = (e) => chunks.push(e.data);
    rec.onstop = async () => {
      untrack();
      mic.disconnect();
      stream.getTracks().forEach((t) => t.stop());
      core.setLocal("thinking");
      setRecording("transcribing");
      try {
        const t = await api.transcribe(new Blob(chunks, { type: rec.mimeType }));
        setRecording("idle");
        if (t.text) await send(t.text, t.language);
        else {
          core.setLocal(null);
          setInfo("Ik hoorde geen woorden.");
        }
      } catch (e) {
        core.setLocal(null);
        setRecording("idle");
        setError((e as Error).message);
      }
    };
    recorder.current = rec;
    rec.start();
    setRecording("recording");
  }

  function toggleSpeak() {
    const next = !speakReplies;
    setSpeakReplies(next);
    localStorage.setItem(SPEAK_KEY, next ? "1" : "0");
  }

  async function cancel() {
    if (!current) return;
    await afterTurn(await api.cancel(current.id));
  }

  async function upload(files: FileList | null) {
    if (!files || files.length === 0) return;
    setUploading(true);
    setError(null);
    const done: string[] = [];
    try {
      for (const f of Array.from(files)) {
        const d = await api.uploadDocument(f);
        done.push(d.path);
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUploading(false);
      if (fileRef.current) fileRef.current.value = "";
    }
    if (done.length) {
      setInfo(`Uploaded: ${done.join(", ")}`);
      setInput((t) => (t ? t + "\n" : "") + `Read ${done.join(" and ")} and `);
    }
  }

  return (
    <div className={`conversation home-chat${chatOpen && current ? " open" : ""}`}>
      <section className="chat">
        <div className="stage">
          <button
            className="core-zoom"
            onClick={() => current && setChatOpen((o) => !o)}
            title={current ? (chatOpen ? "Gesprek inklappen" : "Gesprek tonen") : "AURIX"}
          >
            <Core size={coreSize} label />
          </button>
          {phase === "speaking" && (
            <button
              className="stop-speaking"
              onClick={() => {
                stopPlayback();
                api.stopSpeaking().catch(() => {});
              }}
              title="AURIX stoppen (of zeg “AURIX” / “stop”)"
            >
              ■ Stop
            </button>
          )}
        </div>
        {!(chatOpen && current) && (
          <p className="home-hint">
            {voiceReady ? "Zeg “AURIX” of typ hieronder" : "Typ hieronder"} · Nederlands, English, ਪੰਜਾਬੀ
          </p>
        )}
        <div className="messages">
          <div className="messages-spacer" />
          {current?.messages.map((m) => (
            <div key={m.id} className={`msg ${m.role}`}>
              {m.tools.length > 0 && (
                <div className="traces">
                  {m.tools.map((t, i) =>
                    t.kind === "call" ? (
                      <span key={i} className={`trace call ${t.server ? "web" : ""}`} title={JSON.stringify(t.input)}>
                        {t.server ? "🌐" : "⚙"} {t.name}
                        {t.server && t.input?.query ? `: ${String(t.input.query).slice(0, 50)}` : ""}
                      </span>
                    ) : (
                      <span key={i} className={`trace result ${t.error ? "err" : ""}`} title={t.output}>
                        {t.error ? "✕" : "✓"} {(t.output ?? "").slice(0, 60)}
                      </span>
                    ),
                  )}
                </div>
              )}
              {m.text && <div className="bubble">{m.text}</div>}
              {m.sources && m.sources.length > 0 && <Sources sources={m.sources} />}
              {m.role === "assistant" && m.model && <div className="msg-meta">{m.model}</div>}
            </div>
          ))}
          {busy && (
            <div className="msg assistant">
              {live && live.activity.length > 0 && (
                <div className="traces">
                  {live.activity.map((a, i) => (
                    <span key={i} className="trace call live">{a}</span>
                  ))}
                </div>
              )}
              {live?.text.trim() ? (
                <div className="bubble streaming">{live.text}</div>
              ) : (
                <div className="bubble thinking"><span /><span /><span /></div>
              )}
            </div>
          )}
          {!busy &&
            current?.approvals.map((a) => (
              <ApprovalCard
                key={a.id}
                a={a}
                onDone={afterTurn}
                onEvent={onEvent}
                onStart={() => { setBusy(true); setLive({ text: "", activity: [] }); }}
                onFail={() => { setBusy(false); setLive(null); }}
              />
            ))}
          {!busy && current?.state === "awaiting_approval" && (
            <button className="ghost small" onClick={cancel}>Cancel this task</button>
          )}
          {last?.notice && <p className="notice">{last.notice}</p>}
          {info && <p className="notice">{info}</p>}
          {error && <p className="error">{error}</p>}
          <div ref={endRef} />
        </div>

        <div className="composer">
          <div className="chat-tools">
            <button
              className="chip"
              onClick={() => { setCurrent(null); setLast(null); setChatOpen(false); setShowList(false); textRef.current?.focus(); }}
              title="Nieuw gesprek"
            >
              ＋ Nieuw
            </button>
            <button className={`chip${showList ? " on" : ""}`} onClick={() => { refreshList(); setShowList((v) => !v); }}>
              ☰ Gesprekken
            </button>
            {current && (
              <button className="chip" onClick={() => setChatOpen((o) => !o)}>
                {chatOpen ? "▾ Inklappen" : "▴ Gesprek tonen"}
              </button>
            )}
            {showList && (
              <div className="thread-pop">
                <ul>
                  {list.length === 0 && <li className="muted">Nog geen gesprekken.</li>}
                  {list.map((c) => (
                    <li key={c.id} className={current?.id === c.id ? "active" : ""} onClick={() => open(c.id)}>
                      <span className="thread-title">{c.title}</span>
                      <span className="thread-meta">
                        {c.state === "awaiting_approval" && <span className="dot warn" title="Wacht op goedkeuring" />}
                        {c.language ? LANG[c.language] : ""}
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
          {last?.route && (
            <div className="route">
              {last.route.tier} · {last.route.model} · {last.route.reason}
              {last.language && <> · {LANG[last.language]}</>}
            </div>
          )}
          <div className="composer-bar">
          <div className="composer-row">
            <input
              ref={fileRef}
              type="file"
              multiple
              hidden
              accept=".pdf,.docx,.xlsx,.txt,.md,.csv,.json,.tsv,.xml,.html,.htm,.yaml,.yml,.log"
              onChange={(e) => upload(e.target.files)}
            />
            <button
              className="ghost attach"
              title="Upload a document (PDF, Word, Excel, text)"
              disabled={uploading || busy}
              onClick={() => fileRef.current?.click()}
            >
              {uploading ? "…" : "📎"}
            </button>
            <textarea
              ref={textRef}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                textVoice.keystroke();
                // grow with the text, up to the CSS max-height
                e.target.style.height = "auto";
                e.target.style.height = `${e.target.scrollHeight}px`;
              }}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  send();
                }
              }}
              placeholder="Vraag het AURIX…"
              title="Enter = versturen, Shift+Enter = nieuwe regel"
              rows={1}
              disabled={busy || current?.state === "awaiting_approval"}
            />
            <button
              className={`ghost attach ${recording === "recording" ? "rec" : ""}`}
              title={voiceReady ? (recording === "recording" ? "Stop and send" : "Speak (click, talk, click again)") : "Voice is not ready (see System)"}
              disabled={!voiceReady || busy || recording === "transcribing"}
              onClick={toggleRecording}
            >
              {recording === "recording" ? "⏹" : recording === "transcribing" ? "…" : "🎤"}
            </button>
            <button
              className={`ghost attach ${speakReplies ? "on" : ""}`}
              title={speakReplies ? "Replies are read aloud (click to stop)" : "Read replies aloud"}
              disabled={!voiceReady}
              onClick={toggleSpeak}
            >
              {speakReplies ? "🔊" : "🔈"}
            </button>
            <select value={tier} onChange={(e) => setTier(e.target.value as Tier | "auto")} title="Model tier">
              <option value="auto">Auto</option>
              <option value="fast">Fast</option>
              <option value="standard">Standard</option>
              <option value="deep">Deep</option>
            </select>
            <button className="primary send" onClick={() => send()} disabled={busy || !input.trim()} title="Versturen (Enter)">
              ➤
            </button>
          </div>
          </div>
        </div>
      </section>
    </div>
  );
}
