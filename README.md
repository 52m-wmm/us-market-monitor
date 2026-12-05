# US Market Monitor

US Market Monitor is an alpha personal research dashboard built with React, TypeScript, Vite, ECharts, Cloudflare Workers and D1.

## What works

- Compare QQQ with Nasdaq-100 and S&P 500 breadth above the 100-day moving average, and with VIX, in three synchronized charts.
- Switch date ranges, zoom all charts together and inspect values, coverage and breadth bounds.
- See full breadth at 100% coverage and a dashed eligible-member estimate from 95% to below 100%. Lower coverage and missing observations remain gaps.
- Serve the dashboard and a read-only market API behind HTTP Basic authentication. The Worker reads D1 and serves the built frontend.

## Run locally

Use Node.js 24, Python 3.9 or newer and npm.

```sh
npm ci
npm run build
npm run db:migrate
```

Create an ignored `.dev.vars` file with an `APP_PASSWORD` value of your choice. Start the Worker with `npm run worker:dev` and open `http://127.0.0.1:8787`. The login username is `research`. For frontend development, run `npm run dev` in another terminal. Use [`.env.example`](.env.example) to identify the optional environment variables used by the command-line tools.

There is no bundled market dataset. If you have an authorized aggregate matching the format in `scripts/aggregate_mvp.py`, place it at `public/data/market.json` and run `npm run db:import`. The import targets local D1. The API reports that data is unavailable until a dataset is loaded.

## Tests and deployment

The test suite checks chart behavior, data aggregation, imports, daily-update logic and the read-only API. Tests using real data require the authorized local inputs documented in the aggregation script. Run `npm test`, then `npm run test:integration` with the local Worker running and data loaded. For a checkout without market data, run `node --test tests/worker-failure.test.ts` and `npm run build`.

For a private deployment, use a local copy of `wrangler.jsonc` with your account and dedicated D1 database ID. Apply the migrations to that database and configure `APP_PASSWORD` as a Worker secret before offering the service to users. The Worker rejects requests when the password is missing and protects the HTML, assets and API. Preview URLs are disabled. Keep the deployment configuration containing account identifiers and the production secret outside public Git and public Actions.

## Automatic updates

Production automatic updates are unfinished and scheduling is disabled. The manual workflow checks source permissions on `main` before requesting credentials from a protected GitHub environment. Current source settings keep the production workflow blocked. The QQQ incremental path, per-indicator historical importer, D1 quota guard and rolling cache importer are implemented. Remote VIX and breadth updates, licensed initialization and end-to-end production data validation are pending. See [production data rollout](docs/production-data-rollout.md).

Local updates can append both breadth series from audited SIP inputs and VIX from an existing Cboe CSV. See [local commands and market data permissions](docs/market-data-support-checklist.md).

## License and data

The [MIT license](LICENSE) covers original project code. Market data, provider responses, historical constituent lists and other third-party material are excluded from that grant. Obtain your own data and verify the applicable permissions before automated access, cloud storage or redistribution. Dependencies retain their respective licenses.
