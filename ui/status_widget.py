from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QHBoxLayout,
    QWidget,
)

from setup.utils import is_between
from setup.lang import get_text
from setup.constants import USE_REPLAY
from setup.cnx_enum import CnxState

# =============================================================================
class StatusWidget(QWidget):

    def __init__(self, title: str = "Bluetooth") -> None:
        
        super().__init__()

        self.title: str = title
        self.username: str = ""

        self._init_tables()

        self._create_ui()

    # ------------------------------------------------------------------
    def _init_tables(self) -> None:

        self.STATUS_TEXT: list[str] = [
            get_text("CNX_CONNECTED"),
            get_text("CNX_SEEKING"),
            get_text("CNX_DISCONNECTED"),
            get_text("CNX_PAUSE"),
            get_text("CNX_STOPPED"),
            get_text("CNX_REPLAY"),
        ]

        self.STATUS_COLORS: list[str] = [
            "#3CB043", # CNX_CONNECTED
            "#F5B041", # CNX_SEEKING
            "#D64541", # CNX_DISCONNECTED
            "#8B4E08", # CNX_PAUSE
            "#5A05B7", # CNX_STOPPED
            "#AA00CC", # CNX_REPLAY
        ]

    # ------------------------------------------------------------------
    def _create_ui(self) -> None:

        layout = QHBoxLayout(self)

        self.bt_led_label = QLabel("●")
        self.bt_led_label.setAlignment(Qt.AlignCenter)

        self.bt_title_label = QLabel(self.title)

        self.state_led_label = QLabel("●")
        self.state_led_label.setAlignment(Qt.AlignCenter)

        self.state_text_label = QLabel("---")

        self.user_label = QLabel()

        layout.addWidget(self.bt_led_label)
        layout.addWidget(self.bt_title_label)
        layout.addStretch()
        layout.addWidget(self.user_label)
        layout.addStretch()
        layout.addWidget(self.state_led_label)
        layout.addWidget(self.state_text_label)

        self.bt_status()
        self.set_status(CnxState.SEEKING)

    # -------------------------------------------------------------------------
    def _get_color(self, status: CnxState) -> str:
        
        if is_between(
            status.value, 0, len(self.STATUS_COLORS),
            strict_min= False, strict_max= True
        ):
            return self.STATUS_COLORS[status.value]
        
        return "#808080"

    # -------------------------------------------------------------------------
    def _get_text(self, status: CnxState) -> str:
        
        if is_between(
            status.value, 0, len(self.STATUS_COLORS),
            strict_min= False, strict_max= True
        ):
            return self.STATUS_TEXT[status.value]
        
        return "???"
    
    # -------------------------------------------------------------------------
    def bt_status(self) -> None:

        if USE_REPLAY:
            color: str = self._get_color(CnxState.DISCONNECTED)

        else:
            color = self._get_color(CnxState.CONNECTED)

        self.bt_led_label.setStyleSheet(
            f"""
            QLabel {{
                color: {color};
                font-size:22px;
                font-weight:bold;
            }}
            """
        )

    # -------------------------------------------------------------------------
    def set_status(self, status: CnxState) -> None:

        color: str = self._get_color(status)
        text: str  = self._get_text(status)

        self.state_led_label.setStyleSheet(
            f"""
            QLabel {{
                color: {color};
                font-size:22px;
                font-weight:bold;
            }}
            """
        )

        self.state_text_label.setText(text)

    # -------------------------------------------------------------------------
    def set_username(self, user: str) -> None:

        self.username: str = user
        self.user_label.setText(
            f"{get_text("ACTIVE_USER")}: {self.username}"
        )
        