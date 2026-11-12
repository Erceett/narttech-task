import django_filters
from django import forms
from django.core.exceptions import ValidationError

TRUE_VALUES = {"true", "1"}
FALSE_VALUES = {"false", "0"}


class StrictBooleanField(forms.Field):
    """
    Accepts true/false (any letter case) and 1/0; rejects anything else.

    django-filter's BooleanFilter silently ignores unknown values, so a typo such
    as ?status=abc would return every row instead of an error.
    """

    def to_python(self, value):
        if value in (None, ""):
            return None
        normalized = str(value).strip().lower()
        if normalized in TRUE_VALUES:
            return True
        if normalized in FALSE_VALUES:
            return False
        raise ValidationError("Enter true or false.", code="invalid")


class StrictBooleanFilter(django_filters.Filter):
    field_class = StrictBooleanField
