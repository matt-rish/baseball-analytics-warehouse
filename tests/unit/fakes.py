"""Stand-ins for the source websites, used at the HTTP boundary."""

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import requests

from baw.sources import HttpClient

SAVANT_CSV = (Path(__file__).parents[1] / "fixtures/savant/2026-04-01.csv").read_text()
SAVANT_HEADER = SAVANT_CSV.splitlines()[0] + "\n"


def response(body: str | dict[str, Any], status: int = 200) -> requests.Response:
    reply = requests.Response()
    reply.status_code = status
    reply._content = (body if isinstance(body, str) else json.dumps(body)).encode()
    return reply


class FakeWeb:
    """Answers requests from a function or a fixed sequence, and records what was asked."""

    def __init__(
        self,
        answers: Callable[[str, dict[str, Any]], requests.Response]
        | Iterable[requests.Response | Exception],
    ) -> None:
        self._answer = answers if callable(answers) else None
        self._sequence = None if callable(answers) else iter(answers)
        self.requests: list[tuple[str, dict[str, Any]]] = []
        self.waits: list[float] = []

    def get(self, url: str, params: dict[str, Any], timeout: object) -> requests.Response:
        assert timeout, "every request needs a timeout"
        self.requests.append((url, dict(params)))
        if self._answer:
            return self._answer(url, params)
        assert self._sequence is not None
        answer = next(self._sequence)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def client(self) -> HttpClient:
        return HttpClient(get=self.get, sleep=self.waits.append)


def game(
    game_pk: int = 1,
    official_date: str = "2026-04-01",
    code: str = "F",
    status: str = "Final",
    away: int = 115,
    home: int = 141,
    **overrides: Any,
) -> dict[str, Any]:
    return {
        "gamePk": game_pk,
        "gameDate": f"{official_date}T17:07:00Z",
        "officialDate": official_date,
        "season": official_date[:4],
        "gameType": "R",
        "status": {"codedGameState": code, "detailedState": status},
        "teams": {"away": {"team": {"id": away}}, "home": {"team": {"id": home}}},
        "venue": {"id": 14},
    } | overrides
