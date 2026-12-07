# -*- coding: utf-8 -*-
import os
from src.planowanie.pog_base import BasePobierzPOGImpl
from src.planowanie.pog_common import POGCore, to_ascii_name


class PobierzPOGProjektowaneImpl(BasePobierzPOGImpl):
    """
    Narzędzie pobierania i wizualizacji PROJEKTOWANYCH (w trakcie opracowania) Planów Ogólnych Gmin (POG).
    Obsługuje wybór pojedynczej gminy, całego powiatu lub całego województwa.
    """

    IS_UCHWALONY = False
    SEARCH_TYPE_LABEL = "PROJEKTOWANYCH"
    PROGRESSOR_LABEL = "Pobieranie projektowanych planów ogólnych..."
    PROCESSING_PREFIX = "Przetwarzanie projektu planu"
    SUMMARY_TITLE = "PODSUMOWANIE PROJEKTÓW DLA OBSZARU"
    SUMMARY_FOUND_LABEL = "Pobrano pliki projektów planu"
    SUMMARY_MISSING_LABEL = "Gminy bez projektu planu w Rejestrze"

    def _build_output_names(self, nazwa, t6, out_dir):
        ascii_name = to_ascii_name(nazwa)
        clean_tag = f"Projekt_{ascii_name}_{t6}" if t6 else f"Projekt_{ascii_name}"
        html_tag = f"{ascii_name}_{t6}" if t6 else ascii_name
        return (
            clean_tag,
            f"Projekt: {nazwa}",
            os.path.join(out_dir, f"{html_tag}_projekt_podglad.html"),
            f"Projekt POG: {nazwa}",
        )

    def _format_not_found_message(self, nazwa, teryt, status_ru):
        msg = f"Dla gminy {nazwa} ({teryt}) nie znaleziono projektu planu ogólnego w Rejestrze Urbanistycznym."
        if status_ru:
            msg += f"\nStan w Rejestrze Urbanistycznym: {status_ru}."
        if status_ru and POGCore.RU_STATUS_OBOWIAZUJACY in status_ru:
            msg += "\nGmina ma już obowiązujący plan – pobierzesz go narzędziem: 'Plany ogólne gmin - uchwalone (obowiązujące)'."
        return msg
