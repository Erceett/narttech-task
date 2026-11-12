from django.contrib.postgres.operations import BtreeGistExtension
from django.db import migrations

CREATE_TSTZRANGE_WITH_GAP = """
CREATE OR REPLACE FUNCTION tstzrange_with_gap(
    lower_bound timestamptz, upper_bound timestamptz, gap interval
)
RETURNS tstzrange
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT tstzrange(lower_bound, upper_bound + gap, '[)')
$$;
"""

DROP_TSTZRANGE_WITH_GAP = """
DROP FUNCTION IF EXISTS tstzrange_with_gap(timestamptz, timestamptz, interval);
"""


class Migration(migrations.Migration):
    """Database-level building blocks used by constraints in other apps."""

    initial = True

    dependencies = []

    operations = [
        # Lets a GiST index compare plain columns (airplane_id) with `=`,
        # which the flight ExclusionConstraint needs next to the range overlap check.
        BtreeGistExtension(),
        # IMMUTABLE range helper used by the same constraint (see core/db.py).
        migrations.RunSQL(CREATE_TSTZRANGE_WITH_GAP, reverse_sql=DROP_TSTZRANGE_WITH_GAP),
    ]
