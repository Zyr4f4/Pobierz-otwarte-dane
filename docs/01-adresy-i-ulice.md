# 1. Adresy i ulice - Państwowy Rejestr Granic

[← Powrót do strony głównej](../README.md)

### <b>1. Punkty adresowe (KINA)</b>

Pobiera punkty adresowe udostępniane poprzez Krajową Integrację Numeracji Adresowej (WFS). Do wyboru pobieranie za pomocą istniejącej warstwy / narzędzia odręcznego lub kodu TERYT (powiat / gmina). Narzędzie automatycznie kafelkuje obszar zapytania i zapisuje kompletne atrybuty adresowe.

<img width="715" height="359" alt="image" src="https://github.com/user-attachments/assets/30bf9b90-7f61-4d98-b0ca-8f4976e02559" />

### <b>2. Osie ulic (KINA)</b>

Pobiera osie ulic i placów udostępniane poprzez Krajową Integrację Numeracji Adresowej (WFS). Do wyboru pobieranie za pomocą istniejącej warstwy / narzędzia odręcznego lub kodu TERYT, z automatycznym kafelkowaniem zapytania.

<img width="715" height="350" alt="image" src="https://github.com/user-attachments/assets/907e42c2-b10c-413b-8916-b37aad861d0a" />

### <b>3. Geokodowanie adresów (UUG)</b>

Narzędzie umożliwia masowe geokodowanie tabelarycznych danych adresowych (tabela geobazy, arkusz Excel, plik CSV, warstwa obiektowa) za pomocą oficjalnej **Uniwersalnej Usługi Geokodowania (UUG)** GUGiK.
- Wymaga wskazania kolumny z miejscowością oraz opcjonalnie kolumn z ulicą i numerem porządkowym (obsługuje zarówno strukturę uliczną, jak i miejscowości bez wydzielonych ulic).
- Opcjonalna kolumna z nazwą gminy, powiatu lub kodem TERYT oraz kaskadowy filtr obszaru TERYT (Województwo -> Powiat -> Gmina) pozwalający jednoznacznie rozróżniać miejscowości o identycznych nazwach.
- Opcja wymogu odnalezienia ścisłego numeru porządkowego.
- Tworzy warstwę punktową w układzie współrzędnych PL-1992 (EPSG:2180) wraz z precyzyjnymi atrybutami (TERYT, SIMC, ULIC, współrzędne X/Y oraz stopień dokładności dopasowania adresu).
