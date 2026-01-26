from celery import shared_task
from celery.result import AsyncResult
from django.utils import timezone
import logging
from django.db import IntegrityError, transaction
from .models import RecordingFile, RoundRecord
from .services .recording_processor import ASRService, LLMService
from .utils.arabic_change import extract_bed_and_name

logger = logging.getLogger(__name__)

@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def process_audio_task(self, file_id, bed_no=None, hospital_no=None, template_id="default"):
    """
    ASR处理任务 - 路由到asr_queue
    确保同一时间只有一个ASR任务执行
    """
    try:
        logger.info(f"[ASR Worker] 开始处理音频文件: {file_id}")
        
        # 1. 查找录音文件记录 
        try:
            recording_file = RecordingFile.objects.get(
                file_id=file_id, 
                upload_status='completed'
            )
            logger.info(f"[ASR Worker] 找到录音文件: {recording_file.original_name}")
            
        except RecordingFile.DoesNotExist:
            logger.error(f"[ASR Worker] 未找到文件ID: {file_id}")
            return {
                'status': 'ASR_FAILED',
                'error': f'未找到文件ID: {file_id}',
                'file_id': file_id
            }
        except RecordingFile.MultipleObjectsReturned:
            logger.warning(f"[ASR Worker] 文件ID {file_id} 存在多条记录，取最新的一条")
            recording_file = RecordingFile.objects.filter(
                file_id=file_id, 
                upload_status='completed'
            ).order_by('-created_at').first()
        
        # 2. 调用ASR服务进行语音转写
        try:
            asr_text = ASRService.transcribe_audio(recording_file.file_path)
            logger.info(f"[ASR Worker] ASR转写完成，文本长度: {len(asr_text)}")
            
        except Exception as e:
            logger.error(f"[ASR Worker] ASR服务调用失败: {str(e)}")
            raise self.retry(exc=e, countdown=120)  # ASR失败重试间隔较长
        
        # 3. 数据库操作 
        try:
            with transaction.atomic():
                # 使用get_or_create而不是update_or_create，避免外键问题
                round_record, created = RoundRecord.objects.get_or_create(
                    recording_file=recording_file,
                    defaults={
                        'asr_text': asr_text,
                        'process_status': 'asr_completed',
                        'bed_no': bed_no or '',
                        'hospital_no': hospital_no or '',
                        'check_time': timezone.now()  # 明确设置查房时间
                    }
                )
                
                if not created:
                    # 如果记录已存在，只更新必要字段
                    round_record.asr_text = asr_text
                    round_record.process_status = 'asr_completed'
                    round_record.updated_at = timezone.now()
                    round_record.save(update_fields=[
                        'asr_text', 'process_status', 'updated_at'
                    ])
                
                logger.info(f"[ASR Worker] 数据库操作成功，记录ID: {round_record.record_id}")
                
        except IntegrityError as e:
            # 专门处理数据库完整性错误
            logger.error(f"[ASR Worker] 数据库完整性错误: {str(e)}")
            return {
                'status': 'ASR_FAILED',
                'error': f'数据库完整性错误: {str(e)}',
                'file_id': file_id,
                'asr_text': asr_text
            }
        except Exception as e:
            logger.error(f"[ASR Worker] 数据库操作失败: {str(e)}")
            return {
                'status': 'ASR_FAILED',
                'error': f'数据库操作失败: {str(e)}',
                'file_id': file_id,
                'asr_text': asr_text
            }
        
        # 4. 触发LLM处理任务
        try:
            llm_task = process_text_task.apply_async(
                args=(asr_text, file_id, bed_no, hospital_no, template_id),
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
                'record_id': round_record.record_id,  # 返回记录ID便于查询
                'message': '语音转写完成，已进入LLM处理队列'
            }
            
        except Exception as e:
            logger.error(f"[ASR Worker] 触发LLM任务失败: {str(e)}")
            return {
                'status': 'ASR_SUCCESS_WITH_WARNING',
                'file_id': file_id,
                'asr_text': asr_text,
                'record_id': round_record.record_id,
                'warning': f'ASR成功但LLM任务触发失败: {str(e)}'
            }
        
    except Exception as e:
        logger.error(f"[ASR Worker] 任务执行失败: {str(e)}")
        raise self.retry(exc=e, countdown=60)

