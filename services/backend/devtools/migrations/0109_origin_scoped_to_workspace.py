"""A site origin is a workspace boundary, always — and that is what lets wildcards exist.

WHAT CHANGES. `unique_public_origin` (one holder for a public origin across all of Varic) and
`unique_private_origin_per_scope` (private origins per workspace) collapse into one
`unique_origin_per_scope`. Every claim is now scoped, whatever the host.

WHY, in the order the reasons actually weigh:

  * IT UNBLOCKS WILDCARDS. `https://*.example.com` under a GLOBAL rule is a land-grab — whoever
    asked first for `*.vercel.app`, `*.pages.dev` or `*.github.io` would receive every other
    customer's preview deploys that nobody had claimed exactly. Nothing in this repo can tell
    a shared host from a domain the claimant owns: there is no public suffix list, and a
    hand-kept denylist of shared hosts passes silently the day the next one launches.
  * IT COSTS NO TENANCY. Global uniqueness was never the boundary. `resolve_origin` applies
    `Project.access_q` before it looks at a single row, so a claim has only ever been
    reachable by its own workspace's members. What uniqueness bought was a claim on a NAME
    across Varic — and what that cost was squatting: one account permanently denying a domain
    to the customer who owns it.
  * IT SIMPLIFIES THE REFUSAL. A 409 can now only come from the caller's OWN workspace, so
    "already claimed by another Varic workspace" is close to unreachable — see
    `origin_claim.conflict`.

SAFE TO APPLY. The new constraint is strictly weaker than the pair it replaces: any row set
that satisfied `unique_public_origin` also satisfies per-scope uniqueness (a global unique is
a per-scope unique and then some), and the private constraint IS the new one restricted to
private rows. So no existing row can violate it and no data migration is needed.

REVERSIBLE ONLY WHILE THE DATA HAS NOT MOVED ON. Django reverses these three from migration
state without help, so `migrate devtools 0108` restores the old pair — but it re-imposes a
GLOBAL unique on public origins, and that will fail the moment two workspaces have both
claimed one. That is exactly the thing this migration set out to allow, so the failure is the
honest outcome: reversing would have to drop somebody's claim, and a migration must never
pick which customer loses.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('devtools', '0108_branch_collision')]

    operations = [
        migrations.RemoveConstraint(
            model_name='projectsiteorigin', name='unique_public_origin'
        ),
        migrations.RemoveConstraint(
            model_name='projectsiteorigin', name='unique_private_origin_per_scope'
        ),
        migrations.AddConstraint(
            model_name='projectsiteorigin',
            constraint=models.UniqueConstraint(
                fields=['scope_key', 'origin'], name='unique_origin_per_scope'
            ),
        ),
    ]

