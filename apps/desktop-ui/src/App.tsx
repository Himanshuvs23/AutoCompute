import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClient, type DeviceInfo, type TaskRecord, type UserSettings } from "./api";
import SettingsView from "./components/SettingsView";
import ChatView from "./components/ChatView";
import "./styles.css";

const EXAMPLES = [
  "Open career pages of Example Co at https://example.com/careers and build an Excel sheet of openings",
  "calculate 12 * 8",
  "send email to hr@example.com about the interview",
];

const STATE_LABEL: Record<string, string> = {
  ai_active: "AI is controlling the screen & keyboard",
  human_takeover: "You have control — AI is paused",
  waiting_approval: "AI is waiting for your approval",
  completed: "Completed",
  aborted: "Stopped",
  idle: "Ready",
};

const VOICE_STOP = new Set(["stop", "pause", "take control", "takeover", "cancel"]);

const DEFAULT_SETTINGS: UserSettings = {
  skills: {},
  plugins: {},
  voice: {
    min_hold_ms: 300,
    auto_start_task: true,
    tts_enabled: true,
    stt_backend: "parakeet",
    dictation_paste: true,
  },
  mcp_servers: [],
  advanced: { agent_max_steps: 25, workspace_root: "~/AIWorkspace" },
  safety: {
    block_sensitive_apps: true,
    trash_only_delete: true,
    confirm_financial_operations: true,
    confirm_external_sends: true,
    allow_app_installs: false,
    allow_permanent_delete: false,
    allow_elevated_terminal: false,
    allow_sensitive_app_control: false,
  },
};

