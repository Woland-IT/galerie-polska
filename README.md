# Galerie sztuki i wystawy w Polsce

Prosta strona z aktualnymi i nadchodzącymi wystawami w galeriach sztuki w największych miastach: Warszawa, Kraków, Wrocław, Łódź, Poznań, Trójmiasto, Katowice i okolice (GZM) oraz Szczecin. Przy każdym mieście jest też krótki katalog galerii publicznych, niezależnych i komercyjnych.

**Strona:** https://woland-it.github.io/galerie-polska/

## Jak to działa

- `index.html` – jednostronicowa strona (zakładki miast, sekcje „Trwają teraz” i „Wkrótce”, katalog galerii, filtr bezpłatnych), czyta dane z `data/exhibitions.json` i `data/galleries.json`.
- `data/exhibitions.json` i `data/exhibitions.csv` – lista wystaw (tytuł, galeria, miasto, data rozpoczęcia i zakończenia, wstęp wolny jeśli znany, link, źródło).
- `data/galleries.json` – ręcznie zestawiony katalog galerii (nazwa, rodzaj, adres, strona).
- `scripts/update.py` – pobiera dane (tylko biblioteka standardowa Pythona). Gdy któreś źródło nie odpowie, zostają jego poprzednie, wciąż aktualne wystawy. Duplikaty między źródłami są scalane. Duże muzea i domy aukcyjne są pomijane.
- `.github/workflows/update.yml` – GitHub Actions uruchamia skrypt co 3 dni (06:00 UTC, 07:00 czasu polskiego) i zapisuje zmiany. Można też uruchomić ręcznie: zakładka **Actions → Aktualizacja wystaw → Run workflow**.

Wystawy, które kończą się w ciągu 14 dni, mają oznaczenie „kończy się wkrótce”.

## Źródła

- [artinfo.pl](https://artinfo.pl/wydarzenia/trwajace) – trwające i nadchodzące wydarzenia w galeriach,
- [bywa.my](https://bywa.my/) – wystawy w Warszawie (tylko galerie),
- [kultour.pl](https://kultour.pl/kalendarz/) – kalendarz wystaw, odfiltrowany do galerii,
- strony galerii: [Zachęta](https://zacheta.art.pl/pl/wystawy), [CSW Zamek Ujazdowski](https://u-jazdowski.pl/program/wystawy), [BWA Wrocław](https://bwa.wroc.pl/rodzaj-wydarzenia/wystawa/), [BWA Katowice](https://bwa.katowice.pl/wystawy/), [Galeria Miejska Arsenał](https://arsenal.art.pl/wystawy/), [Galeria Miejska we Wrocławiu](https://galeriamiejska.pl/), [Kordegarda](https://nck.pl/kordegarda), [Galeria Test](https://www.galeriatest.pl/), [Galeria XX1](https://www.galeriaxx1.pl/), [13 Muz](https://13muz.eu/).

Daty i godziny otwarcia mogą się zmienić — przed wizytą warto sprawdzić stronę galerii. „Katowice i okolice” obejmują miasta GZM (np. Chorzów, Bytom, Gliwice, Sosnowiec, Zabrze). Trójmiasto to Gdańsk, Gdynia i Sopot.

## Lokalnie

```
python3 scripts/update.py
python3 -m http.server   # i otwórz http://localhost:8000
```
