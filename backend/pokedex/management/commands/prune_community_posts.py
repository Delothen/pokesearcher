from django.core.management.base import BaseCommand

from pokedex.models import SharedTeam, Team


class Command(BaseCommand):
    help = (
        "List Community posts whose owner no longer has a saved team linked "
        "to them. Posts from deleted accounts are kept. Dry run unless "
        "--delete is given."
    )

    def add_arguments(self, parser):
        parser.add_argument("--delete", action="store_true",
                            help="Actually delete the orphaned posts.")

    def handle(self, *args, **opts):
        linked = set(
            Team.objects.exclude(community_code="")
            .values_list("community_code", flat=True))
        orphans = [
            s for s in SharedTeam.objects.filter(
                community=True, user__isnull=False)
            if s.code not in linked
        ]
        for s in orphans:
            self.stdout.write(
                f"{s.code}  {s.owner_name}  {s.name!r}  "
                f"game={s.game!r}  {s.created:%Y-%m-%d}")
        self.stdout.write(f"{len(orphans)} orphaned post(s).")
        if opts["delete"]:
            for s in orphans:
                s.delete()
            self.stdout.write(self.style.SUCCESS("Deleted."))
        else:
            self.stdout.write("Dry run. Re-run with --delete to remove them.")
