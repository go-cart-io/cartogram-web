# Synthetic suitability study

The public Flask factory never installs the study hooks or endpoints. Only the local launcher installs them. The public image excludes the study tools and the private output directory. There is no live recording switch. A new maker page starts without a study choice even when analytics is accepted.

## Reproduce the demonstration

Use Python 3.12 and the project's Node dependencies. Run these commands from the repository root in an isolated Python environment. If Chromium is already installed, set `CHROMIUM_PATH` to its executable in place of installing another copy.

```sh
python -m pip install -r internal/requirements.txt pytest pytest-mock playwright
python -m playwright install chromium
npm run build:js
npm run test:js
PYTHONPATH=internal python -m pytest -q internal/tests/test_storage_tracking.py tools/study/test_record.py
python tools/study_demo.py replay paper-demo
```

Choose a fresh output name each time. The replay stores its database and CSVs in `.scratch/study-demo/paper-demo/`. It runs the built Vue interface, Flask routes, actual statistical fits, and the export checks. Browser requests are intercepted locally. CDN files come from the installed dependencies, the Google tag is intercepted, and the expensive cartogram rendering and file persistence steps are simulated. The ordinary generation integration tests in `internal/tests/test_web.py` exercise the native renderer separately.

The replay uses real region names on a built-in US map with deterministic synthetic values for 49 regions. Expected output is three cases, nine variable results, three distinct session-local input versions, 16 dialog events, and two generation attempts. Two additional runs decline or leave participation unanswered, use the same features, and produce no study records.

| Scenario | What the export must show |
| --- | --- |
| Override an earlier choice | The first answer is sum, the second is average, then a pie chart and recommendation appear. The first choice is choropleth. A later skip applies cartograms to both flagged columns. The final request matches the initial styles |
| Return and switch manually | Back to data precedes a request for three choropleths. The request keeps the earlier case link and no second screening occurs |
| Stop after a check | A warning and Back to data are recorded without a generation attempt |

The Python checks also cover unflagged decisions, missing and ambiguous population fields, too few rows, incomplete and failed fits, request failures, generation retries, dropped regions, edits, session isolation, custom geometry filtering, access controls, withdrawal, and expiry.

## Manual test and operator commands

```sh
python tools/study_demo.py serve
python tools/study_demo.py export review-01
python tools/study_demo.py withdraw
python tools/study_demo.py purge
```

Open [the local maker](http://127.0.0.1:5055/create) after starting the server. Use only synthetic inputs. The server binds to loopback with Google Analytics disabled. Normal generation in this mode needs the project's cartogram executable and Redis service. Use an isolated checkout because generated maps use the usual temporary and userdata directories. The map database is separate from the study database. The other commands act on the manual demo and can run from a second terminal. The offline replay uses its own directory.

Join in step 4 before pressing Generate. Save the private withdrawal code before navigating away. No choice or No thanks leaves all features available. Withdraw and delete removes the current session. An operator can also enter the code at the hidden prompt without asking for personal details. The code is held in page memory, never put in a URL, and only its digest is stored for verification. Analytics preferences never create a study session.

### Read the private export

Each CSV has a header. `dictionary.csv` explains each field and its purpose. Arrays and objects in cells use JSON. Treat label and region columns as text when importing. Formula-like text is escaped with a leading apostrophe.

- Join `cases.csv` to `variables.csv` and `events.csv` on case. Use sequence within a case and order across requests within a session. The case is created before the screening result arrives. An incomplete result stays unknown.
- `versions.csv` holds just the selected variables, predictors, units, region identifiers, and map version. Only a displayed custom pair question can add filtered polygons. Arbitrary properties, raw styles, titles, filenames, sharing keys, network identifiers, analytics IDs, and error strings are excluded. Numeric cells that cannot be used are null. The first matching population field remains the predictor. A candidate count above one flags ambiguity.
- `attempts.csv` has the actual version, requested styles, and outcome. A case link can refer to an earlier version after Back to data. It is empty if no related screening exists. A timeout can coexist with server work. Prefer a server result if it is already recorded. Missing events do not prove abandonment.
- `changes.csv` compares consecutive requests by original region key and column label. A label change appears as removal and addition. A repeated label is a retry if its boundary version, regions, predictors, and values match its last screening. Otherwise it is a revision. These sequences cannot establish causation.
- Give assessors **only** `assessment.csv` and `evidence.csv`. Match their random assessment IDs. Enter extensive, non-extensive, or uncertain with reasons and sources. Keep `assessment_key.csv` with the authors until coding is complete. Compare definite labels with completed decisions, including unflagged ones. Treat non-extensive as the positive class. Report uncertain and unevaluable cases separately. Analyze visitor choices separately from decision accuracy.

### Reconstruct the dialog

The interface version `sense-check-1` identifies the wording in [CSenseCheck.vue](../../frontend/src/maker/components/CSenseCheck.vue). Increment it when wording or formatting changes. The warning states that the selected variable may be unsuitable. A merge event identifies the two regions in order, the formatted values, and the two approximate answer options, sum then average. Append the unit from the corresponding variable. A total event gives the count and both whole-map options. Only an average response to the whole-map question triggers the recommendation. A recommendation event records whether pie slices rendered. A skip overrides earlier choices for all flagged variables. An absent prompt is distinct from a displayed prompt without an answer.

For `gamma-tprs-1`, the maximum upper bound across successful fits is compared strictly with 0.8. The original population heuristic, positivity filter, ten-region minimum, and spline grid are unchanged. The public response continues to omit abstentions. The private result includes them and the reasons for any failed fits.

### Access, retention, and storage

Only the local operator can export. The private directory requires mode 0700. The CLI creates database and export files with owner-only permissions. The synthetic manual demo uses a provisional 30-day expiry from opt-in. Expired sessions immediately stop accepting events and disappear from exports. The server purges at startup and once per day while running. Run the purge command under the operator's scheduler if the server is usually stopped. Deletion cascades through versions, actions, events, and custom boundaries. Ordinary map cleanup is independent.

Withdrawals and expiry cannot alter prior CSVs or backup images. Restrict copies to the authors, keep an inventory of extracts, and destroy or regenerate them after deletion. Discard disposable replay folders when finished. For a future approved study, set a backup expiry, record deletion requests privately outside restorable snapshots, and reapply them after any isolated restore before granting access. Never put this database or exports in public static storage.

A three-session replay used 81,920 bytes of SQLite storage and about 85 kB of CSV output, including 441 evidence rows. As a rough planning example, 1,000 similar sessions at the same per-session rate would use about 27 MB for the database and 28 MB per export. One full database backup adds another 27 MB. This estimate includes fixed overhead and excludes custom geometry and ordinary map files. Measure representative custom maps before sizing any real deployment.

Before a live study, obtain the institutional determination and any required approval, revise the participant information, retention, and withdrawal process, and review access, backup, and data-minimization controls. The demo has no visitor recruitment, research events in GA4, or dialog timing.
