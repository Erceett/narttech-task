from django.contrib import admin


class ReadOnlyModelAdmin(admin.ModelAdmin):
    """
    Admin pages are for browsing only. Writes must go through the API, because
    the admin would bypass the service layer (locks, counters, business rules).
    """

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
