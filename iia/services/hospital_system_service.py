import requests
import json
import logging
from django.conf import settings

logger = logging.getLogger(__name__)

class HospitalSystemService:
    """住院系统服务"""
    
    # 住院系统API配置（应从settings或环境变量读取）
    HOSPITAL_SYSTEM_CONFIG = {
        'base_url': getattr(settings, 'HOSPITAL_SYSTEM_BASE_URL', 'http://192.168.0.10:8080'),
        'timeout': 30,
        'api_key': getattr(settings, 'HOSPITAL_SYSTEM_API_KEY', 'default_key')
    }
    
    @staticmethod
    def write_round_record_to_hospital(record_data: dict, hospital_sys_code: str) -> dict:
        """
        将查房记录写入住院系统
        
        Args:
            record_data: 查房记录数据
            hospital_sys_code: 住院系统编码
            
        Returns:
            dict: 写入结果
        """
        try:
            # 构建住院系统API URL
            write_url = f"{HospitalSystemService.HOSPITAL_SYSTEM_CONFIG['base_url']}/api/medical/records"
            
            # 准备请求头
            headers = {
                'Content-Type': 'application/json',
                'Authorization': f'Bearer {HospitalSystemService.HOSPITAL_SYSTEM_CONFIG["api_key"]}',
                'X-Hospital-Code': hospital_sys_code
            }
            
            # 构建住院系统所需的数据格式
            hospital_payload = HospitalSystemService._build_hospital_payload(record_data)
            
            logger.info(f"开始写入住院系统: {record_data.get('record_id')}")
            
            # 发送请求到住院系统
            response = requests.post(
                write_url,
                json=hospital_payload,
                headers=headers,
                timeout=HospitalSystemService.HOSPITAL_SYSTEM_CONFIG['timeout']
            )
            
            if response.status_code == 200:
                result = response.json()
                logger.info(f"住院系统写入成功: {result.get('record_no', '未知')}")
                return {
                    'write_status': 1,  # 成功
                    'hospital_record_no': result.get('record_no'),
                    'message': '写入住院系统成功'
                }
            elif response.status_code == 202:
                # 202表示异步处理，需要确认
                result = response.json()
                logger.info(f"住院系统异步处理中: {result.get('task_id', '未知')}")
                return {
                    'write_status': 2,  # 待确认
                    'hospital_record_no': result.get('task_id'),
                    'message': '记录已提交，等待系统处理'
                }
            else:
                error_msg = f"住院系统错误: {response.status_code} - {response.text}"
                logger.error(error_msg)
                raise Exception(error_msg)
                
        except requests.exceptions.Timeout:
            error_msg = "住院系统连接超时"
            logger.error(error_msg)
            raise Exception(error_msg)
        except requests.exceptions.ConnectionError:
            error_msg = "无法连接到住院系统"
            logger.error(error_msg)
            raise Exception(error_msg)
        except Exception as e:
            logger.error(f"住院系统写入失败: {str(e)}")
            raise Exception(f"住院系统对接失败: {str(e)}")
    
    @staticmethod
    def _build_hospital_payload(record_data: dict) -> dict:
        """
        构建住院系统所需的数据格式
        
        Args:
            record_data: 原始查房记录数据
            
        Returns:
            dict: 住院系统格式的数据
        """
        # 根据实际住院系统接口文档调整此格式
        return {
            "record_type": "ROUND_RECORD",
            "patient_info": {
                "patient_id": record_data.get('patient_id'),
                "patient_name": record_data.get('patient_name'),
                "bed_no": record_data.get('bed_no')
            },
            "medical_record": {
                "record_time": record_data.get('check_time'),
                "content": record_data.get('record_content'),
                "doctor_id": record_data.get('doctor_id'),
                "doctor_name": record_data.get('doctor_name')
            },
            "vital_signs": HospitalSystemService._extract_vital_signs(record_data.get('record_content', '')),
            "treatment_plan": HospitalSystemService._extract_treatment_plan(record_data.get('record_content', ''))
        }
    
    @staticmethod
    def _extract_vital_signs(content: str) -> dict:
        """从记录内容中提取生命体征信息（示例实现）"""
        # 这里可以根据实际业务逻辑实现更复杂的信息提取
        # 目前返回空字典，实际应根据住院系统要求实现
        return {}
    
    @staticmethod
    def _extract_treatment_plan(content: str) -> dict:
        """从记录内容中提取治疗方案信息（示例实现）"""
        # 这里可以根据实际业务逻辑实现更复杂的信息提取
        return {
            "description": content[:500]  # 简化的实现
        }
    
    @staticmethod
    def confirm_write_status(task_id: str) -> dict:
        """
        确认异步写入状态
        
        Args:
            task_id: 任务ID
            
        Returns:
            dict: 确认结果
        """
        try:
            confirm_url = f"{HospitalSystemService.HOSPITAL_SYSTEM_CONFIG['base_url']}/api/tasks/{task_id}"
            
            headers = {
                'Authorization': f'Bearer {HospitalSystemService.HOSPITAL_SYSTEM_CONFIG["api_key"]}'
            }
            
            response = requests.get(confirm_url, headers=headers, timeout=30)
            
            if response.status_code == 200:
                result = response.json()
                if result.get('status') == 'completed':
                    return {
                        'write_status': 1,
                        'hospital_record_no': result.get('record_no'),
                        'message': '写入确认完成'
                    }
                else:
                    return {
                        'write_status': 2,
                        'hospital_record_no': task_id,
                        'message': '处理中，请稍后确认'
                    }
            else:
                raise Exception(f"状态确认失败: {response.status_code}")
                
        except Exception as e:
            logger.error(f"写入状态确认失败: {str(e)}")
            raise Exception(f"状态确认失败: {str(e)}")