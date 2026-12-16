from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

# Magic event source tag stamped on all synthetic HID events (CGEventSourceUserData)
AGENT_EVENT_TAG = 0xA1A9E47


class RiskTier(int, Enum):
    TIER_0_READ = 0
    TIER_1_LOCAL = 1
    TIER_2_CONFIRM = 2
    TIER_3_BLOCK = 3


class ControlState(str, Enum):
    IDLE = "idle"
    AI_ACTIVE = "ai_active"
    HUMAN_TAKEOVER = "human_takeover"
    WAITING_APPROVAL = "waiting_approval"
    COMPLETED = "completed"
    ABORTED = "aborted"


class TakeoverReason(str, Enum):
    HOVER_PLANE = "hover_plane"
    PHYSICAL_MOUSE = "physical_mouse"
    PHYSICAL_KEYBOARD = "physical_keyboard"
    PANIC_HOTKEY = "panic_hotkey"
    VOICE_STOP = "voice_stop"
    USER_BUTTON = "user_button"


class ActionType(str, Enum):
    CAPTURE_SCREEN = "capture_screen"
    OPEN_APPLICATION = "open_application"
    TERMINAL_EXEC = "terminal_exec"
    BROWSER_NAVIGATE = "browser_navigate"
    BROWSER_EXTRACT = "browser_extract"
    EXCEL_BUILD = "excel_build"
    HID_MOVE = "hid_move"
    HID_CLICK = "hid_click"
    HID_TYPE = "hid_type"
    HID_HOTKEY = "hid_hotkey"
    HID_SCROLL = "hid_scroll"
    CREATE_FILE = "create_file"
    SEARCH_WEB = "search_web"
    ACCESS_API = "access_api"
    MATH_EVAL = "math_eval"
    SEND_EMAIL = "send_email"
    SEND_TELEGRAM = "send_telegram"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ClientHello(BaseModel):
    type: Literal["client_hello"] = "client_hello"
    device_id: str
    os_name: str = "darwin"
    capabilities: list[str] = Field(default_factory=list)
    protocol_version: str = "1.0"


class ScreenObservation(BaseModel):
    type: Literal["screen_observation"] = "screen_observation"
    task_id: str
    active_app: str = ""
    window_title: str = ""
    cursor_x: int = 0
    cursor_y: int = 0
    screen_width: int = 0
    screen_height: int = 0
    a11y_tree: list[dict[str, Any]] = Field(default_factory=list)
    screenshot_b64: str | None = None
    redacted_regions: int = 0
    blocked_sensitive_app: bool = False
    timestamp: datetime = Field(default_factory=utc_now)


class ActionCommand(BaseModel):
    type: Literal["action_command"] = "action_command"
    command_id: str = Field(default_factory=lambda: str(uuid4()))
    task_id: str
    action: ActionType
    args: dict[str, Any] = Field(default_factory=dict)
    risk_tier: RiskTier = RiskTier.TIER_1_LOCAL
    event_tag: int = AGENT_EVENT_TAG
    approval_token: str | None = None
    issued_at: datetime = Field(default_factory=utc_now)


class ActionResult(BaseModel):
    type: Literal["action_result"] = "action_result"
    command_id: str
    task_id: str
    success: bool
    output: Any = None
    error: str | None = None
    observation: ScreenObservation | None = None
    completed_at: datetime = Field(default_factory=utc_now)


class TakeoverEvent(BaseModel):
    type: Literal["takeover_event"] = "takeover_event"
    task_id: str
    reason: TakeoverReason
    state: ControlState = ControlState.HUMAN_TAKEOVER
    cursor_x: int | None = None
    cursor_y: int | None = None
    timestamp: datetime = Field(default_factory=utc_now)


class ApprovalRequest(BaseModel):
    type: Literal["approval_request"] = "approval_request"
    approval_id: str = Field(default_factory=lambda: str(uuid4()))
    task_id: str
    action: ActionType
    args: dict[str, Any] = Field(default_factory=dict)
    risk_tier: RiskTier
    reason: str
    timestamp: datetime = Field(default_factory=utc_now)


class ApprovalDecision(BaseModel):
    type: Literal["approval_decision"] = "approval_decision"
    approval_id: str
    task_id: str
    approved: bool
    decided_by: str = "physical_user"
    approval_token: str | None = None
    timestamp: datetime = Field(default_factory=utc_now)


class VoiceTranscriptEvent(BaseModel):
    type: Literal["voice_transcript"] = "voice_transcript"
    task_id: str | None = None
    transcript: str
    is_final: bool = True
    is_stop_fastpath: bool = False
    cursor_x: int | None = None
    cursor_y: int | None = None
    active_app: str = ""
    timestamp: datetime = Field(default_factory=utc_now)


class StreamEvent(BaseModel):
    type: Literal["stream_event"] = "stream_event"
    task_id: str
    stage: str
    control_state: ControlState
    message: str
    milestone: str | None = None
    step_index: int = 0
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=utc_now)
