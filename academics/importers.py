"""CSV import for term data.

Every row is checked before anything is written. A file with any error saves
nothing, so staff can fix the sheet and upload it again.
"""

import csv
import io
import re
from dataclasses import dataclass, field
from datetime import time

from django.db import transaction

from .models import Course, CourseRequest, MeetingTime, Section, Student

MAX_ROWS = 20_000

# Each column: (key, accepted header names, required)
COLUMNS = {
    'courses': [
        ('code', ('code', 'رمز المقرر'), True),
        ('title', ('title', 'اسم المقرر'), True),
        ('credit_hours', ('credit_hours', 'الساعات'), False),
        ('prerequisites', ('prerequisites', 'المتطلبات السابقة'), False),
    ],
    'sections': [
        ('course_code', ('course_code', 'رمز المقرر'), True),
        ('section_code', ('section_code', 'رمز الشعبة'), True),
        ('capacity', ('capacity', 'السعة'), True),
        ('meetings', ('meetings', 'المواعيد'), False),
    ],
    'students': [
        ('student_number', ('student_number', 'الرقم الجامعي'), True),
        ('full_name', ('full_name', 'اسم الطالب'), True),
        ('expected_to_graduate', ('expected_to_graduate', 'متوقع تخرجه'), False),
        ('max_credit_hours', ('max_credit_hours', 'أقصى ساعات'), False),
        ('completed_courses', ('completed_courses', 'مقررات مكتملة'), False),
    ],
    'requests': [
        ('student_number', ('student_number', 'الرقم الجامعي'), True),
        ('course_code', ('course_code', 'رمز المقرر'), True),
        ('required_for_graduation', ('required_for_graduation', 'مطلوب للتخرج'), False),
    ],
}

TEMPLATE_ROWS = {
    'courses': [['CS221', 'هياكل البيانات', '3', ''], ['SE322', 'هندسة البرمجيات', '3', 'CS221']],
    'sections': [['CS221', 'A', '26', 'الأحد 08:00-09:15; الثلاثاء 08:00-09:15']],
    'students': [['44300001', 'سارة العتيبي', 'نعم', '15', 'CS110; CS221']],
    'requests': [['44300001', 'SE322', 'نعم']],
}

WEEKDAYS = {
    'الأحد': 0, 'احد': 0, 'أحد': 0, 'sunday': 0, 'sun': 0,
    'الإثنين': 1, 'الاثنين': 1, 'اثنين': 1, 'إثنين': 1, 'monday': 1, 'mon': 1,
    'الثلاثاء': 2, 'ثلاثاء': 2, 'tuesday': 2, 'tue': 2,
    'الأربعاء': 3, 'الاربعاء': 3, 'أربعاء': 3, 'اربعاء': 3, 'wednesday': 3, 'wed': 3,
    'الخميس': 4, 'خميس': 4, 'thursday': 4, 'thu': 4,
    'الجمعة': 5, 'جمعة': 5, 'friday': 5, 'fri': 5,
    'السبت': 6, 'سبت': 6, 'saturday': 6, 'sat': 6,
}
TRUE_WORDS = {'1', 'نعم', 'yes', 'y', 'true', 'صح'}
FALSE_WORDS = {'', '0', 'لا', 'no', 'n', 'false', 'خطأ'}
MEETING_RE = re.compile(r'^(\S+)\s+(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})$')


@dataclass
class ImportResult:
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    errors: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors


class _RowError(Exception):
    pass


def template_csv(kind):
    out = io.StringIO()
    out.write('﻿')
    writer = csv.writer(out)
    writer.writerow([names[1] for _, names, _ in COLUMNS[kind]])
    writer.writerows(TEMPLATE_ROWS[kind])
    return out.getvalue()


def _decode(raw):
    for encoding in ('utf-8-sig', 'cp1256'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise _RowError('تعذرت قراءة الملف. احفظه من Excel بصيغة «CSV UTF-8».')


def _read(kind, upload):
    text = _decode(upload.read())
    sample = text[:2048]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',;\t')
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    header = next(reader, None)
    if not header:
        raise _RowError('الملف فارغ.')
    header = [cell.strip().lower() for cell in header]
    positions = {}
    for key, names, required in COLUMNS[kind]:
        index = next((header.index(name.lower()) for name in names if name.lower() in header), None)
        if index is None and required:
            raise _RowError(f'العمود «{names[1]}» غير موجود في السطر الأول.')
        positions[key] = index
    rows = []
    for line_number, cells in enumerate(reader, start=2):
        if not any(cell.strip() for cell in cells):
            continue
        if len(rows) >= MAX_ROWS:
            raise _RowError(f'الملف يتجاوز {MAX_ROWS} سطر.')
        rows.append((line_number, {
            key: (cells[index].strip() if index is not None and index < len(cells) else '')
            for key, index in positions.items()
        }))
    if not rows:
        raise _RowError('لا توجد أسطر بيانات بعد سطر العناوين.')
    return rows


