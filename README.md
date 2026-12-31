# Mobile Sales

![Odoo 18.0](https://img.shields.io/badge/Odoo-18.0-714B67) ![License LGPL-3](https://img.shields.io/badge/license-LGPL--3-blue) ![Version 18.0.1.3.0](https://img.shields.io/badge/version-18.0.1.3.0-informational)

> Quotations and their confirmation by sales managers in the MobileDoo app.

Odoo 18 addon of [MobileDoo](https://github.com/MobileDoo) (`mobile_sale`).

## Overview

Quotations in the MobileDoo app: salespeople follow their quotations and sales managers or team leaders confirm them. Odoo has no
built-in quotation approval, so confirmation (`action_confirm`) *is* the manager's decision; custom approval states and buttons
appear automatically.

## Features

- **My quotations** (the user's quotations and orders) and **Confirm quotations** (open quotations: every one for sales managers,
  the team's for team leaders).
- Quotation detail with order lines, and an **editable full form** (lines, images) through the core's generic form for fields the
  view allows to edit.
- Search by customer, reference and more.
- **Push** to the salesperson when someone else confirms or cancels their quotation.
- Management overview cards `sale_to_approve`, `sale_revenue_month` and `sale_revenue_today` (company currency, compared with the
  previous period).

## Requirements

| | |
|---|---|
| Odoo | 18.0 (Community or Enterprise) |
| Odoo modules | `sale` |
| MobileDoo addons | [`mobile_connector`](https://github.com/MobileDoo/mobile_connector/tree/18.0) (same branch) |
| Client | the [MobileDoo](https://github.com/MobileDoo) app for Android and iPhone |

This branch targets **Odoo 18** only; use the branch of your Odoo version.

## Installation

```bash
git clone --branch 18.0 https://github.com/MobileDoo/mobile_sale.git
git clone --branch 18.0 https://github.com/MobileDoo/mobile_connector.git
# add the cloned folders to addons_path in odoo.conf, then:
odoo -d <database> -i mobile_sale --stop-after-init
```

The addon is the `mobile_sale/` folder at the root of the repository, so the repository folder itself can go on `addons_path`.

`auto_install` is set: Odoo installs `mobile_sale` by itself as soon as all its dependencies are installed, so putting the folders on `addons_path` and updating the Apps list is enough.

To upgrade after pulling a newer version: `odoo -d <database> -u mobile_sale --stop-after-init`.

### Full installation guide

Step by step, from the modules to the phones: server configuration, rights, home screens per role, push notifications and an acceptance checklist. [Installation guide](https://mobiledoo.pages.dev/install/) ([PDF](https://mobiledoo.pages.dev/install/MobileDoo-00-Installation-Guide.pdf)), also in Vietnamese: [Hướng dẫn cài đặt](https://mobiledoo.pages.dev/install/vi/).

### User guide

How each person uses the app day to day, one chapter per role (employees, managers, salespeople, warehouse, drivers, field service, factory). For `mobile_sale`, read chapter **3.4 Salespeople**: [User guide](https://mobiledoo.pages.dev/guide/#s3-4) ([PDF](https://mobiledoo.pages.dev/guide/MobileDoo-User-Guide.pdf)), also in Vietnamese: [Hướng dẫn sử dụng](https://mobiledoo.pages.dev/guide/vi/) ([PDF](https://mobiledoo.pages.dev/guide/MobileDoo-Huong-dan-su-dung.pdf)).

### Video guides

Short videos of the web and the mobile app, with English and Vietnamese subtitles, in the YouTube playlist [MobileDoo User guide](https://www.youtube.com/watch?v=KxSjWSjO9VM&list=PLKy9BYKGzR5w).

## Get the app and the guides

| Android | iPhone | Video guides | User guide |
|---|---|---|---|
| ![QR code of MobileDoo on Google Play](mobile_sale/static/description/google-play-qr.png) | ![QR code of MobileDoo on the App Store](mobile_sale/static/description/app-store-qr.png) | ![QR code of the video guides on YouTube](mobile_sale/static/description/youtube-qr.png) | ![QR code of the MobileDoo user guide](mobile_sale/static/description/user-guide-qr.png) |
| [MobileDoo on Google Play](https://play.google.com/store/apps/details?id=com.mobiledoo&hl=en) | [MobileDoo on the App Store](https://apps.apple.com/app/id6825443302) | [Playlist on YouTube](https://www.youtube.com/watch?v=KxSjWSjO9VM&list=PLKy9BYKGzR5w) | [User guide](https://mobiledoo.pages.dev/guide/) |

Scan a code with the camera of the phone, or open its link.

Open the app, scan the QR code of *Settings › Mobile* in Odoo (or type the server address) and sign in with your Odoo account.

## How it works

| Piece | Technical detail |
|---|---|
| Record service | `sale` on `sale.order`: scope `mine` (capability `view`) and `to_approve` (`approve`) |
| Services | `mobile.sale.service` (`_mobile_is_approver`, `_mobile_domain`, `_mobile_search_domain`, `_mobile_buttons`, `_mobile_on_state_change`, `_mobile_push_text`) |
| Routes | Generic `/records/sale/*` and, for editing lines, `/form/line/*` |

### Capabilities

| Capability | Granted when |
|---|---|
| `view` | member of `sales_team.group_sale_salesman` |
| `approve` | member of `sales_team.group_sale_manager`, **or** a salesperson who leads at least one sales team (`crm.team.user_id`) |

## Security

No groups, ACLs or data are added. Each call runs as the signed-in user, so the sales team and record rules of `sale.order` decide
which quotations a user can read or confirm.

## Extending

Replace the "to approve" definition with `_mobile_domain('to_approve', params)` (for example to require a custom state), adjust
buttons with `_mobile_buttons(record, buttons)`, and add fields with `_mobile_extra_fields`.

```python
class MobileSaleService(models.AbstractModel):
    _inherit = 'mobile.sale.service'

    @api.model
    def _mobile_domain(self, scope, params):
        if scope == 'to_approve':
            return [('state', '=', 'x_pending_discount_approval')]
        return super()._mobile_domain(scope, params)
```

## Contributing

Issues and pull requests are welcome. Open pull requests against the branch of the Odoo version you are fixing (this one is `18.0`) and
keep the change inside the `mobile_sale/` folder.

These repositories are published from MobileDoo's development repository, which remains the source of truth. A merged pull request is
taken back there, and the branches of the other Odoo versions are updated by the maintainers, so a fix is usually welcome even if you can
only test it on one version. `README.md` and `LICENSE` are generated at each release; changes to them are not carried back.

## License

LGPL-3: see [LICENSE](LICENSE).
