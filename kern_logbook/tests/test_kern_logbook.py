import io
import zipfile

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, HttpCase, tagged

from .common import KernLogbookCommon


@tagged('post_install', '-at_install')
class TestKernLogbook(KernLogbookCommon):

    def test_year(self):
        company = self.env.company
        date = fields.Date.to_date
        self.assertEqual(company._kern_logbook_year(date('2024-02-29')), (date('2023-03-01'), date('2024-02-29')))
        self.assertEqual(company._kern_logbook_year(date('2024-03-01')), (date('2024-03-01'), date('2025-02-28')))
        company.kern_logbook_first_month = '1'
        self.assertEqual(company._kern_logbook_year(date('2024-02-29')), (date('2024-01-01'), date('2024-12-31')))

    def test_trip_opens_the_logbook_of_its_year(self):
        first, second = self._trip('2025-02-28', distance=10), self._trip('2025-03-01', distance=10)
        self.assertEqual(first.logbook_id.name, 'Test Car 2024/25')
        self.assertEqual(second.logbook_id.name, 'Test Car 2025/26')
        self.assertEqual(self._trip('2024-03-01', distance=5).logbook_id, first.logbook_id)
        second.date = '2025-02-27'
        self.assertEqual(second.logbook_id, first.logbook_id)

    def test_kilometres(self):
        trip = self._trip(odometer_start=1000, odometer_end=1080)
        self.assertEqual(trip.distance, 80)
        self._trip('2024-06-11', odometer_start=1080, odometer_end=1100, trip_type='private')
        logbook = trip.logbook_id
        logbook.write({'odometer_open': 900, 'odometer_close': 1300})
        self.assertEqual((logbook.total_km, logbook.business_km, logbook.private_km), (400, 80, 320))
        self.assertEqual(logbook.business_share, 0.2)
        self.assertFalse(logbook.issue_count)
        with self.assertRaises(ValidationError):
            trip.odometer_end = 990

    def test_issues(self):
        trip = self._trip(reason=' ')
        self.assertIn('no kilometres', trip.issue)
        self.assertIn('no reason', trip.issue)
        good = self._trip('2024-06-12', odometer_start=100, odometer_end=150)
        self.assertFalse(good.issue)
        overlap = self._trip('2024-06-13', odometer_start=140, odometer_end=190)
        self.assertIn('odometer', overlap.issue)
        self.assertIn('odometer', good.issue)
        Trip = self.env['kern.logbook.trip'].with_user(self.driver)
        self.assertEqual(Trip.search([('issue', '!=', False)]), trip | good | overlap)
        overlap.write({'odometer_start': 150, 'odometer_end': 200})
        self.assertEqual(Trip.search([('issue', '!=', False)]), trip)
        self.assertEqual(Trip.search([('issue', '=', False)]), good | overlap)

    def test_order_of_odometer_and_date(self):
        self._trip('2024-06-12', odometer_start=100, odometer_end=150)
        self.assertIn('odometer', self._trip('2024-06-10', odometer_start=150, odometer_end=200).issue)

    def test_close(self):
        trip = self._trip(odometer_start=1000, odometer_end=1080, reason=False)
        logbook = trip.logbook_id
        with self.assertRaises(UserError):
            logbook.action_close()  # no closing reading
        logbook.write({'odometer_open': 1000, 'odometer_close': 1200})
        with self.assertRaises(UserError):
            logbook.action_close()  # no reason on the trip
        trip.reason = 'Meeting'
        logbook.action_close()
        for change in (lambda: trip.write({'reason': 'Other'}), trip.unlink, logbook.unlink,
                       lambda: logbook.write({'odometer_close': 1300}), lambda: self._trip(distance=5),
                       lambda: self._trip('2025-06-01', distance=5).write({'date': '2024-06-01'})):
            with self.assertRaises(UserError), self.cr.savepoint():
                change()
        logbook.action_reopen()
        trip.reason = 'Other'
        with self.assertRaises(UserError):
            logbook.unlink()  # it still has a trip

    def test_business_over_total(self):
        logbook = self._trip(distance=500).logbook_id
        logbook.write({'odometer_open': 100, 'odometer_close': 200})
        self.assertEqual(logbook.issue_count, 1)
        self.assertEqual(logbook.business_share, 1)

    def test_trip_outside_the_readings(self):
        logbook = self._trip(odometer_start=100, odometer_end=150).logbook_id
        logbook.write({'odometer_open': 100, 'odometer_close': 150})
        self.assertFalse(logbook.issue_count)
        logbook.odometer_close = 149
        self.assertIn('above the closing', logbook.issue_text)
        logbook.write({'odometer_open': 120, 'odometer_close': 180})
        self.assertIn('below the opening', logbook.issue_text)

    def test_estimate_full_year(self):
        logbook = self._trip(distance=8000).logbook_id
        logbook.write({'odometer_open': 10000, 'odometer_close': 30000, 'allowance': 60000})
        self.assertEqual(logbook.rate_id, self.rate)
        self.assertAlmostEqual(logbook.reimbursement, 39600)
        # 98689 / 20000 km + 1.612 + 0.678 = R7.22445 for each of 8000 km
        self.assertAlmostEqual(logbook.deemed_amount, 57795.60, 2)
        self.assertAlmostEqual(logbook.deduction, 57795.60, 2)
        logbook.allowance = 50000
        self.assertAlmostEqual(logbook.deduction, 50000)
        logbook.allowance = 0
        self.assertEqual(logbook.deduction, 0)

    def test_estimate_part_of_year_and_costs(self):
        self.vehicle.pays_maintenance = False
        logbook = self._trip(distance=2000).logbook_id
        logbook.write({'date_to': '2024-08-31', 'odometer_open': 1000, 'odometer_close': 6000, 'allowance': 90000})
        # (98689 * 184 / 365 days) / 5000 km + 1.612
        self.assertAlmostEqual(logbook.deemed_amount, (98689 * 184 / 365 / 5000 + 1.612) * 2000, 2)
        Cost = self.env['kern.logbook.cost'].with_user(self.driver)
        Cost.create([
            {'date': '2024-06-10', 'vehicle_id': self.vehicle.id, 'kind': kind, 'amount': amount}
            for kind, amount in (('fuel', 100000), ('insurance', 20000), ('toll', 300))])
        self.assertEqual((logbook.cost_total, logbook.toll_total), (120000, 300))
        self.assertAlmostEqual(logbook.actual_amount, 48000)
        self.assertAlmostEqual(logbook.deduction, 48000)

    def test_rate_table(self):
        lines = self.rate.line_ids
        self.assertEqual(self.rate._get_line(230000), lines[0])
        self.assertEqual(self.rate._get_line(230001), lines[1])
        self.assertEqual(self.rate._get_line(2000000), lines[2])
        with self.assertRaises(ValidationError):
            self.rate.copy({'date_from': '2025-01-01', 'date_to': '2025-12-31'})

    def test_no_rates(self):
        logbook = self._trip('2020-06-10', distance=100).logbook_id
        logbook.write({'odometer_open': 100, 'odometer_close': 500, 'allowance': 100})
        self.assertFalse(logbook.rate_id)
        self.assertEqual((logbook.deemed_amount, logbook.reimbursement), (0, 0))

    def test_short_logbook_leaves_room(self):
        logbook = self.env['kern.logbook'].create({
            'vehicle_id': self.vehicle.id, 'user_id': self.driver.id, 'date_from': '2024-06-01', 'date_to': '2024-06-10'})
        self.assertEqual(self._trip('2024-06-10', distance=1).logbook_id, logbook)
        after = self._trip('2024-07-01', distance=1).logbook_id
        self.assertEqual(str(after.date_from), '2024-06-11')
        self.assertEqual(str(after.date_to), '2025-02-28')
        before = self._trip('2024-04-01', distance=1).logbook_id
        self.assertEqual((str(before.date_from), str(before.date_to)), ('2024-03-01', '2024-05-31'))
        with self.assertRaises(ValidationError):
            logbook.date_to = '2024-06-20'

    def test_shortening_moves_trips(self):
        early, late = self._trip('2024-04-01', distance=1), self._trip('2024-09-01', distance=2)
        logbook = early.logbook_id
        self.assertEqual(late.logbook_id, logbook)
        logbook.date_to = '2024-08-31'
        self.assertEqual(early.logbook_id, logbook)
        self.assertEqual(str(late.logbook_id.date_from), '2024-09-01')
        self.assertEqual(logbook.business_km, 1)

    def test_start_and_finish(self):
        self._trip(odometer_start=100, odometer_end=150)
        # the defaults of the trip must not reach the logbook, which has a state too
        context = {'default_state': 'driving', 'default_date': '2023-06-01', 'default_vehicle_id': self.vehicle.id}
        with Form(self.env['kern.logbook.trip'].with_user(self.driver).with_context(**context)) as form:
            self.assertEqual(form.odometer_start, 150)
            form.origin = 'Office'
        trip = form.record
        self.assertEqual(trip.state, 'driving')
        self.assertEqual(trip.logbook_id.state, 'open')
        self.assertIn('not finished', trip.issue)
        with self.assertRaises(UserError):
            trip.action_finish()
        trip.write({'odometer_end': 170, 'destination': 'Customer', 'reason': 'Visit'})
        trip.action_finish()
        self.assertEqual((trip.state, trip.distance), ('done', 20))

    def test_routes(self):
        trip = self._trip(distance=12)
        trip.action_save_route()
        self.assertEqual(trip.route_id.distance, 12)
        action = trip.route_id.action_log_trip()
        with Form(self.env['kern.logbook.trip'].with_user(self.driver).with_context(**action['context'])) as form:
            self.assertEqual((form.origin, form.destination, form.reason, form.distance),
                             ('Office', 'Customer', 'Meeting', 12))
            form.round_trip = True
            self.assertEqual(form.distance, 24)
        with Form(self.env['kern.logbook.trip'].with_user(self.driver)) as form:
            form.route_id = trip.route_id
            self.assertEqual((form.origin, form.reason, form.distance), ('Office', 'Meeting', 12))

    def test_return_and_again(self):
        trip = self._trip(odometer_start=100, odometer_end=112)
        for action, places in ((trip.action_log_return(), ('Customer', 'Office')),
                               (trip.action_log_again(), ('Office', 'Customer'))):
            with Form(self.env['kern.logbook.trip'].with_user(self.driver).with_context(**action['context'])) as form:
                self.assertEqual((form.origin, form.destination, form.distance), (*places, 12))
        self.assertEqual(trip.action_log_return()['context']['default_odometer_start'], 112)

    def test_year_end(self):
        logbook = self._trip('2025-02-10', distance=10).logbook_id
        logbook.odometer_open = 500
        with freeze_time('2025-03-01 08:00:00'):
            for _run in range(2):
                self.env['kern.logbook']._cron_year_reminders()
        following = self.env['kern.logbook'].search([('vehicle_id', '=', self.vehicle.id)]) - logbook
        self.assertEqual(str(following.date_from), '2025-03-01')
        self.assertEqual((len(logbook.activity_ids), len(following.activity_ids)), (1, 1))
        self.assertEqual(logbook.activity_ids.user_id, self.driver)
        logbook.odometer_close = 900
        self.assertEqual(following.odometer_open, 900)
        self.assertFalse((logbook | following).activity_ids)

    def test_rows(self):
        partner = self.env['res.partner'].create({'name': 'Acme'})
        second = self._trip('2024-06-12', distance=7, partner_id=partner.id, round_trip=True)
        self._trip('2024-06-10', distance=5)
        self._trip('2024-06-10', distance=100, trip_type='private')
        self.env['kern.logbook.cost'].with_user(self.driver).create([
            {'date': day, 'vehicle_id': self.vehicle.id, 'kind': kind, 'amount': amount}
            for day, kind, amount in (('2024-06-10', 'fuel', 500), ('2024-06-11', 'repair', 900),
                                      ('2024-06-12', 'toll', 50))])
        rows = second.logbook_id._get_rows()
        self.assertEqual([(str(row['date']), row['km'], row['fuel'], row['repair']) for row in rows],
                         [('2024-06-10', 5, 500, 0), ('2024-06-11', 0, 0, 900), ('2024-06-12', 7, 0, 0)])
        self.assertEqual((rows[2]['to'], rows[2]['reason']), ('Customer and back', 'Acme: Meeting'))

    def test_pages(self):
        split = self.env['kern.logbook.trip']._split_pages
        self.assertEqual(split([]), [[]])
        rows = [{'id': i, 'from': 'A', 'to': 'B', 'reason': 'C ' * (i % 90)} for i in range(200)]
        pages = split(rows)
        self.assertEqual([row for page in pages for row in page], rows)
        self.assertTrue(all(pages))
        self.assertGreater(len(pages), 5)

    def test_xlsx_and_report(self):
        logbook = self._trip(distance=5, reason='=1+1').logbook_id
        with zipfile.ZipFile(io.BytesIO(logbook._get_xlsx())) as archive:
            sheet = archive.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('=1+1', archive.read('xl/sharedStrings.xml').decode())
        self.assertNotIn('<f>', sheet)
        html = self.env['ir.actions.report']._render_qweb_html('kern_logbook.report_logbook', logbook.ids)[0].decode()
        self.assertIn('Travel Logbook', html)
        self.assertIn('Office', html)
        html = self.env['ir.actions.report']._render_qweb_html(
            'kern_logbook.report_trips', logbook.trip_ids.ids)[0].decode()
        self.assertIn('Trip Log', html)
        self.assertIn('Customer', html)


@tagged('post_install', '-at_install')
class TestKernLogbookExport(KernLogbookCommon, HttpCase):

    def test_download(self):
        logbook = self._trip(distance=5).logbook_id
        self.authenticate('kl_driver', 'kl_driver')
        response = self.url_open(f'/kern_logbook/{logbook.id}/xlsx')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content[:2], b'PK')
        self.authenticate('kl_other', 'kl_other')
        self.assertEqual(self.url_open(f'/kern_logbook/{logbook.id}/xlsx').status_code, 404)
