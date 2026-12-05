from datetime import time
from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from academics.management.commands.seed_example import (
    LARGE_EXAMPLE_TERM_NAME, SHOWCASE_COURSE_CODE, SHOWCASE_EXTRA_SEATS, SHOWCASE_SECTION_CODE,
)
from academics.models import AcademicTerm, Course, CourseRequest, Enrollment, MeetingTime, Section

from .models import OptimizationRun, ResultApplication
from .services.results import save_result
from .services.solver import solve_term


class ApplyResultTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('prepare_showcase', stdout=StringIO())
        cls.term = AcademicTerm.objects.get(name=LARGE_EXAMPLE_TERM_NAME)
        cls.showcase_run = OptimizationRun.objects.get(term=cls.term, scenario_type='seats')
        cls.section = Section.objects.get(term=cls.term, course__code=SHOWCASE_COURSE_CODE, code=SHOWCASE_SECTION_CODE)

    def setUp(self):
        self.manager = get_user_model().objects.create_user(username='manager', password='x-strong-Pass-1')
        call_command('grant_tawazon_manager', 'manager', stdout=StringIO())
        self.client.force_login(self.manager)

    def test_apply_then_undo_restores_everything(self):
        capacity = self.section.capacity
        before = Enrollment.objects.filter(request__term=self.term).count()
        response = self.client.post(reverse('optimizer:apply', args=[self.showcase_run.pk]))
        self.assertRedirects(response, f"{reverse('optimizer:home')}?run={self.showcase_run.pk}")
        self.section.refresh_from_db()
        self.assertEqual(self.section.capacity, capacity + SHOWCASE_EXTRA_SEATS)
        application = ResultApplication.objects.get(run=self.showcase_run)
        self.assertEqual(Enrollment.objects.filter(request__term=self.term).count(), before + len(application.enrollment_request_ids))
        self.assertEqual(application.applied_by, self.manager)
        # Sections never go over capacity after applying.
        for section in Section.objects.filter(term=self.term):
            self.assertLessEqual(section.enrollments.count(), section.capacity)

        page = self.client.get(reverse('optimizer:home'), {'run': self.showcase_run.pk})
        self.assertContains(page, 'طُبّقت هذه النتيجة')
        self.assertNotContains(page, 'تغيّرت بيانات الفصل')
        self.client.post(reverse('optimizer:apply', args=[self.showcase_run.pk]))
        self.assertEqual(ResultApplication.objects.count(), 1)

        self.client.post(reverse('optimizer:undo', args=[application.pk]))
        self.section.refresh_from_db()
        self.assertEqual(self.section.capacity, capacity)
        self.assertEqual(Enrollment.objects.filter(request__term=self.term).count(), before)
        application.refresh_from_db()
        self.assertIsNotNone(application.reverted_at)
        # After undo the data matches the result again, so it can be applied again.
        self.client.post(reverse('optimizer:apply', args=[self.showcase_run.pk]))
        self.assertEqual(ResultApplication.objects.filter(reverted_at__isnull=True).count(), 1)

    def test_changed_data_blocks_apply(self):
        course = Course.objects.get(code='CS221')
        course.title = 'هياكل بيانات معدلة'
        course.save()
        self.client.post(reverse('optimizer:apply', args=[self.showcase_run.pk]))
        self.assertFalse(ResultApplication.objects.exists())

    def test_new_section_scenario_creates_and_removes_section(self):
        course = Course.objects.get(code='AI351')
        baseline = solve_term(self.term)
        new_section = {'course_id': course.pk, 'capacity': 20, 'meetings': [
            {'weekday': 4, 'start_time': time(13), 'end_time': time(14, 15)},
        ]}
        result = solve_term(self.term, new_section=new_section, protected_request_ids={a.request_id for a in baseline.assignments})
        run = save_result(
            self.term, result, baseline_result=baseline, scenario_type=OptimizationRun.Scenario.NEW_SECTION,
            new_section=new_section, scenario_settings={
                'course': course.title, 'course_id': course.pk, 'capacity': 20, 'weekday': 4,
                'start_time': '13:00', 'end_time': '14:15',
            },
        )
        self.client.post(reverse('optimizer:apply', args=[run.pk]))
        created = Section.objects.get(term=self.term, course=course, code='N1')
        self.assertEqual(created.meeting_times.get().weekday, MeetingTime.Weekday.THURSDAY)
        self.assertTrue(created.enrollments.exists())
        application = ResultApplication.objects.get(run=run)
        self.client.post(reverse('optimizer:undo', args=[application.pk]))
        self.assertFalse(Section.objects.filter(pk=created.pk).exists())

    def test_apply_needs_permission_and_post(self):
        self.assertEqual(self.client.get(reverse('optimizer:apply', args=[self.showcase_run.pk])).status_code, 405)
        staff = get_user_model().objects.create_user(username='viewer', password='x', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.post(reverse('optimizer:apply', args=[self.showcase_run.pk])).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(reverse('optimizer:apply', args=[self.showcase_run.pk])).status_code, 403)
        self.assertFalse(ResultApplication.objects.exists())

    def test_report_page(self):
        response = self.client.get(reverse('optimizer:report', args=[self.showcase_run.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'تقرير توزيع المقاعد')
        self.assertContains(response, 'متوقع تخرجهم دون مقعد')
        total = sum(row['requests'] for row in response.context['courses'])
        self.assertEqual(total, CourseRequest.objects.filter(term=self.term).count())
        self.client.logout()
        self.assertEqual(self.client.get(reverse('optimizer:report', args=[self.showcase_run.pk])).status_code, 302)
