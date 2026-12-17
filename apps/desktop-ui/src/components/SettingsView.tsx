import { useCallback, useEffect, useState } from "react";
import {
  ApiClient,
  type ApiKeyStatus,
  type DeviceInfo,
  type McpServerDraft,
  type MemoryEntry,
  type ProviderPreset,
  type SettingsPayload,
  type UserSettings,
} from "../api";

type SettingsTab = "models" | "mcp" | "skills" | "plugins" | "memory" | "voice" | "safety" | "daemon" | "advanced";

const TABS: Array<{ id: SettingsTab; label: string }> = [
  { id: "models", label: "Models & BYOK keys" },
  { id: "mcp", label: "MCP servers" },
  { id: "skills", label: "Skills" },
  { id: "plugins", label: "Plugins" },
  { id: "memory", label: "Memory & habits" },
  { id: "voice", label: "Voice" },
  { id: "safety", label: "Safety" },
  { id: "daemon", label: "Daemon & permissions" },
  { id: "advanced", label: "Advanced" },
];

interface Props {
  client: ApiClient;
  devices: DeviceInfo[];
  onSettingsChange: (settings: UserSettings) => void;
  notify: (message: string) => void;
}

export default function SettingsView({ client, devices, onSettingsChange, notify }: Props) {
  const [tab, setTab] = useState<SettingsTab>("models");
  const [payload, setPayload] = useState<SettingsPayload | null>(null);
  const [providers, setProviders] = useState<ProviderPreset[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // BYOK state
  const [byokStatus, setByokStatus] = useState<ApiKeyStatus | null>(null);
  const [providerId, setProviderId] = useState("openrouter");
  const [apiKey, setApiKey] = useState("");
  const [customBaseUrl, setCustomBaseUrl] = useState("");
  const [plannerModel, setPlannerModel] = useState("");
  const [visionModel, setVisionModel] = useState("");
  const [byokMsg, setByokMsg] = useState<string | null>(null);

  // MCP draft state
  const [mcpServers, setMcpServers] = useState<McpServerDraft[]>([]);
  const [mcpName, setMcpName] = useState("");
  const [mcpTransport, setMcpTransport] = useState("http");
  const [mcpEndpoint, setMcpEndpoint] = useState("");
  const [mcpMsg, setMcpMsg] = useState<string | null>(null);

  const selectedProvider = providers.find((p) => p.id === providerId) ?? null;

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [settingsPayload, providerList, keyStatus] = await Promise.all([
        client.getSettings(),
        client.listProviders(),
        client.getApiKeyStatus().catch(() => null),
      ]);
      setPayload(settingsPayload);
      setProviders(providerList);
      setByokStatus(keyStatus);
      setMcpServers(settingsPayload.settings.mcp_servers ?? []);
      onSettingsChange(settingsPayload.settings);
      if (keyStatus?.provider) setProviderId(keyStatus.provider);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load settings");
    } finally {
      setLoading(false);
    }
  }, [client, onSettingsChange]);

  useEffect(() => {
    void load();
  }, [load]);

  async function saveSettings(patch: Partial<UserSettings>, message: string) {
    try {
      const updated = await client.updateSettings(patch);
      setPayload(updated);
      onSettingsChange(updated.settings);
      notify(message);
    } catch (e) {
      notify(e instanceof Error ? e.message : "Save failed");
    }
  }

  function pickProvider(preset: ProviderPreset) {
    setProviderId(preset.id);
    setPlannerModel(preset.default_planner);
    setVisionModel(preset.default_vision);
    if (preset.requires_custom_base_url) setCustomBaseUrl(preset.base_url);
    else setCustomBaseUrl("");
  }

  if (loading) {
    return (
      <section aria-label="Settings">
        <h2>Settings</h2>
        <p role="status" className="muted">Loading settings…</p>
      </section>
    );
  }
  if (error || !payload) {
    return (
      <section aria-label="Settings">
        <h2>Settings</h2>
        <p role="alert" className="error">{error ?? "Settings unavailable"}</p>
        <button type="button" onClick={() => void load()}>Retry</button>
      </section>
    );
  }

  const settings = payload.settings;

  return (
    <section aria-label="Settings" className="settings">
      <header className="view-head">
        <h2>Settings</h2>
        <p className="muted small">Model keys stay encrypted (AES-GCM vault + device Keychain cache). MCP commands never execute on the server.</p>
      </header>

      <div className="tabs" role="tablist" aria-label="Settings sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            role="tab"
            aria-selected={tab === t.id}
            className={tab === t.id ? "tab active" : "tab"}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {tab === "models" && (
        <div className="card" role="tabpanel" aria-label="Models and BYOK keys">
          <h3>Bring your own AI key</h3>
          <p className="muted small">
            {byokStatus?.configured
              ? <>Configured: <code>{byokStatus.key_masked}</code> via {byokStatus.provider} · planner {byokStatus.planner_model ?? "default"}</>
              : "No key configured — tasks use the server key (if set) or built-in heuristics."}
          </p>
          <div className="provider-grid" role="radiogroup" aria-label="AI provider">
            {providers.map((p) => (
              <button
                key={p.id}
                type="button"
                role="radio"
                aria-checked={providerId === p.id}
                className={providerId === p.id ? "provider-card selected" : "provider-card"}
                onClick={() => pickProvider(p)}
              >
                <span className="provider-label">{p.label}</span>
                <span className="muted small">{p.local ? "runs on your machine" : p.base_url.replace("https://", "")}</span>
              </button>
            ))}
          </div>

          <form
            className="form-grid"
            onSubmit={(e) => {
              e.preventDefault();
              if (!apiKey.trim()) return;
              const keyValue = apiKey.trim();
              void (async () => {
                try {
                  const status = await client.saveApiKey({
                    provider: providerId,
                    api_key: keyValue,
                    planner_model: plannerModel.trim() || null,
                    vision_model: visionModel.trim() || null,
                    base_url: customBaseUrl.trim() || null,
                  });
                  setByokStatus(status);
                  setApiKey("");
                  await window.autocompute?.storeLocalKey(keyValue).catch(() => false);
                  setByokMsg("Key saved to the encrypted vault (and this device's Keychain cache).");
                } catch (err) {
                  setByokMsg(err instanceof Error ? err.message : "Save failed");
                }
              })();
            }}
          >
            <label>
              API key
              <input
                aria-label="Your API key"
                type="password"
                autoComplete="off"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder={selectedProvider?.key_hint || "paste your key"}
              />
            </label>
            {(selectedProvider?.requires_custom_base_url || selectedProvider?.local) && (
              <label>
                Base URL
                <input
                  aria-label="Custom base URL"
                  value={customBaseUrl}
                  onChange={(e) => setCustomBaseUrl(e.target.value)}
                  placeholder={selectedProvider?.base_url}
                />
              </label>
            )}
            <label>
              Planner model
              <input
                aria-label="Planner model"
                value={plannerModel}
                onChange={(e) => setPlannerModel(e.target.value)}
                placeholder={selectedProvider?.default_planner}
              />
            </label>
            <label>
              Vision model
              <input
                aria-label="Vision model"
                value={visionModel}
                onChange={(e) => setVisionModel(e.target.value)}
                placeholder={selectedProvider?.default_vision}
              />
            </label>
            <div className="button-row">
              <button type="submit" disabled={!apiKey.trim()}>Save key</button>
              <button
                type="button"
                className="secondary"
                disabled={!byokStatus?.configured}
                onClick={() =>
                  void (async () => {
                    try {
                      const r = await client.testApiKey();
                      setByokMsg(r.ok ? `Connection OK (HTTP ${r.status}) — ${(r.models_sample ?? []).slice(0, 3).join(", ")}` : `Connection failed (HTTP ${r.status}).`);
                    } catch (err) {
                      setByokMsg(err instanceof Error ? err.message : "Test failed");
                    }
                  })()
                }
              >
                Test connection
              </button>
              <button
                type="button"
                className="danger"
                disabled={!byokStatus?.configured}
                onClick={() =>
                  void (async () => {
                    await client.deleteApiKey();
                    setByokStatus(null);
                    setByokMsg("Key removed from the vault.");
                  })()
                }
              >
                Remove key
              </button>
            </div>
          </form>
          {byokMsg ? <p role="status" className="muted small">{byokMsg}</p> : null}
          {selectedProvider?.docs_url ? (
            <p className="muted small">
              Get a key: <a href={selectedProvider.docs_url} target="_blank" rel="noreferrer">{selectedProvider.label} console</a>
            </p>
          ) : null}
        </div>
      )}

      {tab === "mcp" && (
        <div className="card" role="tabpanel" aria-label="MCP servers">
          <h3>MCP servers</h3>
          <p className="muted small">
            Model Context Protocol endpoints this agent may use. HTTP servers are probed safely;
            stdio commands are resolved on the daemon (never executed by the cloud).
          </p>
          {mcpServers.length === 0 ? <p className="muted">No MCP servers configured yet.</p> : null}
          <ul className="setting-list">
            {mcpServers.map((server, i) => (
              <li key={`${server.name}-${i}`} className="setting-row">
                <label>
                  <input
                    type="checkbox"
                    aria-label={`Enable ${server.name}`}
                    checked={server.enabled}
                    onChange={(e) => {
                      const next = [...mcpServers];
                      next[i] = { ...server, enabled: e.target.checked };
                      setMcpServers(next);
                    }}
                  />{" "}
                  <strong>{server.name}</strong>
                </label>
                <span className="muted small">{server.transport} · {server.transport === "stdio" ? server.command : server.url}</span>
                <span className="row-actions">
                  <button
                    type="button"
                    className="secondary"
                    onClick={() =>
                      void (async () => {
                        try {
                          const r = await client.testMcp(server);
                          setMcpMsg(r.ok ? `${server.name}: reachable (${r.status ?? "found"})` : `${server.name}: ${r.error ?? "unreachable"}`);
                        } catch (err) {
                          setMcpMsg(err instanceof Error ? err.message : "Test failed");
                        }
                      })()
                    }
                  >
                    Test
                  </button>
                  <button
                    type="button"
                    className="danger"
                    onClick={() => setMcpServers(mcpServers.filter((_, j) => j !== i))}
                  >
                    Remove
                  </button>
                </span>
              </li>
            ))}
          </ul>
          <form
            className="form-grid"
            onSubmit={(e) => {
              e.preventDefault();
              if (!mcpName.trim() || !mcpEndpoint.trim()) return;
              setMcpServers([
                ...mcpServers,
                {
                  name: mcpName.trim(),
                  transport: mcpTransport,
                  command: mcpTransport === "stdio" ? mcpEndpoint.trim() : null,
                  url: mcpTransport === "stdio" ? null : mcpEndpoint.trim(),
                  enabled: true,
                },
              ]);
              setMcpName("");
              setMcpEndpoint("");
            }}
          >
            <label>
              Name<input aria-label="MCP server name" value={mcpName} onChange={(e) => setMcpName(e.target.value)} placeholder="filesystem" />
            </label>
            <label>
              Transport
              <select aria-label="MCP transport" value={mcpTransport} onChange={(e) => setMcpTransport(e.target.value)}>
                <option value="http">HTTP</option>
                <option value="sse">SSE</option>
                <option value="stdio">stdio (daemon-local)</option>
              </select>
            </label>
            <label>
              {mcpTransport === "stdio" ? "Command" : "URL"}
              <input
                aria-label="MCP endpoint"
                value={mcpEndpoint}
                onChange={(e) => setMcpEndpoint(e.target.value)}
                placeholder={mcpTransport === "stdio" ? "npx -y @modelcontextprotocol/server-filesystem /path" : "https://localhost:8080/mcp"}
              />
            </label>
            <button type="submit" disabled={!mcpName.trim() || !mcpEndpoint.trim()}>Add server</button>
          </form>
          <div className="button-row">
            <button
              type="button"
              onClick={() => void saveSettings({ mcp_servers: mcpServers }, "MCP servers saved.")}
            >
              Save MCP servers
            </button>
          </div>
          {mcpMsg ? <p role="status" className="muted small">{mcpMsg}</p> : null}
        </div>
      )}

      {tab === "skills" && (
        <div className="card" role="tabpanel" aria-label="Skills">
          <h3>Skills</h3>
          <p className="muted small">Disabled skills are removed from the agent's plan (e.g. turning off Excel builder skips spreadsheet milestones).</p>
          <ul className="setting-list">
            {payload.skill_catalog.map((skill) => (
              <li key={skill.id} className="setting-row">
                <label>
                  <input
                    type="checkbox"
                    aria-label={`Enable skill ${skill.label}`}
                    checked={settings.skills[skill.id] !== false}
                    onChange={(e) =>
                      void saveSettings(
                        { skills: { ...settings.skills, [skill.id]: e.target.checked } },
                        `Skill ${skill.label} ${e.target.checked ? "enabled" : "disabled"}.`,
                      )
                    }
                  />{" "}
                  <strong>{skill.label}</strong>
                </label>
                <span className="muted small">{skill.description}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "plugins" && (
        <div className="card" role="tabpanel" aria-label="Plugins">
          <h3>Plugins</h3>
          <p className="muted small">Built-in plugin capabilities and the permissions they run with.</p>
          <ul className="setting-list">
            {payload.plugin_catalog.map((plugin) => (
              <li key={plugin.id} className="setting-row">
                <label>
                  <input
                    type="checkbox"
                    aria-label={`Enable plugin ${plugin.label}`}
                    checked={settings.plugins[plugin.id] !== false}
                    onChange={(e) =>
                      void saveSettings(
                        { plugins: { ...settings.plugins, [plugin.id]: e.target.checked } },
                        `Plugin ${plugin.label} ${e.target.checked ? "enabled" : "disabled"}.`,
                      )
                    }
                  />{" "}
                  <strong>{plugin.label}</strong>
                </label>
                <span className="muted small">
                  {plugin.version} · permissions: {plugin.permissions.join(", ")}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {tab === "memory" && <MemoryTab client={client} notify={notify} />}

      {tab === "voice" && (
        <div className="card" role="tabpanel" aria-label="Voice settings">
          <h3>Voice</h3>
          <p className="muted small">
            Hold <kbd>Ctrl + Space</kbd> anywhere (even with the app minimized) to dictate.
            Taps shorter than the ignore window are discarded; on release the text pastes into
            the task box and — if enabled — starts the task immediately.
          </p>
          <VoiceSettingsForm settings={settings} onSave={(patch) => void saveSettings(patch, "Voice settings saved.")} />
        </div>
      )}

      {tab === "safety" && (
        <SafetyTab settings={settings} onSave={(patch) => void saveSettings(patch, "Safety settings saved.")} />
      )}

      {tab === "daemon" && (
        <div className="card" role="tabpanel" aria-label="Daemon and permissions">
          <h3>Daemon &amp; permissions</h3>
          {devices.length === 0 ? (
            <p className="muted">
              No local daemon connected. Launch the Electron app — it spawns the macOS daemon
              that drives your real Chrome/Excel with the visible agent cursor.
            </p>
          ) : (
            <ul className="setting-list">
              {devices.map((d) => (
                <li key={d.device_id} className="setting-row">
                  <code>{d.device_id}</code>
                  <span className="muted small">
                    connected{d.connected_at ? ` · since ${new Date(d.connected_at * 1000).toLocaleTimeString()}` : ""}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <p className="muted small">macOS permissions the daemon needs (grant once; the app keeps working minimized):</p>
          <div className="button-row">
            {(["screen", "accessibility", "microphone", "speech"] as const).map((kind) => (
              <button
                key={kind}
                type="button"
                className="secondary"
                onClick={() => window.autocompute?.openPermissionSettings(kind)}
              >
                {kind[0].toUpperCase() + kind.slice(1)}
              </button>
            ))}
          </div>
        </div>
      )}

      {tab === "advanced" && (
        <div className="card" role="tabpanel" aria-label="Advanced settings">
          <h3>Advanced</h3>
          <VoiceAdvancedForm settings={settings} onSave={(patch) => void saveSettings(patch, "Advanced settings saved.")} />
        </div>
      )}
    </section>
  );
}

function VoiceSettingsForm({
  settings,
  onSave,
}: {
  settings: UserSettings;
  onSave: (patch: Partial<UserSettings>) => void;
}) {
  const [minHold, setMinHold] = useState(String(settings.voice.min_hold_ms ?? 300));
  const [autoStart, setAutoStart] = useState(settings.voice.auto_start_task !== false);
  const [paste, setPaste] = useState(settings.voice.dictation_paste !== false);
  const [tts, setTts] = useState(settings.voice.tts_enabled !== false);
  const [backend, setBackend] = useState(settings.voice.stt_backend ?? "parakeet");

  return (
    <form
      className="form-grid"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({
          voice: {
            min_hold_ms: Math.max(0, Number(minHold) || 300),
            auto_start_task: autoStart,
            tts_enabled: tts,
            stt_backend: backend,
            dictation_paste: paste,
          },
        });
      }}
    >
      <label>
        Ignore taps shorter than (ms)
        <input aria-label="Ignore taps shorter than milliseconds" type="number" min={0} max={2000} value={minHold} onChange={(e) => setMinHold(e.target.value)} />
      </label>
      <label>
        Speech-to-text backend
        <select aria-label="Speech to text backend" value={backend} onChange={(e) => setBackend(e.target.value)}>
          <option value="parakeet">Parakeet 0.6B (local, recommended)</option>
          <option value="whisper">faster-whisper (local)</option>
          <option value="cloud">Cloud STT</option>
        </select>
      </label>
      <label className="check-row">
        <input type="checkbox" checked={paste} onChange={(e) => setPaste(e.target.checked)} /> Paste dictation into task box
      </label>
      <label className="check-row">
        <input type="checkbox" checked={autoStart} onChange={(e) => setAutoStart(e.target.checked)} /> Start task immediately on release
      </label>
      <label className="check-row">
        <input type="checkbox" checked={tts} onChange={(e) => setTts(e.target.checked)} /> Speak status &amp; approval prompts (TTS)
      </label>
      <button type="submit">Save voice settings</button>
    </form>
  );
}

function VoiceAdvancedForm({
  settings,
  onSave,
}: {
  settings: UserSettings;
  onSave: (patch: Partial<UserSettings>) => void;
}) {
  const [maxSteps, setMaxSteps] = useState(String(settings.advanced.agent_max_steps ?? 25));
  const [workspace, setWorkspace] = useState(settings.advanced.workspace_root ?? "~/AIWorkspace");

  return (
    <form
      className="form-grid"
      onSubmit={(e) => {
        e.preventDefault();
        onSave({
          advanced: {
            agent_max_steps: Math.max(1, Math.min(200, Number(maxSteps) || 25)),
            workspace_root: workspace.trim() || "~/AIWorkspace",
          },
        });
      }}
    >
      <label>
        Max agent steps per task
        <input aria-label="Maximum agent steps per task" type="number" min={1} max={200} value={maxSteps} onChange={(e) => setMaxSteps(e.target.value)} />
      </label>
      <label>
        Workspace root
        <input aria-label="Workspace root path" value={workspace} onChange={(e) => setWorkspace(e.target.value)} />
      </label>
      <button type="submit">Save advanced settings</button>
      <p className="muted small">Workspace changes apply to new daemon sessions. Terminal/file tools can never escape this root.</p>
    </form>
  );
}


function MemoryTab({ client, notify }: { client: ApiClient; notify: (m: string) => void }) {
  const [entries, setEntries] = useState<MemoryEntry[]>([]);
  const [loading, setLoading] = useState(true);
  const [namespace, setNamespace] = useState("habit");
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");

  const load = useCallback(async () => {
    try {
      setEntries(await client.listMemoryEntries(true));
    } catch {
      setEntries([]);
    } finally {
      setLoading(false);
    }
  }, [client]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="card" role="tabpanel" aria-label="Memory and habits">
      <h3>Memory &amp; habits</h3>
      <p className="muted small">
        What the agent has learned about how you work — routines, preferences, and corrections
        from takeovers. Confirmed entries always guide planning; candidates guide it only when
        confidence is high. Delete anything at any time.
      </p>
      {loading ? <p role="status" className="muted">Loading memory…</p> : null}
      {!loading && entries.length === 0 ? (
        <p className="muted">No memories yet. Add one below, or say “remember …” as a task goal.</p>
      ) : null}
      <ul className="setting-list">
        {entries.map((entry) => (
          <li key={entry.entry_id} className="setting-row">
            <span>
              <strong>{entry.key}</strong>{" "}
              <span className="muted small">
                [{entry.namespace}] {entry.value} · {Math.round(entry.confidence * 100)}% · via {entry.source}
              </span>
            </span>
            <span className={entry.confirmed ? "chip-confirmed" : "chip-candidate"}>
              {entry.confirmed ? "Confirmed" : "Candidate"}
            </span>
            <span className="row-actions">
              {!entry.confirmed ? (
                <button
                  type="button"
                  className="secondary"
                  onClick={() =>
                    void (async () => {
                      await client.confirmMemoryEntry(entry.entry_id);
                      notify(`Memory "${entry.key}" confirmed.`);
                      await load();
                    })()
                  }
                >
                  Confirm
                </button>
              ) : null}
              <button
                type="button"
                className="danger"
                onClick={() =>
                  void (async () => {
                    await client.deleteMemoryEntry(entry.entry_id);
                    notify(`Memory "${entry.key}" deleted.`);
                    await load();
                  })()
                }
              >
                Delete
              </button>
            </span>
          </li>
        ))}
      </ul>
      <form
        className="form-grid"
        onSubmit={(e) => {
          e.preventDefault();
          if (!key.trim() || !value.trim()) return;
          void (async () => {
            await client.createMemoryEntry({
              namespace,
              key: key.trim(),
              value: value.trim(),
            });
            notify("Memory saved.");
            setKey("");
            setValue("");
            await load();
          })();
        }}
      >
        <label>
          Type
          <select aria-label="Memory type" value={namespace} onChange={(e) => setNamespace(e.target.value)}>
            <option value="habit">Habit / routine</option>
            <option value="preference">Preference</option>
            <option value="fact">Fact</option>
            <option value="correction">Correction</option>
          </select>
        </label>
        <label>
          Key
          <input aria-label="Memory key" value={key} onChange={(e) => setKey(e.target.value)} placeholder="open_first" />
        </label>
        <label>
          Memory
          <input
            aria-label="Memory value"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="open Excel first, then check mail"
          />
        </label>
        <button type="submit" disabled={!key.trim() || !value.trim()}>Add memory</button>
      </form>
    </div>
  );
}


const LOCKED_SAFETY = [
  { key: "allow_app_installs", label: "Allow autonomous software installs", lockedValue: false },
  { key: "allow_permanent_delete", label: "Allow permanent deletion (Trash-only always)", lockedValue: false },
  { key: "allow_elevated_terminal", label: "Allow elevated terminal (sudo/root)", lockedValue: false },
  { key: "allow_sensitive_app_control", label: "Allow controlling password/banking apps", lockedValue: false },
  { key: "trash_only_delete", label: "Trash-only deletion (recoverable)", lockedValue: true },
  { key: "confirm_financial_operations", label: "Confirm financial operations with you", lockedValue: true },
  { key: "confirm_external_sends", label: "Confirm emails/messages before sending", lockedValue: true },
] as const;

function SafetyTab({
  settings,
  onSave,
}: {
  settings: UserSettings;
  onSave: (patch: Partial<UserSettings>) => void;
}) {
  const [blockSensitive, setBlockSensitive] = useState(settings.safety?.block_sensitive_apps !== false);
  return (
    <div className="card" role="tabpanel" aria-label="Safety settings">
      <h3>Safety — constitutional limits</h3>
      <p className="muted small">
        These limits are hard-coded in the permission gateway (cloud + local controller + native
        helper). Locked items cannot be enabled by you or by the agent — see docs/constitution.md.
        Passwords/PINs are always typed by you; permanent deletion and account deletion are
        never executed by the agent.
      </p>
      <ul className="setting-list">
        <li className="setting-row">
          <label>
            <input
              type="checkbox"
              aria-label="Block sensitive apps"
              checked={blockSensitive}
              onChange={(e) => setBlockSensitive(e.target.checked)}
            />{" "}
            <strong>Block sensitive apps</strong>
          </label>
          <span className="muted small">Password managers, Mail, Messages, Contacts, Photos, banking/payment windows cannot be captured or controlled.</span>
        </li>
        {LOCKED_SAFETY.map((item) => (
          <li key={item.key} className="setting-row">
            <label>
              <input type="checkbox" checked={item.lockedValue} disabled aria-label={`${item.label} (locked)`} />{" "}
              <strong>{item.label}</strong>
            </label>
            <span className="chip-candidate">Locked</span>
          </li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => onSave({ safety: { ...settings.safety, block_sensitive_apps: blockSensitive } })}
      >
        Save safety settings
      </button>
    </div>
  );
}
