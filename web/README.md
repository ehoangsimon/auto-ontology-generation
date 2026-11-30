# Domain ontology page (Angular)

The production front end of the ontology workshop: Angular 20.3, PrimeNG 20.4 (Lara preset in the brand colours),
PrimeIcons 7, Graphology + Sigma 3 for the neighbour graph, Marked for the report. French only.
It talks to the FastAPI service in `ontogen/api.py`; long steps run as background jobs (Cloud Tasks).

## Run locally

Node 20.19+ or 22 is required (`brew install node@22` puts it in `/opt/homebrew/opt/node@22/bin`).

```bash
.venv/bin/uvicorn ontogen.api:app --host 127.0.0.1 --port 8000
```

```bash
cd web && npm install && npx ng serve
```

Open http://localhost:4200. `/api` is proxied to the service (`proxy.conf.json`).
"Charger la démo" runs the whole flow on canned answers, with no API key.

## Background jobs

Without configuration, a job runs in a thread of the API process. To go through Cloud Tasks:

| Variable | Value |
| --- | --- |
| `ONTOGEN_TASKS_QUEUE` | `projects/<project>/locations/<region>/queues/<queue>` |
| `ONTOGEN_WORKER_URL` | base URL of this API, called at `POST /tasks/run` |
| `ONTOGEN_TASKS_SERVICE_ACCOUNT` | production: identity of the OIDC token on each task |
| `CLOUD_TASKS_EMULATOR_HOST` | local emulator, e.g. `localhost:8123` |

Install the client with `pip install -e ".[gcp]"`. A task has at most 30 minutes (Cloud Tasks limit for HTTP targets);
a longer step is retried and only pays for the model answers it does not have yet (they are cached on disk).
Restrict `/tasks/run` to the queue's service account (Cloud Run IAM).

## Wiring into the existing interface

- Copy `src/app/pages`, `src/app/shared`, `src/app/core` and `src/app/api` under a lazy route of the existing app
  (`app.routes.ts` shows the routes); keep its auth guard in front.
- `UserService` stores the reviewer's name in the browser: replace it with the SSO user.
- `environment.prod.ts` sets the API base URL; `demo: false` hides the demo button.
- `core/theme.ts` holds the brand preset; drop it if the host app already provides its own PrimeNG preset.

## Tests

```bash
CHROME_BIN="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" npx ng test --watch=false --browsers=ChromeHeadless
```
