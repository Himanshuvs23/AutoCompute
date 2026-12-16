export const AGENT_EVENT_TAG = 0xA1A9E47;

export type RiskTier = 0 | 1 | 2 | 3;

export type ControlState =
  | "idle"
  | "ai_active"
  | "human_takeover"
  | "waiting_approval"
  | "completed"
  | "aborted";

export type TakeoverReason =
  | "hover_plane"
  | "physical_mouse"
  | "physical_keyboard"
  | "panic_hotkey"
  | "voice_stop"
  | "user_button";

export interface StreamEvent {
  type: "stream_event";
  task_id: string;
  stage: string;
  control_state: ControlState;
  message: string;
  milestone?: string | null;
  step_index: number;
  payload?: Record<string, unknown>;
  timestamp: string;
}

export interface TakeoverEvent {
  type: "takeover_event";
  task_id: string;
  reason: TakeoverReason;
  state: ControlState;
  cursor_x?: number | null;
  cursor_y?: number | null;
  timestamp: string;
}

export interface ApprovalRequest {
  type: "approval_request";
  approval_id: string;
  task_id: string;
  action: string;
  args: Record<string, unknown>;
  risk_tier: RiskTier;
  reason: string;
  timestamp: string;
}

export interface VoiceTranscriptEvent {
  type: "voice_transcript";
  task_id?: string | null;
  transcript: string;
  is_final: boolean;
  is_stop_fastpath: boolean;
  cursor_x?: number | null;
  cursor_y?: number | null;
  active_app: string;
  timestamp: string;
}
