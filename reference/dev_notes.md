# Dev Notes

High-level, append-only notes on notable changes. Newest entries at the bottom.

## 2026-07-07 — Improve `datetime_from_string` robustness and coverage

Branch: `improve-datetime-parsing`

Reworked `morpc.utils.datetime_from_string` to catch a wider range of date/datetime
string and numeric representations and to fix correctness bugs:

- Numeric inputs (int **and** float) now dispatch by digit count
  (19=ns, 13=ms, 10=s, 8=YYYYMMDD, 6=YYYYMM). Fixes the float bug where any float
  was treated as Unix seconds (e.g. `20210310.0` -> 1970). `int`, `float`, and
  all-digit `str` now resolve identically.
- Removed the hand-rolled ISO regex; pandas validates/parses ISO 8601 directly.
- Ambiguous dates (e.g. `10/2/2020`) are parsed month-first (US) via `dateutil`.
- Added `dateparser` as an optional final fallback for natural-language, relative,
  and localized strings; skipped gracefully if not installed.
- Output normalized to tz-naive (wall-clock preserved) so results never mix
  aware and naive datetimes. **Behavior change:** ISO-with-offset inputs previously
  returned tz-aware; they now return naive.
- Added `dateparser` to `pyproject.toml` dependencies.

Not execution-tested in the dev container (pandas/dateparser not installed there);
pure-Python digit/regex logic verified, file byte-compiles. Run `pytest` in a full
env to confirm.

## 2026-09-11 — Pass release notes to `gh` in a file

Branch: `fix/release-notes-file`

`morpc.frictionless.create_release` passed the generated release notes inline as
`gh release create --notes <text>`. For a release with many resources the notes plus
the asset paths exceed the maximum Windows command line length, so `CreateProcess`
fails before `gh` runs with `FileNotFoundError: [WinError 206] The filename or
extension is too long`.

- Notes are now written to a file in a `tempfile.mkdtemp()` directory and passed as
  `--notes-file`. The directory is removed in a `finally` so it is cleaned up whether
  or not `gh` succeeds. A dry run writes nothing.
- Added an `overrideNotes` parameter that replaces the generated notes verbatim.
  `notes` keeps its meaning as intro text above the generated `## Resources` section
  and is ignored (with a warning) when `overrideNotes` is given.

Note this does not shorten the asset path list, which is still passed positionally and
contributes to the same command line length limit.

## 2026-09-11 — Upload release assets in batches

Branch: `fix/release-asset-batching`

Follow-up to the `--notes-file` change. Asset paths were still passed positionally to
`gh release create`, so a release with many resources could exceed the maximum Windows
command line length on the paths alone and fail the same way (WinError 206).

- Added `_batch_assets(assets, baseLength, limit=30000)`, which groups paths so each
  projected command line stays under the limit. 30000 leaves headroom below Windows'
  32767-character cap for quoting and the environment block.
- `create_release` now creates the release with no assets and uploads them with
  `gh release upload` in batches, logging progress per batch.
- If the create or any upload fails, the release and its tag are deleted
  (`gh release delete --yes --cleanup-tag`) and the original exception re-raised. The
  cleanup does not raise on failure so that it cannot mask the error that explains the
  failure; it logs instead and tells the user to delete the release manually.

**Behavior change:** releases are no longer atomic. There is a window in which the
release exists with only some assets. The rollback narrows that window but cannot close
it: if the delete also fails, a partial release and its tag are left behind and must be
removed by hand before retrying.

## 2026-12-09 09:17 — Validate the _cache copy of a release-asset resource

Branch: `fix/validate-uses-cache`

`validate_resource()` validated a resource against its `path`, which for a published
resource is a GitHub release URL. `load_data()` had already read and hash-checked the local
`_cache` copy, but `validate=True` then fetched the URL, which fails with a 404 on a private
release (frictionless sends no token) and fails offline.

