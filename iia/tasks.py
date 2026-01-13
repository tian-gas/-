from celery import shared_task
from celery.result import AsyncResult
from django.utils import timezone
import logging
from django.db import transaction
from .models import RecordingFile, RoundRecord
from .services .recording_processor import ASRService, LLMService

logger = logging.getLogger(__name__)

@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def process_audio_task(self, file_id, bed_no=None, patient_id=None, template_id="default"):
    """
    ASR处理任务 - 路由到asr_queue
    确保同一时间只有一个ASR任务执行
    """
    try:
        logger.info(f"[ASR Worker] 开始处理音频文件: {file_id}")
        
        # 查找录音文件记录
        try:
            recording_file = RecordingFile.objects.get(
                file_id=file_id, 
                upload_status='completed'
            )
        except RecordingFile.DoesNotExist:
            logger.error(f"[ASR Worker] 未找到文件ID: {file_id}")
            return {
                'status': 'ASR_FAILED',
                'error': f'未找到文件ID: {file_id}',
                'file_id': file_id
            }
        except RecordingFile.MultipleObjectsReturned:
            # 处理重复文件记录
            logger.warning(f"[ASR Worker] 文件ID {file_id} 存在多条记录，取最新的一条")
            recording_file = RecordingFile.objects.filter(
                file_id=file_id, 
                upload_status='completed'
            ).order_by('-created_at').first()
        
        # 调用ASR服务进行语音转写
        try:
            asr_text = ASRService.transcribe_audio(recording_file.file_path)
            logger.info(f"[ASR Worker] ASR转写完成，文本长度: {len(asr_text)}")
            
        except Exception as e:
            logger.error(f"[ASR Worker] ASR服务调用失败: {str(e)}")
            # ASR服务失败时重试
            raise self.retry(exc=e, countdown=120)
        
        # ASR成功后，创建或更新处理记录
        try:
            with transaction.atomic():
                round_record, created = RoundRecord.objects.update_or_create(
                    recording_file=recording_file,  # 查询条件
                    defaults={  # 找到记录后要更新的字段，或创建记录时使用的字段
                        'asr_text': asr_text,
                        'process_status': 'asr_completed',
                        'bed_no': bed_no or '',
                        'patient_id': patient_id or ''
                        }
                 )
                
                if not created:
                    round_record.asr_text = asr_text
                    round_record.process_status = 'asr_completed'
                    round_record.save()
                    
        except Exception as e:
            logger.error(f"[ASR Worker] 数据库操作失败: {str(e)}")
            return {
                'status': 'ASR_FAILED',
                'error': f'数据库操作失败: {str(e)}',
                'file_id': file_id,
                'asr_text': asr_text  # 即使数据库失败也返回ASR结果
            }
        
        # ASR完成后，触发LLM处理任务
        try:
            llm_task = process_text_task.apply_async(
                args=(asr_text, file_id, bed_no, patient_id, template_id),
                queue='llm_queue',
                retry=True,
                retry_policy={
                    'max_retries': 3,
                    'interval_start': 10,
                    'interval_step': 30,
                    'interval_max': 300,
                }
            )
            
            logger.info(f"[ASR Worker] 已触发LLM任务: {llm_task.id}")
            
            return {
                'status': 'ASR_SUCCESS',
                'file_id': file_id,
                'asr_text': asr_text,
                'llm_task_id': llm_task.id,
                'message': '语音转写完成，已进入LLM处理队列'
            }
            
        except Exception as e:
            logger.error(f"[ASR Worker] 触发LLM任务失败: {str(e)}")
            # 即使LLM任务触发失败，也返回ASR成功结果
            return {
                'status': 'ASR_SUCCESS_WITH_WARNING',
                'file_id': file_id,
                'asr_text': asr_text,
                'warning': f'ASR成功但LLM任务触发失败: {str(e)}'
            }
        
    except Exception as e:
        logger.error(f"[ASR Worker] 任务执行失败: {str(e)}")
        # 任务失败时重试
        raise self.retry(exc=e, countdown=60)

