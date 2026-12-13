from odoo import api, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def write(self, vals):
        if 'state' not in vals:
            return super().write(vals)
        before = {order.id: order.state for order in self}
        result = super().write(vals)
        service = self.env['mobile.sale.service']
        for order in self:
            if before.get(order.id) != order.state:
                service._mobile_on_state_change(order, before.get(order.id), order.state)
        return result


class MobileRecordViewer(models.AbstractModel):
    _inherit = 'mobile.record.viewer'

    @api.model
    def _mobile_shared(self, record):
        """A draft quotation sent from the phone is "Quotation Sent", as when it is e-mailed from the web."""
        super()._mobile_shared(record)
        if record._name == 'sale.order' and record.state == 'draft':
            record.action_quotation_sent()
