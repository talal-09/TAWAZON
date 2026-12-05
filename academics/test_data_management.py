from io import StringIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .models import AcademicTerm, Course, CourseRequest, Enrollment, MeetingTime, Section, Student


def upload(text, name='data.csv', encoding='utf-8-sig'):
    return SimpleUploadedFile(name, text.encode(encoding), content_type='text/csv')


class ManagerMixin:
    def setUp(self):
        self.term = AcademicTerm.objects.create(name='الفصل الأول 1448')
        self.manager = get_user_model().objects.create_user(username='manager', password='x-strong-Pass-1')
        call_command('grant_tawazon_manager', 'manager', stdout=StringIO())
        self.client.force_login(self.manager)
        self.client.get(reverse('academics:home'), {'term': self.term.pk})


class ImportTests(ManagerMixin, TestCase):
    def post(self, kind, text, **kwargs):
        return self.client.post(reverse('academics:import'), {'kind': kind, 'file': upload(text, **kwargs)})

    def test_courses_import_with_prerequisites_and_update(self):
        response = self.post('courses', 'رمز المقرر,اسم المقرر,الساعات,المتطلبات السابقة\nCS100,مقدمة,3,\ncs200,هياكل,4,CS100\n')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Course.objects.get(code='CS200').credit_hours, 4)
        self.assertEqual(list(Course.objects.get(code='CS200').prerequisites.values_list('code', flat=True)), ['CS100'])
        self.post('courses', 'code,title,credit_hours\nCS100,مقدمة البرمجة,3\n')
        self.assertEqual(Course.objects.get(code='CS100').title, 'مقدمة البرمجة')
        self.assertEqual(Course.objects.count(), 2)

    def test_windows_arabic_encoding_is_accepted(self):
        response = self.post('courses', 'code,title\nCS100,مقدمة\n', encoding='cp1256')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Course.objects.get(code='CS100').title, 'مقدمة')

    def test_one_bad_row_saves_nothing_and_reports_line(self):
        response = self.post('courses', 'code,title,credit_hours\nCS100,مقدمة,3\nCS200,,3\nCS300,شيء,99\n')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Course.objects.exists())
        lines = [line for line, _ in response.context['result'].errors]
        self.assertEqual(lines, [3, 4])
        self.assertContains(response, 'لم يُحفظ شيء')

    def test_missing_required_column(self):
        response = self.post('students', 'full_name\nسارة\n')
        self.assertContains(response, 'الرقم الجامعي')
        self.assertFalse(Student.objects.exists())

    def test_sections_students_and_requests_flow(self):
        self.post('courses', 'code,title\nCS100,مقدمة\nCS200,هياكل\n')
        response = self.post('sections', 'course_code,section_code,capacity,meetings\nCS100,A,30,الأحد 08:00-09:15; الثلاثاء 08:00-09:15\n')
        self.assertEqual(response.status_code, 302)
        section = Section.objects.get(term=self.term, course__code='CS100', code='A')
        self.assertEqual(section.meeting_times.count(), 2)
        self.post('students', 'student_number,full_name,expected_to_graduate,max_credit_hours,completed_courses\n4401,سارة,نعم,15,CS100\n')
        student = Student.objects.get(student_number='4401')
        self.assertTrue(student.expected_to_graduate)
        bad = self.post('requests', 'student_number,course_code\n4401,CS100\n4499,CS200\n')
        self.assertEqual(bad.status_code, 200)
        self.assertEqual(len(bad.context['result'].errors), 2)
        self.assertFalse(CourseRequest.objects.exists())
        ok = self.post('requests', 'student_number,course_code,required_for_graduation\n4401,CS200,نعم\n')
        self.assertEqual(ok.status_code, 302)
        self.assertTrue(CourseRequest.objects.get(student=student, term=self.term).required_for_graduation)
        again = self.post('requests', 'student_number,course_code,required_for_graduation\n4401,CS200,نعم\n')
        self.assertEqual(again.status_code, 302)
        self.assertEqual(CourseRequest.objects.count(), 1)

    def test_bad_meeting_and_overlap_are_rejected(self):
        self.post('courses', 'code,title\nCS100,مقدمة\n')
        for meetings in ('الأحد 9-10', 'الجمعة 10:00-09:00', 'الأحد 08:00-09:30; الأحد 09:00-10:00', 'يوم 08:00-09:00'):
            with self.subTest(meetings=meetings):
                response = self.post('sections', f'course_code,section_code,capacity,meetings\nCS100,A,30,{meetings}\n')
                self.assertEqual(response.status_code, 200)
        self.assertFalse(Section.objects.exists())

    def test_non_csv_and_large_file_rejected(self):
        response = self.client.post(reverse('academics:import'), {
            'kind': 'courses', 'file': SimpleUploadedFile('data.xlsx', b'PK', content_type='application/octet-stream'),
        })
        self.assertContains(response, 'CSV')
        self.assertFalse(Course.objects.exists())

    def test_template_download(self):
        response = self.client.get(reverse('academics:import_template', args=['sections']))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.decode('utf-8').startswith('﻿رمز المقرر'))
        self.assertEqual(self.client.get(reverse('academics:import_template', args=['other'])).status_code, 404)

    def test_import_requires_permission(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse('academics:import')).status_code, 302)
        staff = get_user_model().objects.create_user(username='plainstaff', password='x', is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(reverse('academics:import')).status_code, 403)
        response = self.client.post(reverse('academics:import'), {'kind': 'courses', 'file': upload('code,title\nX1,س\n')})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Course.objects.exists())


