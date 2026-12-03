"""
replay_q1s.py

Rejoue les données brutes d'un log Q1S.

Le Replay ne calcule aucune métrique et ne remplace pas MerachRower.
Il injecte des données raw dans le même pipeline que le Bluetooth :

    ReplayQ1S -> MerachRower + MerachQ1SCalc -> RowerData -> RowState
"""

from __future__ import annotations

import time
import traceback
from typing import Any

from setup.lang import get_text
from setup.utils import echoerr, clamp_to_zero

from setup.cnx_enum import CnxState

from rowers.merach_q1s import MerachRower
from replays.replay_source import ReplaySource

# =============================================================================
class ReplayQ1S(ReplaySource):
    """Source de replay pour le pipeline Merach Q1S."""

    NAME: str = "Replay Q1S"

    # -------------------------------------------------------------------------
    def __init__(
        self,
        filename: str,
        state: Any,
        rower: MerachRower,
        speed: float = 1.0,
    ) -> None:

        super().__init__(filename, speed)

        # RowState reference
        self.state: Any = state

        # Le vrai modèle Q1S est utilisé pendant le replay.
        self.rower: MerachRower = rower

    # ------------------------------------------------------------------
    # Abstracted in parent class
    def reset(self) -> None:
        """Réinitialise le modèle Q1S sans arrêter le thread de replay."""

        self.rower.reset()

    # ------------------------------------------------------------------
    def _raw_event_from_row(self, row: dict[str, str]) -> dict[str, int|float]:

        return {
            # Données natives Q1S / FTMS
            "time_elapsed": self.csv_value(row, "Raw_Elapsed"),
            "stroke_count": int(self.csv_value(row, "Raw_Stroke_Count")),

            "distance_total": self.csv_value(row, "Raw_Distance"),

            "split_time_instant": self.csv_value(row, "Raw_Split_Instant"),
            "split_time_average": self.csv_value(row, "Raw_Split_Avg"),

            "power_instant": self.csv_value(row, "Raw_Power"),
            "power_average": self.csv_value(row, "Raw_Power_Avg"),

            "stroke_rate_instant": self.csv_value(row, "Raw_Stroke_Rate"),
            "stroke_rate_average": self.csv_value(row, "Raw_Stroke_Rate_Avg"),

            "energy_total": self.csv_value(row, "Raw_Energy"),
            "energy_per_hour": self.csv_value(row, "Raw_Energy_Hour"),
            "energy_per_minute": self.csv_value(row, "Raw_Energy_Minute"),

            "resistance_level": int(self.csv_value(row, "Raw_Resistance")),
            "training_status": int(self.csv_value(row, "Raw_Training_Status")),
            "heart_rate": int(self.csv_value(row, "Raw_Heart_Rate")),
        }

    # ------------------------------------------------------------------
    # Abstracted in parent class
    def _run(self) -> None:

        try:
            self.state.set_cnx_status(CnxState.REPLAY)

            first_row: bool = True

            for row in self._iter_rows():

                if not self._running:
                    break

                raw_event = self._raw_event_from_row(row)

                if not first_row:
                    delta_elapsed = self.csv_value(
                        row,
                        "Delta_Elapsed",
                        0.0,
                    )

                    if self.speed > 0.0:
                        time.sleep(
                            clamp_to_zero(
                                delta_elapsed / self.speed
                            )
                        )

                self.rower.feed_raw_data(raw_event)

                first_row = False

        except Exception as exc:
            self._running = False

            echoerr(f"Q1S {get_text("ERR_REPLAY_STOPPED")} : {exc}")

            traceback.print_exc()
            #raise Exception(f"Q1S {get_text("ERR_REPLAY_STOPPED")} : {exc}")

        finally:
            self._running = False
            self.state.set_cnx_status(CnxState.STOP)

    # ------------------------------------------------------------------
    @property
    def is_running(self) -> bool:
        return self._running
