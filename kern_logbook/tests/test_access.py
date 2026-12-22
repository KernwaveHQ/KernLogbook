from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged

from .common import KernLogbookCommon


@tagged('post_install', '-at_install')
class TestKernLogbookAccess(KernLogbookCommon):

    def test_own_records_only(self):
        trip = self._trip(distance=10)
        with self.assertRaises(AccessError):
            trip.with_user(self.other).read(['reason'])
        with self.assertRaises(AccessError):
            trip.logbook_id.with_user(self.other).read(['name'])
        with self.assertRaises(AccessError):
            self.vehicle.with_user(self.other).read(['name'])
        self.assertEqual(trip.with_user(self.manager).reason, 'Meeting')
        with self.assertRaises(AccessError):
            self._trip(user=self.other, distance=1)

    def test_shared_vehicle(self):
        self._trip(odometer_start=100, odometer_end=150)
        with self.assertRaises(ValidationError):
            self._trip(user_id=self.other.id, user=self.manager, distance=1)
        self.vehicle.driver_ids = self.other
        trip = self._trip(user=self.other, user_id=self.other.id, odometer_start=140, odometer_end=160)
        self.assertEqual(trip.logbook_id.user_id, self.other)
        self.assertIn('odometer', trip.issue)
        vehicle = self.vehicle.with_user(self.other)
        self.assertEqual((vehicle.odometer, vehicle.trip_count), (160, 1))
        with self.assertRaises(AccessError):
            vehicle.name = 'Mine now'

    def test_rates_are_read_only(self):
        with self.assertRaises(AccessError):
            self.rate.with_user(self.driver).km_rate = 9
        self.rate.with_user(self.manager).km_rate = 5

    def test_no_group(self):
        user = new_test_user(self.env, 'kl_nobody', 'base.group_user')
        with self.assertRaises(AccessError):
            self.env['kern.logbook.trip'].with_user(user).search([])

    def test_companies(self):
        trip = self._trip(distance=10)
        company = self.env['res.company'].create({'name': 'Second'})
        self.manager.company_ids += company
        trips = self.env['kern.logbook.trip'].with_user(self.manager)
        self.assertIn(trip, trips.search([]))
        self.assertNotIn(trip, trips.with_context(allowed_company_ids=company.ids).search([]))
