import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClient, type ChatMessage, type TaskChat } from "../api";

interface Props {
  client: ApiClient;
  activeTaskId: string | null;
  onTaskCreated: (taskId: string) => void;
  notify: (message: string) => void;
}

const KIND_LABEL: Record<string, string> = {
  goal: "You",
  voice: "You (voice)",
  progress: "AI",
  result: "AI result",
  approval_request: "AI needs approval",
  human_takeover: "AI paused",
  error: "AI error",
};

export default function ChatView({ client, activeTaskId, onTaskCreated, notify }: Props) {
  const [chat, setChat] = useState<TaskChat | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const recognitionRef = useRef<SpeechRecognition | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const load = useCallback(async () => {
    if (!activeTaskId) {
      setChat(null);
      return;
    }
    try {
      setChat(await client.getTaskChat(activeTaskId));
    } catch {
      /* keep last good chat visible */
    }
  }, [client, activeTaskId]);

  useEffect(() => {
    void load();
    const timer = window.setInterval(() => void load(), 2500);
    return () => window.clearInterval(timer);
  }, [load]);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chat]);

  useEffect(() => {
    setSpeechSupported(
      typeof window !== "undefined" &&
        Boolean((window as unknown as { SpeechRecognition?: unknown }).SpeechRecognition ||
          (window as unknown as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition),
    );
    return () => {
      recognitionRef.current?.abort?.();
      recognitionRef.current = null;
    };
  }, []);

  function toggleDictation() {
    if (listening) {
      recognitionRef.current?.stop();
      return;
    }
    const Ctor = (window as unknown as {
      SpeechRecognition?: new () => SpeechRecognition;
      webkitSpeechRecognition?: new () => SpeechRecognition;
    }).SpeechRecognition || (window as unknown as {
      webkitSpeechRecognition?: new () => SpeechRecognition;
    }).webkitSpeechRecognition;
    if (!Ctor) {
      notify("Speech recognition is not available in this browser — hold Ctrl+Space in Electron instead.");
      return;
    }
    const recognition = new Ctor();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.onresult = (event: SpeechRecognitionEvent) => {
      let interim = "";
      let finalText = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        interim += result[0].transcript;
        if (result.isFinal) finalText += result[0].transcript;
      }
      if (finalText.trim()) {
        setDraft((prev) => (prev ? `${prev} ${finalText.trim()}` : finalText.trim()));
      } else if (interim.trim()) {
        setDraft(interim);
      }
    };
    recognition.onerror = () => setListening(false);
    recognition.onend = () => setListening(false);
    recognitionRef.current = recognition;
    recognition.start();
    setListening(true);
    notify("Listening… speak your task, then tap the mic again to stop.");
  }

  async function send() {
    const text = draft.trim();
    if (!text || busy) return;
    setBusy(true);
    try {
      const created = await client.createTask(text, localStorage.getItem("autocompute_device") ?? "web");
      onTaskCreated(created.task_id);
      setDraft("");
      notify("Task sent — watch the conversation update live.");
    } catch (e) {
      notify(e instanceof Error ? e.message : "Could not send task");
    } finally {
      setBusy(false);
    }
  }

  const messages: ChatMessage[] = chat?.messages ?? [];

  return (
    <section className="chat" aria-label="Conversation with AI">
      <header className="view-head">
        <h2>Chat</h2>
        <p className="muted small">
          {chat
            ? `Task ${chat.status} · ${chat.control_state}`
            : "Your conversation with the agent"}
        </p>
      </header>

      <div className="chat-scroll" ref={scrollRef} role="log" aria-live="polite" aria-label="Conversation">
        {messages.length === 0 ? (
          <div className="card empty">
            <h3>No conversation yet</h3>
            <p className="muted">
              Type below, dictate with the mic, or hold <kbd>Ctrl+Space</kbd> in the Electron app.
              Your goal, the AI’s progress, approvals and its final reply all appear here.
            </p>
          </div>
        ) : (
          messages.map((message, index) => (
            <div key={`${message.kind}-${index}`} className={message.role === "human" ? "bubble-row human" : "bubble-row ai"}>
              <div className="bubble-meta">{KIND_LABEL[message.kind] ?? message.role}</div>
              <div className={message.role === "human" ? "bubble human" : "bubble ai"}>
                {message.text || "(no text)"}
              </div>
            </div>
          ))
        )}
        {chat?.status === "running" || chat?.status === "queued" ? (
          <p className="muted small" role="status">AI is working…</p>
        ) : null}
      </div>

      <form
        className="chat-form"
        onSubmit={(e) => {
          e.preventDefault();
          void send();
        }}
      >
        <label className="sr-only" htmlFor="chat-input">Message or task for the AI</label>
        <input
          id="chat-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder="Ask anything or speak…"
        />
        <button
          type="button"
          className={listening ? "danger" : "secondary"}
          onClick={toggleDictation}
          aria-pressed={listening}
          title={speechSupported ? "Dictate your task" : "Dictation (Electron Ctrl+Space)"}
        >
          {listening ? "⏹ Listening…" : "🎙 Dictate"}
        </button>
        <button type="submit" disabled={busy || !draft.trim()}>
          {busy ? "Sending…" : "Send task"}
        </button>
      </form>
      <p className="muted small">
        Voice commands you speak become tasks here; say “stop” mid-task to take control.
        In Electron, hold <kbd>Ctrl+Space</kbd> anywhere — partials stream into this same box.
      </p>
    </section>
  );
}
