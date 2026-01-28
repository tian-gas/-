import re

def chinese_to_arabic(chinese_num):
        """
        将中文数字（一 ~ 一万）转换为阿拉伯数字字符串
        支持：十、十一、一百、一百零一、一千二百三十四、一万 等格式
        """
        if not chinese_num:
            return None
        
        # 基础数字映射
        num_map = {
            '零': 0, '一': 1, '二': 2, '三': 3, '四': 4,
            '五': 5, '六': 6, '七': 7, '八': 8, '九': 9
        }
        # 单位映射（万以下）
        unit_map = {
            '十': 10, '百': 100, '千': 1000, '万': 10000
        }
        
        # 特殊处理：直接匹配的简单数字
        if chinese_num in num_map:
            return str(num_map[chinese_num])
        # 特殊处理：一万
        if chinese_num == '一万':
            return '10000'
        
        result = 0  # 最终结果
        temp = 0    # 临时存储当前段位的数值（如：千、百、十段）
        prev_unit = 0  # 记录上一个单位，处理连续单位的情况
        
        for char in chinese_num:
            if char in num_map:
                # 普通数字
                temp = num_map[char]
            elif char in unit_map:
                # 单位
                unit = unit_map[char]
                # 处理"十"开头的情况（如：十→10，十二→12）
                if temp == 0 and unit == 10:
                    temp = 1
                # 累加当前段位到结果
                result += temp * unit
                # 重置临时值
                temp = 0
                prev_unit = unit
        
        # 处理末尾的个位数字（如：一百二十三 → 100+20+3）
        result += temp
        
        # 边界检查：确保结果在1-10000范围内
        if 1 <= result <= 10000:
            return str(result)
        else:
            return None


# 定义文本解析函数，提取床号和姓名，并将中文床号转为阿拉伯数字
def extract_bed_and_name(text):
    """
    从查房记录文本中提取床号和患者姓名
    床号统一转换为1-10000范围内的阿拉伯数字格式
    支持两种格式：
    1. 带前缀：床号：三床，患者姓名：张三
    2. 无前缀：05床张三 / 十二床李四
    """
    if not text:
        return None, None
    
    bed_number = None
    patient_name = None

    # ========== 主规则：匹配带「床号：」「患者姓名：」的格式 ==========
    # 匹配床号（支持中文数字、阿拉伯数字、"床"后缀，兼容全角/半角冒号）
    bed_pattern = re.compile(r'床号[:：]\s*([一二三四五六七八九十百千万\d]+)床', re.IGNORECASE)
    # 匹配患者姓名（支持中文姓名，排除特殊字符）
    name_pattern = re.compile(r'患者姓名[:：]\s*([^，,；;、\n\r]+)', re.IGNORECASE)
    
    bed_match = bed_pattern.search(text)
    name_match = name_pattern.search(text)
    
    # 提取并转换床号为阿拉伯数字（主规则）
    if bed_match:
        bed_str = bed_match.group(1).strip()
        # 先判断是否是纯数字字符串
        if bed_str.isdigit():
            # 检查是否在1-10000范围内
            num = int(bed_str)
            if 1 <= num <= 10000:
                bed_number = bed_str
        else:
            # 中文数字转换
            bed_number = chinese_to_arabic(bed_str)
    
    # 提取患者姓名（主规则）
    if name_match:
        patient_name = name_match.group(1).strip()

    # ========== 备用规则：匹配无前缀的「XX床XXX」格式（主规则匹配不到时触发） ==========
    if not bed_number or not patient_name:
        # 匹配格式：05床张三 / 十二床李四（床号支持数字/中文数字，姓名为中文）
        # 正则说明：
        # ^\s* 匹配开头可能的空格
        # ([一二三四五六七八九十百千万\d]+) 匹配床号（中文/数字）
        # 床 固定字符
        # ([^，,；;、\n\r]+?) 非贪婪匹配姓名（直到遇到逗号/换行等分隔符）
        # [，,；;、\n\r] 匹配姓名后的分隔符
        backup_pattern = re.compile(r'^\s*([一二三四五六七八九十百千万\d]+)床([^，,；;、\n\r]+?)[，,；;、\n\r]', re.IGNORECASE)
        backup_match = backup_pattern.search(text)
        
        if backup_match:
            # 提取床号（备用规则）
            if not bed_number:
                bed_str = backup_match.group(1).strip()
                if bed_str.isdigit():
                    num = int(bed_str)
                    if 1 <= num <= 10000:
                        bed_number = bed_str
                else:
                    bed_number = chinese_to_arabic(bed_str)
            
            # 提取姓名（备用规则）
            if not patient_name:
                patient_name = backup_match.group(2).strip()

    return bed_number, patient_name