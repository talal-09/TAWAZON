from django import forms

from academics.models import AcademicTerm, Course, CourseRequest, MeetingTime, Section


class OptimizationForm(forms.Form):
    term = forms.ModelChoiceField(
        label='الفصل الدراسي',
        queryset=AcademicTerm.objects.order_by('name'),
        empty_label='اختر الفصل الدراسي',
    )

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('auto_id', 'id_baseline_%s')
        super().__init__(*args, **kwargs)


class ScenarioForm(OptimizationForm):
    section = forms.ModelChoiceField(
        label='الشعبة التي تزيد سعتها',
        queryset=Section.objects.select_related('course', 'term').order_by('term__name', 'course__code', 'code'),
        empty_label='اختر الشعبة',
    )
    extra_seats = forms.IntegerField(
        label='مقاعد إضافية', min_value=1, max_value=50,
        widget=forms.NumberInput(attrs={'min': 1, 'max': 50}),
    )

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('auto_id', 'id_scenario_%s')
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        term = cleaned.get('term')
        section = cleaned.get('section')
        if term and section and section.term_id != term.pk:
            self.add_error('section', 'الشعبة يجب أن تتبع الفصل الدراسي المحدد.')
        return cleaned


class NewSectionForm(OptimizationForm):
    course = forms.ModelChoiceField(label='المقرر', queryset=Course.objects.order_by('code'))
    capacity = forms.IntegerField(label='سعة الشعبة الجديدة', min_value=1, max_value=50)
    weekday = forms.ChoiceField(label='يوم المحاضرة', choices=MeetingTime.Weekday.choices)
    start_time = forms.TimeField(label='بداية المحاضرة', widget=forms.TimeInput(attrs={'type': 'time'}))
    end_time = forms.TimeField(label='نهاية المحاضرة', widget=forms.TimeInput(attrs={'type': 'time'}))

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('auto_id', 'id_new_section_%s')
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        term, course = cleaned.get('term'), cleaned.get('course')
        if term and course and not CourseRequest.objects.filter(term=term, course=course).exists():
            self.add_error('course', 'لا توجد طلبات لهذا المقرر في الفصل المحدد.')
        start, end = cleaned.get('start_time'), cleaned.get('end_time')
        if start and end and start >= end:
            self.add_error('end_time', 'وقت النهاية يجب أن يكون بعد البداية.')
        return cleaned


class MoveTimeForm(OptimizationForm):
    section = forms.ModelChoiceField(label='الشعبة', queryset=Section.objects.select_related('course', 'term').order_by('term__name', 'course__code', 'code'))
    meeting = forms.ModelChoiceField(
        label='المحاضرة المراد نقلها', required=False,
        queryset=MeetingTime.objects.select_related('section__course', 'section__term').order_by(
            'section__term__name', 'section__course__code', 'section__code', 'weekday', 'start_time',
        ),
        empty_label='المحاضرة الوحيدة للشعبة',
        help_text='مطلوبة فقط إذا كان للشعبة أكثر من محاضرة.',
    )
    weekday = forms.ChoiceField(label='اليوم الجديد', choices=MeetingTime.Weekday.choices)
    start_time = forms.TimeField(label='وقت البداية الجديد', widget=forms.TimeInput(attrs={'type': 'time'}))
    end_time = forms.TimeField(label='وقت النهاية الجديد', widget=forms.TimeInput(attrs={'type': 'time'}))

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('auto_id', 'id_move_time_%s')
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        term, section = cleaned.get('term'), cleaned.get('section')
        if term and section and section.term_id != term.pk:
            self.add_error('section', 'الشعبة يجب أن تتبع الفصل الدراسي المحدد.')
        start, end = cleaned.get('start_time'), cleaned.get('end_time')
        if start and end and start >= end:
            self.add_error('end_time', 'وقت النهاية يجب أن يكون بعد البداية.')
        if not section:
            return cleaned
        meetings = list(section.meeting_times.all())
        meeting = cleaned.get('meeting')
        if meeting is None:
            if len(meetings) != 1:
                self.add_error('meeting', 'اختر المحاضرة المراد نقلها لأن للشعبة أكثر من محاضرة.')
                return cleaned
            meeting = meetings[0]
        elif meeting.section_id != section.pk:
            self.add_error('meeting', 'المحاضرة يجب أن تتبع الشعبة المحددة.')
            return cleaned
        cleaned['meeting'] = meeting
        weekday = cleaned.get('weekday')
        if weekday not in (None, '') and start and end and start < end:
            for other in meetings:
                if other.pk != meeting.pk and other.weekday == int(weekday) and start < other.end_time and other.start_time < end:
                    self.add_error('start_time', 'الموعد الجديد يتعارض مع محاضرة أخرى للشعبة نفسها.')
                    break
        return cleaned
