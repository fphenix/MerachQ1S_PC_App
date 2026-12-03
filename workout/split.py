from setup.settings import Settings
from setup.utils import (
    clamp_to_zero,
    clamp_between,
    calc_deltatime,
    calc_delta,
)

from engine.calc import calc_full_split

from workout.workout import Workout
from workout.split_data import WorkoutSplit

# =============================================================================
class WorkoutSplitCalculator:

    def __init__(self, settings: Settings) -> None:

        self.settings: Settings = settings

        self.reset()

    # -------------------------------------------------------------------------
    def reset(self, workout: Workout | None = None) -> None:

        self.workout: Workout | None = workout

        self.splits: list[WorkoutSplit] = []

        self.current_step: int | None = None

        self._step_start_elapsed: float = 0.0
        self._step_start_distance: float = 0.0
        
        self._previous_elapsed: float | None = None
        self._previous_distance: float | None = None

    # -------------------------------------------------------------------------
    def start(self, distance: float) -> None:

        self.current_step = 0

        self._step_start_elapsed = 0.0
        self._step_start_distance = clamp_to_zero(distance)

        self._previous_elapsed = 0.0
        self._previous_distance = self._step_start_distance

        self._ensure_split(0)

    # -------------------------------------------------------------------------
    def update(
        self,
        workout_elapsed: float,
        distance: float,
    ) -> None:

        if self.workout is None:
            return

        if not self.workout.steps:
            return

        workout_elapsed = clamp_to_zero(workout_elapsed)

        distance = clamp_to_zero(distance)

        step_info: tuple = self.workout.find_step(
            workout_elapsed
        )

        if step_info is None:
            return

        step_index, _step_elapsed = step_info

        # -------------------------------------------------------------
        # Première donnée
        # Sécurité : si le calculateur n'a pas été démarré explicitement.
        # -------------------------------------------------------------

        if self.current_step is None:

            self.start(
                distance,
            )

        # -------------------------------------------------------------
        # Un ou plusieurs steps ont été franchis.
        # -------------------------------------------------------------

        while self.current_step < step_index:

            step_duration = self.workout.steps[
                self.current_step
            ].duration_seconds

            boundary_elapsed = (
                self._step_start_elapsed
                + step_duration
            )

            boundary_distance: float = (
                self._interpolate_distance(
                    boundary_elapsed,
                    distance,
                    workout_elapsed,
                )
            )

            self._update_split(
                self.current_step,
                calc_deltatime(boundary_elapsed, self._step_start_elapsed),
                calc_delta(boundary_distance, self._step_start_distance),
            )

            # Nouveau step
            self.current_step += 1

            self._ensure_split(
                self.current_step
            )

            self._step_start_elapsed = boundary_elapsed

            self._step_start_distance = boundary_distance

        # -------------------------------------------------------------
        # Step courant
        # -------------------------------------------------------------

        current = self.current_step

        current_step = self.workout.steps[current]

        elapsed = calc_deltatime(
            workout_elapsed, self._step_start_elapsed
        )

        elapsed = min(
            elapsed,
            current_step.duration_seconds,
        )

        current_distance = clamp_to_zero(
            calc_delta(distance, self._step_start_distance)
        )

        self._update_split(
            index= current,
            elapsed= elapsed,
            distance= current_distance,
        )

        # -------------------------------------------------------------
        # Mémorise la dernière mesure pour l'interpolation.
        # -------------------------------------------------------------

        self._previous_elapsed = workout_elapsed

        self._previous_distance = distance

    # -------------------------------------------------------------------------
    def update_samples(
        self,
        samples: list[tuple[int, float, float]],
        workout_start_elapsed: float,
    ) -> None:

        for _, model_elapsed, distance in samples:
            workout_elapsed = calc_deltatime(
                model_elapsed,
                workout_start_elapsed,
            )

            self.update(
                workout_elapsed= workout_elapsed,
                distance= distance,
            )

    # -------------------------------------------------------------------------
    def _ensure_split(
        self,
        index: int,
    ) -> None:

        while len(self.splits) <= index:

            self.splits.append(
                WorkoutSplit()
            )

    # -------------------------------------------------------------------------
    def _update_split(
        self,
        index: int,
        elapsed: float,
        distance: float,
    ) -> None:

        split: WorkoutSplit = self.splits[index]

        split.elapsed = clamp_to_zero(elapsed)

        split.distance = clamp_to_zero(distance)

        if split.distance > 0.0:

            split.value = calc_full_split(
                distance= split.distance,
                time= split.elapsed,
                split_length= self.settings.split_length,
            )

        else:

            split.value = 0.0

    # -------------------------------------------------------------------------
    def _interpolate_distance(
        self,
        target_elapsed: float,
        current_distance: float,
        current_elapsed: float,
    ) -> float:

        if (
            self._previous_elapsed is None
            or self._previous_distance is None
        ):
            return current_distance

        delta_elapsed: float = calc_deltatime(
            current_elapsed, self._previous_elapsed
        )

        if delta_elapsed <= 0.0:
            return current_distance

        ratio: float = calc_deltatime(
            target_elapsed, self._previous_elapsed
        ) / delta_elapsed

        ratio = clamp_between(
            ratio,
            0.0,
            1.0,
        )

        return (
            self._previous_distance
            + calc_delta(
                current_distance, self._previous_distance
            ) * ratio
        )
