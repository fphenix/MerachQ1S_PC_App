"""Gestion générique des Hi-Scores des jeux, avec date de réalisation."""

from datetime import datetime
import json
from pathlib import Path

from setup.constants import FILE_ENCODING
from setup.utils import clamp_to_min

from games.score_config import (
    GAME_SCORE_ORDERS,
    GameHiScoreDirection,
)

from games.doom.engine import DoomGame
from games.real_fishing.engine import RealFishingGame

HISCORE_TROPHIES: list[str] = ["🏆", "🥈", "🥉", "💐", "💐", "💐", "👍", "👍", "👍", "🌈"]

# =============================================================================
class HighScoreManager:

    SCORES_LIST_LENGTH: int = 10

    # -------------------------------------------------------------------------
    def __init__(
        self,
        personal_filename: Path,
        common_filename: Path,
    ) -> None:

        self.personal_filename: Path = personal_filename
        self.common_filename: Path = common_filename

        self._personal_scores: dict[str, list[dict[str, object]]] = {}
        self._common_scores: dict[str, list[dict[str, object]]] = {}

        self._personal_load()
        self._common_load()

    # -------------------------------------------------------------------------
    def set_personal_filename(self, filename: Path) -> None:

        self.personal_filename = filename
        self._personal_load()

    # -------------------------------------------------------------------------
    def scores(
        self,
        game_id: str,
        common: bool = False
    ) -> list[dict[str, object]]:

        scores = self._common_scores if common else self._personal_scores
        
        return [dict(entry) for entry in scores.get(game_id, [])]

    # -------------------------------------------------------------------------
    def add_hiscore(
        self,
        game_id: str,
        score: int | float,
        common: bool = False,
        user_id: str = "",
        tie_break_score: int | None = None,
    ) -> bool:
        
        return self.add_hiscore_rank(
            game_id,
            score,
            common= common,
            user_id= user_id,
            tie_break_score= tie_break_score,
        ) is not None

    # -------------------------------------------------------------------------
    def add_hiscore_rank(
        self,
        game_id: str,
        score: int | float,
        common: bool = False,
        user_id: str = "",
        tie_break_score: int | None = None,
    ) -> int | None:

        stored_score: int|float = round(float(score), 2) if game_id == RealFishingGame.GAME_ID else int(score)
        entry: dict[str, int|float|str] = {
            "score": stored_score,
            "date": datetime.now().strftime("%d/%m/%y")
        }

        if game_id == DoomGame.GAME_ID:
            entry["injuries"] = clamp_to_min(int(tie_break_score or 0), 0)

        if common:
            entry["user_id"] = str(user_id)
            scores = self._common_scores.setdefault(game_id, [])
            scores.append(entry)
        else:
            scores = self._personal_scores.setdefault(game_id, [])
            scores.append(entry)

        scores.sort(key= lambda item: self._sort_key(game_id, item))
        index: int|None = next((i for i, item in enumerate(scores) if item is entry), None)
        rank: int|None = (
            index + 1
            if index is not None and index < self.SCORES_LIST_LENGTH
            else None
        )

        del scores[self.SCORES_LIST_LENGTH:]

        self._common_save() if common else self._personal_save()
        
        return rank

    # -------------------------------------------------------------------------
    @staticmethod
    def _sort_key(game_id: str, item: dict[str, object]) -> tuple:

        if game_id == DoomGame.GAME_ID:
            return (-float(item.get("score", 0)), int(item.get("injuries", 0)))

        score: float = float(item.get("score", 0.0))

        return (
            score
            if GAME_SCORE_ORDERS.get(game_id, GameHiScoreDirection.DEFAULT) == GameHiScoreDirection.ASCENDING
            else -score
        )

    # -------------------------------------------------------------------------
    def _personal_load(self) -> None:

        self._personal_scores = self._load_scores(
            self.personal_filename,
            common= False
        )

    # -------------------------------------------------------------------------
    def _common_load(self) -> None:
        
        self._common_scores = self._load_scores(
            self.common_filename,
            common= True
        )

    # -------------------------------------------------------------------------
    @staticmethod
    def _load_scores(
        filename: Path,
        common: bool
    ) -> dict[str, list[dict[str, object]]]:

        try:
            with filename.open("r", encoding= FILE_ENCODING) as rfile:
                data = json.load(rfile)

            if not isinstance(data, dict):
                return {}
            
            result: dict[str, list[dict[str, object]]] = {}

            for game, values in data.items():

                if not isinstance(values, list):
                    continue

                entries: list[dict[str, int|float|str]] = []
                for value in values:
                    if isinstance(value, dict) and "score" in value:
                        score_value = (
                            round(float(value["score"]), 2)
                            if game == RealFishingGame.GAME_ID else int(value["score"])
                        )
                        entry = {
                            "score": score_value,
                            "date": str(value.get("date", "--/--/--")),
                        }

                        if game == DoomGame.GAME_ID:
                            entry["injuries"] = clamp_to_min(int(value.get("injuries", 0)), 0)

                        if common:
                            entry["user_id"] = str(value.get("user_id", ""))

                        entries.append(entry)

                    elif isinstance(value, (int, float, str)):
                        # Legacy files stored personal scores as integers and
                        # common scores as {score, user_id} or bare integers.
                        score_value = (
                            round(float(value), 2)
                            if game == RealFishingGame.GAME_ID else int(value)
                        )
                        entry = {"score": score_value, "date": "--/--/--"}

                        if common:
                            entry["user_id"] = ""

                        entries.append(entry)

                entries.sort(key= lambda item: HighScoreManager._sort_key(game, item))
                result[str(game)] = entries[:HighScoreManager.SCORES_LIST_LENGTH]

            return result
        
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return {}

    # -------------------------------------------------------------------------
    def _personal_save(self) -> None:
        self._save(self.personal_filename, self._personal_scores)

    # -------------------------------------------------------------------------
    def _common_save(self) -> None:
        self._save(self.common_filename, self._common_scores)

    # -------------------------------------------------------------------------
    @staticmethod
    def _save(filename: Path, scores: dict) -> None:

        filename.parent.mkdir(parents= True, exist_ok= True)

        with filename.open("w", encoding= FILE_ENCODING) as wfile:
            json.dump(scores, wfile, indent= 4, ensure_ascii= False)
