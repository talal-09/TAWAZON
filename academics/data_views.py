"""Staff pages that manage term data: terms, courses, sections, students, requests, import."""

import logging

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Prefetch, ProtectedError, Q, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from core.access import require_staff_perm, staff_can

from .forms import (
    CourseForm, CourseRequestForm, ImportForm, MeetingFormSet, SectionForm, StudentForm, TermForm,
)
from .importers import COLUMNS, import_csv, template_csv
from .models import AcademicTerm, Course, CourseRequest, Enrollment, MeetingTime, Section, Student
from .terms import selected_term

logger = logging.getLogger(__name__)
PAGE_SIZE = 50


def _term_or_404(request):
    term = selected_term(request)
    if term is None:
        raise Http404('لا يوجد فصل دراسي بعد.')
    return term


def _perms(user, model):
    return {action: staff_can(user, f'academics.{action}_{model}') for action in ('add', 'change', 'delete')}


def _page(request, queryset):
    return Paginator(queryset, PAGE_SIZE).get_page(request.GET.get('page'))


def _confirm_delete(request, obj, *, title, detail, back_url, blocked=None):
    """GET shows a confirmation; POST deletes unless the object is still referenced."""
    if request.method == 'POST':
        if blocked:
            messages.error(request, blocked)
            return redirect(back_url)
        try:
            with transaction.atomic():
                obj.delete()
        except ProtectedError:
            messages.error(request, 'تعذر الحذف لأن العنصر مرتبط بنتائج محفوظة أو بيانات أخرى.')
        else:
            messages.success(request, f'حُذف {title}.')
        return redirect(back_url)
    return render(request, 'academics/confirm_delete.html', {
        'title': title, 'detail': detail, 'back_url': back_url, 'blocked': blocked,
    })


# ---- Terms -------------------------------------------------------------

@require_http_methods(['GET'])
def term_list(request):
    require_staff_perm(request.user, 'academics.view_academicterm')
    terms = AcademicTerm.objects.annotate(
        sections_total=Count('sections', distinct=True),
        requests_total=Count('course_requests', distinct=True),
    ).order_by('-id')
    return render(request, 'academics/term_list.html', {
        'terms': terms, 'perms_term': _perms(request.user, 'academicterm'),
    })


@require_http_methods(['GET', 'POST'])
def term_form(request, term_id=None):
    term = get_object_or_404(AcademicTerm, pk=term_id) if term_id else None
    require_staff_perm(request.user, f'academics.{"change" if term else "add"}_academicterm')
    form = TermForm(request.POST or None, instance=term)
    if not request.user.is_superuser:
        # Making a term public exposes its figures; only superusers decide that.
        form.fields['is_example'].disabled = True
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        messages.success(request, 'حُفظ الفصل الدراسي.')
        return redirect(f"{reverse('academics:home')}?term={saved.pk}")
    return render(request, 'academics/form_page.html', {
        'form': form, 'heading': 'تعديل فصل دراسي' if term else 'فصل دراسي جديد',
        'eyebrow': 'الفصول', 'back_url': reverse('academics:terms'),
        'submit': 'حفظ الفصل',
    })


@require_http_methods(['GET', 'POST'])
def term_delete(request, term_id):
    require_staff_perm(request.user, 'academics.delete_academicterm')
    term = get_object_or_404(AcademicTerm, pk=term_id)
    blocked = None
    if term.sections.exists() or term.course_requests.exists() or term.optimization_runs.exists():
        blocked = 'لا يمكن حذف فصل فيه شعب أو طلبات أو نتائج. احذفها أولًا.'
    return _confirm_delete(
        request, term, title='الفصل الدراسي', detail=term.name,
        back_url=reverse('academics:terms'), blocked=blocked,
    )


# ---- Courses -----------------------------------------------------------

@require_http_methods(['GET'])
def course_list(request):
    require_staff_perm(request.user, 'academics.view_course')
    term = selected_term(request)
    courses = Course.objects.prefetch_related('prerequisites').annotate(
        term_sections=Count('sections', filter=Q(sections__term=term), distinct=True),
        term_requests=Count('requests', filter=Q(requests__term=term), distinct=True),
    ).order_by('code')
    return render(request, 'academics/course_list.html', {
        'courses': courses, 'term': term, 'perms_course': _perms(request.user, 'course'),
    })


