import requests
import json
from django.conf import settings
from django.utils import timezone
import logging

logger = logging.getLogger(__name__)

class ASRService:
    """语音识别服务"""
    
    ASR_BASE_URL = "http://192.168.0.5:8808/v1"
    
    @staticmethod
    def transcribe_audio(file_path: str) -> str:
        """
        调用ASR接口将音频文件转换为文本
        
        Args:
            file_path: 音频文件路径
            
        Returns:
            str: 转写后的文本
        """
        try:
            asr_url = f"{ASRService.ASR_BASE_URL}/speech_to_text"
            
            # 读取音频文件并发送到ASR服务
            with open(file_path, 'rb') as audio_file:
                files = {'audio': audio_file}
                data = {'model': 'zlstt_v1'}  # 根据实际模型名称调整
                
                response = requests.post(asr_url, files=files, data=data, timeout=60)
                
                if response.status_code != 200:
                    raise Exception(f"ASR服务错误: {response.status_code} - {response.text}")
                
                result = response.json()
                
                # 解析响应结果
                text = result.get('text', '') or result.get('data', {}).get('text', '')
                
                if not text:
                    raise Exception("ASR服务返回空文本")
                
                return text
                
        except Exception as e:
            logger.error(f"ASR转写失败: {str(e)}")
            raise Exception(f"语音识别失败: {str(e)}")

class LLMService:
    """大语言模型服务"""
    
    LLM_BASE_URL = "http://192.168.0.5:8808/v1"
     # 模板映射字典
    _RECORD_TEMPLATES = {
        # 默认模板：生成全面、规范的查房记录
        "default": {
            "system_prompt": """你是一名专业的住院医师，负责根据医患对话语音转写内容生成规范的查房记录。
                                你的输出必须是最终的查房记录文本，不允许包含任何分析、思考、解释或说明。
                                请严格按照医疗文书规范，生成一段完整、连贯、专业的查房记录。""",
        },
        # 详细用药模板：重点突出药物治疗方案
        "detailed_medication": {
            "system_prompt": "你是一名专注用药记录的临床药师，请重点梳理患者的用药方案、剂量、给药途径、用药时间和用药指导。",
            # "user_instruction": "请重点记录患者的药物治疗方案。"
        },
        # 重症监护模板：适用于危重患者，强调生命体征和监护要点
        "icu_focus": {
            "system_prompt": "你是一名重症监护室医生，请重点关注患者的生命体征、器官功能支持、液体平衡和监护参数变化。",
            # "user_instruction": "请生成一份重症监护查房记录。"
        },
        # 简洁摘要模板：生成精炼的核心信息总结
        "brief_summary": {
            "system_prompt": "你是一名擅长总结的医生，请用最精炼的语言概括患者的核心情况、主要问题和下一步计划。",
            # "user_instruction": "请用简洁的语言概括患者情况。"
        },
        # 出院指导模板：侧重出院计划和患者教育
        "discharge_planning": {
            "system_prompt": "你是一名负责患者出院规划的医生，请重点记录出院标准、出院后用药、随访计划和健康指导。",
            # "user_instruction": "请重点制定患者的出院计划和指导。"
        }
    }
    
    @staticmethod
    def generate_round_record(asr_text: str, bed_no: str = None, patient_id: str = None,template_id: str = None) -> dict:
        """
        调用大模型生成结构化查房记录
        
        Args:
            asr_text: 语音转写文本
            bed_no: 床号
            patient_id: 患者ID
            
        Returns:
            dict: 结构化查房记录
        """
        try:
            llm_url = f"{LLMService.LLM_BASE_URL}/chat/completions"
            
            # 构建系统提示词
            template = LLMService._RECORD_TEMPLATES.get(template_id, LLMService._RECORD_TEMPLATES["default"])
            system_prompt_content = template["system_prompt"]  # 提取字符串
            # user_instruction = template["user_instruction"]   # 提取字符串
            # 构建用户输入
            user_input = f"""
请根据以下医患对话语音转写文本，生成一份专业的查房记录：

{asr_text}
输出要求：
1. 只输出查房记录正文，不输出任何 JSON、字段、格式说明或思考内容。
2. 记录内容必须包含：床号、患者姓名、性别、年龄、住院号、查房时间、生命体征、精神状态、饮食睡眠情况、诊疗措施、后续计划。
3. 若语音中没有提供某些信息，请用“未知”或“未提及”代替。
4. 查房时间统一使用当前日期，格式为：YYYY-MM-DD HH:MM。
5. 语言必须专业、流畅、符合医疗文书规范。


请直接输出最终的查房记录文本：
"""
            if bed_no:
                user_input += f"已知床号: {bed_no}\n"
            if patient_id:
                user_input += f"患者ID: {patient_id}\n"
            if template_id and template_id != "default":  
                user_input += f"请遵循{template_id}模板的要求进行生成。\n"
            
            # 准备请求数据
            payload = {
                "model": "zllm_v1_m",  # 根据实际模型名称调整
                "messages": [
                    {"role": "system", "content":system_prompt_content},
                    {"role": "user", "content": user_input}
                ],
                "temperature": 0.7,
                "max_tokens": 1000,
                "stream": False
            }
            
            headers = {
                "Content-Type": "application/json"
            }
            
            response = requests.post(llm_url, json=payload, headers=headers, timeout=60)
            
            if response.status_code != 200:
                raise Exception(f"LLM服务错误: {response.status_code} - {response.text}")
            
            result = response.json()
            
            # 提取生成的文本
            choices = result.get("choices", [])
            if choices and len(choices) > 0:
                message = choices[0].get("message", {})
                llm_output = message.get("content", "")
            else:
                llm_output = ""
            
            # 解析JSON响应或创建默认结构
            try:
                structured_data = json.loads(llm_output)
            except json.JSONDecodeError:
                # 如果返回的不是JSON，创建基本结构
                structured_data = {
                    "bedNo": bed_no or "未知",
                    "patientName": "未知患者",
                    "content": llm_output or "未能生成详细的查房记录",
                    "checkTime": timezone.now().strftime("%Y-%m-%d %H:%M:%S")
                }
            
            return structured_data
            
        except Exception as e:
            logger.error(f"LLM记录生成失败: {str(e)}")
            raise Exception(f"智能记录生成失败: {str(e)}")
        

    @staticmethod
    def regenerate_round_record(original_asr_text: str, original_content: str = None, 
                               custom_prompt: str = None, template_id: str = None) -> str:
        """
        重新生成查房记录内容
        
        Args:
            original_asr_text: 原始ASR转写文本
            original_content: 原始查房记录内容（可选）
            custom_prompt: 自定义提示词
            template_id: 模板ID
            
        Returns:
            str: 重新生成的查房记录内容
        """
        try:
            llm_url = f"{LLMService.LLM_BASE_URL}/chat/completions"
            
            # 构建系统提示词
            template = LLMService._RECORD_TEMPLATES.get(template_id, LLMService._RECORD_TEMPLATES["default"])
            system_prompt_content = template["system_prompt"]  # 提取字符串
            
            # 构建用户输入
            user_input = f"""请根据以下原始信息重新生成查房记录：

原始语音转写文本：
{original_asr_text}
输出要求：
1. 只输出查房记录正文，不输出任何 JSON、字段、格式说明或思考内容。
2. 记录内容必须包含：床号、患者姓名、性别、年龄、住院号、查房时间、生命体征、精神状态、饮食睡眠情况、诊疗措施、后续计划。
3. 若语音中没有提供某些信息，请用“未知”或“未提及”代替。
4. 查房时间统一使用当前日期，格式为：YYYY-MM-DD HH:MM。
5. 语言必须专业、流畅、符合医疗文书规范。
"""
            if original_content:
                user_input += f"""原始查房记录内容：
{original_content}

"""
            
            if custom_prompt:
                user_input += f"""用户自定义要求：
{custom_prompt}

"""
            
            if template_id:
                user_input += f"""使用模板：{template_id}

"""
            
            user_input += """请生成一份更加专业、详细且符合医疗规范的查房记录。"""
            
            # 准备请求数据
            payload = {
                "model": "zllm_v1_m",
                "messages": [
                    {"role": "system", "content": system_prompt_content},
                    {"role": "user", "content": user_input}
                ],
                "temperature": 0.7,
                "max_tokens": 1500,  # 增加token限制以生成更详细内容
                "stream": False
            }
            
            headers = {"Content-Type": "application/json"}
            
            response = requests.post(llm_url, json=payload, headers=headers, timeout=120)
            
            if response.status_code != 200:
                raise Exception(f"LLM服务错误: {response.status_code} - {response.text}")
            
            result = response.json()
            
            # 提取生成的文本
            choices = result.get("choices", [])
            if choices and len(choices) > 0:
                message = choices[0].get("message", {})
                regenerated_content = message.get("content", "")
            else:
                regenerated_content = ""
            
            if not regenerated_content:
                raise Exception("大模型返回空内容")
            
            return regenerated_content
            
        except Exception as e:
            logger.error(f"记录重新生成失败: {str(e)}")
            raise Exception(f"智能重新生成失败: {str(e)}")




