# Municipal mergers in Vorarlberg

Code and result files for the study *Municipal mergers in Vorarlberg: What the evidence says for and against*.

Vorarlberg has 96 municipalities and a third of them have fewer than 1,000 inhabitants. The study collects what can be measured about merging some of them: costs of administration, revenue, one-off costs and debt, services and local democracy. It compares six ways of grouping the municipalities. Three set a minimum size and three follow divisions the state already uses. The Styrian reform of 2015 is the test case for what a merger saves. The study makes no recommendation on whether or how to merge.

## Paper

| File | What it is |
|---|---|
| `paper/paper.pdf` | the study in English |
| `paper/paper_de.pdf` | the study in German |
| `paper/kurzfassung.pdf` | a two-page summary in German |

## Reading the results without running anything

`data/derived/` holds the result files as used for the paper. They are plain text and most numbers in the paper name the file they come from, for example `styria_euros.txt` in the section on costs. The sections draw mainly on these files:

| Section | Main result files |
|---|---|
| Costs of administration | `styria_outcomes`, `styria_control`, `styria_bootstrap`, `styria_euros`, `savings_2024_low` |
| Revenue | `fag`, `balance_2024_low`, `state_grants`, `styria_fag` |
| One-off costs, debt and fees | `styria_transition_net`, `styria_transition`, `debt` |
| Services, staff and access | `transit`, `seat_distance`, `fire_brigades` |
| Local democracy | `mayors`, `local_heads`, `party_labels`, `veto_pattern` |
| Partitions for Vorarlberg | `robustness`, `status_quo_trend`, `population_2050` |
| Limits | `styria_no2014`, `styria_compare`, `tourism` |

A file usually has the name of the script in `src/mergers/` that writes it.

## Reproduction

You need Python 3.13 or later with [uv](https://docs.astral.sh/uv/), GNU make and `pdftotext` from poppler-utils.

```sh
uv sync
make data      # downloads the raw data into data/raw (about 1.7 GB)
make results   # runs every step in order, writes data/derived and ends with the tests
```

`make figures` writes only the data behind the figures again, into `data/derived/figures/`. `uv run pytest` runs the tests alone. Before `make data` they are skipped.

A few inputs cannot be downloaded by a script and have to be placed in `data/raw/` by hand. `DATA.md` lists them with every source, its licence and the files the scripts write. If one of them is missing, the step that needs it prints a note and the result file from the repository stays in `data/derived/`.

Sources change over time, so a later download can differ from the one behind the paper. `make data` records the URL, time, size and SHA-256 of every file in `data/raw/manifest.json`. Files already there with the same URL and checksum are skipped and `uv run python -m mergers.fetch --force` loads everything again. The slowest step is the road network (`roads.py`), which reads the whole OpenStreetMap extract of Austria.

## Layout

- `src/mergers/` has one script per step and a few helper modules. The Makefile runs the steps in order. Each script prints its results and writes them to `data/derived/`.
- `data/derived/` has the result files as used for the paper, apart from the few that `DATA.md` names as not passed on.
- `data/raw/` has four small tables typed by hand. Everything else is downloaded there.
- `tests/` checks the derived data, for example that municipality codes are complete, that units are contiguous and that totals match their source.
- `paper/` has the PDFs.

## Citation

Kicker, T. (2026). *Municipal mergers in Vorarlberg: What the evidence says for and against*. Zenodo. https://doi.org/10.5281/zenodo.25168147

The code can be cited with `CITATION.cff`.

## Licence

The code is under the MIT licence (`LICENSE`). The paper in both languages and the German summary are under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Data keep the licence of their source, see `DATA.md`.
