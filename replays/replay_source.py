from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterator

import threading

import io
import csv
import zipfile

from pathlib import Path

from setup.utils import clamp_to_zero
from setup.lang import get_text
from setup.constants import (
    ALLOWED_REPLAY_EXT,
    LOGGER_FORMAT_CSV,
    LOGGER_FORMAT_ZIP,
    FILE_ENCODING_BOM,
)

# =============================================================================
class ReplaySource(ABC):

    def __init__(
        self,
        filename: str,
        speed: float = 1.0,
    ) -> None:

        self.filename: Path = Path(filename)

        suffix: str = self.filename.suffix.lower()

        self.source_type: str = suffix.removeprefix(".")

        if self.source_type not in ALLOWED_REPLAY_EXT:
            raise ValueError(
                f"{get_text("ERR_REPLAY_UNSUPP_LOG")} : {self.filename.suffix}"
            )

        self.speed: float = speed

        self._thread: threading.Thread | None = None
        self._running: bool = False

    # -------------------------------------------------------------------------
    def start(self) -> None:

        if self._running:
            return

        self._running = True
        self._thread = threading.Thread(
            target= self._run,
            daemon= True,
        )
        self._thread.start()

    # -------------------------------------------------------------------------
    def stop(self) -> None:
        
        self._running = False

        if self._thread is not None:
            self._thread.join(timeout= 5.0)
            self._thread = None

    # -------------------------------------------------------------------------
    # Abstract
    @abstractmethod
    def reset(self) -> None:
        raise NotImplementedError

    # -------------------------------------------------------------------------
    def restart(self) -> None:
        """
        Arrête le replay courant, réinitialise la source et
        recommence la lecture depuis le début.
        """

        self.stop()
        self.reset()
        self.start()

    # ------------------------------------------------------------------
    def _iter_rows(self) -> Iterator[dict[str, str]]:
        """
        Retourne les lignes du replay sous forme de dictionnaires.

        La source peut être un CSV direct ou un ZIP contenant un CSV.
        """

        if not self.filename.exists():
            self._running = False

            raise FileNotFoundError(
                f"Q1S Replay : {get_text("ERR_LOGFILE_NOT_FOUND")} : {self.filename}"
            )

        if self.source_type == LOGGER_FORMAT_CSV:
            yield from self._iter_csv_file(self.filename)
            return

        if self.source_type == LOGGER_FORMAT_ZIP:
            yield from self._iter_zip_file(self.filename)
            return

        raise ValueError(
            f"{get_text("ERR_REPLAY_UNSUPP_LOG")} : {self.source_type}"
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _csv_skip_row(csvfile: Iterator[str], skipnb: int = 1) -> None:

        _skipnb: int = clamp_to_zero(skipnb)

        for _ in range(_skipnb):
            next(csvfile, None)

    # ------------------------------------------------------------------
    @staticmethod
    def _iter_csv_file(
        filename: Path,
    ) -> Iterator[dict[str, str]]:

        with filename.open(
            "r",
            encoding= FILE_ENCODING_BOM,
            newline= "",
        ) as csvfile:
            
            # Les 2 premières lignes du fichier ne font pas partie
            # des données CSV. La ligne 3 contient le header.
            ReplaySource._csv_skip_row(csvfile, skipnb= 2)

            yield from csv.DictReader(csvfile)

    # ------------------------------------------------------------------
    @staticmethod
    def _iter_zip_file(
        filename: Path,
    ) -> Iterator[dict[str, str]]:

        with zipfile.ZipFile(filename, "r") as archive:

            # retrieve all .csv from the archive (there should be one but only one)
            ext: str = f".{LOGGER_FORMAT_CSV}"
            csv_names = [
                name
                for name in archive.namelist()
                if name.lower().endswith(ext)
                and not name.endswith("/")
            ]

            if not csv_names:
                raise ValueError(
                    f"{filename} : {get_text('ERR_ZIP_NO_FILE')}"
                )

            if len(csv_names) > 1:
                raise ValueError(get_text("ERR_ZIP_ONLY_1_FILE"))

            csv_name: str = csv_names[0]

            with archive.open(csv_name, "r") as raw_file:
                text_file = io.TextIOWrapper(
                    raw_file,
                    encoding= FILE_ENCODING_BOM,
                    newline= "",
                )

                try:
                    # Les 2 premières lignes sont des métadonnées et peuvent être passées.
                    ReplaySource._csv_skip_row(text_file, skipnb= 2)

                    yield from csv.DictReader(text_file)

                finally:
                    text_file.detach()

    # -------------------------------------------------------------------------
    @property
    def is_running(self) -> bool:

        return (
            self._running
            and self._thread is not None
            and self._thread.is_alive()
        )

    # -------------------------------------------------------------------------
    # Abstract
    @abstractmethod
    def _run(self) -> None:
        raise NotImplementedError

    # ------------------------------------------------------------------
    @staticmethod
    def csv_value(
        row: dict[str, str],
        *columns: str,
        default: float = 0.0,
    ) -> float:

        for column in columns:

            value = row.get(column)

            if value is None:
                continue

            value = value.strip()

            if not value:
                continue

            try:
                return float(value)

            except (TypeError, ValueError):
                continue

        return default
