import { contextBridge, ipcRenderer } from "electron";

export interface CursorEvent {
  x: number;
  y: number;
  label: string;
  state: string;
}

export interface PillTaskEvent {
  goal?: string;
  status?: string;
  final_summary?: string | null;
  events?: Array<{ stage?: string; message?: string; transcript?: string }>;
}

interface VoiceEvent {
  type: "voice_state" | "voice_partial" | "voice_final";
  recording?: boolean;
  transcript?: string;
}

contextBridge.exposeInMainWorld("autocompute", {
  platform: process.platform,
  /** Notify the main process that the cursor entered the Takeover Plane. */
  hoverTakeoverPlane: () => ipcRenderer.send("plane:hover"),
  /** Notify the main process that the plane pill was clicked. */
  clickTakeoverPlane: () => ipcRenderer.send("plane:click"),
  /** Subscribe to hardware takeover events ("hover" | "panic" | "voice"). */
  onTakeover: (callback: (reason: string) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, reason: string) => callback(reason);
    ipcRenderer.on("autocompute:takeover", handler);
    return () => ipcRenderer.removeListener("autocompute:takeover", handler);
  },
  /** Pill mic button hold -> daemon talk-key forwarding. */
  pillMicHold: (held: boolean) => ipcRenderer.send("pill:mic-hold", held),
  /** Pill stop button -> immediate takeover. */
  pillStop: () => ipcRenderer.send("pill:stop"),
  pillResume: () => ipcRenderer.send("pill:resume"),
  pillSubmitTask: (goal: string) => ipcRenderer.send("pill:submit-task", goal),
  pillResize: (expanded: boolean) => ipcRenderer.send("pill:resize", expanded),
  onTask: (callback: (task: PillTaskEvent) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, payload: PillTaskEvent) => callback(payload);
    ipcRenderer.on("autocompute:task", handler);
    return () => ipcRenderer.removeListener("autocompute:task", handler);
  },
  onTheme: (callback: (theme: string) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, theme: string) => callback(theme);
    ipcRenderer.on("autocompute:theme", handler);
    return () => ipcRenderer.removeListener("autocompute:theme", handler);
  },
  /** Pill double-click -> main shows a text-input dialog for a task goal. */
  pillTextInput: () => ipcRenderer.send("pill:text-input"),
  /** Subscribe to visible agent-cursor events from the daemon stdout channel. */
  onCursor: (callback: (event: CursorEvent) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, payload: CursorEvent) => callback(payload);
    ipcRenderer.on("autocompute:cursor", handler);
    return () => ipcRenderer.removeListener("autocompute:cursor", handler);
  },
  /** Subscribe to voice pipeline events (recording state / final transcript). */
  onVoice: (callback: (event: VoiceEvent) => void) => {
    const handler = (_event: Electron.IpcRendererEvent, payload: VoiceEvent) => callback(payload);
    ipcRenderer.on("autocompute:voice", handler);
    return () => ipcRenderer.removeListener("autocompute:voice", handler);
  },
  /**
   * Cache the BYOK key locally, encrypted at rest via safeStorage
   * (macOS Keychain-backed where available). The cloud vault remains the
   * source of truth for server-side routing; this is the device cache.
   */
  storeLocalKey: (apiKey: string): Promise<boolean> =>
    ipcRenderer.invoke("byok:store-local", apiKey),
  readLocalKey: (): Promise<string | null> => ipcRenderer.invoke("byok:read-local"),
  /** Queue a GUI goal for the local controller (written to its goal file). */
  runGuiGoal: (goal: string): Promise<{ ok: boolean; error?: string }> =>
    ipcRenderer.invoke("gui:run-goal", goal),
  /** Open the relevant macOS Privacy settings pane for onboarding. */
  openPermissionSettings: (kind: string) => ipcRenderer.send("permissions:open", kind),
});
