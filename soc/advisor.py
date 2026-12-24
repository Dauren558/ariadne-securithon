"""The optional model may nominate one line of inquiry, never a verdict."""
import json
import os

import httpx
from pydantic import BaseModel, ConfigDict
from typing import Literal

from .domain import Alert, Observation, Probe

LOCAL_MODEL = "qwen3:4b-instruct"
CLAUDE = os.getenv("ARIADNE_CLAUDE_MODEL") or "claude-haiku-5-5"
CLOUD = (os.getenv("ARIADNE_PROVIDER") == "claude" and bool(os.getenv("ANTHROPIC_API_KEY","").strip()))
MODEL = CLAUDE if CLOUD else LOCAL_MODEL
URL = "http://127.0.0.1:11434/api/chat"


class Lead(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check: Literal["receipt", "release", "mfa"]
    alternative: Literal["scheduled_job", "operator_error", "unauthorized_use"]


ALTERNATIVE = {
    "scheduled_job": "Штатная операция",
    "operator_error": "Ошибка оператора",
    "unauthorized_use": "Нарушение регламента доступа",
}


async def propose(alert: Alert, facts: dict[Probe, Observation]) -> Lead:
    context = {"trigger": alert.rule, "observations": {k: v.state for k, v in facts.items()}}
    # Do not forward hostnames, usernames, evidence strings or raw logs.
    prompt = (
        "You are a SOC investigator. Select the best follow-up check. "
        "If network=risk or trigger=transfer, use receipt for destination audit. "
        "If files=risk or trigger=change, use release to verify file integrity. "
        "If logins=risk or trigger=access, use mfa to verify the login. "
        "A risky observation takes priority over the trigger. "
        "Select an alternative hypothesis worth testing. Return JSON only. "
        + json.dumps(context)
    )
    if CLOUD:
        from .dialog_model import cloud_plan
        return await cloud_plan(Lead, prompt, context, 16)
    async with httpx.AsyncClient(trust_env=False, timeout=17) as client:
        response = await client.post(URL, json={
            "model": MODEL, "stream": False, "format": Lead.model_json_schema(),
            "messages": [{"role": "user", "content": prompt}],
            "options": {"temperature": 0, "num_predict": 80, "num_ctx": 2048},
        })
    response.raise_for_status()
    return Lead.model_validate_json(response.json()["message"]["content"])
