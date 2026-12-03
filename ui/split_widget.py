from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QSizePolicy,
    QLayout,
    QHBoxLayout,
    QVBoxLayout,
    QScrollArea,
    QWidget,
)

from setup.settings import Settings
from setup.lang import get_text
from setup.utils import (
    format_split, format_time,
    clamp_to_zero,
    clamp_to_max,
    clamp_between,
)
from setup.constants import (
    TITLE_FONT,
    DEFAULT_SPLIT_LENGTH,
    WIDGET_TITLE_FONT_SIZE,
    SPLIT_LIST_FONT_SIZE,
    SPLIT_MODES_500M,
    SPLIT_MODES_WORKOUT,
)

from engine.calc import calc_full_split

from workout.workout import Workout
from workout.split_data import WorkoutSplit

# =============================================================================
class SplitListWidget(QFrame):
    """
    Affiche la liste des splits de la séance.

    Le dernier élément représente le split en cours.
    """

    ROWS_PER_COLUMN: int = 6

    # -------------------------------------------------------------------------
    def __init__(
        self,
        title: str,
        settings: Settings | None = None,
    ) -> None:

        super().__init__()

        self.setFrameShape(QFrame.Box)
        self.setLineWidth(2)

        self.settings: Settings = settings
        self.title: str = title

        self.split_length: float = (
            self.settings.split_length
            if self.settings is not None
            else DEFAULT_SPLIT_LENGTH
        )

        # True tant que l'utilisateur n'a pas repris le contrôle
        # de la scrollbar.
        self._follow_tail: bool = True

        self._display_mode: str | None = None
        self._last_workout_step: int | None = None
        self._split_labels: list = []
        self._split_columns: list[QWidget] = []

        # QTimer
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.timeout.connect(
            self._callback_scroll_to_target
        )

        self._create_ui()

        self.set_splits([])

    # ------------------------------------------------------------------
    def _create_ui(self) -> None:

        # List Font
        self._list_font = QFont(TITLE_FONT, SPLIT_LIST_FONT_SIZE)
        self._list_font.setBold(True)

        # ---------------------------------------------------------------------
        # Titre
        # ---------------------------------------------------------------------

        self.title_label = QLabel(self.title)
        self.title_label.setAlignment(Qt.AlignCenter)

        title_font = QFont(TITLE_FONT, WIDGET_TITLE_FONT_SIZE)
        title_font.setBold(True)
        self.title_label.setFont(title_font)

        # ---------------------------------------------------------------------
        # Widget contenu du QScrollArea
        # ---------------------------------------------------------------------

        self.content = QWidget()

        self.content_layout = QHBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(20)
        self.content_layout.setAlignment(
            Qt.AlignLeft | Qt.AlignTop
        )

        # Très important pour que la taille du contenu soit calculée
        # à partir de celle des colonnes.
        self.content_layout.setSizeConstraint(
            QLayout.SetMinAndMaxSize
        )

        # ---------------------------------------------------------------------
        # Scroll area
        # ---------------------------------------------------------------------

        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)

        self.scroll.setWidgetResizable(True)

        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAsNeeded
        )

        self.scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )

        self.scroll.setAlignment(
            Qt.AlignLeft | Qt.AlignTop
        )

        self.scroll.setWidget(self.content)

        # ------------------------------------------------------------------
        # Détection d'une intervention utilisateur
        # ------------------------------------------------------------------
        scrollbar = self.scroll.horizontalScrollBar()

        scrollbar.sliderPressed.connect(
            self._callback_stop_following
        )

        scrollbar.sliderReleased.connect(
            self._callback_check_following
        )

        # ---------------------------------------------------------------------
        # Layout principal
        # ---------------------------------------------------------------------

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(5)

        layout.addWidget(self.title_label)
        layout.addWidget(self.scroll, 1)

    # ----------------------------------------------------------------------
    def _callback_stop_following(self) -> None:
        """
        L'utilisateur commence à manipuler la scrollbar.

        On arrête immédiatement le suivi automatique.
        """

        self._follow_tail = False

    # ----------------------------------------------------------------------
    def _callback_check_following(self) -> None:
        """
        Si l'utilisateur relâche la scrollbar tout à droite,
        on considère qu'il souhaite reprendre le suivi automatique.
        """

        scrollbar = self.scroll.horizontalScrollBar()

        if scrollbar.value() >= scrollbar.maximum():
            self._follow_tail = True

    # ----------------------------------------------------------------------
    def _callback_scroll_to_target(self) -> None:
        """Positionne la vue sur le dernier split."""

        if not self._follow_tail:
            return

        if self._scroll_target_index is None:
            return

        self.content_layout.activate()
        self.content.adjustSize()

        column_index: int = (
            self._scroll_target_index
            // self.ROWS_PER_COLUMN
        )

        if column_index >= len(self._split_columns):
            return

        column: QWidget = self._split_columns[column_index]

        x: int = column.geometry().left()

        scrollbar = self.scroll.horizontalScrollBar()

        scrollbar.setValue(
            clamp_to_max(
                x,
                scrollbar.maximum()
            )
        )

    # ----------------------------------------------------------------------
    def _clear_content(self) -> None:

        while self.content_layout.count():

            item = self.content_layout.takeAt(0)
            widget: QWidget = item.widget()

            if widget is not None:
                widget.deleteLater()

        self._split_labels.clear()
        self._split_columns.clear()

    # -------------------------------------------------------------------------
    def _ensure_label_count(self, count: int) -> None:

        while len(self._split_labels) < count:

            index: int = len(self._split_labels)
            column_index: int = index // self.ROWS_PER_COLUMN

            if column_index == len(self._split_columns):

                column: QWidget = QWidget()

                column_layout = QVBoxLayout(column)
                column_layout.setContentsMargins(0, 0, 0, 0)
                column_layout.setSpacing(0)
                column_layout.setAlignment(
                    Qt.AlignLeft | Qt.AlignTop
                )

                self.content_layout.addWidget(
                    column,
                    alignment= Qt.AlignLeft | Qt.AlignTop,
                )

                self._split_columns.append(column)

            else:

                column = self._split_columns[column_index]
                column_layout = column.layout()

            label = QLabel()
            label.setFont(self._list_font)
            label.setWordWrap(False)
            label.setSizePolicy(
                QSizePolicy.Fixed,
                QSizePolicy.Fixed,
            )

            column_layout.addWidget(
                label,
                alignment= Qt.AlignLeft | Qt.AlignTop,
            )

            self._split_labels.append(label)

    # -------------------------------------------------------------------------
    def _set_lines(
        self,
        lines: list[str],
        update_from: int = 0,
        mode: str | None = None,
        target_index: int | None = None,
    ) -> None:

        new_count: int = len(lines)

        mode_changed: bool = (mode != self._display_mode)

        self._display_mode = mode

        # Première vraie liste après "--".
        if new_count > 0 and not self._split_labels:
            mode_changed = True

        # Rien à afficher.
        if new_count == 0:

            self._clear_content()

            self._follow_tail = True
            self._scroll_target_index = None

            label = QLabel("--")
            label.setFont(self._list_font)

            self.content_layout.addWidget(
                label,
                alignment= Qt.AlignLeft | Qt.AlignTop,
            )

            return

        # Changement de mode :
        # on reconstruit et on reprend le suivi automatique.
        if mode_changed:

            self._clear_content()

            self._follow_tail = True
            update_from = 0

        # La liste a diminué :
        # reconstruction complète.
        elif new_count < len(self._split_labels):

            self._clear_content()

            update_from = 0

        # Création des labels manquants.
        self._ensure_label_count(new_count)

        update_from = clamp_to_zero(
            min(update_from, new_count - 1)
        )

        for index in range(
            update_from,
            new_count,
        ):
            self._split_labels[index].setText(
                lines[index]
            )

        # Élément qui doit être placé à gauche
        # lors du suivi automatique.
        if target_index is None:
            target_index = new_count - 1

        self._scroll_target_index = clamp_to_zero(
            min(target_index, new_count - 1)
        )

        # Mise à jour différée : Qt doit avoir terminé
        # le recalcul des géométries du contenu.
        if self._follow_tail:
            self._scroll_timer.start(0)

    # -------------------------------------------------------------------------
    def set_splits(
        self,
        splits: list[list[float]],
    ) -> None:

        old_count: int = len(self._split_labels)
        new_count: int = len(splits)

        if new_count == 0:
            self._last_workout_step = None
            self._set_lines(
                [],
                mode= SPLIT_MODES_500M,
            )
            return

        lines: list[str] = []

        for index, (distance, elapsed) in enumerate(
            splits,
            start= 1,
        ):

            split: float = calc_full_split(
                distance= distance,
                time= elapsed,
                split_length= self.split_length,
            )

            suffix: str = (
                get_text("SPLIT_CURRENT")
                if index == new_count
                else ""
            )

            lines.append(
                f"{index:>2}.  "
                f"{distance:>5.0f} m  "
                f"{format_split(split)}"
                f"{suffix}"
            )

        # Même nombre : seul le dernier change.
        #
        # Nouvelle ligne : l'ancien dernier perd "en cours"
        # et le nouveau dernier devient courant.
        update_from: int = clamp_to_zero(old_count - 1)

        self._set_lines(
            lines,
            update_from= update_from,
            mode= SPLIT_MODES_500M,
            target_index= new_count - 1,
        )

    # ----------------------------------------------------------------------
    def set_workout_splits(
        self,
        workout: Workout,
        splits: list[WorkoutSplit],
        current_step: int | None,
    ) -> None:

        lines: list[str] = []

        for index, step in enumerate(
            workout.steps,
        ):

            # ----------------------------------------------------------
            # Step futur
            # ----------------------------------------------------------

            if current_step is None or index > current_step:

                lines.append(
                    f"{index + 1:>2}.  "
                    f"{'0:00':>5}   "
                    f"{'-':>5}   "
                    f"{'--:--':>5}  "
                    f"{format_time(step.duration_seconds):>5}"
                )

                continue

            # ----------------------------------------------------------
            # Données du step
            # ----------------------------------------------------------

            if index < len(splits):

                split: WorkoutSplit = splits[index]

                elapsed: float = split.elapsed
                distance: float = split.distance
                value: float = split.value

            else:

                elapsed = 0.0
                distance = 0.0
                value = 0.0

            elapsed_text: str = format_time(
                elapsed
            )

            if distance > 0.0:

                distance_text: str = f"{distance:.0f} m"
                split_text: str = format_split(value)

            else:

                distance_text = "-"
                split_text = "--:--"

            # ----------------------------------------------------------
            # Step courant
            # ----------------------------------------------------------

            if index == current_step:

                progress: float = (
                    elapsed
                    / step.duration_seconds
                    * 100.0
                    if step.duration_seconds > 0
                    else 0.0
                )

                progress = clamp_between(
                    progress,
                    0.0,
                    100.0
                )

                extra: str = f"{progress:.0f}%"

            # ----------------------------------------------------------
            # Step terminé
            # ----------------------------------------------------------

            else:

                extra = ""

            lines.append(
                f"{index + 1:>2}.  "
                f"{elapsed_text:>5}   "
                f"{distance_text:>5}   "
                f"{split_text:>5}  "
                f"{extra:>5}"
            )

        # --------------------------------------------------------------
        # Mise à jour minimale
        #
        # Si le step courant n'a pas changé :
        #     seul le step courant est modifié.
        #
        # Lors d'un changement de step :
        #     ancien courant + nouveau courant.
        # --------------------------------------------------------------

        if self._display_mode != SPLIT_MODES_WORKOUT:
            update_from = 0

        elif self._last_workout_step is None:
            update_from = 0

        else:
            update_from: int = min(
                self._last_workout_step,
                current_step
                if current_step is not None
                else self._last_workout_step,
            )

        # --------------------------------------------------------------
        # Step à placer à gauche lors du suivi automatique.
        # Avant le démarrage du workout, on veut toujours voir le step 1.
        # --------------------------------------------------------------

        target_index: int = 0 if current_step is None else current_step

        self._set_lines(
            lines,
            update_from= update_from,
            mode= SPLIT_MODES_WORKOUT,
            target_index= target_index,
        )

        self._last_workout_step = current_step
