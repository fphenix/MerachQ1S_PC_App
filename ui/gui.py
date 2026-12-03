"""
gui.py

Fenêtre principale.
"""

from pathlib import Path
import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QActionGroup, QKeyEvent, QCloseEvent
from PySide6.QtWidgets import (
    QGridLayout,
    QMainWindow,
    QWidget,
    QPushButton,
    QButtonGroup,
    QRadioButton,
    QVBoxLayout,
    QHBoxLayout,
    QProgressBar,
    QLabel,
    QSizePolicy,
    QFileDialog,
    QMessageBox,
    QDialog,
    QInputDialog,
    QToolButton,
    QCheckBox,
    QStackedLayout,
)

from setup.settings import Settings
from setup.cnx_enum import CnxState
from setup.users import UserManager
from setup.lang import get_text
from setup.utils import (
    format_split,
    format_time,
    load_workout,
)
from setup.settings_utils import (
    save_settings,
    load_settings,
)
from setup.constants import (
    VERSION,
    GUI_REFRESH_MS,
    WINDOW_WIDTH, WINDOW_HEIGHT,
    WORKOUT_WIDTH, WORKOUT_HEIGHT,
    METRONOME_MARGIN,
    SPLIT_MODES,
    SPLIT_MODES_NORMAL,
    SPLIT_MODES_WORKOUT,
    USE_REPLAY, USE_REPLAY_WORKOUT,
    REPLAY_WORKOUT_FILE,
    WORKOUTS_DIR,
    MAX_POWER_FILTER, MAX_POWER_WINDOW_WIDTH,
    USERS_DIR,
)

from engine.state import RowState

from ui.status_widget import StatusWidget
from ui.widgets import MetricWidget
from ui.split_widget import SplitListWidget
from ui.progbar_widget import GradientGauge
from ui.workout_widget import WorkoutWidget
from ui.settings_dialog import SettingsDialog
from ui.workout_editor import WorkoutEditorDialog
from ui.workout_finder import WorkoutFinderDialog

from rowers.power_calib_data import PowerCalibrationContext

from tools.analyzer import AnalyzerWindow
from tools.plot_wo import WorkoutPlotWindow

from workout.split import WorkoutSplitCalculator
from workout.workout import Workout

from games.game_widget import GameWidget
from games.highscore_dialog import HighScoreDialog

from logger.logger import CsvLogger
from history.manager import HistoryManager
from ui.history_dialog import HistoryDialog