@require_http_methods(['GET', 'POST'])
def course_form(request, course_id=None):
    course = get_object_or_404(Course, pk=course_id) if course_id else None
    require_staff_perm(request.user, f'academics.{"change" if course else "add"}_course')
    form = CourseForm(request.POST or None, instance=course)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'حُفظ المقرر.')
        return redirect('academics:courses')
    return render(request, 'academics/form_page.html', {
        'form': form, 'heading': 'تعديل مقرر' if course else 'مقرر جديد',
        'eyebrow': 'المقررات', 'back_url': reverse('academics:courses'), 'submit': 'حفظ المقرر',
    })


@require_http_methods(['GET', 'POST'])
def course_delete(request, course_id):
    require_staff_perm(request.user, 'academics.delete_course')
    course = get_object_or_404(Course, pk=course_id)
    linked = (
        course.sections.exists() or course.requests.exists()
        or course.opens_courses.exists() or course.students_completed.exists()
    )
    return _confirm_delete(
        request, course, title='المقرر', detail=f'{course.code} — {course.title}',
        back_url=reverse('academics:courses'),
        blocked='لا يمكن حذف مقرر مرتبط بشعب أو طلبات أو متطلبات أو سجلات طلاب.' if linked else None,
    )


# ---- Sections ----------------------------------------------------------

@require_http_methods(['GET'])
def section_list(request):
    require_staff_perm(request.user, 'academics.view_section')
    term = _term_or_404(request)
    sections = Section.objects.filter(term=term).select_related('course').prefetch_related(
        Prefetch('meeting_times', queryset=MeetingTime.objects.order_by('weekday', 'start_time')),
    ).annotate(enrolled=Count('enrollments')).order_by('course__code', 'code')
    demand = dict(CourseRequest.objects.filter(term=term).values('course_id').annotate(
        total=Count('id'),
    ).values_list('course_id', 'total'))
    seats = dict(Section.objects.filter(term=term).values('course_id').annotate(
        total=Sum('capacity'),
    ).values_list('course_id', 'total'))
    groups = {}
    for section in sections:
        group = groups.setdefault(section.course_id, {
            'course': section.course, 'sections': [],
            'requests': demand.get(section.course_id, 0), 'seats': seats.get(section.course_id, 0),
        })
        group['sections'].append(section)
    for group in groups.values():
        group['gap'] = max(0, group['requests'] - group['seats'])
    ordered = sorted(groups.values(), key=lambda group: (-group['gap'], group['course'].code))
    return render(request, 'academics/section_list.html', {
        'term': term, 'groups': ordered, 'perms_section': _perms(request.user, 'section'),
    })


@require_http_methods(['GET', 'POST'])
def section_form(request, section_id=None):
    term = _term_or_404(request)
    section = get_object_or_404(Section, pk=section_id, term=term) if section_id else None
    require_staff_perm(request.user, f'academics.{"change" if section else "add"}_section')
    form = SectionForm(request.POST or None, instance=section, term=term)
    formset = MeetingFormSet(request.POST or None, instance=section or Section(term=term), prefix='meetings')
    if request.method == 'POST' and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            saved = form.save(commit=False)
            saved.term = term
            saved.save()
            formset.instance = saved
            formset.save()
        messages.success(request, 'حُفظت الشعبة ومواعيدها.')
        return redirect('academics:sections')
    return render(request, 'academics/section_form.html', {
        'form': form, 'formset': formset, 'term': term, 'section': section,
        'heading': 'تعديل شعبة' if section else 'شعبة جديدة',
    })


