from django.contrib import admin

from core.admin_auto import auto_register

from .models import (
    DevToolsConversation,
    DevToolsMessage,
    Project,
    Workspace,
    WorkspaceMembership,
)


@admin.register(DevToolsConversation)
class DevToolsConversationAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'model', 'owner', 'created_at', 'updated_at', 'deleted_at')
    list_filter = ('deleted_at',)
    readonly_fields = ('id', 'created_at', 'updated_at')
    ordering = ('-created_at',)


@admin.register(DevToolsMessage)
class DevToolsMessageAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'conversation',
        'role',
        'timestamp',
        'tokens_input',
        'tokens_output',
        'cost_usd',
        'model_used',
    )
    list_filter = ('role',)
    search_fields = ('content',)
    readonly_fields = ('id', 'timestamp')
    ordering = ('timestamp',)


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner', 'workspace', 'github_repo', 'created_at', 'deleted_at')
    list_filter = ('workspace', 'deleted_at')
    search_fields = ('name', 'github_repo')
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-created_at',)


class WorkspaceMembershipInline(admin.TabularInline):
    model = WorkspaceMembership
    extra = 0
    fk_name = 'workspace'
    raw_id_fields = ('user', 'invited_by')


@admin.register(Workspace)
class WorkspaceAdmin(admin.ModelAdmin):
    list_display = ('name', 'slug', 'discoverable', 'join_policy', 'created_at')
    list_filter = ('discoverable', 'join_policy')
    search_fields = ('name', 'slug', 'created_by__username', 'created_by__email')
    prepopulated_fields = {'slug': ('name',)}
    inlines = (WorkspaceMembershipInline,)


# Everything above is hand-tuned and wins. This picks up the rest of the app — and
# any model added later — so the admin cannot silently fall behind the models again.
auto_register('devtools')
