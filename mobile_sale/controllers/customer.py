from odoo import http
from odoo.http import request

from odoo.addons.mobile_connector.controllers.utils import MobileApiError, get_record, mobile_route, require_access


class MobileSaleCustomerController(http.Controller):

    def _customer(self, payload):
        require_access('sale', 'view')
        partner = get_record('res.partner', payload.get('id'))
        if not partner:
            raise MobileApiError('bad_request', 'id is required')
        return partner

    @mobile_route('/mobile/api/v1/sale/customer')
    def customer(self, payload):
        """What a salesperson needs at the customer's door (API 1.26): what they owe, what is overdue, the credit limit,
        the last orders, the last visit."""
        return request.env['mobile.sale.customer']._mobile_card(self._customer(payload))

    @mobile_route('/mobile/api/v1/sale/visit', idempotent=True)
    def visit(self, payload):
        """Check in at the customer's (API 1.26): a note on the customer with the time and the place."""
        partner = self._customer(payload)
        for key in ('latitude', 'longitude'):
            if payload.get(key) is not None and not isinstance(payload[key], (int, float)):
                raise MobileApiError('bad_request', f'{key} must be a number')
        return request.env['mobile.sale.customer']._mobile_visit(
            partner, payload.get('latitude'), payload.get('longitude'), payload.get('note'))

    @mobile_route('/mobile/api/v1/sale/plan')
    def plan(self, payload):
        """Today's plan (API 1.27): the customers to see today, in the order of the road from where the user is."""
        require_access('sale', 'view')
        latitude, longitude = payload.get('latitude'), payload.get('longitude')
        for value in (latitude, longitude):
            if value is not None and not isinstance(value, (int, float)):
                raise MobileApiError('bad_request', 'latitude and longitude must be numbers')
        return request.env['mobile.sale.customer']._mobile_day_plan(latitude, longitude)

    @mobile_route('/mobile/api/v1/sale/plan/add', idempotent=True)
    def plan_add(self, payload):
        """"Visit today" on a customer: an activity of the user due today."""
        return request.env['mobile.sale.customer']._mobile_plan_add(self._customer(payload))

    @mobile_route('/mobile/api/v1/sale/catalog')
    def catalog(self, payload):
        """Customers or products kept on the phone to take an order without a network (API 1.27), by pages, only what
        changed since the last sync."""
        require_access('sale', 'view')
        if payload.get('kind', 'products') not in ('products', 'customers'):
            raise MobileApiError('bad_request', 'kind is products or customers')
        offset = payload.get('offset') or 0
        if not isinstance(offset, int) or offset < 0:
            raise MobileApiError('bad_request', 'offset must be a positive integer')
        return request.env['mobile.sale.customer']._mobile_catalog(
            payload.get('kind') or 'products', payload.get('since'), offset)

    @mobile_route('/mobile/api/v1/sale/order/quick', idempotent=True)
    def quick_order(self, payload):
        """A quotation from products and quantities, sent when the phone is back online (same `client_id`)."""
        partner = self._customer({'id': payload.get('partner_id')})
        lines = payload.get('lines')
        if not isinstance(lines, list) or len(lines) > 100:
            raise MobileApiError('bad_request', 'lines must be a list of 100 lines at most')
        return request.env['mobile.sale.customer']._mobile_quick_order(partner, lines, payload.get('note'))