@require_http_methods(['GET', 'POST'])
def section_delete(request, section_id):
    require_staff_perm(request.user, 'academics.delete_section')
    section = get_object_or_404(Section.objects.select_related('course', 'term'), pk=section_id)
    blocked = 'لا يمكن حذف شعبة فيها طلاب مسجلون.' if section.enrollments.exists() else None
    return _confirm_delete(
        request, section, title='الشعبة',
        detail=f'{section.course.code} · {section.code} — {section.course.title}',
        back_url=reverse('academics:sections'), blocked=blocked,
    )


# ---- Students ----------------------------------------------------------

@require_http_methods(['GET'])
def student_list(request):
    require_staff_perm(request.user, 'academics.view_student')
    term = selected_term(request)
    students = Student.objects.annotate(
        term_requests=Count('course_requests', filter=Q(course_requests__term=term), distinct=True),
        term_enrolled=Count('course_requests__enrollment', filter=Q(course_requests__term=term), distinct=True),
    ).order_by('student_number')
    query = request.GET.get('q', '').strip()
    if query:
        students = students.filter(Q(student_number__icontains=query) | Q(full_name__icontains=query))
    status = request.GET.get('status', '')
    if status == 'graduating':
        students = students.filter(expected_to_graduate=True)
    elif status == 'with_requests':
        students = students.filter(term_requests__gt=0)
    return render(request, 'academics/student_list.html', {
        'page': _page(request, students), 'query': query, 'status': status, 'term': term,
        'perms_student': _perms(request.user, 'student'),
    })


@require_http_methods(['GET'])
def student_detail(request, student_id):
    require_staff_perm(request.user, 'academics.view_student')
    student = get_object_or_404(Student.objects.prefetch_related('completed_courses'), pk=student_id)
    term = selected_term(request)
    requests = CourseRequest.objects.filter(student=student, term=term).select_related(
        'course', 'enrollment__section',
    ).order_by('course__code') if term else []
    hours = sum(item.course.credit_hours for item in requests if hasattr(item, 'enrollment'))
    return render(request, 'academics/student_detail.html', {
        'student': student, 'term': term, 'requests': requests, 'enrolled_hours': hours,
        'perms_student': _perms(request.user, 'student'),
        'can_add_request': staff_can(request.user, 'academics.add_courserequest'),
        'can_delete_request': staff_can(request.user, 'academics.delete_courserequest'),
    })


@require_http_methods(['GET', 'POST'])
def student_form(request, student_id=None):
    student = get_object_or_404(Student, pk=student_id) if student_id else None
    require_staff_perm(request.user, f'academics.{"change" if student else "add"}_student')
    form = StudentForm(request.POST or None, instance=student)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        messages.success(request, 'حُفظت بيانات الطالب.')
        return redirect('academics:student_detail', student_id=saved.pk)
    return render(request, 'academics/form_page.html', {
        'form': form, 'heading': 'تعديل بيانات طالب' if student else 'طالب جديد',
        'eyebrow': 'الطلاب',
        'back_url': reverse('academics:student_detail', args=[student.pk]) if student else reverse('academics:students'),
        'submit': 'حفظ الطالب',
    })


@require_http_methods(['GET', 'POST'])
def student_delete(request, student_id):
    require_staff_perm(request.user, 'academics.delete_student')
    student = get_object_or_404(Student, pk=student_id)
    blocked = 'لا يمكن حذف طالب لديه تسجيل فعلي. ألغِ تسجيله أولًا.' if Enrollment.objects.filter(
        request__student=student,
    ).exists() else None
    return _confirm_delete(
        request, student, title='الطالب', detail=f'{student.full_name} ({student.student_number})',
        back_url=reverse('academics:students'), blocked=blocked,
    )


# ---- Course requests ---------------------------------------------------

