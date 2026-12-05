from django.contrib.auth import login, logout
from django.contrib.auth.views import redirect_to_login
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db.models import Sum
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods, require_POST
from django.shortcuts import render

from academics.models import CourseRequest, Section
from core.throttle import clear_login_failures, login_blocked, record_login_failure
from optimizer.models import OptimizationRun


def home(request):
    showcase = OptimizationRun.objects.filter(
        status=OptimizationRun.Status.COMPLETED,
        term__is_example=True,
        scenario_type=OptimizationRun.Scenario.SEATS,
    ).select_related('term', 'scenario_section__course').first()
    chart = None
    if showcase:
        before_seats = showcase.scenario_settings.get('baseline_capacity')
        if before_seats is None:
            before_seats = Section.objects.filter(term=showcase.term).aggregate(
                total=Sum('capacity'),
            )['total'] or 0
        after_seats = before_seats + showcase.extra_seats
        scale = max(showcase.total_requests, before_seats, after_seats, 1)

        def rate(value):
            return round(value * 100 / scale)

        chart = {
            'before_requests': showcase.total_requests,
            'before_seats': before_seats,
            'before_assigned': showcase.baseline_after_assigned,
            'after_requests': showcase.after_assigned,
            'after_seats': after_seats,
            'request_rate': rate(showcase.total_requests),
            'before_seat_rate': rate(before_seats),
            'after_seat_rate': rate(after_seats),
            'before_assigned_rate': rate(showcase.baseline_after_assigned),
            'after_assigned_rate': rate(showcase.after_assigned),
            'gain': max(0, showcase.after_assigned - showcase.baseline_after_assigned),
            'remaining_requests': max(0, showcase.total_requests - showcase.after_assigned),
        }
        section = showcase.scenario_section
        if section:
            # The decision drawn at landing scale: one course's seats against its requests.
            course_requests = CourseRequest.objects.filter(term=showcase.term, course=section.course).count()
            course_seats = Section.objects.filter(term=showcase.term, course=section.course).aggregate(
                total=Sum('capacity'),
            )['total'] or 0
            wall_scale = max(course_requests, course_seats + showcase.extra_seats, 1)

            def share(value):
                return round(value * 100 / wall_scale)

            chart['course'] = {
                'requests': course_requests, 'seats': course_seats,
                'seats_after': course_seats + showcase.extra_seats,
                'gap_before': max(0, course_requests - course_seats),
                'gap_after': max(0, course_requests - course_seats - showcase.extra_seats),
                'seat_share': share(min(course_seats, course_requests)),
                'gap_share': share(max(0, course_requests - course_seats)),
                'added_share': share(min(showcase.extra_seats, max(0, course_requests - course_seats))),
                'gap_after_share': share(max(0, course_requests - course_seats - showcase.extra_seats)),
            }
    return render(request, 'core/home.html', {'showcase': showcase, 'chart': chart})


def _safe_next(request):
    target = request.POST.get('next') or request.GET.get('next')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return target
    return 'academics:home'


@require_http_methods(['GET', 'POST'])
def register(request):
    if request.user.is_authenticated:
        return redirect('core:home')
    form = UserCreationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect('academics:home')
    return render(request, 'core/account.html', {'form': form, 'mode': 'register'})


@require_http_methods(['GET', 'POST'])
def sign_in(request):
    if request.user.is_authenticated:
        return redirect('core:home')
    form = AuthenticationForm(request, data=request.POST or None)
    status = 200
    blocked_message = ''
    if request.method == 'POST':
        username = request.POST.get('username', '')
        if login_blocked(request, username):
            form = AuthenticationForm(request)
            blocked_message = 'محاولات دخول خاطئة كثيرة. حاول بعد 15 دقيقة.'
            status = 429
        elif form.is_valid():
            clear_login_failures(request, username)
            login(request, form.get_user())
            return redirect(_safe_next(request))
        else:
            record_login_failure(request, username)
    return render(request, 'core/account.html', {
        'form': form, 'mode': 'login', 'next': _safe_next(request),
        'blocked_message': blocked_message,
    }, status=status)


@require_POST
def sign_out(request):
    logout(request)
    return redirect('core:home')


def permission_denied(request, exception=None):
    """Send visitors who are not signed in to the login page; others get a clear 403 page."""
    if not request.user.is_authenticated and request.method == 'GET':
        return redirect_to_login(request.get_full_path())
    return render(request, 'core/error.html', {
        'code': 403, 'title': 'لا تملك صلاحية لهذه الصفحة',
        'detail': 'هذه الصفحة لموظفي التسجيل ممن لديهم الصلاحية. اطلب الصلاحية من مدير النظام.',
    }, status=403)


def page_not_found(request, exception=None):
    return render(request, 'core/error.html', {
        'code': 404, 'title': 'الصفحة غير موجودة',
        'detail': 'ربما حُذف العنصر أو تغيّر الرابط.',
    }, status=404)
