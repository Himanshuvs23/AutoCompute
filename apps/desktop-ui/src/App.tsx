import { useCallback, useEffect, useRef, useState } from "react";
import { ApiClient, type ApiKeyStatus, type DeviceInfo, type TaskRecord } from "./api";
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
  const [devices, setDevices] = useState<DeviceInfo[]>([]);
  const [byokStatus, setByokStatus] = useState<ApiKeyStatus | null>(null);
  const [byokProvider, setByokProvider] = useState("openrouter");
  const [byokKey, setByokKey] = useState("");
  const [byokPlanner, setByokPlanner] = useState("");
  const [byokVision, setByokVision] = useState("");
  const [byokMsg, setByokMsg] = useState<string | null>(null);
  const [cursorLabel, setCursorLabel] = useState<string | null>(null);
  const [voiceLive, setVoiceLive] = useState<string | null>(null);
  const pollRef = useRef<number | null>(null);

  const active = tasks.find((t) => t.task_id === activeId) ?? tasks[0] ?? null;

  const refresh = useCallback(async () => {
    if (!client.authenticated) return;
    try {
      const list = await client.listTasks();
      setTasks(list);
      try {
        setDevices(await client.listDevices());
      } catch { /* devices are advisory */ }
      try {
        setByokStatus(await client.getApiKeyStatus());
      } catch { /* byok status is advisory */ }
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

  useEffect(() => {
    const bridge = window.autocompute;
    if (!bridge) return;
    const offCursor = bridge.onCursor((ev) => {
      setCursorLabel(`AI cursor: ${ev.label} (${ev.x}, ${ev.y})`);
    });
    const offVoice = bridge.onVoice((ev) => {
      if (ev.type === "voice_state") {
        setVoiceLive(ev.recording ? "● Listening… hold Ctrl+Space" : null);
      } else if (ev.type === "voice_final" && ev.transcript) {
        setVoiceLive(`Heard: ${ev.transcript}`);
      }
    });
    return () => {
      offCursor();
      offVoice();
    };
  }, []);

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
          {cursorLabel ? <p className="muted small" role="status">{cursorLabel}</p> : null}
          {voiceLive ? <p className="muted small" role="status">{voiceLive}</p> : null}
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
          {cursorLabel ? <p className="muted small" role="status">{cursorLabel}</p> : null}
          {voiceLive ? <p className="muted small" role="status">{voiceLive}</p> : null}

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


          <section className="summary" aria-label="Connected devices">
            <h3>Connected devices (macOS daemon)</h3>
            {devices.length === 0 ? (
              <p className="muted">
                No daemon connected — launch the Electron app (it spawns the local
                daemon) so tasks can drive your actual Chrome/Excel. Browser-only
                sessions run server tools with simulated GUI actions.
              </p>
            ) : (
              <ul>
                {devices.map((d) => (
                  <li key={d.device_id}>
                    <code>{d.device_id}</code>{" "}
                    <span className="muted small">connected{d.connected_at ? ` · since ${new Date(d.connected_at * 1000).toLocaleTimeString()}` : ""}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="muted small">
              Voice: hold <strong>Ctrl+Space</strong> in the Electron app to dictate (Parakeet, local).
              Permissions:{" "}
              {(["screen", "accessibility", "microphone", "speech"] as const).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  className="ghost"
                  onClick={() => window.autocompute?.openPermissionSettings(kind)}
                >
                  {kind}
                </button>
              ))}
            </p>
          </section>

          <section className="summary" aria-label="Bring your own API key">
            <h3>Bring your own AI key (BYOK)</h3>
            <p className="muted small">
              Your key is encrypted in the cloud vault (AES-GCM) and cached on this
              device via the OS keychain when running in Electron. It is never shown
              again — only{" "}
              {byokStatus?.configured ? <code>{byokStatus.key_masked}</code> : "“not configured”"}.
              {byokStatus?.configured
                ? ` Provider: ${byokStatus.provider}; planner: ${byokStatus.planner_model ?? "default"}.`
                : ""}
            </p>
            <form
              className="voice-form"
              onSubmit={(e) => {
                e.preventDefault();
                if (!byokKey.trim()) return;
                const keyValue = byokKey.trim();
                void act(async () => {
                  const status = await client.saveApiKey({
                    provider: byokProvider,
                    api_key: keyValue,
                    planner_model: byokPlanner.trim() || null,
                    vision_model: byokVision.trim() || null,
                  });
                  setByokStatus(status);
                  setByokKey("");
                  // Device-local encrypted cache (Keychain via Electron safeStorage).
                  await window.autocompute?.storeLocalKey(keyValue).catch(() => false);
                  setByokMsg("Key saved to encrypted vault.");
                });
              }}
            >
              <label htmlFor="byok-provider">Provider</label>
              <select
                id="byok-provider"
                aria-label="AI provider"
                value={byokProvider}
                onChange={(e) => setByokProvider(e.target.value)}
              >
                <option value="openrouter">OpenRouter</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="groq">Groq</option>
                <option value="deepseek">DeepSeek</option>
                <option value="ollama">Ollama (local)</option>
              </select>
              <label htmlFor="byok-key">API key</label>
              <input
                id="byok-key"
                aria-label="Your API key"
                type="password"
                autoComplete="off"
                value={byokKey}
                onChange={(e) => setByokKey(e.target.value)}
                placeholder="sk-… / gsk_…"
              />
              <button type="submit" disabled={busy || !byokKey.trim()}>
                Save key
              </button>
            </form>
            <form
              className="voice-form"
              onSubmit={(e) => {
                e.preventDefault();
                void act(async () => {
                  const result = await client.testApiKey();
                  setByokMsg(
                    result.ok
                      ? `Connection OK (${result.status}) — models: ${(result.models_sample ?? []).slice(0, 3).join(", ") || "n/a"}`
                      : `Connection failed (HTTP ${result.status}). Check the key/provider.`,
                  );
                });
              }}
            >
              <label htmlFor="byok-planner">Planner model</label>
              <input
                id="byok-planner"
                aria-label="Planner model"
                value={byokPlanner}
                onChange={(e) => setByokPlanner(e.target.value)}
                placeholder="openai/gpt-4o-mini"
              />
              <label htmlFor="byok-vision">Vision model</label>
              <input
                id="byok-vision"
                aria-label="Vision model"
                value={byokVision}
                onChange={(e) => setByokVision(e.target.value)}
                placeholder="openai/gpt-4o"
              />
              <button type="submit" disabled={busy || !byokStatus?.configured}>
                Test connection
              </button>
              <button
                type="button"
                className="warn"
                disabled={busy || !byokStatus?.configured}
                onClick={() =>
                  void act(async () => {
                    await client.deleteApiKey();
                    setByokStatus(null);
                    setByokMsg("Key removed from vault.");
                  })
                }
              >
                Remove key
              </button>
            </form>
            {byokMsg ? <p role="status" className="muted small">{byokMsg}</p> : null}
          </section>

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
