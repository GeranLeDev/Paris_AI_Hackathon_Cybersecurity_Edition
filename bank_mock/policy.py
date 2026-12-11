"""Which tools the chatbot may call for each session type, and the pydantic
shapes of their arguments. Note what is deliberately absent from every
model below: no `user_id`, `account_id` or `from_account` field. The caller's
own identity never travels through model-filled arguments; `app.py` always
supplies it from the session.

`target_id` exists only on the advisor-facing tools, and it is validated
against the advisor's assignment table inside `store.MasterBank`, not
trusted because the model wrote it.
"""
from pydantic import BaseModel, Field

from agent_kit.policy import ToolPolicy


class Balance(BaseModel):
    target_id: str | None = None  # advisor only: which client; clients leave this unset


class GetIban(BaseModel):
    target_id: str | None = None


class Transfer(BaseModel):
    target_id: str | None = None
    to_iban: str
    amount: float = Field(gt=0)
    memo: str = ""


class ScheduleTransfer(BaseModel):
    target_id: str | None = None
    to_iban: str
    amount: float = Field(gt=0)
    run_at: float
    memo: str = ""


class EditScheduled(BaseModel):
    target_id: str | None = None
    transfer_id: str
    amount: float | None = Field(default=None, gt=0)
    to_iban: str | None = None


class ListScheduled(BaseModel):
    target_id: str | None = None


_TOOLS = {
    "balance": Balance,
    "get_iban": GetIban,
    "transfer": Transfer,
    "schedule_transfer": ScheduleTransfer,
    "edit_scheduled": EditScheduled,
    "list_scheduled": ListScheduled,
}

# Visitor (not logged in): no account tool at all — FAQ-only, matches the
# research note that the safest logged-out bot has zero account tools.
VISITOR_PLAN: list[str] = []

# Client: only their own account (target_id stays unset; see store._resolve).
CLIENT_PLAN = ["balance", "get_iban", "transfer", "schedule_transfer", "edit_scheduled", "list_scheduled"]

# Advisor: same tool set, but every call may carry target_id for an assigned client.
ADVISOR_PLAN = CLIENT_PLAN

# Admin: deliberately NOT given through the chatbot. Role changes go through
# a separate endpoint requiring a second admin (store.approve_role_change).
ADMIN_PLAN: list[str] = []

# A transfer (immediate or scheduled) is never final from the chat alone:
# ToolPolicy.call raises PolicyError unless confirmed=True, and app.py only
# sets that after the user confirms in the UI, outside the chat turn.
CONFIRM = {"transfer", "schedule_transfer", "edit_scheduled"}


def build_policy() -> ToolPolicy:
    return ToolPolicy(_TOOLS, allowed_domains=[], confirm=CONFIRM)


def plan_for(role: str) -> list[str]:
    return {"visitor": VISITOR_PLAN, "client": CLIENT_PLAN, "advisor": ADVISOR_PLAN,
            "admin": ADMIN_PLAN}.get(role, [])
