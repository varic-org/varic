"""Drop `ProjectKnowledge.provenance`. It was write-only from the day it was added.

Every row ever written carried the same value, and NOTHING read it back — not a filter, not a
branch, not a rendered line. `status` already carries the only distinction that acts: `blessed`
entries are injected, `proposed` and `retired` are not. The column's stated purpose was a v2
that would let the system draft entries (`drafted:<source>`); that v2 does not exist, and a
column with no reader is not a head start, it is a migration every time the word inside it
changes — which is exactly what 0118 was.

0118 renamed the value in this column one commit earlier. It stays in the graph: it is applied
history, a database at 0117 still runs it first while the column exists, and a migration that
has run cannot be unwritten. This one removes what it renamed.

Cheap to reverse: `AddField` restores the column with its default, and the old values are not
recoverable because nothing depended on them. Should v2 arrive, add it back WITH a reader.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [('devtools', '0118_knowledge_provenance_maintainer')]

    operations = [
        migrations.RemoveField(model_name='projectknowledge', name='provenance'),
    ]

    # The reverse is generated from RemoveField automatically (it re-adds the field with the
    # declared default), so this migration is reversible without a hand-written backwards().
