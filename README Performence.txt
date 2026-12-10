TABLE & THYME / STAGE 14.8 PERFORMANCE
Prerequisite: working Stage 14.7B. Stop Flask (Ctrl+C) before installation.
Put this ZIP in Restaurant_OS_Premium and run:
  python -m zipfile -e Table_Thyme_Stage_14_8_Performance.zip .
  python install_performance.py
  python -m unittest -v test_performance
  python app.py
The installer checks expected source anchors before writing and backs up app.py,
static/app.js and templates/base.html to a timestamped ui_backup directory.
If it reports INSTALL ERROR, do not force edits; send the error and corresponding source.
New files: performance.py, install_performance.py, test_performance.py, this guide.
Keep performance.py in the project. No additional pip packages required.

Indexes are created automatically on startup; no row deletion. Existing order API
returns latest 100 orders exactly as before. Order-item reads now use a batch query.
Database connection wait is up to 10 seconds; existing transaction rules retained.
WAL intentionally not enabled for the current OneDrive project. Use local persistent
storage (not synced/cloud filesystem) for a production SQLite database.

New food uploads are WebP up to 1200x1200, quality 82. Existing files untouched.
Only UUID-named public WebP uploads receive a 24h cache; no API/HTML/email caching.
Guest images already lazy loaded; added lazy loading to admin images. Order/call
boards still poll every four seconds when visible, skip background tabs and refresh
when shown again; unchanged HTML is not replaced. No changes to UI design or roles.

Check customer menu, upload a food photo, place a test order, staff board transitions,
waiter calls, staff login and existing payment flow. Full Flask integration and load
benchmark are not run in the build environment. No production capacity promised.
Rollback: stop Flask and restore app.py, static/app.js and templates/base.html from
printed backup folder. The five additive indexes can remain harmlessly in SQLite.
