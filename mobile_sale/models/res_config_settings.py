from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    mobile_sale_routing_url = fields.Char(
        string='Routing service for the day plan', config_parameter='mobile_sale.routing_url',
        help='An OSRM-compatible routing service (your own, or https://router.project-osrm.org for a test): the day '
             'plan of salespeople is ordered by driving time on real roads. Customer locations are sent to it. Empty: '
             'by straight-line distance, nothing leaves Odoo.')