- When `path` is a URL and the `_cache` file exists next to the resource, validation now
  runs against that local file. The existing CSV line-ending handling applies to it.
- With no local cache, behavior is unchanged: the URL is validated.

## 2026-12-09 09:23 — Release-and-load demo notebook

Branch: `fix/validate-uses-cache`

Added `doc/07-morpc-release-demo.ipynb`: the minimal end-to-end pattern for publishing a
workflow's outputs as a GitHub release and loading them in another repo (data → schema →
resource → `prepare_release()` → `create_release()` → `load_package()` into `input_data`).

- Runs in a temp folder and uses `dryRun=True`, so executing it writes nothing to the repo
  and publishes nothing.
- The consumer step shows the release-URL call as text and runs against the local package,
  since the demo has no real release. Its `validate=True` relies on the `_cache` fix above.

## 2026-12-09 09:28 — load_package copies a local _cache instead of re-downloading

Branch: `fix/validate-uses-cache`

Loading a local package (e.g. a sibling repo's `output_data`) into a different `archiveDir`
copied local-path data but re-downloaded release-asset data, even when the file was already
on disk at the package's `_cache`. For large assets (geos-collect's ~195 MB GeoPackage)
that meant a needless download.

- `load_package()` now copies the `_cache` file from the package directory into
  `archiveDir` when it exists there; `load_data()` then hash-checks and reuses it. Without
  one, it downloads as before.
- `test_load_package_fetches_shared_data_file_once` now moves the GeoPackage away from the
  package rather than copying it, so it still exercises the download path.
- The release demo's consumer step now archives into `input_data`, matching the real call.

## 2026-12-09 09:41 — Cast yearmonth fields as monthly Periods

Branch: `feature/yearmonth-period`

`cast_field_types()` had no branch for the Frictionless `yearmonth` type and fell through to
`astype("yearmonth")`, so `load_data()` raised `TypeError` on any schema with one.

- `yearmonth` now casts to `pd.PeriodIndex(..., freq="M")` (dtype `period[M]`). Chosen over
  first-of-month datetimes because it keeps the type's meaning (no day) and writes back to CSV
  as `YYYY-MM`. Nulls become `NaT`.
- `add_missing_fields()` adds a missing `yearmonth` field as an empty `period[M]` column.

## 2026-12-09 09:49 — Cast geopoint fields as shapely Points

Branch: `feature/yearmonth-period`

`geopoint` fell through to `astype("geopoint")` and raised `TypeError`, like `yearmonth`.
It is the only other unsupported type used in local MORPC schemas (morpc-purpleair-model).

- Each value is parsed with the schema field's own `read_cell()`, so all three Frictionless
  formats (default `"lon, lat"`, array, object) are handled without reimplementing them, then
  becomes `shapely.Point(lon, lat)`, matching the shapely objects the geojson branch produces.
- Nulls stay `None`; an unparseable value raises `ValueError`.
- `add_missing_fields()` adds a missing geopoint field as nulls.

## 2026-12-09 09:57 — Cast year fields as nullable Int64

Branch: `feature/yearmonth-period`

`year` fields came back as `float64` (`2024.0`) whenever a value was missing, and
`add_missing_fields()` raised on them.

- `cast_field_types()` now returns `Int64`, so years stay integers with or without nulls.
- `add_missing_fields()` adds a missing `year` field as an empty `Int64` column.
- Considered `period[Y]` to match `yearmonth`, but rejected: `df.year == 2024` silently
  returns False, `>= 2020` raises, and `to_sql` fails, which would break existing integer use.

## 2026-12-09 10:07 — Docs deploy on Node 24

Branch: `fix/docs-node-version`

The MyST Pages deploy pinned Node 18, but the workflow installs the latest `mystmd`, which now
requires Node >= 22, so every docs build on `main` failed before building. Set
`node-version: 24.x` (current LTS). `mystmd` itself is still unpinned.
