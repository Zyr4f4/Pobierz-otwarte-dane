# 8. Dane innych instytucji

[← Powrót do strony głównej](../README.md)

### <b>32. Stacje jakości powietrza (GIOŚ)</b>

Pobiera dane o stacjach pomiarowych jakości powietrza z oficjalnego API Głównego Inspektoratu Ochrony Środowiska (GIOŚ) – tożsamego ze źródłem danych modułu IoT Geoportal.gov.pl.

- **Zakres przestrzenny:** Cała Polska, kaskadowy wybór ze słownika TERYT (Województwo -> Powiat z pobraniem geometrii granicy z ULDK/PRG) lub przycięcie do zadanego obszaru (rysowany poligon bądź warstwa wektorowa).
- **Polski Indeks Jakości Powietrza:** Pobiera bieżącą ocenę ogólną (Bardzo dobry, Dobry, Umiarkowany, Dostateczny, Zły, Bardzo zły) oraz cząstkowe indeksy dla PM10, PM2.5, NO2, SO2, O3 wraz ze wskazaniem zanieczyszczenia krytycznego.
- **Rzeczywiste stężenia substancji:** Odpytuje czujniki pomiarowe stacji i zapisuje najnowsze zmierzone stężenia [µg/m³] dla PM10, PM2.5, dwutlenku azotu (NO2), dwutlenku siarki (SO2), ozonu (O3) i tlenku węgla (CO).
- **Zapis i wizualizacja:** Zapis bezpośrednio do klasy obiektów punktowych w Geodatabase projektu (`Stacje_jakości_powietrza_GIOŚ`) z automatycznym dodaniem warstwy do aktywnej mapy ArcGIS Pro pod nazwą `Stacje jakości powietrza (GIOŚ)`.

### <b>33. Stacje ładowania EV i paliw alternatywnych</b>

Pobiera dane o ogólnodostępnych stacjach ładowania pojazdów elektrycznych (EV) oraz stacjach tankowania paliw alternatywnych (wodór H2, sprężony gaz ziemny CNG, skroplony gaz ziemny LNG) z oficjalnego rejestru Ewidencji Infrastruktury Paliw Alternatywnych (EIPA UDT) – tożsamego ze źródłem danych modułu IoT Geoportal.gov.pl.

- **Zakres przestrzenny:** Cała Polska, kaskadowy wybór ze słownika TERYT (Województwo -> Powiat z pobraniem geometrii granicy z WFS PRG) lub przycięcie do zadanego obszaru (rysowany odręcznie poligon na mapie bądź warstwa wektorowa).
- **Filtrowanie rodzajów stacji:** Możliwość wyboru stacji ładowania EV, tankowania wodoru, CNG i LNG.
- **Bieżący status w czasie rzeczywistym:** Pobieranie aktualnej dostępności złączy (liczba wolnych punktów, zajętych oraz wyłączonych z powodu awarii).
- **Komplet atrybutów:** Zapis pełnych metadanych techniczno-handlowych (operator, kod operatora, adres, kontakt, liczba punktów, specyfikacja złączy i moce w kW, cennik, godziny otwarcia, obsługiwane metody płatności, status badania technicznego UDT).
- **Zapis i wizualizacja:** Domyślny zapis do osobnych klas obiektów dla każdego rodzaju paliwa (`Stacje_ładowania_EV`, `Stacje_tankowania_wodoru`, `Stacje_tankowania_CNG`, `Stacje_tankowania_LNG`) z opcją zapisu zbiorczego (`Stacje_ładowania_EV_i_paliw_alternatywnych`) oraz automatycznym dodaniem warstw do aktywnej mapy ArcGIS Pro z polskimi nazwami.

### <b>34. Stacje hydrologiczne IMGW</b>

Pobiera dane o bieżących stanach wód ze stacji hydrologicznych (posterunków wodowskazowych) z oficjalnego serwisu otwartych danych Instytutu Meteorologii i Gospodarki Wodnej (IMGW-PIB) – tożsamego ze źródłem danych modułu IoT Geoportal.gov.pl.

- **Zakres przestrzenny:** Cała Polska, kaskadowy wybór ze słownika TERYT (Województwo -> Powiat z pobraniem geometrii granicy z ULDK/PRG) lub przycięcie do zadanego obszaru (rysowany poligon bądź warstwa wektorowa).
- **Bieżące parametry hydrologiczne:** Aktualny stan wody [cm], data i godzina pomiaru, temperatura wody [°C], przepływ [m³/s], zjawiska lodowe i zarastania, kilometr biegu rzeki, rzędna zera wodowskazu.
- **Ocena zagrożenia powodziowego:** Automatyczne porównanie ze stanem ostrzegawczym i alarmowym, wyliczenie statusu zagrożenia (*Stan normalny*, *Stan ostrzegawczy*, *Stan alarmowy*) oraz różnicy poziomu wody do stanu alarmowego w centymetrach.
- **Zapis i wizualizacja:** Zapis bezpośrednio do Geodatabase projektu (`Stacje_hydrologiczne_IMGW`) z automatycznym dodaniem do aktywnej mapy ArcGIS Pro pod nazwą `Stacje hydrologiczne (IMGW)`.
