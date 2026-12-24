from datetime import datetime, timezone
from enum import StrEnum
from hashlib import sha256
import json
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def digest(data: dict) -> str:
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Rule(StrEnum):
    TRANSFER = "transfer"
    CHANGE = "change"
    ACCESS = "access"


class Probe(StrEnum):
    PROCESS = "process"
    NETWORK = "network"
    LOGINS = "logins"
    FILES = "files"
    PERMIT = "permit"
    RECEIPT = "receipt"
    RELEASE = "release"
    MFA = "mfa"


TITLES = {
    Rule.TRANSFER: "Массовая выгрузка данных",
    Rule.CHANGE: "Изменение конфигурации",
    Rule.ACCESS: "Вход после серии отказов",
}
LABEL = {
    Probe.PROCESS: "Процесс", Probe.NETWORK: "Соединение", Probe.LOGINS: "Входы",
    Probe.FILES: "Изменения файлов", Probe.PERMIT: "Заявка на работы",
    Probe.RECEIPT: "Журнал приёмника", Probe.RELEASE: "Эталон сборки",
    Probe.MFA: "Проверка второго фактора",
}
PRIMARY = {Rule.TRANSFER: Probe.NETWORK, Rule.CHANGE: Probe.FILES, Rule.ACCESS: Probe.LOGINS}
PIVOT = {Probe.NETWORK: Probe.RECEIPT, Probe.FILES: Probe.RELEASE, Probe.LOGINS: Probe.MFA}
BASE = (Probe.PROCESS, Probe.NETWORK, Probe.LOGINS, Probe.FILES, Probe.PERMIT)


class Alert(Model):
    id: str = Field(pattern=r"^[a-f0-9]{12}$")
    rule: Rule
    node: str = Field(pattern=r"^[a-z0-9-]{1,32}$")
    session: str = Field(pattern=r"^[a-f0-9]{12}$")
    occurred_at: str


class Query(Model):
    alert_id: str
    node: str
    session: str
    probe: Probe


class Observation(Model):
    query: Query
    source: str
    collected_at: str = Field(default_factory=now)
    state: Literal["ok", "risk", "unknown"]
    summary: str
    raw: dict
    error: str | None = None

    @property
    def ref(self) -> str:
        return "E-" + digest(self.model_dump(mode="json"))[:8].upper()


class Sensor(Protocol):
    """An adapter has no execution, mutation, URL or arbitrary SQL interface."""

    def read(self, query: Query) -> Observation: ...
