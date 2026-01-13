import os
import json
import logging

from channels.generic.websocket import WebsocketConsumer
from urllib.parse import parse_qs

logger = logging.getLogger(__name__)

connected_websockets = set()

class ChatConsumer(WebsocketConsumer):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.config = self.get_config()   
        self.device = None


    def connect(self):
        try:
            self.user = None
            #判断是否通过认证
            user = self.scope["user"]
            if user is None or not user.is_authenticated:
                self.close()
            else:
                query_string = self.scope["query_string"]
                parsed_query = parse_qs(query_string.decode("utf8"))
                self.device = parsed_query.get("device", [None])[0]
                self.user = self.scope["user"]
                if not self.device:
                    self.close()
                connected_websockets.add(self.device)
                logger.info(f"connected_websockets: {connected_websockets}")
                self.accept()

                # 通过配置文件获取配置参数
                self.extract_config = self.config.get("extract_config")
                self.with_history_record = self.extract_config.get("with_history_record", True)
                self.with_speaker = self.extract_config.get("with_speaker", True)
                self.asr_process_length = 0 - self.extract_config.get("asr_process_length", 5)

        except Exception as e:
            logger.error(f"ws connection error：{e}")
            self.close()

    def disconnect(self, close_code):
        #关闭连接
        self.user = None
        connected_websockets.discard(self.device)  # 移除断开的WebSocket连接
        logger.info(f"ws disconnect: {self.device}")


    def receive(self, text_data=None, bytes_data=None):
        if text_data:
            request_data = json.loads(text_data)
            msg_event = request_data.get("event")
            msg_data = request_data.get("data")
            if msg_event == 'patient-request':
                print(f"患者请求：{msg_data}")
            elif msg_event == "item-request":
                logger.info(f"item-request: {msg_data}")
                print(f"患者请求：{msg_data}")
            elif msg_event == "asr-request":
                self.handle_asr_result(msg_data)
            elif msg_event == "extract-request":
                self.pretreat_extract(msg_data)
            elif msg_event == "heartbeat":
                self.send(
                    json.dumps(
                        {"event": "heartbeat", "data": "pong"}, ensure_ascii=False
                    )
                )

        if bytes_data:
            pass
    
    # 获取配置文件
    def get_config(self, config_path: str = f'{os.path.dirname(os.path.abspath(__file__))}/config.json') -> dict:
        with open(file=config_path, mode="r") as f:
            config = json.load(f)
        return config        

    # 处理队列监听的ASR结果
    def handle_asr_result(self, text_obj):
        pass

    # 处理语音识别结果，调用症状提取函数
    def pretreat_extract(self, extract_item=None):
        pass
    
    # 调用症状检测工具
    def handle_extract(self, text, extract_item: str = None, history: dict = None):
        pass
    
