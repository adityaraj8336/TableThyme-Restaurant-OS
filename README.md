# Table & Thyme | Restaurant OS Premium (fixed)

A local Flask + SQLite restaurant workspace with customer menu, owner, kitchen and waiter dashboards. This is a rebuilt version using the shared app.py, app.js, dashboard.html and menu.html as the functional reference; the other templates and CSS were recreated rather than copied byte-for-byte.

## Windows / VS Code / Git Bash

1. Stop the old Flask server with Ctrl+C. Extract this ZIP to a new folder. Open `Restaurant_OS_Premium_Fixed` in VS Code (File > Open Folder).
2. To keep existing items, orders, and users, copy the OLD `restaurant.db` into this new folder before starting the app. Also copy any existing files from the old `static/uploads/` into the new `static/uploads/`. Keep the old folder as a backup. Never overwrite an old database with an empty one.
3. In the Git Bash terminal, in the new project folder:

```bash
python -m pip install -r requirements.txt
python app.py
```

4. Open http://127.0.0.1:5000/ in your computer's browser. Use Ctrl+Shift+R if you see old code. Do not use Live Server for Flask.

## Default local demo accounts (fresh database only)

| Role | Username | Password | URL |
|---|---|---|---|
| Owner | admin | admin123 | http://127.0.0.1:5000/dashboard |
| Kitchen | kitchen | kitchen123 | http://127.0.0.1:5000/kitchen |
| Waiter | waiter | waiter123 | http://127.0.0.1:5000/waiter |

If you copy your old database, existing credentials stay unchanged. Staff roles can be tested in separate browser profiles or private windows; logging in as a different staff member in the same browser replaces the session. Owner can access all dashboards.

## Image upload test 


## Live Demo

Experience Table & Thyme Restaurant OS.

[Launch Live Website](https://adityaraj8336.pythonanywhere.com)

- In Dashboard > Menu Studio, click Add Category or Add New Item (or Edit an existing dish).
- Select a JPG, PNG or WEBP at most 5 MB. Preview appears before saving. Click Save Item; a successful save message appears above the list.
- The backend validates and converts the photo to a uniquely named WebP in static/uploads. Existing images remain if no replacement is selected. A new photo receives a new filename to avoid cache issues.
- Refresh the customer menu. The image is visible if the item is available. Items without images show a category emoji. The archive action hides the item without deleting historical order data; tick Available to restore.
- Check from a second terminal:

```bash
ls -lh static/uploads
python -c "import sqlite3; c=sqlite3.connect('restaurant.db'); print(c.execute('SELECT id,name,image FROM menu_items').fetchall())"
```

## Other features
- Table URLs: `/?table=T01` through `/?table=T06`.
- Cart, server-side totals, order placement, category filters, waiter and bill requests.
- Kitchen: New > Preparing > Ready. Waiter: Ready > Served. Owner: accepts orders, marks paid, cancels active orders, CSV exports.
- Staff pages poll every four seconds. Payment is a manual status, not an online payment gateway.
- The database and upload folder are automatically initialized on startup, including the `image` migration for earlier databases. No existing database is included in this ZIP.

## Verification and limitations

Python/JavaScript syntax and Jinja template parsing can be checked without starting Flask. Full integration tests are in `test_app.py`; after installing requirements, run `python -m unittest -v test_app` in the project folder. This runs against temporary databases, not your existing database. The generation environment did not have Flask available, so the integration tests could not be executed there.

This is a localhost prototype, not a production deployment. Use a persistent random `FLASK_SECRET_KEY`, non-default staff passwords, CSRF protection, rate limiting, HTTPS and a production server before exposing it publicly. New installations can set `ADMIN_PASSWORD`, `KITCHEN_PASSWORD` and `WAITER_PASSWORD` before the first run. Without a configured secret, a restart logs staff out. QR/NFC, 3D/AR food, multilingual support and online payments are not included.
