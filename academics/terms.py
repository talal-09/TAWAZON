"""Which academic term a page works on.

Staff can switch between every term; everyone else only sees public terms.
The choice is kept in the session so every page follows the same term.
"""

from core.access import staff_can

from .models import AcademicTerm

SESSION_KEY = 'tawazon_term_id'


def can_see_all_terms(user):
    return staff_can(user, 'academics.view_academicterm')


def visible_terms(user):
    terms = AcademicTerm.objects.order_by('-id')
    if can_see_all_terms(user):
        return terms
    return terms.filter(is_example=True)


def selected_term(request):
    terms = visible_terms(request.user)
    requested = request.GET.get('term')
    if requested and requested.isdecimal():
        term = terms.filter(pk=requested).first()
        if term:
            request.session[SESSION_KEY] = term.pk
            return term
    stored = request.session.get(SESSION_KEY)
    if stored:
        term = terms.filter(pk=stored).first()
        if term:
            return term
    # Default: the term of the most recent saved result, else the newest term.
    from optimizer.models import OptimizationRun
    latest = OptimizationRun.objects.filter(
        status=OptimizationRun.Status.COMPLETED, term__in=terms,
    ).order_by('-created_at').values_list('term_id', flat=True).first()
    return terms.filter(pk=latest).first() if latest else terms.first()


def term_context(request):
    """Template context processor: the current term and the switcher list."""
    if request.resolver_match is None:
        return {}
    term = selected_term(request)
    return {
        'current_term': term,
        'switchable_terms': list(visible_terms(request.user)[:30]) if can_see_all_terms(request.user) else [],
    }
