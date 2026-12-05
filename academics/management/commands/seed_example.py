"""Seed repeatable, fictional data for the public TAWAZON example.

Two terms are created:
- a small demo term (6 students, 7 requests) used to explain the idea;
- the main example term (a computing college with real-looking pressure:
  full sections, time conflicts, missing prerequisites, an unscheduled course).
Running the command again never duplicates records.
"""

from datetime import time
from random import Random

from django.core.management.base import BaseCommand
from django.db import transaction

from academics.models import (
    AcademicTerm,
    Course,
    CourseRequest,
    Enrollment,
    MeetingTime,
    Section,
    Student,
)

SUN, MON, TUE, WED, THU = (
    MeetingTime.Weekday.SUNDAY, MeetingTime.Weekday.MONDAY, MeetingTime.Weekday.TUESDAY,
    MeetingTime.Weekday.WEDNESDAY, MeetingTime.Weekday.THURSDAY,
)

EXAMPLE_TERM_NAME = "فصل تجريبي مصغّر 1447"
LARGE_EXAMPLE_TERM_NAME = "الفصل الثاني 1447 — كلية الحوسبة"

# Showcase scenario saved for the public page: extra seats in the capstone's first section.
SHOWCASE_COURSE_CODE = "CS498"
SHOWCASE_SECTION_CODE = "A"
SHOWCASE_EXTRA_SEATS = 8

FOUNDATION_COURSE = ("CS110", "أساسيات البرمجة", 3)
UNSCHEDULED_COURSE = ("CS499", "التدريب التعاوني")

# code, title, credit hours, prerequisite codes, sections: (code, capacity, ((day, start, end), ...))
CATALOG = (
    ("CS221", "هياكل البيانات", 3, ("CS110",), (
        ("A", 26, ((SUN, time(8), time(9, 15)), (TUE, time(8), time(9, 15)))),
        ("B", 22, ((MON, time(8), time(9, 15)), (WED, time(8), time(9, 15)))),
    )),
    ("CS241", "نظم قواعد البيانات", 3, ("CS110",), (
        ("A", 24, ((SUN, time(9, 30), time(10, 45)), (TUE, time(9, 30), time(10, 45)))),
        ("B", 18, ((MON, time(11), time(12, 15)), (WED, time(11), time(12, 15)))),
    )),
    ("SE322", "هندسة البرمجيات", 3, ("CS221",), (
        ("A", 28, ((SUN, time(11), time(12, 15)), (TUE, time(11), time(12, 15)))),
    )),
    ("CY331", "أمن المعلومات", 3, ("CS110",), (
        ("A", 22, ((MON, time(9, 30), time(10, 45)), (WED, time(9, 30), time(10, 45)))),
        ("B", 20, ((SUN, time(13), time(14, 15)), (TUE, time(13), time(14, 15)))),
    )),
    ("AI351", "تعلّم الآلة", 3, ("CS221",), (
        ("A", 22, ((SUN, time(9, 30), time(10, 45)), (TUE, time(9, 30), time(10, 45)))),
    )),
    ("HC361", "تصميم تجربة المستخدم", 3, ("CS110",), (
        ("A", 30, ((THU, time(9), time(11, 30)),)),
    )),
    ("CS498", "مشروع التخرج", 4, ("SE322",), (
        ("A", 8, ((SUN, time(13), time(15, 30)),)),
        ("B", 6, ((WED, time(13), time(15, 30)),)),
    )),
)

FIRST_NAMES = (
    "أحمد", "محمد", "عبدالله", "خالد", "يوسف", "فيصل", "سلمان", "عمر", "ريان", "مازن",
    "نورة", "سارة", "ريم", "لمى", "جود", "هيا", "دانة", "شهد", "رهف", "لين",
)
FATHER_NAMES = ("علي", "ناصر", "فهد", "سعد", "إبراهيم", "صالح", "ماجد", "بدر", "حمد", "سامي")
FAMILY_NAMES = (
    "القحطاني", "العتيبي", "الحربي", "الشمري", "الدوسري",
    "الغامدي", "الزهراني", "المطيري", "السبيعي", "العنزي",
)

STUDENT_COUNT = 120
GRADUATING_COUNT = 28
PRE_ENROLLED_COUNT = 9


def _term(name):
    term, _ = AcademicTerm.objects.get_or_create(name=name, defaults={"is_example": True})
    if not term.is_example:
        term.is_example = True
        term.save(update_fields=["is_example"])
    return term


def _course(code, title, credit_hours=3):
    course, _ = Course.objects.get_or_create(
        code=code, defaults={"title": title, "credit_hours": credit_hours},
    )
    return course


def _section(term, course, code, capacity, meetings):
    section, _ = Section.objects.get_or_create(
        term=term, course=course, code=code, defaults={"capacity": capacity},
    )
    for weekday, start, end in meetings:
        MeetingTime.objects.get_or_create(
            section=section, weekday=weekday, start_time=start, end_time=end,
        )
    return section


def _request(student, course, term, required):
    request, _ = CourseRequest.objects.get_or_create(
        student=student, course=course, term=term,
        defaults={"required_for_graduation": required},
    )
    return request


