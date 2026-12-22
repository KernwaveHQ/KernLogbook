# KernLogbook

A free vehicle travel logbook for Odoo 20, by [Kernwave](https://kernwave.com).

| Module | What it does |
| --- | --- |
| `kern_logbook` | Trips, vehicles, costs, tax-year logbooks, checks, PDF and Excel export |
| `kern_logbook_expense` | Optional: claims the business kilometres through Odoo Expenses |

## Versions

Each Odoo version has its own branch.

| Branch | Odoo | Status |
| --- | --- | --- |
| [`20.0`](https://github.com/KernwaveHQ/KernLogbook/tree/20.0) | 20 | Ready |
| [`19.0`](https://github.com/KernwaveHQ/KernLogbook/tree/19.0) | 19 | Planned |
| [`18.0`](https://github.com/KernwaveHQ/KernLogbook/tree/18.0) | 18 | Planned |

## Install

1. Put both folders in your Odoo addons path and restart Odoo.
2. Apps, Update Apps List, then install **KernLogbook**. The expense add-on installs by itself when Odoo Expenses is installed.
3. Give each driver the **Logbook** access right, and add a vehicle under Configuration.

The PDF needs `wkhtmltopdf` on the server, as all Odoo PDF reports do.

## Tests

```bash
odoo server -d test_db -i kern_logbook,kern_logbook_expense --test-tags /kern_logbook,/kern_logbook_expense --stop-after-init
```

## Please note

KernLogbook is not affiliated with, approved or endorsed by the South African Revenue Service (SARS). The amounts it shows are estimates, not tax advice.

## Licence

LGPL-3. See the `LICENSE` file.
