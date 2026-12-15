<a id="top"></a>

<div align="center">

# **DocTask**

<b><ins>A field-service scheduling problem, used to learn optimization methods from greedy heuristics to metaheuristics</ins></b>

</div>

<br>

<details open>
<summary><b>Table of Contents</b></summary>

1. [Project Overview](#project-overview)
2. [Tech Stack](#tech-stack)
3. [How It Works](#how-it-works)
4. [Skills Learned](#skills-learned)
5. [Challenges and Solutions](#challenges-and-solutions)
6. [Project Structure](#project-structure)
7. [Extra Things](#extra-things)
8. [Credits and Contact](#credits-and-contact)

</details>

---

## <ins>Project Overview</ins>

DocTask is a web app I built to study field-service scheduling, choosing which two technicians do which job on which days, so I can build and compare scheduling algorithms, from a greedy baseline to simulated annealing and tabu search.

### ▸ Problem
In field-service scheduling, a planner has to decide every week which technicians do which job, and on which days. Every job is assumed to need the same two technicians for several days in a row, and the plan has to work around jobs already on the calendar, put urgent work first, and follow hard constraints while altogether learn the team's chemistry. Users can plan this by hand on DocTask's drag-and-drop calendar, but it is slow and hard to judge whether a plan is good or only acceptable. The question behind this project is whether an algorithm can suggest a better plan within a few seconds automatically.

### ▸ Objectives
- *Formulate a real scheduling problem, with its decisions, hard rules and a scoring function*
- *Learn the main families of optimization methods by building each one on the same problem*
- *Compare methods fairly*
- *Keep every method pluggable into DocTask's Auto-Suggest button*

### ▸ Context
I built DocTask myself purely to learn and implement more about scheduling algorithms. The first automatic scheduler, a greedy algorithm, was not reliable enough to ship, so the app now ships an empty engine and the scheduling work moved to its own branch, scheduling-algorithms. That branch is where I build, swap, and compare methods on synthetic data, while the main branch keeps the app running and ready when I implement an algorithm.

<p align="right">(<a href="#top">back to top</a>)</p>

---

## <ins>Tech Stack</ins>

> The tools I **used** and what I used them **for**.

| Category | Tool | What I Used It For |
|:---|:---|:---|
| **Language** | `Python` | The app, the Windows Controller, the scheduling algorithms and the tests |
| **Framework** | `Flask` | The web app, split into blueprints for authentication, documents, scheduling, system and technician pages |
| **Frontend** | `Jinja2`, `HTML`, `CSS`, `JavaScript` | Server-rendered pages, the drag-and-drop scheduling calendar and the technicians' phone pages |
| **Data / Storage** | `PostgreSQL`, `SQLite`, `SQLAlchemy`, `Alembic` | The app's data and migrations; PostgreSQL in production, SQLite for development and tests |
| **Data Processing** | `pandas`, `openpyxl` | Excel import and export in the app, and comparison tables in the notebooks |
| **Visualization** | `matplotlib` | Score traces, calendars and maps of the synthetic problems in the notebooks |
| **Desktop** | `PySide6` | The Windows Controller that sets up, starts, stops and backs up the server |
| **Infra / Deployment** | `Waitress`, Caddy, DuckDNS, Windows Task Scheduler | Serving the app on one Windows PC, optional HTTPS, and automatic start-up and backups |
| **Libraries** | `Optuna`, `Pillow`, `holidays`, `pydantic-settings` | Tuning the simulated annealing settings, shrinking phone photos, filling in public holidays, and reading configuration from `.env` |
| **Tools** | `Git`, `unittest`, `Jupyter`, `nbstripout` | Version control, the test suites, one notebook per method, and stripping notebook outputs before each commit |

<p align="right">(<a href="#top">back to top</a>)</p>

---

## <ins>How It Works</ins>

```
Problem (app data or synthetic seed) → Method → validate() → score() and summary() → Compare → Plug into Auto-Suggest
```

1. **Problem.** In the app, `engine_input.py` builds the problem from the database. In the lab, `generate(seed)` builds a synthetic one in exactly the same shape, so experiments never depend on real data and every experiment can be repeated from its seed.
2. **Method.** Every method is a function with the same signature as the app's `run_engine()`, so any of them can replace the empty engine without other changes.
3. **validate().** Lists every broken hard rule. A schedule that breaks one is invalid, so only schedules with an empty list are scored.
4. **score() and summary().** `score()` gives the total points, split into parts and per task; `summary()` gives plain numbers such as waiting days, Sunday and holiday work, and days to finish.
5. **Compare.** Methods are compared on the same problems, with the same time budget and many seeds. Waiting is counted from each task's *earliest_start*, not from a date the method chose, so no method can hide its delays.
6. **Plug into Auto-Suggest.** A method that wins is copied into the app's engine with a time limit of 1 to 3 seconds, because the Auto-Suggest window waits for the answer.

### ▸ The Model

```
decide     for each task j: a team T_j of 2 different technicians and a start day S_j,
           or leave task j unscheduled

such that  S_j ≥ earliest_start_j
           task j takes remaining_days_j consecutive calendar days from S_j
           the same team works every day of the task
           no technician has two jobs on the same day (work already on the calendar included)

maximise   Σ points(j, T_j, S_j)  −  500 × (number of unscheduled tasks)
```

A task is one job document: a service visit (*SVC*), a project (*PRJ*) or extra work on a running project (*XPRJ*). Points reward priority, long waiting, technicians who know the client or the job type, pairs who have worked together, and a team that was near the site the day before. They are taken away for Sunday and holiday work, Saturday starts, and each day of delay. The full weights are in *Scoring Function* under [Extra Things](#extra-things).

### ▸ The Methods

| Method | Family | How it works | Main settings | Notebook |
|:---|:---|:---|:---|:---|
| **Stub** | Baseline | Schedules nothing, so every task pays the unscheduled penalty. It is what the app ships today | none | [01](https://github.com/hanhansel/DocTask/blob/scheduling-algorithms/notebooks/01_problem_and_data.ipynb) |
| **Greedy** | Constructive heuristic | Sorts tasks (*XPRJ* and urgent first, then continuations, then the longest waiting), gives each one the best free team and start day within a look-ahead window, and never revisits it | `lookahead_days` | [02](https://github.com/hanhansel/DocTask/blob/scheduling-algorithms/notebooks/02_greedy_baseline.ipynb) |
| **Hill climbing** | Local search | Starts from greedy, tries one random small change at a time, and keeps it only if the score goes up | `max_stall`, `seed` | [03](https://github.com/hanhansel/DocTask/blob/scheduling-algorithms/notebooks/03_hill_climbing.ipynb) |
| **Simulated annealing** | Metaheuristic that escapes by chance | Like hill climbing, but sometimes keeps a worse change, with probability e^(Δ/T). The temperature *T* cools over time, so it explores early and polishes late | `start_temperature`, `end_temperature`, `time_limit_s`, `seed` | [04](https://github.com/hanhansel/DocTask/blob/scheduling-algorithms/notebooks/04_simulated_annealing.ipynb) |
| **Tabu search** | Metaheuristic that escapes by memory | At every step, scores a sample of changes and makes the best allowed one, even if it is worse. A task that just moved is *tabu* for a few steps, unless moving it beats the best schedule ever seen | `tenure`, `neighbours`, `time_limit_s`, `seed` | [05](https://github.com/hanhansel/DocTask/blob/scheduling-algorithms/notebooks/05_tabu_search.ipynb) |

The three improvement methods share the same small changes, the *neighbourhood*: **shift** a task 1 to 3 days earlier or later, **replace** one technician of a task with someone outside the team, and **insert** an unscheduled task at its best free spot. A change is only applied if it breaks no hard rule, and every change can be undone, so a search only ever visits valid schedules.

<p align="right">(<a href="#top">back to top</a>)</p>

---

## <ins>Skills Learned</ins>

> What this project taught me, technically and beyond.

- **Problem formulation:** Turning a messy business process into decisions, hard rules and a scoring function, and deciding what must be a rule and what can be a penalty.
- **Metaheuristics:** Seeing that hill climbing, simulated annealing and tabu search differ mainly in how they accept a move: only if better, worse with a probability that cools over time, or the best allowed move with a short memory.
- **Neighbourhood design:** Building small moves that can be checked and undone, so a search only visits valid schedules, and seeing how the choice of moves limits what any search can find.
- **Constructive heuristics:** Priority ordering and best-placement search with a look-ahead window, and why a choice that looks best now can block better ones later.
- **Fair benchmarking:** Reproducible synthetic problems, one shared evaluator, equal time budgets and many seeds, so a better number means a better method and not a kinder test.
- **Parameter tuning:** Searching simulated annealing settings with Optuna, and picking a start temperature from the typical loss of random moves instead of guessing it.
- **Software design for experiments:** Keeping the engine apart from the database behind one function, so algorithms can be built and tested on a separate branch and plugged back in unchanged.
- **Data modeling:** Designing related tables for clients, documents, schedules and reports, with inheritance for the document types and migrations that keep existing data.
- **Testing:** Unit tests on an in-memory database for the app and tests for every algorithm, with a regression test for each bug I fixed.
- **Prioritizing:** Shipping a dependable manual scheduling tool first, and keeping the unreliable automatic one out of production until it is good enough.

<p align="right">(<a href="#top">back to top</a>)</p>

---

## <ins>Challenges and Solutions</ins>

> What went wrong, how I fixed it, and what I took away from the project.

The greedy engine was short-sighted. The first Auto-Suggest engine placed jobs one by one, each at its best spot at that moment. It was fast, but an early choice could block a much better arrangement later, so its suggestions were not reliable enough to use. Instead of shipping something half-working, I kept drag-and-drop as the main way to plan, replaced the engine with an empty one, and moved the work to a separate branch, where greedy became the starting point that the other methods try to improve. I learned that scheduling is much harder than it looks, and that a good first solution is a starting point, not an answer.

The first engine's scoring could not judge other methods. It counted waiting from the first free day of the team the method had chosen, so each method's own choices changed how its delays were measured, and with no cost for leaving a task out, an empty schedule could beat a real one that had to use a Sunday. I wrote one shared evaluator: waiting is counted from each task's *earliest_start*, every unscheduled task costs 500 points, and every method gets the same problems and the same time budget. I learned that the evaluation decides which method wins as much as the methods do.

The experiments needed data that did not depend on a real database. So I wrote a synthetic generator that returns exactly the same shape as the app's engine input, is reproducible from a seed, and has scenario settings for size and difficulty. I learned that a good generator makes experiments easier, not only safer: I can make problems harder on purpose and rerun them exactly.

The app can only wait a few seconds. Some methods improve the longer they run, but the Auto-Suggest window waits for the answer. Simulated annealing can cool over elapsed time instead of a fixed number of tries, and tabu search stops at a time limit, and both keep the best schedule seen so far. I learned to design methods that can return a good answer at any moment.

<p align="right">(<a href="#top">back to top</a>)</p>

---

## <ins>Project Structure</ins>

### ▸ Main Branch: The App

```
DocTask/
├── apps/
│   ├── scheduling/          # calendar and the Auto-Suggest endpoint
│   │   ├── engine_input.py  # builds the engine's input from the database
│   │   └── engine/          # the scheduling engine, empty on this branch
│   ├── authentication/      # login, first-admin setup, password reset by email code
│   ├── core/                # configuration, access checks, dates, uploads, document numbering
│   ├── documents/           # SVC, PRJ, XPRJ, HO and Master Project pages, Excel import
│   ├── services/            # import, export, print template and document logic
│   ├── system/              # dashboard, settings, clients, accounts
│   ├── technician/          # phone pages for technicians
│   └── models.py            # database models
├── controller/              # PySide6 Windows Controller
├── docs/                    # database schema and HTTPS setup
├── migrations/              # Alembic migrations
├── static/                  # CSS, JavaScript, images
├── templates/               # Jinja2 pages
├── tests/                   # unittest suite on in-memory SQLite
├── run.py                   # app factory and development server
├── serve.py                 # production server (Waitress)
├── requirements.txt
├── requirements-controller.txt
└── README.md
```

### ▸ Scheduling-Algorithms Branch: The Lab

```
DocTask/
├── research/
│   ├── synthetic.py         # reproducible synthetic problems, same shape as the engine input
│   ├── evaluate.py          # validate(), score(), summary() and the scoring weights
│   ├── contract.py          # builds the result dicts the app expects
│   ├── schedule_tools.py    # Calendar (who is free when) and candidate_score()
│   ├── local_search.py      # Schedule (change and undo) and the shared moves
│   └── reference/           # stub, greedy, hill climbing, simulated annealing, tabu search
├── notebooks/               # 01 problem and data → 05 tabu search and the comparison
├── tests/                   # tests for the evaluator, building blocks and algorithms
├── requirements-research.txt
└── README.md
```

<p align="right">(<a href="#top">back to top</a>)</p>

---

## <ins>Extra Things</ins>

> Project-specific details.

<details>
<summary><b>Getting Started</b></summary>
<br>

```powershell
# 1. Clone
git clone https://github.com/hanhansel/DocTask.git
cd DocTask
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install and run the optimization lab
git switch scheduling-algorithms
pip install -r requirements-research.txt
python -m nbstripout --install --attributes .gitattributes
python -m unittest discover tests
jupyter notebook

# 3. Install and run the app
git switch main
pip install -r requirements.txt
copy .env.example .env
python run.py
```

**Requirements:** Python 3.11+. PostgreSQL and an SMTP account are optional for the app.

**The lab.** Start with `notebooks/01_problem_and_data.ipynb` and follow the numbers, or try a method directly from the repository root:

```python
from research.synthetic import generate
from research.reference.tabu_search import run_tabu_search
from research.evaluate import validate, score, summary

data = generate(seed=1)
result = run_tabu_search(**data, time_limit_s=1.0)

assert validate(result, data) == []
print(score(result, data).total)
print(summary(result, data))
```

**The app.** Open <http://127.0.0.1:32425>; the first visit asks you to create the first administrator account. With `DATABASE_URL` left empty in `.env`, the app uses a local SQLite file under `instance/`; set it to use PostgreSQL. Password reset by email needs the SMTP values in `.env`. Run the app's tests with `python -m unittest discover tests`; they use an in-memory database and never touch your own data.

**Adding a new method.** On the scheduling-algorithms branch, write a `run_<method>()` function with the engine signature, and build its result with `research/contract.py`. Reuse `Calendar` and `candidate_score()` to build schedules, and `Schedule` and the moves to improve them. Check it with `validate()`, compare it with `score()` and `summary()` against the existing methods on the same seeds and time budget, then add a notebook and tests.

**Plugging a method into the app.** Copy the `research/` folder next to `apps/`, then replace the body of `apps/scheduling/engine/pipeline.py`:

```powershell
git fetch origin scheduling-algorithms
git checkout origin/scheduling-algorithms -- research
```

```python
from research.reference.simulated_annealing import run_simulated_annealing


def run_engine(tasks, technicians, start_date, holidays, history_ctx, existing_jobs=()) -> dict:
    return run_simulated_annealing(tasks, technicians, start_date, holidays, history_ctx,
                                   existing_jobs, time_limit_s=2.0)
```

Keep the time limit between 1 and 3 seconds, and rewrite `tests/test_engine_stub.py`, which checks that the engine is the empty one.

</details>

<details>
<summary><b>Results and Key Findings</b></summary>
<br>

> **Headline:** Greedy is hard to beat with single small moves: in **1 second**, no method improved it on more than **3 of 20** problems. With **5 seconds**, **simulated annealing** improved **10 of 20**, by **+142 points** on average.

All four methods ran on the same **20 synthetic problems** (seeds 0 to 19, the default scenario of 10 technicians and 25 tasks), and every improvement method started from the greedy schedule. *Gain* is a method's score minus greedy's score. The budgets are in seconds, so exact numbers vary from machine to machine and run to run.

| Method | Improved greedy, 1 s | Mean gain, 1 s | Improved greedy, 5 s | Mean gain, 5 s |
|:---|:---:|:---:|:---:|:---:|
| Greedy (baseline) | n/a | 0 | n/a | 0 |
| Hill climbing, with restarts | 3 / 20 | +1.3 | 3 / 20 | +1.3 |
| **Simulated annealing** | 2 / 20 | **+8.8** | **10 / 20** | **+142.1** |
| Tabu search | 0 / 20 | 0.0 | 1 / 20 | +18.4 |

1. **Greedy already gives valid, complete schedules:** Every schedule from every method was valid and scheduled all 25 tasks. What is left to improve is waiting, about 6 days per task on average, and weekend work, which a single shift or swap rarely fixes on a packed calendar.
2. **Simulated annealing is the one that grows with time:** Going from 1 to 5 seconds took it from 2 to 10 improved problems, with the largest gain at +952 points. Hill climbing stayed at 3 of 20, because every restart from greedy lands on the same local optima.
3. **Tabu search, as set up now, rarely escapes:** With 20 sampled moves per step and a whole task made tabu after each move, it keeps making the least bad move without reaching a better region. Its settings are the first thing to tune.
4. **The moves are the next thing to change:** All three improvement methods share the same three moves, so moves that change several tasks at once, such as swapping two tasks or destroying and repairing part of the schedule, are the next experiment.

</details>

<details>
<summary><b>Scoring Function</b></summary>
<br>

| Part | Points | When |
|:---|:---|:---|
| Priority | +50 / +10 | *XPRJ* or urgent task / normal task |
| Aging | +3 per day already waited, up to +60 | Rewards jobs that have waited long |
| Familiarity | +20 per technician | The technician has worked for this client before |
| Experience | +5 per past job of this type, up to +30 per technician | |
| Chemistry | +15 per past job together, up to +45 | For the pair in the team |
| Proximity | Up to +20 per technician, falling to 0 at 15 km | The technician worked near this site the day before |
| Sunday work | −100 per technician per Sunday | |
| Holiday work | −100 per technician per public holiday | |
| Saturday start | −30 per technician | The task starts on a Saturday |
| Waiting | −40 per day after *earliest_start*, −100 if urgent | |
| Unscheduled | −500 per task | So an empty schedule can never win |

The weights are the cold-start values of the first engine and live in `research/evaluate.py` on the lab branch. Changing them changes what a good schedule means, so they are changed on purpose, never to make one method look better.

</details>

<details>
<summary><b>The DocTask App</b></summary>
<br>

```
Document → Scheduling calendar → Technician app → Staff review → Print / Excel export
```

1. **Document.** Staff create a document by hand or import it from Excel. DocTask numbers it from a configurable format (for example `2026//SVC/1`) and links it to a client site. A *PRJ* gets its handover document (*HO*) automatically, and several projects can be grouped under a Master Project.
2. **Scheduling calendar.** Documents waiting to be scheduled are dragged onto technicians over a 14-day window. The calendar shows leave and public holidays, marks one technician per team as captain, and exports to Excel. The **Auto-Suggest** button asks the scheduling engine for teams and dates.
3. **Technician app.** Technicians log in on their phones, see their own calendar and tasks, and send daily progress reports and a final report with photos.
4. **Staff review.** A final report moves the document to *Pending Approval*. Staff approve it to *Completed*, or send it back, put it on *Hold*, or mark it *Void*.
5. **Print and export.** Each document type prints with an HTML template that staff upload under **Settings → Print Templates**, and every list exports to Excel.

`python serve.py` runs the app with Waitress for production use. The optional Windows Controller (`pip install -r requirements-controller.txt`, then `python -m controller.main`) prepares the production configuration under `C:\DocTaskData`, starts and stops the server, shows its logs, exports and imports full data snapshots, and registers Windows tasks for automatic start-up and backups. Devices on the local network open the app at `http://<server-ip>:32425`; for HTTPS, see [`docs/https-setup.md`](docs/https-setup.md).

</details>

<p align="right">(<a href="#top">back to top</a>)</p>

---

## <ins>Credits and Contact</ins>

**License:** No license. All rights reserved. This repository is shared to show my work; please ask before reusing any of it.

**Author:** **Hansel Sebastian**

**Contact:** [GitHub](https://github.com/hanhansel) · [LinkedIn](https://linkedin.com/in/hansel-sebastian-5a19b8245)

<p align="right">(<a href="#top">back to top</a>)</p>
