<p align="center"><img src="docs/media/banner.png" alt="Leduc" width="100%"></p>

<p align="center"><a href="https://michaelhoang8.github.io/leduc/"><b>Open the live app</b></a> (runs in your browser, no install)</p>

**Leduc is a free, browser-based tool for looking at how Alberta's newest oil and gas wells are performing.** It takes the government's public monthly production numbers for every well in the province and picks out the 16,012 wells that started producing between January 2022 and October 2026. For each one you get a page that shows:
- how fast its output is falling;
- how much it's likely to produce over its life;
- roughly what it's worth at prices you choose.

You can also see what a typical new well looks like in each oil and gas region, and whether a machine-learning model predicts a young well's next year better than the standard engineering method. (It does.) A "Model in service" page shows that model being retrained, checked and monitored month by month, the way a team would run it in production.

It's named after Leduc No. 1, the 1947 well that started Alberta's modern oil industry. The look is borrowed from the green engineering paper that calculations like these used to be done on.

<p align="center"><img src="docs/media/demo.webp" alt="Leduc demo: a Montney well's decline curve drawing in, changing the oil price, filtering to Clearwater wells, type curves, the forecast model and a well log" width="100%"></p>
<p align="center"><sub><a href="docs/media/demo.mp4">MP4 version</a></sub></p>

## What's in it

| | |
|---|---|
| **Well sheet** | Every well on the Alberta survey grid. Click one to get its production history with a decline curve fitted in red pencil, a forecast, estimated ultimate recovery, and flagged events (shut-ins, downtime, workover-style uplifts, rising gas-oil ratio or water cut). An editable back-of-the-envelope economics panel gives net present value and payout. |
| **Type curves** | For 19 play-and-fluid groups (Montney gas, Clearwater oil, Duvernay oil and so on), all horizontal wells are lined up by month on production. Each chart shows the P10/P50/P90 spread and a fitted "type well". Your open well is drawn on top for comparison. |
| **Forecast model** | Can machine learning predict a well's months 7–18 from its first six months better than a decline curve? It's tested on 2,934 wells the model never saw. |
| **Model in service** | The forecast model's logbook since mid-2024: quarterly versions that must pass checks before going live, whether each month's forecasts landed inside their promised range, and whether new wells look different from the ones the model was checked on. |
| **Well logs** | Open any LAS file to see gamma ray, resistivity and porosity tracks with a quick-look interpretation (shale volume, porosity, Archie water saturation, net pay). Files are read in the browser and never uploaded. |

## Screenshots

<table>
<tr><td><img src="docs/media/well.png" alt="Well sheet"></td><td><img src="docs/media/typecurves.png" alt="Type curves"></td></tr>
<tr><td align="center"><sub>A Montney oil well: decline fit, forecast, events and economics</sub></td><td align="center"><sub>Mannville oil type curve: P10–P90 band, P50 and the fitted type well</sub></td></tr>
<tr><td><img src="docs/media/model.png" alt="Forecast model"></td><td><img src="docs/media/logs.png" alt="Well log viewer"></td></tr>
<tr><td align="center"><sub>Model against decline curve on held-out wells</sub></td><td align="center"><sub>Log viewer with quick-look petrophysics (synthetic example)</sub></td></tr>
</table>

## The forecast model result

Six months after a well comes on, someone has to guess its next year. The standard method is to fit an Arps decline curve to those months and extend it. I compared that with a gradient-boosted model (scikit-learn). The model sees the same six months plus facts known about the well: play, depth, lateral length, year drilled and operator activity. It was trained on 8,758 wells and tested on 2,934 others.

| Months 7–18 forecast (boe) | Decline curve | Model |
|---|---|---|
| Typical (median) error | 25.3% | **15.8%** |
| Wells within ±25% | 49.3% | **67.3%** |
| Bias on the typical well | −14.1% (too low) | −0.5% |

The model's P90–P10 range caught the actual result 71% of the time. An 80% range should catch it 80% of the time, so its uncertainty ran narrow. The next section fixes that.

## Running the model like a product (MLOps)

