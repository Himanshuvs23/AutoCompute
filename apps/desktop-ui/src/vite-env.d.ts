/// <reference types="vite/client" />

interface CursorEventLike {
  x: number;
  y: number;
  label: string;
  state: string;
}

interface VoiceEventLike {
  type: "voice_state" | "voice_partial" | "voice_final";
  recording?: boolean;
  transcript?: string;
}

interface AutocomputeBridge {
  platform: string;
  hoverTakeoverPlane: () => void;
  clickTakeoverPlane: () => void;
  onTakeover: (callback: (reason: string) => void) => () => void;
  onCursor: (callback: (event: CursorEventLike) => void) => () => void;
  onVoice: (callback: (event: VoiceEventLike) => void) => () => void;
  pillMicHold?: (held: boolean) => void;
  pillStop?: () => void;
  pillResume?: () => void;
  pillSubmitTask?: (goal: string) => void;
  pillResize?: (expanded: boolean) => void;
  onTask?: (callback: (task: { goal?: string; status?: string; final_summary?: string | null; events?: Array<{ stage?: string; message?: string }> }) => void) => () => void;
  onTheme?: (callback: (theme: string) => void) => () => void;
  pillTextInput?: () => void;
  storeLocalKey: (apiKey: string) => Promise<boolean>;
  readLocalKey: () => Promise<string | null>;
  runGuiGoal: (goal: string) => Promise<{ ok: boolean; error?: string }>;
  openPermissionSettings: (kind: string) => void;
}

interface Window {
  autocompute?: AutocomputeBridge;
}

interface SpeechRecognitionResult {
  isFinal: boolean;
  [index: number]: { transcript: string };
}

interface SpeechRecognitionEvent {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResult>;
}

interface SpeechRecognition {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: SpeechRecognitionEvent) => void) | null;
  onerror: (() => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

interface Window {
  SpeechRecognition?: new () => SpeechRecognition;
  // webkit prefixed variants are read via casts in ChatView
}