# =============================================================================
class MainWindow(QMainWindow):

    GAMES_LIST: list[list[str, str]] = [
        ["MENU_GAMES_FISHING", "fishing"],
        ["MENU_GAMES_FISHING2", "fishing2"],
        ["MENU_GAMES_PIGEON", "pigeon"],
        ["MENU_GAMES_REAL_FISHING", "real_fishing"],
        ["MENU_GAMES_SLOWNGO", "slowngo"],
        ["MENU_GAMES_JUMP", "jump"],
        ["MENU_GAMES_PATH", "path"],
        ["MENU_GAMES_DOOM", "doom"],
        ["MENU_GAMES_RACE_1000", "race_1000"],
        ["MENU_GAMES_RACE_2000", "race_2000"],
        ["MENU_GAMES_ROWMATHS", "rowmaths"],
        ["MENU_GAMES_TOWER", "tower"],
        ["MENU_GAMES_TOWER_B", "tower2"],
        ["MENU_GAMES_SIMON", "simon"],
        ["MENU_GAMES_MARIO", "mario"],
    ]

    # ------------------------------------------------------------------
    def __init__(
        self,
        state: RowState,
        settings: Settings,
        user_manager: UserManager,
        logger: CsvLogger,
    ) -> None:

        super().__init__()

        self.state: RowState = state
        self.settings: Settings = settings

        self.user_manager: UserManager = user_manager
        self.logger: CsvLogger = logger
        self.history = HistoryManager(
            self.user_manager.logs_dir().parent / "history.json",
            enabled= not USE_REPLAY,
        )
        self.history.begin_session(self.logger.session_started_at)

        self._workout_editor_paused: bool = False

        self.max_power_list: list[float] = []

        self._create_ui()

        #
        # Rafraîchissement
        #

        self._apply_split_mode_preference()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh)
        self.timer.start(GUI_REFRESH_MS)

        self._refresh()

    # ------------------------------------------------------------------
    def _create_ui(self) -> None:
        
        self.setWindowTitle(
            f"{get_text("WINDOW_TITLE")} : "
            f"{self.state.rower.NAME} - "
            f"{get_text("VERSION")} {VERSION}"
        )

        self._create_menu()

        central = QWidget()
        self.setCentralWidget(central)

        main_layout = QVBoxLayout(central)
        main_layout.setContentsMargins(
            10, 10, 10, 10
        )
        main_layout.setSpacing(10)

        top_layout = QHBoxLayout()
        top_layout.setSpacing(12)

        main_layout.addLayout(
            top_layout
        )

        self.rower_panel = QWidget()

        self.rower_panel.setFixedSize(
            WINDOW_WIDTH,
            WINDOW_HEIGHT,
        )

        grid = QGridLayout(self.rower_panel)

        grid.setContentsMargins(15, 15, 15, 15)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)

        #
        # Game window
        #

        self.gameWidget = GameWidget(
            state= self.state,
            personal_highscore_file= self.user_manager.logs_dir().parent / "games.json",
            common_highscore_file= USERS_DIR / "games.json",
            user_id= self.user_manager.get_current_user(),
            parent= central,
        )

        self.main_stack = QStackedLayout()
        self.main_stack.setContentsMargins(0, 0, 0, 0)

        self.main_panel = QWidget()
        self.main_panel.setFixedSize(
            WINDOW_WIDTH,
            WINDOW_HEIGHT,
        )
        self.main_panel.setLayout(self.main_stack)

        self.main_stack.addWidget(self.rower_panel)
        self.main_stack.addWidget(self.gameWidget)
        self.main_stack.setCurrentWidget(self.rower_panel)

        self.gameWidget.set_personal_highscore_file(
            self.user_manager.logs_dir().parent / "games.json"
        )

        top_layout.addWidget(
            self.main_panel,
            0,
        )

        #
        # Status Bar: Etat Bluetooth
        #

        self.connectionWidget = StatusWidget()
        self.connectionWidget.set_username(
            self.user_manager.get_current_user()
        )

        #
        # Widgets : 1st row
        # Time, Distance and Speed
        #

        self.timeWidget = MetricWidget(
            title= get_text("TIME"),
            unit= "h:mm:ss",
        )

        self.distanceWidget = MetricWidget(
            title= get_text("DISTANCE"),
            unit= "m",
        )

        self.speedWidget = MetricWidget(
            title= get_text("SPEED"),
            unit= f"m/s  /  {get_text("AVG")}",
            gauge= GradientGauge(
                zones= [0, 2, 4, 6, 8], # 2 à 6 m/s est plus réaliste pour femme-débutante à homme-très-confirmé
            ),
            secondary_title= get_text("PACE"),
            secondary_unit= f"s/m  /  {get_text("AVG")}",
        )

        #
        # Widgets : 2nd row
        # Strokes Number, Distance per Stroke, Power
        #

        self.strokeWidget = MetricWidget(
            title= f"{get_text("STROKE")}s",
        )

        self.distStrokeWidget = MetricWidget(
            title= get_text("DPS"),
            unit= f"m/{get_text("STROKE").lower()}  /  {get_text("AVG")}",
            gauge= GradientGauge(
                zones= [0, 5, 10, 15, 20], # 6 à 15 m/coup est plus réaliste pour femme-débutante à homme-très-confirmé
            ),
        )

        self.powerWidget = MetricWidget(
            title= get_text("POWER"),
            unit= f"W  /  {get_text("AVG")}",
            gauge= GradientGauge(
                zones= [0, 100, 200, 300, 400], # 60 à 350 W est plus réaliste pour femme-débutante à homme-très-confirmé
            ),
            secondary_title= get_text("MAX_POWER"),
            secondary_unit= "W"
        )

        #
        # Widgets : 3rd row
        # Cadence, Split/Split Lists, Calories
        #

        self.cadenceWidget = MetricWidget(
            title= get_text("CADENCE"),
            unit= f"{get_text("SPM_UNIT")}  /  {get_text("AVG")}",
            gauge= GradientGauge(
                zones= [10, 20, 24, 30, 40], # 18 à 34 est plus réaliste pour h/f-débutant à h/f-très-confirmé
            ),
        )

        self.splitWidget = MetricWidget(
            title= get_text("SPLIT"),
            unit= f"mm:ss/500m  /  {get_text("AVG")}",
            gauge= GradientGauge(
                zones= [80, 100, 130, 160, 200], # en sec/500m ; 2:55 à 1:45 mm:ss/500m est plus réaliste pour femme-débutante à homme-très-confirmé
                inverted= True,
            ),
        )

        self.splitListWidget = SplitListWidget(
            title= get_text("SPLIT"),
            settings= self.settings,
        )

        self.caloriesWidget = MetricWidget(
            title= get_text("CALORIES"),
            unit= "kcal/s  /  kcal",
        )

        #
        # Split selector : radiobuttons
        #

        splitMode_label = QLabel(get_text("SPLIT_MODE_TITLE"))

        self.splitModeNormal  = QRadioButton(get_text("SPLIT_MODE_NORMAL"))
        self.splitMode500m    = QRadioButton(get_text("SPLIT_MODE_500M"))
        self.splitModeWorkout = QRadioButton(get_text("SPLIT_MODE_WORKOUT"))

        split_mode_list = [self.splitModeNormal, self.splitMode500m, self.splitModeWorkout]

        for modebtn in split_mode_list:
            modebtn.setEnabled(True)

        self.splitModeWorkout.setEnabled(False) # disabled until a workout is loaded

        self.splitModeNormal.setChecked(True) # default mode

        self.splitModeGroup = QButtonGroup(self)

        self.splitModeGroup.addButton(
            self.splitModeNormal,
            0,
        )

        self.splitModeGroup.addButton(
            self.splitMode500m,
            1,
        )

        self.splitModeGroup.addButton(
            self.splitModeWorkout,
            2,
        )

        self.splitModeGroup.idClicked.connect(
            self._set_split_mode
        )

        #
        # split widgets container
        #

        splitContainer = QWidget()
        splitLayout = QVBoxLayout(splitContainer)
        splitLayout.setContentsMargins(0, 0, 0, 0)
        splitLayout.setSpacing(4)

        splitLayout.addWidget(self.splitWidget)
        splitLayout.addWidget(self.splitListWidget)

        self.splitListWidget.setVisible(False)

        #
        # Buttons:
        # * Bouton Reset (new session)
        # * radiobuttons pour le Mode du Split widget
        # * Pace On/Off button
        #

        self.resetButton = QPushButton(
            get_text("NEW_SESSION")
        )

        self.resetButton.clicked.connect(
            self._callback_new_session
        )

        self.splitModeLayout = QHBoxLayout()

        self.splitModeLayout.setContentsMargins(
            0, 0, 0, 0
        )

        self.splitModeLayout.addStretch()

        self.splitModeLayout.addWidget(splitMode_label)
        for modebtn in split_mode_list:
            self.splitModeLayout.addWidget(modebtn)

        self.splitModeLayout.addStretch()

        self.secondaryEnablerLayout = QHBoxLayout()
        self.secondaryEnablerLayout.setContentsMargins(
            0, 0, 0, 0
        )

        self.paceCheckBox = QCheckBox(get_text("PACE"))

        self.paceCheckBox.setChecked(
            self.settings.pace_enabled
        )

        self.paceCheckBox.toggled.connect(
            self._callback_pace_toggled
        )

        self.maxPowerCheckBox = QCheckBox(get_text("MAX_POWER"))

        self.maxPowerCheckBox.setChecked(
            self.settings.max_power_enabled
        )

        self.maxPowerCheckBox.toggled.connect(
            self._callback_max_power_toggled
        )

        self.secondaryEnablerLayout.addStretch()
        self.secondaryEnablerLayout.addWidget(self.paceCheckBox)
        self.secondaryEnablerLayout.addWidget(self.maxPowerCheckBox)
        self.secondaryEnablerLayout.addStretch()

        #
        # Grid Ligne 0 : Status Bar
        #

        grid.addWidget(
            self.connectionWidget,
            0, # row
            0, # column
            1, # rowSpan
            3, # columnSpan
        )

        #
        # Widget Grid: Ligne 1
        #

        grid.addWidget(self.timeWidget,       1, 0) # row, column
        grid.addWidget(self.distanceWidget,   1, 1) # row, column
        grid.addWidget(self.speedWidget,      1, 2) # row, column

        #
        # Widget Grid: Ligne 2
        #

        grid.addWidget(self.strokeWidget,     2, 0) # row, column
        grid.addWidget(self.distStrokeWidget, 2, 1) # row, column
        grid.addWidget(self.powerWidget,      2, 2) # row, column

        #
        # Widget Grid: Ligne 3
        # Note: The Split cell has the container for both the 
        # splitWidget and the SplitList widget. We will display one
        # or the other by clicking the splitModeCheck radiobuttons.
        #

        grid.addWidget(self.cadenceWidget,     3, 0) # row, column
        grid.addWidget(splitContainer,         3, 1) # row, column
        grid.addWidget(self.caloriesWidget,    3, 2) # row, column

        #
        # Grid Ligne 4 : Buttons
        #

        grid.addWidget(self.resetButton,            4, 0) # row, column
        grid.addLayout(self.splitModeLayout,        4, 1) # row, column
        grid.addLayout(self.secondaryEnablerLayout, 4, 2) # row, column

        #
        # Workout Panel
        #

        self.workout_bar = QProgressBar()

        self.workoutWidget = WorkoutWidget(
            settings= self.settings,
            metronome_bar= self.workout_bar,
        )

        self.workoutWidget.setMinimumWidth(
            WORKOUT_WIDTH
        )

        self.workoutWidget.setMaximumWidth(
            WORKOUT_HEIGHT
        )

        self.workoutWidget.setSizePolicy(
            QSizePolicy.Fixed,
            QSizePolicy.Expanding,
        )

        self.workoutWidget.setVisible(
            False
        )

        self.workoutWidget.sig_workout_started.connect(
            self._callback_workout_started
        )

        top_layout.addWidget(
            self.workoutWidget,
            1,
        )

        self.workoutSplitCalculator = WorkoutSplitCalculator(
            self.settings
        )

        self._workout_split_last_sample_index = 0

        #
        # Workout : Metronome
        #

        self.metronome_container = QWidget()

        metronome_layout = QHBoxLayout(
            self.metronome_container
        )

        metronome_layout.setContentsMargins(
            0, 0, 0, 0
        )

        metronome_layout.addSpacing(
            METRONOME_MARGIN
        )

        self.metronome_label = QLabel(f"{get_text("SPM_UNIT")}")

        self.metronome_label.setAlignment(
            Qt.AlignRight | Qt.AlignVCenter
        )

        metronome_layout.addWidget(
            self.metronome_label
        )

        metronome_layout.addWidget(
            self.workout_bar,
            1,
        )

        metronome_layout.addSpacing(
            METRONOME_MARGIN
        )

        main_layout.addWidget(
            self.metronome_container
        )

        self.metronome_container.setVisible(False)

    # -------------------------------------------------------------------------
    def _callback_add_user(self) -> None:

        if not self._can_change_user():
            return

        name, accepted = QInputDialog.getText(
            self,
            get_text("MENU_USER_ADD"),
            get_text("USER_NAME"),
        )

        if not accepted:
            return

        name = name.strip()

        if not name:
            return

        if name in self.user_manager.users:

            QMessageBox.warning(
                self,
                get_text("MENU_USER"),
                get_text("ERR_USER_ALREADY_EXISTS"),
            )
            return

        #
        # Sauvegarde du profil actuel
        #

        save_settings(
            self.settings,
            self.user_manager.settings_file(),
        )

        #
        # Le logger est actuellement ouvert.
        # On termine le fichier de l'utilisateur actuel.
        #

        if self.logger is not None:
            self.logger.stop()

        #
        # Crée et sélectionne le nouvel utilisateur.
        #

        if not self.user_manager.add_user(name):
            return
        
        self.gameWidget.set_user_id(
            user_id= self.user_manager.get_current_user(),
            user_hiscore_file= self.user_manager.logs_dir().parent / "games.json",
        )

        self.connectionWidget.set_username(
            self.user_manager.get_current_user()
        )

        #
        # Charge les settings du nouvel utilisateur.
        #

        new_settings = load_settings(
            self.user_manager.settings_file()
        )

        self.settings.__dict__.update(
            new_settings.__dict__
        )

        self.paceCheckBox.setChecked(
            self.settings.pace_enabled
        )

        #
        # Logger et Historique
        #

        if self.logger is not None:

            self.logger.set_logs_dir(
                self.user_manager.logs_dir()
            )

            self.logger.start()

        self.history.filename = self.user_manager.logs_dir().parent / "history.json"
        self.history.begin_session(
            self.logger.session_started_at if self.logger is not None else None
        )

        self._rebuild_user_menu()

    # -------------------------------------------------------------------------
    def _rebuild_user_menu(self) -> None:

        self.user_menu.clear()

        self.user_actions: dict = {}

        self.user_action_group = QActionGroup(
            self.user_menu
        )

        self.user_action_group.setExclusive(True)

        for name in self.user_manager.users:

            action = self.user_menu.addAction(name)

            action.setCheckable(True)
            action.setChecked(
                name == self.user_manager.current_user
            )

            self.user_action_group.addAction(
                action
            )

            action.triggered.connect(
                lambda checked= False, user= name:
                    self._callback_switch_user(user)
            )

            self.user_actions[name] = action

        self.user_menu.addSeparator()

        add_action = self.user_menu.addAction(
            get_text("MENU_USER_ADD")
        )

        add_action.triggered.connect(
            self._callback_add_user
        )

    # -------------------------------------------------------------------------
    def _can_change_user(self) -> bool:

        if (
            self.gameWidget.isVisible()
            or self._session_or_workout_active()
            or bool(self.history.games)
        ):

            QMessageBox.information(
                self,
                get_text("MENU_USER"),
                get_text("WARN_NO_USER_CHANGE"),
            )
            return False

        return True

    # -------------------------------------------------------------------------
    def _callback_switch_user(self, name: str) -> None:

        if name == self.user_manager.current_user:
            return

        if not self._can_change_user():

            self.user_actions[
                self.user_manager.current_user
            ].setChecked(True)
            
            return

        #
        # Sauvegarde du profil actuel
        #

        save_settings(
            self.settings,
            self.user_manager.settings_file(),
        )

        #
        # Termine le fichier log de l'utilisateur actuel.
        #

        if self.logger is not None:
            self.logger.stop()

        #
        # Change l'utilisateur.
        #

        if not self.user_manager.select_user(name):
            return

        self.connectionWidget.set_username(
            self.user_manager.get_current_user()
        )

        #
        # Charge ses paramètres.
        #

        new_settings = load_settings(
            self.user_manager.settings_file()
        )

        self.settings.__dict__.update(
            new_settings.__dict__
        )

        #
        # Logger et Historique
        #

        if self.logger is not None:

            self.logger.set_logs_dir(
                self.user_manager.logs_dir()
            )

            self.logger.start()

        self.history.filename = self.user_manager.logs_dir().parent / "history.json"
        self.history.begin_session(
            self.logger.session_started_at if self.logger is not None else None
        )

        #
        # Game user
        #

        self.gameWidget.set_user_id(
            user_id= self.user_manager.get_current_user(),
            user_hiscore_file= self.user_manager.logs_dir().parent / "games.json",
        )

        #
        # Actualise le menu.
        #

        self._rebuild_user_menu()

    # -------------------------------------------------------------------------
    def _create_menu(self) -> None:

        #
        # Users >
        #

        self.user_menu = self.menuBar().addMenu(
            get_text("MENU_USER")
        )

        self._rebuild_user_menu()       

        #
        # Workout >
        #   Ouvrir un .wo
        #   Créer un .wo
        #   Editer un .wo
        #   Checher un .wo
        #

        self.workout_menu = self.menuBar().addMenu(
            get_text("MENU_WORKOUT")
        )
        open_workout_action = self.workout_menu.addAction(
            get_text("MENU_WORKOUT_OPEN")
        )
        open_workout_action.triggered.connect(
            self._callback_open_workout_file
        )

        self.workout_menu.addSeparator()
        
        create_workout_action = self.workout_menu.addAction(
            get_text("MENU_WORKOUT_CREATE")
        )
        create_workout_action.triggered.connect(
            self._callback_create_workout
        )

        edit_workout_action = self.workout_menu.addAction(
            get_text("MENU_WORKOUT_EDIT")
        )
        edit_workout_action.triggered.connect(
            self._callback_edit_workout
        )

        self.workout_menu.addSeparator()

        finder_action = self.workout_menu.addAction(
            get_text("MENU_WORKOUT_FINDER")
        )
        finder_action.triggered.connect(
            self._callback_workout_finder
        )

        #
        # Tools >
        #   Analyser un log
        #   Voir l'Historique
        #   Visualiser un .wo
        #

        self.tools_menu = self.menuBar().addMenu(
            get_text("MENU_TOOLS")
        )

        analyzer_action = self.tools_menu.addAction(
            get_text("MENU_TOOLS_ANALYZER")
        )

        analyzer_action.triggered.connect(
            self._callback_open_analyzer
        )

        history_action = self.tools_menu.addAction(
            get_text("MENU_HISTORY")
        )
        history_action.triggered.connect(
            self._callback_show_history
        )

        plot_wo_action = self.tools_menu.addAction(
            get_text("MENU_TOOLS_PLOT")
        )

        plot_wo_action.triggered.connect(
            self._callback_open_plot_wo
        )

        #
        # Réglages >
        #   Paramètres...
        #

        self.settings_menu = self.menuBar().addMenu(
            get_text("MENU_SETTINGS")
        )

        self.settings_action = self.settings_menu.addAction(
            f"{get_text("SETTINGS")}..."
        )

        self.settings_action.triggered.connect(
            self._callback_open_settings
        )

        #
        # Jeux >
        #

        games_menu = self.menuBar().addMenu(
            get_text("MENU_GAMES")
        )

        # Liste de jeux
        game_actions: list = []
        for game_title, game_id in self.GAMES_LIST:
            if game_id == "tower":
                games_menu.addSeparator()

            game_actions.append(games_menu.addAction(get_text(game_title)))
            game_actions[-1].triggered.connect(
                lambda checked= False, id= game_id: self._callback_start_game(id)
            )

        # Hi-Scores
        games_menu.addSeparator()
        hiscore_action = games_menu.addAction(
            get_text("MENU_GAMES_HISCORE")
        )
        hiscore_action.triggered.connect(
            self._callback_show_hiscores
        )

        # Exit Game
        games_menu.addSeparator()
        self.exit_game_action = games_menu.addAction(
            get_text("MENU_GAMES_EXIT")
        )
        self.exit_game_action.triggered.connect(
            self._callback_exit_game
        )
        self.exit_game_action.setEnabled(False)

        #
        # About
        #

        about_button = QToolButton(self)
        about_button.setText(get_text("MENU_ABOUT"))
        about_button.setAutoRaise(True)
        about_button.clicked.connect(
            self._callback_show_about
        )

        self.menuBar().setCornerWidget(
            about_button,
            Qt.Corner.TopRightCorner,
        )

    # -------------------------------------------------------------------------
    def _update_settings_action(self) -> None:

        if USE_REPLAY:

            replay_active: bool = (
                self.state.source is not None
                and self.state.source.is_running
            )

            session_active: bool = replay_active

        else:

            # MerachRower n'a pas de is_running.
            # elapsed_time > 0 indique qu'une séance réelle
            # a déjà commencé.
            rowerdata = self.state.snapshot().rowerdata

            session_active: bool = (
                rowerdata.elapsed_time > 0.0
            )

        #
        # Workout actif
        #

        workout_active: bool = self.workoutWidget.running

        self.settings_action.setEnabled(
            not session_active
            and not workout_active
        )

    # -------------------------------------------------------------------------
    def _callback_workout_started(self) -> None:

        rowerdata = self.state.snapshot().rowerdata

        self.state.rower.calculator.set_power_calibration_workout_start_elapsed(
            rowerdata.elapsed_time
        )

        self._workout_split_last_sample_index = 0

    # -------------------------------------------------------------------------
    def _set_split_mode(
        self,
        mode: int,
    ) -> None:

        if mode == 0: # NORMAL

            self.splitWidget.setVisible(True)
            self.splitListWidget.setVisible(False)

        else:

            self.splitWidget.setVisible(False)
            self.splitListWidget.setVisible(True)

            rowerdata = (
                self.state.snapshot().rowerdata
            )

            if mode == 1: # SPLIT_500m

                self.splitListWidget.set_splits(
                    rowerdata.splits
                )

            elif mode == 2: # SPLIT_WORKOUT

                self.splitListWidget.set_workout_splits(
                    self.workoutWidget.workout,
                    self.workoutSplitCalculator.splits,
                    self.workoutSplitCalculator.current_step,
                )

    # -------------------------------------------------------------------------
    def _start_automatic_session(self) -> None:
        """Démarre un nouveau log et une nouvelle séance sans reset physique.

        La première trame Q1S reçue après reset_session() sert de référence :
        les compteurs bruts non nuls de la machine ne sont donc pas repris dans
        le temps et le nombre de coups de la nouvelle séance. Le calculateur
        local est également réinitialisé pour repartir à zéro en distance,
        calories et moyennes dérivées.
        """

        self.max_power_list.clear()
        self._finalize_history_session()

        if self.logger is not None:
            self.logger.flush()
            self.logger.stop()
            # Évite de réutiliser les métadonnées de l'activité précédente.
            self.logger.set_workout_file(None)

        self.state.reset_session()

        if self.logger is not None:
            self.logger.start()

        self._workout_split_last_sample_index = 0
        self.history.begin_session(
            self.logger.session_started_at if self.logger is not None else None
        )

    # -------------------------------------------------------------------------
    def _callback_new_session(self) -> None:

        self.max_power_list.clear()

        if USE_REPLAY and self.state.source is not None:
            self.state.source.stop()

        # --------------------------------------------------------------
        # Archive dans l'Historique et Stop le Logger
        # --------------------------------------------------------------

        self._finalize_history_session()

        if self.logger is not None:
            self.logger.flush()
            self.logger.stop()

        # --------------------------------------------------------------
        # Ferme le workout courant.
        # --------------------------------------------------------------

        self._close_workout()

        # --------------------------------------------------------------
        # Mode Replay
        # --------------------------------------------------------------

        if USE_REPLAY:

            if USE_REPLAY_WORKOUT:

                self.load_workout_file(
                    filename= REPLAY_WORKOUT_FILE,
                    replay_mode= True,
                    start_new_session= False,
                )

            self.state.reset_session()

            if self.logger is not None:
                self.logger.start()

            self.state.source.restart()

        # --------------------------------------------------------------
        # Mode réel
        # --------------------------------------------------------------

        else:

            QMessageBox.information(
                self,
                get_text("NEW_SESSION"),
                get_text("MSG_RESET_ROWER"),
            )

            # reset_session réinitialise les métriques locales sans vider le
            # cache FTMS ni interrompre la connexion Bluetooth.
            # On ne fait donc pas de Reset du modèle/calculateur local (self.state.rower.reset())

            # La prochaine trame Bluetooth devient
            # la nouvelle référence de séance.
            self.state.reset_session()

            if self.logger is not None:
                self.logger.start()

        self.history.begin_session(
            self.logger.session_started_at
            if self.logger is not None
            else None
        )

        self._refresh()

    # -------------------------------------------------------------------------
    def _refresh(self) -> None:
        
        snapshot = self.state.snapshot()

        rowerdata = snapshot.rowerdata

        # Le calculateur Q1S reçoit uniquement le contexte nécessaire à la
        # recalibration du power. Il ne dépend pas du widget Workout.

        self.state.rower.set_power_calibration_context(
            PowerCalibrationContext(
                profile_enabled= (
                    self.settings.power_recalibration_profile_enabled
                ),
                spm_correction_enabled= (
                    self.settings.power_recalibration_spm_enabled
                ),
                workout_enabled= (
                    self.settings.power_recalibration_workout_enabled
                    and bool(self.workoutWidget.workout.steps)
                ),
                duration_correction_enabled= (
                    self.settings.power_recalibration_duration_enabled
                    and bool(self.workoutWidget.workout.steps)
                ),
                age= self.settings.profile_age,
                weight_kg= self.settings.profile_weight_kg,
                height_cm= self.settings.profile_height_cm,
                sex= self.settings.profile_sex,
                level_norm= self.settings.profile_level_norm,
                intensity= None,
                duration_seconds= 0.0,
                spm= 0.0,
            )
        )

        #
        # Bluetooth
        #

        if self._workout_editor_paused:
            self.connectionWidget.set_status(CnxState.PAUSE)
        else:
            self.connectionWidget.set_status(rowerdata.connection)

        #
        # Temps
        #

        self.timeWidget.setValue(
            textvalue= format_time(rowerdata.elapsed_time)
        )

        #
        # Distance
        #

        self.distanceWidget.setValue(
            textvalue= f"{rowerdata.distance:.0f}"
        )

        #
        # Vitesse et Vmoy
        # + Gauge
        # + optional Pace (secondary value)
        #

        pace_text: str|None = (
            f"{rowerdata.pace_inst:.3f} / "
            f"{rowerdata.pace_avg:.3f}"
            if self.settings.pace_enabled
            else None
        )

        self.speedWidget.setValue(
            textvalue= (
                f"{rowerdata.speed:.2f} / "
                f"{rowerdata.speed_avg:.2f}"
            ),
            gaugevalue= rowerdata.speed,
            secondary_textvalue= pace_text,
        )

        self.speedWidget.setSecondaryVisible(
            self.settings.pace_enabled
        )

        #
        # Coups
        #

        self.strokeWidget.setValue(
            textvalue= rowerdata.stroke_count
        )

        #
        # Distance/coup et DpS moyenne
        # + Gauge
        #

        self.distStrokeWidget.setValue(
            textvalue= (
                f"{rowerdata.distance_per_stroke:.2f} / "
                f"{rowerdata.dist_per_stroke_avg:.2f}"
            ),
            gaugevalue= rowerdata.distance_per_stroke
        )

        #
        # Puissance (recalibrée) et P moyenne
        # + Gauge
        #

        # NOTE: in Replay, _compute_max_power will be called at GUI refresh
        # rate and may miss some of the samples. This is not an issue at
        # REPLAY_SPEED=1 or in Normal mode.
        max_power_avg: float = self._compute_max_power(rowerdata.power)
        max_power_text: str = f"{max_power_avg:.1f}"

        self.powerWidget.setValue(
            textvalue= (
                f"{rowerdata.power:.0f} / "
                f"{rowerdata.power_avg:.0f}"
            ),
            gaugevalue= rowerdata.power,
            secondary_textvalue= max_power_text,
        )

        self.powerWidget.setSecondaryVisible(
            self.settings.max_power_enabled
        )

       #
        # Cadence et SPM moyen
        # + Gauge
        #

        self.cadenceWidget.setValue(
            textvalue= (
                f"{rowerdata.cadence:.1f} / "
                f"{rowerdata.cadence_avg:.1f}"
            ),
            gaugevalue= rowerdata.cadence
        )

        #
        # Split et Split Moyen
        # + Gauge
        #

        self.splitWidget.setValue(
            textvalue= (
                f"{format_split(rowerdata.split_inst)} / "
                f"{format_split(rowerdata.split_avg)}"
            ),
            gaugevalue= rowerdata.split_inst
        )

        #
        # Workout : temps piloté par le modèle
        #

        if (
            self.workoutWidget.replay_mode
            or self.workoutWidget.running
        ):
            self.workoutWidget.update_model_time(
                rowerdata.elapsed_time
            )

        #
        # Workout Split
        #

        if self.workoutWidget.model_start_elapsed is not None:

            start_elapsed: float = (
                self.workoutWidget.model_start_elapsed
            )

            if start_elapsed is not None:
                samples = self.state.distance_samples_since(
                    self._workout_split_last_sample_index
                )

                if samples:
                    self.workoutSplitCalculator.update_samples(
                        samples= samples,
                        workout_start_elapsed= start_elapsed,
                    )
                    self._workout_split_last_sample_index = samples[-1][0]

        #
        # Liste des splits
        #

        if self.splitMode500m.isChecked():

            self.splitListWidget.set_splits(
                rowerdata.splits
            )

        elif self.splitModeWorkout.isChecked():

            self.splitListWidget.set_workout_splits(
                self.workoutWidget.workout,
                self.workoutSplitCalculator.splits,
                self.workoutSplitCalculator.current_step,
            )

        #
        # Calories Rate et Calories Totales
        #

        self.caloriesWidget.setValue(
            textvalue= (
                f"{rowerdata.calories_rate:.3f} / "
                f"{rowerdata.calories:.1f}"
            )
        )

    # -------------------------------------------------------------------------
    def _edit_workout_dialog(self, workout: Workout | None = None) -> None:

        # Pas d'édition pendant une séance.
        if self.workoutWidget.running:
            QMessageBox.warning(
                self,
                get_text("WARNING"),
                get_text("WARN_CANT_EDIT_WO"),
            )
            return

        source = self.state.source
        replay_mode: bool = self.workoutWidget.replay_mode

        #
        # Mémorise si la source était réellement en cours.
        #

        if source is None:
            source_was_running: bool = False

        elif replay_mode:
            source_was_running = source.is_running

        else:
            # Le vrai rameur n'a pas de propriété is_running.
            source_was_running = (
                self.state.curr_rowerdata.connection
                == CnxState.CONNECTED
            )

        self._workout_editor_paused = True

        if source_was_running:
            source.stop()

        try:
            dialog = WorkoutEditorDialog(
                workout= workout,
                parent= self,
            )

            dialog.exec()

        except Exception as exc:

            QMessageBox.critical(
                self,
                get_text("ERROR"),
                f"{exc}",
            )

        finally:

            self._workout_editor_paused = False

            #
            # Ne redémarre la source que si elle tournait
            # réellement avant l'ouverture de l'éditeur.
            #
            if source is not None and source_was_running:
                source.start()

    # -------------------------------------------------------------------------
    def _set_menu_enable(self, enabled: bool) -> None:
        """ Évite d'ouvrir les autres menus pendant un jeu. """

        self.user_menu.setEnabled(enabled)
        self.workout_menu.setEnabled(enabled)
        self.tools_menu.setEnabled(enabled)
        self.settings_menu.setEnabled(enabled)

    # -------------------------------------------------------------------------
    def _callback_start_game(self, game_id: str) -> None:

        # Les jeux peuvent se succéder pendant une même séance rameur :
        # chacun prend un instantané de départ et ne dépend pas d'un compteur remis à zéro.
        # En revanche, on ne remplace pas un entraînement structuré en cours.
        if self.workoutWidget.running:
            QMessageBox.information(
                self,
                get_text("MENU_GAMES"),
                get_text("WARN_NO_GAMES"),
            )
            return

        # Chaque lancement depuis le menu Jeux ouvre son propre log. La remise
        # à zéro est locale : aucun message ni reset matériel du Q1S n'est requis.
        self._start_automatic_session()

        if self.workoutWidget.isVisible():
            self._close_workout()

        self.gameWidget.start_game(
            game_id,
            profile_level_norm= self.settings.profile_level_norm
        )
        self.main_stack.setCurrentWidget(self.gameWidget)

        self.exit_game_action.setEnabled(True)
        self._set_menu_enable(False)

        self.history.register_game(game_id, self.gameWidget.game.title)
        if self.logger is not None:
            self.logger.set_game_name(self.gameWidget.game.title)

    # -------------------------------------------------------------------------
    def _callback_exit_game(self) -> None:

        self.gameWidget.stop_game()
        self.main_stack.setCurrentWidget(self.rower_panel)

        self.exit_game_action.setEnabled(False)
        self._set_menu_enable(True)

        if self.logger is not None:
            self.logger.set_game_name(None)

    # -------------------------------------------------------------------------
    def _callback_show_hiscores(self) -> None:

        HighScoreDialog(
            highscores= self.gameWidget.highscores,
            user_id= self.user_manager.get_current_user(),
            selected_game_id= self.gameWidget.last_played_game_id,
            parent= self,
        ).exec()

    # -------------------------------------------------------------------------
    def keyPressEvent(self, event: QKeyEvent) -> None:

        if (
            event.key() == Qt.Key.Key_Space
            and not event.isAutoRepeat()
            and self.gameWidget.isVisible()
        ):
            self.gameWidget.register_stroke()
            event.accept()
            return

        super().keyPressEvent(event)

    # -------------------------------------------------------------------------
    def _callback_create_workout(self) -> None:
        self._edit_workout_dialog()

    # -------------------------------------------------------------------------
    def _callback_edit_workout(self) -> None:

        filename, _ = QFileDialog.getOpenFileName(
            self,
            get_text("WO_EDIT_TITLE"),
            str(WORKOUTS_DIR),
            "Workout (*.wo)",
        )

        if not filename:
            return

        try:
            workout = load_workout(filename)

        except Exception as exc:

            QMessageBox.critical(
                self,
                get_text("ERROR"),
                f"{get_text('ERR_LOAD_WORKOUT')}\n{exc}",
            )

            return

        self._edit_workout_dialog(workout)

    # -------------------------------------------------------------------------
    def _callback_workout_finder(self) -> None:

        dialog = WorkoutFinderDialog(self)
        if (
            dialog.exec() == QDialog.DialogCode.Accepted
            and dialog.selected_filename is not None
        ):
            self.load_workout_file(filename= dialog.selected_filename, replay_mode= False)

    # -------------------------------------------------------------------------
    def _callback_open_workout_file(self) -> None:

        self.load_workout_file(
            filename= None,
            replay_mode= False,
        )

    # -------------------------------------------------------------------------
    def load_workout_file(
        self,
        filename: Path | str | None = None,
        replay_mode: bool = False,
        start_new_session: bool = True,
    ) -> bool:

        if not self.workoutWidget.open_setup(
            filename= filename,
            replay_mode= replay_mode,
        ):
            return False

        # Charger un nouveau .wo démarre une nouvelle séance et un nouveau log.
        # Le setup est d'abord validé pour qu'une annulation du sélecteur ne crée
        # pas de fichier vide ni ne clôture la séance en cours. Le bouton
        # "Nouvelle session" passe False car il gère déjà ce cycle lui-même.
        if start_new_session:
            self._start_automatic_session()

        if self.logger is not None:
            self.logger.set_workout_file(
                self.workoutWidget.workout.filename
            )

        self.workoutSplitCalculator.reset(
            self.workoutWidget.workout
        )

        self._workout_split_last_sample_index = 0

        self.splitModeWorkout.setEnabled(True)

        self.workoutWidget.setVisible(True)
        self.metronome_container.setVisible(True)

        self.state.rower.calculator.set_power_calibration_workout(
            self.workoutWidget.workout,
            start_elapsed= (
                0.0 if replay_mode else None
            ),
        )

        self._apply_split_mode_preference()

        return True

    # -------------------------------------------------------------------------
    def _callback_open_analyzer(self) -> None:

        filename, _ = QFileDialog.getOpenFileName(
            self,
            get_text("LOG_FILE_SELECT"),
            str(self.user_manager.logs_dir()),
            get_text("LOG_FILE_EXT"),
        )

        if not filename:
            return

        self.analyzer_window = AnalyzerWindow(
            filename,
        )

        self.analyzer_window.show()

    # -------------------------------------------------------------------------
    def _finalize_history_session(self) -> None:

        if not self.history.enabled:
            return
        
        try:
            self.history.finalize(
                self.state.snapshot().rowerdata,
                workout_file= self.logger.workout_file if self.logger is not None else None,
                rower_name= self.logger.rower_name if self.logger is not None else None,
            )

        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.warning(
                self,
                get_text("HISTORY_TITLE"),
                f"{get_text('HISTORY_SAVE_ERROR')}\n{exc}",
            )

    # -------------------------------------------------------------------------
    def _callback_show_history(self) -> None:

        HistoryDialog(
            self.user_manager.logs_dir().parent / "history.json",
            parent= self,
        ).exec()

    # -------------------------------------------------------------------------
    def _callback_open_plot_wo(self) -> None:

        filename, _ = QFileDialog.getOpenFileName(
            self,
            get_text("WORKOUT_FILE_SELECT"),
            str(WORKOUTS_DIR),
            get_text("WORKOUT_FILE_EXT"),
        )

        if not filename:
            return

        try:
            self.plot_workout_window = (
                WorkoutPlotWindow(
                    filename,
                )
            )

            self.plot_workout_window.show()

        except Exception as exc:

            QMessageBox.warning(
                self,
                get_text("ERROR"),
                f"{get_text("ERR_LOAD_WORKOUT")}\n{exc}",
            )

    # -------------------------------------------------------------------------
    def _secondary_toggled(
        self,
        enable_ref: str,
        widget: MetricWidget,
        checked: bool,
    ) -> None:

        # Le setattr va nous aider à émuler un passage par référence.
        # Ex: si enable_ref="pace_enabled" on obtient l'équivallent de:
        #     self.settings.pace_enabled = checked
        setattr(self.settings, enable_ref, checked)

        save_settings(
            self.settings,
            self.user_manager.settings_file(),
        )

        widget.setSecondaryVisible(checked)

    # -------------------------------------------------------------------------
    def _callback_pace_toggled(
        self,
        checked: bool,
    ) -> None:

        self._secondary_toggled(
            "pace_enabled",
            self.speedWidget,
            checked
        )

    # -------------------------------------------------------------------------
    def _callback_max_power_toggled(
        self,
        checked: bool,
    ) -> None:

        self._secondary_toggled(
            "max_power_enabled",
            self.powerWidget,
            checked
        )

    # -------------------------------------------------------------------------
    # Note: ceci est une méthode Qt, applelée à la fermeture du widget
    def closeEvent(self, event: QCloseEvent) -> None:

        # Arrête d'abord la source pour figer le dernier instantané disponible.
        if self.state.source is not None:
            self.state.source.stop()

        # Le logger reste ouvert jusqu'au finally de main.py.
        self._finalize_history_session()

        # Ferme les fenêtres outils.
        for window in (
            getattr(self, "analyzer_window", None),
            getattr(self, "plot_workout_window", None),
        ):
            if window is not None:
                window.close()

        event.accept()

    # -------------------------------------------------------------------------
    def _close_workout(self) -> None:

        self.workoutWidget.reset()

        self.workoutSplitCalculator.reset()
        self._workout_split_last_sample_index = 0

        self.workoutWidget.setVisible(False)
        self.metronome_container.setVisible(False)

        self.splitModeWorkout.setChecked(False)
        self.splitModeWorkout.setEnabled(False)


        if self.logger is not None:
            self.logger.set_workout_file(None)

        self.state.rower.calculator.set_power_calibration_workout(None)

        self._apply_split_mode_preference()

        self.centralWidget().adjustSize()
        self.resize(
            self.sizeHint()
        )

    # -------------------------------------------------------------------------
    def _session_or_workout_active(self) -> bool:

        rowerdata = self.state.snapshot().rowerdata

        if USE_REPLAY:
            session_active: bool = (
                self.state.source is not None
                and self.state.source.is_running
            )
        else:
            session_active: bool = (
                rowerdata.elapsed_time > 0.0
            )

        workout_active: bool = self.workoutWidget.running

        return session_active or workout_active

    # -------------------------------------------------------------------------
    def _callback_open_settings(self) -> None:

        if self._session_or_workout_active():

            QMessageBox.information(
                self,
                get_text("SETTINGS"),
                get_text("WARN_NO_SETTINGS"),
            )
            return

        old_language_setting: str = self.settings.language

        dialog = SettingsDialog(
            settings= self.settings,
            curr_user= self.user_manager.get_current_user(),
            parent= self,
        )

        if dialog.exec() != QDialog.Accepted:
            return

        dialog.apply_to(
            self.settings
        )

        save_settings(
            self.settings,
            self.user_manager.settings_file(),
        )

        self._apply_split_mode_preference()

        if self.settings.language != old_language_setting:
            QMessageBox.information(
                self,
                get_text("SETTINGS"),
                get_text("LANGUAGE_RESTART_REQUIRED"),
            )

    # -------------------------------------------------------------------------
    def _apply_split_mode_preference(self) -> None:

        mode: str = self.settings.split_mode

        # Si le choix par défaut de l'utilisateur est "Workout"
        # alors on force à "Normal" si aucun Workout n'est chargé
        # mais on applique Split Mode = "Workout" si un .wo est chargé.
        # Note: Si un .wo est chargé, alors workoutWidget est visible.
        # Si le choix par défaut est "Workout", on ne peut l'utiliser
        # que lorsqu'un Workout est effectivement chargé.
        if (
            mode == SPLIT_MODES_WORKOUT
            and not self.splitModeWorkout.isEnabled()
        ):
            mode = SPLIT_MODES_NORMAL

        mode_index: int = SPLIT_MODES.index(mode)

        button = self.splitModeGroup.button(mode_index)

        if button is not None:
            button.setChecked(True)

        self._set_split_mode(mode_index)

    # -------------------------------------------------------------------------
    def _callback_show_about(self) -> None:

        year: int = datetime.date.today().year

        info: str = (
            f"{get_text("WINDOW_TITLE")}\n"
            f"{get_text("ABOUT_INFO")}\n"
            f"{get_text("VERSION")} {VERSION}\n"
            f"{get_text("AUTHOR")}: fphenix (@ github & @ hotmail.com)\n"
            f"(c){str(year)}"
        )

        QMessageBox.information(
            self,
            f"{get_text("MENU_ABOUT")}: {get_text("WINDOW_TITLE")}",
            info,
        )

    # -------------------------------------------------------------------------
    # We ignore the 'MAX_POWER_FILTER' max values
    # We average the consecutive 'MAX_POWER_WINDOW_WIDTH' values
    # for instance, with 3 and 5 respectively, values at indices
    # 0, 1 and 2 are ignored, then values at indices 3, 4, 5, 6 and 7
    # are used to get the average max power value.
    def _compute_max_power(self, inst_power_value: float) -> float:

        self.max_power_list.append(inst_power_value)
        self.max_power_list = sorted(
            self.max_power_list,
            reverse= True
        )[:MAX_POWER_FILTER+MAX_POWER_WINDOW_WIDTH]

        filtered_max_power: list[float] = self.max_power_list[MAX_POWER_FILTER:]
        nb_filtered_values: int = len(filtered_max_power)

        return (
            0.0
            if nb_filtered_values < 1
            else sum(filtered_max_power) / float(nb_filtered_values)
        )
