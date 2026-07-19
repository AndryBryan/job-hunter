# job-hunter

Job scraping and LLM-powered matching across multiple job boards.

Supported sites: **Indeed** (`indeed`) and **Rio Vagas** (`riovagas`).

## Setup

```bash
python -m venv .venv
pip install -e .
```

Copy `.env` from the template and fill in your credentials and API key.

## CLI commands

After `pip install -e .`, these commands are available:

| Command      | Description                                      |
| ------------ | ------------------------------------------------ |
| `job-search --site <site>` | Scrape a job board for listings (`indeed` or `riovagas`) |
| `job-fetch --site <site>`  | Fetch full descriptions for each job    |
| `job-rate --site <site>`   | Score jobs against your resume             |
| `job-run --site <site>`    | Run all three in sequence: search → fetch → rate |

Run individually (defaults to `indeed` if `--site` is omitted):
```bash
job-search --site riovagas
job-fetch --site riovagas
job-rate --site riovagas
```

Or run the full pipeline for one site:
```bash
job-run --site riovagas
```

> Rio Vagas is ingested from its public RSS feed (no login, no browser). Each
> site keeps its own output files and profile file.

## Running scripts directly

You can also run any script as a module from the project root:

```bash
python -m scripts.job_search
python -m scripts.job_fetch
python -m scripts.job_rate
```

## Environment

Key variables in `.env`:

| Variable         | Purpose                             |
| ---------------- | ----------------------------------- |
| `BASE_URL`       | Indeed regional domain              |
| `LOGIN_EMAIL`    | Indeed account email                |
| `LOGIN_PASSWORD` | Indeed account password             |
| `LLM_MODEL`      | LLM model for job rating            |
| `*_API_KEY`      | API key for the LLM provider        |
| `HEADLESS`       | `true` to hide the browser          |
| `LOG_LEVEL`      | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

## Directories

`input/` => **User-provided files.**
- `resume.txt` (your resume text),
- `search_profiles_indeed.json` (Indeed queries and filters),
- `search_profiles_riovagas.json` (Rio Vagas queries, accepted locations and days_back)

`output/` => **Generated results** (per site and per day).
- `JOB_CARDS_<site>_<date>.json` (discovered listings)
- `JOB_DESCRIPTION_<site>_<date>.json` (full details)
- `JOB_EVALUATION_<site>_<date>.json` (LLM ratings), and the Markdown report