A forecast that was right on last year's wells can quietly go wrong as drilling changes. `leduc/mlops/` runs the model the way a team would in production, and the **Model in service** tab replays that over the real data from mid-2024 to late 2026. At every step it only uses months that had already happened.

<p align="center"><img src="docs/media/ops.png" alt="Model in service page: headline numbers, a chart of each month's range coverage before and after calibration against an 80% target, and a grid of input drift by month" width="100%"></p>

**What happens, and when**
- **Every quarter, a new version is trained.** It learns only from wells whose 18 months were complete by then. The newest three months of those wells are held back for testing, and the three before that are used for calibration.
- **It has to pass three checks before it goes live.** It must beat the decline curve, its 80% range must catch 72–88% of the test wells, and its typical error can be at most 1 point worse than the version in service. 9 of 10 versions passed. The June 2026 version failed the last check (17.2% against 15.8%), so the previous version stayed live.
- **Every month, new wells are forecast and checked for drift.** The wells that just reached six months are forecast by the live version. Their inputs are compared with the wells that version was checked on, using the population stability index.
- **A year later, those forecasts are graded** against what the wells actually produced.

**What it found**
- **The range now keeps its promise.** Over 3,544 graded wells, the calibrated 80% range caught **77.6%**. Without calibration it would have caught 62.8%. The fix is *conformal calibration* (conformalized quantile regression): each version learns one stretch factor from wells it didn't train on, with separate factors for oil and gas wells. `leduc/mlops/conformal.py` explains the maths in plain language.
- **Accuracy held.** The typical error on months 7–18 stayed around 16.5%, against about 24% for the decline curve over the same wells.
- **Drift is common here, and it isn't a reason to panic.** Each month's wells come from a handful of drilling programs, so the play mix and well sizes swing a lot. The range held anyway. So drift prompts a look, not an automatic retrain; retraining stays quarterly and has to pass the checks. The long-term shift is real, though: the median new well's first six months went from about 3,900 boe (2022 starts) to about 42,000 boe (2025 starts) as horizontal wells took over.

**The registry and the API**
- **MLflow tracks every version.** Each one is a run with its parameters, its data window, a fingerprint of the exact training rows, its scores, and the model itself. The model is registered as `leduc-forecast`, and each version is tagged with whether it passed each check. Only versions that pass get the `champion` alias.

<p align="center"><img src="docs/media/mlflow-registry.png" alt="MLflow model registry: leduc-forecast versions 7 to 10 with their check results as tags, version 10 holding the champion alias" width="88%"></p>

- **A FastAPI service (`leduc/mlops/serve.py`) serves the champion.** Send a well's first six months, and you get back its months 7–18 forecast with an 80% range and the version that made it.
  - It turns those months into model inputs with the same feature code as training. A test checks that one well sent through the API gets exactly the inputs it got in the batch.
  - It refuses bad input with a reason: gaps between months, impossible hours, no production.
  - It flags inputs outside what the model trained on, and exposes Prometheus metrics.
- **The lookups are frozen with each version.** These are the list of plays and each operator's well count. The first version computed play codes from whichever wells were in the data, so a new play could silently shift them.

```bash
pip install -e ".[mlops]"
python -m leduc.mlops.pipeline backtest                       # the full replay into ./mlops (MLflow) and site/data/mlops.json
mlflow ui --backend-store-uri sqlite:///mlops/mlflow.db       # browse runs and the registry
MLFLOW_TRACKING_URI=sqlite:///mlops/mlflow.db uvicorn leduc.mlops.serve:app --port 8077
python -m leduc.mlops.pipeline export --out model && docker build -t leduc-forecast .
```

CI can't use the 700 MB of real data, so it trains a model on synthetic wells. It registers that model in a throwaway MLflow registry, exports the champion, builds the API container, and sends it a real forecast request.

## How it works

```
Petrinex public data ──► leduc/petrinex.py     58 monthly files (7.6 M well-month rows), well register
                         leduc/dls.py          legal land descriptions (06-12-045-25W4) → map coordinates
                         leduc/analysis.py     producing-day rates, decline fit, EUR, event detection
                         leduc/decline.py      modified-hyperbolic Arps model, fitting, reserves
                         leduc/typecurves.py   P10/P50/P90 by month on production, fitted type well
                         leduc/ml.py           early-time features, gradient boosting, Arps baseline
                         leduc/build.py   ──►  site/data/*.json  ──►  static site on GitHub Pages
```

