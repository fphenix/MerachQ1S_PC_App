# Merach Q1S specific recalculations
#
# The Q1S has untrustable data figures. For instance the distance
# is nothing more than "5 * strokes" in meters and the Calories
# roughly are "0.1428 * strokes" kcal. Hence we will try to
# calculate the data to approach a bit more "real" figures.
# The data that we will trust/use from the Merach Q1S are:
# the time, the number of strokes and the instantaneous power.
# The powers are not perfect either, certainly not generated
# from a sensor of strength on the handle, but we need to base
# our calculations on something... We will only use the inst power
# (not the raw average).

from dataclasses import replace
from collections import deque

from setup.settings import Settings
from setup.utils import (
    calc_delta,
    calc_deltatime,
    calc_average,
    clamp_to_zero,
)

from engine.calc import (
    calc_speed_avg,
    calc_pace,
    calc_power_avg,
    calc_cadence_from_strokes,
    calc_split500,
    calc_full_split,
    calc_dist,
    calc_dist_per_stroke,
    calc_dist_per_stroke_avg,
    calc_calories,
    calc_work,
    calc_work_per_stroke,
)

from rowers.power_calibration import WorkoutPowerCalibration
from rowers.power_calib_data import PowerCalibrationContext

from workout.workout import Workout
from workout.step import WorkoutStep

