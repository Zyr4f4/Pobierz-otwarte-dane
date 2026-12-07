# -*- coding: utf-8 -*-
from src.planowanie.pog_base import BasePobierzPOGImpl
from src.planowanie.pog_common import POGCore


class PobierzPOGUchwaloneImpl(BasePobierzPOGImpl):
    """
    Narzędzie pobierania i wizualizacji UCHWALONYCH (obowiązujących) Planów Ogólnych Gmin (POG).
    Obsługuje wybór pojedynczej gminy, całego powiatu lub całego województwa.
    """

    IS_UCHWALONY = True
    SEARCH_TYPE_LABEL = "UCHWALONYCH"
    PROGRESSOR_LABEL = "Pobieranie uchwalonych planów ogólnych..."
    PROCESSING_PREFIX = "Przetwarzanie planu ogólnego"
    SUMMARY_TITLE = "PODSUMOWANIE OBSZARU"
    SUMMARY_FOUND_LABEL = "Znaleziono i pobrano uchwalone plany"
    SUMMARY_MISSING_LABEL = "Gminy bez obowiązującego planu ogólnego"

    def _format_not_found_message(self, nazwa, teryt, status_ru):
        msg = f"Dla gminy {nazwa} ({teryt}) nie znaleziono obowiązującego planu ogólnego."
        if status_ru:
            msg += f"\nStan w Rejestrze Urbanistycznym: {status_ru}."
        if status_ru and any(s in status_ru for s in POGCore.RU_STATUSY_PROJEKT):
            msg += "\nProjekt planu pobierzesz narzędziem: 'Plany ogólne gmin - projektowane (w opracowaniu)'."
        return msg
