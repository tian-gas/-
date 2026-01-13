from django.contrib import admin
from chat.models import APIKey, MedicalRecord, Conversation, Message

admin.site.register(APIKey)
admin.site.register(MedicalRecord)

@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "user", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__username",)
    ordering = ("-created_at",)


@admin.register(Message)
class ConversationMessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "role", "content_preview", "created_at")
    list_filter = ("role", "created_at")
    search_fields = ("content", "conversation__id")
    ordering = ("-created_at",)

    def content_preview(self, obj):
        return obj.content[:50] + ("..." if len(obj.content) > 50 else "")
    content_preview.short_description = "内容预览"

