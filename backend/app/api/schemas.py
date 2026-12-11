from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class RunCreate(BaseModel):
    invoice_id: str = Field(min_length=1, max_length=100)
    po_number: str | None = Field(default=None, max_length=100)
    grn_number: str | None = Field(default=None, max_length=100)


class Decision(str, Enum):
    approve = "approve"
    reject = "reject"
    investigate = "investigate"


class ApprovalDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Decision
    run_id: str = Field(min_length=1, max_length=100)
    reason: str | None = Field(default=None, max_length=1000)


class ApprovalResume(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1, max_length=100)
