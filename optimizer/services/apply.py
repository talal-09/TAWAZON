"""Turn a saved result into real enrolments, and undo it.

A result is applied only while the term data still matches the data it was
computed from. Applying records every change so the latest application can be
reverted exactly.
"""

from datetime import time

from django.db import transaction
from django.db.models import ProtectedError
from django.utils import timezone

from academics.models import Enrollment, MeetingTime, Section

from optimizer.models import OptimizationRun, ResultApplication
from optimizer.services.results import fingerprint_term


class ApplyError(Exception):
    pass


def _time(text):
    hours, minutes = text.split(':')
    return time(int(hours), int(minutes))


def active_application(term):
    return ResultApplication.objects.filter(term=term, reverted_at__isnull=True).select_related(
        'run', 'applied_by',
    ).order_by('-applied_at').first()


def apply_blocker(run):
    """Return why this result cannot be applied now, or None when it can."""
    if run.status != OptimizationRun.Status.COMPLETED:
        return 'النتيجة غير مكتملة.'
    current = active_application(run.term)
    if current and current.run_id == run.pk:
        return 'هذه النتيجة مطبّقة حاليًا.'
    if current:
        return f'طُبّقت النتيجة رقم {current.run_id} على هذا الفصل. تراجع عنها أولًا.'
    if not run.data_fingerprint or fingerprint_term(run.term) != run.data_fingerprint:
        return 'تغيّرت بيانات الفصل بعد حساب هذه النتيجة. احسبها من جديد ثم طبّقها.'
    if not run.proposed_enrollments.exists():
        return 'لا توجد تسجيلات مقترحة لتطبيقها.'
    return None


def _next_section_code(term, course_id):
    taken = set(Section.objects.filter(term=term, course_id=course_id).values_list('code', flat=True))
    number = 1
    while f'N{number}' in taken:
        number += 1
    return f'N{number}'


@transaction.atomic
def apply_run(run, user):
    blocker = apply_blocker(run)
    if blocker:
        raise ApplyError(blocker)
    term = run.term
    settings = run.scenario_settings or {}
    changes = {}
    created_section = None

    if run.scenario_type == OptimizationRun.Scenario.SEATS and run.scenario_section_id:
        section = Section.objects.get(pk=run.scenario_section_id, term=term)
        changes['capacity'] = {'section_id': section.pk, 'old': section.capacity, 'new': section.capacity + run.extra_seats}
        section.capacity += run.extra_seats
        section.save(update_fields=['capacity'])
    elif run.scenario_type == OptimizationRun.Scenario.NEW_SECTION:
        created_section = Section.objects.create(
            term=term, course_id=settings['course_id'],
            code=_next_section_code(term, settings['course_id']), capacity=settings['capacity'],
        )
        MeetingTime.objects.create(
            section=created_section, weekday=settings['weekday'],
            start_time=_time(settings['start_time']), end_time=_time(settings['end_time']),
        )
        changes['created_section_id'] = created_section.pk
    elif run.scenario_type == OptimizationRun.Scenario.MOVE_TIME:
        section = Section.objects.get(pk=settings['section_id'], term=term)
        meeting = section.meeting_times.get(pk=settings['meeting_id'])
        changes['meeting'] = {
            'section_id': section.pk, 'meeting_id': meeting.pk,
            'old': [meeting.weekday, meeting.start_time.strftime('%H:%M'), meeting.end_time.strftime('%H:%M')],
            'new': [settings['weekday'], settings['start_time'], settings['end_time']],
        }
        meeting.weekday = settings['weekday']
        meeting.start_time = _time(settings['start_time'])
        meeting.end_time = _time(settings['end_time'])
        meeting.save()

    already = set(Enrollment.objects.filter(request__term=term).values_list('request_id', flat=True))
    created_ids = []
    for proposal in run.proposed_enrollments.select_related('request', 'section'):
        if proposal.request_id in already:
            continue
        section_id = proposal.section_id or (created_section.pk if created_section else None)
        if section_id is None:
            raise ApplyError('تسجيل مقترح بلا شعبة؛ لا يمكن تطبيق هذه النتيجة.')
        Enrollment.objects.create(request_id=proposal.request_id, section_id=section_id)
        created_ids.append(proposal.request_id)

    return ResultApplication.objects.create(
        run=run, term=term, applied_by=user if user.is_authenticated else None,
        enrollment_request_ids=created_ids, changes=changes,
    )


@transaction.atomic
def undo_application(application, user):
    """Revert the latest active application of its term. Returns notes for anything kept as is."""
    latest = active_application(application.term)
    if latest is None or latest.pk != application.pk:
        raise ApplyError('يمكن التراجع عن آخر تطبيق فعّال فقط.')
    notes = []
    Enrollment.objects.filter(
        request_id__in=application.enrollment_request_ids, request__term=application.term,
    ).delete()
    changes = application.changes or {}
    capacity = changes.get('capacity')
    if capacity:
        section = Section.objects.filter(pk=capacity['section_id']).first()
        if section and section.capacity == capacity['new']:
            section.capacity = capacity['old']
            section.save(update_fields=['capacity'])
        elif section:
            notes.append('عُدّلت سعة الشعبة يدويًا بعد التطبيق، فبقيت كما هي.')
    meeting_change = changes.get('meeting')
    if meeting_change:
        meeting = MeetingTime.objects.filter(pk=meeting_change['meeting_id']).first()
        new = meeting_change['new']
        if meeting and [meeting.weekday, meeting.start_time.strftime('%H:%M'), meeting.end_time.strftime('%H:%M')] == new:
            old = meeting_change['old']
            meeting.weekday, meeting.start_time, meeting.end_time = old[0], _time(old[1]), _time(old[2])
            meeting.save()
        elif meeting:
            notes.append('عُدّل موعد المحاضرة يدويًا بعد التطبيق، فبقي كما هو.')
    created_id = changes.get('created_section_id')
    if created_id:
        section = Section.objects.filter(pk=created_id).first()
        if section and not section.enrollments.exists():
            try:
                with transaction.atomic():
                    section.delete()
            except ProtectedError:
                notes.append('بقيت الشعبة الجديدة لأن نتائج أحدث تشير إليها.')
        elif section:
            notes.append('بقيت الشعبة الجديدة لأن فيها تسجيلات أُضيفت لاحقًا.')
    application.reverted_at = timezone.now()
    application.reverted_by = user if user.is_authenticated else None
    application.save(update_fields=['reverted_at', 'reverted_by'])
    return notes
