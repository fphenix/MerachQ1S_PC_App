"""
Données d'entrée communes aux jeux.

La chaîne de cadence est centralisée ici :

* CadenceInputProcessor reçoit les données Q1S et les frappes ESPACE.
* Il détecte les nouveaux coups, estime si nécessaire la cadence entre coups,
  filtre les données brutes et choisit la source de cadence commune.
* Il construit GameInput, qui expose aux moteurs le résultat déjà résolu ainsi
  que stroke_event et stroke_delta.
* Les moteurs de jeu appliquent uniquement leurs propres règles à cette entrée.

Le mode debug par SPACE utilise la même chaîne d'entrée : sa cadence est calculée
à partir des frappes successives et prend priorité sur une ancienne cadence Q1S.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from collections import deque
from statistics import median
from time import perf_counter

from setup.utils import is_between

MIN_VALID_CADENCE: float = 10.0
MAX_VALID_CADENCE: float = 40.0
MAX_CADENCE_AGE_SECONDS: float = 5.5

# Stratégies comparables sur le Q1S :
# - "historical" : cadence lissée, puis estimation par intervalle, puis raw.
#    Moins réactif mais moins de bruit.
# - "single_interval" : estimation du dernier intervalle en priorité.
#   Privilégie l'estimation calculée entre les derniers coups détectés.
#   Plus réactive mais plus bruitée.
# - "short_window" : médiane des derniers échantillons raw distincts.
#    Compromis des deux autres.
CADENCE_WINDOW_SIZE: int = 2

class GameCadenceMode(Enum):
    HISTORICAL: str = "historical"
    RESPONSIVE: str = "single_interval" # inutilisable, trop de bruit
    SHORT_WINDOW: str = "short_window"

GAME_CADENCE_MODE: GameCadenceMode = GameCadenceMode.SHORT_WINDOW

# =============================================================================
@dataclass(slots=True)
class GameInput:

    spm: float = 0.0
    raw_spm: float = 0.0

    elapsed: float = 0.0

    stroke_event: bool = False
    stroke_count: int = 0
    stroke_delta: int = 0
    cadence_age: float = 0.0

    # -------------------------------------------------------------------------
    @property
    def cadence(self) -> float | None:
        """Cadence commune utilisable par le moteur, ou None si expirée."""

        return input_cadence(self)

# =============================================================================
class CadenceInputProcessor:
    """Centralise la détection et la résolution de cadence pour les jeux.

    Cette classe reçoit les données Q1S et les frappes ESPACE. Elle conserve
    l'état nécessaire pour détecter les coups, estimer une cadence entre deux
    coups, appliquer le filtre court et choisir la source de cadence commune.
    Les moteurs de jeu ne devraient pas avoir à connaître ces mécanismes.
    """

    MAX_SECONDS_BETWEEN_STROKES: float = 6.0

    # -------------------------------------------------------------------------
    def __init__(self) -> None:

        self._last_stroke_count: int = 0
        self._manual_stroke_pending: bool = False
        self._last_manual_stroke_time: float | None = None
        self._last_manual_stroke_input_time: float | None = None
        self._manual_spm: float | None = None
        self._last_rower_stroke_time: float | None = None
        self._estimated_rower_spm: float | None = None
        self._game_cadence_filter = ShortWindowCadenceFilter()
        self.debug_input_used: bool = False

    # -------------------------------------------------------------------------
    def reset(self, stroke_count: int = 0) -> None:

        self._last_stroke_count = stroke_count
        self._manual_stroke_pending = False
        self._last_manual_stroke_time = None
        self._last_manual_stroke_input_time = None
        self._manual_spm = None
        self._last_rower_stroke_time = None
        self._estimated_rower_spm = None
        self._game_cadence_filter.reset()
        self.debug_input_used = False

    # -------------------------------------------------------------------------
    def register_manual_stroke(self) -> None:
        """Enregistre une frappe ESPACE sans la confondre avec un rebond."""

        current: float = perf_counter()
        if (
            self._last_manual_stroke_input_time is not None
            and current - self._last_manual_stroke_input_time < 1.0
        ):
            return

        self._last_manual_stroke_input_time = current
        self._manual_stroke_pending = True

    # -------------------------------------------------------------------------
    def update(self, current: float, rowerdata: object) -> GameInput:
        """Construit le GameInput complet à partir du Q1S et de SPACE."""

        stroke_count: int = int(getattr(rowerdata, "stroke_count", 0))
        stroke_delta: int = stroke_count - self._last_stroke_count

        if stroke_delta < 0:
            stroke_delta = 0
            self._game_cadence_filter.reset()
        self._last_stroke_count = stroke_count

        packet_interval_spm: float | None = None

        if stroke_delta > 0:
            self._last_manual_stroke_time = None
            self._manual_spm = None

            if self._last_rower_stroke_time is not None:
                interval: float = current - self._last_rower_stroke_time
                if (
                    stroke_delta == 1
                    and is_between(interval, 1.0, self.MAX_SECONDS_BETWEEN_STROKES)
                ):
                    estimated_spm: float = 60.0 / interval
                    self._estimated_rower_spm = (
                        estimated_spm
                        if is_between(estimated_spm, MIN_VALID_CADENCE, MAX_VALID_CADENCE)
                        else None
                    )
                elif stroke_delta > 1 and interval > 0.0:
                    packet_interval_spm = 60.0 * stroke_delta / interval
                    if not is_between(packet_interval_spm, MIN_VALID_CADENCE, MAX_VALID_CADENCE):
                        packet_interval_spm = None
                    self._estimated_rower_spm = None
                else:
                    self._estimated_rower_spm = None
            self._last_rower_stroke_time = current

        manual_stroke: bool = (self._manual_stroke_pending and stroke_delta == 0)
        if manual_stroke:
            if self._last_manual_stroke_time is not None:
                interval: float = current - self._last_manual_stroke_time
                if is_between(
                    interval,
                    0.0,
                    self.MAX_SECONDS_BETWEEN_STROKES,
                    strict_min= True,
                ):
                    self._manual_spm = 60.0 / interval
                else:
                    self._manual_spm = None
            self._last_manual_stroke_time = current

        if (
            self._last_manual_stroke_time is None
            or current - self._last_manual_stroke_time > self.MAX_SECONDS_BETWEEN_STROKES
        ):
            self._manual_spm = None

        if manual_stroke:
            stroke_delta = 1
            self.debug_input_used = True

        stroke_event: bool = stroke_delta > 0
        manual_spm: float = self._manual_spm or 0.0

        estimated_spm: float = (
            (self._estimated_rower_spm or 0.0)
            if (
                self._last_rower_stroke_time is not None
                and current - self._last_rower_stroke_time <= 5.0
            )
            else 0.0
        )

        measured_spm = getattr(rowerdata, "cadence", 0.0) or 0.0
        raw_spm = getattr(rowerdata, "raw_stroke_rate", 0.0) or 0.0
        filtered_raw_spm = self._game_cadence_filter.update(
            raw_spm,
            (
                getattr(rowerdata, "raw_elapsed_time", 0.0),
                getattr(rowerdata, "raw_stroke_count", 0),
                raw_spm,
            ),
        )

        manual_input_active: bool = (
            self._last_manual_stroke_time is not None
            and current - self._last_manual_stroke_time <= self.MAX_SECONDS_BETWEEN_STROKES
        )

        if manual_input_active:
            effective_spm = manual_spm
            effective_raw_spm = manual_spm
        else:
            effective_spm = resolve_game_cadence(
                raw_spm,
                measured_spm,
                estimated_spm,
                filtered_raw_spm,
            )
            if (
                effective_spm == 0.0
                and packet_interval_spm is not None
            ):
                effective_spm = packet_interval_spm

            effective_raw_spm = (
                raw_spm
                if raw_spm > 0.0
                else measured_spm
                if measured_spm > 0.0
                else estimated_spm
                if estimated_spm > 0.0
                else 0.0
            )

        if manual_input_active:
            cadence_age = (
                current - self._last_manual_stroke_time
                if manual_spm is not None
                else float("inf")
            )
        elif self._last_rower_stroke_time is not None:
            cadence_age = current - self._last_rower_stroke_time
        else:
            cadence_age = float("inf")

        self._manual_stroke_pending = False

        return GameInput(
            spm= effective_spm,
            raw_spm= effective_raw_spm,
            elapsed= getattr(rowerdata, "elapsed_time", 0.0),
            stroke_event= stroke_event,
            stroke_count= stroke_count,
            stroke_delta= stroke_delta,
            cadence_age= cadence_age,
        )

# =============================================================================
class ShortWindowCadenceFilter:
    """Filtre court de la cadence brute, échantillonné une fois par donnée Q1S distincte.

    Les ticks du Q1S arrivent environ chaque seconde. La cadence brute peut être
    plus réactive que la cadence lissée, mais présenter des valeurs isolées.
    Une médiane sur CADENCE_WINDOW_SIZE échantillons rejette certains pics isolés
    sans la latence d'une moyenne longue. Le sample_key empêche d'ajouter plusieurs
    fois la même donnée quand le widget est rafraîchi à 30 FPS entre deux paquets.
    """

    def __init__(self) -> None:

        self._samples: deque[float] = deque(maxlen= CADENCE_WINDOW_SIZE)
        self._last_sample_key: tuple[float, int, float] | None = None

    # -------------------------------------------------------------------------
    def reset(self) -> None:
        self._samples.clear()
        self._last_sample_key = None

    # -------------------------------------------------------------------------
    def update(
        self,
        raw_spm: float,
        sample_key: tuple[float, int, float],
    ) -> float | None:
        """Ajoute une nouvelle observation et renvoie la médiane si prête."""

        if sample_key != self._last_sample_key:
            self._last_sample_key = sample_key

            try:
                cadence = float(raw_spm)
            except (TypeError, ValueError):
                cadence = 0.0

            if is_between(cadence, MIN_VALID_CADENCE, MAX_VALID_CADENCE):
                # self._sample is a deque queue of maxlen= CADENCE_WINDOW_SIZE, therefore
                # it keeps the last CADENCE_WINDOW_SIZE items appended into it.
                self._samples.append(cadence)

        if len(self._samples) < CADENCE_WINDOW_SIZE:
            return None

        return float(median(self._samples))

# =============================================================================
def resolve_game_cadence(
    raw_spm: float,
    measured_spm: float,
    estimated_spm: float,
    filtered_raw_spm: float | None = None,
) -> float:
    """Choisit la meilleure source de cadence, sans correction empirique.

    Plusieurs stratégies sont disponibles pour faciliter la comparaison sur le Q1S.

    - Mode réactif : privilégie estimated_spm, calculé depuis l'intervalle entre
      les coups détectés par perf_counter. Un changement de rythme peut donc être
      pris en compte dès le coup suivant, sans attendre le lissage du rameur.
    - Mode historique : privilégie measured_spm, mais le filtre réduit la réactivité.
    - Filtrage fenêtre courte

    La cadence brute reste le dernier recours : elle a déjà présenté des écarts
    notables par rapport à la cadence réelle sur le Q1S.
    """

    if GAME_CADENCE_MODE == GameCadenceMode.RESPONSIVE: # Inutilisable
        candidates = (estimated_spm, measured_spm, raw_spm)

    elif GAME_CADENCE_MODE == GameCadenceMode.SHORT_WINDOW:
        # Tant que la fenêtre n'est pas remplie, utiliser les sources historiques.
        if filtered_raw_spm is not None:
            candidates = (filtered_raw_spm, measured_spm, estimated_spm, raw_spm)
        else:
            candidates = (measured_spm, estimated_spm, raw_spm)

    elif GAME_CADENCE_MODE == GameCadenceMode.HISTORICAL:
        candidates = (measured_spm, estimated_spm, raw_spm)

    else:
        raise ValueError(f"Unknown GAME_CADENCE_MODE: {GAME_CADENCE_MODE!r}")

    for value in candidates:
        try:
            cadence = float(value)
        except (TypeError, ValueError):
            continue

        if is_between(cadence, MIN_VALID_CADENCE, MAX_VALID_CADENCE):
            return cadence

    return 0.0

# =============================================================================
def input_cadence(game_input: GameInput) -> float | None:
    """Renvoie la première cadence valide, sinon None."""

    # La cadence est maintenue entre deux coups, mais ne doit pas rester valable
    # indéfiniment après l'arrêt du rameur. cadence_age=0 préserve la compatibilité
    # des GameInput construits directement (tests et simulations).
    if game_input.cadence_age > MAX_CADENCE_AGE_SECONDS:
        return None

    # Ne pas borner une valeur aberrante à 10 ou 40 : cela la transformerait en
    # cadence apparemment valide et pourrait déclencher une mécanique de jeu.
    for value in (game_input.spm, game_input.raw_spm):
        try:
            cadence = float(value)
        except (TypeError, ValueError):
            continue

        if is_between(cadence, MIN_VALID_CADENCE, MAX_VALID_CADENCE):
            return cadence

    return None
