from iia.tasks import regenerate_record_task
import logging
logger = logging.getLogger(__name__)


class RecordRegenerator:
    """查房记录重新生成器"""

    @staticmethod
    def regenerate_record(original_record, custom_prompt=None, template_id=None):
        """
        重新生成查房记录 - 提交到LLM任务队列

        Args:
            original_record: 原始查房记录实例
            custom_prompt: 自定义提示词
            template_id: 模板ID

        Returns:
            dict: 包含任务ID的响应
        """
        try:
            logger.info(f"提交记录重新生成任务到LLM队列: {original_record.record_id}")

            # 异步调用重新生成任务，提交到 llm_queue
            async_result = regenerate_record_task.delay(
                record_id=original_record.record_id,
                custom_prompt=custom_prompt,
                template_id=template_id
            )

            return {
                "taskId": async_result.id,
                "recordId": original_record.record_id,
                "status": "queued",
                "message": "记录重新生成任务已提交至处理队列"
            }

        except Exception as e:
            logger.error(f"提交重新生成任务失败: {str(e)}")
            return {
                "taskId": None,
                "recordId": original_record.record_id,
                "status": "failed",
                "error": str(e)
            }