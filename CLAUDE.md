# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

DrawingsCrawler — a Tkinter desktop app (`EurochemSorter`) that scans a network source
folder for Eurochem project drawing files, filters them by discipline / area / sub-area /
extension (parsed from filename conventions), and copies them into a new, organized folder
structure, keeping only the latest revision of each drawing in a `Master` subfolder while
older revisions stay alongside it. A second mode ("ОЗХ") handles a different project scope
whose filenames don't follow that convention at all — see below.

## Commands

```bash
pip install -r requirements.txt   # install deps (Pillow + openpyxl at runtime, PyInstaller for builds)
python main.py                    # run the app
python build.py                   # build a standalone onefile .exe via PyInstaller -> dist/EurochemSorter.exe
```

There is no test suite, linter, or formatter configured in this repo.

## Architecture

The app is split into a UI layer and a pure logic layer, with no test coverage — be
extra careful with manual verification when touching `dwg_sorting_script.py`.

- **`main.py`** — entry point. Resolves `application_path` differently for a frozen
  PyInstaller build (`sys.frozen`) vs. running as a script, then starts the Tkinter
  mainloop with `SorterApp`.
- **`app_gui.py`** — all UI (`SorterApp`, `PreviewWindow`), styled to resemble macOS
  (color constants prefixed `MACOS_*`). Key mechanics:
  - Long-running work (scanning/analysis/copying) runs in background `threading.Thread`s
    so the Tk mainloop isn't blocked. UI updates come back via `root.after(0, ...)` and a
    thread-safe `log_queue` polled every 100ms (`process_log_queue`).
  - Cancellation is cooperative: a shared `cancel_event` (`threading.Event`) is checked
    periodically inside the long loops in `dwg_sorting_script.py`, which raise
    `ProcessCancelledError` when set.
  - The area/sub-area filter lists are cascading: selecting main areas repopulates the
    sub-area listbox from `AREA_DATA`.
  - Flow: user picks a source folder + filters → "Анализ и предпросмотр" builds a copy
    plan in a background thread → `PreviewWindow` shows the resulting folder tree
    (Treeview) before anything is written → "Сохранить" picks the destination and
    executes the copy plan (also cancellable, also on its own thread).
  - `resource_path()` resolves bundled assets (`app_icon.ico`, `eurochem_logo.png`)
    correctly both when run as a script and when frozen via PyInstaller (`sys._MEIPASS`).
  - An optional "Файл реестра" picker (`self.register_path`) feeds an Excel transmittal
    register into the sort — never required, the app works identically without one.
    A "Режим ОЗХ" checkbox (`self.ozh_mode_var`, wired to `toggle_ozh_mode`) switches the
    whole run to the ОЗХ path.
  - `toggle_ozh_mode()` swaps which filter frame is visible: `self.frame_discipline_area`
    (Раздел/Участок/Объект — the SAP/CC filename-structure filters, irrelevant in ОЗХ
    mode) vs. `self.frame_ozh` (ОЗХ's own three filters — see below). Both are packed
    with `before=self.frame_extensions` so whichever is shown lands in the same visual
    slot; `self.frame_extensions` (file extension checkboxes) is a separate frame that
    stays visible in both modes, since both `build_copy_plan_from_paths` and
    `build_copy_plan_for_ozh` filter by extension.
  - ОЗХ mode's `frame_ozh` mirrors the standard mode's filter UX, but over a different
    three dimensions — `self.ozh_discipline_listbox` / `self.ozh_designer_listbox` /
    `self.ozh_object_listbox`, populated at startup from `ozh_config.DISCIPLINE_MARKS` /
    `DESIGNERS` / `OBJECTS` (static, not read from any file at runtime — same pattern as
    `DISCIPLINES`/`AREA_DATA` for standard mode). All three require at least one
    selection to start, like standard mode's filters. There used to be a fourth thing to
    pick here — which register *sheet(s)* to load — that's gone: `run_analysis_logic_ozh`
    now loads the whole register unconditionally when one is given, and scoping happens
    entirely through these three filters instead (see `build_copy_plan_for_ozh` below for
    why per-sheet selection turned out to be the wrong lever to scope with).
- **`dwg_sorting_script.py`** — pure logic, no Tkinter imports, three-stage pipeline:
  1. `collect_all_filepaths` — recursive `os.walk` scan. Uses `make_long_path_aware` to
     prefix paths with `\\?\` / `\\?\UNC\` so Windows long-path/UNC limits don't break
     scanning of deep network shares.
  2. `build_copy_plan_from_paths` — parses each filename by splitting on `-` into
     `DISCIPLINE-MAINAREACODE-SUBAREACODE-...`, filters against the selected sets, then
     extracts a revision token from the underscore-separated tail via
     `parse_drawing_info` (single uppercase letter, a plain number, or `L<digits>`).
     Drawings are grouped by `identifier` (everything before the revision token) into
     `drawings_map`. The "latest" revision is determined only among versions whose
     filename contains one of `LATEST_STATUS_SUFFIXES` (`_IFC`, `_IFF`, `IFR`), ranked
     via `get_revision_sort_key`. The latest revision's file goes into a `Master`
     subfolder under `MainArea/SubArea/Discipline/`; any file whose filename contains
     `AS_BUILT_SUFFIX` (`_ASB`) goes into a sibling `As-built` subfolder instead
     (checked before the Master/latest check, so it takes priority); every other
     revision stays directly under `MainArea/SubArea/Discipline/`.
     If an optional `register_lookup` dict is passed in (see `register_lookup.py`
     below), and a drawing's `identifier` matches a "Document No." key in it, the
     register's `rev`/`is_as_built` **override** the filename-derived latest/As-built
     decision for every version of that drawing — filename parsing only decides for
     drawings the register doesn't know about. This is the "hybrid" design: the register
     is a pure enrichment layer, never a hard dependency — everything above works exactly
     as before when `register_lookup=None`.
  3. `execute_copy_plan` — physically copies files (`shutil.copy2`), creating destination
     directories as needed and skipping files that already exist at the destination.
  - `build_copy_plan_for_ozh` — separate entry point for ОЗХ-style sources, where the
    filename alone never carries a usable area/object code. Unlike
    `build_copy_plan_from_paths` (which filters *before* parsing, since the filename
    structure directly encodes discipline/area/sub-area), here every file first gets
    three independent facts resolved, and filtering happens *after*:
      - **object**: from `ozh_lookup` (register, if loaded and this Document No. is in
        it) — its `object` field is a raw *sheet name* (e.g. `"ЖК-Химик_БК"`), mapped
        through `ozh_config.SHEET_TO_OBJECT` to the canonical name (`"Химик"`) the GUI's
        object filter actually uses; falls back to
        `contract_data.find_contract_for_identifier()`'s `objects` list otherwise. A
        contract with more than one candidate object (the Kazmintech Engineering
        framework contract covers three sites at once) is inherently ambiguous from the
        document number alone — but selecting a specific object in the GUI filter can
        *resolve* it: candidates are intersected with the user's selection first, and if
        exactly one survives, that's used directly; if 2+ survive, it lands in a
        combined folder `"Obj1 + Obj2 (уточнить объект)"` (the `" + "` separator, not
        `"/"` or `"|"` — `sanitize_foldername` strips those as illegal path characters);
        if the intersection is empty, the file has no valid object and is excluded.
      - **discipline**: `entry['discipline']` from the register when present, else
        `extract_discipline_mark(identifier)` — ОЗХ document numbers put the drawing
        mark (КЖ, КМ, АР, ГП, ТХ, ЭС, ИГДИ, ...) as the last dash-separated segment, so
        this walks from the end, skips purely-numeric segments (trailing instance
        numbers like `"-01"`), and takes just the first word of what's left (drops a
        block/section suffix like `"БЛ1"` off `"АР БЛ1"`). Either source is then run
        through `normalize_discipline_mark()`, which collapses numbered/dotted variants
        (`"ЭП1"`, `"СМ.КЖ"` → `"ЭП"`, `"СМ"`) to match the base marks in
        `ozh_config.DISCIPLINE_MARKS` — otherwise the discipline filter would never
        match half of what it's supposed to.
      - **designer**: always looked up independently via `contract_data`, *regardless*
        of whether the object came from the register — so the designer filter still
        works for register-resolved files. When it comes up `None` (the identifier
        doesn't contain a known contract number — common for e.g. "ЖК Химик" documents
        that use an unrelated `"212-2059186-..."` numbering scheme instead of
        `"KZKRT.xx.xxx"`), the designer filter is **not** enforced for that file —
        penalizing a file for a fact nobody can determine, rather than one it's known to
        fail, would silently exclude a large share of legitimately in-scope files.
    A file makes it into a group only when its object resolved *and* it passes all three
    filters (an empty filter list = no restriction on that dimension, but the GUI
    requires at least one selection in each, mirroring standard mode); otherwise it is
    simply skipped — there used to be a `Не распознано/ОЗХ/<name>` catch-all folder for
    non-matches, removed on request since it just accumulated noise nobody wanted saved.
    Earlier revisions of this scoped the `contract_data` fallback by which register
    *sheets* the user picked (`allowed_ozh_sheets`) — that's gone; picking sheets was the
    wrong lever because the register's sheet-per-contract-stage layout doesn't line up
    with what a user actually wants to filter by, whereas object/designer/discipline do,
    directly.
    Files that pass are grouped by `(object, discipline, identifier)` and get the same
    "latest revision → Master" treatment as `build_copy_plan_from_paths`, via
    `is_ifc_eligible()` + `get_revision_sort_key`: IFC/IFF (`"_ifc"`/`"_iff"` substring)
    is a final, construction-ready status and its revision is eligible to be "latest";
    IFR (`"ifr"` substring) is review-only and never eligible; a filename with **neither**
    marker also counts as eligible — many real ОЗХ filenames carry no status suffix at
    all, and by agreement that's treated as IFC rather than "unknown so skip it". Among
    eligible versions in a group, the one with the highest `get_revision_sort_key` (a
    letter tier for review revisions — IFR A, B, C, ... — a separate, higher tier for
    numeric ones — IFC 0, 1, 2, ...) goes to `Object/Discipline/Master/`; As-Built (as
    before) overrides Master into `Object/Discipline/As-built/` when present; everything
    else stays directly under `Object/Discipline/`. A version with **no** revision token
    at all — a filename that's literally just the document code plus extension, e.g.
    `"...-BK.pdf"`, no `_<rev>_<lang>_<status>` tail — is real in this project: it's the
    "clean" delivered copy that coexists alongside a fuller-named one for the *same*
    document (`"...-BK_0_A_IFR.pdf"`/`.dwg`). Per `is_ifc_eligible`, no suffix still means
    IFC, so a bare file unconditionally wins Master over any numbered/lettered sibling in
    its group — it isn't compared by revision at all, it just *is* the current version.
    Only when a group has no bare IFC file does the usual highest-`get_revision_sort_key`
    comparison among numbered/lettered eligible versions decide Master.
  - `split_identifier_and_revision` — like the revision-token scan inside
    `parse_drawing_info`, but without its `>=3 dash-separated parts` guard (ОЗХ document
    numbers can have one dash or none at all, e.g. `"0030.000.08-НВ"`), returning the
    revision token alongside the identifier instead of discarding it, and — unlike
    `parse_drawing_info` — also absorbing a purely-numeric "generation" segment
    immediately before the revision token into the stripped tail (`"..._0_A_IFR"` →
    identifier ends before `"0"`, not before `"A"`). Without that, a document's bare file
    (`"...-BK.pdf"`, identifier ends at `"BK"`) and its `"..._0_A_IFR"` sibling would get
    different identifiers (`"...BK"` vs `"...BK_0"`) and never group together — the
    project's revision convention is always `"<generation>_<token>"` (matching the "Рев."
    column format in the registers, e.g. `"0_A"`), so the generation number in a filename
    carries no identifying information of its own. `strip_revision_tail`
    is a thin wrapper kept for callers that only need the identifier half.
  - `shorten_filename` / `sanitize_foldername` normalize filenames and folder names,
    stripping characters illegal on Windows and appending `_` to Windows reserved names
    (`CON`, `PRN`, `COM1`, ...) — relevant because `DISCIPLINES` contains the code `CON`,
    which collides with the reserved device name if used as a bare folder name.
- **`register_lookup.py`** — optional Excel-register reader (openpyxl), imported by
  `app_gui.py` only, never by `dwg_sorting_script.py` (the sorter stays register-agnostic
  and takes plain dicts). Two loaders:
  - `load_sap_register(path)` — reads any sheet whose name contains "transmit"
    (case-insensitive; tolerates the real-world "Transmitalls" typo), auto-detects the
    header row (it's row 4, not row 1, in both known registers) by scanning for a
    "Document No." column, and returns `{ "DISCIPLINE-AREA-SUBAREA-...": {rev, status,
    is_latest, is_as_built, ...} }` keyed exactly like `dwg_sorting_script`'s
    `identifier`. When a sheet has an explicit `latest/not` column it wins; otherwise the
    row with the highest `get_revision_sort_key` on the revision token wins
    (`_prefer_candidate`).
  - `load_ozh_register(path, sheet_names=None)` — each content sheet in this register
    *is* a physical object/contract-stage (e.g. "Нагорная канава", "ЖК-Химик_SSPG"), not
    a document-type log. `sheet_names` defaults to `None`, scanning every non-utility,
    non-Transmittals-like sheet — the GUI always calls it this way now, since scoping
    happens afterward via `build_copy_plan_for_ozh`'s object/designer/discipline
    filters rather than by restricting which sheets get loaded (an explicit
    `sheet_names` list is still accepted, for scripts/tests that want just a subset).
    Returns `{ "НОМЕР ДОКУМЕНТА": {object: <sheet name>, discipline, rev, status,
    is_as_built} }` — note `object` is the raw sheet name, translated to the canonical
    object name by `ozh_config.SHEET_TO_OBJECT` on the consuming side, not here. When the
    same document number legitimately repeats across sibling sheets of one object
    (different contract stages), the entry with the higher `get_revision_sort_key` on
    its revision token wins (`_prefer_ozh_candidate`).
  - Both loaders detect As-Built via a keyword search on the status text
    (`AS_BUILT_STATUS_KEYWORDS`) — untested against real data as of this writing, since
    no As-Built rows existed in either register yet when this was built.
- **`contract_data.py`** — hardcoded fallback for ОЗХ mode: `CONTRACTS`, a manually
  curated list of `{contract_no, contractor, role, objects}` entries built by
  cross-referencing "Реестр договоров_OSBL ....xlsx" (contract register) against real
  document numbers in "ОЗХ_REGISTER_technical.xlsx" — not derived from any file the app
  reads at runtime, so it goes stale as new contracts appear and needs manual upkeep.
  `ozh_config.py` derives its static GUI filter lists from this file.
  `find_contract_for_identifier()` does the substring match (`_normalize()` strips
  everything but letters/digits and maps common Cyrillic look-alikes — `А`→`A`,
  `Е`→`E`, etc. — to Latin before comparing, so `"KZKRT.24.555"` matches inside
  `"...KZKRT.24.555-01-..."` regardless of stray punctuation or a Cyrillic vs. Latin
  character in the contract code). The "Категория" column in the contract register
  (ПИР/СМР/Услуги) is *not* a reliable signal for EPC (design+build) contractors — two
  confirmed EPC cases (Бедел Курылыс, Юсталькон) are filed under two different
  categories there, with only the free-text scope description giving it away — so
  `role` here reflects manual verification, not an automated read of that column.
- **`ozh_config.py`** — static GUI filter data for ОЗХ mode, built from
  `contract_data.CONTRACTS`, the ОЗХ counterpart of `app_config.py`'s
  `DISCIPLINES`/`AREA_DATA`:
  - `DESIGNERS` — unique contractors whose `role` is design-related (plain `"СМР"`
    contractors are excluded on purpose — this list feeds the "Проектировщики" filter).
  - `OBJECTS` — unique `objects` values from `CONTRACTS`, plus a few known-from-the-
    register objects that don't have a `CONTRACTS` entry yet (`Водовод`, `Откосы`,
    `БМЗ`) so they remain selectable even before their contract is identified.
  - `SHEET_TO_OBJECT` — maps a register sheet name (contract-stage-specific, e.g.
    `"ЖК-Химик_БК"`) to the canonical object name in `OBJECTS` (`"Химик"`); an unmapped
    sheet name is used as-is by the caller (`dict.get(sheet, sheet)`) rather than
    raising, so a newly added, not-yet-classified sheet doesn't silently vanish.
  - `DISCIPLINE_MARKS` — ~80 real drawing marks (КЖ, КМ, АР, ГП, ТХ, ЭС, ИГДИ, ...),
    hand-curated from a frequency-filtered, normalized scan of every "Номер документа"
    in "ОЗХ_REGISTER_technical.xlsx" (numbered/dotted variants collapsed, obvious junk
    like dates and stray words dropped). Kept in sync with the normalization
    `dwg_sorting_script.normalize_discipline_mark()` applies at runtime — if that
    function's rules change, marks here may need revisiting too.
- **`app_config.py`** — static filter data: `AREA_DATA` (main area → list of sub-areas,
  each string formatted as `"CODE Description"`), `DISCIPLINES`, `EXTENSIONS`. Builds
  `MAIN_AREA_LOOKUP` / `SUB_AREA_LOOKUP` once at import time to resolve a bare code (e.g.
  `"7G02"`) back to its full descriptive folder name. When adding a new area/discipline,
  edit this file only — the GUI and sorting logic both read from it dynamically. Codes
  without a confirmed descriptive name from a project register (7G02-64, 7G02-97,
  7G16-28, 7G16-65, 7G16-79) are listed as "Не описано в справочнике участков" rather
  than a guessed name — don't invent descriptions for these without a source.
- **`build.py`** — PyInstaller build script; edit `DATA_FILES_TO_ADD` here when bundling
  new resource files into the exe.

## Local/private files (not read by the app)

- `path.txt` (git-ignored, copy of `path.txt.example`) — scratch notes for frequently
  used network paths. The app always asks for source/destination via its own dialogs.
- `Registers/` (git-ignored) — local Excel reference registers: `Transmittals`/`Transmitalls`
  logs read by `register_lookup.load_sap_register`, the ОЗХ multi-sheet register read by
  `load_ozh_register`, and "Реестр договоров_OSBL ....xlsx" (contract register) — the app
  itself never reads this last one; it was only the source used to hand-build
  `contract_data.CONTRACTS`. Re-derive that list from a newer copy of this file if
  contracts change.