- **Data:** [Petrinex Alberta Public Data](https://www.petrinex.gov.ab.ca/PublicData) gives monthly oil, gas, water and condensate volumes plus producing hours for every well, and the well register (pool, drill type, depth, licensee). `scripts/fetch_petrinex.py` downloads it and keeps only well-level rows, about 2 MB a month instead of 100 MB.
- **Rates:** volumes are divided by producing hours, not calendar days, so a well that was shut in for half a month doesn't look like it fell off a cliff. Months with under 60% uptime are drawn hollow and left out of the fit.
- **Decline fits:** each well gets a modified hyperbolic Arps curve (b up to 1.2, switching to an 8% terminal decline), fitted on log rate from the peak month. The data has to support a forecast first. A well needs at least nine months of decline and a curve that explains them, and a shallow decline seen over less than 18 months doesn't count. A third of the wells don't qualify yet and get "no forecast yet" rather than a guess.
- **Events:** rule-based flags an engineer would circle: shut-ins, low-uptime months, sustained rate jumps well above both the recent trend and the fit (workovers, re-fracs, offset effects), and gas-oil ratio or water cut shifts.
- **Locations:** Alberta's legal land descriptions are converted to latitude/longitude with the standard township-system approximation, accurate to about a kilometre. A test checks that Leduc No. 1 (12-01-050-26W4) lands next to Devon.
- **Front end:** plain JavaScript and hand-built SVG, with no chart library. The browser re-runs the decline maths for the economics panel, and a test checks the JavaScript gives exactly the same numbers as the Python.

## Run it yourself

```bash
pip install -e ".[dev]"
python scripts/fetch_petrinex.py        # ~700 MB raw download, kept out of git
python -m leduc.build                   # about 8 minutes on 2 cores, writes site/data
python -m http.server -d site 8000      # open http://localhost:8000
pytest                                  # 49 tests, including Python/JavaScript parity and the model pipeline
python scripts/fetch_ags_logs.py        # optional: AGS oil sands well logs for the Well logs tab
```

## Honest scope

- **Screening, not reserves.** These are single-curve fits with flat prices and costs. The forecasts stop at 30 years of well life and at a 0.5 m³/d economic limit. A reserves evaluator would also use offset wells, pressure data and play-specific limits.
- **Shallow-decline plays look optimistic.** Waterflooded or slow-declining plays (Clearwater especially) fit low decline rates, which give large ultimate recoveries. A plain Arps model doesn't know a flood will be managed or a well recompleted.
- **Locations are approximate:** legal subdivision centres, not survey coordinates.
- **Play labels come from the pool name in the well register.** About 55% of new wells are commingled across zones or have no pool assigned, so they're labelled that way and left out of the type curves.
- **No real logs ship with the app.** The Alberta Geological Survey's McMurray oil sands log set is free to download but can't be republished, so the log tab ships with a clearly labelled synthetic example and a script to fetch the real files for your own use.
- **The model-in-service replay is a simulation on real data.** No one was actually running this model in 2024. Each live version stays as trained, and isn't refit on its own calibration and test wells before going live. That leaves some accuracy on the table, but keeps the calibration honest.
- **Drift alerts aren't wired to a pager.** They're computed and shown, and the API exposes live input checks as metrics, but nothing alerts anyone.
- **Economics are illustrative.** Flat royalty, no tax, no price forecast. It's not investment advice.

## Data and credits

Contains data from Petrinex Alberta Public Data (www.petrinex.gov.ab.ca), with analysis added. Optional log data: Wynne, D.A. et al. (1995), *Athabasca Oil Sands data McMurray/Wabiskaw oil sands deposit – electronic data*, Alberta Research Council / Alberta Geological Survey Special Report 6. Fonts: Barlow Semi Condensed and Caveat (SIL Open Font License). Code: MIT.