class CrudTests(ManagerMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.course = Course.objects.create(code='CS100', title='مقدمة')

    def section_data(self, **extra):
        data = {
            'course': self.course.pk, 'code': 'a', 'capacity': 20,
            'meetings-TOTAL_FORMS': 2, 'meetings-INITIAL_FORMS': 0,
            'meetings-MIN_NUM_FORMS': 0, 'meetings-MAX_NUM_FORMS': 6,
            'meetings-0-weekday': 0, 'meetings-0-start_time': '08:00', 'meetings-0-end_time': '09:15',
            'meetings-1-weekday': '', 'meetings-1-start_time': '', 'meetings-1-end_time': '',
        }
        data.update(extra)
        return data

    def test_section_with_meetings(self):
        response = self.client.post(reverse('academics:section_create'), self.section_data())
        self.assertEqual(response.status_code, 302)
        section = Section.objects.get(term=self.term, code='A')
        self.assertEqual(section.meeting_times.count(), 1)
        duplicate = self.client.post(reverse('academics:section_create'), self.section_data())
        self.assertEqual(duplicate.status_code, 200)
        overlap = self.client.post(reverse('academics:section_create'), self.section_data(**{
            'code': 'B', 'meetings-1-weekday': 0, 'meetings-1-start_time': '09:00', 'meetings-1-end_time': '10:00',
        }))
        self.assertContains(overlap, 'تتداخلان')
        self.assertEqual(Section.objects.count(), 1)
        self.assertContains(self.client.get(reverse('academics:sections')), 'الأحد')

    def test_student_and_request_lifecycle(self):
        response = self.client.post(reverse('academics:student_create'), {
            'student_number': '4401', 'full_name': '<script>alert(1)</script>', 'max_credit_hours': 15,
            'expected_to_graduate': 'on',
        })
        student = Student.objects.get(student_number='4401')
        self.assertRedirects(response, reverse('academics:student_detail', args=[student.pk]))
        listing = self.client.get(reverse('academics:students'), {'q': '4401'})
        self.assertContains(listing, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(listing, '<script>alert(1)</script>')
        self.client.post(reverse('academics:request_create'), {'student_number': '4401', 'course': self.course.pk})
        self.assertEqual(CourseRequest.objects.filter(student=student, term=self.term).count(), 1)
        duplicate = self.client.post(reverse('academics:request_create'), {'student_number': '4401', 'course': self.course.pk})
        self.assertContains(duplicate, 'للطالب طلب لهذا المقرر')
        unknown = self.client.post(reverse('academics:request_create'), {'student_number': '9999', 'course': self.course.pk})
        self.assertContains(unknown, 'لا يوجد طالب')

    def test_enrolled_student_cannot_be_deleted(self):
        student = Student.objects.create(student_number='4401', full_name='سارة')
        section = Section.objects.create(term=self.term, course=self.course, code='A', capacity=10)
        request = CourseRequest.objects.create(student=student, course=self.course, term=self.term)
        Enrollment.objects.create(request=request, section=section)
        url = reverse('academics:student_delete', args=[student.pk])
        self.assertContains(self.client.get(url), 'لا يمكن حذف طالب لديه تسجيل')
        self.client.post(url)
        self.assertTrue(Student.objects.filter(pk=student.pk).exists())
        self.client.post(reverse('academics:section_delete', args=[section.pk]))
        self.assertTrue(Section.objects.filter(pk=section.pk).exists())

    def test_staff_pages_need_permissions(self):
        staff = get_user_model().objects.create_user(username='plainstaff', password='x', is_staff=True)
        self.client.force_login(staff)
        for name in ('academics:sections', 'academics:students', 'academics:requests', 'academics:courses', 'academics:terms'):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        self.client.logout()
        response = self.client.get(reverse('academics:students'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('core:login'), response['Location'])

    def test_term_switch_is_limited_for_visitors(self):
        public = AcademicTerm.objects.create(name='فصل عام', is_example=True)
        self.assertEqual(self.client.get(reverse('academics:home'), {'term': self.term.pk}).context['term'], self.term)
        self.client.logout()
        response = self.client.get(reverse('academics:home'), {'term': self.term.pk})
        self.assertEqual(response.context['term'], public)

    def test_staff_without_term_permission_sees_public_terms_only(self):
        public = AcademicTerm.objects.create(name='فصل عام', is_example=True)
        staff = get_user_model().objects.create_user(username='plainstaff', password='x', is_staff=True)
        self.client.force_login(staff)
        response = self.client.get(reverse('academics:home'), {'term': self.term.pk})
        self.assertEqual(response.context['term'], public)
        self.assertEqual(response.context['switchable_terms'], [])

    def test_only_superuser_can_make_term_public(self):
        response = self.client.post(reverse('academics:term_create'), {'name': 'فصل جديد', 'is_example': 'on'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(AcademicTerm.objects.get(name='فصل جديد').is_example)

    def test_term_with_data_cannot_be_deleted(self):
        Section.objects.create(term=self.term, course=self.course, code='A', capacity=10)
        self.client.post(reverse('academics:term_delete', args=[self.term.pk]))
        self.assertTrue(AcademicTerm.objects.filter(pk=self.term.pk).exists())
        self.assertEqual(MeetingTime.objects.count(), 0)
