import logging

from django.contrib import messages
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .models import AcademicTerm, CourseRequest, Enrollment, Section
from .terms import SESSION_KEY, selected_term
from core.access import staff_can
from core.throttle import SolverLock
from optimizer.models import OptimizationRun
from optimizer.services.results import save_showcase

logger = logging.getLogger(__name__)

RESET_TERM_PREFIX = 'فصل توازن المعاد'
MAX_RESET_TERMS = 20


@require_http_methods(['GET', 'POST'])
def home(request):
    can_reset = (
        staff_can(request.user, 'academics.reset_example_data')
        and staff_can(request.user, 'optimizer.add_optimizationrun')
        and staff_can(request.user, 'optimizer.view_optimizationrun')
    )
    if request.method == 'POST':
        if not can_reset:
            return HttpResponseForbidden('إعادة إنشاء بيانات العرض تتطلب صلاحية الإدارة.')
        if request.POST.get('action') != 'reset_example':
            return HttpResponseForbidden('الإجراء غير صالح.')
        if AcademicTerm.objects.filter(is_example=True, name__startswith=RESET_TERM_PREFIX).count() >= MAX_RESET_TERMS:
            messages.error(request, f'بلغ عدد النسخ المعادة الحد ({MAX_RESET_TERMS}). احذف نسخًا قديمة أولًا.')
            return redirect('academics:home')
        with SolverLock() as acquired:
            if not acquired:
                messages.error(request, 'يوجد حساب آخر قيد التشغيل. حاول بعد قليل.')
                return redirect('academics:home')
            return _reset_example(request)
    return _dashboard(request, can_reset)


def _reset_example(request):
    """Seed a fresh copy of the demonstration term and save its showcase result atomically."""
    try:
        with transaction.atomic():
            name = f"{RESET_TERM_PREFIX} {timezone.now():%Y%m%d%H%M%S%f}"
            call_command('seed_example', large=True, term_name=name, verbosity=0)
            term = AcademicTerm.objects.get(name=name)
            save_showcase(term)
    except (ValueError, IntegrityError, AcademicTerm.DoesNotExist):
        logger.exception('Example reset failed')
        messages.error(request, 'تعذر إنشاء النسخة. لم يُحفظ شيء غير مكتمل.')
    else:
        request.session[SESSION_KEY] = term.pk
        messages.success(request, 'أُنشئت نسخة جديدة من بيانات الفصل وحُسبت نتيجتها.')
    return redirect('academics:home')


def _dashboard(request, can_reset):
    term = selected_term(request)
    if not term:
        return render(request, 'academics/home.html', {'term': None, 'can_reset': can_reset})
    demand = list(CourseRequest.objects.filter(term=term).values(
        'course_id', 'course__code', 'course__title',
    ).annotate(requests=Count('id')).order_by('-requests', 'course__code'))
    seats = dict(Section.objects.filter(term=term).values('course_id').annotate(
        capacity=Sum('capacity'),
    ).values_list('course_id', 'capacity'))
    enrolled = dict(Enrollment.objects.filter(request__term=term).values('request__course_id').annotate(
        total=Count('id'),
    ).values_list('request__course_id', 'total'))
    # One scale for the whole list, so lengths compare honestly between courses.
    scale = max([1] + [max(row['requests'], seats.get(row['course_id'], 0)) for row in demand])
    for row in demand:
        row['capacity'] = seats.get(row['course_id'], 0)
        row['gap'] = max(0, row['requests'] - row['capacity'])
        row['coverage'] = min(100, round(row['capacity'] * 100 / row['requests'])) if row['requests'] else 100
        row['enrolled'] = enrolled.get(row['course_id'], 0)
        row['seat_share'] = round(min(row['capacity'], row['requests']) * 100 / scale)
        row['spare_share'] = round(max(0, row['capacity'] - row['requests']) * 100 / scale)
        row['gap_share'] = round(row['gap'] * 100 / scale)
    # Largest shortage first: that is where a decision is needed.
    demand.sort(key=lambda row: (-row['gap'], -row['requests'], row['course__code']))
    show_details = staff_can(request.user, 'optimizer.view_optimizationrun')
    runs = OptimizationRun.objects.filter(term=term, status=OptimizationRun.Status.COMPLETED)
    return render(request, 'academics/home.html', {
        'term': term,
        'students_count': CourseRequest.objects.filter(term=term).values('student_id').distinct().count(),
        'graduating_students_count': CourseRequest.objects.filter(
            term=term, student__expected_to_graduate=True,
        ).values('student_id').distinct().count(),
        'requests_count': sum(row['requests'] for row in demand),
        'sections_count': Section.objects.filter(term=term).count(),
        'capacity_count': sum(seats.values()),
        'enrolled_count': sum(enrolled.values()),
        'shortage_count': sum(row['gap'] for row in demand),
        'course_demand': demand,
        'can_reset': can_reset,
        'latest_run': runs.order_by('-created_at').first() if show_details else None,
        'unscheduled_sections': Section.objects.filter(term=term, meeting_times__isnull=True).count() if show_details else 0,
    })
