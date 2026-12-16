import React, { useCallback, useEffect, useRef, useState } from "react";
import { ApiClient, type TaskRecord } from "./api";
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

export default function App() {
  const [client] = useState(() => new ApiClient());
  const [email, setEmail] = useState("demo@autocompute.local");
  const [password, setPassword] = useState("demo-password-123");
  const [deviceId] = useState(
    () => localStorage.getItem("autocompute_device") ?? `mac-${Math.random().toString(36).slice(2, 8)}`,
  );
  const [authed, setAuthed] = useState(client.authenticated);
  const [goal, setGoal] = useState("");
  const [voiceText, setVoiceText] = useState("stop");
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const pollRef = useRef<number | null>(null);

  const active = tasks.find((t) => t.task_id === activeId) ?? tasks[0] ?? null;

  const refresh = useCallback(async () => {
    if (!client.authenticated) return;
    try {
      const list = await client.listTasks();
      setTasks(list);
      setActiveId((prev) => prev ?? list[0]?.task_id ?? null);
    } catch {
      /* transient poll failures are non-fatal; surfaced on next action */
    }
  }, [client]);

  useEffect(() => {
    localStorage.setItem("autocompute_device", deviceId);
    if (authed) {
      void refresh();
      pollRef.current = window.setInterval(() => void refresh(), 1500);
      return () => {
        if (pollRef.current) window.clearInterval(pollRef.current);
      };
    }
  }, [authed, deviceId, refresh]);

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
          <h1>
            AutoCompute <span aria-hidden="true">◆</span>
          </h1>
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
    <div className="app">
      <header className="topbar">
        <strong>AutoCompute</strong>
        <span className={`state-pill state-${state}`} role="status" aria-live="polite">
          {STATE_LABEL[state] ?? state}
        </span>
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
      </header>

      <div className="layout">
        <aside className="sidebar" aria-label="Tasks">
          <h2>Tasks</h2>
          {tasks.length === 0 ? <p className="muted">No tasks yet.</p> : null}
          <ul className="task-list">
            {tasks.map((t) => (
              <li key={t.task_id}>
                <button
                  type="button"
                  className={t.task_id === active?.task_id ? "task-item active" : "task-item"}
                  onClick={() => setActiveId(t.task_id)}
                >
                  <span className="task-goal">{t.goal}</span>
                  <span className="muted small">{t.status} · step {t.step_index}</span>
                </button>
              </li>
            ))}
          </ul>
        </aside>

        <main className="main">
          <form
            className="goal-form"
            onSubmit={(e) => {
              e.preventDefault();
              const g = goal.trim();
              if (!g) return;
              void act(async () => {
                const created = await client.createTask(g, deviceId);
                setActiveId(created.task_id);
                setGoal("");
              });
            }}
          >
            <label className="sr-only" htmlFor="goal-input">Task goal</label>
            <input
              id="goal-input"
              value={goal}
              onChange={(e) => setGoal(e.target.value)}
              placeholder="e.g. Open career pages of Example Co and put the openings into an Excel sheet"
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

          {error ? <p role="alert" className="error">{error}</p> : null}

          {active ? (
            <section className="controls" aria-label="Task controls">
              <div className="control-row">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void act(() => client.resume(active.task_id, true))}
                >
                  Approve &amp; resume AI
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void act(() => client.resume(active.task_id, false))}
                >
                  Reject
                </button>
                <button
                  type="button"
                  className="warn"
                  disabled={busy}
                  onClick={() => void act(() => client.takeover(active.task_id))}
                >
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
                <button type="submit" disabled={busy}>
                  Send voice
                </button>
              </form>
              <p className="muted small">
                Hover the top screen plane, grab the physical mouse, press Esc twice / Cmd+Shift+Space, or say
                “stop” to instantly freeze AI input — then fix anything manually and resume.
              </p>
            </section>
          ) : null}

          {active?.final_summary ? (
            <section className="summary" aria-label="Result">
              <h3>Result</h3>
              <p>{active.final_summary}</p>
              {active.error ? <p className="error">{active.error}</p> : null}
            </section>
          ) : null}

          <section className="timeline" aria-label="Task timeline">
            <h3>Timeline</h3>
            {active && active.events.length > 0 ? (
              <ol>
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
      </div>
    </div>
  );
}

// Keep JSX runtime import explicit for older TS setups.
void React;