def _int(value, label, low, high, default=None):
    if value == '' and default is not None:
        return default
    try:
        number = int(value)
    except ValueError:
        raise _RowError(f'{label} يجب أن يكون رقمًا صحيحًا.')
    if not low <= number <= high:
        raise _RowError(f'{label} يجب أن يكون بين {low} و{high}.')
    return number


def _bool(value, label):
    word = value.strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise _RowError(f'{label}: استخدم «نعم» أو «لا».')


def _codes(value):
    return [code.strip().upper() for code in re.split(r'[;,|،]', value) if code.strip()]


def _meetings(value):
    slots = []
    for part in re.split(r'[;|؛]', value):
        part = part.strip()
        if not part:
            continue
        match = MEETING_RE.match(part)
        if not match:
            raise _RowError(f'الموعد «{part}» غير مفهوم. الصيغة: الأحد 08:00-09:15')
        day_word, h1, m1, h2, m2 = match.groups()
        day = WEEKDAYS.get(day_word.lower())
        if day is None and day_word.isdigit() and int(day_word) in range(7):
            day = int(day_word)
        if day is None:
            raise _RowError(f'اليوم «{day_word}» غير معروف.')
        try:
            start, end = time(int(h1), int(m1)), time(int(h2), int(m2))
        except ValueError:
            raise _RowError(f'وقت غير صالح في «{part}».')
        if start >= end:
            raise _RowError(f'وقت النهاية يجب أن يكون بعد البداية في «{part}».')
        for other_day, other_start, other_end in slots:
            if other_day == day and other_start < end and start < other_end:
                raise _RowError('محاضرتان للشعبة نفسها تتداخلان في الوقت.')
        slots.append((day, start, end))
    return slots


def import_csv(kind, upload, term):
    result = ImportResult()
    try:
        rows = _read(kind, upload)
    except _RowError as exc:
        result.errors.append((1, str(exc)))
        return result
    handler = {'courses': _courses, 'sections': _sections, 'students': _students, 'requests': _requests}[kind]
    plan = []
    seen = set()
    context = handler('prepare', rows, term)
    for line, row in rows:
        try:
            item = handler('check', row, term, context=context)
            if item['key'] in seen:
                raise _RowError('السطر مكرر في الملف نفسه.')
            seen.add(item['key'])
            plan.append(item)
        except _RowError as exc:
            result.errors.append((line, str(exc)))
    if result.errors:
        return result
    with transaction.atomic():
        handler('apply', plan, term, result=result)
    return result


# Each handler is called in three phases: prepare (bulk lookups), check (one row), apply (all rows).

def _courses(phase, data, term, context=None, result=None):
    if phase == 'prepare':
        file_codes = {row['code'].strip().upper() for _, row in data}
        return {'known': set(Course.objects.values_list('code', flat=True)) | file_codes}
    if phase == 'check':
        code = data['code'].upper()
        if not code or len(code) > 20:
            raise _RowError('رمز المقرر مطلوب (20 حرفًا كحد أقصى).')
        if not data['title'] or len(data['title']) > 150:
            raise _RowError('اسم المقرر مطلوب (150 حرفًا كحد أقصى).')
        prerequisites = _codes(data['prerequisites'])
        missing = [item for item in prerequisites if item not in context['known']]
        if missing:
            raise _RowError(f'متطلب غير معروف: {", ".join(missing)}')
        if code in prerequisites:
            raise _RowError('لا يمكن أن يكون المقرر متطلبًا لنفسه.')
        return {
            'key': code, 'code': code, 'title': data['title'],
            'credit_hours': _int(data['credit_hours'], 'الساعات', 1, 12, default=3),
            'prerequisites': prerequisites,
        }
    courses = {}
    for item in data:
        course, created = Course.objects.update_or_create(
            code=item['code'], defaults={'title': item['title'], 'credit_hours': item['credit_hours']},
        )
        courses[item['code']] = course
        result.created += created
        result.updated += not created
    by_code = {course.code: course for course in Course.objects.all()}
    for item in data:
        if item['prerequisites']:
            courses[item['code']].prerequisites.set([by_code[code] for code in item['prerequisites']])


