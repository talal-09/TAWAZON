"""Create the reproducible, public read-only example and its saved result."""

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from academics.management.commands.seed_example import LARGE_EXAMPLE_TERM_NAME, SHOWCASE_EXTRA_SEATS
from academics.models import AcademicTerm
from optimizer.models import OptimizationRun
from optimizer.services.results import fingerprint_term, save_showcase
from optimizer.services.solver import POLICY_VERSION


class Command(BaseCommand):
    help = "إعداد بيانات ونتيجة عرض محفوظة دون تكرار التشغيل إذا لم تتغير البيانات"

    def handle(self, *args, **options):
        call_command("seed_example", large=True, verbosity=0)
        term = AcademicTerm.objects.get(name=LARGE_EXAMPLE_TERM_NAME)
        existing = OptimizationRun.objects.filter(
            term=term, scenario_type=OptimizationRun.Scenario.SEATS,
            data_fingerprint=fingerprint_term(term), extra_seats=SHOWCASE_EXTRA_SEATS,
            solver_version=POLICY_VERSION, status=OptimizationRun.Status.COMPLETED,
        ).first()
        latest_showcase = OptimizationRun.objects.filter(
            status=OptimizationRun.Status.COMPLETED,
            term__is_example=True,
            scenario_type=OptimizationRun.Scenario.SEATS,
        ).first()
        if existing and latest_showcase and existing.pk == latest_showcase.pk:
            self.stdout.write(self.style.SUCCESS(f"نتيجة العرض جاهزة: تشغيل #{existing.pk}"))
            return
        try:
            run = save_showcase(term)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(self.style.SUCCESS(
            f"نتيجة العرض #{run.pk}: {run.baseline_after_assigned} → {run.after_assigned} من {run.total_requests}"
        ))
