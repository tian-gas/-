from django.contrib import admin

# Register your models here
from django.contrib import admin
from .models import RoundRecord,PatientInformation,RecordingFile

@admin.register(RoundRecord)
class RoundRecordAdmin(admin.ModelAdmin):
    # 列表页展示的字段（包含时间字段）
    list_display = ["record_id", "patient_name", "status","check_time"]
    # 可搜索字段
    search_fields = ["name"]
    # 按时间筛选
    list_filter = ["created_at", "updated_at"]
    # 只读字段（时间字段不允许手动修改）
    readonly_fields = ["created_at", "updated_at"]

@admin.register(PatientInformation)
class PatientInformation(admin.ModelAdmin):
    list_display = ["name","hospital_no"]

@admin.register(RecordingFile)
class RecordingFile(admin.ModelAdmin):
    list_display = ["file_id","original_name"]