from time import sleep

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.enrollment import deliver_next_link
from accounts.models import RequestWindow


class Command(BaseCommand):
    help = "Process pending test emails. Delivery is only enabled with the local inbox."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, *args, **options):
        if not settings.LOCAL_ACCOUNTS or not settings.EMAIL_BACKEND.endswith(
            (".locmem.EmailBackend", ".filebased.EmailBackend")
        ):
            raise CommandError("The test mail backend must be configured.")
        while True:
            while deliver_next_link():
                pass
            RequestWindow.objects.filter(expires__lte=timezone.now()).delete()
            if not options["watch"]:
                return
            sleep(1)