@require_http_methods(['GET'])
def request_list(request):
    require_staff_perm(request.user, 'academics.view_courserequest')
    term = _term_or_404(request)
    requests = CourseRequest.objects.filter(term=term).select_related(
        'student', 'course', 'enrollment__section',
    ).order_by('course__code', 'student__student_number')
    course_id = request.GET.get('course', '')
    if course_id.isdecimal():
        requests = requests.filter(course_id=course_id)
    query = request.GET.get('q', '').strip()
    if query:
        requests = requests.filter(Q(student__student_number__icontains=query) | Q(student__full_name__icontains=query))
    state = request.GET.get('state', '')
    if state == 'enrolled':
        requests = requests.filter(enrollment__isnull=False)
    elif state == 'waiting':
        requests = requests.filter(enrollment__isnull=True)
    return render(request, 'academics/request_list.html', {
        'term': term, 'page': _page(request, requests), 'query': query, 'state': state,
        'course_id': course_id,
        'courses': Course.objects.filter(requests__term=term).distinct().order_by('code'),
        'can_add': staff_can(request.user, 'academics.add_courserequest'),
        'can_delete': staff_can(request.user, 'academics.delete_courserequest'),
    })


@require_http_methods(['GET', 'POST'])
def request_create(request):
    require_staff_perm(request.user, 'academics.add_courserequest')
    term = _term_or_404(request)
    initial = {'student_number': request.GET.get('student', '')}
    form = CourseRequestForm(request.POST or None, term=term, initial=initial)
    if request.method == 'POST' and form.is_valid():
        saved = form.save()
        messages.success(request, f'أُضيف طلب {saved.course.code} للطالب {saved.student.student_number}.')
        return redirect('academics:student_detail', student_id=saved.student_id)
    return render(request, 'academics/form_page.html', {
        'form': form, 'heading': 'طلب تسجيل جديد', 'eyebrow': term.name,
        'back_url': reverse('academics:requests'), 'submit': 'إضافة الطلب',
    })


@require_http_methods(['GET', 'POST'])
def request_delete(request, request_id):
    require_staff_perm(request.user, 'academics.delete_courserequest')
    item = get_object_or_404(CourseRequest.objects.select_related('student', 'course'), pk=request_id)
    blocked = 'لا يمكن حذف طلب له تسجيل فعلي.' if hasattr(item, 'enrollment') else None
    return _confirm_delete(
        request, item, title='طلب التسجيل',
        detail=f'{item.student.full_name} ({item.student.student_number}) — {item.course.code}',
        back_url=reverse('academics:student_detail', args=[item.student_id]), blocked=blocked,
    )


# ---- Import ------------------------------------------------------------

IMPORT_PERMS = {
    'courses': ('academics.add_course', 'academics.change_course'),
    'sections': ('academics.add_section', 'academics.change_section'),
    'students': ('academics.add_student', 'academics.change_student'),
    'requests': ('academics.add_courserequest', 'academics.change_courserequest'),
}


@require_http_methods(['GET', 'POST'])
def import_data(request):
    if not any(staff_can(request.user, perm) for perms in IMPORT_PERMS.values() for perm in perms):
        require_staff_perm(request.user, 'academics.add_course')
    term = selected_term(request)
    form = ImportForm(request.POST or None, request.FILES or None, initial={'kind': request.GET.get('kind')})
    result = None
    if request.method == 'POST' and form.is_valid():
        kind = form.cleaned_data['kind']
        require_staff_perm(request.user, *IMPORT_PERMS[kind])
        if kind in {'sections', 'requests'} and term is None:
            form.add_error(None, 'أنشئ فصلًا دراسيًا أولًا.')
        else:
            result = import_csv(kind, form.cleaned_data['file'], term)
            if result.ok:
                messages.success(
                    request,
                    f'اكتمل الاستيراد: {result.created} جديد، {result.updated} محدّث، {result.unchanged} دون تغيير.',
                )
                return redirect(f"{reverse('academics:import')}?kind={kind}")
    return render(request, 'academics/import.html', {
        'form': form, 'result': result, 'term': term,
        'kinds': [
            {'kind': kind, 'label': label, 'columns': [
                {'name': names[1], 'required': required} for _, names, required in COLUMNS[kind]
            ]}
            for kind, label in ImportForm.KIND_CHOICES
        ],
    })


@require_http_methods(['GET'])
def import_template(request, kind):
    if kind not in COLUMNS:
        raise Http404
    require_staff_perm(request.user, IMPORT_PERMS[kind][0])
    response = HttpResponse(template_csv(kind), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="tawazon-{kind}-template.csv"'
    return response
