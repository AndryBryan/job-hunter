# job-hunter

Indeed job scraping and LLM-powered matching.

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
| `job-search` | Scrape Indeed for job listings                   |
| `job-fetch`  | Fetch full descriptions for each job             |
| `job-rate`   | Score jobs against your resume                   |
| `job-run`    | Run all three in sequence: search → fetch → rate |

Run individually:
```bash
job-search
job-fetch
job-rate
```

Or run the full pipeline:
```bash
job-run
```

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
- `search_profiles.json` (job search queries and filters)

`output/` => **Generated results.**
- `JOB_CARDS_*.json` (discovered listings)
- `JOB_DESCRIPTION_*.json` (full details)
- `JOB_EVALUATION_*.json` (LLM ratings), and debug HTML snapshots
