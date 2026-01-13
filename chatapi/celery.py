import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'chatapi.settings')

app = Celery('chatapi')

# 从Django设置中加载配置
app.config_from_object('django.conf:settings', namespace='CELERY')

# 配置任务路由
app.conf.task_routes = {
    'iia.tasks.process_audio_task': {'queue': 'asr_queue'},
    'iia.tasks.process_text_task': {'queue': 'llm_queue'},
}

app.autodiscover_tasks()