from django.contrib import admin

from apps.messaging.models import (
    Conversation,
    ConversationMember,
    Message,
    MessageAttachment,
    MessageReaction,
    MessageReceipt,
)


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "type", "title", "last_message_at", "created_at")
    list_filter = ("type",)
    search_fields = ("title",)
    readonly_fields = ("created_at", "updated_at", "last_message_at")


@admin.register(ConversationMember)
class ConversationMemberAdmin(ReadOnlyAdmin):
    list_display = ("conversation", "user", "is_active", "last_read_at", "left_at")
    list_filter = ("is_active", "muted")
    search_fields = ("user__email",)


@admin.register(Message)
class MessageAdmin(ReadOnlyAdmin):
    list_display = ("id", "conversation", "sender", "status", "created_at", "deleted_at")
    list_filter = ("status",)
    search_fields = ("sender__email",)


@admin.register(MessageAttachment)
class MessageAttachmentAdmin(ReadOnlyAdmin):
    list_display = ("message", "filename", "content_type", "size_bytes")
    search_fields = ("filename",)


@admin.register(MessageReaction)
class MessageReactionAdmin(ReadOnlyAdmin):
    list_display = ("message", "user", "emoji", "created_at")


@admin.register(MessageReceipt)
class MessageReceiptAdmin(ReadOnlyAdmin):
    list_display = ("message", "user", "delivered_at", "read_at")