# =============================================================================
class MerachQ1SCalc:

    # Frottements : Coefficient Concept2 est 2.8.
    # Peut être ajusté expérimentalement pour le Merach Q1S.
    DRAG_FACTOR: float = 2.8

    # Candence : lissage
    CADENCE_WINDOW: int = 4      # nombre de coups utilisés pour le calcul brut (ou plus précisément la taille de la fenêtre utilisée pour calculer la cadence brute)
    CADENCE_SMOOTHING: int = 3   # nombre de cadences calculées utilisées pour le lissage

    # Calories
    USE_C2_CALORIES: bool = False
    CALORIE_OFFSET: float = 300.0
    CALORIES_CALIB: float = 1.1639
    CALORIES_PER_WATT: float = 3.4

    # ------------------------------------------------------------------
    def __init__(self, settings: Settings) -> None:

        self.settings: Settings = settings

        self.power_calibration = WorkoutPowerCalibration(
            machine_scale= WorkoutPowerCalibration.POWER_SCALE
        )
        self.power_calibration_context = PowerCalibrationContext()
        self.power_calibration_workout: Workout | None = None
        self.power_calibration_workout_start_elapsed: float | None = None

        self.stroke_times = deque(maxlen= self.CADENCE_WINDOW)
        self.cadence_history = deque(maxlen= self.CADENCE_SMOOTHING)

        self.reset()

    # -------------------------------------------------------------------------
    def reset(self) -> None:

        self.distance: float = 0.0
        self.calories: float = 0.0
        self.work_j: float = 0.0
        self.work_per_stroke: float = 0.0

        self.stroke_times.clear()
        self.cadence_history.clear()

        self.cadence_avg: float = 0.0
        self.distance_per_stroke: float = 0.0
        self.dist_per_stroke_avg: float = 0.0

        self.last_strokes: int = 0

        self.splits: list[list[float]] = []

    # -------------------------------------------------------------------------
    def process(
        self,
        data: dict,
        delta_elapsed: float,
    ) -> dict:

        elapsed_time: float = float(data.get("elapsed_time", 0.0))

        #
        # Power : venant du Q1S
        #         Note: la raw power venant du Q1S est trop basse, nous devons la recalibrer
        #

        raw_power: float = float(data.get("raw_power", 0.0))
        raw_stroke_rate: float = float(
            data.get("raw_stroke_rate", 0.0)
        )

        power_calibration_context = (
            self._power_calibration_context_for_elapsed(
                elapsed_time= elapsed_time,
                raw_stroke_rate= raw_stroke_rate,
            )
        )

        p_calibration = self.power_calibration.calibrate_details( # self.power_calibration.calibrate(
            raw_power= raw_power,
            context= power_calibration_context,
        )

        self.last_calibration = p_calibration
        
        power: float = p_calibration.power

        #
        # Vitesse : recalculée à partir de power
        #

        speed: float = self._q1s_calc_speed(power, self.DRAG_FACTOR)

        # NOTE: Power's values (raw data from the Q1S machine) are weird:
        # Raw_Power is about half of Raw_Power_Avg. Hence using Raw_Power_Avg
        # to calculate values produces the same behaviour 
        # between speed and speed_avg, and between split_abg and split.
        #
        # We will recalculate speed_avg from the distance (thus from
        # speed) instead.
        # Old behaviour for speed_avg was: speed_avg = calc_speed(power_avg)

        #
        # Distance : recalculée à partir de Vitesse et delta temps
        #

        self.distance += calc_dist(speed, delta_elapsed)

        #
        # Speed average : New speed_avg recalculée à partir de
        #                 distance et temps, see NOTE above.
        #

        speed_avg: float = calc_speed_avg(self.distance, elapsed_time)

        #
        # Split (temps (s) aux 500m) : recalculé à partir de speed
        # Split Average : recalculé à partir de speed_avg
        #

        split: float = calc_split500(speed, self.settings.split_length)
        split_avg: float = calc_split500(speed_avg, self.settings.split_length)

        #
        # Pace inst (from speed) in s/m
        # Pace avg (from distance total and elapsed time) in s/m
        #

        pace_inst: float = calc_pace(speed)
        pace_avg: float = calc_pace(self.distance, elapsed_time)

        self.splits = self._q1s_update_splits_list(
            self.splits,
            distance= self.distance,
            elapsed_time= elapsed_time,
            split_length= self.settings.split_length,
        )

        #
        # Calories inst: recalculé à partir de power
        #

        calories_rate: float = self._q1s_calc_calories_rate(
            power= power,
            calo_per_w= self.CALORIES_PER_WATT,
            calo_offset= self.CALORIE_OFFSET,
            calo_calib= self.CALORIES_CALIB,
            use_c2_formula= self.USE_C2_CALORIES
        )
        self.calories += calc_calories(calories_rate, delta_elapsed)

        #
        # Cadences (Strokes per minute) : Delta, Inst et Inst lissée
        #

        stroke_count: int = int(data.get("stroke_count", 0))

        delta_strokes, cadence_inst, cadence = self._q1s_calc_cadence_inst(
            stroke_count= stroke_count,
            elapsed_time= elapsed_time,
            delta_elapsed= delta_elapsed,
        )

        #
        # Cadence average : recalculée
        #

        if elapsed_time > 0.0:
            self.cadence_avg = calc_cadence_from_strokes(
                stroke_count= stroke_count,
                elapsed_time= elapsed_time,
            )

        #
        # Distance per stroke : recalculée
        # Distance per stroke Moyenne
        #

        if delta_elapsed > 0.0 and cadence > 0.0:
            self.distance_per_stroke = calc_dist_per_stroke(
                speed= speed,
                cadence= cadence,
            )

        self.dist_per_stroke_avg = calc_dist_per_stroke_avg(
            distance= self.distance,
            stroke_count= stroke_count
        )

        #
        # Work (J) : recalculé
        #

        self.work_j += calc_work(
            power,
            delta_elapsed,
        )

        self.work_per_stroke = calc_work_per_stroke(
            work= self.work_j,
            stroke_count= stroke_count
        )

        #
        # Power average (recalculée)
        #

        power_avg: float = calc_power_avg(
            work= self.work_j, 
            total_time= elapsed_time
        )

        #
        # Valeurs calculées ajoutées/remplacées
        #

        data["delta_strokes"] = delta_strokes
        data["stroke_event"] = (delta_strokes > 0)

        data["speed"] = speed
        data["speed_avg"] = speed_avg

        data["pace_inst"] = pace_inst
        data["pace_avg"] = pace_avg

        data["distance"] = self.distance

        data["split_inst"] = split
        data["split_avg"] = split_avg
        data["splits"] = self.splits

        data["calories_rate"] = calories_rate
        data["calories"] = self.calories

        data["cadence_inst"] = cadence_inst
        data["cadence"] = cadence
        data["cadence_avg"] = self.cadence_avg

        data["distance_per_stroke"] = self.distance_per_stroke
        data["dist_per_stroke_avg"] = self.dist_per_stroke_avg

        data["work_j"] = self.work_j
        data["work_per_stroke"] = self.work_per_stroke

        data["power"] = power
        data["power_avg"] = power_avg

        data["calibration_machine_power"] = p_calibration.machine_power
        data["calibration_profile_factor"] = p_calibration.profile_factor
        data["calibration_level_factor"] = p_calibration.level_factor
        data["calibration_workout_factor"] = p_calibration.workout_factor
        data["calibration_spm_factor"] = p_calibration.spm_factor
        data["calibration_duration_factor"] = p_calibration.duration_factor
        data["calibration_final_factor"] = p_calibration.final_factor

        return data

    # -----------------------------------------------------------------------------
    # cadence instantaneous
    # Calcule la cadence instantanée à partir des quelques derniers coups
    # et applique un lissage sur les dernières valeurs.
    # on va faire la moyenne des dernières valeurs instantanées pour lisser les valeurs
    # outputs : delta_strokes, cadence_inst, cadence inst lissée sur la fenêtre
    def _q1s_calc_cadence_inst(
        self,
        stroke_count: int,
        elapsed_time: float,
        delta_elapsed: float,
    ) -> tuple[int, float, float]:

        delta_strokes: int = calc_delta(stroke_count, self.last_strokes)

        # Update the reference BEFORE any early return.
        self.last_strokes = stroke_count

        # No new stroke.
        # Keep the last known cadence instead of returning zero
        # once a cadence has already been established.
        if delta_strokes <= 0:

            if not self.cadence_history:
                return 0, 0.0, 0.0

            cadence_inst: float = self.cadence_history[-1]
            cadence: float = calc_average(self.cadence_history)

            return 0, cadence_inst, cadence

        if delta_strokes == 1:

            self.stroke_times.append(elapsed_time)

        else:

            step: float = delta_elapsed / float(delta_strokes)

            first_time: float = calc_deltatime(elapsed_time, delta_elapsed) + step

            for i in range(delta_strokes):
                self.stroke_times.append(
                    first_time + i * step
                )

        if len(self.stroke_times) < self.CADENCE_WINDOW:
            return delta_strokes, 0.0, 0.0

        delta_time: float = calc_deltatime(
            self.stroke_times[-1],
            self.stroke_times[-self.CADENCE_WINDOW],
        )

        if delta_time <= 0.0:
            return delta_strokes, 0.0, 0.0

        cadence_inst = self._q1s_calc_cadence_window(
            self.CADENCE_WINDOW - 1,
            delta_time,
        )

        self.cadence_history.append(cadence_inst)
            
        cadence = calc_average(self.cadence_history)

        return delta_strokes, cadence_inst, cadence

    # -------------------------------------------------------------------------
    def _power_calibration_context_for_elapsed(
        self,
        elapsed_time: float,
        raw_stroke_rate: float,
    ) -> PowerCalibrationContext:

        context = self.power_calibration_context

        if (
            not context.workout_enabled
            or self.power_calibration_workout is None
        ):
            return replace(
                context,
                spm= raw_stroke_rate,
            )

        if self.power_calibration_workout_start_elapsed is None:
            return replace(
                context,
                intensity= None,
                duration_seconds= 0.0,
                spm= raw_stroke_rate,
            )

        workout_elapsed: float = clamp_to_zero(
            calc_deltatime(
                elapsed_time,
                self.power_calibration_workout_start_elapsed
            )
        )

        step_info: tuple[int, float] | None = self.power_calibration_workout.find_step(
            workout_elapsed
        )

        if step_info is None:
            return replace(
                context,
                intensity= None,
                duration_seconds= 0.0,
                spm= raw_stroke_rate,
            )

        step_index, step_elapsed = step_info
        step: WorkoutStep = self.power_calibration_workout.steps[step_index]

        return replace(
            context,
            intensity= step.intensity,
            duration_seconds= step_elapsed,
            spm= raw_stroke_rate,
        )

    # -------------------------------------------------------------------------
    def set_power_calibration_context(
        self,
        context: PowerCalibrationContext,
    ) -> None:
        
        self.power_calibration_context = context

    # -----------------------------------------------------------------------------
    def set_power_calibration_workout(
        self,
        workout: Workout | None,
        start_elapsed: float | None = None,
    ) -> None:

        self.power_calibration_workout = workout
        self.power_calibration_workout_start_elapsed = (
            start_elapsed if workout is not None else None
        )

    # -------------------------------------------------------------------------
    def set_power_calibration_workout_start_elapsed(
        self,
        elapsed_time: float,
    ) -> None:

        if self.power_calibration_workout is not None:
            self.power_calibration_workout_start_elapsed = clamp_to_zero(
                float(elapsed_time)
            )


    # =========================================================================
    # Below are calculation methods that are specific to the Q1S, hence in here
    # rather than in calc.py
    # =========================================================================

    # -----------------------------------------------------------------------------
    # speed (m/s) = (power / drag_factor)^(1/3)
    # power in Watts
    # Works for speed instantaneous (using power inst).
    # (It could also work for speed_avg based on power_avg, but since
    # Raw_Power_Avg from the Q1S can't be trusted, we will recalculate
    # speed_avg separately)
    @staticmethod
    def _q1s_calc_speed(power: float, drag: float) -> float:
        
        return (
            (power / drag) ** (1.0 / 3.0)
            if power > 0.0
            else 0.0
        )

    # -----------------------------------------------------------------------------
    # calories inst
    # Formule Concept2:
    # calories_per_second (kcal/s) = ((4 * power / 1.1639) + offset) / 3600
    # power in Watts
    # Note : due to the offset, the resulting value is non-null even when
    #        power is 0. You may want to rework that formulae to sort this out.
    @staticmethod
    def _q1s_calc_calories_rate(
        power: float,
        calo_per_w:float,
        calo_offset:float,
        calo_calib:float,
        use_c2_formula:bool = False
    ) -> float:

        if use_c2_formula:
            return ((4.0 * power / calo_calib) + calo_offset) / 3600.0
        else:
            return (calo_per_w * power) / 3600.0

    # -----------------------------------------------------------------------------
    # Cadence (strokes per minute) = 60 * nb_strokes / time
    # stroke_count is a number, delta_t in s and "*60" to get minutes
    # Here is is used to get the smoothed cadence inst on a filtering window (last
    # few values (a mini average to filter the noisy real inst cadence)
    # It works for a "real" cadence instantaneous (but see _q1s_calc_cadence_inst for
    # a smoothed calculation) or for cadence average (using respectively delta_N 
    # and delta_t OR N and time)
    @staticmethod
    def _q1s_calc_cadence_window(
        stroke_count: int,
        delta_t: float
    ) -> float:

        return calc_cadence_from_strokes(stroke_count, delta_t)

    # --------------------------------------------------------
    # Splits List
    # --------------------------------------------------------
    @staticmethod
    def _q1s_update_splits_list(
        splits_list: list[list[float]],
        distance: float,
        elapsed_time: float,
        split_length: float,
    ) -> list[list[float]]:

        completed_splits: list[list[float]] = [
            split
            for split in splits_list
            if split[0] >= split_length
        ]

        completed_distance: float = (
            len(completed_splits) * split_length
        )
        completed_time: float = sum(
            split[1]
            for split in completed_splits
        )

        current_distance: float = calc_delta(distance, completed_distance)
        current_time: float = calc_deltatime(elapsed_time, completed_time)

        if current_distance <= 0.0:
            return splits_list

        # Création du premier split courant.
        if not splits_list or splits_list[-1][0] >= split_length:
            splits_list.append(
                [current_distance, current_time]
            )
        else:
            # Seul le split courant est modifié.
            splits_list[-1][0] = current_distance
            splits_list[-1][1] = current_time

        # Un paquet peut exceptionnellement franchir
        # plusieurs fois SPLIT_LENGTH.
        while current_distance >= split_length:

            segment_time = calc_full_split(
                distance= current_distance,
                time= current_time,
                split_length= split_length,
            )

            # Le split courant devient définitif.
            splits_list[-1][0] = split_length
            splits_list[-1][1] = segment_time

            current_distance = calc_delta(current_distance, split_length)
            current_time = calc_deltatime(current_time, segment_time)

            if current_distance <= 0.0:
                break

            # Nouveau split courant.
            splits_list.append(
                [current_distance, current_time]
            )

        return splits_list
