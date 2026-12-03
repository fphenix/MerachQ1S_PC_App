import math

from setup.utils import (
    clamp_between,
    clamp_to_zero,
    interpolate,
)
from setup.constants import (
    MIN_PROFILE_WEIGHT, MAX_PROFILE_WEIGHT,
    MIN_PROFILE_HEIGHT, MAX_PROFILE_HEIGHT,
    DEFAULT_PROFILE_NORM_LEVEL,
)

from rowers.power_calib_data import (
    PowerCalibrationContext,
    PowerCalibrationResult
)

# ==============================================================================
class WorkoutPowerCalibration:
    """Converts Q1S machine power into a workout/profile-aware power."""

    # Power : le raw_power venant du Q1S semble beaucoup trop bas (30-35 au lieu
    # de 90-120W!). On va le calibrer grâce à cette valeur:
    POWER_SCALE: float = 3.6

    MAX_RECALIBRATION_FACTOR: float = 2.00

    # ------------------------------------------------------------------
    def __init__(self, machine_scale: float = POWER_SCALE) -> None:

        self.machine_scale: float = machine_scale

    # ------------------------------------------------------------------
    # Ancienne interface qui ne sort que power
    # calibrate_details est utilisée à la place pour logger tous les facteurs.
    def calibrate(
        self,
        raw_power: float,
        context: PowerCalibrationContext,
    ) -> float:

        return self.calibrate_details(
            raw_power,
            context,
        ).power

    # ------------------------------------------------------------------
    def calibrate_details(
        self,
        raw_power: float,
        context: PowerCalibrationContext,
    ) -> PowerCalibrationResult:

        rawpower: float = clamp_to_zero(float(raw_power))

        if raw_power == 0.0:
            return PowerCalibrationResult(
                machine_power= 0.0,
                profile_factor= 1.0,
                level_factor= 1.0,
                workout_factor= 1.0,
                spm_factor= 1.0,
                duration_factor= 1.0,
                final_factor= 1.0,
                power= 0.0,
            )

        # Suppression de l'effet SPM artificiel du Q1S
        if context.spm_correction_enabled:

            rawpower = self._remove_q1s_spm_effect(
                raw_power= rawpower,
                spm= context.spm,
            )
        
        machine_power: float = rawpower * self.machine_scale

        factor_profile: float = 1.0
        factor_level: float = 1.0
        factor_workout: float = 1.0
        factor_spm: float = 1.0
        factor_duration: float = 1.0

        # If selected (settings), calibrate the power based on the Profile info.
        if context.profile_enabled:
            
            factor_profile = self._profile_factor(context)
            factor_level = self._level_factor(context.level_norm)

        # Correction based on Cadence
        if context.spm_correction_enabled:

            factor_spm = self._spm_factor(context.spm)

        # If selected (settings), calibrate the power based on the Workout phases.
        if (
            context.workout_enabled
            and context.intensity is not None
        ):
            factor_workout = self._workout_factor(context)

            if context.duration_correction_enabled:

               factor_duration = self._duration_factor(
                    context.duration_seconds,
                    context.intensity,
                )

        factor: float = (
            factor_profile
            * factor_level
            * factor_spm
            * factor_workout
            * factor_duration
        )

        factor = clamp_between(
            factor,
            0.0,
            self.MAX_RECALIBRATION_FACTOR
        )
 
        power: float = machine_power * factor

        return PowerCalibrationResult(
            machine_power= machine_power,
            profile_factor= factor_profile,
            level_factor= factor_level,
            workout_factor= factor_workout,
            spm_factor= factor_spm,
            duration_factor= factor_duration,
            final_factor= factor,
            power= power,
        )

    '''
    # -----------------------------------------------------------------------------
    # Evidence-backed reference points used by the first version of the model.
    #
    # Jensen/World Rowing reports mean power ratios relative to 2k power for elite
    # rowers: ~76% (60 min), ~85% (6k), 100% (2k), ~153% (60 s), ~173% (10 s).
    # These are deliberately kept here, in one place, so the model can be tuned
    # without touching the Q1S calculator.
    DURATION_POWER_RATIOS: tuple[float, float] = (
        (10.0, 1.73),
        (60.0, 1.53),
        (120.0, 1.30),
        (300.0, 1.10),
        (600.0, 1.00),
        (3600.0, 0.76),
    )

    DURATION_INTENSITY_EXPONENTS: dict[str, float] = {
        "R": 0.0,
        "E": 0.0,
        "N": 0.0,
        "F": 0.5,
        "M": 1.0,
    }
    '''

    # ------------------------------------------------------------------
    @staticmethod
    def _duration_factor(
        duration_seconds: float,
        intensity: str | None,
    ) -> float:
        """
        Nous allons neutraliser ce facteur pour le moment car
        il semble surestimer la puissance.
        """
        return 1.0

        '''
        """
        Facteur de durée dépendant de l'intensité du workout.

        La durée correspond au temps déjà écoulé dans l'étape.

        R/E/N : pas de correction.
        F     : correction intermédiaire.
        M     : correction complète.
        """

        if intensity is None:
            return 1.0

        intensity = intensity.upper()

        exponent = (
            WorkoutPowerCalibration
            .DURATION_INTENSITY_EXPONENTS
            .get(intensity, 0.0)
        )

        if exponent == 0.0:
            return 1.0

        duration_ratio = (
            WorkoutPowerCalibration.duration_reference_ratio(
                duration_seconds
            )
        )

        return duration_ratio ** exponent
        '''
    '''
    # ------------------------------------------------------------------
    @staticmethod
    def duration_reference_ratio(duration_seconds: float) -> float:
        """Return expected power relative to 2k power for a given duration."""

        duration: float = clamp_to_min(float(duration_seconds), 10.0)

        points = WorkoutPowerCalibration.DURATION_POWER_RATIOS

        if duration <= points[0][0]:
            return points[0][1]

        for (t0, r0), (t1, r1) in zip(points, points[1:]):
            if duration <= t1:
                # Interpolate in log(duration), which gives a smooth power-
                # duration transition without arbitrary discontinuities.
                x0 = 0.0 if t0 <= 0 else __import__("math").log(t0)
                x1 = __import__("math").log(t1)
                x = __import__("math").log(duration)

                return interpolate(x, x0, r0, x1, r1)

        return points[-1][1]
    '''

    # -----------------------------------------------------------------------------
    # Workout intensity is interpreted as the intended effort relative to the
    # duration-based reference power.  R/E are recovery/easy work, N is the
    # reference effort, F is hard work and M is maximal/very hard work.
    # These are deliberately modest multipliers: the duration model supplies the
    # physiological scale, while the workout intensity moves around it.
    INTENSITY_FACTORS: dict[str, float] = {
        "R": 0.30,
        "E": 0.50,
        "N": 1.00, # ref
        "F": 1.50,
        "M": 1.60,
    }

    # ------------------------------------------------------------------
    @staticmethod
    def _workout_factor(context: PowerCalibrationContext) -> float:
        """
        Facteur de calibration lié à l'intensité demandée
        par l'étape courante du workout.

        La durée et le SPM ne sont pas utilisés ici.
        """

        if (
            not context.workout_enabled
            or context.intensity is None
        ):
            return 1.0

        intensity: str = context.intensity.upper()

        return WorkoutPowerCalibration.INTENSITY_FACTORS.get(
            intensity,
            1.0,
        )

    # ------------------------------------------------------------------
    REFERENCE_SPM: float = 24.0 # Stroke per minute
    SPM_FACTOR_EXPONENT: float = 0.30

    # ------------------------------------------------------------------
    @staticmethod
    def _remove_q1s_spm_effect(
        raw_power: float,
        spm: float,
    ) -> float:
        """
        Supprime la dépendance artificielle du RawPower Q1S
        vis-à-vis de la cadence.

        Le Q1S produit expérimentalement une puissance presque
        proportionnelle au SPM. On ramène donc la puissance à
        une cadence de référence de 24 SPM.

        La correction physiologique liée au SPM sera appliquée
        séparément plus tard.
        """

        _rawpower: float = clamp_to_zero(float(raw_power))
        _spm: float = float(spm)

        if _rawpower <= 0.0 or _spm <= 0.0:
            return _rawpower

        return _rawpower * (
            WorkoutPowerCalibration.REFERENCE_SPM / _spm
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _spm_factor(spm: float) -> float:
        """
        Correction physiologique liée à la cadence.

        Le Q1S ayant déjà été corrigé de sa dépendance artificielle
        RawPower <-> SPM, cette correction représente uniquement
        l'effet physiologique de la cadence sur l'effort.

        La référence est 24 SPM.
        """

        _spm: float = float(spm)

        if _spm <= 0.0:
            return 1.0

        return (
            _spm / WorkoutPowerCalibration.REFERENCE_SPM
        ) ** WorkoutPowerCalibration.SPM_FACTOR_EXPONENT

    # ------------------------------------------------------------------
    # PROFILE
    #
    # The profile describes physical potential, not training status.
    #
    # Reference profile:
    #   age    = 40 years
    #   height = 180 cm
    #   weight = 75 kg
    #   sex    = male
    #
    # Height and body mass are associated with rowing performance in
    # anthropometric studies. The exponents below are deliberately
    # conservative because those studies do not provide a universal
    # adult "watts = f(height, weight)" equation.
    #
    # BMI is calculated from height and weight, but is NOT given a second
    # independent multiplier: doing so would double-count information
    # already present in height and weight.
    #
    # Sex factor is also deliberately moderate. Differences observed
    # between men and women are substantially reduced when comparing
    # athletes with similar fat-free mass / aerobic capacity.
    # ------------------------------------------------------------------

    # -----------------------------------------------------------------------------
    # Points issus de la relation observée dans Seiler et al. pour le paramètre age.
    # Le modèle reste continu entre les points.
    AGE_RATIOS: list[tuple[float, float]] = [
        (24.0, 1.000),
        (50.0, 0.923),
        (74.0, 0.776),
    ]

    PROFILE_REFERENCE_AGE: float = 40.0 # years-old

    # ------------------------------------------------------------------
    # OLD CALCULATION WAS:
    #    # Age: Seiler et al. reported approximately 3% power loss per decade
    #    # from 24-50 and ~7% per decade from 50-74 in indoor-rowing data.
    #    age = clamp_to_min(18.0, float(context.age), 18.0)
    #    if age > 24.0:
    #        if age <= 50.0:
    #            factor *= pow(0.97, (age - 24.0) / 10.0)
    #        else:
    #            factor *= pow(0.97, 2.6) * pow(0.93, (age - 50.0) / 10.0)
    # NEW CALCULATION IS:
    @staticmethod
    def _age_factor(age: float) -> float:

        _age: float = clamp_between(float(age), 24.0, 90.0)

        for (a0, f0), (a1, f1) in zip(
            WorkoutPowerCalibration.AGE_RATIOS,
            WorkoutPowerCalibration.AGE_RATIOS[1:]
        ):
            if _age <= a1:
                return interpolate(_age, a0, f0, a1, f1)

        return WorkoutPowerCalibration.AGE_RATIOS[-1][1]

    # ------------------------------------------------------------------
    PROFILE_REFERENCE_HEIGHT: float = 180.0 # centimeters
    HEIGHT_EXPONENT: float = 0.35

    # ------------------------------------------------------------------
    # Coefficient volontairement conservateur dans cette V1 :
    # les études démontrent l'association taille/performance,
    # mais ne fournissent pas une loi adulte universelle
    # "watts = f(taille)" utilisable telle quelle. Référence = 180 cm.
    @staticmethod
    def _height_factor(height_cm: float) -> float:

        height: float = clamp_between(
            float(height_cm),
            MIN_PROFILE_HEIGHT,
            MAX_PROFILE_HEIGHT
        )

        reference: float = WorkoutPowerCalibration.PROFILE_REFERENCE_HEIGHT # cm
        exponent: float = WorkoutPowerCalibration.HEIGHT_EXPONENT

        return (height / reference) ** exponent

    # ------------------------------------------------------------------
    PROFILE_REFERENCE_WEIGHT: float = 75.0 # kg
    WEIGHT_EXPONENT: float = 0.23

    # ------------------------------------------------------------------
    # Body-mass scaling: rowing-ergometer performance has been modelled
    # with a mass exponent around 0.23. Keep it normalized to 75 kg.
    @staticmethod
    def _weight_factor(weight_kg: float) -> float:

        weight: float = clamp_between(
            float(weight_kg),
            MIN_PROFILE_WEIGHT,
            MAX_PROFILE_WEIGHT
        )

        reference: float = WorkoutPowerCalibration.PROFILE_REFERENCE_WEIGHT # kg
        exponent: float = WorkoutPowerCalibration.WEIGHT_EXPONENT

        return (weight / reference) ** exponent

    # ------------------------------------------------------------------
    FEMALE_FACTOR: float = 0.90

    # ------------------------------------------------------------------
    # OLD CALCULATION WAS:    
    #    # Sex: the 2003 rowing study found roughly a 9-10% slower 2k time for
    #    # women at similar height/mass. Convert speed ratio to power ratio:
    #    # power is approximately proportional to speed^3.
    #    if not context.is_male: # if Female
    #        factor *= 0.73
    # NEW CALCULATION IS:
    @staticmethod
    def _sex_factor(is_male: bool) -> float:

        return 1.00 if is_male else WorkoutPowerCalibration.FEMALE_FACTOR

    # ------------------------------------------------------------------
    PROFILE_FACTOR_MIN: float = 0.55
    PROFILE_FACTOR_MAX: float = 1.30

    # ------------------------------------------------------------------
    @staticmethod
    def _profile_factor(context: PowerCalibrationContext) -> float:
        """
        Physical potential associated with the user profile.

        The result is normalized to 1.0 for the reference profile:
            40 years / 180 cm / 75 kg / male.

        Training level is deliberately NOT included here.
        """

        factor_age: float = WorkoutPowerCalibration._age_factor(
            float(context.age)
        )
        age_reference: float = WorkoutPowerCalibration._age_factor(
            WorkoutPowerCalibration.PROFILE_REFERENCE_AGE
        )

        factor_height: float = WorkoutPowerCalibration._height_factor(
            float(context.height_cm)
        )
        height_reference: float = WorkoutPowerCalibration._height_factor(
            WorkoutPowerCalibration.PROFILE_REFERENCE_HEIGHT
        )

        factor_weight: float = WorkoutPowerCalibration._weight_factor(
            float(context.weight_kg)
        )
        weight_reference: float = WorkoutPowerCalibration._weight_factor(
            WorkoutPowerCalibration.PROFILE_REFERENCE_WEIGHT
        )

        factor_sex: float = WorkoutPowerCalibration._sex_factor(
            is_male= context.is_male
        )
 
        profile_factor: float = (
            (factor_age / age_reference)
            * (factor_height / height_reference)
            * (factor_weight / weight_reference)
            * factor_sex
        )

        return clamp_between(
            profile_factor,
            WorkoutPowerCalibration.PROFILE_FACTOR_MIN,
            WorkoutPowerCalibration.PROFILE_FACTOR_MAX
        )

    # ------------------------------------------------------------------
    # TRAINING LEVEL
    #
    # Unlike age/height/weight/sex, there is no universal published
    # conversion from "beginner/intermediate/advanced" to watts.
    #
    # We therefore use a smooth sigmoid rather than arbitrary linear
    # steps. The values below are V1 tuning parameters and are expected
    # to be refined against real users / C2 reference data.
    #
    # The curve deliberately has:
    #   - little change at very low levels,
    #   - its strongest progression in the middle,
    #   - diminishing returns at high levels.
    # ------------------------------------------------------------------

    LEVEL_SIGMOID_LOW: float = 0.72
    LEVEL_SIGMOID_HIGH: float = 1.28
    LEVEL_SIGMOID_CENTER: float = 0.50
    LEVEL_SIGMOID_STEEPNESS: float = 6.0

    # ------------------------------------------------------------------
    @staticmethod
    def _sigmoid(value: float) -> float:

        sigmoid_low: float = WorkoutPowerCalibration.LEVEL_SIGMOID_LOW
        sigmoid_high: float = WorkoutPowerCalibration.LEVEL_SIGMOID_HIGH
        sigmoid_steep: float = WorkoutPowerCalibration.LEVEL_SIGMOID_STEEPNESS
        sigmoid_center: float = WorkoutPowerCalibration.LEVEL_SIGMOID_CENTER

        return (
            sigmoid_low 
            + (
                ( sigmoid_high - sigmoid_low )
                / (
                    1.0
                    + math.exp(
                        -sigmoid_steep * ( value - sigmoid_center )
                    )
                )
            )
        )

    # ------------------------------------------------------------------
    # The application level is retained in the context, but is not yet
    # converted into a fixed power multiplier. British Rowing uses
    # beginner/intermediate/advanced mainly to describe training status,
    # not universal wattage classes. A fixed multiplier here would be an
    # arbitrary assumption.
    @staticmethod
    def _level_factor(level: float) -> float:

        _level: float = clamp_between(float(level), 0.0, 1.0)

        # The application's reference level is 0.33.
        # Normalize it to exactly 1.0.
        reference: float = WorkoutPowerCalibration._sigmoid(
            DEFAULT_PROFILE_NORM_LEVEL
        )

        return WorkoutPowerCalibration._sigmoid(_level) / reference
