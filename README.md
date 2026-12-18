# JobSwipe

[![CI](https://github.com/Peleony/jobswipe/actions/workflows/ci.yml/badge.svg)](https://github.com/Peleony/jobswipe/actions/workflows/ci.yml)
[![Docker images](https://github.com/Peleony/jobswipe/actions/workflows/docker.yml/badge.svg)](https://github.com/Peleony/jobswipe/actions/workflows/docker.yml)

**Mniej scrollowania. Szybsza decyzja.** JobSwipe to aplikacja typu swipe dla osób młodych, studentów i kandydatów bez długiej ścieżki kariery. Zamiast ręcznie przeglądać dziesiątki niepasujących ogłoszeń, użytkownik szybko zapisuje potencjalnie dobre oferty albo trwale pomija te, które nie odpowiadają jego ograniczeniom.

Projekt jest jednocześnie aplikacją produktową i przykładem praktycznego projektu full-stack/DevOps: FastAPI, React, SQLite, Docker Compose, integracje z zewnętrznymi API, deduplikacja danych, throttling importów, trwały stan providerów oraz separacja sekretów.

## Problem

Tradycyjne portale pracy zakładają, że kandydat wie, jakiej kategorii lub stanowiska szuka. Osoba wchodząca na rynek pracy często musi sprawdzać wiele branż naraz i ręcznie odrzucać ogłoszenia, dla których:

- nie ma prawa jazdy kat. B, SEP, UDT lub innych uprawnień,
- nie może pracować nocami albo w weekendy,
- nie chce pracować w gastronomii, sprzedaży obywatelskiej lub fizycznym magazynie,
- nie spełnia wymaganego doświadczenia,
- nie chce umowy prowizyjnej, B2B ani wyłącznie prowizyjnej.

Zwykłe odświeżenie listy nie pomaga, bo odrzucone oferty wracają. JobSwipe pozwala zbudować własny, trwały strumień decyzji: w prawo zapisuję, w lewo pomijam, a pominięte oferty można później przejrzeć i przywrócić.

## Najważniejsze funkcje

- talia ofert przesuwanych jak w aplikacjach typu swipe,
- trwałe pomijanie ofert i lista „Pominięte” z możliwością przywrócenia,
- cofanie ostatniej decyzji,
- filtry pisane językiem kandydata, np. „Nie mam prawa jazdy kat. B”,
- filtry branż i wymaganych uprawnień,
- zapisane oferty do późniejszej aplikacji,
- lokalnie przechowywane Master CV i prompt pomocniczy bez wysyłania CV do backendu,
- import ofert z wielu providerów,
- scalanie duplikatów z zachowaniem wszystkich źródeł,
- bezpieczne limity API i trwały stan paginacji,
- uruchomienie lokalne lub kontenerowe przez Docker Compose.

## Architektura w skrócie

```mermaid
flowchart LR
    U[Użytkownik] --> F[React/Vite/Nginx]
    F -->|/api| B[FastAPI backend]
    B --> DB[(SQLite WAL)]
    B --> J[Jooble API]
    B --> A[Adzuna API]
    B --> E[ePraca/CBOP SOAP]

    subgraph Import i deduplikacja
      J --> P[Providerzy]
      A --> P
      E --> P
      P --> C[Cleaner/tagowanie]
      C --> M[Merge canonical listing]
      M --> DB
    end
```

Szczegóły: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Status providerów ofert

| Provider | Stan | Aktywacja | Uwagi |
|---|---|---|---|
| Jooble | działający | `JOOBLE_API_KEY` | paginacja partiami, lokalny dzienny limit |
| Adzuna | zaimplementowany | `ADZUNA_APP_ID` + `ADZUNA_APP_KEY` | paginacja i rotacja haseł/lokalizacji |
| ePraca/CBOP | zaimplementowany, celowo wyłączony | `EPRACA_ENABLED=true` + `EPRACA_PARTNER` | wymagany partner przypisany przez MRPiPS |
| Demo | fallback lokalny | `DEMO_DATA=auto/true` | tylko gdy nie ma prawdziwego providera |

Szczegóły konfiguracji i limitów: [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md).

## Szybki start — Docker Compose

```sh
cp .env.example .env
# uzupełnij wybrane klucze API w .env
docker compose up -d --build
```

- frontend: `http://localhost:8080`
- backend API: `http://localhost:8000`
- healthcheck: `http://localhost:8080/healthz`
- baza SQLite: nazwany wolumen `jobswipe_data`

Sekrety są przekazywane wyłącznie do kontenera backendu. Frontend nie otrzymuje kluczy providerów.

Zatrzymanie:

```sh
docker compose down
```

Usunięcie danych wymaga dodatkowo usunięcia wolumenu; zwykłe `down` go nie usuwa.

## Szybki start — lokalnie bez Dockera

Wymagania: Python 3.11+, Node.js 22+, npm.

Backend:

```sh
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python backend/seed.py
.venv/Scripts/python -m uvicorn --app-dir backend app.main:app --reload --host 127.0.0.1 --port 8000
```

Na Linux/macOS użyj `.venv/bin/python` zamiast `.venv/Scripts/python`.

Frontend:

```sh
cd frontend
npm ci
npm run dev
```

Vite zwykle wystawia frontend na `http://localhost:5173` i proxy `/api` do backendu na porcie 8000.

## Konfiguracja

Konfiguracja jest odczytywana z `.env` w katalogu głównym, opcjonalnie uzupełnianego przez `backend/.env`. Zmienne już ustawione w środowisku procesu mają pierwszeństwo. `.env` nie powinien trafiać do repozytorium.

Najważniejsze zmienne:

| Zmienna | Domyślnie | Znaczenie |
|---|---:|---|
| `DEMO_DATA` | `auto` | fallback na oferty demonstracyjne |
| `DATABASE_PATH` | `backend/data/jobswipe.db` | lokalizacja SQLite poza Dockerem |
| `CORS_ORIGINS` | localhost:8080,5173 | dozwolone originy frontendu |
| `JOB_MAX_AGE_DAYS` | `21` | wiek po którym nieodświeżane oferty są usuwane |
| `JOOBLE_API_KEY` | puste | włącza Jooble |
| `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` | puste | włącza Adzunę |
| `EPRACA_ENABLED` | `false` | jawna blokada CBOP |
| `EPRACA_PARTNER` | puste | identyfikator partnera przypisany przez MRPiPS |

Pełna tabela: [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md#zmienne-srodowiskowe).

## Import, czyszczenie i deduplikacja

Backend zapisuje jedną kanoniczną kartę oferty oraz osobne snapshoty źródeł. Dzięki temu ta sama oferta znaleziona w Jooble i Adzunie nie pojawia się jako dwie karty, ale informacja o obu źródłach zostaje zachowana.

Najważniejsze reguły:

1. dopasowanie po identyfikatorze providera,
2. dopasowanie po kanonicznym URL bez parametrów śledzących,
3. dopasowanie po znormalizowanym tytule, firmie i mieście,
4. priorytet danych z bardziej wiarygodnych źródeł,
5. zachowanie najlepszego/najpełniejszego opisu, pensji, typu umowy i tagów.

Szczegóły: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md#model-danych-i-deduplikacja).

## API

### `GET /healthz`

Prosty healthcheck używany także przez Docker Compose i Nginx.

### `GET /api/jobs`

Parametry: `city`, `require_salary`, wielokrotne `blocked_tags[]`, `blocked_industries[]`, `exclude_hashes[]`. Zwraca maksymalnie 50 ofert.

### `POST /api/jobs/search`

Wyszukiwanie tylko do odczytu z tymi samymi filtrami. Frontend przesyła historię wykluczonych hashy w JSON, żeby nie przekraczać limitów długości URL.

### `POST /api/jobs/refresh`

Uruchamia import ze skonfigurowanych providerów. Odpowiedź zawiera łączne liczniki oraz osobne sekcje `jooble`, `adzuna` i `epraca`, gdy provider jest aktywny. Nieudany provider nie usuwa danych innych źródeł.

## Testy i weryfikacja

Backend:

```sh
.venv/Scripts/python -m pytest backend/tests -q
```

Frontend:

```sh
cd frontend
npm test
npm run build
```

Docker Compose:

```sh
docker compose config --quiet
```

Testy backendu obejmują m.in. cleaner, pensje, tagi, deduplikację, migrację źródeł, limity Jooble, throttling ePraca oraz mockowaną paginację Adzuny. Testy nie używają prawdziwych kluczy ani produkcyjnych API.

## DevOps i deployment

Aktualnie zaimplementowany stack obejmuje:

- multi-stage build frontendu (`node:22-alpine` → `nginx:1.27-alpine`),
- backend `python:3.12-slim` uruchamiany jako użytkownik nieuprzywilejowany,
- healthcheck backendu,
- restart policy `unless-stopped`,
- trwały wolumen SQLite,
- proxy `/api` w Nginx,
- separację sekretów do backendu.

`docker-compose.deploy.yml` jest przygotowywany jako osobny overlay deploymentowy. Dokument [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) opisuje aktualny stan oraz propozycję bardziej „portfolio’owego” wdrożenia: reverse proxy z TLS, backupy SQLite, observability, CI/CD, hardening i rollback.

## Prywatność i bezpieczeństwo

- Kandydat nie zakłada konta.
- Master CV nie jest wysyłane do backendu ani do API AI.
- Filtry i zapisane oferty są trzymane w `localStorage` przeglądarki.
- Klucze providerów są używane wyłącznie po stronie backendu.
- Błędy providerów nie zawierają pełnych URL-i z parametrami uwierzytelniającymi.
- ePraca/CBOP jest domyślnie wyłączone i ma trwały throttle nawet po wpisaniu partnera.
- Linki są normalizowane, a parametry śledzące typu `utm_*` są usuwane przy deduplikacji.

## Struktura repozytorium

```text
backend/app/            FastAPI, modele, cleaner, SQLite, providerzy
backend/tests/          testy backendu i integracji z mockami
backend/seed.py         ręczny import/seed bazy
frontend/src/           React, talia, filtry, listy, storage, prompt CV
frontend/public/        manifest i ikony PWA-ready
docs/                   architektura, integracje i deployment
docker-compose.yml      lokalny stack developerski
docker-compose.deploy.yml  overlay deploymentowy w przygotowaniu
```

## Ograniczenia

- Reguły tagów są heurystyką tekstową, nie gwarancją prawdziwości ogłoszenia.
- Adzuna zwraca jedynie fragment opisu i nie podaje jednoznacznego okresu wynagrodzenia.
- ePraca/CBOP wymaga formalnej autoryzacji partnera.
- SQLite jest dobrym wyborem dla pojedynczej instancji, ale docelowo może zostać zastąpiony PostgreSQL przy skalowaniu.
- Manifest jest przygotowany pod PWA, ale aplikacja nie ma jeszcze service workera ani pełnego trybu offline.

## Licencja

Projekt jest udostępniony na licencji MIT. Zasady wkładu opisuje [CONTRIBUTING.md](CONTRIBUTING.md).
