# Publikacja LernBetter na GitHubie

Repozytorium zawiera kod, pliki z przypiętymi zależnościami, dokumentację i testy. Środowiska Pythona, wynik kompilacji sieciowej, paczki instalacyjne, wagi modeli, pliki użytkowników oraz prywatny klucz wydania są pomijane przez Git. Klucz publiczny `packaging/trusted-update.pub` służy do sprawdzania podpisów aktualizacji i należy do źródeł.

## Pierwszy push

Utwórz puste repozytorium na GitHubie. W głównym folderze LernBetter wykonaj:

```powershell
git init -b main
git add .
git status --short
git diff --cached --stat
git commit -m "Initial import of LernBetter"
git remote add origin https://github.com/TWOJ-LOGIN/LernBetter.git
git push -u origin main
```

Kod i dokumentacja LernBetter są dostępne na [licencji MIT](../LICENSE). Informacje licencyjne komponentów zewnętrznych znajdują się m.in. w `web`, `voices`, `packaging/ai-tools` i `packaging/media-tools`.

## Numeracja wersji

Wersje mają format `MAJOR.MINOR.PATCH`. W trakcie rozwoju przed 1.0 nowa funkcja podnosi numer MINOR, a poprawka numer PATCH. Tytuł pull requesta zaczyna się od numeru wersji, np. `0.5.0 — Mylone pojęcia`. Tag wydania ma prefiks `v`, np. `v0.5.0`.

## Budowa pełnej paczki offline

Zwykły start ze źródeł jest opisany w [README](../README.md). Pełna paczka offline dodatkowo korzysta z modeli, głosów, narzędzi multimedialnych i zestawu lokalnych pakietów Pythona. Zależności Pythona można wcześniej pobrać na Windowsie x64:

```powershell
py -3.12 -m pip --isolated download --only-binary=:all: --require-hashes -r packaging/requirements-win.lock -d packaging/wheelhouse
```

- Modele AI pobiera `py -3.12 packaging/fetch_ai_models.py`. Pochodzenie pozostałych zasobów opisują [zasoby AI](../packaging/ai-tools/README.md), [zasoby multimedialne](../packaging/media-tools/README.md) i karty w katalogu `voices`.
- Skrypty `packaging/build_runtime.py` i `packaging/build_release.py` budują środowisko Windows i podpisane wydanie. Do podpisu wymagany jest lokalny klucz prywatny, który pasuje do przypiętego klucza publicznego. Szczegóły procesu są w [opisie etapu 19](stage-19.md).
- Archiwum offline o rozmiarze około 6 GB przechowuj poza historią repozytorium. Przed załączeniem wydania sprawdź [limity GitHub Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases).

Opisy etapów dokumentują rozwój projektu. Starsze instrukcje mogą przedstawiać HTTPS, parowanie i inne funkcje wcześniejszych wersji. Aktualny sposób uruchamiania jest w [README](../README.md).
