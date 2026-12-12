from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Definition:
    name: str
    description: str
    schema: dict


class Gateway(Protocol):
    async def definitions(self) -> list[Definition]: ...
    async def call(self, name: str, arguments: dict) -> dict: ...


class Model(Protocol):
    async def next(self, messages: list, tools: list[Definition]) -> list[dict]: ...


class ExecutionStrategy(Protocol):
    name: str
    async def definitions(self) -> list[Definition]: ...
    async def dispatch(self, name: str, arguments: dict) -> dict: ...