export default function App() {
  const [client] = useState(() => new ApiClient());
  const [email, setEmail] = useState("demo@autocompute.local");
  const [password, setPassword] = useState("demo-password-123");
  const [deviceId] = useState(
    () => localStorage.getItem("autocompute_device") ?? `mac-${Math.random().toString(36).slice(2, 8)}`,
  );
  const [authed, setAuthed] = useState(client.authenticated);
  const [view, setView] = useState<"tasks" | "chat" | "settings">("tasks");
  const [goal, setGoal] = useState("");
  const [voiceText, setVoiceText] = useState("stop");
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [devices, setDevices] = useState<DeviceInfo[]>([]);
  const [userSettings, setUserSettings] = useState<UserSettings>(DEFAULT_SETTINGS);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [cursorLabel, setCursorLabel] = useState<string | null>(null);
  const [voiceLive, setVoiceLive] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);
  const tasksRef = useRef<TaskRecord[]>([]);
  const settingsRef = useRef(userSettings);
  const activeIdRef = useRef<string | null>(null);
  const lastAutoStartRef = useRef<{ text: string; at: number }>({ text: "", at: 0 });

  useEffect(() => {
    settingsRef.current = userSettings;
  }, [userSettings]);
  useEffect(() => {
    tasksRef.current = tasks;
  }, [tasks]);
  useEffect(() => {
    activeIdRef.current = activeId;
  }, [activeId]);

  const active = tasks.find((t) => t.task_id === activeId) ?? tasks[0] ?? null;

  const refresh = useCallback(async () => {
    if (!client.authenticated) return;
    try {
      const list = await client.listTasks();
      setTasks(list);
      setActiveId((prev) => prev ?? list[0]?.task_id ?? null);
      try {
        setDevices(await client.listDevices());
      } catch {
        /* advisory */
      }
    } catch {
      /* transient poll failures are non-fatal */
    }
  }, [client]);

  useEffect(() => {
    localStorage.setItem("autocompute_device", deviceId);
    if (!authed) return;
    void refresh();
    void client
      .getSettings()
      .then((payload) => setUserSettings(payload.settings))
      .catch(() => undefined);
    // Adaptive polling: fast only while a task is actually running,
    // slow when idle, paused while the window is hidden/minimized.
    let stopped = false;
    const tick = async () => {
      await refresh();
      if (stopped) return;
      const running = tasksRef.current.some(
        (task) => task.status === "running" || task.status === "queued",
      );
      const delay = document.hidden ? 6000 : running ? 1500 : 5000;
      pollRef.current = window.setTimeout(() => void tick(), delay);
    };
    void tick();
    return () => {
      stopped = true;
      if (pollRef.current) window.clearTimeout(pollRef.current);
    };
  }, [authed, deviceId, refresh, client]);

  const submitGoal = useCallback(
    async (text: string) => {
      const trimmed = text.trim();
      if (!trimmed) return;
      const created = await client.createTask(trimmed, deviceId);
      setActiveId(created.task_id);
      setGoal("");
      setView("tasks");
      await refresh();
    },
    [client, deviceId, refresh],
  );

  // Voice: partials paste live into the task box; finals paste + (optionally)
  // start the task immediately. Works while minimized — IPC events are
  // delivered to the hidden renderer and tasks run server-side.
  useEffect(() => {
    const bridge = window.autocompute;
    if (!bridge) return;
    const offCursor = bridge.onCursor((ev) => {
      setCursorLabel(`AI cursor: ${ev.label} (${ev.x}, ${ev.y})`);
    });
    const offVoice = bridge.onVoice((ev) => {
      const voice = settingsRef.current.voice;
      if (ev.type === "voice_state") {
        setVoiceLive(ev.recording ? "● Listening… (release Ctrl+Space to send)" : "Checking hold…");
        return;
      }
      if (ev.type === "voice_partial" && ev.transcript) {
        if (voice.dictation_paste !== false) setGoal(ev.transcript);
        setVoiceLive(`● ${ev.transcript}`);
        return;
      }
      if (ev.type === "voice_final" && ev.transcript) {
        const text = ev.transcript.trim();
        setVoiceLive(`Heard: ${text}`);
        if (!text) {
          setVoiceLive(null);
          return; // nothing said → ignored
        }
        const lower = text.toLowerCase().replace(/[.!\s]+$/, "");
        if (VOICE_STOP.has(lower)) {
          const taskId = activeIdRef.current;
          if (taskId) {
            void client.voice(taskId, text).then(() => void refresh()).catch(() => undefined);
          }
          setVoiceLive("Taking control…");
          return;
        }
        if (voice.dictation_paste !== false) setGoal(text);
        const now = Date.now();
        const dup =
          lastAutoStartRef.current.text === text && now - lastAutoStartRef.current.at < 5000;
        if (voice.auto_start_task !== false && text.length >= 3 && !dup) {
          lastAutoStartRef.current = { text, at: now };
          void submitGoal(text).catch((e: unknown) =>
            setError(e instanceof Error ? e.message : "Could not start voice task"),
          );
        }
      }
    });
    return () => {
      offCursor();
      offVoice();
    };
  }, [client, refresh, submitGoal]);

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    } finally {
      setBusy(false);
    }
  }

  if (!authed) {
    return (
      <main className="login-shell">
        <section className="login-card" aria-label="Sign in">
          <h1>AutoCompute</h1>
          <p className="muted">Autonomous desktop agent — screen, mouse, keyboard &amp; terminal, with instant human takeover.</p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void act(async () => {
                await client.login(email, password, deviceId);
                setAuthed(true);
              });
            }}
          >
            <label>
              Email
              <input aria-label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </label>
            <label>
              Password
              <input aria-label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </label>
            <button type="submit" disabled={busy}>
              {busy ? "Signing in…" : "Sign in (demo account)"}
            </button>
          </form>
          {error ? <p role="alert" className="error">{error}</p> : null}
          <p className="muted small">Device ID: {deviceId}</p>
        </section>
      </main>
    );
  }

  const state = active?.control_state ?? "idle";

  return (
    <div className="shell">
      <aside className="rail" aria-label="Primary">
        <div className="brand">AutoCompute</div>
        <nav className="rail-nav" aria-label="Main">
          <button
            type="button"
            className={view === "tasks" ? "nav-item active" : "nav-item"}
            aria-current={view === "tasks" ? "page" : undefined}
            onClick={() => setView("tasks")}
          >
            Tasks
          </button>
          <button
            type="button"
            className={view === "chat" ? "nav-item active" : "nav-item"}
            aria-current={view === "chat" ? "page" : undefined}
            onClick={() => setView("chat")}
          >
            Chat
          </button>
          <button
            type="button"
            className={view === "settings" ? "nav-item active" : "nav-item"}
            aria-current={view === "settings" ? "page" : undefined}
            onClick={() => setView("settings")}
          >
            Settings
          </button>
        </nav>

        {view === "tasks" ? (
          <section aria-label="Task history" className="rail-section">
            <h2>History</h2>
            {tasks.length === 0 ? <p className="muted small">No tasks yet.</p> : null}
            <ul className="task-list">
              {tasks.map((t) => (
                <li key={t.task_id}>
                  <button
                    type="button"
                    className={t.task_id === active?.task_id ? "task-item active" : "task-item"}
                    aria-current={t.task_id === active?.task_id ? "true" : undefined}
                    onClick={() => setActiveId(t.task_id)}
                  >
                    <span className="task-goal">{t.goal}</span>
                    <span className="muted small">{t.status} · step {t.step_index}</span>
                  </button>
                </li>
              ))}
            </ul>
          </section>
        ) : (
          <section className="rail-section" aria-label="Daemon status">
            <h2>Daemon</h2>
            <p className="muted small">
              {devices.length > 0
                ? `${devices.length} device(s) connected — see Settings → Daemon.`
                : "No daemon connected. Launch the Electron app to drive real Chrome/Excel."}
            </p>
            <p className="muted small">Hold <kbd>Ctrl+Space</kbd> anywhere to dictate a task.</p>
          </section>
        )}

        <div className="rail-foot">
          <span className="muted small">device {deviceId}</span>
          <button
            type="button"
            className="ghost"
            onClick={() => {
              client.logout();
              setAuthed(false);
            }}
          >
            Sign out
          </button>
        </div>
      </aside>

      <div className="content">
        <header className="topbar">
          <span className={`state-pill state-${state}`} role="status" aria-live="polite">
            {STATE_LABEL[state] ?? state}
          </span>
          {devices.length > 0 ? (
            <span className="muted small">● daemon connected</span>
          ) : (
            <span className="muted small">○ no daemon (server tools only)</span>
          )}
          {cursorLabel ? <span className="muted small" role="status">{cursorLabel}</span> : null}
          {voiceLive ? <span className="voice-live" role="status">{voiceLive}</span> : null}
        </header>

        {notice ? (
          <p className="notice" role="status">
            {notice}
            <button type="button" className="ghost small-btn" onClick={() => setNotice(null)} aria-label="Dismiss notice">×</button>
          </p>
        ) : null}
        {error ? <p role="alert" className="error banner">{error}</p> : null}

        {view === "chat" ? (
          <main className="main">
            <ChatView
              client={client}
              activeTaskId={active?.task_id ?? null}
              onTaskCreated={(taskId) => {
                setActiveId(taskId);
                void refresh();
              }}
              notify={setNotice}
            />
          </main>
        ) : view === "settings" ? (
          <main className="main">
            <SettingsView
              client={client}
              devices={devices}
              onSettingsChange={setUserSettings}
              notify={setNotice}
            />
          </main>
        ) : (
          <main className="main">
            <form
              className="goal-form"
              onSubmit={(e) => {
                e.preventDefault();
                void act(() => submitGoal(goal));
              }}
            >
              <label className="sr-only" htmlFor="goal-input">Task goal</label>
              <input
                id="goal-input"
                value={goal}
                onChange={(e) => setGoal(e.target.value)}
                placeholder="Describe the outcome — or hold Ctrl+Space and speak…"
              />
              <button type="submit" disabled={busy || !goal.trim()}>
                {busy ? "Working…" : "Run task"}
              </button>
            </form>

            <div className="chips" aria-label="Example tasks">
              {EXAMPLES.map((ex) => (
                <button key={ex} type="button" className="chip" onClick={() => setGoal(ex)}>
                  {ex.length > 52 ? `${ex.slice(0, 52)}…` : ex}
                </button>
              ))}
            </div>

            {active ? (
              <section className="card" aria-label="Task controls">
                <div className="button-row">
                  <button type="button" disabled={busy} onClick={() => void act(() => client.resume(active.task_id, true))}>
                    Approve &amp; resume AI
                  </button>
                  <button type="button" className="secondary" disabled={busy} onClick={() => void act(() => client.resume(active.task_id, false))}>
                    Reject
                  </button>
                  <button type="button" className="warn" disabled={busy} onClick={() => void act(() => client.takeover(active.task_id))}>
                    Take control (mouse plane)
                  </button>
                </div>
                <form
                  className="voice-form"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!voiceText.trim()) return;
                    void act(() => client.voice(active.task_id, voiceText.trim()));
                  }}
                >
                  <label htmlFor="voice-input">Simulate voice command</label>
                  <input
                    id="voice-input"
                    aria-label="Voice command transcript"
                    value={voiceText}
                    onChange={(e) => setVoiceText(e.target.value)}
                    placeholder='"stop", "pause", "take control" …'
                  />
                  <button type="submit" className="secondary" disabled={busy}>Send voice</button>
                </form>
                <p className="muted small">
                  Hover the top screen plane, grab the physical mouse, press Esc twice / Cmd+Shift+Space, or say
                  “stop” to instantly freeze AI input — then fix anything manually and resume.
                </p>
              </section>
            ) : (
              <section className="card empty" aria-label="Getting started">
                <h3>No task selected</h3>
                <p className="muted">Type a goal above, pick an example, or hold <kbd>Ctrl+Space</kbd> and speak. Tasks run on the LangGraph engine with Postgres checkpoints.</p>
              </section>
            )}

            {active?.final_summary ? (
              <section className="card" aria-label="Result">
                <h3>Result</h3>
                <p>{active.final_summary}</p>
                {active.error ? <p className="error">{active.error}</p> : null}
              </section>
            ) : null}

            <section className="card" aria-label="Task timeline">
              <h3>Timeline</h3>
              {active && active.events.length > 0 ? (
                <ol className="timeline">
                  {active.events.map((ev, i) => (
                    <li key={i}>
                      <code>{String(ev.stage ?? ev.type ?? "event")}</code>{" "}
                      <span>{String(ev.message ?? ev.transcript ?? "")}</span>
                    </li>
                  ))}
                </ol>
              ) : (
                <p className="muted">Events from the LangGraph run will stream here.</p>
              )}
            </section>
          </main>
        )}
      </div>
    </div>
  );
}