@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def process_text_task(self, asr_text, file_id, bed_no=None, patient_id=None, template_id="default"):
    """
    LLM处理任务 - 路由到llm_queue
    确保同一时间只有一个LLM任务执行
    """
    try:
        logger.info(f"[LLM Worker] 开始处理文本，文件ID: {file_id}")
        
        # 验证ASR文本
        if not asr_text or len(asr_text.strip()) == 0:
            logger.warning(f"[LLM Worker] 文件ID {file_id} 的ASR文本为空")
            return {
                'status': 'LLM_FAILED',
                'error': 'ASR文本为空',
                'file_id': file_id
            }
        
        # 调用LLM服务生成结构化记录
        try:
            structured_record = LLMService.generate_round_record(
                asr_text=asr_text,
                bed_no=bed_no,
                patient_id=patient_id,
                template_id=template_id
            )
            
            logger.info(f"[LLM Worker] LLM记录生成完成")
            
        except Exception as e:
            logger.error(f"[LLM Worker] LLM服务调用失败: {str(e)}")
            raise self.retry(exc=e, countdown=120)
        
        # 安全地查询并更新数据库记录
        try:
            with transaction.atomic():
                # 使用更安全的查询方式，避免MultipleObjectsReturned
                round_record = RoundRecord.objects.filter(
                    recording_file__file_id=file_id
                ).select_related('recording_file').first()
                
                if not round_record:
                    logger.warning(f"[LLM Worker] 未找到文件ID {file_id} 对应的记录，创建新记录")
                    recording_file = RecordingFile.objects.get(file_id=file_id)
                    round_record = RoundRecord.objects.create(
                        recording_file=recording_file,
                        asr_text=asr_text,
                        record_content=structured_record.get('content', ''),
                        bed_no=structured_record.get('bedNo', bed_no or ''),
                        patient_name=structured_record.get('patientName', ''),
                        process_status='completed',
                        check_time=timezone.now(),
                        processed_at=timezone.now()
                    )
                else:
                    # 更新现有记录
                    round_record.record_content = structured_record.get('content', '')
                    round_record.bed_no = structured_record.get('bedNo', bed_no or round_record.bed_no or '')
                    round_record.patient_name = structured_record.get('patientName', round_record.patient_name or '')
                    round_record.process_status = 'completed'
                    round_record.check_time = timezone.now()
                    round_record.processed_at = timezone.now()
                    round_record.save()
                
                logger.info(f"[LLM Worker] 数据库记录更新完成，记录ID: {round_record.record_id}")
                
        except Exception as e:
            logger.error(f"[LLM Worker] 数据库操作失败: {str(e)}")
            # 即使数据库失败也返回LLM生成的内容
            return {
                'status': 'LLM_SUCCESS_WITH_WARNING',
                'record_content': structured_record.get('content', ''),
                'structured_record': structured_record,
                'warning': f'LLM生成成功但数据库操作失败: {str(e)}'
            }
        
        return {
            'status': 'LLM_SUCCESS',
            'record_id': round_record.record_id,
            'structured_record': structured_record,
            'message': '查房记录生成完成'
        }
        
    except Exception as e:
        logger.error(f"[LLM Worker] 任务执行失败: {str(e)}")
        raise self.retry(exc=e, countdown=60)

@shared_task
def query_task_status(task_id):
    """
    查询任务状态的辅助任务
    """
    try:
        task_result = AsyncResult(task_id)
        
        status_info = {
            'task_id': task_id,
            'status': task_result.status,
            'ready': task_result.ready(),
            'successful': task_result.successful() if task_result.ready() else None
        }
        
        if task_result.ready():
            if task_result.successful():
                status_info['result'] = task_result.result
            else:
                status_info['error'] = str(task_result.result)
        
        return status_info
        
    except Exception as e:
        return {
            'task_id': task_id,
            'status': 'ERROR',
            'error': f'查询任务状态失败: {str(e)}'
        }

@shared_task
def cleanup_failed_tasks(hours=24):
    """
    清理失败任务的定时任务
    """
    try:
        from datetime import timedelta
        cutoff_time = timezone.now() - timedelta(hours=hours)
        
        # 清理长时间处于处理状态的记录
        expired_records = RoundRecord.objects.filter(
            process_status__in=['processing', 'asr_completed'],
            created_at__lt=cutoff_time
        )
        
        cleanup_count = expired_records.count()
        expired_records.update(process_status='failed', processed_at=timezone.now())
        
        logger.info(f"[Cleanup] 清理了 {cleanup_count} 个过期任务记录")
        
        return {
            'status': 'CLEANUP_SUCCESS',
            'cleaned_count': cleanup_count,
            'message': f'成功清理 {cleanup_count} 个过期记录'
        }
        
    except Exception as e:
        logger.error(f"[Cleanup] 清理任务失败: {str(e)}")
        return {
            'status': 'CLEANUP_FAILED',
            'error': str(e)
        }