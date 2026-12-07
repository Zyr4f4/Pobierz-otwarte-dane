# 3. Ewidencja Gruntów i Budynków

[← Powrót do strony głównej](../README.md)

### <b>13. Obrys działek/obrębów/gmin/powiatów/województw (ULDK)</b>
  
Dostępne są trzy metody wyboru obiektów:
- Kliknięcie na mapie (wskazanie punktu ołówkiem)
- Wybór wg numeru TERYT (możliwość podania wielu identyfikatorów po przecinku)
- Kaskadowy wybór z listy (Województwo -> Powiat -> Gmina -> Obręb)

<img width="765" height="521" alt="image" src="https://github.com/user-attachments/assets/5f9cf0ab-33e9-4d03-ba8e-bcc66b07c60f" />

Do prawidłowego działania listy kaskadowej niezbędne jest umieszczenie w folderze przybornika pliku `slownik_teryt.json`. W razie jego braku narzędzie pobierze go automatycznie. W razie potrzeby jego manualnej aktualizacji, można to zrobić za pomocą dołączonego skryptu `pobieracz_slownika_JST.py`.

### <b>14. Obrys działek/budynków (WFS)</b>

Alternatywa dla ULDK oparta o zbiorczą usługę WFS EGiB. Pozwala na pobieranie danych za pomocą poligonów lub linii (rysowanie odręczne lub wskazanie warstwy). Narzędzie automatycznie dzieli zapytanie na kafelki i rozbija atrybuty WFS na dedykowane kolumny w geobazie.

<img width="768" height="287" alt="image" src="https://github.com/user-attachments/assets/d46f000e-ec2b-44fd-85ac-42dc9cd67996" />
