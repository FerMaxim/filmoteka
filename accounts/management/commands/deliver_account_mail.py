from time import sleep

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.enrollment import (
    deliver_next_link,
    prune_expired_email_changes,
    prune_unconfirmed_identities,
)
from accounts.models import RequestWindow


class Command(BaseCommand):
    help = "Process queued account email using the configured backend."

    def add_arguments(self, parser):
        parser.add_argument("--watch", action="store_true")

    def handle(self, *args, **options):
        if not settings.ACCOUNT_MAIL_ENABLED:
            raise CommandError("Account mail is disabled.")
        while True:
            while deliver_next_link():
                pass
            prune_expired_email_changes()
            prune_unconfirmed_identities()
            RequestWindow.objects.filter(expires__lte=timezone.now()).delete()
            if not options["watch"]:
                return
            sleep(1)