class Command(BaseCommand):
    help = "إضافة بيانات افتراضية قابلة لإعادة التشغيل لعرض توزيع الطلاب"

    def add_arguments(self, parser):
        parser.add_argument(
            "--large", action="store_true",
            help=f"إضافة الفصل الرئيسي: {STUDENT_COUNT} طالبًا وكتالوج كلية الحوسبة",
        )
        parser.add_argument("--term-name", default=LARGE_EXAMPLE_TERM_NAME, help="اسم نسخة الفصل الرئيسي")

    def handle(self, *args, **options):
        with transaction.atomic():
            term = self.seed_demo()
            if options["large"]:
                self.seed_large_example(options["term_name"])
        self.stdout.write(self.style.SUCCESS(
            f"البيانات التجريبية جاهزة: {term.name}. يمكن إعادة تشغيل الأمر دون تكرار السجلات."
        ))

    def seed_demo(self):
        """Six students compete for two courses; one is already registered."""
        term = _term(EXAMPLE_TERM_NAME)
        courses = {
            "CS221": _course("CS221", "هياكل البيانات"),
            "CS241": _course("CS241", "نظم قواعد البيانات"),
        }
        students = {}
        for number, name, graduating in (
            ("D1001", "طالب مسجّل مسبقًا", False),
            ("D1002", "طالبة متوقع تخرجها 1", True),
            ("D1003", "طالب متوقع تخرجه 2", True),
            ("D1004", "طالب 4", False),
            ("D1005", "طالبة 5", False),
            ("D1006", "طالب 6", False),
        ):
            students[number], _ = Student.objects.get_or_create(
                student_number=number,
                defaults={"full_name": name, "expected_to_graduate": graduating},
            )
        sections = {
            ("CS221", "A"): _section(term, courses["CS221"], "A", 2, ((SUN, time(9), time(10)),)),
            ("CS221", "B"): _section(term, courses["CS221"], "B", 1, ((TUE, time(9), time(10)),)),
            ("CS241", "A"): _section(term, courses["CS241"], "A", 2, ((SUN, time(9, 30), time(10, 30)),)),
        }
        requests = {}
        for number, code, required in (
            ("D1001", "CS221", False),
            ("D1002", "CS221", True),
            ("D1002", "CS241", True),
            ("D1003", "CS221", True),
            ("D1004", "CS221", False),
            ("D1005", "CS241", False),
            ("D1006", "CS241", False),
        ):
            requests[(number, code)] = _request(students[number], courses[code], term, required)
        Enrollment.objects.get_or_create(
            request=requests[("D1001", "CS221")],
            defaults={"section": sections[("CS221", "A")]},
        )
        return term

    def seed_large_example(self, term_name=LARGE_EXAMPLE_TERM_NAME):
        """A computing college term with realistic registration pressure."""
        rng = Random(1447)
        term = _term(term_name)

        foundation = _course(*FOUNDATION_COURSE)
        courses = {}
        sections = {}
        for code, title, credit_hours, _, course_sections in CATALOG:
            courses[code] = _course(code, title, credit_hours)
            for section_code, capacity, meetings in course_sections:
                sections[(code, section_code)] = _section(term, courses[code], section_code, capacity, meetings)
        everything = {**courses, foundation.code: foundation}
        for code, _, _, prerequisites, _ in CATALOG:
            courses[code].prerequisites.add(*(everything[item] for item in prerequisites))
        unscheduled = _course(*UNSCHEDULED_COURSE, 6)

        names = rng.sample([
            f"{first} {father} {family}"
            for first in FIRST_NAMES for father in FATHER_NAMES for family in FAMILY_NAMES
        ], STUDENT_COUNT)
        suffixes = rng.sample(range(10000, 100000), STUDENT_COUNT)

        junior_pool = ("CS221", "CS241", "CY331", "HC361")
        senior_pool = ("SE322", "AI351", "CY331", "HC361", "CS241")
        pre_enrolled = 0
        for index, (name, suffix) in enumerate(zip(names, suffixes)):
            graduating = index < GRADUATING_COUNT
            senior = graduating or index < 70
            student, _ = Student.objects.get_or_create(
                student_number=f"44{3 if graduating else (4 if senior else 5)}{suffix}",
                defaults={
                    "full_name": name,
                    "expected_to_graduate": graduating,
                    "max_credit_hours": 15 if graduating else rng.choice((12, 15, 15, 18)),
                },
            )
            completed = [foundation]
            if senior:
                completed += [courses["CS221"], courses["CS241"]]
                # Seven seniors still miss Software Engineering, the capstone's prerequisite.
                if graduating and index % 4 != 3:
                    completed.append(courses["SE322"])
            student.completed_courses.add(*completed)
            done = {course.code for course in completed}

            if graduating:
                wanted = ["CS498", *rng.sample(("AI351", "CY331", "HC361"), 1)]
                if index % 7 == 0:
                    wanted.append(UNSCHEDULED_COURSE[0])
            elif senior:
                wanted = rng.sample(senior_pool, rng.choice((2, 3)))
            else:
                wanted = rng.sample(junior_pool, rng.choice((2, 3)))
                # A few juniors ask for Machine Learning before Data Structures.
                if index % 9 == 0:
                    wanted.append("AI351")
            for code in dict.fromkeys(wanted):
                if code in done:
                    continue
                course = unscheduled if code == UNSCHEDULED_COURSE[0] else courses[code]
                required = graduating or code == "CS498"
                request = _request(student, course, term, required)
                # Some students already hold a seat in the UX studio.
                if code == "HC361" and pre_enrolled < PRE_ENROLLED_COUNT and not graduating:
                    Enrollment.objects.get_or_create(
                        request=request, defaults={"section": sections[("HC361", "A")]},
                    )
                    pre_enrolled += 1

        requests = CourseRequest.objects.filter(term=term)
        self.stdout.write(self.style.SUCCESS(
            f"البيانات الموسعة جاهزة: {term.name}، {STUDENT_COUNT} طالبًا، "
            f"{len(CATALOG) + 1} مقررات، {len(sections)} شعبة، {requests.count()} طلبًا."
        ))