@shared_task(bind=True, max_retries=3, default_retry_delay=60)
def process_text_task(self, asr_text, file_id, bed_no=None, hospital_no=None, template_id="default"):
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
                hospital_no=hospital_no,
                template_id=template_id
            )
            
            logger.info(f"[LLM Worker] LLM记录生成完成")
            
        except Exception as e:
            logger.error(f"[LLM Worker] LLM服务调用失败: {str(e)}")
            raise self.retry(exc=e, countdown=120)
        record_content = structured_record.get('content', '')
        extracted_bed_no, extracted_patient_name = extract_bed_and_name(record_content)
        logger.info(f"[LLM Worker] 从LLM文本提取到 - 床号: {extracted_bed_no}, 姓名: {extracted_patient_name}")
        
        # 安全地查询并更新数据库记录
        try:
            with transaction.atomic():
                # 使用更安全的查询方式，避免MultipleObjectsReturned
                round_record = RoundRecord.objects.filter(
                    recording_file__file_id=file_id
                ).select_related('recording_file').first()
                
                # 优先级：文本提取值 > LLM返回值 > 传入值 > 原有值
                final_bed_no =  bed_no or extracted_bed_no or structured_record.get('bedNo') or ''
                final_patient_name =  extracted_patient_name or structured_record.get('patientName') or ''
                
                if not round_record:
                    logger.warning(f"[LLM Worker] 未找到文件ID {file_id} 对应的记录，创建新记录")
                    recording_file = RecordingFile.objects.get(file_id=file_id)
                    round_record = RoundRecord.objects.create(
                        recording_file=recording_file,
                        asr_text=asr_text,
                        record_content=structured_record.get('content', ''),
                        bed_no=final_bed_no,  # 确保是1-10000的阿拉伯数字
                        patient_name=final_patient_name,
                        process_status='completed',
                        check_time=timezone.now(),
                        processed_at=timezone.now()
                    )
                else:
                    # 更新现有记录
                    round_record.record_content = structured_record.get('content', '')
                    round_record.bed_no = final_bed_no  # 确保是1-10000的阿拉伯数字
                    round_record.patient_name = final_patient_name or round_record.patient_name or 'NULL'
                    round_record.process_status = 'completed'
                    round_record.check_time = timezone.now()
                    round_record.processed_at = timezone.now()
                    round_record.save()
                
                logger.info(f"[LLM Worker] 数据库记录更新完成，记录ID: {round_record.record_id}")
                logger.info(f"[LLM Worker] 最终入库信息 - 床号: {final_bed_no}, 姓名: {final_patient_name}")
                
        except Exception as e:
            logger.error(f"[LLM Worker] 数据库操作失败: {str(e)}")
            # 即使数据库失败也返回LLM生成的内容
            return {
                'status': 'LLM_SUCCESS_WITH_WARNING',
                'record_content': structured_record.get('content', ''),
                'structured_record': structured_record,
                # 'extracted_bed_no': extracted_bed_no,
                # 'extracted_patient_name': extracted_patient_name,
                'warning': f'LLM生成成功但数据库操作失败: {str(e)}'
            }
        
        return {
            'status': 'LLM_SUCCESS',
            'record_id': round_record.record_id,
            'structured_record': structured_record,
            # 'extracted_bed_no': extracted_bed_no,
            # 'extracted_patient_name': extracted_patient_name,
            'message': '查房记录生成完成'
        }
        
    except Exception as e:
        logger.error(f"[LLM Worker] 任务执行失败: {str(e)}")
        raise self.retry(exc=e, countdown=60)

@shared_task(bind=True, queue='llm_queue', max_retries=3) # 指定 llm_queue
def regenerate_record_task(self, record_id, custom_prompt=None, template_id=None):
    """
    重新生成查房记录任务 - 路由到 llm_queue
    与 process_text_task 共享同一个Worker，确保LLM调用串行化
    """
    try:
        logger.info(f"[LLM Worker] 开始重新生成记录: {record_id}")

        # 1. 查找原始记录
        try:
            original_record = RoundRecord.objects.get(record_id=record_id)
        except RoundRecord.DoesNotExist:
            logger.error(f"[LLM Worker] 重新生成失败，未找到记录: {record_id}")
            return {
                'status': 'REGENERATE_FAILED',
                'error': f'未找到记录ID: {record_id}'
            }

        # 2. 调用现有的 LLMService.regenerate_round_record 方法
        regenerated_content = LLMService.regenerate_round_record(
            original_asr_text=original_record.asr_text,
            original_content=original_record.record_content,
            custom_prompt=custom_prompt,
            template_id=template_id
        )

        # 3. 更新数据库中的记录内容
        original_record.record_content = regenerated_content
        original_record.regenerated_at = timezone.now() # 可添加一个记录重生成时间的字段
        # 可选：更新处理状态或其他字段
        # original_record.process_status = 'regenerated'
        original_record.save()

        logger.info(f"[LLM Worker] 记录重新生成完成: {record_id}")
        return {
            'status': 'REGENERATE_SUCCESS',
            'newRecordId': record_id,
            'newContent': regenerated_content,
            'message': '查房记录重新生成完成'
        }

    except Exception as e:
        logger.error(f"[LLM Worker] 记录重新生成失败: {str(e)}")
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