def _sections(phase, data, term, context=None, result=None):
    if phase == 'prepare':
        return {'courses': {course.code: course for course in Course.objects.all()}}
    if phase == 'check':
        course = context['courses'].get(data['course_code'].upper())
        if course is None:
            raise _RowError(f'المقرر «{data["course_code"]}» غير موجود. استورد المقررات أولًا.')
        code = data['section_code'].upper()
        if not code or len(code) > 20:
            raise _RowError('رمز الشعبة مطلوب (20 حرفًا كحد أقصى).')
        return {
            'key': (course.pk, code), 'course': course, 'code': code,
            'capacity': _int(data['capacity'], 'السعة', 1, 1000),
            'meetings': _meetings(data['meetings']) if data['meetings'] else None,
        }
    for item in data:
        section, created = Section.objects.update_or_create(
            term=term, course=item['course'], code=item['code'], defaults={'capacity': item['capacity']},
        )
        if item['meetings'] is not None:
            section.meeting_times.all().delete()
            MeetingTime.objects.bulk_create([
                MeetingTime(section=section, weekday=day, start_time=start, end_time=end)
                for day, start, end in item['meetings']
            ])
        result.created += created
        result.updated += not created


def _students(phase, data, term, context=None, result=None):
    if phase == 'prepare':
        return {'courses': {course.code: course for course in Course.objects.all()}}
    if phase == 'check':
        number = data['student_number']
        if not number or len(number) > 30:
            raise _RowError('الرقم الجامعي مطلوب (30 خانة كحد أقصى).')
        if not data['full_name'] or len(data['full_name']) > 150:
            raise _RowError('اسم الطالب مطلوب (150 حرفًا كحد أقصى).')
        completed = _codes(data['completed_courses'])
        missing = [code for code in completed if code not in context['courses']]
        if missing:
            raise _RowError(f'مقرر مكتمل غير معروف: {", ".join(missing)}')
        return {
            'key': number, 'number': number, 'name': data['full_name'],
            'graduating': _bool(data['expected_to_graduate'], 'متوقع تخرجه'),
            'max_hours': _int(data['max_credit_hours'], 'أقصى ساعات', 1, 30, default=18),
            'completed': [context['courses'][code] for code in completed],
        }
    for item in data:
        student, created = Student.objects.update_or_create(
            student_number=item['number'], defaults={
                'full_name': item['name'], 'expected_to_graduate': item['graduating'],
                'max_credit_hours': item['max_hours'],
            },
        )
        if item['completed']:
            student.completed_courses.set(item['completed'])
        result.created += created
        result.updated += not created


def _requests(phase, data, term, context=None, result=None):
    if phase == 'prepare':
        numbers = {row['student_number'] for _, row in data}
        students = {item.student_number: item for item in Student.objects.filter(student_number__in=numbers)}
        completed = set(Student.completed_courses.through.objects.filter(
            student_id__in=[item.pk for item in students.values()],
        ).values_list('student_id', 'course_id'))
        return {
            'students': students, 'completed': completed,
            'courses': {course.code: course for course in Course.objects.all()},
        }
    if phase == 'check':
        student = context['students'].get(data['student_number'])
        if student is None:
            raise _RowError(f'الطالب «{data["student_number"]}» غير موجود. استورد الطلاب أولًا.')
        course = context['courses'].get(data['course_code'].upper())
        if course is None:
            raise _RowError(f'المقرر «{data["course_code"]}» غير موجود.')
        if (student.pk, course.pk) in context['completed']:
            raise _RowError('أكمل الطالب هذا المقرر سابقًا.')
        return {
            'key': (student.pk, course.pk), 'student': student, 'course': course,
            'required': _bool(data['required_for_graduation'], 'مطلوب للتخرج'),
        }
    existing = {
        (item.student_id, item.course_id): item
        for item in CourseRequest.objects.filter(term=term)
    }
    new = []
    for item in data:
        current = existing.get(item['key'])
        if current is None:
            new.append(CourseRequest(
                student=item['student'], course=item['course'], term=term,
                required_for_graduation=item['required'],
            ))
        elif current.required_for_graduation != item['required']:
            current.required_for_graduation = item['required']
            current.save(update_fields=['required_for_graduation'])
            result.updated += 1
        else:
            result.unchanged += 1
    # Completed-course checks already ran above, so bulk insert is safe here.
    CourseRequest.objects.bulk_create(new)
    result.created += len(new)
