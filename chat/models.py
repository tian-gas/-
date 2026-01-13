import uuid
from django.db import models
from django.contrib.auth.models import User
from django.conf import settings
from django.utils import timezone

class APIKey(models.Model):
    """
    API Key
    """

    user = models.ForeignKey(to=User, on_delete=models.CASCADE)
    key = models.CharField(verbose_name="api_key", max_length=35, unique=True)
    description = models.TextField(
        verbose_name="描述", max_length=1000, null=True, blank=True
    )
    is_deleted = models.BooleanField(verbose_name="是否已删除", default=False)
    deleted_at = models.DateTimeField(verbose_name="删除时间", null=True, blank=True)
    created_at = models.DateTimeField(verbose_name="创建时间", auto_now_add=True)

    def __str__(self) -> str:
        return self.key

    class Meta:
        verbose_name = "API Key"
        verbose_name_plural = "API Key"


class MedicalRecord(models.Model):
    doctor = models.ForeignKey(User, on_delete=models.CASCADE)
    patient_id = models.CharField(verbose_name="就诊ID", max_length=32)
    name = models.CharField(verbose_name="姓名", max_length=100)
    gender = models.CharField(verbose_name="性别", max_length=10, null=True, blank=True)
    age = models.CharField(verbose_name="年龄", max_length=10, null=True, blank=True)
    idcard = models.CharField(verbose_name="身份证号", max_length=18, null=True, blank=True)
    phone = models.CharField(verbose_name="电话", max_length=15, null=True, blank=True)
    address = models.CharField(verbose_name="地址", max_length=255, null=True, blank=True)
    career = models.CharField(verbose_name="职业", max_length=255, null=True, blank=True)
    workplace = models.CharField(verbose_name="工作单位", max_length=255, null=True, blank=True)
    chat_record = models.JSONField(verbose_name="对话记录", null=True, blank=True)
    medical_record = models.JSONField(verbose_name="病历记录", null=True, blank=True)
    chat_record_item = models.JSONField(verbose_name="对话记录_分项", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.patient_id}-{self.name}-{str(self.created_at)}"
    class Meta:
        verbose_name = "病历表"
        verbose_name_plural = "病历表"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.chat_record:  # 如果未设置，初始化
            self.chat_record = []

class KnowledgeDocument(models.Model):
    """知识库文档/段落"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=512)
    content = models.TextField()
    metadata = models.JSONField(default=dict)   # 来源、标签等
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

class Conversation(models.Model):
    """会话元信息"""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    patient_id = models.CharField(max_length=128, null=True, blank=True)
    title = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    last_activity = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)

class Message(models.Model):
    """单条对话消息"""
    ROLE_CHOICES = (('user','user'), ('assistant','assistant'), ('system','system'))
    conversation = models.ForeignKey(Conversation, related_name='messages', on_delete=models.CASCADE)
    role = models.CharField(max_length=16, choices=ROLE_CHOICES)
    content = models.TextField()
    meta = models.JSONField(default=dict, null=True, blank=True)  # 存储 use_kb / deep_think 等
    created_at = models.DateTimeField(default=timezone.now)

class RetrievalLog(models.Model):
    """知识库检索日志"""
    conversation = models.ForeignKey(Conversation, null=True, on_delete=models.SET_NULL)
    query = models.TextField()
    retrieved_doc_ids = models.JSONField(default=list)
    retrieved_snippets = models.JSONField(default=list)
    created_at = models.DateTimeField(default=timezone.now)