"""A customer as a salesperson needs them at their door: what they owe, what is overdue, the credit limit, the last
orders, the last visit; and the visit itself (a check-in with the place), kept as a note on the customer.

Totals only: what the customer owes and what is overdue are read from all their open invoices of the user's
companies, as Odoo itself does for the credit warning of a quotation (a salesperson may read only the invoices they
made). No invoice is listed.
"""
import logging
import math
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from markupsafe import Markup, escape

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount

LAST_ORDERS = 3
VISIT_SUBTYPE = 'mobile_sale.mt_visit'
VISIT_ACTIVITY = 'mobile_sale.mail_activity_type_visit'
# Records an activity of the plan may be on: its customer is the stop.
PLAN_MODELS = ('res.partner', 'crm.lead', 'sale.order')
PLAN_MAX = 200
# The routing service: 100 places at most per request (OSRM's default), 4 s at most.
ROUTING_MAX = 100
ROUTING_TIMEOUT = 4
# Kept on the phone for orders without a network: sent in pages of this many records.
CATALOG_PAGE = 500

_logger = logging.getLogger(__name__)


def _best_order(cost, start=None):
    """Indexes of the points in the order of a short road: nearest next from `start` (or from the first point), then
    2-opt (reverse a stretch when it makes the road shorter) while it improves. Good enough for a day of visits."""
    count = len(cost)
    if count <= 2:
        return list(range(count))
    first = start if start is not None else 0
    order, left = [first], set(range(count)) - {first}
    while left:
        nearest = min(left, key=lambda j: cost[order[-1]][j])
        order.append(nearest)
        left.remove(nearest)

    def length(path):
        return sum(cost[path[i]][path[i + 1]] for i in range(len(path) - 1))

    improved, rounds = True, 0
    while improved and rounds < 50:
        improved, rounds = False, rounds + 1
        for i in range(1, count - 1):  # the start stays first
            for k in range(i + 1, count):
                candidate = order[:i] + order[i:k + 1][::-1] + order[k + 1:]
                if length(candidate) < length(order) - 1e-9:
                    order, improved = candidate, True
    return order


def _km(a, b):
    """Distance in km between two (latitude, longitude) points."""
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