class RecordRegenerator:
    """查房记录重新生成器"""
    
    @staticmethod
    def regenerate_record(original_record, custom_prompt=None, template_id=None):
        """
        重新生成查房记录
        
        Args:
            original_record: 原始查房记录实例
            custom_prompt: 自定义提示词
            template_id: 模板ID
            
        Returns:
            dict: 重新生成结果
        """
        try:
            logger.info(f"开始重新生成记录: {original_record.record_id}")
            
            # 调用LLM服务重新生成内容
            regenerated_content = LLMService.regenerate_round_record(
                original_asr_text=original_record.asr_text,
                original_content=original_record.record_content,
                custom_prompt=custom_prompt,
                template_id=template_id
            )
            
            logger.info("记录重新生成完成")
            
            return {
                "regeneratedContent": regenerated_content,
                "status": "success"
            }
            
        except Exception as e:
            logger.error(f"记录重新生成失败: {str(e)}")
            return {
                "regeneratedContent": "",
                "status": "failed",
                "error": str(e)
            }

class RecordingProcessor:
    """录音文件处理器"""
    
    @staticmethod
    def process_recording(recording_file, bed_no=None, patient_id=None):
        """
        完整的录音处理流程
        
        Args:
            recording_file: RecordingFile实例
            bed_no: 床号
            patient_id: 患者ID
            
        Returns:
            dict: 处理结果
        """
        try:
            # 1. ASR语音转写
            logger.info(f"开始ASR转写文件: {recording_file.file_id}")
            asr_text = ASRService.transcribe_audio(recording_file.file_path)
            logger.info(f"ASR转写完成: {asr_text[:100]}...")
            
            # 2. LLM生成结构化记录
            logger.info("开始LLM生成查房记录")
            structured_record = LLMService.generate_round_record(
                asr_text=asr_text,
                bed_no=bed_no,
                patient_id=patient_id
            )
            logger.info("LLM记录生成完成")
            
            return {
                "asrText": asr_text,
                "structuredRecord": structured_record,
                "status": "success"
            }
            
        except Exception as e:
            logger.error(f"录音处理失败: {str(e)}")
            return {
                "asrText": "",
                "structuredRecord": {},
                "status": "failed",
                "error": str(e)
            }