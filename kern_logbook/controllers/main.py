from odoo.http import Controller, request, route
from odoo.http.stream import content_disposition
from odoo.tools.osutil import clean_filename


class KernLogbookController(Controller):

    @route('/kern_logbook/<int:logbook_id>/xlsx', type='http', auth='user', readonly=True)
    def export_xlsx(self, logbook_id, **kwargs):
        logbook = request.env['kern.logbook'].search([('id', '=', logbook_id)])
        if not logbook:
            raise request.not_found()
        filename = clean_filename(f'{logbook.name} - {logbook.user_id.name}.xlsx')
        return request.make_response(logbook._get_xlsx(), headers=[
            ('Content-Type', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('Content-Disposition', content_disposition(filename)),
        ])