class MobileSaleCustomer(models.AbstractModel):
    _name = 'mobile.sale.customer'
    _description = 'Mobile Sale Customer Card'

    @api.model
    def _receivable(self, partner):
        """{due, overdue, overdue_count, oldest_due, limit, currency}: totals of the customer's open invoices in the
        user's companies (sudo, as Odoo's credit warning: the caller checked the user may use Sales)."""
        invoices = self.env['account.move'].sudo().search([
            ('partner_id', 'child_of', partner.commercial_partner_id.id),
            ('company_id', 'in', self.env.companies.ids),
            ('move_type', 'in', ('out_invoice', 'out_refund')),
            ('state', '=', 'posted'), ('payment_state', 'in', ('not_paid', 'partial')),
        ])
        today = fields.Date.context_today(self)
        # `amount_residual_signed` is in the company currency, negative for a credit note: their sum is what is owed.
        overdue = invoices.filtered(lambda m: m.move_type == 'out_invoice' and m.invoice_date_due
                                    and m.invoice_date_due < today)
        commercial = partner.commercial_partner_id.sudo()  # the limit is a setting of the customer, shown as on the web
        uses_limit = getattr(commercial, 'use_partner_credit_limit', True)
        currency = self.env.company.currency_id
        return {
            'due': sum(invoices.mapped('amount_residual_signed')),
            'overdue': sum(overdue.mapped('amount_residual_signed')),
            'overdue_count': len(overdue),
            'oldest_due': fields.Date.to_string(min(overdue.mapped('invoice_date_due'))) if overdue else False,
            'limit': (commercial.credit_limit or 0) if uses_limit else 0,
            'currency': {'symbol': currency.symbol, 'position': currency.position},
        }

    @api.model
    def _last_visit(self, partner):
        subtype = self.env.ref(VISIT_SUBTYPE, raise_if_not_found=False)
        if not subtype:
            return False
        message = self.env['mail.message'].search([
            ('model', '=', 'res.partner'), ('res_id', '=', partner.id), ('subtype_id', '=', subtype.id),
        ], limit=1, order='id desc')
        return {'date': fields.Datetime.to_string(message.date), 'by': message.author_id.name or ''} if message else False

    @api.model
    def _mobile_card(self, partner):
        orders = self.env['sale.order'].search([('partner_id', 'child_of', partner.commercial_partner_id.id)],
                                               limit=LAST_ORDERS, order='date_order desc, id desc')
        return {
            'id': partner.id,
            'name': partner.display_name,
            'phone': partner.phone or (partner.mobile if 'mobile' in partner._fields else False) or False,
            'address': ', '.join(line.strip() for line in partner._display_address().splitlines()[1:]
                                 if line.strip()) or False,
            'receivable': self._receivable(partner),
            'orders': [{
                'id': order.id, 'name': order.name, 'state': order.state,
                'date': fields.Datetime.to_string(order.date_order),
                'amount': format_amount(self.env, order.amount_total, order.currency_id or self.env.company.currency_id),
            } for order in orders],
            'last_visit': self._last_visit(partner),
            # The names of the order states in the reader's language (the badges of the orders).
            'state_selection': [list(item) for item in
                                self.env['sale.order']._fields['state']._description_selection(self.env)],
        }

    @api.model
    def _mobile_visit(self, partner, latitude=None, longitude=None, note=None):
        """A note on the customer: who came, when (the note's date), where (a map link) and what they wrote. Odoo's
        own chatter: the manager sees the visits of the team on the customer, as any note."""
        parts = [escape(_('Visit at the customer'))]
        if latitude is not None and longitude is not None:
            url = f'https://maps.google.com/?q={latitude:.6f},{longitude:.6f}'
            parts.append(Markup('<a href="%s" target="_blank">%s</a>') % (url, f'{latitude:.5f}, {longitude:.5f}'))
        text = (note or '').strip()
        if text:
            parts.append(escape(text))
        body = Markup('<p>%s</p>') % Markup('<br/>').join(parts)
        partner.message_post(body=body, message_type='comment', subtype_xmlid=VISIT_SUBTYPE)
        self._done_visit_activities(partner, text)
        self._learn_place(partner, latitude, longitude)
        return {'last_visit': self._last_visit(partner)}

    # ------------------------------------------------------------------
    # Today's plan: the customers to see today, in the order of the road
    # ------------------------------------------------------------------

    @api.model
    def _today_bounds(self):
        """Today in the user's time zone: (date, start, end), start / end in UTC (naive, as Odoo stores them)."""
        try:
            tz = ZoneInfo(self.env.user.tz) if self.env.user.tz else timezone.utc
        except Exception:  # an unknown zone name
            tz = timezone.utc
        local = datetime.now(tz)
        start = datetime.combine(local.date(), time.min, tz).astimezone(timezone.utc).replace(tzinfo=None)
        return local.date(), start, start + timedelta(days=1)

    @api.model
    def _plan_partner(self, record):
        """The customer behind an activity's record: the contact itself, or the partner of an opportunity / order.
        Never a colleague (a meeting with them is not a visit)."""
        partner = record if record._name == 'res.partner' else getattr(record, 'partner_id', None)
        if not partner or not partner.exists() or partner.user_ids.filtered(lambda u: not u.share):
            return None
        return partner

    @api.model
    def _coordinates(self, partner):
        lat = partner.partner_latitude if 'partner_latitude' in partner._fields else 0
        lng = partner.partner_longitude if 'partner_longitude' in partner._fields else 0
        return (lat, lng) if lat or lng else None

    @api.model
    def _mobile_day_plan(self, latitude=None, longitude=None):
        """The customers to see today: the user's activities due today or late on a customer, an opportunity or a
        quotation, and today's meetings of their calendar with a customer. One stop per customer, in the order of
        the road (see `_route`), the ones already visited today at the end."""
        today, start, end = self._today_bounds()
        stops = {}

        def stop(partner):
            if partner.id not in stops:
                stops[partner.id] = {'partner': partner, 'reasons': [], 'activity_ids': [], 'time': False}
            return stops[partner.id]

        activities = self.env['mail.activity'].search([
            ('user_id', '=', self.env.uid), ('date_deadline', '<=', today), ('res_model', 'in', list(PLAN_MODELS)),
        ], order='date_deadline, id', limit=PLAN_MAX)
        for activity in activities:
            if activity.res_model not in self.env:
                continue
            record = self.env[activity.res_model].browse(activity.res_id).exists()
            partner = self._plan_partner(record) if record else None
            if not partner:
                continue
            entry = stop(partner)
            entry['activity_ids'].append(activity.id)
            what = activity.summary or activity.activity_type_id.name or ''
            if record._name != 'res.partner':
                what = f'{what} · {record.display_name}' if what else record.display_name
            entry['reasons'].append({'kind': 'activity', 'text': what, 'time': False,
                                     'late': activity.date_deadline < today})
        if 'calendar.event' in self.env:
            me = self.env.user.partner_id
            events = self.env['calendar.event'].search([
                ('partner_ids', 'in', me.id), ('start', '<', end), ('stop', '>=', start),
            ], order='start', limit=PLAN_MAX)
            for event in events:
                when = False if event.allday else fields.Datetime.to_string(event.start)
                for partner in event.partner_ids - me:
                    if not self._plan_partner(partner):
                        continue
                    entry = stop(partner)
                    entry['reasons'].append({'kind': 'event', 'text': event.name or '', 'time': when, 'late': False})
                    if when and (not entry['time'] or when < entry['time']):
                        entry['time'] = when

        # Customers visited today stay on the plan, at the end, even once their Visit activity is done.
        visited = self._visited_since(start)
        for partner in self.env['res.partner'].browse(list(visited)).exists():
            stop(partner)
        here = (latitude, longitude) if latitude is not None and longitude is not None else None
        result = []
        for entry in stops.values():
            partner = entry['partner']
            point = self._coordinates(partner)
            result.append({
                'partner_id': partner.id,
                'name': partner.display_name,
                'address': ', '.join(line.strip() for line in partner._display_address().splitlines()[1:]
                                     if line.strip()) or False,
                'phone': partner.phone or (partner.mobile if 'mobile' in partner._fields else False) or False,
                'latitude': point[0] if point else False,
                'longitude': point[1] if point else False,
                'reasons': entry['reasons'],
                'time': entry['time'],
                'visited': visited.get(partner.id, False),
                'activity_ids': entry['activity_ids'],
                'distance_km': round(_km(here, point), 1) if here and point else False,
                'drive_minutes': False,
            })
        return {'date': fields.Date.to_string(today), 'stops': self._route(result, here)}

    @api.model
    def _route(self, stops, here):
        """Meetings first, by their time. Then the road through the stops with a place, from where the user is: by
        driving time when a routing service is set (Settings > Mobile), else by distance; nearest next, then 2-opt
        (no crossing legs). Then the stops without a place (late ones first). Visited ones last."""
        todo = [s for s in stops if not s['visited']]
        done = sorted((s for s in stops if s['visited']), key=lambda s: s['visited'])
        timed = sorted((s for s in todo if s['time']), key=lambda s: s['time'])
        free = [s for s in todo if not s['time']]
        placed = [s for s in free if s['latitude'] or s['longitude']]
        unplaced = sorted((s for s in free if not (s['latitude'] or s['longitude'])),
                          key=lambda s: (not any(r['late'] for r in s['reasons']), s['name'] or ''))
        if placed:
            points = ([here] if here else []) + [(s['latitude'], s['longitude']) for s in placed]
            cost, by_road = self._road_costs(points)
            if by_road:
                minutes = cost[0][1:] if here else None
                for index, stop in enumerate(placed):
                    stop['drive_minutes'] = round(minutes[index] / 60) if minutes and minutes[index] is not None \
                        else False
            order = _best_order(cost, start=0 if here else None)
            offset = 1 if here else 0
            placed = [placed[i - offset] for i in order if i >= offset]
        return timed + placed + unplaced + done

    @api.model
    def _road_costs(self, points):
        """([[seconds or km between point i and j]], by_road). The driving times of an OSRM-compatible service
        (`mobile_sale.routing_url`, e.g. a company's own OSRM or https://router.project-osrm.org); straight-line
        distances when none is set or it does not answer: the plan never waits for it."""
        url = (self.env['ir.config_parameter'].sudo().get_param('mobile_sale.routing_url') or '').strip().rstrip('/')
        if url and 2 <= len(points) <= ROUTING_MAX:
            coordinates = ';'.join(f'{lng:.6f},{lat:.6f}' for lat, lng in points)
            try:
                response = requests.get(f'{url}/table/v1/driving/{coordinates}', params={'annotations': 'duration'},
                                        timeout=ROUTING_TIMEOUT)
                data = response.json()
                durations = data.get('durations') if data.get('code') == 'Ok' else None
                if durations and len(durations) == len(points):
                    big = max((d for row in durations for d in row if d is not None), default=0) * 10 + 1
                    return [[d if d is not None else big for d in row] for row in durations], True
            except Exception as error:  # down, slow, not OSRM: the straight line, as without a service
                _logger.info('Routing service %s did not answer (%s): straight-line distances used', url, error)
        return [[_km(a, b) for b in points] for a in points], False

    @api.model
    def _visited_since(self, start):
        """{partner id: time of the user's first visit to them since `start`}."""
        subtype = self.env.ref(VISIT_SUBTYPE, raise_if_not_found=False)
        if not subtype:
            return {}
        messages = self.env['mail.message'].search([
            ('model', '=', 'res.partner'), ('subtype_id', '=', subtype.id),
            ('author_id', '=', self.env.user.partner_id.id), ('date', '>=', start)], order='date, id', limit=PLAN_MAX)
        result = {}
        for message in messages:
            result.setdefault(message.res_id, fields.Datetime.to_string(message.date))
        return result

    @api.model
    def _mobile_plan_add(self, partner):
        """"Visit today" on a customer: an activity of the user due today, of the Visit kind, shown in Odoo's own
        activity views (the manager sees the plan of the team). Once per customer and day."""
        today = self._today_bounds()[0]
        existing = self.env['mail.activity'].search([
            ('res_model', '=', 'res.partner'), ('res_id', '=', partner.id), ('user_id', '=', self.env.uid),
            ('date_deadline', '<=', today)], limit=1)
        if not existing:
            visit_type = self.env.ref(VISIT_ACTIVITY, raise_if_not_found=False)
            values = {'summary': _('Visit'), 'date_deadline': today, 'user_id': self.env.uid}
            if visit_type:
                values['activity_type_id'] = visit_type.id
            partner.activity_schedule(**values)
        return self._mobile_day_plan()

    @api.model
    def _done_visit_activities(self, partner, note=None):
        """Checked in at the customer's: the user's Visit activities on them are done (the plan shows it)."""
        visit_type = self.env.ref(VISIT_ACTIVITY, raise_if_not_found=False)
        if not visit_type:
            return
        activities = self.env['mail.activity'].search([
            ('res_model', '=', 'res.partner'), ('res_id', '=', partner.id), ('user_id', '=', self.env.uid),
            ('activity_type_id', '=', visit_type.id), ('date_deadline', '<=', self._today_bounds()[0])])
        if activities:
            activities.action_feedback(feedback=note or False)

    @api.model
    def _learn_place(self, partner, latitude, longitude):
        """A customer without a place on the map gets the one of the first check-in at their door: the plan can
        then order the road. Only where Odoo has the fields (base_geolocalize); never moves a known place."""
        if latitude is None or longitude is None or 'partner_latitude' not in partner._fields:
            return
        if partner.partner_latitude or partner.partner_longitude:
            return
        # sudo: a salesperson may read a customer without being allowed to edit it; only the two coordinates.
        partner.sudo().write({'partner_latitude': latitude, 'partner_longitude': longitude})

    # ------------------------------------------------------------------
    # Orders without a network: the catalog kept on the phone, the order sent later
    # ------------------------------------------------------------------

    @api.model
    def _catalog_domain(self, kind):
        if kind == 'customers':
            return self.env['res.partner'], [('customer_rank', '>', 0), ('user_ids', '=', False)]
        return self.env['product.product'], [('sale_ok', '=', True)]

    @api.model
    def _mobile_catalog(self, kind='products', since=None, offset=0):
        """What the phone keeps to take an order where there is no network (API 1.27), one kind at a time, a page of
        CATALOG_PAGE: the customers and the products the user may sell, with the list price (an estimate: Odoo prices
        the order with the customer's pricelist when it arrives) and the stock when the warehouse app is installed.

        `since` (the `date` of the last sync): only what changed since, and on the first page `ids`, every record there
        is now, so the phone drops the others (archived, no longer sold). A product whose stock moved counts as changed.
        """
        if kind not in ('customers', 'products'):
            raise UserError(_('Unknown catalog.'))
        Model, domain = self._catalog_domain(kind)
        # The next `since`: a little before now, so that a change saved while this page is read is not missed
        # (sending a few records twice is harmless, the phone replaces them).
        now = fields.Datetime.now() - timedelta(minutes=2)
        changed = list(domain)
        if since:
            since = fields.Datetime.to_datetime(since)
            moved = []
            if kind == 'products':
                moved = self.env['mobile.form.spec']._name_search_extras_changed(Model, since)
            changed += ['|', ('write_date', '>=', since), ('id', 'in', moved)] if moved else [('write_date', '>=', since)]
        offset = max(0, int(offset or 0))
        records = Model.search(changed, order='id', offset=offset, limit=CATALOG_PAGE + 1)
        page, has_more = records[:CATALOG_PAGE], len(records) > CATALOG_PAGE
        currency = self.env.company.currency_id
        result = {
            'kind': kind,
            'date': fields.Datetime.to_string(now),
            'currency': {'symbol': currency.symbol, 'position': currency.position, 'digits': currency.decimal_places},
            'has_more': has_more,
        }
        if kind == 'customers':
            result['records'] = [{
                'id': partner.id,
                'name': partner.display_name,
                'address': ', '.join(line.strip() for line in partner._display_address().splitlines()[1:]
                                     if line.strip()) or False,
            } for partner in page]
        else:
            hints = self.env['mobile.form.spec']._name_search_extras(Model, page.ids)
            result['records'] = [{
                'id': product.id,
                'name': product.display_name,  # with the variant ("Chair (Red)") and the code
                'code': product.default_code or False,
                'price': product.lst_price,
                'uom': product.uom_id.name,
                'stock': hints.get(product.id, False),
            } for product in page]
        if not offset:
            result['ids'] = Model.search(domain, order='id').ids
        return result

    @api.model
    def _mobile_quick_order(self, partner, lines, note=None):
        """A quotation from the phone, taken offline or in a hurry: the customer, products and quantities. Odoo
        computes prices, taxes and the warehouse as for a quotation made on the web."""
        order_lines = []
        for line in lines:
            if not isinstance(line, dict):
                raise UserError(_('An order line is not valid.'))
            product = self.env['product.product'].browse(int(line.get('product_id') or 0)).exists()
            try:
                qty = float(line.get('qty') or 0)
            except (TypeError, ValueError):
                qty = 0
            if not product or not product.sale_ok:
                raise UserError(_('A product of this order cannot be sold any more.'))
            if qty <= 0:
                continue
            order_lines.append(Command.create({'product_id': product.id, 'product_uom_qty': qty}))
        if not order_lines:
            raise UserError(_('Add at least one product.'))
        values = {'partner_id': partner.id, 'user_id': self.env.uid, 'order_line': order_lines}
        text = (note or '').strip()
        if text:
            values['note'] = text
        order = self.env['sale.order'].create(values)
        return {
            'id': order.id,
            'name': order.name,
            'amount': format_amount(self.env, order.amount_total, order.currency_id or self.env.company.currency_id),
        }
