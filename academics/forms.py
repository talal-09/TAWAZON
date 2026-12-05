from django import forms
from django.forms import inlineformset_factory

from .models import AcademicTerm, Course, CourseRequest, MeetingTime, Section, Student


class TermForm(forms.ModelForm):
    class Meta:
        model = AcademicTerm
        fields = ('name', 'is_example')
        labels = {'is_example': 'عرض أرقامه العامة للزوار'}
        help_texts = {'is_example': 'يرى الزوار الأعداد فقط، دون أسماء أو أرقام جامعية.'}


class CourseForm(forms.ModelForm):
    class Meta:
        model = Course
        fields = ('code', 'title', 'credit_hours', 'prerequisites')
        widgets = {
            'code': forms.TextInput(attrs={'dir': 'ltr', 'maxlength': 20, 'autocomplete': 'off'}),
            'prerequisites': forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        others = Course.objects.order_by('code')
        if self.instance.pk:
            others = others.exclude(pk=self.instance.pk)
        self.fields['prerequisites'].queryset = others
        self.fields['prerequisites'].required = False

    def clean_code(self):
        return self.cleaned_data['code'].strip().upper()


class SectionForm(forms.ModelForm):
    class Meta:
        model = Section
        fields = ('course', 'code', 'capacity')
        widgets = {'code': forms.TextInput(attrs={'dir': 'ltr', 'maxlength': 20, 'autocomplete': 'off'})}

    def __init__(self, *args, term, **kwargs):
        super().__init__(*args, **kwargs)
        self.term = term
        self.fields['course'].queryset = Course.objects.order_by('code')
        self.fields['course'].empty_label = 'اختر المقرر'

    def clean_code(self):
        return self.cleaned_data['code'].strip().upper()

    def clean(self):
        cleaned = super().clean()
        course, code = cleaned.get('course'), cleaned.get('code')
        if course and code:
            clash = Section.objects.filter(term=self.term, course=course, code=code)
            if self.instance.pk:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                self.add_error('code', 'توجد شعبة بهذا الرمز لهذا المقرر في الفصل نفسه.')
        return cleaned


class MeetingTimeForm(forms.ModelForm):
    class Meta:
        model = MeetingTime
        fields = ('weekday', 'start_time', 'end_time')
        widgets = {
            'start_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'end_time': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['weekday'].choices = [('', 'اختر اليوم'), *MeetingTime.Weekday.choices]

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get('start_time'), cleaned.get('end_time')
        if start and end and start >= end:
            self.add_error('end_time', 'وقت النهاية يجب أن يكون بعد البداية.')
        return cleaned


class BaseMeetingFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        slots = []
        for form in self.forms:
            if not getattr(form, 'cleaned_data', None) or form.cleaned_data.get('DELETE'):
                continue
            data = form.cleaned_data
            if data.get('weekday') in (None, '') or not data.get('start_time') or not data.get('end_time'):
                continue
            slot = (int(data['weekday']), data['start_time'], data['end_time'])
            for day, start, end in slots:
                if day == slot[0] and start < slot[2] and slot[1] < end:
                    raise forms.ValidationError('محاضرتان للشعبة نفسها تتداخلان في الوقت.')
            slots.append(slot)


MeetingFormSet = inlineformset_factory(
    Section, MeetingTime, form=MeetingTimeForm, formset=BaseMeetingFormSet,
    extra=2, can_delete=True, max_num=6, validate_max=True,
)


class StudentForm(forms.ModelForm):
    class Meta:
        model = Student
        fields = ('student_number', 'full_name', 'expected_to_graduate', 'max_credit_hours', 'completed_courses')
        widgets = {
            'student_number': forms.TextInput(attrs={'dir': 'ltr', 'inputmode': 'numeric', 'autocomplete': 'off'}),
            'completed_courses': forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['completed_courses'].queryset = Course.objects.order_by('code')
        self.fields['completed_courses'].required = False

    def clean_student_number(self):
        return self.cleaned_data['student_number'].strip()


class CourseRequestForm(forms.Form):
    student_number = forms.CharField(
        label='الرقم الجامعي', max_length=30,
        widget=forms.TextInput(attrs={'dir': 'ltr', 'inputmode': 'numeric', 'autocomplete': 'off'}),
    )
    course = forms.ModelChoiceField(label='المقرر', queryset=Course.objects.order_by('code'), empty_label='اختر المقرر')
    required_for_graduation = forms.BooleanField(label='مطلوب للتخرج', required=False)

    def __init__(self, *args, term, **kwargs):
        super().__init__(*args, **kwargs)
        self.term = term

    def clean(self):
        cleaned = super().clean()
        number, course = (cleaned.get('student_number') or '').strip(), cleaned.get('course')
        if not number:
            return cleaned
        student = Student.objects.filter(student_number=number).first()
        if student is None:
            self.add_error('student_number', 'لا يوجد طالب بهذا الرقم الجامعي.')
            return cleaned
        cleaned['student'] = student
        if course is None:
            return cleaned
        if student.completed_courses.filter(pk=course.pk).exists():
            self.add_error('course', 'أكمل الطالب هذا المقرر سابقًا.')
        elif CourseRequest.objects.filter(student=student, course=course, term=self.term).exists():
            self.add_error('course', 'للطالب طلب لهذا المقرر في الفصل نفسه.')
        return cleaned

    def save(self):
        return CourseRequest.objects.create(
            student=self.cleaned_data['student'], course=self.cleaned_data['course'],
            term=self.term, required_for_graduation=self.cleaned_data['required_for_graduation'],
        )


class ImportForm(forms.Form):
    KIND_CHOICES = (
        ('courses', 'المقررات'),
        ('sections', 'الشعب ومواعيدها'),
        ('students', 'الطلاب'),
        ('requests', 'طلبات التسجيل'),
    )
    kind = forms.ChoiceField(label='نوع البيانات', choices=KIND_CHOICES)
    file = forms.FileField(label='ملف CSV', help_text='حفظ من Excel بصيغة CSV. الحد الأقصى 2 ميجابايت.')

    def clean_file(self):
        upload = self.cleaned_data['file']
        if upload.size > 2 * 1024 * 1024:
            raise forms.ValidationError('حجم الملف يتجاوز 2 ميجابايت.')
        if not upload.name.lower().endswith('.csv'):
            raise forms.ValidationError('الملف يجب أن يكون بصيغة CSV. من Excel: ملف ← حفظ باسم ← CSV UTF-8.')
        return upload
