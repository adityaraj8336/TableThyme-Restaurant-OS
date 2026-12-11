# Table & Thyme — Restaurant OS

**A QR-enabled restaurant management and digital dining platform**

Table & Thyme brings the customer menu, table ordering, kitchen operations, service requests, billing, inventory and restaurant administration together in a single web application. It is designed for dine-in restaurants, cafés and small hospitality businesses that want to coordinate their front-of-house and back-of-house operations without relying on separate tools for each workflow.

[![Python](https://img.shields.io/badge/Python-Flask-3776AB)](https://www.python.org/)
[![Database](https://img.shields.io/badge/Database-SQLite-003B57)](https://www.sqlite.org/)
[![Hosting](https://img.shields.io/badge/Hosting-PythonAnywhere-1D9FD7)](https://www.pythonanywhere.com/)
[![Payment](https://img.shields.io/badge/Online%20payments-Test%20mode%20only-orange)](https://razorpay.com/)

## Live Demo

**[Launch Table & Thyme](https://adityaraj8336.pythonanywhere.com/)**

**[Source repository](https://github.com/adityaraj8336/TableThyme-Restaurant-OS)**

The public demo exposes the customer-facing experience. Staff and owner areas require authorization. Online payment processing is not enabled on the hosted demo; the Razorpay integration is restricted to an isolated local test environment.

> This is a hosted demonstration and a foundation for a client-specific installation, not a claim that the application has completed an independent production security or payment-compliance audit.

## Contents

- [Project overview](#project-overview)
- [Core features](#core-features)
- [Roles and permissions](#roles-and-permissions)
- [System architecture](#system-architecture)
- [Technology stack](#technology-stack)
- [Application workflow](#application-workflow)
- [Database design](#database-design)
- [Project structure](#project-structure)
- [Local installation](#local-installation)
- [Configuration](#configuration)
- [Online payment integration](#online-payment-integration)
- [Security and data protection](#security-and-data-protection)
- [Testing](#testing)
- [Deployment](#deployment)
- [Client onboarding and handover](#client-onboarding-and-handover)
- [Limitations and future development](#limitations-and-future-development)

## Project Overview

### Problem

Restaurants often coordinate orders through printed menus, handwritten notes, verbal communication and separate billing tools. This can introduce order-entry mistakes, delays between the dining area and kitchen, difficulty tracking requests and incomplete operational reporting.

### Solution

Table & Thyme provides a shared operational workspace in which customers can browse and order, kitchen staff can track preparation, waiters can coordinate table service, and management can monitor restaurant activity. A centralized backend keeps business rules and order data consistent across the different interfaces.

### Intended outcomes

- Reduce repeated manual order entry and unnecessary staff coordination.
- Improve visibility of order progress and customer requests.
- Make menu, availability and pricing changes easier to manage.
- Keep billing and operational records accessible to authorized staff.
- Provide a foundation for restaurant-specific digital services and integrations.

These are design objectives, not measured claims about revenue growth or service-time reductions.

## Core Features

### Customer dining experience

- Responsive digital menu with category-based browsing.
- Table-specific QR ordering and dining sessions.
- Product images, descriptions, pricing and availability information.
- Cart management and quantity controls.
- Supported item customization options and preferences.
- Server-side order creation and calculation of totals.
- Private order tracking for the customer's dining session.
- Call Waiter and Request Bill actions.
- Pay-at-counter workflow.
- Guest language options and configurable recommendations.
- Interactive 3D food previews and supported AR experiences for configured models and compatible devices.
- Customer feedback and loyalty-related experiences.

### Owner and administration

- Central restaurant dashboard for operational oversight.
- Menu Studio for creating and updating menu categories and items.
- Product image upload, pricing, availability and archive management.
- Table configuration and QR-based access management.
- Order monitoring and staff administration.
- Restaurant settings, including operating hours and billing policies.
- Management of customizations, languages, recommendations and 3D assets.
- Feedback management and loyalty configuration.
- Inventory, analytics and financial-reporting tools.
- Database backup management and configurable email-service features.

### Kitchen and service operations

- Kitchen dashboard for incoming orders and preparation progress.
- Waiter dashboard for ready orders and table service requests.
- Order-status progression through the preparation and service workflow.
- Staff-role-based access to operational screens.
- Periodic dashboard polling for updated information without requiring continuous manual refresh.

### Billing and customer retention

- Server-calculated billing totals and configurable tax/discount policies.
- Billing and invoice views, cashier workflows and payment-status records.
- Loyalty reward tracking and applicable reward adjustments.
- CSV reporting and printable financial views where supported.
- Isolated Razorpay test checkout, combined eligible dining bills and signed test webhook reconciliation.

The online checkout features above are test-environment functionality. They must not be represented as active live payment processing.

## Roles and Permissions

| Role | Primary responsibilities |
| --- | --- |
| Customer / guest | Browse the menu, order from a dining session, track eligible orders and request service. |
| Owner | Manage restaurant settings, menu, staff, tables, reporting, operations and backups. |
| Kitchen | View assigned operational orders and update preparation status. |
| Waiter | Coordinate ready orders, serving and table requests. |
| Cashier | Handle authorized billing, payment-status and loyalty-related operations. |

Staff permissions are enforced by the backend; hiding a button in the browser is not the sole access-control mechanism. Exact access and available actions depend on the installed configuration and staff account role.

## System Architecture

```mermaid
flowchart TD
    G[Customer / QR dining session]
    O[Owner dashboard]
    K[Kitchen dashboard]
    W[Waiter dashboard]
    C[Cashier dashboard]
    G --> UI[HTML / CSS / JavaScript / Jinja]
    O --> UI
    K --> UI
    W --> UI
    C --> UI
    UI --> F[Flask application]
    F --> A[Authentication and request protection]
    F --> B[Business logic and feature modules]
    A --> B
    B --> D[(SQLite database)]
    B --> M[Uploaded images and 3D assets]
    B --> R[Reports and private backups]
    B -. Isolated test mode only .-> P[Razorpay Test API]
    P -. Signed test webhook .-> B
```

### Presentation layer

Jinja templates render customer and staff interfaces. CSS handles responsive presentation, while JavaScript manages interactive UI behavior, API requests, cart controls and dashboard refreshes.

### Application layer

The Flask application handles HTTP requests, routing, authentication, validation, order processing and integration of individual feature modules. Business-critical calculations and authorization decisions belong on the server rather than in client-side JavaScript.

### Data layer

SQLite stores application state and relationships between operational entities. Uploaded media is managed through the application's file-storage structure. Database backups and production configuration are kept outside the public static directory and source repository.

### Integration layer

Email-related modules and the Razorpay test integration connect the application with external services when configured. Service credentials are supplied through private configuration rather than committed to the repository.

## Technology Stack

| Layer | Technology | Purpose |
| --- | --- | --- |
| Backend | Python, Flask | Routing, application logic and API endpoints |
| Templates | Jinja | Server-rendered web interfaces |
| Frontend | HTML, CSS, JavaScript | Responsive layouts and interactive user experience |
| Database | SQLite, Python `sqlite3` | Persistent relational data and transactions |
| Authentication | Flask sessions, Werkzeug password hashing | Staff sessions and password protection |
| Media | WebP images, GLB assets | Menu imagery and supported 3D food previews |
| Payment integration | Razorpay Test API and signed webhooks | Isolated payment development and verification |
| Testing | Python test modules, pytest | Automated functional and regression testing |
| Version control | Git, GitHub | Source management and release history |
| Deployment | PythonAnywhere, WSGI, HTTPS | Hosted Flask application |

The exact Python package dependencies are maintained in `requirements.txt`.

## Application Workflow

### 1. Customer ordering

```mermaid
flowchart LR
    A[Scan table QR / open menu] --> B[Establish dining session]
    B --> C[Browse and customize items]
    C --> D[Review cart]
    D --> E[Submit order]
    E --> F[Backend validation]
    F --> G[Persist order]
    G --> H[Kitchen and staff views]
    G --> I[Customer tracking]
```

The guest enters the digital dining experience, selects available items and submits an order. The backend validates the request, associates the order with its dining context, computes authoritative totals and stores the order. The order then becomes available to the relevant staff interfaces.

### 2. Kitchen preparation and table service

```mermaid
stateDiagram-v2
    [*] --> NEW
    NEW --> PREPARING
    PREPARING --> READY
    READY --> SERVED
    SERVED --> [*]
```

Kitchen staff update preparation progress. Waiters coordinate serving when an order is ready. Authorized cancellation and other exceptions follow the application's business rules. Payment status is tracked separately from food preparation status.

### 3. Billing and settlement

Staff review eligible orders, apply configured billing policies, and record the applicable payment status. Customers can request a bill and use the counter-payment workflow on the hosted demo. The application supports invoicing and loyalty-related operations subject to the configured rules.

Online test checkout additionally supports eligible combined bills for the dining session, server-computed payable amounts, payment verification and test webhook reconciliation. It does not enable live merchant settlement.

### 4. Menu and inventory management

An authorized owner manages categories, items, prices, product availability and images. The customer interface displays the resulting menu data. Archiving an item avoids removing its historical order references. Inventory and analytics tools provide further operational visibility.

### 5. Staff and account management

The owner configures authorized staff accounts and their roles. Account-management modules provide password and email-related workflows, subject to the configured email service and verification requirements. Staff should use individual accounts and must not share owner credentials.

## Database Design

The database uses related records for restaurant operations. The following diagram is a **conceptual model**, not a complete physical SQLite schema or migration specification.

```mermaid
erDiagram
    TABLE ||--o{ ORDER : receives
    ORDER ||--|{ ORDER_ITEM : contains
    CATEGORY ||--o{ MENU_ITEM : groups
    TABLE ||--o{ SERVICE_REQUEST : receives
    ORDER }o--o{ INVOICE : billed_through
    INVOICE ||--o{ PAYMENT_RECORD : settlement_history
```

| Data area | Purpose |
| --- | --- |
| Users and staff | Account identity, authentication and role information |
| Tables and dining sessions | Table access and customer ordering context |
| Categories and menu items | Catalog, pricing, images and availability |
| Orders and order items | Order contents, quantities, totals and operational state |
| Table requests | Waiter calls and bill requests |
| Billing and payment records | Invoice information and settlement state |
| Loyalty, inventory and feedback | Customer retention and operational records |
| Restaurant configuration | Settings and applicable business policies |
| Isolated test payment records | Test gateway references, payment locks and reconciliation state |

Consult the schema and initialization logic in `app.py` and the relevant feature modules for authoritative table definitions. Existing databases should be backed up before application upgrades.

## Project Structure

```text
TableThyme-Restaurant-OS/
├── app.py                         # Main Flask application
├── staff_auth.py                  # Staff authentication and account management
├── security_hardening.py          # Request and deployment safeguards
├── order_idempotency.py           # Duplicate-order protection
├── tracking.py                    # Customer order tracking
├── billing.py                     # Billing and invoice operations
├── payments.py                    # Isolated test payment integration
├── customer_payments.py           # Guest test checkout and billing workflow
├── customer_payment_webhook.py    # Signed test webhook reconciliation
├── loyalty.py                     # Loyalty management
├── inventory.py                   # Inventory features
├── analytics.py                   # Operational analytics
├── financial_reports.py           # Financial reporting
├── customization.py               # Item customization
├── recommendations.py             # Recommendation features
├── languages.py                   # Language configuration
├── food3d.py                      # 3D food asset features
├── feedback.py                    # Feedback workflow
├── restaurant_settings.py         # Restaurant configuration
├── backup_service.py              # Database backup management
├── email_recovery.py              # Account recovery workflows
├── email_verification.py          # Email verification workflows
├── performance.py                 # Performance-related utilities
├── static/
│   ├── app.js                     # Main frontend interactions
│   ├── style.css                  # Visual styling
│   ├── food3d/samples/            # Sample 3D assets and previews
│   └── uploads/                   # Menu media storage
├── templates/                     # Customer and role-specific interfaces
├── test_*.py                      # Automated test modules
├── requirements.txt              # Python dependencies
├── production_start.sh           # Deployment-related script
├── .gitignore                     # Private/runtime file exclusions
└── README.md                      # Project documentation
```

The tree shows primary runtime components, not every tracked file. Historical installation scripts and development utilities may also exist in the repository. They are not normal startup requirements; do not rerun them against a configured installation without reviewing their effects.

## Local Installation

### Prerequisites

- A supported Python 3 installation (the current project has been exercised locally with Python 3.14 and hosted with Python 3.13).
- Git and access to the source repository.
- A modern browser.
- Network access to install dependencies and use optional external integrations.

### Start a local development instance

```bash
git clone https://github.com/adityaraj8336/TableThyme-Restaurant-OS.git
cd TableThyme-Restaurant-OS
python -m venv .venv
```

Activate the environment using the command for your platform.

```bash
# Windows (Git Bash)
source .venv/Scripts/activate

# Linux / macOS
# source .venv/bin/activate

python -m pip install -r requirements.txt
```

For local development, use a new development database rather than a copy of a client's live database:

```bash
export TT_ENV=development
export TT_PUBLIC_ORIGIN=http://127.0.0.1:5000
export RESTAURANT_DB=restaurant.db
python -m flask --app app setup-owner
python app.py
```

Follow the owner-setup prompts using a strong, unique password. Review the startup output and open **http://127.0.0.1:5000/** in your browser.

Do not use a static-file preview server to run this Flask application. Do not overwrite an existing database with a fresh one. If an installation already contains legacy demonstration accounts, replace or disable their default credentials before any public deployment.

## Configuration

Keep environment values in a private local or deployment configuration file. Never commit API secrets, real credentials, client databases or private backups.

| Environment variable | Purpose |
| --- | --- |
| `TT_ENV` | Application environment (`development` or `production`) |
| `TT_PUBLIC_ORIGIN` | Expected application origin, including the scheme |
| `FLASK_SECRET_KEY` | Strong, persistent session-signing secret |
| `RESTAURANT_DB` | SQLite database path |
| `TT_SMTP_CONFIG_KEY` | Private encryption key for supported SMTP configuration |
| `PAYMENT_MODE` | Payment integration mode; keep disabled for the hosted demo |
| `TT_CUSTOMER_PAYMENT_TEST` | Explicit customer test checkout feature flag |
| `TT_RAZORPAY_WEBHOOK_TEST` | Explicit signed test webhook feature flag |
| `RAZORPAY_KEY_ID` | Razorpay API key identifier for the isolated test environment |
| `RAZORPAY_KEY_SECRET` | Private Razorpay API secret |
| `RAZORPAY_TEST_WEBHOOK_SECRET` | Separate secret for verifying test webhook signatures |

Production requires a configured HTTPS public origin, strong persistent secrets and properly configured owner/staff accounts. For the demonstration deployment, the test flags remain disabled and real merchant credentials are not configured.

## Online Payment Integration

### Current implementation status

| Capability | Status |
| --- | --- |
| Pay at counter and manual payment-status workflow | Available |
| Razorpay payment-link integration | Implemented for isolated test mode |
| Combined eligible guest bills and billing adjustments | Tested in local test mode |
| Test payment verification and signed webhook handling | Tested locally |
| Permanent hosted payment webhook | Deferred |
| Live merchant onboarding and settlement | Deferred |
| Production payment security audit | Deferred |
| Live refund and dispute workflow | Requires completion and verification before live use |

### Test-mode architecture

Test checkout is gated by explicit environment settings and the dedicated `restaurant_payment_test.db` database. The integration requires test API credentials. It verifies signed webhook requests and reconciles eligible test payments using server-side records and gateway responses. These protections must not be removed merely to make test checkout accessible from the public demo.

### Client-specific merchant configuration

When a restaurant adopts the software, the restaurant should use its own eligible merchant account, verified business details and settlement bank account. The client's API credentials and webhook secret must be configured privately on the server. They must not be sent to guests or embedded in frontend assets.

Before accepting real payments, complete and verify production payment implementation, live webhook security and reconciliation, merchant onboarding, refund/cancellation handling and applicable payment policies. Test and production data and credentials must remain separated.

## Security and Data Protection

The project includes safeguards intended to reduce common application risks:

- Role-based access control and server-side authorization.
- Hashed staff passwords and protected account-management workflows.
- Session-cookie security settings appropriate to the configured environment.
- Origin checks and CSRF protections on applicable browser requests.
- Server-side validation of critical order and billing operations.
- Order idempotency handling to reduce accidental duplicate submissions.
- HTTPS and security response headers in the configured production environment.
- Test payment isolation, signed webhook verification and reconciliation checks.
- Private production configuration and database backups outside the source directory.
- Automated regression tests covering multiple application and security workflows.

These safeguards are not a substitute for an independent security assessment. A complete production payment audit, broader secret-history review, business-specific privacy review and operational hardening remain necessary before commercial use. Limit access to customer information, maintain least-privilege staff accounts and configure an appropriate backup-retention policy.

## Testing

Install the project dependencies and pytest in the development environment:

```bash
python -m pip install -r requirements.txt
python -m pip install pytest
python -m pytest -q
```

The repository contains tests for application workflows, backup operations, customer test payments, financial logic, idempotency, performance, account recovery, security and email verification.

### Recorded release verification

The local application test run before the latest merge reported:

```text
84 passed in 9.80s
```

The application was also imported under production configuration using an isolated copy of the hosted database. The reported results were:

```text
Production startup: PASS
Homepage status: 200
Disabled webhook status: 404
Production compatibility: PASS
```

These are recorded results from the December 2026 release process, not continuously updated CI metrics or evidence of a full independent audit. Re-run tests on the exact revision and environment used for each new release. Complete live functional smoke tests after each deployment.

## Deployment

The demonstration application is hosted on PythonAnywhere using Flask through WSGI, HTTPS and a Python virtual environment. The production environment and database are stored privately outside the Git checkout.

### Release workflow

1. Review source changes and run automated regression tests locally.
2. Verify that private configuration, database files and secrets are excluded from Git.
3. Commit and push reviewed code to the remote repository.
4. On the host, fetch changes and verify that the working directory is clean.
5. Create and integrity-check a private SQLite backup using SQLite's backup API.
6. Update the source with a fast-forward-only pull.
7. Validate dependencies, syntax and application startup against an isolated database copy.
8. Reload the WSGI application through the hosting dashboard.
9. Verify public and authenticated workflows and inspect error logs.
10. Confirm that disabled payment features remain inaccessible.

Example source-update commands, after the backup and pre-update checks:

```bash
git fetch origin
git pull --ff-only origin main
git log -1 --oneline
```

Use the host's configured virtual environment and WSGI entry point. Do not use Flask's development server as a public production server. A failed migration or release may require a coordinated code/database recovery; do not blindly restore an older backup over newly created restaurant data.

The free hosting plan is used for the demonstration. Review its current renewal, storage, worker and service limits before deciding whether it is suitable for a real restaurant's expected traffic and uptime requirements.

## Client Onboarding and Handover

For each restaurant installation, complete the following before operational use:

- [ ] Confirm restaurant branding, contact information, policies and operating hours.
- [ ] Create an isolated client installation and a dedicated database.
- [ ] Configure the client's owner account and individual staff accounts.
- [ ] Remove or replace any demonstration accounts, sample menu items and test records.
- [ ] Configure categories, dishes, prices, images, customizations and availability.
- [ ] Configure dining tables, generate table QR access and verify each table's ordering flow.
- [ ] Verify applicable billing, tax, discount and loyalty rules with the restaurant.
- [ ] Configure supported email features and verify delivery and recovery workflows.
- [ ] Test customer, kitchen, waiter, cashier and owner workflows end to end.
- [ ] Configure the client's domain, HTTPS, hosting capacity and monitoring as appropriate.
- [ ] Establish private backups, retention, restore testing and maintenance responsibilities.
- [ ] Review privacy, security, accessibility and business-specific operational requirements.
- [ ] If online payments are requested, finish the production payment audit and merchant-specific integration before activation.
- [ ] Train staff, document account recovery and agree on support and handover arrangements.

Each business should have its own configuration and data isolation. This repository is not presented as a verified multi-tenant SaaS platform. Separate restaurant data and credentials unless a dedicated tenant-isolation architecture is implemented and tested.

## Limitations and Future Development

- Live online payment processing, permanent webhook deployment and the production payment audit are deferred.
- Email functionality depends on a verified and correctly configured mail service.
- 3D/AR experiences depend on suitable assets, browser support and device capabilities.
- SQLite is appropriate for the current demonstration architecture; higher-volume deployments may require a database and concurrency review.
- The current hosting setup is a demo deployment, not an enterprise uptime guarantee.
- Further accessibility, load, security and client-specific acceptance testing is recommended before commercial rollout.
- Future development may include production payment settlement and refunds, enhanced monitoring, additional integrations and a dedicated multi-location or multi-tenant architecture.

## Project Ownership and Usage

Developed by **Aditya Raj**.

GitHub: [adityaraj8336](https://github.com/adityaraj8336)

Live demo: [Table & Thyme Restaurant OS](https://adityaraj8336.pythonanywhere.com/)

No open-source license is granted by this README. Commercial use, redistribution and client licensing should follow an explicit agreement with the project owner and the applicable licenses of third-party dependencies and assets.

---

**Table & Thyme — Connecting the dining experience with restaurant operations.**
